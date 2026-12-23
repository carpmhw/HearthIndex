"""服務關聯：類型管理與有向關聯的增修刪，以及服務明細用的雙向清單（含共用網路的唯讀投影）。

關聯只是紀錄，不是入口：不寫入存取摘要、不改網路模式或埠發布，也不會對任何服務發出請求。
"""

from collections.abc import Sequence
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.db import get_db, get_or_404
from app.errors import AppError
from app.models import DependencyKind, Service, ServiceDependency, ServiceNetwork, ServicePort
from app.schemas import OptionalLongText, Ref, ServicePortOut, ServiceRef, port_out
from app.services.secrets_guard import ensure_no_secret

router = APIRouter(tags=["dependencies"])
DbSession = Annotated[Session, Depends(get_db)]

# 共用網路由 Docker 設定推導（唯讀投影），不能手動建立這種關聯
SHARED_NETWORK = "shared_network"
# 關聯路徑：以 / 起始、不含空白，例如 /metrics
DependencyPath = Annotated[str, Field(min_length=1, max_length=255, pattern=r"^/\S*$")]
# 資料流向：forward＝來源傳給目標、reverse＝目標傳給來源、both＝雙向、none＝無方向
Flow = Literal["forward", "reverse", "both", "none"]


class KindIn(BaseModel):
    name: Annotated[str, Field(max_length=64)]
    # 新增時省略＝無方向；更新時省略＝保留原值（以 model_fields_set 區分），不接受 null
    default_flow: Flow = "none"


class KindOut(BaseModel):
    id: int
    code: str | None
    name: str
    builtin: bool
    # 使用此類型的關聯數
    usage: int
    default_flow: Flow


class KindRef(BaseModel):
    id: int
    code: str | None
    name: str
    default_flow: Flow


class DependencyIn(BaseModel):
    source_service_id: int
    target_service_id: int
    kind_id: int
    target_port_id: int | None = None
    path: DependencyPath | None = None
    notes: OptionalLongText = None
    # 個別覆寫：null＝跟隨類型；新增時省略＝跟隨，更新時省略＝保留原值，明傳 null＝恢復繼承
    flow_override: Flow | None = None


class DependencyOut(BaseModel):
    # 共用網路的投影沒有 id（不是手填紀錄）
    id: int | None
    kind: KindRef
    source: ServiceRef
    target: ServiceRef
    target_port: ServicePortOut | None
    path: str | None
    notes: str | None
    # True＝由 Docker 網路設定推導，只能從該設定修改
    readonly: bool
    flow_override: Flow | None
    # 覆寫優先、否則類型預設；以原依賴的來源與目標為準，從哪一端查看都相同
    effective_flow: Flow


def _service_ref(service: Service) -> ServiceRef:
    return ServiceRef(
        id=service.id, name=service.name, host=Ref(id=service.host.id, name=service.host.name)
    )


def _kind_ref(kind: DependencyKind) -> KindRef:
    return KindRef(id=kind.id, code=kind.code, name=kind.name, default_flow=kind.default_flow)


def dependency_out(relation: ServiceDependency) -> DependencyOut:
    return DependencyOut(
        id=relation.id,
        kind=_kind_ref(relation.kind),
        source=_service_ref(relation.source),
        target=_service_ref(relation.target),
        target_port=port_out(relation.target_port) if relation.target_port else None,
        path=relation.path,
        notes=relation.notes,
        readonly=False,
        flow_override=relation.flow_override,
        effective_flow=relation.effective_flow,
    )


# 每筆關聯輸出會用到的物件一次載入，避免逐筆查詢兩端服務、主機、類型與目標埠
_RELATION_LOAD = (
    joinedload(ServiceDependency.kind),
    joinedload(ServiceDependency.target_port),
    joinedload(ServiceDependency.source).joinedload(Service.host),
    joinedload(ServiceDependency.target).joinedload(Service.host),
)


