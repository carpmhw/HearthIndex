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


# 站台本身會停機，但經由 Location 的原因更短時改用較短的；同站台的其他網址仍以站台停機解釋。
def test_site_uses_shorter_location_reason(client):
    host = make_device(client, "主機", "Proxmox 主機")
    outer = make_device(client, "外層", "虛擬機", installed_in_id=host["id"])
    inner = make_device(client, "內層", "虛擬機", installed_in_id=outer["id"])
    far = make_device(client, "遠端", "NAS")
    app, other = service(client, "A", host), service(client, "其他", far)
    # 兩者互相依賴形成循環，不影響最短鏈
    uses(client, app, other)
    uses(client, other, app)
    remote = service(client, "無關", far)
    proxy = site(client, "x.lan", inner, {"/": app, "/a/": app, "/remote/": remote})
    endpoint(client, "http://x.lan/remote/", via_site(proxy))
    result = impact(client, "device", host)
    assert [i["label"] for i in result["items"]].count("x.lan:80") == 1
    # 同一服務有多條規則時固定取路徑排序最前的
    assert chain(result, "nginx", "x.lan:80") == [
        ("部署於", "A"),
        ("Location / 代理到此服務", "x.lan:80"),
    ]
    assert find(result, "nginx", "x.lan:80")["level"] == "possible"
    assert chain(result, "endpoint", "http://x.lan/remote/") == [
        ("安裝於", "外層"),
        ("安裝於", "內層"),
        ("部署於", "x.lan:80"),
        ("內網路徑經此站台", "http://x.lan/remote/"),
    ]


# 同長時依前一步的種類與 ID 決定：設備先於服務，服務之間取 ID 較小者，與登記順序無關。
def test_equal_length_site_reason_is_stable(client):
    host = make_device(client, "主機", "Proxmox 主機")
    outer = make_device(client, "外層", "虛擬機", installed_in_id=host["id"])
    inner = make_device(client, "內層", "虛擬機", installed_in_id=outer["id"])
    first, second = service(client, "甲", host), service(client, "乙", host)
    site(client, "near.lan", outer, {"/": first})
    site(client, "deep.lan", inner, {"/a/": second, "/b/": first})
    result = impact(client, "device", host)
    assert chain(result, "nginx", "near.lan:80") == [("安裝於", "外層"), ("部署於", "near.lan:80")]
    assert chain(result, "nginx", "deep.lan:80") == [
        ("部署於", "甲"),
        ("Location /b/ 代理到此服務", "deep.lan:80"),
    ]


# 來源監控著依賴它的服務時，提示會繞回來源，但來源不列入。
def test_hint_back_to_source_is_ignored(client):
    host = make_device(client, "主機", "NAS")
    source, user = service(client, "來源", host), service(client, "使用者", host)
    uses(client, user, source)
    uses(client, source, user, "metrics_scrape")
    assert levels(impact(client, "service", source)) == [("service", "使用者", "possible")]


