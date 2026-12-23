"""故障影響推演：由供應者追到使用者，列出直接／可能影響、最短原因鏈與未受波及的備援候選。"""

import socket
import sqlite3

import pytest

from tests.helpers import make_device


# 建立一筆紀錄並回傳內容。
def post(client, path: str, body: dict) -> dict:
    response = client.post(path, json=body)
    assert response.status_code == 201, response.text
    return response.json()


# 建立部署在 host 上的服務。
def service(client, name: str, host: dict, **fields) -> dict:
    return post(client, "/api/services", {"name": name, "host_device_id": host["id"], **fields})


# 登記「user 使用 provider」；flow 只影響資料流向圖，不該影響推演。
def uses(client, user: dict, provider: dict, code: str = "database", flow: str | None = None):
    kinds = client.get("/api/dependency-kinds").json()
    body = {
        "source_service_id": user["id"],
        "target_service_id": provider["id"],
        "kind_id": next(k["id"] for k in kinds if k["code"] == code),
        "flow_override": flow,
    }
    post(client, "/api/service-dependencies", body)


# 建立 Nginx 站台；locations 為路徑到目標服務。
def site(client, name: str, host: dict, locations: dict[str, dict]) -> dict:
    body = {"host_device_id": host["id"], "server_name": name}
    created = post(client, "/api/nginx-sites", body)
    for path, target in locations.items():
        body = {"path": path, "service_id": target["id"]}
        post(client, f"/api/nginx-sites/{created['id']}/locations", body)
    return created


# 建立通道，每台主機各一個 Connector。
def tunnel(client, name: str, *hosts: dict) -> dict:
    body = {"name": name, "connectors": [{"device_id": h["id"]} for h in hosts]}
    return post(client, "/api/tunnels", body)


# 建立存取網址與它的路徑。
def endpoint(client, url: str, *routes: dict) -> dict:
    return post(client, "/api/access-endpoints", {"url": url, "routes": list(routes)})


# 直接抵達服務的路徑。
def direct(target: dict, scope: str = "internal") -> dict:
    return {"scope": scope, "method": "direct", "service_id": target["id"]}


# 經站台的路徑，服務由 Location 決定。
def via_site(target: dict, scope: str = "internal") -> dict:
    return {"scope": scope, "method": "nginx", "nginx_site_id": target["id"]}


# 經通道直達服務的外網路徑。
def via_tunnel(channel: dict, target: dict) -> dict:
    return {
        "scope": "external",
        "method": "tunnel",
        "tunnel_id": channel["id"],
        "internal_address": "http://localhost:80",
        "service_id": target["id"],
    }


# 讀取推演結果。
def impact(client, kind: str, record: dict) -> dict:
    response = client.get(f"/api/impact/{kind}/{record['id']}")
    assert response.status_code == 200, response.text
    return response.json()


# 每個受影響對象的程度，依回傳順序。
def levels(result: dict) -> list[tuple[str, str, str]]:
    return [(i["kind"], i["label"], i["level"]) for i in result["items"]]


# 取出唯一一筆指定對象，重複或缺少都會失敗。
def find(result: dict, kind: str, label: str) -> dict:
    [item] = [i for i in result["items"] if (i["kind"], i["label"]) == (kind, label)]
    return item


# 原因鏈的（原因, 對象）序列，不含來源。
def chain(result: dict, kind: str, label: str) -> list[tuple[str, str]]:
    return [(s["reason"], s["label"]) for s in find(result, kind, label)["chain"]]


# ── 供電、安裝與部署 ──


def test_ups_reaches_host_vm_and_service(client):
    ups = make_device(client, "UPS-1", "UPS")
    host = make_device(client, "主機", "迷你主機", power_supply="ups", power_source_id=ups["id"])
    vm = make_device(client, "VM", "虛擬機", installed_in_id=host["id"])
    app = service(client, "應用", vm)
    other = make_device(client, "另一台", "NAS")
    service(client, "無關服務", other)
    result = impact(client, "device", ups)
    assert result["source"] == {
        "kind": "device",
        "id": ups["id"],
        "label": "UPS-1",
        "sublabel": "UPS",
        "link": f"/devices/{ups['id']}",
    }
    assert levels(result) == [
        ("device", "主機", "direct"),
        ("device", "VM", "possible"),
        ("service", "應用", "possible"),
    ]
    assert chain(result, "service", "應用") == [
        ("供電", "主機"),
        ("安裝於", "VM"),
        ("部署於", "應用"),
    ]
    item = find(result, "service", "應用")
    assert (item["id"], item["sublabel"], item["link"]) == (
        app["id"],
        "VM",
        f"/services/{app['id']}",
    )
    # 往下推演，不會反過來把宿主或電源列為受影響
    assert levels(impact(client, "device", vm)) == [("service", "應用", "direct")]


