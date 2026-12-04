from tests.helpers import make_device, make_interface


def test_nas_with_two_wired_interfaces(client):
    nas = make_device(client, "NAS-1", "NAS")
    make_interface(client, nas["id"], label="eth0", connection_type="wired")
    make_interface(client, nas["id"], label="eth1", connection_type="wired")
    detail = client.get(f"/api/devices/{nas['id']}").json()
    assert [i["label"] for i in detail["interfaces"]] == ["eth0", "eth1"]


def test_mac_normalized_from_various_formats(client):
    device = make_device(client, "X")
    for raw in ["a483e7123456", "a4-83-e7-12-34-56", "a483.e712.3456"]:
        interface = make_interface(client, device["id"], mac=raw)
        assert interface["mac"] == "A4:83:E7:12:34:56"
        client.delete(f"/api/interfaces/{interface['id']}")


def test_invalid_mac_is_422(client):
    device = make_device(client, "X")
    response = client.post(
        f"/api/devices/{device['id']}/interfaces", json={"mac": "A4:83:E7:12:34"}
    )
    assert response.status_code == 422


def test_duplicate_mac_names_owner(client):
    phone = make_device(client, "手機 A", "行動裝置")
    tablet = make_device(client, "平板 B", "行動裝置")
    make_interface(client, phone["id"], mac="A4:83:E7:12:34:56")
    response = client.post(
        f"/api/devices/{tablet['id']}/interfaces", json={"mac": "a4:83:e7:12:34:56"}
    )
    assert response.status_code == 409
    assert "手機 A" in response.json()["detail"]["message"]


def test_updating_own_mac_is_not_conflict(client):
    phone = make_device(client, "手機", "行動裝置")
    interface = make_interface(client, phone["id"], mac="A4:83:E7:12:34:56")
    body = {"mac": "A4:83:E7:12:34:56", "label": "Wi-Fi"}
    assert client.put(f"/api/interfaces/{interface['id']}", json=body).status_code == 200


def test_blank_macs_allowed_multiple_times(client):
    device = make_device(client, "X")
    make_interface(client, device["id"], mac="")
    make_interface(client, device["id"])


def test_private_mac_detection(client):
    device = make_device(client, "X")
    assert make_interface(client, device["id"], mac="DA:A1:19:00:00:01")["is_private_mac"]
    assert not make_interface(client, device["id"], mac="A4:83:E7:12:34:56")["is_private_mac"]


def test_check_mac_endpoint(client):
    device = make_device(client, "手機 A", "行動裝置")
    make_interface(client, device["id"], mac="A4:83:E7:12:34:56")
    result = client.get("/api/interfaces/check-mac", params={"mac": "a483e7123456"}).json()
    assert result["conflict"]["device_name"] == "手機 A"
    assert client.get("/api/interfaces/check-mac", params={"mac": "zz"}).json()["valid"] is False


def test_connected_to_switch_with_port(client):
    switch = make_device(client, "Switch-1", "交換器")
    tv = make_device(client, "電視", "娛樂")
    interface = make_interface(client, tv["id"], connected_to_id=switch["id"], port="Port 3")
    assert interface["connected_to"] == {"id": switch["id"], "name": "Switch-1"}
    assert interface["port"] == "Port 3"


def test_connected_to_self_rejected(client):
    nas = make_device(client, "NAS-1", "NAS")
    response = client.post(
        f"/api/devices/{nas['id']}/interfaces", json={"connected_to_id": nas["id"]}
    )
    assert response.status_code == 422


def test_switch_referenced_by_interface_cannot_be_deleted(client):
    switch = make_device(client, "Switch-1", "交換器")
    tv = make_device(client, "電視", "娛樂")
    make_interface(client, tv["id"], connected_to_id=switch["id"])
    response = client.delete(f"/api/devices/{switch['id']}")
    assert response.status_code == 409
    assert response.json()["detail"]["conflicts"][0]["name"] == "電視"


def test_protected_api_requires_login(anon_client):
    assert anon_client.get("/api/devices").status_code == 401
