from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import NotificationLog, ReminderCheckRun
from tests.helpers import make_device

# conftest 的假時鐘：2026-12-04 10:00 台北時間
TODAY = date(2026, 12, 4)


def _renewal(client, **fields):
    body = {"name": "example.com", "kind": "domain", "due_date": "2027-05-01", **fields}
    response = client.post("/api/renewals", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _check(client) -> int:
    return client.app.state.runtime.daily_check()


def _messages(client) -> list[tuple[str, str]]:
    with Session(client.app.state.engine) as db:
        rows = db.scalars(select(NotificationLog).where(NotificationLog.event_type == "reminder"))
        return [(r.title, r.body) for r in rows]


def _in(days: int) -> str:
    return (TODAY + timedelta(days=days)).isoformat()


# ── 到期項目 ──


def test_domain_defaults_to_30_and_7(client):
    assert _renewal(client)["reminder_days"] == [30, 7]


def test_vps_defaults_to_14_and_3(client):
    assert _renewal(client, kind="vps", name="Linode")["reminder_days"] == [14, 3]


def test_due_date_required(client):
    response = client.post("/api/renewals", json={"name": "x", "kind": "domain"})
    assert response.status_code == 422


def test_invalid_reminder_days(client):
    assert (
        client.post(
            "/api/renewals",
            json={"name": "x", "kind": "domain", "due_date": "2027-01-01", "reminder_days": [0]},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/renewals",
            json={"name": "x", "kind": "domain", "due_date": "2027-01-01", "reminder_days": [7, 7]},
        ).status_code
        == 422
    )


def test_list_sorted_with_days_left(client):
    _renewal(client, name="later", due_date=_in(30))
    _renewal(client, name="expired", kind="certificate", due_date=_in(-3))
    items = client.get("/api/renewals").json()
    assert [(i["name"], i["days_left"]) for i in items] == [("expired", -3), ("later", 30)]
    certs = client.get("/api/renewals", params={"kind": "certificate"}).json()
    assert [i["name"] for i in certs] == ["expired"]


def test_device_page_lists_renewal_and_blocks_delete(client):
    vps = make_device(client, "VPS-1", "VPS")
    _renewal(client, name="Linode 月費", kind="vps", device_id=vps["id"])
    detail = client.get(f"/api/devices/{vps['id']}").json()
    assert [r["name"] for r in detail["renewals"]] == ["Linode 月費"]
    response = client.delete(f"/api/devices/{vps['id']}")
    assert response.status_code == 409
    assert "Linode 月費" in response.json()["detail"]["message"]


# ── 到期事件與每日檢查 ──


def test_ups_battery_due_after_three_years(client):
    make_device(client, "UPS-1", "UPS", attributes={"battery_replaced_on": "2024-03-01"})
    client.put(
        "/api/reminders/settings",
        json={
            "warranty_days": [30],
            "battery_days": [120],
            "battery_life_years": 3,
            "daily_check_time": "09:00",
        },
    )
    items = client.get("/api/reminders/upcoming").json()
    assert items == []  # 2027-03-01 超過 60 天
    _check(client)
    assert _messages(client) == [("UPS 電池更換到期提醒：UPS-1", "2027-03-01 到期，剩 87 天")]


def test_retired_device_warranty_ignored(client):
    make_device(client, "舊 NAS", "NAS", status="retired", warranty_expires_on=_in(7))
    _check(client)
    assert _messages(client) == []


def test_vps_threshold_14_sends_once(client):
    _renewal(client, name="Linode", kind="vps", due_date=_in(14))
    assert _check(client) == 1
    assert _messages(client) == [("VPS到期提醒：Linode", f"{_in(14)} 到期，剩 14 天")]
    client.app.state.runtime.clock.advance(timedelta(days=1))
    assert _check(client) == 0


def test_only_most_urgent_threshold_sent(client, clock):
    _renewal(client, due_date=_in(5))
    _check(client)
    assert _messages(client) == [("網域到期提醒：example.com", f"{_in(5)} 到期，剩 5 天")]
    clock.advance(timedelta(days=1))
    assert _check(client) == 0


def test_next_threshold_sent_later(client, clock):
    _renewal(client, name="Linode", kind="vps", due_date=_in(14))
    _check(client)
    clock.advance(timedelta(days=11))
    assert _check(client) == 1
    assert _messages(client)[-1][1].endswith("剩 3 天")


def test_auto_renew_labelled(client):
    _renewal(client, due_date=_in(7), auto_renew=True)
    _check(client)
    assert "自動續約" in _messages(client)[0][1]


def test_ack_stops_and_new_due_date_resets(client, clock):
    item = _renewal(client, due_date=_in(20))
    client.post(
        "/api/reminders/ack",
        json={"source_type": "renewal", "source_id": item["id"], "due_date": _in(20)},
    )
    assert _check(client) == 0
    assert client.get("/api/reminders/upcoming").json() == []
    body = {**item, "due_date": _in(400)}
    body.pop("id")
    client.put(
        f"/api/renewals/{item['id']}",
        json={k: body[k] for k in ("name", "kind", "due_date", "reminder_days", "auto_renew")},
    )
    clock.advance(timedelta(days=371))
    assert _check(client) == 1


def test_upcoming_includes_overdue_sorted_and_excludes_far(client):
    _renewal(client, name="憑證", kind="certificate", due_date=_in(-2))
    _renewal(client, name="VPS", kind="vps", due_date=_in(10))
    _renewal(client, name="網域", due_date=_in(90))
    items = client.get("/api/reminders/upcoming").json()
    assert [(i["title"], i["days_left"]) for i in items] == [("憑證", -2), ("VPS", 10)]


def test_warranty_uses_settings_days(client):
    make_device(client, "NAS", "NAS", warranty_expires_on=_in(50))
    _check(client)
    assert _messages(client) == []
    settings = client.get("/api/reminders/settings").json()
    client.put("/api/reminders/settings", json={**settings, "warranty_days": [60, 14]})
    client.app.state.runtime.clock.advance(timedelta(days=1))
    _check(client)
    assert _messages(client)[0][0] == "保固到期提醒：NAS"


def test_catch_up_runs_once_after_check_time(client, clock):
    runtime = client.app.state.runtime
    clock.current = datetime(2026, 12, 4, 0, 30, tzinfo=UTC)  # 08:30 台北，尚未到 09:00
    assert runtime.catch_up() is False
    clock.current = datetime(2026, 12, 4, 2, 30, tzinfo=UTC)  # 10:30 台北
    assert runtime.catch_up() is True
    assert runtime.catch_up() is False
    with Session(client.app.state.engine) as db:
        assert db.get(ReminderCheckRun, TODAY) is not None


def test_settings_validation(client):
    base = client.get("/api/reminders/settings").json()
    assert base == {
        "warranty_days": [30],
        "battery_days": [30],
        "battery_life_years": 3,
        "daily_check_time": "09:00",
    }
    assert (
        client.put("/api/reminders/settings", json={**base, "battery_life_years": 11}).status_code
        == 422
    )
    assert (
        client.put(
            "/api/reminders/settings", json={**base, "daily_check_time": "25:00"}
        ).status_code
        == 422
    )
