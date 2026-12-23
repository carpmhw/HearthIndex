from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Device, Interface, InterfacePresence
from app.services import scanning
from app.services.devices import INACTIVE_STATUSES

router = APIRouter(prefix="/home", tags=["home"])
DbSession = Annotated[Session, Depends(get_db)]


class HomeDevicesOut(BaseModel):
    total: int
    online: int


# 首頁的設備數量：只回兩個數字，明細由前端展開時才讀 /api/devices。
# 範圍（不含已淘汰／已轉出）與在線判定必須和設備清單的預設結果一致，因此沿用同一組判定函式，不改用 SQL 重寫規則。
@router.get("/devices", response_model=HomeDevicesOut)
def home_devices(db: DbSession) -> HomeDevicesOut:
    cidrs = scanning.get_settings(db).cidrs
    rows = db.execute(
        select(Device.id, InterfacePresence)
        .outerjoin(Interface, Interface.device_id == Device.id)
        .outerjoin(InterfacePresence, InterfacePresence.interface_id == Interface.id)
        .where(Device.status.not_in(INACTIVE_STATUSES))
    )
    states: dict[int, list[str]] = {}
    for device_id, presence in rows:
        states.setdefault(device_id, []).append(scanning.interface_state(presence, cidrs))
    return HomeDevicesOut(
        total=len(states),
        online=sum(scanning.device_state(s) == "online" for s in states.values()),
    )