def test_deployments_on_a_device_are_direct(client):
    host = make_device(client, "主機", "迷你主機")
    service(client, "應用", host)
    site(client, "a.example.com", host, {})
    tunnel(client, "home", host)
    assert levels(impact(client, "device", host)) == [
        ("service", "應用", "direct"),
        ("nginx", "a.example.com:80", "direct"),
        ("connector", "home（主機）", "direct"),
        ("tunnel", "home", "possible"),
    ]


def test_isolated_device_has_no_impact(client):
    lonely = make_device(client, "孤立", "NAS")
    assert impact(client, "device", lonely)["items"] == []


# 與關聯圖的預設一致：已淘汰／已轉出的設備不算在內，但可以作為來源查詢。
def test_inactive_devices_are_not_affected(client):
    ups = make_device(client, "UPS-1", "UPS")
    power = {"power_supply": "ups", "power_source_id": ups["id"]}
    old = make_device(client, "舊主機", "迷你主機", status="retired", **power)
    service(client, "舊服務", old)
    assert impact(client, "device", ups)["items"] == []
    assert levels(impact(client, "device", old)) == [("service", "舊服務", "direct")]


# 已淘汰主機裡的服務、站台與 VM 早已停用：不因依賴或 Location 被列入，也不再往下牽連網址。
def test_contents_of_inactive_hosts_are_not_affected(client):
    host = make_device(client, "主機", "NAS")
    old = make_device(client, "舊主機", "Proxmox 主機", status="retired")
    vm = make_device(client, "舊 VM", "虛擬機", installed_in_id=old["id"])
    db = service(client, "資料庫", host)
    for name, where in (("舊應用", old), ("舊 VM 應用", vm)):
        app = service(client, name, where)
        uses(client, app, db)
        endpoint(client, f"http://old-{app['id']}.lan", direct(app))
    site(client, "old.lan", old, {"/": db})
    assert impact(client, "service", db)["items"] == []
    # 來源本身在已淘汰主機裡時仍可推演
    assert impact(client, "device", vm)["items"][0]["label"] == "舊 VM 應用"
    assert len(impact(client, "service", app)["items"]) == 1


# ── 服務依賴、共用網路與入口 ──


def test_host_maintenance_reaches_remote_user_but_not_its_host(client):
    host = make_device(client, "主機", "Proxmox 主機")
    vm = make_device(client, "VM", "虛擬機", installed_in_id=host["id"])
    remote = make_device(client, "另一台主機", "NAS")
    db = service(client, "資料庫", vm)
    app = service(client, "應用", remote)
    uses(client, app, db)
    endpoint(client, "http://app.lan", direct(app))
    result = impact(client, "device", host)
    assert levels(result) == [
        ("device", "VM", "direct"),
        ("service", "資料庫", "possible"),
        ("service", "應用", "possible"),
        ("endpoint", "http://app.lan/", "possible"),
    ]
    assert chain(result, "endpoint", "http://app.lan/") == [
        ("安裝於", "VM"),
        ("部署於", "資料庫"),
        ("依賴：資料庫", "應用"),
        ("內網路徑抵達此服務", "http://app.lan/"),
    ]


@pytest.mark.parametrize("flow", [None, "forward", "reverse", "both", "none"])
def test_dependency_direction_ignores_data_flow(client, flow):
    host = make_device(client, "主機", "NAS")
    db = service(client, "資料庫", host)
    app = service(client, "應用", host)
    uses(client, app, db, flow=flow)
    # 一般依賴即使只有一層也只是可能影響
    assert levels(impact(client, "service", db)) == [("service", "應用", "possible")]
    assert impact(client, "service", app)["items"] == []


def test_shared_network_is_direct(client):
    host = make_device(client, "主機", "NAS")
    vpn = service(client, "Gluetun", host)
    shared = {"network_mode": "service", "network_target_id": vpn["id"]}
    bt = service(client, "qBittorrent", host, **shared)
    uses(client, bt, vpn, "gateway")
    result = impact(client, "service", vpn)
    assert levels(result) == [("service", "qBittorrent", "direct")]
    assert chain(result, "service", "qBittorrent") == [("共用網路", "qBittorrent")]
    assert impact(client, "service", bt)["items"] == []


