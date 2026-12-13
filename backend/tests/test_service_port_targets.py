"""存取路徑與 Nginx Location 指定目標服務埠：所有權、切換、外部埠分離與刪除保護。"""

import pytest

from tests.helpers import make_device


def _service(client, host_id, name, ports):
    body = {"name": name, "host_device_id": host_id, "ports": ports}
    response = client.post("/api/services", json=body)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def env(client):
    vm = make_device(client, "VM-1", "虛擬機")
    mini = make_device(client, "迷你主機-1", "迷你主機")
    app = _service(
        client,
        vm["id"],
        "App",
        [
            {"purpose": "管理", "host_port": 8080, "transport": "tcp", "app_protocol": "http"},
            {"purpose": "API", "host_port": 8000, "transport": "tcp", "app_protocol": "http"},
        ],
    )
    other = _service(client, vm["id"], "Other", [{"host_port": 9000}])
    tunnel = client.post(
        "/api/tunnels", json={"name": "home", "connectors": [{"device_id": mini["id"]}]}
    ).json()
    site = client.post(
        "/api/nginx-sites", json={"host_device_id": vm["id"], "server_name": "app.example.com"}
    ).json()
    return {"vm": vm, "app": app, "other": other, "tunnel": tunnel, "site": site}


def _endpoint(client, url, route):
    return client.post("/api/access-endpoints", json={"url": url, "routes": [route]})


def test_tunnel_keeps_external_and_target_port_apart(client, env):
    admin = env["app"]["ports"][0]
    response = _endpoint(
        client,
        "https://app.example.com/",
        {
            "scope": "external",
            "method": "tunnel",
            "tunnel_id": env["tunnel"]["id"],
            "internal_address": "http://192.168.50.20:8080",
            "service_id": env["app"]["id"],
            "service_port_id": admin["id"],
        },
    )
    assert response.status_code == 201, response.text
    endpoint = response.json()
    assert endpoint["port"] == 443
    assert endpoint["routes"][0]["service_port"]["host_port"] == 8080
    entry = client.get(f"/api/services/{env['app']['id']}").json()["access"]["entries"][0]
    assert entry["service_port"]["id"] == admin["id"]


