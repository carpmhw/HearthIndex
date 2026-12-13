"""Docker 網路模式：欄位與未指定、模式驗證、共用參照保護、發布者推導與雙向映射。"""

import pytest

from tests.helpers import make_device, make_interface


@pytest.fixture
def vm(client):
    device = make_device(client, "VM-1", "虛擬機")
    nic = make_interface(client, device["id"], mac="00:11:32:00:61:01")
    client.post(f"/api/interfaces/{nic['id']}/ip-assignments", json={"ip": "192.168.50.61"})
    return device


def _body(host, name, **fields):
    return {"name": name, "host_device_id": host["id"], **fields}


def _create(client, host, name, **fields):
    response = client.post("/api/services", json=_body(host, name, **fields))
    assert response.status_code == 201, response.text
    return response.json()


def _put(client, service, host, **fields):
    body = _body(host, service["name"], **fields)
    return client.put(f"/api/services/{service['id']}", json=body)


# ── 欄位、未指定與匯出 ──


def test_unspecified_by_default_and_exported(client, vm):
    service = _create(client, vm, "App")
    assert (service["network_mode"], service["network_name"], service["network_target"]) == (
        None,
        None,
        None,
    )
    gluetun = _create(client, vm, "gluetun", network_mode="bridge")
    _create(client, vm, "qBittorrent", network_mode="service", network_target_id=gluetun["id"])
    tables = client.get("/api/export/json").json()["tables"]
    assert [(r["mode"], r["target_service_id"]) for r in tables["service_networks"]] == [
        ("bridge", None),
        ("service", gluetun["id"]),
    ]


@pytest.mark.parametrize("mode", ["bridge", "host", "none"])
def test_simple_modes(client, vm, mode):
    assert _create(client, vm, "App", network_mode=mode)["network_mode"] == mode


def test_custom_network_requires_name(client, vm):
    response = client.post("/api/services", json=_body(vm, "App", network_mode="custom"))
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "network_name"
    service = _create(client, vm, "App", network_mode="custom", network_name="proxy")
    assert service["network_name"] == "proxy"


@pytest.mark.parametrize("mode", ["service", "container"])
def test_shared_modes_record_target_and_host(client, vm, mode):
    gluetun = _create(client, vm, "gluetun")
    qbit = _create(client, vm, "qBittorrent", network_mode=mode, network_target_id=gluetun["id"])
    assert qbit["network_mode"] == mode
    assert qbit["network_target"] == {
        "id": gluetun["id"],
        "name": "gluetun",
        "host": {"id": vm["id"], "name": "VM-1"},
    }
    again = client.get(f"/api/services/{gluetun['id']}").json()
    assert again["network_users"] == [{"id": qbit["id"], "name": "qBittorrent"}]


def test_shared_mode_requires_target(client, vm):
    response = client.post("/api/services", json=_body(vm, "App", network_mode="service"))
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "network_target_id"


def test_non_docker_rejects_network_fields(client, vm):
    body = _body(vm, "sshd", deploy_method="system", network_mode="host")
    response = client.post("/api/services", json=body)
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "network_mode"


def test_switch_to_system_requires_clearing_network(client, vm):
    service = _create(client, vm, "App", network_mode="bridge")
    assert (
        _put(client, service, vm, deploy_method="system", network_mode="bridge").status_code == 422
    )
    assert _put(client, service, vm, deploy_method="system").status_code == 200


# ── 無效參照與刪除保護 ──


def test_cannot_share_self(client, vm):
    service = _create(client, vm, "App")
    response = _put(client, service, vm, network_mode="service", network_target_id=service["id"])
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "network_target_id"


def test_cannot_share_across_hosts(client, vm):
    other = make_device(client, "VM-2", "虛擬機")
    gluetun = _create(client, other, "gluetun")
    body = _body(vm, "qBittorrent", network_mode="service", network_target_id=gluetun["id"])
    response = client.post("/api/services", json=body)
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "network_target_id"


def test_cannot_share_system_or_none_target(client, vm):
    system = _create(client, vm, "sshd", deploy_method="system")
    isolated = _create(client, vm, "isolated", network_mode="none")
    for target in (system, isolated):
        body = _body(vm, "App", network_mode="container", network_target_id=target["id"])
        assert client.post("/api/services", json=body).status_code == 422


def test_cycle_rejected(client, vm):
    a = _create(client, vm, "A")
    b = _create(client, vm, "B", network_mode="service", network_target_id=a["id"])
    response = _put(client, a, vm, network_mode="service", network_target_id=b["id"])
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "network_target_id"


def test_shared_target_cannot_be_deleted(client, vm):
    gluetun = _create(client, vm, "gluetun")
    _create(client, vm, "qBittorrent", network_mode="service", network_target_id=gluetun["id"])
    response = client.delete(f"/api/services/{gluetun['id']}")
    assert response.status_code == 409
    assert [c["name"] for c in response.json()["detail"]["conflicts"]] == ["qBittorrent"]


def test_target_changes_that_break_users_conflict(client, vm):
    gluetun = _create(client, vm, "gluetun")
    _create(client, vm, "qBittorrent", network_mode="service", network_target_id=gluetun["id"])
    other = make_device(client, "VM-2", "虛擬機")
    for change in (
        {"network_mode": "none"},
        {"deploy_method": "system"},
        {"host_device_id": other["id"]},
    ):
        body = {**_body(vm, "gluetun"), **change}
        response = client.put(f"/api/services/{gluetun['id']}", json=body)
        assert response.status_code == 409, change
        assert [c["name"] for c in response.json()["detail"]["conflicts"]] == ["qBittorrent"]


