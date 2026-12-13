import pytest

from tests.helpers import make_device, make_interface


@pytest.fixture
def world(client):
    """Proxmox-1 → VM-1（192.168.50.31）跑 Homepage:3000；NAS-1（192.168.50.10）跑站台 home.example.com：
    `/` → Homepage、`/raw/` 只填位址。Tunnel home 部署在迷你主機與 NAS（備援）。"""
    proxmox = make_device(client, "Proxmox-1", "Proxmox 主機")
    vm = make_device(client, "VM-1", "虛擬機", installed_in_id=proxmox["id"])
    nic = make_interface(client, vm["id"], mac="00:11:32:00:50:01")
    client.post(f"/api/interfaces/{nic['id']}/ip-assignments", json={"ip": "192.168.50.31"})
    nas = make_device(client, "NAS-1", "NAS")
    nic = make_interface(client, nas["id"], mac="00:11:32:00:50:02")
    client.post(f"/api/interfaces/{nic['id']}/ip-assignments", json={"ip": "192.168.50.10"})
    mini = make_device(client, "迷你主機-1", "迷你主機")
    homepage = client.post(
        "/api/services",
        json={
            "name": "Homepage",
            "host_device_id": vm["id"],
            "ports": [{"host_port": 3000, "transport": "tcp", "app_protocol": "http"}],
        },
    ).json()
    site = client.post(
        "/api/nginx-sites", json={"host_device_id": nas["id"], "server_name": "home.example.com"}
    ).json()
    client.post(
        f"/api/nginx-sites/{site['id']}/locations", json={"path": "/", "service_id": homepage["id"]}
    )
    client.post(
        f"/api/nginx-sites/{site['id']}/locations",
        json={"path": "/raw/", "upstream": "http://socket:9000"},
    )
    tunnel = client.post(
        "/api/tunnels",
        json={
            "name": "home",
            "connectors": [
                {"device_id": mini["id"]},
                {"device_id": nas["id"], "install_method": "system"},
            ],
        },
    ).json()

    def endpoint(url, **route):
        response = client.post("/api/access-endpoints", json={"url": url, "routes": [route]})
        assert response.status_code == 201, response.text
        return response.json()

    tunnel_nginx = endpoint(
        "https://home.example.com",
        scope="external",
        method="tunnel_nginx",
        tunnel_id=tunnel["id"],
        nginx_site_id=site["id"],
        internal_address="http://192.168.50.10:80",
        dns_provider="cloudflare",
        access_protected=True,
    )
    direct = endpoint(
        "http://192.168.50.31:3000", scope="internal", method="direct", service_id=homepage["id"]
    )
    unbound = endpoint(
        "https://b.example.com",
        scope="external",
        method="tunnel",
        tunnel_id=tunnel["id"],
        internal_address="http://localhost:9000",
    )
    grey = endpoint(
        "https://grey.example.com",
        scope="external",
        method="nginx",
        nginx_site_id=site["id"],
        dns_provider="cloudflare",
        cf_proxy="dns_only",
    )
    orange = endpoint(
        "https://orange.example.com",
        scope="external",
        method="nginx",
        nginx_site_id=site["id"],
        dns_provider="cloudflare",
        cf_proxy="proxied",
    )
    return locals()


def _graph(client):
    data = client.get("/api/graphs/exposure").json()
    nodes = {n["id"]: n for n in data["nodes"]}
    flow: dict[str, list[str]] = {}
    for e in data["edges"]:
        if e.get("kind", "flow") == "flow":
            flow.setdefault(e["source"], []).append(e["target"])
    return data, nodes, flow


def _reachable(flow, start):
    seen, stack = [], [start]
    while stack:
        node = stack.pop()
        for target in flow.get(node, []):
            if target not in seen:
                seen.append(target)
                stack.append(target)
    return seen


def _entries(service):
    return {(e["url"], e["scope"], e["method"]) for e in service["access"]["entries"]}


