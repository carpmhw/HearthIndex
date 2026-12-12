from typing import Annotated, Literal, Self

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db, get_or_404
from app.errors import AppError
from app.icons import DeviceIcon
from app.models import Device, DeviceCategory, DeviceType

router = APIRouter(tags=["device-types"])
DbSession = Annotated[Session, Depends(get_db)]

FieldType = Literal["text", "number", "date", "boolean", "select"]


class FieldDefinition(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    label: str = Field(min_length=1, max_length=64)
    type: FieldType
    options: list[str] = []
    required: bool = False

    # 單選欄位至少要有一個選項，否則表單無從選擇。
    @model_validator(mode="after")
    def _select_needs_options(self) -> Self:
        if self.type == "select" and not self.options:
            raise ValueError("單選欄位至少需要一個選項")
        return self


class DeviceTypeIn(BaseModel):
    category_id: int
    name: str = Field(min_length=1, max_length=64)
    is_physical: bool = True
    can_host: bool = False
    field_definitions: list[FieldDefinition] = []
    sort_order: int = 0
    icon: DeviceIcon = "generic"

    # 同一類型內欄位識別鍵不可重複，否則設備屬性會互相覆蓋。
    @model_validator(mode="after")
    def _unique_keys(self) -> Self:
        keys = [f.key for f in self.field_definitions]
        if len(keys) != len(set(keys)):
            raise ValueError("欄位識別鍵不可重複")
        return self


class DeviceTypeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category_id: int
    name: str
    is_physical: bool
    can_host: bool
    field_definitions: list[FieldDefinition]
    sort_order: int
    icon: DeviceIcon
    device_count: int = 0


class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    sort_order: int = 0


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    sort_order: int
    types: list[DeviceTypeOut]


# 一次查出每個類型的設備數，供列表顯示與刪除前提示。
def _device_counts(db: Session) -> dict[int, int]:
    rows = db.execute(select(Device.type_id, func.count()).group_by(Device.type_id)).all()
    return {type_id: count for type_id, count in rows}


# 把 ORM 類型轉成輸出模型並帶上設備數。
def _type_out(device_type: DeviceType, counts: dict[int, int]) -> DeviceTypeOut:
    out = DeviceTypeOut.model_validate(device_type)
    out.device_count = counts.get(device_type.id, 0)
    return out


# 名稱唯一由資料庫保證；這裡把唯一性衝突轉成 409 並指出欄位。
def _commit_unique(db: Session, entity: str) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(409, "duplicate_name", f"{entity}名稱已存在", field="name") from None


# 類別連同其類型一次回傳，前端選單與管理頁都直接使用此結構。
@router.get("/device-categories", response_model=list[CategoryOut])
def list_categories(db: DbSession) -> list[CategoryOut]:
    counts = _device_counts(db)
    categories = db.scalars(
        select(DeviceCategory).order_by(DeviceCategory.sort_order, DeviceCategory.id)
    ).all()
    return [
        CategoryOut(
            id=c.id,
            name=c.name,
            sort_order=c.sort_order,
            types=[_type_out(t, counts) for t in c.types],
        )
        for c in categories
    ]


@router.post("/device-categories", response_model=CategoryOut, status_code=201)
def create_category(body: CategoryIn, db: DbSession) -> CategoryOut:
    category = DeviceCategory(name=body.name, sort_order=body.sort_order)
    db.add(category)
    _commit_unique(db, "類別")
    return CategoryOut(id=category.id, name=category.name, sort_order=category.sort_order, types=[])


@router.put("/device-categories/{category_id}", response_model=CategoryOut)
def update_category(category_id: int, body: CategoryIn, db: DbSession) -> CategoryOut:
    category = get_or_404(db, DeviceCategory, category_id, "類別")
    category.name = body.name
    category.sort_order = body.sort_order
    _commit_unique(db, "類別")
    counts = _device_counts(db)
    return CategoryOut(
        id=category.id,
        name=category.name,
        sort_order=category.sort_order,
        types=[_type_out(t, counts) for t in category.types],
    )


# 仍有類型的類別不能刪，避免類型失去歸屬。
@router.delete("/device-categories/{category_id}", status_code=204)
def delete_category(category_id: int, db: DbSession) -> None:
    category = get_or_404(db, DeviceCategory, category_id, "類別")
    if category.types:
        raise AppError(
            409,
            "category_has_types",
            f"類別「{category.name}」仍有 {len(category.types)} 個類型，請先移除",
            conflicts=[{"id": t.id, "name": t.name} for t in category.types],
        )
    db.delete(category)
    db.commit()


@router.get("/device-types", response_model=list[DeviceTypeOut])
def list_types(db: DbSession) -> list[DeviceTypeOut]:
    counts = _device_counts(db)
    types = db.scalars(select(DeviceType).order_by(DeviceType.sort_order, DeviceType.id)).all()
    return [_type_out(t, counts) for t in types]


# 新增或修改類型前確認類別存在，讓錯誤是 422 而不是資料庫外鍵例外。
def _ensure_category(db: Session, category_id: int) -> None:
    if db.get(DeviceCategory, category_id) is None:
        raise AppError(422, "invalid_category", "類別不存在", field="category_id")


@router.post("/device-types", response_model=DeviceTypeOut, status_code=201)
def create_type(body: DeviceTypeIn, db: DbSession) -> DeviceTypeOut:
    _ensure_category(db, body.category_id)
    device_type = DeviceType(**body.model_dump())
    db.add(device_type)
    _commit_unique(db, "類型")
    return _type_out(device_type, {})


# 欄位定義整批取代：移除的欄位在設備上的舊值保留不動（只是不再驗證與編輯）。
# 更新類型。實體改為非實體時，該類型設備的供電改為跟隨宿主：同一交易內清除供電方式與供電設備。
@router.put("/device-types/{type_id}", response_model=DeviceTypeOut)
def update_type(type_id: int, body: DeviceTypeIn, db: DbSession) -> DeviceTypeOut:
    device_type = get_or_404(db, DeviceType, type_id, "類型")
    _ensure_category(db, body.category_id)
    becomes_virtual = device_type.is_physical and not body.is_physical
    for key, value in body.model_dump().items():
        setattr(device_type, key, value)
    if becomes_virtual:
        db.execute(
            update(Device)
            .where(Device.type_id == device_type.id)
            .values(power_supply="unknown", power_source_id=None)
        )
    _commit_unique(db, "類型")
    return _type_out(device_type, _device_counts(db))


# 有設備使用中的類型不能刪除，並回報使用數量。
@router.delete("/device-types/{type_id}", status_code=204)
def delete_type(type_id: int, db: DbSession) -> None:
    device_type = get_or_404(db, DeviceType, type_id, "類型")
    count = _device_counts(db).get(type_id, 0)
    if count:
        raise AppError(
            409, "type_in_use", f"仍有 {count} 台設備使用「{device_type.name}」，無法刪除"
        )
    db.delete(device_type)
    db.commit()