# ── 發布者與雙向映射 ──

WEB = {"transport": "tcp", "app_protocol": "http"}


def test_two_services_publish_through_gluetun(client, vm):
    gluetun = _create(client, vm, "gluetun", network_mode="bridge")
    qbit = _create(
        client,
        vm,
        "qBittorrent",
        network_mode="service",
        network_target_id=gluetun["id"],
        ports=[{"purpose": "WebUI", "host_port": 8080, "container_port": 8080, **WEB}],
    )
    prowlarr = _create(
        client,
        vm,
        "Prowlarr",
        network_mode="service",
        network_target_id=gluetun["id"],
        ports=[{"purpose": "WebUI", "host_port": 9696, "container_port": 9696, **WEB}],
    )
    publisher = client.get(f"/api/services/{gluetun['id']}").json()
    assert [
        (p["service"]["name"], p["port"]["purpose"], p["port"]["host_port"])
        for p in publisher["published_ports"]
    ] == [
        ("Prowlarr", "WebUI", 9696),
        ("qBittorrent", "WebUI", 8080),
    ]
    assert publisher["ports"] == []
    user = client.get(f"/api/services/{qbit['id']}").json()
    assert user["publisher"] == {"id": gluetun["id"], "name": "gluetun"}
    assert [p["host_port"] for p in user["ports"]] == [8080]
    assert user["published_ports"] == []
    assert prowlarr["publisher"]["id"] == gluetun["id"]


def test_same_publisher_port_conflict_rolls_back(client, vm):
    gluetun = _create(client, vm, "gluetun", ports=[{"host_port": 8000, **WEB}])
    qbit = _create(
        client,
        vm,
        "qBittorrent",
        network_mode="service",
        network_target_id=gluetun["id"],
        ports=[{"host_port": 8080, **WEB}],
    )
    body = _body(
        vm,
        "Prowlarr",
        network_mode="service",
        network_target_id=gluetun["id"],
        ports=[{"host_port": 8080, **WEB}],
    )
    response = client.post("/api/services", json=body)
    assert response.status_code == 409
    assert response.json()["detail"]["field"] == "ports.0.host_port"
    assert [c["name"] for c in response.json()["detail"]["conflicts"]] == ["qBittorrent"]
    assert [s["name"] for s in client.get("/api/services").json()] == ["gluetun", "qBittorrent"]
    # 修改既有使用方造成衝突時整筆不寫入
    response = _put(
        client,
        qbit,
        vm,
        network_mode="service",
        network_target_id=gluetun["id"],
        ports=[{"host_port": 8000, **WEB}],
    )
    assert response.status_code == 409
    assert client.get(f"/api/services/{qbit['id']}").json()["ports"][0]["host_port"] == 8080
    # 不同發布者用同一個埠不衝突（第 2 期的規則）
    _create(client, vm, "Other", ports=[{"host_port": 8080, **WEB}])


def test_host_mode_has_no_port_translation(client, vm):
    body = _body(vm, "App", network_mode="host", ports=[{"host_port": 8080, "container_port": 80}])
    response = client.post("/api/services", json=body)
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "ports.0.container_port"
    app = _create(client, vm, "App", network_mode="host", ports=[{"host_port": 8080, **WEB}])
    urls = [s["url"] for s in client.get(f"/api/services/{app['id']}/access-suggestions").json()]
    assert urls == ["http://192.168.50.61:8080/"]


def test_none_mode_has_no_host_publish(client, vm):
    body = _body(vm, "App", network_mode="none", ports=[{"host_port": 8080, **WEB}])
    response = client.post("/api/services", json=body)
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "ports.0.host_port"
    app = _create(client, vm, "App", network_mode="none", ports=[{"container_port": 8080, **WEB}])
    assert client.get(f"/api/services/{app['id']}/access-suggestions").json() == []
    upstream = client.get(f"/api/services/{app['id']}/upstream-suggestions").json()
    assert upstream == []


def test_shared_user_suggestion_uses_publisher_host(client, vm):
    gluetun = _create(client, vm, "gluetun")
    qbit = _create(
        client,
        vm,
        "qBittorrent",
        network_mode="service",
        network_target_id=gluetun["id"],
        ports=[{"purpose": "WebUI", "host_port": 8080, "container_port": 8080, **WEB}],
    )
    suggestions = client.get(f"/api/services/{qbit['id']}/access-suggestions").json()
    assert [s["url"] for s in suggestions] == ["http://192.168.50.61:8080/"]
    # 共用本身不會自動建立任何入口
    assert client.get("/api/access-endpoints").json() == []


def test_switching_publisher_mode_incompatible_with_user_ports(client, vm):
    gluetun = _create(client, vm, "gluetun")
    _create(
        client,
        vm,
        "qBittorrent",
        network_mode="service",
        network_target_id=gluetun["id"],
        ports=[{"host_port": 8080, "container_port": 80, **WEB}],
    )
    # 發布者改為 Host：使用方的 8080→80 轉換不再成立，提示需調整的埠且不寫入
    response = client.put(
        f"/api/services/{gluetun['id']}", json=_body(vm, "gluetun", network_mode="host")
    )
    assert response.status_code == 409
    assert "qBittorrent" in response.json()["detail"]["message"]
    assert "8080→80" in response.json()["detail"]["message"]
    assert client.get(f"/api/services/{gluetun['id']}").json()["network_mode"] is None
