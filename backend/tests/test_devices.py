import pytest

from tests.helpers import make_device, type_id


def test_create_with_name_and_type_only(client):
    device = make_device(client, "客廳電視", "娛樂")
    assert device["status"] == "active"
    assert device["confidence"] == "unknown"
    assert device["purchase_date"] is None


def test_missing_type_is_422(client):
    assert client.post("/api/devices", json={"name": "X"}).status_code == 422


def test_invalid_status_is_422(client):
    body = {"name": "X", "type_id": type_id(client, "IoT"), "status": "報廢"}
    assert client.post("/api/devices", json=body).status_code == 422


def test_year_precision_stores_first_day(client):
    device = make_device(
        client, "舊 NAS", "NAS", purchase_date="2019-07-15", purchase_date_precision="year"
    )
    assert device["purchase_date"] == "2019-01-01"
    assert device["purchase_date_precision"] == "year"


def test_unknown_precision_drops_date(client):
    device = make_device(client, "X", purchase_date="2019-07-15", purchase_date_precision="unknown")
    assert device["purchase_date"] is None


def test_precision_without_date_is_422(client):
    body = {"name": "X", "type_id": type_id(client, "IoT"), "purchase_date_precision": "day"}
    assert client.post("/api/devices", json=body).status_code == 422


def test_number_attribute_rejects_text(client):
    body = {"name": "NAS-1", "type_id": type_id(client, "NAS"), "attributes": {"bay_count": "四"}}
    response = client.post("/api/devices", json=body)
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "attributes.bay_count"


def test_unknown_attribute_keys_are_preserved(client):
    device = make_device(client, "NAS-1", "NAS", attributes={"bay_count": 4, "legacy": "x"})
    assert device["attributes"] == {"bay_count": 4, "legacy": "x"}


def test_removed_field_value_still_visible(client):
    device = make_device(client, "NAS-1", "NAS", attributes={"bay_count": 4})
    nas = next(t for t in client.get("/api/device-types").json() if t["name"] == "NAS")
    nas["field_definitions"] = [f for f in nas["field_definitions"] if f["key"] != "bay_count"]
    client.put(f"/api/device-types/{nas['id']}", json=nas)
    assert client.get(f"/api/devices/{device['id']}").json()["attributes"]["bay_count"] == 4


def test_disk_installed_in_nas(client):
    nas = make_device(client, "NAS-1", "NAS")
    disk = make_device(client, "硬碟 A", "硬碟", installed_in_id=nas["id"])
    assert disk["installed_in"] == {"id": nas["id"], "name": "NAS-1"}
    detail = client.get(f"/api/devices/{nas['id']}").json()
    assert [c["name"] for c in detail["children"]] == ["硬碟 A"]
    assert client.get(f"/api/devices/{disk['id']}").json()["parent_chain"][0]["name"] == "NAS-1"


def test_installation_cycle_rejected(client):
    host = make_device(client, "Proxmox-1", "Proxmox 主機")
    vm = make_device(client, "VM-1", "虛擬機", installed_in_id=host["id"])
    body = {"name": "Proxmox-1", "type_id": host["type_id"], "installed_in_id": vm["id"]}
    response = client.put(f"/api/devices/{host['id']}", json=body)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "installation_cycle"


def test_self_reference_rejected(client):
    ups = make_device(client, "UPS-1", "UPS")
    body = {
        "name": "UPS-1",
        "type_id": ups["type_id"],
        "power_supply": "ups",
        "power_source_id": ups["id"],
    }
    response = client.put(f"/api/devices/{ups['id']}", json=body)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "self_reference"


def test_power_supply_defaults_to_unknown(client):
    assert make_device(client, "路由器", "路由器")["power_supply"] == "unknown"


def test_invalid_power_supply_is_422(client):
    body = {"name": "路由器", "type_id": type_id(client, "路由器"), "power_supply": "solar"}
    assert client.post("/api/devices", json=body).status_code == 422


def test_mains_and_battery_without_device(client):
    router = make_device(client, "路由器", "路由器", power_supply="mains")
    assert router["power_supply"] == "mains"
    assert router["power_source"] is None
    assert make_device(client, "門鈴", "IoT", power_supply="battery")["power_supply"] == "battery"