@pytest.mark.parametrize(
    ("code", "reason"), [("metrics_scrape", "監控採集"), ("health_check", "健康檢查")]
)
def test_monitoring_is_only_a_hint_and_does_not_spread(client, code, reason):
    host = make_device(client, "主機", "NAS")
    monitor = make_device(client, "監控主機", "NAS")
    exporter = service(client, "Exporter", host)
    prometheus = service(client, "Prometheus", monitor)
    grafana = service(client, "Grafana", monitor)
    uses(client, prometheus, exporter, code)
    uses(client, grafana, prometheus, "data_query")
    endpoint(client, "http://prom.lan", direct(prometheus))
    result = impact(client, "device", host)
    assert levels(result) == [
        ("service", "Exporter", "direct"),
        ("service", "Prometheus", "monitoring"),
    ]
    assert chain(result, "service", "Prometheus") == [
        ("部署於", "Exporter"),
        (reason, "Prometheus"),
    ]
    # 同時真的依賴時，以依賴為準，不再另列監控提示
    uses(client, prometheus, exporter, "api")
    assert find(impact(client, "device", host), "service", "Prometheus")["level"] == "possible"


def test_cycles_and_same_names_are_counted_once(client):
    one = make_device(client, "主機一", "NAS")
    two = make_device(client, "主機二", "NAS")
    a = service(client, "同名", one)
    b = service(client, "同名", two)
    c = service(client, "C", two)
    uses(client, a, b)
    uses(client, b, a)
    uses(client, c, a)
    uses(client, c, b)
    uses(client, c, a, "cache")
    result = impact(client, "service", a)
    assert [(i["id"], i["sublabel"]) for i in result["items"]] == [
        (b["id"], "主機二"),
        (c["id"], "主機二"),
    ]
    # C 有一層與兩層兩種到達方式，取最短的一層
    assert len(find(result, "service", "C")["chain"]) == 1
    assert all(step["id"] != a["id"] for i in result["items"] for step in i["chain"])


def test_equal_length_chain_prefers_smaller_id(client):
    host = make_device(client, "主機", "NAS")
    db = service(client, "DB", host)
    first, second = service(client, "甲", host), service(client, "乙", host)
    top = service(client, "頂層", host)
    # 刻意先登記識別碼較大的一條，結果不應受登記順序影響
    uses(client, top, second)
    uses(client, top, first)
    uses(client, second, db)
    uses(client, first, db)
    assert [
        s["label"] for s in find(impact(client, "service", db), "service", "頂層")["chain"]
    ] == [
        "甲",
        "頂層",
    ]


# ── Nginx Location ──


def test_only_matching_location_is_affected(client):
    proxy = make_device(client, "代理主機", "NAS")
    host = make_device(client, "主機", "NAS")
    web, api, idle = (service(client, n, host) for n in ("Web", "API", "無網址"))
    web_site = site(client, "x.lan", proxy, {"/": web, "/api/": api})
    site(client, "y.lan", proxy, {"/": idle})
    endpoint(client, "http://x.lan", via_site(web_site))
    endpoint(client, "http://x.lan/docs", via_site(web_site))
    result = impact(client, "service", api)
    # /docs 走 Web 的規則，不受 API 影響；站台只有這條規則失效，不擴散到站台的其他網址
    assert levels(result) == [
        ("endpoint", "http://x.lan/", "direct"),
        ("nginx", "x.lan:80", "possible"),
    ]
    assert chain(result, "endpoint", "http://x.lan/") == [
        ("內網路徑經 Location /api/ 抵達此服務", "http://x.lan/")
    ]
    assert chain(result, "nginx", "x.lan:80") == [("Location /api/ 代理到此服務", "x.lan:80")]
    # 沒有登記網址的站台規則仍要提示，否則維護前看不到
    assert levels(impact(client, "service", idle)) == [("nginx", "y.lan:80", "possible")]
    # 站台本身故障則所有網址都受影響，後面的服務不受影響
    assert levels(impact(client, "nginx", web_site)) == [
        ("endpoint", "http://x.lan/", "direct"),
        ("endpoint", "http://x.lan/docs", "direct"),
    ]


# ── 備援 ──


# 備援候選的種類與名稱，以及是否每條受影響的路徑都有候選。
def backups(item: dict) -> tuple[list[tuple[str, str]], bool]:
    return [(a["kind"], a["label"]) for a in item["alternatives"]], item["covered"]


