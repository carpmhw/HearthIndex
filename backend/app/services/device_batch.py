"""設備批次操作：預覽逐台比對原值與新值，套用時在同一交易重驗後整批寫入。"""

from collections.abc import Sequence

from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from app.errors import AppError
from app.models import Device
from app.schemas import (
    BatchApplyTarget,
    BatchPower,
    BatchRow,
    BatchRowError,
    BatchTarget,
    BatchValue,
    LocationBatch,
    StatusBatch,
    UpsBatch,
)
from app.services.devices import validate_relations

type DeviceBatch[T: BatchTarget] = LocationBatch[T] | UpsBatch[T] | StatusBatch[T]

# 錯誤訊息最多列出的設備數；完整清單在 conflicts
MESSAGE_NAMES = 5


# 一次載入所有目標設備（含類型，供電規則要判斷是否為實體設備）。
def load_targets(db: Session, targets: Sequence[BatchTarget]) -> dict[int, Device]:
    devices = db.scalars(
        select(Device)
        .options(selectinload(Device.type))
        .where(Device.id.in_([t.id for t in targets]))
    )
    return {d.id: d for d in devices}


# 供電狀態附上供電設備名稱，預覽不必再查一次。
def _power(db: Session, supply: str, source_id: int | None) -> BatchPower:
    source = db.get(Device, source_id) if source_id is not None else None
    return BatchPower(
        power_supply=supply,
        power_source_id=source_id,
        power_source_name=source.name if source else None,
    )


# 比對用的值：供電不看名稱。
def _comparable(value: BatchValue) -> object:
    if isinstance(value, BatchPower):
        return (value.power_supply, value.power_source_id)
    return value


# 逐台算出原值、新值與不可修改原因，依目標順序回傳；只讀取不寫入，預覽與套用共用同一套判定。
def evaluate(db: Session, devices: dict[int, Device], body: DeviceBatch) -> list[BatchRow]:
    after = _power(db, "ups", body.value) if body.operation == "ups" else body.value
    rows = []
    for target in body.targets:
        device = devices.get(target.id)
        if device is None or device.created_at != target.created_at:
            error = (
                BatchRowError(code="device_missing", message="設備已不存在")
                if device is None
                else BatchRowError(code="device_replaced", message="此 ID 已是另一台設備")
            )
            rows.append(
                BatchRow(
                    id=target.id, name=None, before=None, after=None, changed=False, errors=[error]
                )
            )
            continue
        errors = []
        if body.operation == "ups":
            before = _power(db, device.power_supply, device.power_source_id)
            try:
                validate_relations(
                    db,
                    device.id,
                    device.type.is_physical,
                    device.installed_in_id,
                    "ups",
                    body.value,
                )
            except AppError as e:
                errors.append(BatchRowError(code=e.code, message=e.message))
        else:
            before = device.location if body.operation == "location" else device.status
        rows.append(
            BatchRow(
                id=device.id,
                name=device.name,
                before=before,
                after=after,
                changed=_comparable(before) != _comparable(after),
                errors=errors,
            )
        )
    return rows


# 整批拒絕：訊息列出前幾台與原因，conflicts 列出全部設備的 ID。
def _reject(status: int, code: str, reason: str, rows: list[BatchRow]) -> AppError:
    names = "、".join(f"「{r.name}」" if r.name else f"#{r.id}" for r in rows[:MESSAGE_NAMES])
    more = f"等 {len(rows)} 台" if len(rows) > MESSAGE_NAMES else ""
    return AppError(
        status,
        code,
        f"{names}{more}{reason}，整批都沒有寫入",
        conflicts=[
            {"kind": r.errors[0].message if r.errors else reason, "id": r.id, "name": r.name}
            for r in rows
        ],
    )


# 套用整批變更並提交，回傳實際變更的台數。先取得 SQLite 寫入鎖再重讀：
# pysqlite 預設到第一次寫入才開始交易，重讀與寫入之間若有別的請求提交，就會蓋掉它的變更。
# 依序檢查設備是否還在、身分與原值、單筆規則，任一筆不符即拋錯，交易隨 Session 關閉撤銷。
def apply(db: Session, body: DeviceBatch[BatchApplyTarget]) -> int:
    db.execute(text("BEGIN IMMEDIATE"))
    devices = load_targets(db, body.targets)
    rows = evaluate(db, devices, body)

    if missing := [r for r in rows if r.id not in devices]:
        raise _reject(404, "device_missing", "已不存在", missing)
    stale = [
        r
        for r, target in zip(rows, body.targets, strict=True)
        if r.name is None or _comparable(r.before) != _comparable(target.before)
    ]
    if stale:
        raise _reject(409, "device_conflict", "在預覽後已變更", stale)
    if invalid := [r for r in rows if r.errors]:
        # 各台原因可能不同，去除重複後全部列出
        reasons = "；".join(dict.fromkeys(e.message for r in invalid for e in r.errors))
        raise _reject(422, "batch_invalid", f"無法修改（{reasons}）", invalid)

    changed = [devices[r.id] for r in rows if r.changed]
    for device in changed:
        if body.operation == "ups":
            device.power_supply = "ups"
            device.power_source_id = body.value
        else:
            setattr(device, body.operation, body.value)
    db.commit()
    return len(changed)