def test_ups_without_device_is_allowed(client):
    nas = make_device(client, "NAS-1", "NAS", power_supply="ups")
    assert nas["power_supply"] == "ups"
    assert nas["power_source"] is None


def test_power_source_requires_ups_supply(client):
    ups = make_device(client, "UPS-1", "UPS")
    for supply in ("battery", "mains", "unknown"):
        body = {
            "name": "NAS-1",
            "type_id": type_id(client, "NAS"),
            "power_supply": supply,
            "power_source_id": ups["id"],
        }
        response = client.post("/api/devices", json=body)
        assert response.status_code == 422, supply
        detail = response.json()["detail"]
        assert detail["code"] == "power_source_requires_ups"
        assert detail["field"] == "power_source_id"


def test_ups_supply_with_device(client):
    ups = make_device(client, "UPS-1", "UPS")
    nas = make_device(client, "NAS-1", "NAS", power_supply="ups", power_source_id=ups["id"])
    assert nas["power_source"]["name"] == "UPS-1"


def test_virtual_device_rejects_own_power(client):
    ups = make_device(client, "UPS-1", "UPS")
    cases = [
        {"power_supply": "ups", "power_source_id": ups["id"]},
        {"power_supply": "ups"},
        {"power_supply": "mains"},
        {"power_supply": "battery"},
        {"power_supply": "unknown", "power_source_id": ups["id"]},
    ]
    for fields in cases:
        body = {"name": "VM-1", "type_id": type_id(client, "虛擬機"), **fields}
        response = client.post("/api/devices", json=body)
        assert response.status_code == 422, fields
        detail = response.json()["detail"]
        assert detail["code"] == "virtual_device_power"
        assert detail["field"] == "power_supply"


def test_virtual_device_update_rejects_power_and_keeps_data(client):
    ups = make_device(client, "UPS-1", "UPS")
    vm = make_device(client, "VM-1", "虛擬機", notes="原備註")
    body = {
        "name": "VM-1",
        "type_id": vm["type_id"],
        "notes": "新備註",
        "power_supply": "ups",
        "power_source_id": ups["id"],
    }
    response = client.put(f"/api/devices/{vm['id']}", json=body)
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "power_supply"
    assert client.get(f"/api/devices/{vm['id']}").json()["notes"] == "原備註"


def test_virtual_device_with_unknown_power_is_ok(client):
    vm = make_device(client, "VM-1", "虛擬機", power_supply="unknown")
    assert (vm["power_supply"], vm["power_source"]) == ("unknown", None)


def test_delete_nas_with_children_conflicts(client):
    nas = make_device(client, "NAS-1", "NAS")
    make_device(client, "硬碟 A", "硬碟", installed_in_id=nas["id"])
    response = client.delete(f"/api/devices/{nas['id']}")
    assert response.status_code == 409
    assert response.json()["detail"]["conflicts"][0]["name"] == "硬碟 A"


def test_delete_ups_powering_devices_conflicts(client):
    ups = make_device(client, "UPS-1", "UPS")
    make_device(client, "NAS-1", "NAS", power_supply="ups", power_source_id=ups["id"])
    assert client.delete(f"/api/devices/{ups['id']}").status_code == 409


def test_delete_device_removes_interfaces(client):
    phone = make_device(client, "手機", "行動裝置")
    client.post(f"/api/devices/{phone['id']}/interfaces", json={"mac": "A4:83:E7:12:34:56"})
    assert client.delete(f"/api/devices/{phone['id']}").status_code == 204
    assert client.get(f"/api/devices/{phone['id']}").status_code == 404
    other = make_device(client, "平板", "行動裝置")
    reused = client.post(
        f"/api/devices/{other['id']}/interfaces", json={"mac": "A4:83:E7:12:34:56"}
    )
    assert reused.status_code == 201


def _names(client, **params):
    return [d["name"] for d in client.get("/api/devices", params=params).json()]


