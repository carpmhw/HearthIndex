from datetime import date, time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app.db import get_db
from app.services import reminders

router = APIRouter(prefix="/reminders", tags=["reminders"])
DbSession = Annotated[Session, Depends(get_db)]

Days = Annotated[list[Annotated[int, Field(ge=1, le=365)]], Field(min_length=1, max_length=5)]


class ReminderSettingsIO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    warranty_days: Days
    battery_days: Days
    battery_life_years: int = Field(ge=1, le=10)
    daily_check_time: str

    # 每日檢查時間須為 HH:MM。
    @field_validator("daily_check_time")
    @classmethod
    def _valid_time(cls, value: str) -> str:
        try:
            return time.fromisoformat(value).strftime("%H:%M")
        except ValueError:
            raise ValueError("時間格式須為 HH:MM") from None

    # 提醒天數去重並由大到小排列。
    @field_validator("warranty_days", "battery_days")
    @classmethod
    def _dedupe(cls, values: list[int]) -> list[int]:
        return sorted(set(values), reverse=True)


class UpcomingItem(BaseModel):
    source_type: Literal["warranty", "battery", "renewal"]
    source_id: int
    due_date: date
    title: str
    kind_label: str
    days_left: int
    auto_renew: bool
    link: str


class AckIn(BaseModel):
    source_type: Literal["warranty", "battery", "renewal"]
    source_id: int
    due_date: date


@router.get("/settings", response_model=ReminderSettingsIO)
def get_settings(db: DbSession) -> ReminderSettingsIO:
    return ReminderSettingsIO.model_validate(reminders.get_settings(db))


# 更新提醒設定；每日檢查時間立即套用到排程。
@router.put("/settings", response_model=ReminderSettingsIO)
def update_settings(
    body: ReminderSettingsIO, request: Request, db: DbSession
) -> ReminderSettingsIO:
    settings = reminders.get_settings(db)
    for key, value in body.model_dump().items():
        setattr(settings, key, value)
    db.commit()
    request.app.state.runtime.apply_reminder_time(body.daily_check_time)
    return ReminderSettingsIO.model_validate(settings)


# 首頁「未來 60 天到期」：含已過期未處理，依到期日排序。
@router.get("/upcoming", response_model=list[UpcomingItem])
def upcoming(request: Request, db: DbSession) -> list[UpcomingItem]:
    runtime = request.app.state.runtime
    return [
        UpcomingItem(
            source_type=event.source_type,
            source_id=event.source_id,
            due_date=event.due_date,
            title=event.title,
            kind_label=event.kind_label,
            days_left=days,
            auto_renew=event.auto_renew,
            link=event.link,
        )
        for event, days in reminders.upcoming(db, runtime.clock.now(), runtime.tz)
    ]


# 標記已處理：此到期日的事件不再提醒；到期日改變後視為新事件。
@router.post("/ack", status_code=204)
def acknowledge(body: AckIn, request: Request, db: DbSession) -> None:
    reminders.acknowledge(
        db, body.source_type, body.source_id, body.due_date, request.app.state.runtime.clock.now()
    )