# 監控提示即使比較短，也不取代實際依賴的原因與程度。
def test_real_dependency_wins_over_shorter_hint(client):
    host = make_device(client, "主機", "Proxmox 主機")
    vm = make_device(client, "VM", "虛擬機", installed_in_id=host["id"])
    exporter, db = service(client, "Exporter", host), service(client, "資料庫", vm)
    monitor = service(client, "監控", make_device(client, "監控主機", "NAS"))
    uses(client, monitor, exporter, "metrics_scrape")
    uses(client, monitor, db)
    result = impact(client, "device", host)
    assert find(result, "service", "監控")["level"] == "possible"
    assert chain(result, "service", "監控") == [
        ("安裝於", "VM"),
        ("部署於", "資料庫"),
        ("依賴：資料庫", "監控"),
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


# 只經由已淘汰／已轉出宿主（含其中的 VM）上站台的網址早已不通，後面的服務停機不會再牽連它。
@pytest.mark.parametrize("status", ["retired", "transferred"])
@pytest.mark.parametrize("nested", [False, True])
def test_route_through_excluded_site_is_ignored(client, status, nested):
    host = make_device(client, "主機", "NAS")
    old = make_device(client, "舊主機", "Proxmox 主機", status=status)
    where = make_device(client, "舊 VM", "虛擬機", installed_in_id=old["id"]) if nested else old
    app = service(client, "應用", host)
    gone, other = site(client, "x.lan", where, {"/": app}), site(client, "y.lan", old, {"/": app})
    endpoint(client, "http://x.lan", via_site(gone), via_site(other))
    assert impact(client, "service", app)["items"] == []
    # 同一網址另有有效路徑時仍要列入一次，原因也只來自有效路徑
    live = site(client, "z.lan", make_device(client, "代理主機", "NAS"), {"/": app})
    endpoint(client, "http://z.lan", via_site(gone), via_site(live), direct(app, "external"))
    result = impact(client, "service", app)
    assert levels(result) == [
        ("endpoint", "http://z.lan/", "direct"),
        ("nginx", "z.lan:80", "possible"),
    ]
    # 明確查詢舊站台時照常列出它的網址；另一個舊站台不能當候選，使用中的可以
    result = impact(client, "nginx", gone)
    assert levels(result) == [
        ("endpoint", "http://x.lan/", "direct"),
        ("endpoint", "http://z.lan/", "direct"),
    ]
    assert backups(find(result, "endpoint", "http://x.lan/")) == ([], False)
    assert backups(find(result, "endpoint", "http://z.lan/")) == (
        [("route", "內網・Nginx z.lan:80 → 應用")],
        True,
    )


# 查詢舊紀錄時視同它所在的主機仍在運作：站台、服務與 Connector 都在同一台舊主機時，網址照常列出，
# 但同主機的其他對象不列入，也不當候選。
@pytest.mark.parametrize("nested", [False, True])
def test_old_records_on_the_same_host_can_be_queried(client, nested):
    old = make_device(client, "舊主機", "Proxmox 主機", status="retired")
    inside = make_device(client, "舊 VM", "虛擬機", installed_in_id=old["id"]) if nested else old
    app = service(client, "舊服務", inside)
    proxy, spare = (site(client, name, old, {"/": app}) for name in ("a.lan", "b.lan"))
    channel = tunnel(client, "舊通道", old)
    endpoint(client, "http://old.lan", via_site(proxy), via_site(spare))
    endpoint(client, "https://old.example.com", via_tunnel(channel, app))
    lan = ("endpoint", "http://old.lan/", "direct")
    result = impact(client, "nginx", proxy)
    assert levels(result) == [lan]
    assert backups(result["items"][0]) == ([], False)
    assert levels(impact(client, "service", app)) == [
        lan,
        ("endpoint", "https://old.example.com/", "direct"),
    ]
    assert levels(impact(client, "connector", channel["connectors"][0])) == [
        ("tunnel", "舊通道", "direct"),
        ("endpoint", "https://old.example.com/", "possible"),
    ]


# 例外只及於來源所在的主機；舊站台指向另一台已淘汰主機的規則仍視為失效。
def test_querying_old_site_still_ignores_other_retired_hosts(client):
    old = make_device(client, "舊主機", "NAS", status="retired")
    gone = service(client, "B", make_device(client, "另一台舊主機", "NAS", status="retired"))
    app = service(client, "A", make_device(client, "主機", "NAS"))
    main = site(client, "x.lan", old, {"/api/": app, "/old/": gone})
    spare = site(client, "x.lan", make_device(client, "備用代理", "NAS"), {"/api/": app})
    endpoint(client, "http://x.lan", via_site(main), via_site(spare))
    item = find(impact(client, "nginx", main), "endpoint", "http://x.lan/")
    assert backups(item) == ([("route", "內網・Nginx x.lan:80 → A")], True)


# 查詢舊紀錄時，同一台舊主機的其他對象本來就不會有候選，不能算成這次的備援缺口。
def test_old_neighbours_do_not_lower_coverage(client):
    old = make_device(client, "舊主機", "NAS", status="retired")
    new = make_device(client, "新主機", "NAS")
    app = service(client, "A", make_device(client, "主機", "NAS"))
    paths = {"/api/": app, "/old/": service(client, "B", old)}
    channel = tunnel(client, "home", old, new)
    live = site(client, "x.example.com", make_device(client, "代理主機", "NAS"), paths)
    route = {
        "scope": "external",
        "method": "tunnel_nginx",
        "tunnel_id": channel["id"],
        "nginx_site_id": live["id"],
        "internal_address": "http://proxy:80",
    }
    endpoint(client, "https://x.example.com", route)
    result = impact(client, "connector", channel["connectors"][0])
    item = find(result, "endpoint", "https://x.example.com/")
    assert backups(item) == ([("connector", "home（新主機）")], True)
    # 查詢舊主站、備站只承接 /api/ 時也一樣
    main = site(client, "y.lan", old, paths)
    spare = site(client, "y.lan", new, {"/api/": app})
    endpoint(client, "http://y.lan", via_site(main), via_site(spare))
    item = find(impact(client, "nginx", main), "endpoint", "http://y.lan/")
    assert backups(item) == ([("route", "內網・Nginx y.lan:80 → A")], True)


# 只填位址、沒有綁定服務的規則無從比較替代，站台停機時仍要列出網址。
def test_route_without_service_is_listed_without_backup(client):
    main = site(client, "x.lan", make_device(client, "代理主機", "NAS"), {})
    body = {"path": "/", "upstream": "http://192.168.1.9:80"}
    post(client, f"/api/nginx-sites/{main['id']}/locations", body)
    endpoint(client, "http://x.lan", via_site(main))
    result = impact(client, "nginx", main)
    assert levels(result) == [("endpoint", "http://x.lan/", "direct")]
    assert backups(result["items"][0]) == ([], False)


# 指向已淘汰宿主上服務的 Location 早就失效，不該把完整備援降為部分；宿主還在使用時才算缺口。
@pytest.mark.parametrize(("status", "covered"), [("retired", True), ("active", False)])
def test_excluded_location_does_not_lower_coverage(client, status, covered):
    proxy, spare = make_device(client, "代理主機", "NAS"), make_device(client, "備用代理", "NAS")
    app = service(client, "A", make_device(client, "主機", "NAS"))
    old = service(client, "B", make_device(client, "B 主機", "NAS", status=status))
    main = site(client, "x.lan", proxy, {"/api/": app, "/old/": old})
    endpoint(
        client,
        "http://x.lan",
        via_site(main),
        via_site(site(client, "x.lan", spare, {"/api/": app})),
    )
    item = find(impact(client, "nginx", main), "endpoint", "http://x.lan/")
    assert backups(item) == ([("route", "內網・Nginx x.lan:80 → A")], covered)
    assert item["level"] == "direct"


# 站台的規則全部指向已淘汰宿主時，整條路徑視為原本就不通。
def test_route_with_only_excluded_services_is_ignored(client):
    old = make_device(client, "舊主機", "NAS", status="retired")
    paths = {"/a/": service(client, "甲", old), "/b/": service(client, "乙", old)}
    main = site(client, "x.lan", make_device(client, "代理主機", "NAS"), paths)
    endpoint(client, "http://x.lan", via_site(main))
    assert impact(client, "nginx", main)["items"] == []


# 這次才跟著停機的服務原本有效，仍算缺少備援的分支，不能和已淘汰的一樣略過。
def test_service_going_down_now_still_counts(client):
    proxy, spare = make_device(client, "代理主機", "NAS"), make_device(client, "備用代理", "NAS")
    app = service(client, "A", make_device(client, "主機", "NAS"))
    paths = {"/api/": app, "/local/": service(client, "B", proxy)}
    sites = [site(client, "x.lan", where, paths) for where in (proxy, spare)]
    endpoint(client, "http://x.lan", *map(via_site, sites))
    item = find(impact(client, "device", proxy), "endpoint", "http://x.lan/")
    assert backups(item) == ([("route", "內網・Nginx x.lan:80 → A")], False)
    # 只停站台時 B 仍在，兩條分支都有候選
    assert find(impact(client, "nginx", sites[0]), "endpoint", "http://x.lan/")["covered"]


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