def test_connectors_on_the_same_host_are_not_backups(client):
    host = make_device(client, "主機", "Proxmox 主機")
    vm = make_device(client, "VM", "虛擬機", installed_in_id=host["id"])
    far = make_device(client, "遠端", "NAS")
    app = service(client, "應用", far)
    shared = tunnel(client, "home", host, vm)
    endpoint(client, "https://app.example.com", via_tunnel(shared, app))
    result = impact(client, "device", host)
    assert backups(find(result, "tunnel", "home")) == ([], False)
    assert backups(find(result, "endpoint", "https://app.example.com/")) == ([], False)


def test_unaffected_connector_is_a_candidate(client):
    host = make_device(client, "主機", "NAS")
    other = make_device(client, "備援主機", "NAS")
    retired = make_device(client, "退役主機", "NAS", status="retired")
    far = make_device(client, "遠端", "NAS")
    app = service(client, "應用", far)
    channel = tunnel(client, "home", host, other, retired)
    endpoint(client, "https://app.example.com", via_tunnel(channel, app))
    result = impact(client, "device", host)
    expected = ([("connector", "home（備援主機）")], True)
    assert backups(find(result, "tunnel", "home")) == expected
    url = find(result, "endpoint", "https://app.example.com/")
    assert backups(url) == expected
    assert "備援主機" in url["alternatives"][0]["reason"]
    assert url["alternatives"][0]["link"] == f"/tunnels/{channel['id']}"
    # 從 Connector 本身發起也一樣，來源不列入
    source = channel["connectors"][0]
    result = impact(client, "connector", source)
    assert levels(result) == [
        ("tunnel", "home", "direct"),
        ("endpoint", "https://app.example.com/", "possible"),
    ]
    assert backups(find(result, "tunnel", "home")) == expected
    # 服務本身故障時，換 Connector 也沒有用
    result = impact(client, "service", app)
    assert backups(find(result, "endpoint", "https://app.example.com/")) == ([], False)


def test_backup_route_must_share_url_scope_and_service(client):
    proxy = make_device(client, "代理主機", "NAS")
    spare = make_device(client, "備用代理", "NAS")
    host = make_device(client, "主機", "NAS")
    app, other = service(client, "應用", host), service(client, "別的服務", host)
    main = site(client, "app.lan", proxy, {"/": app})
    same = site(client, "app.lan", spare, {"/": app})
    wrong = site(client, "wrong.lan", spare, {"/": other})
    # 外網的同網址與抵達其他服務的路徑都不是內網路徑的備援
    url = endpoint(
        client, "http://app.lan", via_site(main), via_site(wrong), via_site(same, "external")
    )
    item = find(impact(client, "nginx", main), "endpoint", "http://app.lan/")
    assert backups(item) == ([], False)
    route = {**via_site(same)}
    response = client.post(f"/api/access-endpoints/{url['id']}/routes", json=route)
    assert response.status_code == 201, response.text
    item = find(impact(client, "nginx", main), "endpoint", "http://app.lan/")
    assert backups(item) == ([("route", "內網・Nginx app.lan:80 → 應用")], True)
    assert item["alternatives"][0]["link"] == f"/access/{url['id']}"
    # 兩個站台都在同一台主機時沒有備援
    client.put(
        f"/api/devices/{spare['id']}",
        json={"name": "備用代理", "type_id": spare["type_id"], "installed_in_id": proxy["id"]},
    )
    item = find(impact(client, "device", proxy), "endpoint", "http://app.lan/")
    assert backups(item) == ([], False)


# 使用中的對象還留著對已淘汰設備的舊關聯（供電、依賴）時，仍是合理的候選；裝在已淘汰主機裡的不是。
def test_stale_relations_do_not_hide_backups(client):
    proxy = make_device(client, "代理主機", "NAS")
    host = make_device(client, "主機", "NAS")
    old = make_device(client, "舊主機", "Proxmox 主機", status="retired")
    old_ups = make_device(client, "舊 UPS", "UPS", status="retired")
    power = {"power_supply": "ups", "power_source_id": old_ups["id"]}
    spare = make_device(client, "備用代理", "NAS", **power)
    old_vm = make_device(client, "舊 VM", "虛擬機", installed_in_id=old["id"])
    app = service(client, "應用", host)
    uses(client, app, service(client, "舊快取", old), "cache")
    main, same, gone = (site(client, "app.lan", d, {"/": app}) for d in (proxy, spare, old_vm))
    endpoint(client, "http://app.lan", via_site(main), via_site(same), via_site(gone))
    item = find(impact(client, "nginx", main), "endpoint", "http://app.lan/")
    assert backups(item) == ([("route", "內網・Nginx app.lan:80 → 應用")], True)
    assert "備用代理" in item["alternatives"][0]["reason"]


