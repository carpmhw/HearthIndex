"""服務依賴圖與存取圖的跨服務追蹤：方向、主機、埠、路徑、轉發、選填依賴、共用網路發布與閘道。"""

import pytest

from tests.helpers import make_device, make_interface

WEB = {"transport": "tcp", "app_protocol": "http"}


def _service(client, host, name, **fields):
    response = client.post(
        "/api/services", json={"name": name, "host_device_id": host["id"], **fields}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _kind(client, code=None, name=None):
    kinds = client.get("/api/dependency-kinds").json()
    return next(k for k in kinds if (code and k["code"] == code) or (name and k["name"] == name))


def _relate(client, source, target, kind, **fields):
    body = {
        "source_service_id": source["id"],
        "target_service_id": target["id"],
        "kind_id": kind["id"],
        **fields,
    }
    response = client.post("/api/service-dependencies", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _graph(client, kind, **params):
    data = client.get(f"/api/graphs/{kind}", params=params).json()
    return {n["id"]: n for n in data["nodes"]}, data["edges"]


def _edges_between(edges, source, target):
    return [e for e in edges if e["source"] == source and e["target"] == target]


# ── 服務依賴圖 ──


@pytest.fixture
def monitoring(client):
    """Grafana 查詢 Prometheus；Prometheus 採集 Mint 與 RaspberryPVE 上的 cAdvisor（8100 /metrics）。"""
    mint = make_device(client, "Mint", "迷你主機")
    pve = make_device(client, "RaspberryPVE", "Proxmox 主機")
    metrics = [{"purpose": "metrics", "host_port": 8100, "container_port": 8080, **WEB}]
    s = {
        "grafana": _service(client, mint, "Grafana"),
        "prometheus": _service(client, mint, "Prometheus"),
        "cadvisor_mint": _service(client, mint, "cAdvisor", ports=metrics),
        "cadvisor_pve": _service(client, pve, "cAdvisor", ports=metrics),
        "lonely": _service(client, pve, "孤立服務"),
    }
    s["query"] = _relate(client, s["grafana"], s["prometheus"], _kind(client, "data_query"))
    scrape = _kind(client, "metrics_scrape")
    s["scrapes"] = [
        _relate(
            client,
            s["prometheus"],
            s[key],
            scrape,
            target_port_id=s[key]["ports"][0]["id"],
            path="/metrics",
        )
        for key in ("cadvisor_mint", "cadvisor_pve")
    ]
    return s


def test_dependency_graph_directions_hosts_ports_and_paths(client, monitoring):
    nodes, edges = _graph(client, "dependencies")
    prom = f"service:{monitoring['prometheus']['id']}"
    graf = f"service:{monitoring['grafana']['id']}"
    mint = f"service:{monitoring['cadvisor_mint']['id']}"
    pve = f"service:{monitoring['cadvisor_pve']['id']}"
    # 同名的 cAdvisor 以執行主機區分
    assert (nodes[mint]["label"], nodes[mint]["sublabel"]) == ("cAdvisor", "Mint")
    assert (nodes[pve]["label"], nodes[pve]["sublabel"]) == ("cAdvisor", "RaspberryPVE")
    [query] = _edges_between(edges, graf, prom)
    assert (query["kind"], query["label"]) == ("dependency", "資料查詢")
    for target in (mint, pve):
        [scrape] = _edges_between(edges, prom, target)
        assert scrape["kind"] == "scrape"
        assert scrape["label"] == "監控採集・metrics 8100→8080/TCP・/metrics"
    assert not _edges_between(edges, mint, prom)
    # 沒有關聯的服務也單獨列出
    assert f"service:{monitoring['lonely']['id']}" in nodes


def test_dependency_graph_custom_kind_label(client, monitoring):
    custom = client.post("/api/dependency-kinds", json={"name": "檔案同步"}).json()
    _relate(client, monitoring["cadvisor_mint"], monitoring["cadvisor_pve"], custom)
    _, edges = _graph(client, "dependencies")
    [edge] = _edges_between(
        edges,
        f"service:{monitoring['cadvisor_mint']['id']}",
        f"service:{monitoring['cadvisor_pve']['id']}",
    )
    assert (edge["kind"], edge["label"]) == ("dependency", "檔案同步")


def test_parallel_and_cyclic_relations_kept_apart(client):
    host = make_device(client, "VM-1", "虛擬機")
    a = _service(client, host, "A")
    b = _service(client, host, "B")
    _relate(client, a, b, _kind(client, "api"))
    _relate(client, a, b, _kind(client, "cache"))
    _relate(client, b, a, _kind(client, "api"))
    _, edges = _graph(client, "dependencies")
    forward = _edges_between(edges, f"service:{a['id']}", f"service:{b['id']}")
    backward = _edges_between(edges, f"service:{b['id']}", f"service:{a['id']}")
    assert sorted(e["label"] for e in forward) == ["API 呼叫", "快取"]
    assert [e["label"] for e in backward] == ["API 呼叫"]
    assert len({e["id"] for e in edges}) == len(edges)


# ── 存取圖的轉發與選填依賴 ──


@pytest.fixture
def chain(client):
    """外網經 Tunnel 到 A，A 代理轉發到 B，B 依賴資料庫；另一個網址經同一 Tunnel 到 C。"""
    host = make_device(client, "VM-1", "虛擬機")
    mini = make_device(client, "迷你主機-1", "迷你主機")
    s = {name: _service(client, host, name) for name in ("A", "B", "DB", "C")}
    tunnel = client.post(
        "/api/tunnels", json={"name": "home", "connectors": [{"device_id": mini["id"]}]}
    ).json()
    for url, service in (("https://a.example.com/", "A"), ("https://c.example.com/", "C")):
        route = {
            "scope": "external",
            "method": "tunnel",
            "tunnel_id": tunnel["id"],
            "internal_address": "http://192.168.50.20:80",
            "service_id": s[service]["id"],
        }
        response = client.post("/api/access-endpoints", json={"url": url, "routes": [route]})
        assert response.status_code == 201, response.text
    _relate(client, s["A"], s["B"], _kind(client, "proxy"))
    _relate(client, s["B"], s["DB"], _kind(client, "database"))
    return s


def test_exposure_follows_proxy_but_hides_dependencies_by_default(client, chain):
    a, b, db = (f"service:{chain[k]['id']}" for k in ("A", "B", "DB"))
    nodes, edges = _graph(client, "exposure")
    [forward] = _edges_between(edges, a, b)
    assert (forward["kind"], forward["label"]) == ("proxy", "代理轉發")
    assert db not in nodes
    # B 的主機仍連上
    assert any(e["source"] == b and e["target"].startswith("device:") for e in edges)

    nodes, edges = _graph(client, "exposure", include_dependencies=True)
    [dep] = _edges_between(edges, b, db)
    assert (dep["kind"], dep["label"]) == ("dependency", "資料庫")
    # 資料庫沒有自己的入口，不繼承外網範圍
    assert client.get(f"/api/services/{chain['DB']['id']}").json()["access"]["scope"] == "none"
    assert client.get(f"/api/services/{chain['B']['id']}").json()["access"]["scope"] == "none"


def test_shared_tunnel_branches_do_not_cross(client, chain):
    _, edges = _graph(client, "exposure", include_dependencies=True)
    c = f"service:{chain['C']['id']}"
    b = f"service:{chain['B']['id']}"
    # 只有 A 轉發到 B；C 雖經同一 Tunnel，不會接到 B
    assert not _edges_between(edges, c, b)
    tunnel_nodes = {e["target"] for e in edges if e["target"].endswith(":tunnel")}
    assert len(tunnel_nodes) == 2


# ── 共用網路發布與閘道 ──


@pytest.fixture
def gluetun(client):
    host = make_device(client, "VM-1", "虛擬機")
    nic = make_interface(client, host["id"], mac="00:11:32:00:70:01")
    client.post(f"/api/interfaces/{nic['id']}/ip-assignments", json={"ip": "192.168.50.70"})
    g = _service(client, host, "gluetun")
    shared = {"network_mode": "service", "network_target_id": g["id"]}
    qbit = _service(
        client,
        host,
        "qBittorrent",
        ports=[{"purpose": "WebUI", "host_port": 8080, "container_port": 8080, **WEB}],
        **shared,
    )
    prowlarr = _service(
        client,
        host,
        "Prowlarr",
        ports=[{"purpose": "WebUI", "host_port": 9696, "container_port": 9696, **WEB}],
        **shared,
    )
    route = {
        "scope": "internal",
        "method": "direct",
        "service_id": qbit["id"],
        "service_port_id": qbit["ports"][0]["id"],
    }
    client.post(
        "/api/access-endpoints", json={"url": "http://192.168.50.70:8080/", "routes": [route]}
    )
    return {"gluetun": g, "qbit": qbit, "prowlarr": prowlarr}


def test_published_port_goes_through_publisher_to_its_user_only(client, gluetun):
    g, q, p = (f"service:{gluetun[k]['id']}" for k in ("gluetun", "qbit", "prowlarr"))
    nodes, edges = _graph(client, "exposure")
    endpoint = next(i for i, n in nodes.items() if n["kind"] == "url")
    [entry] = _edges_between(edges, endpoint, g)
    assert entry["label"] == "內網"
    [publish] = _edges_between(edges, g, q)
    assert (publish["kind"], publish["label"]) == ("publish", "發布 WebUI 8080→8080/TCP")
    assert p not in nodes
    assert not _edges_between(edges, endpoint, q)
    # 只畫已登記的節點，不補 VPN 伺服器
    assert {n["kind"] for n in nodes.values()} <= {"url", "service", "device"}


def test_shared_network_and_gateway_are_distinct(client, gluetun):
    g, q = (f"service:{gluetun[k]['id']}" for k in ("gluetun", "qbit"))
    _relate(client, gluetun["qbit"], gluetun["gluetun"], _kind(client, "gateway"))
    _, edges = _graph(client, "exposure")
    assert not _edges_between(edges, q, g)
    _, edges = _graph(client, "exposure", include_dependencies=True)
    kinds = sorted(e["kind"] for e in _edges_between(edges, q, g))
    assert kinds == ["gateway", "shared_network"]
    # 依賴圖同樣分開，且共用網路帶出模式寫法
    _, edges = _graph(client, "dependencies")
    labels = {e["kind"]: e["label"] for e in _edges_between(edges, q, g)}
    assert labels == {"shared_network": "共用網路（service:）", "gateway": "網路閘道"}