# 多個服務的雙向清單（服務 id →「使用的服務」與「使用此服務的服務」），查詢次數與服務數無關。
# 都只列直接關聯（環狀關係不展開）；共用網路由 service_networks 投影成唯讀項目並排在最前，
# 手填關聯依類型順序、對方名稱與主機排序。
def dependency_map(
    db: Session, services: Sequence[Service]
) -> dict[int, tuple[list[DependencyOut], list[DependencyOut]]]:
    ids = [s.id for s in services]
    result: dict[int, tuple[list[DependencyOut], list[DependencyOut]]] = {i: ([], []) for i in ids}
    shared_kind = db.scalar(select(DependencyKind).where(DependencyKind.code == SHARED_NETWORK))
    if shared_kind:
        for service in services:
            if service.network and service.network.target is not None:
                result[service.id][0].append(
                    _projection(shared_kind, service, service.network.target)
                )
        users = db.scalars(
            select(ServiceNetwork)
            .join(Service, Service.id == ServiceNetwork.service_id)
            .where(ServiceNetwork.target_service_id.in_(ids))
            .options(
                joinedload(ServiceNetwork.service).joinedload(Service.host),
                joinedload(ServiceNetwork.target).joinedload(Service.host),
            )
            .order_by(Service.name)
        )
        for user in users:
            result[user.target_service_id][1].append(
                _projection(shared_kind, user.service, user.target)
            )

    # column 是清單所屬的一端，other 是用來排序的對方
    def ordered(column, other):
        return db.scalars(
            select(ServiceDependency)
            .join(DependencyKind)
            .join(Service, Service.id == other)
            .where(column.in_(ids))
            .options(*_RELATION_LOAD)
            .order_by(
                DependencyKind.sort_order,
                DependencyKind.name,
                Service.name,
                Service.host_device_id,
                ServiceDependency.id,
            )
        )

    source, target = ServiceDependency.source_service_id, ServiceDependency.target_service_id
    for relation in ordered(source, target):
        result[relation.source_service_id][0].append(dependency_out(relation))
    for relation in ordered(target, source):
        result[relation.target_service_id][1].append(dependency_out(relation))
    return result


def _projection(kind: DependencyKind, source: Service, target: Service) -> DependencyOut:
    return DependencyOut(
        id=None,
        kind=_kind_ref(kind),
        source=_service_ref(source),
        target=_service_ref(target),
        target_port=None,
        path=None,
        notes=None,
        readonly=True,
        flow_override=None,
        effective_flow=kind.default_flow,
    )


# 刪除服務前列出仍以它為來源或目標的關聯
def dependency_conflicts(db: Session, service_id: int) -> list[dict]:
    return [
        {
            "kind": "服務關聯",
            "id": r.id,
            "name": f"{r.source.name} → {r.target.name}（{r.kind.name}）",
        }
        for r in db.scalars(
            select(ServiceDependency).where(
                or_(
                    ServiceDependency.source_service_id == service_id,
                    ServiceDependency.target_service_id == service_id,
                )
            )
        )
    ]


# 移除服務埠前列出仍指定它為目標埠的關聯
def port_dependency_conflicts(db: Session, port_ids: set[int]) -> list[dict]:
    return [
        {
            "kind": "服務關聯",
            "id": r.id,
            "name": f"{r.source.name} → {r.target.name}（{r.kind.name}）",
        }
        for r in db.scalars(
            select(ServiceDependency).where(ServiceDependency.target_port_id.in_(port_ids))
        )
    ]


# ── 類型管理 ──


def _usage(db: Session) -> dict[int, int]:
    rows = db.execute(
        select(ServiceDependency.kind_id, func.count()).group_by(ServiceDependency.kind_id)
    )
    return dict(rows.all())


def _kind_out(kind: DependencyKind, usage: dict[int, int]) -> KindOut:
    return KindOut(
        id=kind.id,
        code=kind.code,
        name=kind.name,
        builtin=kind.code is not None,
        usage=usage.get(kind.id, 0),
        default_flow=kind.default_flow,
    )


# 名稱去除頭尾空白後不可空白；唯一性由資料庫保證，衝突轉成 409。
# 預設流向只在請求有帶時寫入（新物件的模型預設為無方向），更新省略即保留，跟隨此類型的關聯下次讀取即改變。
def _save_kind(db: Session, kind: DependencyKind, body: KindIn) -> KindOut:
    name = body.name.strip()
    if not name:
        raise AppError(422, "name_required", "請填寫類型名稱", field="name")
    kind.name = name
    if "default_flow" in body.model_fields_set:
        kind.default_flow = body.default_flow
    db.add(kind)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(409, "duplicate_name", "已有同名的關聯類型", field="name") from None
    return _kind_out(kind, _usage(db))


@router.get("/dependency-kinds", response_model=list[KindOut])
def list_kinds(db: DbSession) -> list[KindOut]:
    usage = _usage(db)
    kinds = db.scalars(
        select(DependencyKind).order_by(DependencyKind.sort_order, DependencyKind.id)
    )
    return [_kind_out(k, usage) for k in kinds]


# 自訂類型排在內建之後；圖的線型固定為一般依賴，預設流向可自訂（省略為無方向）
@router.post("/dependency-kinds", response_model=KindOut, status_code=201)
def create_kind(body: KindIn, db: DbSession) -> KindOut:
    last = db.scalar(select(func.max(DependencyKind.sort_order))) or 0
    return _save_kind(db, DependencyKind(sort_order=last + 1, default_flow="none"), body)