# 一條路徑抵達多個服務時逐一列出；網址本身沒有對應規則不算缺少備援。
def test_route_reaching_several_services_lists_each(client):
    proxy = make_device(client, "代理主機", "NAS")
    spare = make_device(client, "備用代理", "NAS")
    host = make_device(client, "主機", "NAS")
    paths = {"/api/": service(client, "API", host), "/web/": service(client, "Web", host)}
    main, same = site(client, "x.lan", proxy, paths), site(client, "x.lan", spare, paths)
    endpoint(client, "http://x.lan", via_site(main), via_site(same))
    item = find(impact(client, "nginx", main), "endpoint", "http://x.lan/")
    assert backups(item) == (
        [("route", f"內網・Nginx x.lan:80 → {name}") for name in ("API", "Web")],
        True,
    )


# 以展開 Location 後的有效網址比較，不同筆登記也能互為替代。
def test_backup_compares_effective_url(client):
    proxy = make_device(client, "代理主機", "NAS")
    app = service(client, "應用", make_device(client, "主機", "NAS"))
    main = site(client, "x.lan", proxy, {"/api/": app})
    endpoint(client, "http://x.lan", via_site(main))
    endpoint(client, "http://x.lan/api/", direct(app))
    item = find(impact(client, "nginx", main), "endpoint", "http://x.lan/")
    assert backups(item) == ([("route", "內網・直接連線 → 應用")], True)


# 通道與站台都經過時，站台停機不能用其他 Connector 補救；只有 Connector 停機才可以。
def test_tunnel_through_site_needs_both(client):
    hosts = [make_device(client, name, "NAS") for name in ("甲", "乙", "代理主機", "主機")]
    app = service(client, "應用", hosts[3])
    proxy = site(client, "x.example.com", hosts[2], {"/": app})
    channel = tunnel(client, "home", hosts[0], hosts[1])
    route = {
        "scope": "external",
        "method": "tunnel_nginx",
        "tunnel_id": channel["id"],
        "nginx_site_id": proxy["id"],
        "internal_address": "http://proxy:80",
    }
    endpoint(client, "https://x.example.com", route)
    url = ("endpoint", "https://x.example.com/")
    assert backups(find(impact(client, "nginx", proxy), *url)) == ([], False)
    expected = ([("connector", "home（乙）")], True)
    assert backups(find(impact(client, "device", hosts[0]), *url)) == expected


# 內網有替代、外網沒有時，不能把整個網址說成有備援。
def test_partially_covered_endpoint(client):
    proxy = make_device(client, "代理主機", "NAS")
    host = make_device(client, "主機", "NAS")
    app = service(client, "應用", host)
    main = site(client, "app.lan", proxy, {"/": app})
    url = "http://app.lan"
    endpoint(client, url, via_site(main), direct(app), via_site(main, "external"))
    item = find(impact(client, "nginx", main), "endpoint", "http://app.lan/")
    assert backups(item) == ([("route", "內網・直接連線 → 應用")], False)


# ── API 邊界 ──


@pytest.mark.parametrize("kind", ["device", "service", "nginx", "connector"])
def test_unknown_source_is_404_and_login_required(anon_client, kind):
    assert anon_client.get(f"/api/impact/{kind}/1").status_code == 401
    admin = {"username": "admin", "password": "correct horse battery"}
    anon_client.post("/api/auth/setup", json=admin)
    response = anon_client.get(f"/api/impact/{kind}/99999")
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "not_found"


def test_impact_is_read_only_and_offline(client, monkeypatch):
    host = make_device(client, "主機", "NAS")
    app = service(client, "應用", host)
    endpoint(client, "http://app.lan", direct(app))
    path = client.app.state.settings.database_path

    def dump() -> list[str]:
        with sqlite3.connect(path) as db:
            return [line for line in db.iterdump() if 'INTO "sessions"' not in line]

    def refuse(*_args, **_kwargs):
        raise AssertionError("推演不得連線到外部")

    before = dump()
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    assert len(impact(client, "device", host)["items"]) == 2
    assert dump() == before