def test_search_by_mac_fragment_ignores_separators(client):
    phone = make_device(client, "手機", "行動裝置")
    make_device(client, "電視", "娛樂")
    client.post(f"/api/devices/{phone['id']}/interfaces", json={"mac": "A4:83:E7:12:34:56"})
    assert _names(client, q="a4:83") == ["手機"]
    assert _names(client, q="a4-83-e7") == ["手機"]


def test_search_by_name_model_serial_notes(client):
    make_device(client, "客廳電視", "娛樂", model="KD-55", serial_number="SN123", notes="壁掛")
    assert _names(client, q="kd-55") == ["客廳電視"]
    assert _names(client, q="sn123") == ["客廳電視"]
    assert _names(client, q="壁掛") == ["客廳電視"]
    assert _names(client, q="不存在") == []


def test_filters_combine(client):
    make_device(client, "電視", "娛樂", location="客廳")
    make_device(client, "插座", "IoT", location="客廳")
    make_device(client, "燈", "IoT", location="臥室")
    assert _names(client, type_id=type_id(client, "IoT"), location="客廳") == ["插座"]
    assert sorted(_names(client, location="客廳")) == ["插座", "電視"]


def test_retired_hidden_by_default(client):
    make_device(client, "舊手機", "行動裝置", status="retired")
    make_device(client, "新手機", "行動裝置")
    assert _names(client) == ["新手機"]
    assert sorted(_names(client, include_inactive=True)) == ["新手機", "舊手機"]
    assert _names(client, status="retired") == ["舊手機"]


def _pending(client):
    return {d["name"]: d["missing"] for d in client.get("/api/devices/pending").json()}


@pytest.mark.parametrize("reason", ["none", "unavailable"])
def test_unavailable_roundtrip(client, reason):
    device = make_device(
        client, "舊 NAS", "NAS", serial_number_reason=reason, purchase_date_unavailable=True
    )
    url = f"/api/devices/{device['id']}"
    saved = client.get(url).json()
    assert saved["serial_number_reason"] == reason
    assert saved["purchase_date_unavailable"] is True
    assert saved["serial_number"] is saved["purchase_date"] is None
    body = {
        "name": "舊 NAS",
        "type_id": type_id(client, "NAS"),
        "serial_number": "ABC123",
        "purchase_date_precision": "year",
        "purchase_date": "2019-03-05",
        "serial_number_reason": None,
        "purchase_date_unavailable": False,
    }
    assert client.put(url, json=body).status_code == 200
    saved = client.get(url).json()
    assert saved["serial_number_reason"] is None
    assert saved["purchase_date_unavailable"] is False
    assert saved["serial_number"] == "ABC123"
    assert saved["purchase_date"] == "2019-01-01"


def test_invalid_serial_number_reason(client):
    body = {"name": "舊設備", "type_id": type_id(client, "IoT"), "serial_number_reason": "invalid"}
    response = client.post("/api/devices", json=body)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "serial_number_reason"]


@pytest.mark.parametrize(
    "fields,field",
    [
        ({"serial_number_reason": "none", "serial_number": "ABC"}, "serial_number_reason"),
        (
            {"purchase_date_unavailable": True, "purchase_date": "2019-01-01"},
            "purchase_date_unavailable",
        ),
        (
            {"purchase_date_unavailable": True, "purchase_date_precision": "year"},
            "purchase_date_unavailable",
        ),
    ],
)
def test_unavailable_conflict(client, fields, field):
    device = make_device(client, "原名")
    url = f"/api/devices/{device['id']}"
    response = client.put(url, json={"name": "修改", "type_id": type_id(client, "IoT"), **fields})
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == field
    assert client.get(url).json()["name"] == "原名"


def test_pending_unavailable(client):
    device = make_device(client, "舊 NAS", "NAS", confidence="confirmed")
    url = f"/api/devices/{device['id']}"
    body = {"name": "舊 NAS", "type_id": type_id(client, "NAS"), "confidence": "confirmed"}
    for changes, expected in [
        ({"purchase_date_unavailable": True}, ["serial_number"]),
        ({"serial_number_reason": "none"}, []),
        ({"confidence": "estimated"}, ["confidence"]),
        ({"confidence": "unknown"}, ["confidence"]),
        ({"confidence": "confirmed", "purchase_date_unavailable": False}, ["purchase_date"]),
    ]:
        body.update(changes)
        assert client.put(url, json=body).status_code == 200
        assert client.get(url).json()["missing"] == expected
        assert _pending(client) == ({"舊 NAS": expected} if expected else {})