# 內建類型也可改顯示名稱與預設流向；線型等行為依穩定代碼判斷，不受名稱影響
@router.put("/dependency-kinds/{kind_id}", response_model=KindOut)
def update_kind(kind_id: int, body: KindIn, db: DbSession) -> KindOut:
    return _save_kind(db, get_or_404(db, DependencyKind, kind_id, "關聯類型"), body)


# 內建類型不能刪除；仍有關聯使用時 409 並列出
@router.delete("/dependency-kinds/{kind_id}", status_code=204)
def delete_kind(kind_id: int, db: DbSession) -> None:
    kind = get_or_404(db, DependencyKind, kind_id, "關聯類型")
    if kind.code is not None:
        raise AppError(409, "builtin_kind", f"「{kind.name}」是內建類型，不能刪除")
    conflicts = [
        {"kind": "服務關聯", "id": r.id, "name": f"{r.source.name} → {r.target.name}"}
        for r in db.scalars(select(ServiceDependency).where(ServiceDependency.kind_id == kind_id))
    ]
    if conflicts:
        names = "、".join(c["name"] for c in conflicts)
        raise AppError(
            409, "kind_in_use", f"仍有關聯使用「{kind.name}」：{names}", conflicts=conflicts
        )
    db.delete(kind)
    db.commit()


# ── 關聯 ──


# 檢查並寫入一筆關聯；所有錯誤都在修改物件前拋出。流向不參與去重，也不改變來源、目標與目標埠的歸屬。
# 不能指向自己、不能手動建立共用網路、目標埠須屬於目標服務；
# 「來源＋目標＋類型＋目標埠＋路徑」與其他關聯相同（空值視為相同，不比備註）時 409。
def _save_relation(db: Session, relation: ServiceDependency, body: DependencyIn) -> DependencyOut:
    for field, model, label in [
        ("source_service_id", Service, "來源服務"),
        ("target_service_id", Service, "目標服務"),
        ("kind_id", DependencyKind, "關聯類型"),
    ]:
        if db.get(model, getattr(body, field)) is None:
            raise AppError(422, "invalid_reference", f"{label}不存在", field=field)
    if body.source_service_id == body.target_service_id:
        raise AppError(422, "self_dependency", "服務不能關聯到自己", field="target_service_id")
    if db.get(DependencyKind, body.kind_id).code == SHARED_NETWORK:
        raise AppError(
            422,
            "kind_not_manual",
            "共用網路由服務的 Docker 網路設定帶入，請在服務的網路模式設定",
            field="kind_id",
        )
    if body.target_port_id is not None:
        port = db.get(ServicePort, body.target_port_id)
        if port is None or port.service_id != body.target_service_id:
            raise AppError(422, "invalid_reference", "目標埠不屬於目標服務", field="target_port_id")
    ensure_no_secret(body.path, "path")
    ensure_no_secret(body.notes, "notes")
    duplicate = db.scalar(
        select(ServiceDependency).where(
            ServiceDependency.source_service_id == body.source_service_id,
            ServiceDependency.target_service_id == body.target_service_id,
            ServiceDependency.kind_id == body.kind_id,
            ServiceDependency.target_port_id.is_(body.target_port_id)
            if body.target_port_id is None
            else ServiceDependency.target_port_id == body.target_port_id,
            ServiceDependency.path.is_(None)
            if body.path is None
            else ServiceDependency.path == body.path,
            ServiceDependency.id != (relation.id or 0),
        )
    )
    if duplicate is not None:
        raise AppError(
            409,
            "duplicate_dependency",
            "已有相同的服務關聯",
            field="target_service_id",
            conflicts=[
                {
                    "kind": "服務關聯",
                    "id": duplicate.id,
                    "name": f"{duplicate.source.name} → {duplicate.target.name}",
                }
            ],
        )
    values = body.model_dump()
    # 更新時省略覆寫＝保留原值；新增時省略則維持 None（跟隨類型）
    if "flow_override" not in body.model_fields_set:
        values.pop("flow_override")
    for key, value in values.items():
        setattr(relation, key, value)
    db.add(relation)
    db.commit()
    db.refresh(relation)
    return dependency_out(relation)


@router.post("/service-dependencies", response_model=DependencyOut, status_code=201)
def create_dependency(body: DependencyIn, db: DbSession) -> DependencyOut:
    return _save_relation(db, ServiceDependency(), body)


@router.put("/service-dependencies/{dependency_id}", response_model=DependencyOut)
def update_dependency(dependency_id: int, body: DependencyIn, db: DbSession) -> DependencyOut:
    return _save_relation(db, get_or_404(db, ServiceDependency, dependency_id, "服務關聯"), body)


@router.delete("/service-dependencies/{dependency_id}", status_code=204)
def delete_dependency(dependency_id: int, db: DbSession) -> None:
    db.delete(get_or_404(db, ServiceDependency, dependency_id, "服務關聯"))
    db.commit()
