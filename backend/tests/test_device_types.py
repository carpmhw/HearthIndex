from tests.helpers import make_device


def _types(client):
    return {t["name"]: t for t in client.get("/api/device-types").json()}


def _category_id(client, name):
    return next(c["id"] for c in client.get("/api/device-categories").json() if c["name"] == name)


def test_requires_login(anon_client):
    assert anon_client.get("/api/device-types").status_code == 401


def test_seeded_categories_and_types(client):
    categories = {
        c["name"]: [t["name"] for t in c["types"]]
        for c in client.get("/api/device-categories").json()
    }
    assert categories == {
        "網路": ["路由器", "交換器", "AP"],
        "主機": ["NAS", "伺服器", "迷你主機", "Proxmox 主機"],
        "虛擬化": ["虛擬機", "LXC 容器"],
        "元件": ["硬碟", "SSD", "記憶體"],
        "電源": ["UPS"],
        "雲端": ["VPS", "雲端廠商"],
        "終端": ["行動裝置", "IoT", "娛樂"],
    }
    types = _types(client)
    assert types["LXC 容器"]["is_physical"] is False
    assert types["VPS"]["is_physical"] is False
    assert types["雲端廠商"]["is_physical"] is False
    assert types["NAS"]["is_physical"] is True
    ups_keys = [f["key"] for f in types["UPS"]["field_definitions"]]
    assert "battery_replaced_on" in ups_keys


def test_create_type_in_category(client):
    body = {"category_id": _category_id(client, "主機"), "name": "樹莓派"}
    response = client.post("/api/device-types", json=body)
    assert response.status_code == 201
    assert "樹莓派" in _types(client)


def test_duplicate_type_name_conflicts(client):
    body = {"category_id": _category_id(client, "主機"), "name": "NAS"}
    response = client.post("/api/device-types", json=body)
    assert response.status_code == 409
    assert response.json()["detail"]["field"] == "name"


def test_add_date_field_to_ups(client):
    ups = _types(client)["UPS"]
    fields = ups["field_definitions"] + [{"key": "installed_on", "label": "安裝日", "type": "date"}]
    body = {**ups, "field_definitions": fields}
    response = client.put(f"/api/device-types/{ups['id']}", json=body)
    assert response.status_code == 200
    assert response.json()["field_definitions"][-1]["key"] == "installed_on"


def test_select_field_requires_options(client):
    ups = _types(client)["UPS"]
    body = {**ups, "field_definitions": [{"key": "x", "label": "X", "type": "select"}]}
    assert client.put(f"/api/device-types/{ups['id']}", json=body).status_code == 422


def test_duplicate_field_keys_rejected(client):
    ups = _types(client)["UPS"]
    field = {"key": "x", "label": "X", "type": "text"}
    body = {**ups, "field_definitions": [field, field]}
    assert client.put(f"/api/device-types/{ups['id']}", json=body).status_code == 422


def test_cannot_delete_type_in_use(client):
    disk = _types(client)["硬碟"]
    client.post("/api/devices", json={"name": "A", "type_id": disk["id"]})
    client.post("/api/devices", json={"name": "B", "type_id": disk["id"]})
    response = client.delete(f"/api/device-types/{disk['id']}")
    assert response.status_code == 409
    assert "2 台" in response.json()["detail"]["message"]


def test_delete_unused_type(client):
    ap = _types(client)["AP"]
    assert client.delete(f"/api/device-types/{ap['id']}").status_code == 204
    assert "AP" not in _types(client)


def test_cannot_delete_category_with_types(client):
    response = client.delete(f"/api/device-categories/{_category_id(client, '電源')}")
    assert response.status_code == 409


def test_create_and_delete_empty_category(client):
    created = client.post("/api/device-categories", json={"name": "其他"}).json()
    assert client.delete(f"/api/device-categories/{created['id']}").status_code == 204


def test_seeded_host_types_can_host(client):
    types = _types(client)
    hosts = {name for name, t in types.items() if t["can_host"]}
    assert hosts == {"NAS", "伺服器", "迷你主機", "Proxmox 主機", "雲端廠商"}


def test_can_host_defaults_false_and_is_editable(client):
    body = {"category_id": _category_id(client, "主機"), "name": "機櫃"}
    created = client.post("/api/device-types", json=body).json()
    assert created["can_host"] is False
    response = client.put(f"/api/device-types/{created['id']}", json={**created, "can_host": True})
    assert response.status_code == 200
    assert _types(client)["機櫃"]["can_host"] is True


def test_seeded_types_have_icons(client):
    types = _types(client)
    assert types["路由器"]["icon"] == "router"
    assert types["IoT"]["icon"] == "smart_home"


def test_seeded_cloud_provider_type(client):
    provider = _types(client)["雲端廠商"]
    assert (provider["is_physical"], provider["can_host"], provider["icon"]) == (
        False,
        True,
        "cloud",
    )
    assert provider["field_definitions"] == []


def test_type_becoming_virtual_clears_power_of_its_devices(client):
    body = {"category_id": _category_id(client, "主機"), "name": "雲主機"}
    created = client.post("/api/device-types", json=body).json()
    ups = make_device(client, "UPS-1", "UPS")
    other = make_device(client, "NAS-1", "NAS", power_supply="ups", power_source_id=ups["id"])
    device = make_device(client, "C-1", "雲主機", power_supply="ups", power_source_id=ups["id"])

    response = client.put(
        f"/api/device-types/{created['id']}", json={**created, "is_physical": False}
    )
    assert response.status_code == 200
    cleared = client.get(f"/api/devices/{device['id']}").json()
    assert (cleared["power_supply"], cleared["power_source"]) == ("unknown", None)
    powered = [d["name"] for d in client.get(f"/api/devices/{ups['id']}").json()["powered_devices"]]
    # 其他類型的設備不受影響
    assert powered == [other["name"]]


def test_type_icon_defaults_to_generic_and_is_editable(client):
    body = {"category_id": _category_id(client, "終端"), "name": "投影機"}
    created = client.post("/api/device-types", json=body).json()
    assert created["icon"] == "generic"
    response = client.put(f"/api/device-types/{created['id']}", json={**created, "icon": "tv"})
    assert response.status_code == 200
    assert _types(client)["投影機"]["icon"] == "tv"


def test_unknown_type_icon_is_422(client):
    created = _types(client)["娛樂"]
    response = client.put(f"/api/device-types/{created['id']}", json={**created, "icon": "rocket"})
    assert response.status_code == 422
    # Pydantic 驗證錯誤沿用 FastAPI 預設格式，前端由 loc 取得欄位名稱
    assert response.json()["detail"][0]["loc"] == ["body", "icon"]
