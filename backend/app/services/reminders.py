"""到期提醒：每次即時從設備與到期項目計算事件，事件鍵為 (來源類型, 來源 id, 到期日)。

到期日改變 → 事件鍵改變 → 自然成為新事件，舊的已發送／已處理紀錄不再適用，不需要另外清除。
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Device,
    ReminderAck,
    ReminderCheckRun,
    ReminderDelivery,
    ReminderSettings,
    Renewal,
)
from app.services.devices import INACTIVE_STATUSES
from app.services.notifications import NotificationEvent, enqueue

UPCOMING_HORIZON_DAYS = 60
BATTERY_KEY = "battery_replaced_on"

RENEWAL_KINDS = {"domain": "網域", "vps": "VPS", "certificate": "憑證", "subscription": "訂閱"}
DEFAULT_REMINDER_DAYS = {
    "vps": [14, 3],
    "domain": [30, 7],
    "certificate": [14],
    "subscription": [7],
}


@dataclass(frozen=True)
class ReminderEvent:
    source_type: str
    source_id: int
    due_date: date
    title: str
    kind_label: str
    thresholds: list[int]
    auto_renew: bool
    link: str

    @property
    def key(self) -> tuple[str, int, date]:
        return (self.source_type, self.source_id, self.due_date)


# 取得單列提醒設定。
def get_settings(db: Session) -> ReminderSettings:
    return db.get(ReminderSettings, 1)


# 日期加上整數年；2 月 29 日遇到非閏年改為 2 月 28 日。
def _add_years(value: date, years: int) -> date:
    try:
        return value.replace(year=value.year + years)
    except ValueError:
        return value.replace(year=value.year + years, day=28)


# 從屬性取出電池更換日；格式不對（例如舊資料）時視為未填。
def _battery_date(device: Device) -> date | None:
    raw = device.attributes.get(BATTERY_KEY)
    if not isinstance(raw, str):
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


# 計算所有到期事件：設備保固、UPS 電池（上次更換日 + 壽命年數）、到期項目；已淘汰／已轉出設備不產生事件。
def compute_events(db: Session) -> list[ReminderEvent]:
    settings = get_settings(db)
    events: list[ReminderEvent] = []
    devices = db.scalars(select(Device).where(Device.status.not_in(INACTIVE_STATUSES))).all()
    for device in devices:
        if device.warranty_expires_on:
            events.append(
                ReminderEvent(
                    "warranty",
                    device.id,
                    device.warranty_expires_on,
                    device.name,
                    "保固",
                    list(settings.warranty_days),
                    False,
                    f"/devices/{device.id}",
                )
            )
        replaced = _battery_date(device)
        if replaced:
            events.append(
                ReminderEvent(
                    "battery",
                    device.id,
                    _add_years(replaced, settings.battery_life_years),
                    device.name,
                    "UPS 電池更換",
                    list(settings.battery_days),
                    False,
                    f"/devices/{device.id}",
                )
            )
    for renewal in db.scalars(select(Renewal)):
        events.append(
            ReminderEvent(
                "renewal",
                renewal.id,
                renewal.due_date,
                renewal.name,
                RENEWAL_KINDS[renewal.kind],
                list(renewal.reminder_days),
                renewal.auto_renew,
                "/renewals",
            )
        )
    return events


# 已處理事件的鍵集合。
def _acked_keys(db: Session) -> set[tuple[str, int, date]]:
    return {(a.source_type, a.source_id, a.due_date) for a in db.scalars(select(ReminderAck))}


# 剩餘天數的白話描述。
def describe_days(days: int) -> str:
    if days > 0:
        return f"剩 {days} 天"
    if days == 0:
        return "今天到期"
    return f"已過期 {-days} 天"


# 每日檢查：對每個未處理事件找出已跨過的門檻（剩餘天數 ≤ 門檻）；
# 同時跨過多個門檻時只發最小（最緊急）的一則，其餘一併記為已發送，避免之後補發較早的門檻。
def run_daily_check(db: Session, now: datetime, tz: ZoneInfo) -> int:
    today = now.astimezone(tz).date()
    acked = _acked_keys(db)
    delivered = {
        (d.source_type, d.source_id, d.due_date, d.threshold_days)
        for d in db.scalars(select(ReminderDelivery))
    }
    sent = 0
    for event in compute_events(db):
        if event.key in acked:
            continue
        days = (event.due_date - today).days
        crossed = sorted(t for t in event.thresholds if days <= t)
        if not crossed or (*event.key, crossed[0]) in delivered:
            continue
        for threshold in crossed:
            if (*event.key, threshold) not in delivered:
                db.add(
                    ReminderDelivery(
                        source_type=event.source_type,
                        source_id=event.source_id,
                        due_date=event.due_date,
                        threshold_days=threshold,
                        sent_at=now,
                    )
                )
        auto = "（自動續約，請確認扣款）" if event.auto_renew else ""
        enqueue(
            db,
            NotificationEvent(
                "reminder",
                f"{event.kind_label}到期提醒：{event.title}",
                f"{event.due_date.isoformat()} 到期，{describe_days(days)}{auto}",
                event.link,
            ),
            now,
        )
        sent += 1
    db.merge(ReminderCheckRun(check_date=today, ran_at=now))
    db.commit()
    return sent


# 今天（本地日期）是否已執行過每日檢查。
def ran_today(db: Session, now: datetime, tz: ZoneInfo) -> bool:
    return db.get(ReminderCheckRun, now.astimezone(tz).date()) is not None


# 未來 60 天內到期與已過期但未處理的事件，依到期日排序。
def upcoming(db: Session, now: datetime, tz: ZoneInfo) -> list[tuple[ReminderEvent, int]]:
    today = now.astimezone(tz).date()
    horizon = today + timedelta(days=UPCOMING_HORIZON_DAYS)
    acked = _acked_keys(db)
    items = [
        (e, (e.due_date - today).days)
        for e in compute_events(db)
        if e.key not in acked and e.due_date <= horizon
    ]
    return sorted(items, key=lambda item: (item[0].due_date, item[0].title))


# 把事件標記為已處理；重複標記不會出錯。
def acknowledge(
    db: Session, source_type: str, source_id: int, due_date: date, now: datetime
) -> None:
    exists = db.scalar(
        select(ReminderAck).where(
            ReminderAck.source_type == source_type,
            ReminderAck.source_id == source_id,
            ReminderAck.due_date == due_date,
        )
    )
    if exists is None:
        db.add(
            ReminderAck(
                source_type=source_type, source_id=source_id, due_date=due_date, acked_at=now
            )
        )
    db.commit()
