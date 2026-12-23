from datetime import datetime, time
from typing import Annotated, Literal, Self

from fastapi import APIRouter, Depends, Query, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import NotificationLog
from app.services import notifications

router = APIRouter(prefix="/notifications", tags=["notifications"])
DbSession = Annotated[Session, Depends(get_db)]
NotificationStatus = Literal["pending", "sent", "failed", "unconfigured"]


class NotificationSettingsIn(BaseModel):
    quiet_start: str | None = None
    quiet_end: str | None = None

    # 靜音時段時間須為 HH:MM；空字串視為未設定。
    @field_validator("quiet_start", "quiet_end", mode="before")
    @classmethod
    def _valid_time(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        try:
            return time.fromisoformat(value).strftime("%H:%M")
        except ValueError:
            raise ValueError("時間格式須為 HH:MM") from None

    # 起訖必須同時設定或同時留空。
    @model_validator(mode="after")
    def _both_or_neither(self) -> Self:
        if (self.quiet_start is None) != (self.quiet_end is None):
            raise ValueError("靜音時段的開始與結束需同時設定")
        return self


class NotificationSettingsOut(NotificationSettingsIn):
    # 只回報是否已設定，絕不回傳 Token 或 Chat ID。
    channel_configured: bool
    timezone: str


class NotificationLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_type: str
    title: str
    body: str
    created_at: datetime
    sent_at: datetime | None
    status: NotificationStatus
    retries: int
    last_error: str | None


# 組出設定輸出。
def _settings_out(db: Session, request: Request) -> NotificationSettingsOut:
    settings = notifications.get_settings(db)
    runtime = request.app.state.runtime
    return NotificationSettingsOut(
        quiet_start=settings.quiet_start,
        quiet_end=settings.quiet_end,
        channel_configured=runtime.channel is not None,
        timezone=runtime.settings.timezone,
    )


@router.get("/settings", response_model=NotificationSettingsOut)
def get_settings(request: Request, db: DbSession) -> NotificationSettingsOut:
    return _settings_out(db, request)


@router.put("/settings", response_model=NotificationSettingsOut)
def update_settings(
    body: NotificationSettingsIn, request: Request, db: DbSession
) -> NotificationSettingsOut:
    settings = notifications.get_settings(db)
    settings.quiet_start = body.quiet_start
    settings.quiet_end = body.quiet_end
    db.commit()
    return _settings_out(db, request)


# 測試發送：忽略靜音時段立即送出，回傳結果（成功、失敗原因或管道未設定）。
@router.post("/test", response_model=NotificationLogOut)
def send_test(request: Request, db: DbSession) -> NotificationLogOut:
    runtime = request.app.state.runtime
    log = notifications.send_test(db, runtime.channel, runtime.clock.now())
    return NotificationLogOut.model_validate(log)


# 發送紀錄，由新到舊。先篩選再分頁，較舊的失敗紀錄才不會被近期其他紀錄擠出結果。
# 起迄時間必須帶時區，避免被當成主機的本地時間。
@router.get("/log", response_model=list[NotificationLogOut])
def list_log(
    db: DbSession,
    limit: int = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
    status: NotificationStatus | None = None,
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
) -> list[NotificationLogOut]:
    rows = db.scalars(
        notifications.filter_log(select(NotificationLog), status, since, until)
        .order_by(NotificationLog.created_at.desc(), NotificationLog.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [NotificationLogOut.model_validate(r) for r in rows]
