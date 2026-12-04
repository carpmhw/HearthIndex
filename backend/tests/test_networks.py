from tests.helpers import make_device, make_interface, type_id


def _home(client):
    return next(n for n in client.get("/api/networks").json() if n["name"] == "家用內網")


def _zone(client, name):
    return next(z for z in _home(client)["zones"] if z["name"] == name)


def _assign(client, interface_id, ip, **fields):
    return client.post(f"/api/interfaces/{interface_id}/ip-assignments", json={"ip": ip, **fields})


def _new_nic(client, name="X", type_name="IoT"):
    device = make_device(client, name, type_name)
    return make_interface(client, device["id"])


def test_default_network_and_zones(client):
    home = _home(client)
    assert home["cidr"] == "192.168.50.0/24"
    zones = {z["name"]: (z["start_ip"], z["end_ip"]) for z in home["zones"]}
    assert zones == {
        "網路與主機": ("192.168.50.2", "192.168.50.49"),
        "行動": ("192.168.50.50", "192.168.50.99"),
        "IoT": ("192.168.50.100", "192.168.50.149"),
        "娛樂": ("192.168.50.150", "192.168.50.199"),
    }
    assert _zone(client, "行動")["device_type_names"] == ["行動裝置"]
    assert "NAS" in _zone(client, "網路與主機")["device_type_names"]


def test_cidr_with_host_bits_suggests_fix(client):
    response = client.post("/api/networks", json={"name": "N", "cidr": "192.168.60.10/24"})
    assert response.status_code == 422
    assert "192.168.60.0/24" in response.json()["detail"]["message"]


def test_overlapping_network_conflicts(client):
    response = client.post("/api/networks", json={"name": "N", "cidr": "192.168.50.128/25"})
    assert response.status_code == 409


def test_zone_outside_network_is_422(client):
    body = {"name": "Z", "start_ip": "192.168.50.200", "end_ip": "192.168.51.44"}
    assert client.post(f"/api/networks/{_home(client)['id']}/zones", json=body).status_code == 422


def test_zone_cannot_include_broadcast(client):
    body = {"name": "Z", "start_ip": "192.168.50.200", "end_ip": "192.168.50.255"}
    assert client.post(f"/api/networks/{_home(client)['id']}/zones", json=body).status_code == 422


def test_overlapping_zone_conflicts(client):
    body = {"name": "Z", "start_ip": "192.168.50.90", "end_ip": "192.168.50.120"}
    assert client.post(f"/api/networks/{_home(client)['id']}/zones", json=body).status_code == 409


def test_type_mapped_to_one_zone_per_network(client):
    body = {
        "name": "Z",
        "start_ip": "192.168.50.200",
        "end_ip": "192.168.50.210",
        "device_type_ids": [type_id(client, "行動裝置")],
    }
    response = client.post(f"/api/networks/{_home(client)['id']}/zones", json=body)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "type_already_zoned"


def test_ip_outside_selected_network_is_422(client):
    nic = _new_nic(client)
    response = _assign(client, nic["id"], "192.168.1.20", network_id=_home(client)["id"])
    assert response.status_code == 422


def test_ip_network_auto_resolved(client):
    nic = _new_nic(client)
    response = _assign(client, nic["id"], "192.168.50.60")
    assert response.status_code == 201
    assert response.json()["network_name"] == "家用內網"
    assert _assign(client, _new_nic(client, "Y")["id"], "10.0.0.5").status_code == 422


def test_network_and_broadcast_addresses_rejected(client):
    nic = _new_nic(client)
    assert _assign(client, nic["id"], "192.168.50.0").status_code == 422
    assert _assign(client, nic["id"], "192.168.50.255").status_code == 422


def test_duplicate_ip_names_owner(client):
    nas_nic = _new_nic(client, "NAS-1", "NAS")
    _assign(client, nas_nic["id"], "192.168.50.10")
    response = _assign(client, _new_nic(client, "迷你主機", "迷你主機")["id"], "192.168.50.10")
    assert response.status_code == 409
    assert "NAS-1" in response.json()["detail"]["message"]


def test_one_assignment_per_interface_per_network(client):
    nic = _new_nic(client)
    _assign(client, nic["id"], "192.168.50.101")
    assert _assign(client, nic["id"], "192.168.50.102").status_code == 409


def test_check_ip_reports_conflict(client):
    nic = _new_nic(client, "NAS-1", "NAS")
    _assign(client, nic["id"], "192.168.50.10")
    result = client.get("/api/ip-assignments/check", params={"ip": "192.168.50.10"}).json()
    assert result["conflict"]["device_name"] == "NAS-1"
    assert result["zone_name"] == "網路與主機"


def test_suggest_next_ip_for_mobile(client):
    for ip in ["192.168.50.50", "192.168.50.51", "192.168.50.53"]:
        _assign(client, _new_nic(client, ip, "行動裝置")["id"], ip)
    result = client.get("/api/ip-suggestions", params={"type_id": type_id(client, "行動裝置")})
    assert result.json()["ip"] == "192.168.50.52"
    assert result.json()["zone_name"] == "行動"


def test_suggest_reports_full_zone(client):
    zone = _zone(client, "IoT")
    body = {
        "name": "IoT",
        "start_ip": "192.168.50.100",
        "end_ip": "192.168.50.101",
        "device_type_ids": zone["device_type_ids"],
    }
    client.put(f"/api/zones/{zone['id']}", json=body)
    _assign(client, _new_nic(client, "a")["id"], "192.168.50.100")
    _assign(client, _new_nic(client, "b")["id"], "192.168.50.101")
    response = client.get("/api/ip-suggestions", params={"type_id": type_id(client, "IoT")})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "zone_full"


def test_suggest_requires_zone_for_unmapped_type(client):
    unmapped = client.post(
        "/api/device-types", json={"category_id": 1, "name": "未分區類型"}
    ).json()
    response = client.get("/api/ip-suggestions", params={"type_id": unmapped["id"]})
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "zone_required"


def test_zone_warning_when_outside_expected_zone(client):
    nic = _new_nic(client, "手機", "行動裝置")
    response = _assign(client, nic["id"], "192.168.50.120")
    assert response.status_code == 201
    assert response.json()["zone_warning"] == "不在建議分區（行動 .50–.99）"


def test_zone_warning_absent_when_in_expected_zone(client):
    nic = _new_nic(client, "手機", "行動裝置")
    assert _assign(client, nic["id"], "192.168.50.60").json()["zone_warning"] is None


def test_search_device_by_ip(client):
    nic = _new_nic(client, "插座", "IoT")
    _assign(client, nic["id"], "192.168.50.123")
    names = [d["name"] for d in client.get("/api/devices", params={"q": "50.123"}).json()]
    assert names == ["插座"]


def test_network_with_assignments_cannot_be_deleted(client):
    _assign(client, _new_nic(client)["id"], "192.168.50.101")
    assert client.delete(f"/api/networks/{_home(client)['id']}").status_code == 409
