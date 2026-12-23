"""首頁設備摘要：範圍與在線判定須和預設設備清單一致，只回傳數量。"""

from datetime import UTC, datetime

from app.models import InterfacePresence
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


def test_requires_login(anon_client):
    assert anon_client.get("/api/home/devices").status_code == 401