def test_direct_route_with_port_of_other_service_rejected(client, env):
    response = _endpoint(
        client,
        "http://192.168.50.20:8080/",
        {
            "scope": "internal",
            "method": "direct",
            "service_id": env["app"]["id"],
            "service_port_id": env["other"]["ports"][0]["id"],
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "routes.0.service_port_id"


def test_port_without_service_rejected(client, env):
    response = _endpoint(
        client,
        "http://192.168.50.20:8080/",
        {
            "scope": "internal",
            "method": "direct",
            "internal_address": "http://192.168.50.20:8080",
            "service_port_id": env["app"]["ports"][0]["id"],
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "routes.0.service_port_id"


def test_nginx_route_takes_port_from_location(client, env):
    response = _endpoint(
        client,
        "https://app.example.com/",
        {
            "scope": "external",
            "method": "nginx",
            "nginx_site_id": env["site"]["id"],
            "service_port_id": env["app"]["ports"][0]["id"],
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "routes.0.service_port_id"


def test_location_port_ownership_and_switch(client, env):
    api = env["app"]["ports"][1]
    location = client.post(
        f"/api/nginx-sites/{env['site']['id']}/locations",
        json={"path": "/api/", "service_id": env["app"]["id"], "service_port_id": api["id"]},
    )
    assert location.status_code == 201, location.text
    assert location.json()["service_port"]["purpose"] == "API"
    # 改綁另一服務卻仍送出原服務的埠
    switched = client.put(
        f"/api/nginx-locations/{location.json()['id']}",
        json={"path": "/api/", "service_id": env["other"]["id"], "service_port_id": api["id"]},
    )
    assert switched.status_code == 422
    assert switched.json()["detail"]["field"] == "service_port_id"
    cleared = client.put(
        f"/api/nginx-locations/{location.json()['id']}",
        json={"path": "/api/", "service_id": env["other"]["id"]},
    )
    assert cleared.status_code == 200
    assert cleared.json()["service_port"] is None
    # 只填位址、沒有服務時不能選埠
    orphan = client.post(
        f"/api/nginx-sites/{env['site']['id']}/locations",
        json={"path": "/raw/", "upstream": "http://app:8000", "service_port_id": api["id"]},
    )
    assert orphan.status_code == 422


def test_service_entry_shows_location_port(client, env):
    api = env["app"]["ports"][1]
    client.post(
        f"/api/nginx-sites/{env['site']['id']}/locations",
        json={"path": "/", "service_id": env["app"]["id"], "service_port_id": api["id"]},
    )
    _endpoint(
        client,
        "https://app.example.com/",
        {"scope": "external", "method": "nginx", "nginx_site_id": env["site"]["id"]},
    )
    entry = client.get(f"/api/services/{env['app']['id']}").json()["access"]["entries"][0]
    assert entry["service_port"]["id"] == api["id"]


def test_removing_referenced_port_conflicts(client, env):
    app = env["app"]
    admin, api = app["ports"]
    _endpoint(
        client,
        "http://192.168.50.20:8080/",
        {
            "scope": "internal",
            "method": "direct",
            "service_id": app["id"],
            "service_port_id": admin["id"],
        },
    )
    client.post(
        f"/api/nginx-sites/{env['site']['id']}/locations",
        json={"path": "/api/", "service_id": app["id"], "service_port_id": api["id"]},
    )
    body = {"name": "App", "host_device_id": env["vm"]["id"], "ports": []}
    response = client.put(f"/api/services/{app['id']}", json=body)
    assert response.status_code == 409
    names = [c["name"] for c in response.json()["detail"]["conflicts"]]
    assert names == ["http://192.168.50.20:8080/", "app.example.com:80 /api/"]
    # 原映射不變
    assert client.get(f"/api/services/{app['id']}").json()["ports"] == app["ports"]


def test_internal_access_records_target_port(client, env):
    admin = env["app"]["ports"][0]
    response = client.post(
        f"/api/services/{env['app']['id']}/internal-access",
        json={"url": "http://192.168.50.20:8080/", "service_port_id": admin["id"]},
    )
    assert response.status_code == 201, response.text
    route = client.get(f"/api/access-endpoints/{response.json()['endpoint_id']}").json()["routes"][
        0
    ]
    assert route["service_port"]["id"] == admin["id"]
    wrong = client.post(
        f"/api/services/{env['app']['id']}/internal-access",
        json={
            "url": "http://192.168.50.20:9000/",
            "service_port_id": env["other"]["ports"][0]["id"],
        },
    )
    assert wrong.status_code == 422


# ── 設備總覽、關聯圖與服務摘要 ──


def test_graph_nodes_list_all_ports(client, env):
    bare = _service(client, env["vm"]["id"], "無埠", [])
    gitea = _service(
        client,
        env["vm"]["id"],
        "Gitea",
        [
            {"purpose": "Web", "host_port": 3000, "app_protocol": "http"},
            {"purpose": "SSH", "host_port": 2222, "container_port": 22, "transport": "tcp"},
            {"container_port": 9100, "transport": "udp"},
        ],
    )
    nodes = {n["id"]: n for n in client.get("/api/graphs/hosts").json()["nodes"]}
    assert nodes[f"service:{gitea['id']}"]["sublabel"] == "Port 3000、2222→22/TCP、容器 9100/UDP"
    assert nodes[f"service:{bare['id']}"]["sublabel"] is None


def test_graph_edge_marks_target_port(client, env):
    app = env["app"]
    api = app["ports"][1]
    client.post(
        f"/api/nginx-sites/{env['site']['id']}/locations",
        json={"path": "/", "service_id": app["id"], "service_port_id": api["id"]},
    )
    _endpoint(
        client,
        "https://app.example.com/",
        {"scope": "external", "method": "nginx", "nginx_site_id": env["site"]["id"]},
    )
    _endpoint(
        client,
        "http://192.168.50.20:8080/",
        {
            "scope": "internal",
            "method": "direct",
            "service_id": app["id"],
            "service_port_id": app["ports"][0]["id"],
        },
    )
    graph = client.get("/api/graphs/exposure").json()
    into_service = {
        e["source"]: e["label"] for e in graph["edges"] if e["target"] == f"service:{app['id']}"
    }
    labels = sorted(into_service.values())
    assert labels == ["API 8000/TCP", "內網・管理 8080/TCP"]


def test_parent_overview_shows_child_service_mappings_once(client):
    proxmox = make_device(client, "Proxmox-1", "Proxmox 主機")
    vm = make_device(client, "VM-1", "虛擬機", installed_in_id=proxmox["id"])
    ports = [
        {"purpose": "Web", "host_port": 3000, "app_protocol": "http"},
        {"purpose": "SSH", "host_port": 2222, "container_port": 22, "transport": "tcp"},
    ]
    _service(client, vm["id"], "Gitea", ports)
    overview = client.get(f"/api/devices/{proxmox['id']}/overview").json()
    [service] = overview["services"]
    assert service["on_child"] is True
    assert [(p["purpose"], p["host_port"], p["container_port"]) for p in service["ports"]] == [
        ("Web", 3000, None),
        ("SSH", 2222, 22),
    ]
