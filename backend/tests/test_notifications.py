import json
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import NotificationLog, NotificationSettings
from app.services import notifications
from app.services.notifications import (
    ChannelError,
    NotificationEvent,
    TelegramChannel,
    deliver_due,
    enqueue,
    in_quiet_hours,
)

TZ = ZoneInfo("Asia/Taipei")
TOKEN = "123456:SECRET-TOKEN"


class RecordingChannel:
    def __init__(self, failures: int = 0):
        self.sent: list[str] = []
        self.failures = failures

    def send(self, log):
        if self.failures:
            self.failures -= 1
            raise ChannelError("網路暫時中斷")
        self.sent.append(log.title)


def _taipei(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 4, hour, minute, tzinfo=TZ).astimezone(UTC)


def _session(client) -> Session:
    return Session(client.app.state.engine)


def test_quiet_hours_cross_midnight():
    settings = NotificationSettings(quiet_start="23:00", quiet_end="07:00")
    assert in_quiet_hours(settings, _taipei(2), TZ)
    assert in_quiet_hours(settings, _taipei(23, 30), TZ)
    assert not in_quiet_hours(settings, _taipei(7), TZ)
    assert not in_quiet_hours(NotificationSettings(), _taipei(2), TZ)


def test_new_device_at_night_is_delayed_until_quiet_ends(client):
    with _session(client) as db:
        db.get(NotificationSettings, 1).quiet_start = "23:00"
        db.get(NotificationSettings, 1).quiet_end = "07:00"
        enqueue(db, NotificationEvent("new_device", "發現新設備", "MAC ..."), _taipei(2))
        db.commit()
        channel = RecordingChannel()
        deliver_due(db, channel, _taipei(2), TZ)
        assert channel.sent == []
        deliver_due(db, channel, _taipei(7, 1), TZ)
        assert channel.sent == ["發現新設備"]


def test_retry_then_success_records_retry_count(client):
    with _session(client) as db:
        log = enqueue(db, NotificationEvent("reminder", "VPS 到期", "..."), _taipei(10))
        db.commit()
        channel = RecordingChannel(failures=1)
        deliver_due(db, channel, _taipei(10), TZ)
        assert log.status == "pending"
        deliver_due(db, channel, _taipei(10) + timedelta(seconds=30), TZ)
        assert log.status == "pending"  # 尚未到 1 分鐘後的重試時間
        deliver_due(db, channel, _taipei(10, 1), TZ)
        assert log.status == "sent"
        assert log.retries == 1


def test_gives_up_after_five_retries(client):
    with _session(client) as db:
        log = enqueue(db, NotificationEvent("reminder", "X", "..."), _taipei(10))
        db.commit()
        channel = RecordingChannel(failures=99)
        now = _taipei(10)
        for _ in range(10):
            deliver_due(db, channel, now, TZ)
            now += timedelta(minutes=20)
        assert log.status == "failed"
        assert log.retries == 5
        assert log.last_error == "網路暫時中斷"


def test_unconfigured_channel_marks_log(client):
    with _session(client) as db:
        log = enqueue(db, NotificationEvent("new_device", "X", "..."), _taipei(10))
        db.commit()
        deliver_due(db, None, _taipei(10), TZ)
        assert log.status == "unconfigured"


def test_telegram_message_format_and_errors_hide_token():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True})

    channel = TelegramChannel(
        TOKEN,
        "42",
        "https://tg.test",
        "http://192.168.50.10:8470",
        transport=httpx.MockTransport(handler),
    )
    log = NotificationLog(title="發現新設備", body="MAC AA:BB", link="/discovered")
    channel.send(log)
    assert requests[0].url.path == f"/bot{TOKEN}/sendMessage"
    payload = json.loads(requests[0].content)
    assert payload["chat_id"] == "42"
    assert payload["text"] == "發現新設備\nMAC AA:BB\nhttp://192.168.50.10:8470/discovered"

    def failing(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    broken = TelegramChannel(
        TOKEN, "42", "https://tg.test", "", transport=httpx.MockTransport(failing)
    )
    try:
        broken.send(log)
    except ChannelError as exc:
        assert TOKEN not in str(exc)
    else:
        raise AssertionError("應拋出 ChannelError")


def test_settings_api_never_returns_token(client):
    client.app.state.runtime.channel = TelegramChannel(TOKEN, "42", "https://tg.test", "")
    body = client.get("/api/notifications/settings").text
    assert TOKEN not in body
    assert json.loads(body)["channel_configured"] is True


def test_update_quiet_hours_validation(client):
    ok = client.put(
        "/api/notifications/settings", json={"quiet_start": "23:00", "quiet_end": "7:00"}
    )
    assert ok.status_code == 422
    ok = client.put(
        "/api/notifications/settings", json={"quiet_start": "23:00", "quiet_end": "07:00"}
    )
    assert ok.json()["quiet_end"] == "07:00"
    half = client.put("/api/notifications/settings", json={"quiet_start": "23:00"})
    assert half.status_code == 422


def test_test_send_ignores_quiet_hours_and_is_logged(client):
    channel = RecordingChannel()
    client.app.state.runtime.channel = channel
    client.put("/api/notifications/settings", json={"quiet_start": "00:00", "quiet_end": "23:59"})
    result = client.post("/api/notifications/test").json()
    assert result["status"] == "sent"
    assert channel.sent == ["HearthIndex 測試通知"]
    log = client.get("/api/notifications/log").json()
    assert log[0]["event_type"] == "test"


def test_test_send_without_channel(client):
    assert client.post("/api/notifications/test").json()["status"] == "unconfigured"


def test_purge_keeps_90_days(client):
    with _session(client) as db:
        enqueue(db, NotificationEvent("x", "old", ""), _taipei(10) - timedelta(days=91))
        enqueue(db, NotificationEvent("x", "new", ""), _taipei(10) - timedelta(days=89))
        db.commit()
        notifications.purge_old(db, _taipei(10))
        db.commit()
        assert [log.title for log in db.scalars(select(NotificationLog))] == ["new"]
