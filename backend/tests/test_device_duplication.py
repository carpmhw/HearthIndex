import sqlite3

import pytest

from tests.helpers import make_device, make_interface, type_id

# 以既有設備為來源建立新設備：本文是使用者確認後的完整 DeviceIn，網卡結構只在勾選時建立。


def _source_with_interfaces(client) -> dict:
    nas = make_device(client, "NAS", "NAS")
    switch = make_device(client, "交換器", "交換器")
    vm = make_device(client, "VM-009", "虛擬機", installed_in_id=nas["id"], notes="同規格")
    wired = make_interface(
        client,
        vm["id"],
        label="eth0",
        connection_type="wired",
        mac="A4:83:E7:00:00:01",
        connected_to_id=switch["id"],
        port="1",
        notes="上聯",
    )
    response = client.post(
        f"/api/interfaces/{wired['id']}/ip-assignments", json={"ip": "192.168.50.31"}
    )
    assert response.status_code == 201, response.text
    make_interface(
        client, vm["id"], label="Wi-Fi 5G", connection_type="5g", mac="A4:83:E7:00:00:02"
    )
    return client.get(f"/api/devices/{vm['id']}").json()


def _body(client, source: dict, **fields) -> dict:
    return {
        "name": "VM-010",
        "type_id": type_id(client, source["type_name"]),
        "installed_in_id": source["installed_in"]["id"],
        "notes": source["notes"],
        **fields,
    }


def _duplicate(client, source_id: int, body: dict, copy_interfaces: bool | None = None):
    params = {} if copy_interfaces is None else {"copy_interfaces": copy_interfaces}
    return client.post(f"/api/devices/{source_id}/duplicate", params=params, json=body)


def test_requires_login(anon_client):
    response = anon_client.post("/api/devices/1/duplicate", json={"name": "x", "type_id": 1})
    assert response.status_code == 401


def test_missing_source_is_404_and_creates_nothing(client):
    before = len(client.get("/api/devices", params={"include_inactive": True}).json())
    response = _duplicate(client, 999, {"name": "新設備", "type_id": type_id(client, "IoT")})
    assert response.status_code == 404
    assert len(client.get("/api/devices", params={"include_inactive": True}).json()) == before


@pytest.mark.parametrize("copy_interfaces", [False, True])
def test_reused_source_id_rejects_stale_form(client, copy_interfaces):
    source = make_device(client, "原設備", "IoT")
    path = f"/api/devices/{source['id']}"
    assert client.delete(path).status_code == 204
    replacement = make_device(client, "替代設備", "IoT")
    assert replacement["id"] == source["id"]
    make_interface(client, replacement["id"], label="其他網卡", connection_type="wired")
    before = client.get(path).json()
    response = client.post(
        f"{path}/duplicate",
        params={"source_created_at": source["created_at"], "copy_interfaces": copy_interfaces},
        json={"name": "原設備-02", "type_id": source["type_id"]},
    )
    assert response.status_code == 404
    assert len(client.get("/api/devices", params={"include_inactive": True}).json()) == 1
    assert client.get(path).json() == before


def test_invalid_body_is_422_and_creates_nothing(client):
    source = _source_with_interfaces(client)
    before = len(client.get("/api/devices", params={"include_inactive": True}).json())
    response = _duplicate(client, source["id"], _body(client, source, name=""), True)
    assert response.status_code == 422
    response = _duplicate(client, source["id"], _body(client, source, type_id=9999), True)
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "type_id"
    assert len(client.get("/api/devices", params={"include_inactive": True}).json()) == before


def test_default_creates_device_without_interfaces(client):
    source = _source_with_interfaces(client)
    response = _duplicate(client, source["id"], _body(client, source, serial_number="SN-NEW"))
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["id"] != source["id"]
    assert created["name"] == "VM-010"
    assert created["serial_number"] == "SN-NEW"
    assert created["installed_in"] == source["installed_in"]
    assert created["interfaces"] == []
    # 來源不變
    assert client.get(f"/api/devices/{source['id']}").json() == source


def test_source_without_interfaces_and_copy_requested(client):
    source = make_device(client, "HDD-99", "IoT")
    body = {"name": "HDD-100", "type_id": type_id(client, "IoT")}
    response = _duplicate(client, source["id"], body, True)
    assert response.status_code == 201, response.text
    assert response.json()["interfaces"] == []


def test_copy_interfaces_keeps_only_label_and_connection_type(client):
    source = _source_with_interfaces(client)
    response = _duplicate(client, source["id"], _body(client, source), True)
    assert response.status_code == 201, response.text
    created = response.json()
    assert [(i["label"], i["connection_type"]) for i in created["interfaces"]] == [
        ("eth0", "wired"),
        ("Wi-Fi 5G", "5g"),
    ]
    source_ids = {i["id"] for i in source["interfaces"]}
    for interface in created["interfaces"]:
        assert interface["id"] not in source_ids
        assert interface["mac"] is None
        assert interface["ip_assignments"] == []
        assert interface["connected_to"] is None
        assert interface["port"] is None
        assert interface["notes"] is None
    # 來源的位址與接線仍屬原設備
    assert client.get(f"/api/devices/{source['id']}").json() == source
    # 其他關聯不複製
    assert created["children"] == []
    assert created["renewals"] == []


# 第二張網卡寫入失敗時，本次新增的設備與網卡全部撤銷；另開連線比對整張表，任何部分提交都會被發現。
def test_failure_rolls_back_everything(client, app_settings):
    source = _source_with_interfaces(client)
    previous = _duplicate(client, source["id"], _body(client, source, name="VM-010"), True).json()

    def snapshot() -> tuple[list, list]:
        with sqlite3.connect(app_settings.database_path) as conn:
            devices = conn.execute("SELECT * FROM devices ORDER BY id").fetchall()
            interfaces = conn.execute("SELECT * FROM interfaces ORDER BY id").fetchall()
        return devices, interfaces

    with sqlite3.connect(app_settings.database_path) as conn:
        conn.execute(
            f"""
            CREATE TRIGGER fail_second_interface BEFORE INSERT ON interfaces
            WHEN NEW.device_id NOT IN ({source["id"]}, {previous["id"]})
              AND (SELECT count(*) FROM interfaces WHERE device_id = NEW.device_id) >= 1
            BEGIN SELECT RAISE(ABORT, 'second interface fails'); END
            """
        )
    before = snapshot()
    with pytest.raises(Exception, match="second interface fails"):
        _duplicate(client, source["id"], _body(client, source, name="VM-011"), True)
    assert snapshot() == before
    assert client.get(f"/api/devices/{source['id']}").json() == source
    assert client.get(f"/api/devices/{previous['id']}").json() == previous
