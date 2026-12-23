"""首頁各來源：設備數量、通知失敗數、位址核對數與近期活動，口徑須和各自的明細頁一致。"""

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete

from app.models import Device, InterfacePresence, NginxSite
from app.services.notifications import NotificationEvent, enqueue
from tests.helpers import make_device, make_interface

SEEN_AT = datetime(2026, 12, 4, tzinfo=UTC)


# 直接寫入掃描狀態；last_ip 預設在掃描範圍（192.168.50.0/24）內
def _presence(client, interface: dict, state: str, last_ip: str = "192.168.50.20") -> None:
    with client.app.state.session_factory() as db:
        db.add(
            InterfacePresence(
                interface_id=interface["id"], state=state, last_ip=last_ip, last_seen_at=SEEN_AT
            )
        )
        db.commit()


def test_empty_database_has_zero_devices(client):
    assert client.get("/api/home/devices").json() == {"total": 0, "online": 0}


def test_counts_default_scope_and_each_device_once(client):
    # 兩張網卡都在線，只算一台
    both = make_device(client, "雙網卡在線")
    for mac in ("10:00:00:00:00:01", "10:00:00:00:00:02"):
        _presence(client, make_interface(client, both["id"], mac=mac), "online")
    # 閒置設備仍在預設範圍；從未掃到的網卡為未知
    idle = make_device(client, "閒置離線", status="idle")
    _presence(client, make_interface(client, idle["id"], mac="10:00:00:00:00:03"), "offline")
    make_device(client, "沒有網卡")
    # 已淘汰與已轉出即使在線也不計入
    for i, status in enumerate(("retired", "transferred")):
        gone = make_device(client, f"離開 {status}", status=status)
        _presence(client, make_interface(client, gone["id"], mac=f"10:00:00:00:01:0{i}"), "online")

    assert client.get("/api/home/devices").json() == {"total": 3, "online": 1}


def test_online_follows_device_list_rules(client):
    # 一在線一離線取最佳者；最後 IP 已離開掃描範圍的在線紀錄視為未知
    mixed = make_device(client, "一上一下")
    _presence(client, make_interface(client, mixed["id"], mac="10:00:00:00:00:01"), "offline")
    _presence(client, make_interface(client, mixed["id"], mac="10:00:00:00:00:02"), "online")
    outside = make_device(client, "範圍外")
    nic = make_interface(client, outside["id"], mac="10:00:00:00:00:03")
    _presence(client, nic, "online", last_ip="10.9.9.9")

    summary = client.get("/api/home/devices").json()
    listed = client.get("/api/devices").json()
    assert summary == {"total": 2, "online": 1}
    assert summary["total"] == len(listed)
    assert summary["online"] == sum(d["online_status"] == "online" for d in listed)


@pytest.mark.parametrize("path", ["devices", "notifications", "address-reviews", "activity"])
def test_requires_login(anon_client, path):
    assert anon_client.get(f"/api/home/{path}").status_code == 401


# 直接寫入一筆指定狀態與建立時間的發送紀錄
def _log(client, title: str, status: str, created_at: datetime, retries: int = 0) -> None:
    with client.app.state.session_factory() as db:
        log = enqueue(db, NotificationEvent("test", title, "內容"), created_at)
        log.status = status
        log.retries = retries
        db.commit()


# 以首頁摘要的起迄與狀態讀取通知明細的一頁
def _failed_page(client, summary: dict, **params) -> list[str]:
    query = {"status": "failed", "since": summary["since"], "until": summary["until"], **params}
    response = client.get("/api/notifications/log", params=query)
    assert response.status_code == 200, response.text
    return [row["title"] for row in response.json()]


def test_failed_notifications_exclude_retrying_unconfigured_and_older(client, clock):
    now = clock.now()
    _log(client, "最終失敗", "failed", now - timedelta(days=1), retries=5)
    _log(client, "待重試", "pending", now - timedelta(days=1), retries=2)
    _log(client, "未設定", "unconfigured", now - timedelta(days=1))
    _log(client, "已送出", "sent", now - timedelta(days=1))
    _log(client, "八天前失敗", "failed", now - timedelta(days=8), retries=5)

    summary = client.get("/api/home/notifications").json()
    assert summary["failed"] == 1
    assert _failed_page(client, summary) == ["最終失敗"]


def test_failed_window_is_exactly_168_hours(client, clock):
    now = clock.now()
    _log(client, "剛好在界線", "failed", now - timedelta(hours=168))
    _log(client, "早一微秒", "failed", now - timedelta(hours=168, microseconds=1))
    _log(client, "現在", "failed", now)

    summary = client.get("/api/home/notifications").json()
    assert datetime.fromisoformat(summary["until"]) == now
    assert datetime.fromisoformat(summary["since"]) == now - timedelta(hours=168)
    assert summary["failed"] == 2
    assert _failed_page(client, summary) == ["現在", "剛好在界線"]


def test_failed_details_page_through_more_than_100(client, clock):
    now = clock.now()
    # 失敗紀錄都比其他紀錄舊：先取最近 100 筆再篩選會漏掉它們
    for i in range(120):
        _log(client, f"失敗 {i}", "failed", now - timedelta(hours=100, minutes=i))
    for i in range(110):
        _log(client, f"成功 {i}", "sent", now - timedelta(minutes=i))

    summary = client.get("/api/home/notifications").json()
    assert summary["failed"] == 120
    # 看過摘要之後才失敗的通知不在統計範圍，明細筆數仍與摘要相同
    clock.advance(timedelta(minutes=5))
    _log(client, "統計後才建立", "failed", clock.now())
    first = _failed_page(client, summary)
    second = _failed_page(client, summary, offset=100)
    assert (len(first), len(second)) == (100, 20)
    assert first + second == [f"失敗 {i}" for i in range(120)]