def test_service_device_and_graph_report_the_same_paths(client, world):
    homepage = client.get(f"/api/services/{world['homepage']['id']}").json()
    expected = {
        ("https://home.example.com/", "external", "tunnel_nginx"),
        ("http://192.168.50.31:3000/", "internal", "direct"),
        ("https://grey.example.com/", "external", "nginx"),
        ("https://orange.example.com/", "external", "nginx"),
    }
    assert _entries(homepage) == expected
    for device in ("proxmox", "vm"):
        overview = client.get(f"/api/devices/{world[device]['id']}/overview").json()
        [service] = overview["services"]
        assert _entries(service) == expected
        assert service["on_child"] is (device == "proxmox")

    # 圖上每個網址沿轉送連線抵達的服務，與服務明細的網址集合一致
    _, nodes, flow = _graph(client)
    graph_pairs = set()
    for node_id, node in nodes.items():
        if node["kind"] != "url":
            continue
        for target in _reachable(flow, node_id):
            if target == f"service:{world['homepage']['id']}":
                graph_pairs.add(node["label"])
    assert graph_pairs == {url for url, _, _ in expected}


def test_shared_tunnel_does_not_cross_branches(client, world):
    _, nodes, flow = _graph(client)
    unbound = _reachable(flow, f"endpoint:{world['unbound']['id']}")
    # b.example.com 只經 Tunnel 到未關聯的位址，不會經共用的 Tunnel 節點串到站台或 Homepage
    assert f"service:{world['homepage']['id']}" not in unbound
    assert not any(nodes[n]["kind"] == "nginx_site" for n in unbound)
    assert [nodes[n]["label"] for n in unbound if nodes[n]["kind"] == "address"] == [
        "http://localhost:9000"
    ]
    # 分支節點各自連回同一個實體詳情
    tunnels = [n for n in nodes.values() if n["kind"] == "tunnel"]
    assert len(tunnels) == 2
    assert {n["link"] for n in tunnels} == {f"/tunnels/{world['tunnel']['id']}"}


def test_route_branch_shows_location_proxy_access_and_unbound_upstream(client, world):
    data, nodes, flow = _graph(client)
    home = _reachable(flow, f"endpoint:{world['tunnel_nginx']['id']}")
    kinds = [nodes[n]["kind"] for n in home]
    assert "tunnel" in kinds and "nginx_site" in kinds
    locations = sorted(nodes[n]["label"] for n in home if nodes[n]["kind"] == "location")
    assert locations == ["/", "/raw/"]
    # /raw/ 只填位址：停在已知位址
    assert "http://socket:9000" in [
        nodes[n]["label"] for n in home if nodes[n]["kind"] == "address"
    ]
    first = next(
        e for e in data["edges"] if e["source"] == f"endpoint:{world['tunnel_nginx']['id']}"
    )
    assert first["label"] == "外網・Access"
    # 橘雲才有 Proxy 節點，灰雲不增加
    orange = _reachable(flow, f"endpoint:{world['orange']['id']}")
    grey = _reachable(flow, f"endpoint:{world['grey']['id']}")
    assert [nodes[n]["label"] for n in orange if nodes[n]["kind"] == "proxy"] == [
        "Cloudflare Proxy"
    ]
    assert not any(nodes[n]["kind"] == "proxy" for n in grey)
    # 內網直接連線不經 Tunnel
    direct = _reachable(flow, f"endpoint:{world['direct']['id']}")
    assert not any(nodes[n]["kind"] == "tunnel" for n in direct)


def test_connector_deployments_are_separate_from_forwarding(client, world):
    data, nodes, flow = _graph(client)
    deployments = [e for e in data["edges"] if e.get("kind") == "deployment"]
    assert {(nodes[e["source"]]["kind"], nodes[e["target"]]["label"]) for e in deployments} == {
        ("tunnel", "迷你主機-1"),
        ("tunnel", "NAS-1"),
    }
    assert all(e["label"] == "Connector" for e in deployments)
    # 轉送路徑不經 Connector 主機
    home = _reachable(flow, f"endpoint:{world['tunnel_nginx']['id']}")
    assert f"device:{world['mini']['id']}" not in home


def test_device_overview_lists_own_connectors(client, world):
    for key, method in [("mini", "docker"), ("nas", "system")]:
        [tunnel] = client.get(f"/api/devices/{world[key]['id']}/overview").json()["tunnels"]
        assert tunnel["name"] == "home"
        assert [c["install_method"] for c in tunnel["connectors"]] == [method]
        assert tunnel["route_count"] == 2
