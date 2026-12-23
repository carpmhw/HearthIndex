from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Device, Interface, InterfacePresence, NotificationLog
from app.services import address_review, home, notifications, scanning
from app.services.devices import INACTIVE_STATUSES

router = APIRouter(prefix="/home", tags=["home"])
DbSession = Annotated[Session, Depends(get_db)]

# 通知失敗的統計範圍：固定 168 小時，不以日曆日計算，與時區和換日無關
FAILED_WINDOW = timedelta(hours=168)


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


class HomeNotificationsOut(BaseModel):
    # 只代表環境變數已設定，不代表能成功送達
    channel_configured: bool
    since: datetime
    until: datetime
    failed: int


# 通知摘要：管道是否已設定，以及最近 168 小時內建立且最終失敗的筆數（待重試與未設定都不算失敗）。
# 一併回傳起迄時間，前端原樣帶到通知明細，兩邊看到的才是同一批紀錄。
@router.get("/notifications", response_model=HomeNotificationsOut)
def home_notifications(request: Request, db: DbSession) -> HomeNotificationsOut:
    runtime = request.app.state.runtime
    until = runtime.clock.now()
    since = until - FAILED_WINDOW
    counted = select(func.count()).select_from(NotificationLog)
    return HomeNotificationsOut(
        channel_configured=runtime.channel is not None,
        since=since,
        until=until,
        failed=db.scalar(notifications.filter_log(counted, "failed", since, until)),
    )


class HomeAddressReviewsOut(BaseModel):
    count: int


# 尚未保留的 IP 位址差異數；與存取網址頁「IP 位址核對」標題的數字同一來源。
@router.get("/address-reviews", response_model=HomeAddressReviewsOut)
def home_address_reviews(db: DbSession) -> HomeAddressReviewsOut:
    return HomeAddressReviewsOut(count=len(address_review.find_issues(db, include_held=False)))


class HomeActivityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: Literal["device", "nginx", "tunnel"]
    id: int
    name: str
    created_at: datetime
    link: str


# 近期活動：設備建立與 Nginx／Tunnel 設定版本，最多五筆
@router.get("/activity", response_model=list[HomeActivityOut])
def home_activity(db: DbSession) -> list[HomeActivityOut]:
    return [HomeActivityOut.model_validate(a) for a in home.recent_activity(db)]