def test_channel_configured_is_reported_without_secrets(client):
    assert client.get("/api/home/notifications").json()["channel_configured"] is False
    client.app.state.runtime.channel = object()
    summary = client.get("/api/home/notifications").json()
    # 只有設定與否、起迄與筆數，不含 Token、Chat ID 或通知內容
    assert set(summary) == {"channel_configured", "since", "until", "failed"}
    assert summary["channel_configured"] is True


def test_log_filters_are_optional_and_validated(client, clock):
    _log(client, "甲", "sent", clock.now())
    _log(client, "乙", "failed", clock.now())
    titles = [r["title"] for r in client.get("/api/notifications/log").json()]
    assert titles == ["乙", "甲"]
    for params in ({"status": "unknown"}, {"since": "2026-12-01T00:00:00"}, {"offset": -1}):
        assert client.get("/api/notifications/log", params=params).status_code == 422, params


# 建立設備並指定建立時間；設備的建立時間取自系統時間而非測試時鐘，需要直接改寫
def _device_at(client, name: str, created_at: datetime) -> int:
    device_id = make_device(client, name)["id"]
    with client.app.state.session_factory() as db:
        db.get(Device, device_id).created_at = created_at
        db.commit()
    return device_id


# 建立站台並以目前的測試時間存一版設定
def _site_with_snapshot(client, host_id: int, name: str, content: str = "server {}") -> int:
    body = {"host_device_id": host_id, "server_name": name}
    site_id = client.post("/api/nginx-sites", json=body).json()["id"]
    _snapshot(client, f"/api/nginx-sites/{site_id}", content)
    return site_id


def _snapshot(client, path: str, content: str) -> None:
    response = client.post(f"{path}/snapshots", json={"content": content})
    assert response.status_code == 200, response.text


def _activity(client) -> list[tuple[str, str]]:
    return [(a["kind"], a["name"]) for a in client.get("/api/home/activity").json()]


def test_activity_lists_config_version_before_device_and_ignores_scans(
    client, clock, app_settings, tmp_path
):
    host = _device_at(client, "主機", clock.now())
    make_interface(client, host, mac="10:00:00:00:00:01")
    clock.advance(timedelta(minutes=1))
    site = _site_with_snapshot(client, host, "app.example.com")
    before = client.get("/api/home/activity").json()
    assert [(a["kind"], a["name"], a["link"]) for a in before] == [
        ("nginx", "app.example.com", f"/nginx-sites/{site}"),
        ("device", "主機", f"/devices/{host}"),
    ]
    assert datetime.fromisoformat(before[0]["created_at"]) == clock.now()

    clock.advance(timedelta(minutes=1))
    app_settings.scanner_fixture = tmp_path / "scan.json"
    app_settings.scanner_fixture.write_text(
        json.dumps([{"ip": "192.168.50.20", "mac": "10:00:00:00:00:01"}])
    )
    run = client.post("/api/scan/run").json()
    assert (run["error"], run["found_count"]) == (None, 1)
    assert client.get("/api/home/activity").json() == before


def test_activity_breaks_ties_by_kind_then_newest_id_and_keeps_five(client, clock):
    host = _device_at(client, "較舊", clock.now() - timedelta(days=1))
    for name in ("同時甲", "同時乙"):
        _device_at(client, name, clock.now())
    tunnel = client.post(
        "/api/tunnels", json={"name": "home", "connectors": [{"device_id": host}]}
    ).json()
    _snapshot(client, f"/api/tunnels/{tunnel['id']}", "ingress: []")
    _site_with_snapshot(client, host, "a.example.com")
    expected = [
        ("device", "同時乙"),
        ("device", "同時甲"),
        ("nginx", "a.example.com"),
        ("tunnel", "home"),
        ("device", "較舊"),
    ]
    assert _activity(client) == expected
    _site_with_snapshot(client, host, "b.example.com")
    # 同時刻、同種類以較新的紀錄在前；超過五筆時擠掉最舊的
    assert _activity(client) == [*expected[:2], ("nginx", "b.example.com"), *expected[2:4]]


def test_activity_uses_created_time_not_last_edit(client, clock):
    ids = [_device_at(client, f"設備 {i}", clock.now() + timedelta(minutes=i)) for i in range(6)]
    # 編輯最舊的設備只會更新修改時間，不算新的活動
    current = client.get(f"/api/devices/{ids[0]}").json()
    body = {"name": "剛編輯過", "type_id": current["type_id"]}
    assert client.put(f"/api/devices/{ids[0]}", json=body).status_code == 200
    assert _activity(client) == [("device", f"設備 {i}") for i in range(5, 0, -1)]


def test_activity_skips_deleted_owners_and_never_returns_content(client, clock):
    host = _device_at(client, "主機", clock.now())
    clock.advance(timedelta(minutes=1))
    kept = _site_with_snapshot(client, host, "kept.example.com", "server { # 內部備註 }")
    gone = _site_with_snapshot(client, host, "gone.example.com")
    # 直接刪除站台而留下快照，模擬擁有者已不存在的舊紀錄
    with client.app.state.session_factory() as db:
        db.execute(delete(NginxSite).where(NginxSite.id == gone))
        db.commit()

    response = client.get("/api/home/activity")
    assert [a["link"] for a in response.json()] == [f"/nginx-sites/{kept}", f"/devices/{host}"]
    assert all(set(a) == {"kind", "id", "name", "created_at", "link"} for a in response.json())
    assert "內部備註" not in response.text
