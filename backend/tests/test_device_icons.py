from tests.helpers import make_device, type_id


def _put(client, device, **changes):
    body = {"name": device["name"], "type_id": device["type_id"], **changes}
    return client.put(f"/api/devices/{device['id']}", json=body)


def test_device_icon_follows_type(client):
    device = make_device(client, "NAS-1", "NAS")
    assert device["icon"] == "nas"
    assert device["icon_override"] is None


def test_override_then_back_to_type(client):
    device = make_device(client, "門鈴", "IoT", icon_override="doorbell")
    assert device["icon"] == "doorbell"
    other = make_device(client, "插座", "IoT")
    assert other["icon"] == "smart_home"
    reverted = _put(client, device, icon_override=None).json()
    assert reverted["icon"] == "smart_home"
    assert reverted["icon_override"] is None


def test_following_icon_changes_with_type(client):
    device = make_device(client, "手機", "行動裝置")
    moved = _put(client, device, type_id=type_id(client, "娛樂")).json()
    assert moved["icon"] == "tv"


def test_override_kept_when_type_changes(client):
    device = make_device(client, "喇叭", "IoT", icon_override="speaker")
    moved = _put(client, device, icon_override="speaker", type_id=type_id(client, "娛樂")).json()
    assert moved["icon"] == "speaker"


def test_unknown_device_icon_is_422(client):
    body = {"name": "X", "type_id": type_id(client, "IoT"), "icon_override": "rocket"}
    response = client.post("/api/devices", json=body)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "icon_override"]


def test_child_and_powered_lists_carry_icon(client):
    ups = make_device(client, "UPS-1", "UPS")
    host = make_device(client, "主機", "Proxmox 主機")
    make_device(client, "VM-1", "虛擬機", installed_in_id=host["id"])
    make_device(client, "NAS-1", "NAS", power_supply="ups", power_source_id=ups["id"])
    children = client.get(f"/api/devices/{host['id']}").json()["children"]
    assert [(c["name"], c["icon"]) for c in children] == [("VM-1", "vm")]
    powered = client.get(f"/api/devices/{ups['id']}").json()["powered_devices"]
    assert [(p["name"], p["icon"]) for p in powered] == [("NAS-1", "nas")]