def test_pending_lists_missing_serial(client):
    make_device(
        client,
        "路由器",
        "路由器",
        confidence="confirmed",
        purchase_date="2022-01-01",
        purchase_date_precision="day",
    )
    assert _pending(client) == {"路由器": ["serial_number"]}


def test_pending_skips_virtual_machine_purchase_data(client):
    make_device(client, "VM-1", "虛擬機", confidence="confirmed")
    assert _pending(client) == {}


def test_pending_excludes_complete_and_retired(client):
    make_device(
        client,
        "完整",
        "NAS",
        confidence="confirmed",
        serial_number="S1",
        purchase_date="2022-01-01",
        purchase_date_precision="day",
    )
    make_device(client, "淘汰", "NAS", status="retired")
    assert _pending(client) == {}


def test_pending_lists_estimated_confidence(client):
    make_device(client, "VM-2", "虛擬機", confidence="estimated")
    assert _pending(client) == {"VM-2": ["confidence"]}


def _inherited(client, device_id):
    return client.get(f"/api/devices/{device_id}").json()["inherited_power"]


def test_physical_device_has_no_inherited_power(client):
    nas = make_device(client, "NAS-1", "NAS", power_supply="mains")
    assert _inherited(client, nas["id"]) is None


def test_vm_follows_physical_host_power(client):
    ups = make_device(client, "UPS-1", "UPS")
    host = make_device(
        client, "Proxmox-1", "Proxmox 主機", power_supply="ups", power_source_id=ups["id"]
    )
    vm = make_device(client, "VM-1", "虛擬機", installed_in_id=host["id"])
    assert _inherited(client, vm["id"]) == {
        "kind": "host",
        "host": {"id": host["id"], "name": "Proxmox-1"},
        "power_supply": "ups",
        "power_source": {"id": ups["id"], "name": "UPS-1"},
    }


def test_nested_virtual_devices_follow_first_physical_ancestor(client):
    host = make_device(client, "Proxmox-1", "Proxmox 主機", power_supply="mains")
    vm = make_device(client, "VM-1", "虛擬機", installed_in_id=host["id"])
    lxc = make_device(client, "LXC-1", "LXC 容器", installed_in_id=vm["id"])
    inherited = _inherited(client, lxc["id"])
    assert (
        inherited["kind"],
        inherited["host"]["name"],
        inherited["power_supply"],
        inherited["power_source"],
    ) == (
        "host",
        "Proxmox-1",
        "mains",
        None,
    )


def test_inherited_power_reflects_host_changes(client):
    ups = make_device(client, "UPS-1", "UPS")
    host = make_device(client, "Proxmox-1", "Proxmox 主機", power_supply="mains")
    vm = make_device(client, "VM-1", "虛擬機", installed_in_id=host["id"])
    body = {
        "name": "Proxmox-1",
        "type_id": host["type_id"],
        "power_supply": "ups",
        "power_source_id": ups["id"],
    }
    assert client.put(f"/api/devices/{host['id']}", json=body).status_code == 200
    inherited = _inherited(client, vm["id"])
    assert (inherited["power_supply"], inherited["power_source"]["name"]) == ("ups", "UPS-1")


def test_vps_on_cloud_provider_is_provided_by_top_ancestor(client):
    provider = make_device(client, "Linode", "雲端廠商")
    vps = make_device(client, "VPS-1", "VPS", installed_in_id=provider["id"])
    assert _inherited(client, vps["id"]) == {
        "kind": "provider",
        "host": {"id": provider["id"], "name": "Linode"},
        "power_supply": None,
        "power_source": None,
    }


def test_virtual_device_without_host(client):
    vm = make_device(client, "VM-1", "虛擬機")
    assert _inherited(client, vm["id"]) == {
        "kind": "none",
        "host": None,
        "power_supply": None,
        "power_source": None,
    }
