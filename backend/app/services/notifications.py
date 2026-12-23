"""通知：產生端只寫入 notification_log（outbox），發送器依靜音時段與重試規則交給管道送出。"""

import json
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Protocol
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import Select, delete, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import NotificationLog, NotificationSettings

MAX_RETRIES = 5
RETENTION = timedelta(days=90)


# 與管道無關的通知事件；格式化交給各管道。
@dataclass(frozen=True)
class NotificationEvent:
    event_type: str
    title: str
    body: str
    link: str | None = None


# 管道發送失敗；訊息必須不含 Token 等機密，因為會寫入發送紀錄。
class ChannelError(Exception):
    pass


class Channel(Protocol):
    # 送出一則通知，失敗時拋出 ChannelError。
    def send(self, log: NotificationLog) -> None: ...


# Telegram Bot API 管道；Token 只存在記憶體，錯誤訊息刻意不帶 URL（URL 內含 Token）。
class TelegramChannel:
    def __init__(
        self,
        token: str,
        chat_id: str,
        api_base: str,
        base_url: str,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._url = f"{api_base.rstrip('/')}/bot{token}/sendMessage"
        self._chat_id = chat_id
        self._base_url = base_url.rstrip("/")
        self._transport = transport

    # 組成訊息文字：標題、內容，有連結且設定了系統網址時附上完整連結。
    def format(self, log: NotificationLog) -> str:
        lines = [log.title, log.body]
        if log.link and self._base_url:
            lines.append(f"{self._base_url}{log.link}")
        return "\n".join(line for line in lines if line)

    # 呼叫 sendMessage；網路錯誤與 Telegram 回報的錯誤都轉為 ChannelError。
    def send(self, log: NotificationLog) -> None:
        payload = {
            "chat_id": self._chat_id,
            "text": self.format(log),
            "disable_web_page_preview": True,
        }
        try:
            with httpx.Client(timeout=10, transport=self._transport) as client:
                response = client.post(self._url, json=payload)
        except httpx.HTTPError as exc:
            raise ChannelError(f"連線 Telegram 失敗（{type(exc).__name__}）") from None
        if response.status_code != 200:
            description = _telegram_description(response)
            raise ChannelError(f"Telegram 回應 {response.status_code}：{description}")


# 讀取 Telegram 錯誤說明；回應不是 JSON 時只回報狀態碼。
def _telegram_description(response: httpx.Response) -> str:
    try:
        return str(response.json().get("description", ""))
    except ValueError:
        return ""


# 端對端測試用管道：把通知以 JSON 行附加到檔案，供測試檢查。
class FileChannel:
    def __init__(self, path: Path) -> None:
        self._path = path

    # 附加一行 JSON 紀錄。
    def send(self, log: NotificationLog) -> None:
        record = {"event_type": log.event_type, "title": log.title, "body": log.body}
        with self._path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")


# 依環境設定建立管道；Telegram 未設定 Token 或 Chat ID 時回傳 None（管道未設定）。
def build_channel(settings: Settings) -> Channel | None:
    if settings.notify_fixture is not None:
        return FileChannel(settings.notify_fixture)
    token = settings.telegram_bot_token
    if token is None or not token.get_secret_value() or not settings.telegram_chat_id:
        return None
    return TelegramChannel(
        token.get_secret_value(),
        settings.telegram_chat_id,
        settings.telegram_api_base,
        settings.base_url,
    )


# 產生端呼叫：寫入一筆待發送通知，由發送器稍後處理。
def enqueue(db: Session, event: NotificationEvent, now: datetime) -> NotificationLog:
    log = NotificationLog(
        event_type=event.event_type,
        title=event.title,
        body=event.body,
        link=event.link,
        created_at=now,
        next_attempt_at=now,
        status="pending",
    )
    db.add(log)
    return log


# 取得單列通知設定。
def get_settings(db: Session) -> NotificationSettings:
    return db.get(NotificationSettings, 1)


# 判斷現在是否在靜音時段內；起訖相同或未設定視為無靜音，起大於訖代表跨午夜。
def in_quiet_hours(settings: NotificationSettings, now: datetime, tz: ZoneInfo) -> bool:
    if not settings.quiet_start or not settings.quiet_end:
        return False
    start = time.fromisoformat(settings.quiet_start)
    end = time.fromisoformat(settings.quiet_end)
    if start == end:
        return False
    local = now.astimezone(tz).time()
    if start < end:
        return start <= local < end
    return local >= start or local < end


# 嘗試發送一筆通知並更新狀態；失敗依 1、2、4、8、16 分鐘延後重試，第 5 次重試仍失敗即標記失敗。
def _attempt(log: NotificationLog, channel: Channel | None, now: datetime) -> None:
    if channel is None:
        log.status = "unconfigured"
        return
    try:
        channel.send(log)
    except ChannelError as exc:
        log.last_error = str(exc)
        if log.retries >= MAX_RETRIES:
            log.status = "failed"
            return
        log.next_attempt_at = now + timedelta(minutes=2**log.retries)
        log.retries += 1
        return
    log.status = "sent"
    log.sent_at = now


# 發送器工作：靜音時段內不送（延後而非丟棄），否則依建立順序送出所有到期的待發送通知。
def deliver_due(db: Session, channel: Channel | None, now: datetime, tz: ZoneInfo) -> int:
    if in_quiet_hours(get_settings(db), now, tz):
        return 0
    due = db.scalars(
        select(NotificationLog)
        .where(NotificationLog.status == "pending", NotificationLog.next_attempt_at <= now)
        .order_by(NotificationLog.created_at, NotificationLog.id)
    ).all()
    for log in due:
        _attempt(log, channel, now)
    db.commit()
    return len(due)


# 測試發送：忽略靜音時段立即送出一次（不排入重試），回傳結果紀錄。
def send_test(db: Session, channel: Channel | None, now: datetime) -> NotificationLog:
    log = enqueue(
        db,
        NotificationEvent("test", "HearthIndex 測試通知", "收到這則訊息代表通知設定正確。"),
        now,
    )
    if channel is None:
        log.status = "unconfigured"
    else:
        try:
            channel.send(log)
        except ChannelError as exc:
            log.status = "failed"
            log.last_error = str(exc)
        else:
            log.status = "sent"
            log.sent_at = now
    db.commit()
    return log


# 依狀態與建立時間（含起迄）篩選發送紀錄；首頁的失敗筆數與通知頁明細共用，兩邊口徑才會一致。
def filter_log(
    statement: Select, status: str | None, since: datetime | None, until: datetime | None
) -> Select:
    if status is not None:
        statement = statement.where(NotificationLog.status == status)
    if since is not None:
        statement = statement.where(NotificationLog.created_at >= since)
    if until is not None:
        statement = statement.where(NotificationLog.created_at <= until)
    return statement


# 清除超過保留期限的發送紀錄。
def purge_old(db: Session, now: datetime) -> None:
    db.execute(delete(NotificationLog).where(NotificationLog.created_at < now - RETENTION))
