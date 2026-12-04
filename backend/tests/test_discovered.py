import json
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import NotificationLog
from tests.helpers import make_device, make_interface, type_id

UNKNOWN = ("192.168.50.201", "3C:22:FB:00:11:22")


@pytest.fixture
def seen(app_settings, tmp_path: Path):
    path = tmp_path / "scan.json"
    app_settings.scanner_fixture = path

    def write(*hosts: tuple[str, str]) -> None:
        path.write_text(json.dumps([{"ip": ip, "mac": mac} for ip, mac in hosts]))

    write()
    return write


def _pending(client, status="pending"):
    return client.get("/api/discovered-hosts", params={"status": status}).json()


def _notifications(client) -> int:
    with Session(client.app.state.engine) as db:
        return db.scalar(
            select(func.count())
            .select_from(NotificationLog)
            .where(NotificationLog.event_type == "new_device")
        )


def test_unknown_device_enters_pending_once(client, seen):
    seen(UNKNOWN)
    client.post("/api/scan/run")
    seen(("192.168.50.205", UNKNOWN[1]))
    client.post("/api/scan/run")
    [host] = _pending(client)
    assert host["mac"] == UNKNOWN[1]
    assert host["last_ip"] == "192.168.50.205"
    assert host["first_seen_at"] == host["last_seen_at"]  # 假時鐘未前進
    assert _notifications(client) == 1


def test_ignore_and_unignore_do_not_renotify(client, seen):
    seen(UNKNOWN)
    client.post("/api/scan/run")
    host = _pending(client)[0]
    client.post(f"/api/discovered-hosts/{host['id']}/ignore")
    assert _pending(client) == []
    assert [h["mac"] for h in _pending(client, "ignored")] == [UNKNOWN[1]]
    client.post("/api/scan/run")
    client.post(f"/api/discovered-hosts/{host['id']}/unignore")
    client.post("/api/scan/run")
    assert _notifications(client) == 1
    assert len(_pending(client)) == 1


def test_register_as_new_device(client, seen):
    seen(UNKNOWN)
    client.post("/api/scan/run")
    host = _pending(client)[0]
    body = {"device": {"name": "智慧插座", "type_id": type_id(client, "IoT")}, "create_ip": True}
    result = client.post(f"/api/discovered-hosts/{host['id']}/register", json=body).json()
    assert result["status"] == "bound"
    assert result["device_name"] == "智慧插座"
    device = client.get(f"/api/devices/{result['device_id']}").json()
    nic = device["interfaces"][0]
    assert nic["mac"] == UNKNOWN[1]
    assert nic["ip_assignments"][0]["ip"] == UNKNOWN[0]
    assert _pending(client) == []


def test_phone_changed_mac_replaces_interface_mac(client, seen):
    phone = make_device(client, "手機 A", "行動裝置")
    nic = make_interface(client, phone["id"], mac="A4:83:E7:12:34:56")
    seen(("192.168.50.52", "DA:A1:19:00:00:01"))
    client.post("/api/scan/run")
    host = _pending(client)[0]
    assert host["is_private_mac"] is True
    body = {"device_id": phone["id"], "interface_id": nic["id"]}
    result = client.post(f"/api/discovered-hosts/{host['id']}/bind", json=body).json()
    assert result["status"] == "bound"
    detail = client.get(f"/api/devices/{phone['id']}").json()
    assert [i["mac"] for i in detail["interfaces"]] == ["DA:A1:19:00:00:01"]
    assert detail["interfaces"][0]["is_private_mac"] is True


def test_bind_as_new_interface(client, seen):
    nas = make_device(client, "NAS-1", "NAS")
    make_interface(client, nas["id"], mac="00:11:32:00:00:06")
    seen(("192.168.50.11", "00:11:32:00:00:07"))
    client.post("/api/scan/run")
    host = _pending(client)[0]
    client.post(f"/api/discovered-hosts/{host['id']}/bind", json={"device_id": nas["id"]})
    detail = client.get(f"/api/devices/{nas['id']}").json()
    assert [i["mac"] for i in detail["interfaces"]] == ["00:11:32:00:00:06", "00:11:32:00:00:07"]


def test_bind_rejects_interface_of_other_device(client, seen):
    a = make_device(client, "A")
    b = make_device(client, "B")
    nic_b = make_interface(client, b["id"])
    seen(UNKNOWN)
    client.post("/api/scan/run")
    host = _pending(client)[0]
    body = {"device_id": a["id"], "interface_id": nic_b["id"]}
    assert client.post(f"/api/discovered-hosts/{host['id']}/bind", json=body).status_code == 422


def test_manual_registration_auto_closes_pending(client, seen):
    seen(UNKNOWN)
    client.post("/api/scan/run")
    device = make_device(client, "插座")
    make_interface(client, device["id"], mac=UNKNOWN[1].lower())
    assert _pending(client) == []
    [bound] = _pending(client, "bound")
    assert bound["device_name"] == "插座"


def test_handled_item_cannot_be_registered_again(client, seen):
    seen(UNKNOWN)
    client.post("/api/scan/run")
    host = _pending(client)[0]
    client.post(f"/api/discovered-hosts/{host['id']}/ignore")
    body = {"device": {"name": "X", "type_id": type_id(client, "IoT")}}
    assert client.post(f"/api/discovered-hosts/{host['id']}/register", json=body).status_code == 409
