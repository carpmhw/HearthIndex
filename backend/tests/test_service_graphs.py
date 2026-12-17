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


# ── 資料流向 ──


@pytest.fixture
def alloy(client):
    """Alloy 採集 Exporter 的 /metrics（9100），再寫入 Prometheus。"""
    host = make_device(client, "VM-1", "虛擬機")
    s = {
        "alloy": _service(client, host, "Alloy"),
        "exporter": _service(
            client, host, "Exporter", ports=[{"purpose": "metrics", "host_port": 9100, **WEB}]
        ),
        "prometheus": _service(client, host, "Prometheus"),
    }
    s["scrape"] = _relate(
        client,
        s["alloy"],
        s["exporter"],
        _kind(client, "metrics_scrape"),
        target_port_id=s["exporter"]["ports"][0]["id"],
        path="/metrics",
    )
    s["write"] = _relate(client, s["alloy"], s["prometheus"], _kind(client, "data_write"))
    return s


def test_reverse_flow_keeps_dependency_direction_and_port_owner(client, alloy):
    alloy_detail = client.get(f"/api/services/{alloy['alloy']['id']}").json()
    exporter_detail = client.get(f"/api/services/{alloy['exporter']['id']}").json()
    [scrape] = [u for u in alloy_detail["uses"] if u["kind"]["code"] == "metrics_scrape"]
    [seen_from_exporter] = exporter_detail["used_by"]
    # 兩端看到同一筆、同一流向；Alloy 仍是使用方，目標埠仍屬 Exporter
    assert scrape == seen_from_exporter
    assert scrape["effective_flow"] == "reverse"
    assert (scrape["source"]["name"], scrape["target"]["name"]) == ("Alloy", "Exporter")
    assert scrape["target_port"]["host_port"] == 9100
    assert exporter_detail["ports"][0]["id"] == scrape["target_port"]["id"]

    # 圖 API 保留原始來源與目標，另帶有效流向，與明細一致
    _, edges = _graph(client, "dependencies")
    a, e, p = (f"service:{alloy[k]['id']}" for k in ("alloy", "exporter", "prometheus"))
    [scrape_edge] = _edges_between(edges, a, e)
    [write_edge] = _edges_between(edges, a, p)
    assert (scrape_edge["id"], scrape_edge["kind"], scrape_edge["flow"]) == (
        f"dep:{alloy['scrape']['id']}",
        "scrape",
        "reverse",
    )
    assert scrape_edge["label"] == "監控採集・metrics 9100/TCP・/metrics"
    assert (write_edge["kind"], write_edge["flow"]) == ("dependency", "forward")
    assert not _edges_between(edges, e, a)


def test_graph_flow_follows_override_and_kind_default(client, alloy):
    scrape_kind = _kind(client, "metrics_scrape")
    client.put(
        f"/api/dependency-kinds/{scrape_kind['id']}",
        json={"name": scrape_kind["name"], "default_flow": "both"},
    )
    body = {
        "source_service_id": alloy["alloy"]["id"],
        "target_service_id": alloy["prometheus"]["id"],
        "kind_id": _kind(client, "data_write")["id"],
        "flow_override": "none",
    }
    client.put(f"/api/service-dependencies/{alloy['write']['id']}", json=body)
    _, edges = _graph(client, "dependencies")
    flows = {e["id"]: e["flow"] for e in edges}
    assert flows[f"dep:{alloy['scrape']['id']}"] == "both"
    assert flows[f"dep:{alloy['write']['id']}"] == "none"
    # 匯出保留原始欄位，可對照出相同的有效流向
    tables = client.get("/api/export/json").json()["tables"]
    kinds = {k["id"]: k["default_flow"] for k in tables["dependency_kinds"]}
    for row in tables["service_dependencies"]:
        assert (row["flow_override"] or kinds[row["kind_id"]]) == flows[f"dep:{row['id']}"]


def test_shared_network_projection_follows_kind_default(client, gluetun):
    shared = _kind(client, "shared_network")
    q, g = (f"service:{gluetun[k]['id']}" for k in ("qbit", "gluetun"))
    _, edges = _graph(client, "dependencies")
    assert [e["flow"] for e in _edges_between(edges, q, g)] == ["none"]
    client.put(
        f"/api/dependency-kinds/{shared['id']}",
        json={"name": shared["name"], "default_flow": "both"},
    )
    _, edges = _graph(client, "dependencies")
    assert [e["flow"] for e in _edges_between(edges, q, g)] == ["both"]
    [projection] = client.get(f"/api/services/{gluetun['qbit']['id']}").json()["uses"]
    assert (projection["readonly"], projection["flow_override"], projection["effective_flow"]) == (
        True,
        None,
        "both",
    )


def test_exposure_graph_ignores_flow(client, chain):
    db_kind = _kind(client, "database")
    client.put(
        f"/api/dependency-kinds/{db_kind['id']}",
        json={"name": db_kind["name"], "default_flow": "reverse"},
    )
    b, db = (f"service:{chain[k]['id']}" for k in ("B", "DB"))
    _, edges = _graph(client, "exposure", include_dependencies=True)
    [dep] = _edges_between(edges, b, db)
    # 存取圖仍按依賴方向追蹤，不帶流向
    assert dep["flow"] is None
    assert not _edges_between(edges, db, b)
