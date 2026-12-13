import json

import pytest
from sqlalchemy.orm import Session

from app.models import AccessReview
from tests.helpers import make_device, make_interface


@pytest.fixture
def world(client):
    """NAS-1（192.168.50.10）跑 Nginx 站台 app.example.com:80：`/` → 前端、`/api/` → 後端、`/raw/` 只填位址。
    VM-1 有兩個 IP，跑前端（3000）與後端（8000）；迷你主機跑 Tunnel home。"""
    nas = make_device(client, "NAS-1", "NAS")
    nic = make_interface(client, nas["id"], mac="00:11:32:00:40:01")
    client.post(f"/api/interfaces/{nic['id']}/ip-assignments", json={"ip": "192.168.50.10"})
    vm = make_device(client, "VM-1", "虛擬機")
    for mac, ip in [("00:11:32:00:40:02", "192.168.50.31"), ("00:11:32:00:40:03", "192.168.50.32")]:
        n = make_interface(client, vm["id"], mac=mac)
        client.post(f"/api/interfaces/{n['id']}/ip-assignments", json={"ip": ip})
    mini = make_device(client, "迷你主機-1", "迷你主機")
    front = client.post(
        "/api/services",
        json={
            "name": "前端",
            "host_device_id": vm["id"],
            "ports": [{"host_port": 3000, "transport": "tcp", "app_protocol": "http"}],
        },
    ).json()
    back = client.post(
        "/api/services",
        json={
            "name": "後端",
            "host_device_id": vm["id"],
            "ports": [{"host_port": 8000, "transport": "tcp", "app_protocol": "http"}],
        },
    ).json()
    site = client.post(
        "/api/nginx-sites",
        json={"host_device_id": nas["id"], "server_name": "app.example.com", "listen_port": 80},
    ).json()
    for body in [
        {"path": "/", "service_id": front["id"]},
        {"path": "/api/", "service_id": back["id"]},
        {"path": "/raw/", "upstream": "http://192.168.50.31:8000"},
    ]:
        client.post(f"/api/nginx-sites/{site['id']}/locations", json=body)
    tunnel = client.post(
        "/api/tunnels", json={"name": "home", "connectors": [{"device_id": mini["id"]}]}
    ).json()
    return {"nas": nas, "vm": vm, "front": front, "back": back, "site": site, "tunnel": tunnel}


def _endpoint(client, url, *routes, **fields):
    response = client.post(
        "/api/access-endpoints", json={"url": url, "routes": list(routes), **fields}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _nginx(world, scope="internal", **fields):
    return {"scope": scope, "method": "nginx", "nginx_site_id": world["site"]["id"], **fields}


def _tunnel_nginx(world, **fields):
    return {
        "scope": "external",
        "method": "tunnel_nginx",
        "tunnel_id": world["tunnel"]["id"],
        "nginx_site_id": world["site"]["id"],
        "internal_address": "http://192.168.50.10:80",
        **fields,
    }


def _service(client, service):
    return client.get(f"/api/services/{service['id']}").json()


def _names(client, **params):
    return [s["name"] for s in client.get("/api/services", params=params).json()]


# ── 2.1 網址、路徑與核對 API ──


def test_access_api_requires_login(anon_client):
    assert anon_client.get("/api/access-endpoints").status_code == 401
    assert anon_client.post("/api/access-endpoints", json={"url": "https://x"}).status_code == 401
    assert anon_client.get("/api/access-reviews").status_code == 401


def test_four_methods_and_their_required_fields(client, world):
    direct = {"scope": "internal", "method": "direct", "service_id": world["front"]["id"]}
    tunnel = {
        "scope": "external",
        "method": "tunnel",
        "tunnel_id": world["tunnel"]["id"],
        "internal_address": "http://localhost:3000",
        "service_id": world["front"]["id"],
        "dns_provider": "cloudflare",
    }
    endpoint = _endpoint(
        client, "https://app.example.com", direct, _nginx(world), tunnel, _tunnel_nginx(world)
    )
    assert [r["method"] for r in endpoint["routes"]] == [
        "direct",
        "nginx",
        "tunnel",
        "tunnel_nginx",
    ]
    assert endpoint["routes"][1]["nginx_site"] == {
        "id": world["site"]["id"],
        "name": "app.example.com:80",
    }


@pytest.mark.parametrize(
    ("route", "field"),
    [
        ({"scope": "internal", "method": "direct"}, "service_id"),
        ({"scope": "internal", "method": "nginx"}, "nginx_site_id"),
        ({"scope": "external", "method": "tunnel", "internal_address": "http://x"}, "tunnel_id"),
        ({"scope": "external", "method": "tunnel", "tunnel_id": "T"}, "internal_address"),
        (
            {
                "scope": "external",
                "method": "tunnel_nginx",
                "tunnel_id": "T",
                "internal_address": "http://x",
            },
            "nginx_site_id",
        ),
    ],
)
def test_missing_required_relation_is_422(client, world, route, field):
    route = {k: (world["tunnel"]["id"] if v == "T" else v) for k, v in route.items()}
    response = client.post(
        "/api/access-endpoints", json={"url": "https://app.example.com", "routes": [route]}
    )
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == f"routes.0.{field}"
    # 不寫入部分資料
    assert client.get("/api/access-endpoints").json() == []


def test_proxy_route_cannot_carry_separate_service(client, world):
    response = client.post(
        "/api/access-endpoints",
        json={
            "url": "https://app.example.com",
            "routes": [_tunnel_nginx(world, service_id=world["back"]["id"])],
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "routes.0.service_id"
    assert "Location" in response.json()["detail"]["message"]


def test_dns_and_cloudflare_conditions(client, world):
    endpoint = _endpoint(client, "https://app.example.com")
    url = f"/api/access-endpoints/{endpoint['id']}/routes"
    # Cloudflare DNS 的直接連線與 Nginx 需選橘雲／灰雲
    missing = client.post(url, json=_nginx(world, "external", dns_provider="cloudflare"))
    assert missing.status_code == 422
    assert missing.json()["detail"]["field"] == "cf_proxy"
    grey = client.post(
        url, json=_nginx(world, "external", dns_provider="cloudflare", cf_proxy="dns_only")
    )
    assert grey.status_code == 201
    # 無 Tunnel 的 Cloudflare DNS：灰雲經 Nginx，不需要 Tunnel
    assert grey.json()["tunnel"] is None
    assert grey.json()["targets"][0]["service"]["name"] == "前端"
    orange = client.put(
        f"/api/access-routes/{grey.json()['id']}",
        json=_nginx(world, "external", dns_provider="cloudflare", cf_proxy="proxied"),
    )
    assert orange.json()["cf_proxy"] == "proxied"
    assert orange.json()["tunnel"] is None
    # Tunnel 沒有灰雲選項；非 Cloudflare DNS 沒有 Proxy 設定
    tunnel_grey = client.post(
        url, json=_tunnel_nginx(world, dns_provider="cloudflare", cf_proxy="dns_only")
    )
    assert tunnel_grey.status_code == 422
    assert "灰雲" in tunnel_grey.json()["detail"]["message"]
    other = client.post(url, json=_nginx(world, dns_provider="internal", cf_proxy="proxied"))
    assert other.status_code == 422
    # 網域未填 DNS 代管時記為不詳
    unknown = client.post(url, json=_nginx(world))
    assert unknown.json()["dns_provider"] == "unknown"


def test_ip_endpoint_has_no_dns_fields_and_switching_clears_them(client, world):
    endpoint = _endpoint(client, "http://192.168.50.20:2283/api/")
    assert (endpoint["url"], endpoint["is_ip"]) == ("http://192.168.50.20:2283/api/", True)
    url = f"/api/access-endpoints/{endpoint['id']}/routes"
    for field, value in [
        ("dns_provider", "cloudflare"),
        ("cf_proxy", "proxied"),
        ("access_protected", True),
    ]:
        response = client.post(url, json={**_nginx(world), field: value})
        assert response.status_code == 422
        assert response.json()["detail"]["field"] == field
    assert client.post(url, json=_nginx(world)).json()["dns_provider"] is None

    domain = _endpoint(
        client,
        "https://app.example.com",
        _nginx(
            world, "external", dns_provider="cloudflare", cf_proxy="proxied", access_protected=True
        ),
    )
    changed = client.put(
        f"/api/access-endpoints/{domain['id']}", json={"url": "http://192.168.50.21"}
    ).json()
    route = changed["routes"][0]
    assert (route["dns_provider"], route["cf_proxy"], route["access_protected"]) == (
        None,
        None,
        False,
    )


def test_switching_method_must_clear_old_relations(client, world):
    endpoint = _endpoint(client, "https://app.example.com", _tunnel_nginx(world))
    route_id = endpoint["routes"][0]["id"]
    leftover = client.put(
        f"/api/access-routes/{route_id}",
        json={**_tunnel_nginx(world), "method": "nginx", "scope": "internal"},
    )
    assert leftover.status_code == 422
    assert leftover.json()["detail"]["field"] in {"tunnel_id", "internal_address"}
    switched = client.put(f"/api/access-routes/{route_id}", json=_nginx(world))
    assert switched.status_code == 200
    assert (switched.json()["method"], switched.json()["tunnel"]) == ("nginx", None)


def test_equivalent_endpoint_conflicts_but_port_and_path_differ(client, world):
    first = _endpoint(client, "https://App.example.com")
    duplicate = client.post("/api/access-endpoints", json={"url": "https://app.example.com:443/"})
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["conflicts"] == [
        {"kind": "存取網址", "id": first["id"], "name": "https://app.example.com/"}
    ]
    _endpoint(client, "https://app.example.com:8443/")
    _endpoint(client, "https://app.example.com/api/")
    _endpoint(client, "https://app.example.com/API/")
    invalid = client.post("/api/access-endpoints", json={"url": "https://user:pw@app.example.com"})
    assert invalid.status_code == 422


def test_identical_route_is_409_including_nulls(client, world):
    endpoint = _endpoint(client, "https://app.example.com", _nginx(world))
    url = f"/api/access-endpoints/{endpoint['id']}/routes"
    assert client.post(url, json={**_nginx(world), "notes": "只差備註"}).status_code == 409
    assert client.post(url, json=_nginx(world, "external")).status_code == 201


def test_delete_endpoint_removes_only_its_routes(client, world):
    endpoint = _endpoint(client, "https://app.example.com", _nginx(world), _tunnel_nginx(world))
    assert client.delete(f"/api/access-endpoints/{endpoint['id']}").status_code == 204
    assert client.get(f"/api/nginx-sites/{world['site']['id']}").status_code == 200
    assert client.get(f"/api/tunnels/{world['tunnel']['id']}").status_code == 200
    assert client.get(f"/api/services/{world['front']['id']}").json()["access"]["scope"] == "none"


def test_route_secrets_rejected(client, world):
    endpoint = _endpoint(client, "https://app.example.com")
    response = client.post(
        f"/api/access-endpoints/{endpoint['id']}/routes",
        json={
            "scope": "internal",
            "method": "direct",
            "internal_address": "http://x --token " + "A" * 40,
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "internal_address"


# ── 2.2 共用解析器 ──


def test_split_dns_one_endpoint_two_independent_routes(client, world):
    endpoint = _endpoint(client, "https://app.example.com", _nginx(world), _tunnel_nginx(world))
    assert len(client.get("/api/access-endpoints").json()) == 1
    front = _service(client, world["front"])
    assert front["access"]["scope"] == "both"
    assert front["access"]["methods"] == ["nginx", "tunnel_nginx"]
    external = next(r for r in endpoint["routes"] if r["scope"] == "external")
    client.delete(f"/api/access-routes/{external['id']}")
    front = _service(client, world["front"])
    assert (front["access"]["scope"], front["access"]["methods"]) == ("internal", ["nginx"])


def test_root_entry_expands_child_locations(client, world):
    endpoint = _endpoint(client, "https://app.example.com", _tunnel_nginx(world))
    targets = endpoint["routes"][0]["targets"]
    assert [(t["url"], t["location"]["path"], t["service"]) for t in targets] == [
        ("https://app.example.com/", "/", {"id": world["front"]["id"], "name": "前端"}),
        ("https://app.example.com/api/", "/api/", {"id": world["back"]["id"], "name": "後端"}),
        # 只填位址的規則不猜測服務
        ("https://app.example.com/raw/", "/raw/", None),
    ]
    assert [e["url"] for e in _service(client, world["front"])["access"]["entries"]] == [
        "https://app.example.com/"
    ]
    assert [e["url"] for e in _service(client, world["back"])["access"]["entries"]] == [
        "https://app.example.com/api/"
    ]


def test_sub_path_entry_uses_longest_prefix_only(client, world):
    _endpoint(client, "https://api.example.com/api/v1", _nginx(world, "external"))
    back = _service(client, world["back"])
    [entry] = back["access"]["entries"]
    # 子路徑網址不重複串接 Location 路徑
    assert (entry["url"], entry["location_path"]) == ("https://api.example.com/api/v1", "/api/")
    assert _service(client, world["front"])["access"]["scope"] == "none"


def test_unmatched_path_keeps_known_segments(client, world):
    site = client.post(
        "/api/nginx-sites",
        json={"host_device_id": world["nas"]["id"], "server_name": "empty.example.com"},
    ).json()
    endpoint = _endpoint(
        client,
        "https://empty.example.com",
        {"scope": "internal", "method": "nginx", "nginx_site_id": site["id"]},
    )
    [target] = endpoint["routes"][0]["targets"]
    assert (target["location"], target["service"]) == (None, None)
    path = client.get(f"/api/access-routes/{endpoint['routes'][0]['id']}/path").json()
    assert [s["kind"] for s in path[0]["segments"]] == ["endpoint", "nginx_site"]


def test_same_service_through_two_domains(client, world):
    _endpoint(
        client,
        "https://www.example.com",
        {"scope": "external", "method": "direct", "service_id": world["front"]["id"]},
    )
    _endpoint(client, "https://app.example.com", _tunnel_nginx(world))
    front = _service(client, world["front"])
    assert sorted((e["url"], e["method"]) for e in front["access"]["entries"]) == [
        ("https://app.example.com/", "tunnel_nginx"),
        ("https://www.example.com/", "direct"),
    ]
    assert _names(client, q="www.example") == ["前端"]
    # 子網址也可搜尋；同一入口展開的兩個服務都符合根網址字串
    assert _names(client, q="app.example.com/") == ["前端", "後端"]
    assert _names(client, q="app.example.com/api") == ["後端"]


def test_trace_path_follows_tunnel_site_location_service_and_host(client, world):
    endpoint = _endpoint(client, "https://app.example.com", _tunnel_nginx(world))
    paths = client.get(f"/api/access-routes/{endpoint['routes'][0]['id']}/path").json()
    assert [p["url"] for p in paths] == [
        "https://app.example.com/",
        "https://app.example.com/api/",
        "https://app.example.com/raw/",
    ]
    assert [s["label"] for s in paths[0]["segments"]] == [
        "https://app.example.com/",
        "home",
        "Nginx app.example.com",
        "/",
        "前端",
        "VM-1",
    ]
    assert paths[0]["segments"][0]["link"] == f"/access/{endpoint['id']}"


# ── 2.3 服務讀寫、搜尋與篩選 ──


def test_service_summary_scopes_and_filters(client, world):
    other = client.post(
        "/api/services", json={"name": "未設定", "host_device_id": world["vm"]["id"]}
    ).json()
    # 前端：內網直連＋外網 Tunnel + Nginx；後端：只有外網（經同一入口展開）
    _endpoint(
        client,
        "http://192.168.50.31:3000",
        {"scope": "internal", "method": "direct", "service_id": world["front"]["id"]},
    )
    _endpoint(client, "https://app.example.com", _tunnel_nginx(world))
    assert _service(client, world["front"])["access"]["scope"] == "both"
    assert _service(client, world["back"])["access"]["scope"] == "external"
    assert _service(client, other)["access"]["scope"] == "none"
    assert _names(client, scope="unset") == ["未設定"]
    assert _names(client, scope="internal") == ["前端"]
    assert _names(client, scope="external") == ["前端", "後端"]
    assert _names(client, scope="both") == ["前端"]
    # 經 Tunnel、經 Nginx 都包含 Tunnel + Nginx；結果以服務去重
    assert _names(client, via="tunnel") == ["前端", "後端"]
    assert _names(client, via="nginx") == ["前端", "後端"]
    assert _names(client, via="direct") == ["前端"]


def test_scope_and_method_must_match_on_same_route(client, world):
    # 前端只有「內網經 Tunnel」與「外網直連」，不算外網經 Tunnel
    _endpoint(
        client,
        "https://app.example.com",
        {
            "scope": "internal",
            "method": "tunnel",
            "tunnel_id": world["tunnel"]["id"],
            "internal_address": "http://localhost:3000",
            "service_id": world["front"]["id"],
        },
        {"scope": "external", "method": "direct", "service_id": world["front"]["id"]},
    )
    assert _names(client, scope="external", via="tunnel") == []
    assert _names(client, scope="internal", via="tunnel") == ["前端"]
    assert _names(client, scope="external", via="direct") == ["前端"]


def test_legacy_hostname_write_api_removed(client, world):
    tunnel_id = world["tunnel"]["id"]
    body = {"hostname": "x.example.com", "internal_address": "http://x"}
    assert client.post(f"/api/tunnels/{tunnel_id}/hostnames", json=body).status_code in (404, 405)
    assert client.put("/api/tunnel-hostnames/1", json=body).status_code in (404, 405)
    assert client.get("/api/tunnel-hostnames/1/path").status_code == 404
    assert "exposure" not in client.get("/api/services", params={"exposure": "tunnel"}).json()[0]


def test_service_referenced_by_route_or_review_cannot_be_deleted(client, world):
    endpoint = _endpoint(
        client,
        "https://status.example.com",
        {"scope": "external", "method": "direct", "service_id": world["front"]["id"]},
    )
    response = client.delete(f"/api/services/{world['front']['id']}")
    assert response.status_code == 409
    assert {"kind": "存取網址", "id": endpoint["id"], "name": "https://status.example.com/"} in (
        response.json()["detail"]["conflicts"]
    )


# ── 2.4 Tunnel 反查、站台建議、總覽與刪除保護 ──


def test_tunnel_lists_routes_through_it(client, world):
    _endpoint(client, "https://app.example.com", _tunnel_nginx(world), _nginx(world))
    _endpoint(
        client,
        "https://b.example.com",
        {
            "scope": "external",
            "method": "tunnel",
            "tunnel_id": world["tunnel"]["id"],
            "internal_address": "http://localhost:8000",
        },
    )
    routes = client.get(f"/api/tunnels/{world['tunnel']['id']}").json()["routes"]
    assert [(r["url"], r["method"]) for r in routes] == [
        ("https://app.example.com/", "tunnel_nginx"),
        ("https://b.example.com/", "tunnel"),
    ]


def test_nginx_suggestions_list_every_matching_site(client, world):
    second = client.post(
        "/api/nginx-sites",
        json={
            "host_device_id": world["nas"]["id"],
            "server_name": "b.example.com",
            "listen_port": 80,
        },
    ).json()
    found = client.get(
        "/api/nginx-suggestions", params={"address": "http://192.168.50.10:80"}
    ).json()
    assert sorted(s["id"] for s in found) == sorted([world["site"]["id"], second["id"]])


def test_tunnel_site_and_service_delete_protection(client, world):
    # 只有內網直接經 Nginx 的路徑也保護站台
    internal = _endpoint(client, "http://nas.lan", _nginx(world))
    site = client.delete(f"/api/nginx-sites/{world['site']['id']}")
    assert site.status_code == 409
    assert site.json()["detail"]["conflicts"] == [
        {"kind": "存取網址", "id": internal["id"], "name": "http://nas.lan/"}
    ]
    names = ["a.example.com", "b.example.com", "c.example.com"]
    created = [
        _endpoint(
            client,
            f"https://{n}",
            {
                "scope": "external",
                "method": "tunnel",
                "tunnel_id": world["tunnel"]["id"],
                "internal_address": "http://localhost:1",
            },
        )
        for n in names
    ]
    tunnel = client.delete(f"/api/tunnels/{world['tunnel']['id']}")
    assert tunnel.status_code == 409
    assert [c["name"] for c in tunnel.json()["detail"]["conflicts"]] == [
        f"https://{n}/" for n in names
    ]
    for e in created:
        client.delete(f"/api/access-endpoints/{e['id']}")
    assert client.delete(f"/api/tunnels/{world['tunnel']['id']}").status_code == 204
    client.delete(f"/api/access-endpoints/{internal['id']}")
    assert client.delete(f"/api/nginx-sites/{world['site']['id']}").status_code == 204
    # 站台刪除後 Location 隨之刪除，服務本身不刪
    assert client.get(f"/api/services/{world['front']['id']}").status_code == 200


def test_overview_counts_routes_through_tunnel(client, world):
    _endpoint(client, "https://app.example.com", _tunnel_nginx(world))
    mini = client.get("/api/tunnels").json()[0]["connectors"][0]["device"]["id"]
    [tunnel] = client.get(f"/api/devices/{mini}/overview").json()["tunnels"]
    assert tunnel["route_count"] == 1
    vm = client.get(f"/api/devices/{world['vm']['id']}/overview").json()
    front = next(s for s in vm["services"] if s["name"] == "前端")
    assert front["access"]["entries"][0]["url"] == "https://app.example.com/"


def test_export_includes_access_tables(client, world):
    _endpoint(client, "https://app.example.com", _tunnel_nginx(world))
    tables = client.get("/api/export/json").json()["tables"]
    assert [e["host"] for e in tables["access_endpoints"]] == ["app.example.com"]
    assert [r["method"] for r in tables["access_routes"]] == ["tunnel_nginx"]
    assert tables["access_reviews"] == []
    assert "tunnel_hostnames" not in tables


# ── 內網建議（確認後才建立）──


def test_internal_suggestions_multi_ip_confirm_and_dedupe(client, world):
    url = f"/api/services/{world['front']['id']}/access-suggestions"
    suggestions = client.get(url).json()
    assert [s["url"] for s in suggestions] == [
        "http://192.168.50.31:3000/",
        "http://192.168.50.32:3000/",
    ]
    assert [s["ip"] for s in suggestions] == ["192.168.50.31", "192.168.50.32"]
    assert {s["service_port"]["host_port"] for s in suggestions} == {3000}
    # 略過不寫入任何資料
    assert client.get("/api/access-endpoints").json() == []
    # 選另一個 IP、改 HTTPS 後確認
    created = client.post(
        f"/api/services/{world['front']['id']}/internal-access",
        json={"url": "https://192.168.50.32:3000/"},
    )
    assert created.status_code == 201
    assert created.json()["url"] == "https://192.168.50.32:3000/"
    assert [e["url"] for e in client.get("/api/access-endpoints").json()] == [
        "https://192.168.50.32:3000/"
    ]
    again = client.post(
        f"/api/services/{world['front']['id']}/internal-access",
        json={"url": "https://192.168.50.32:3000/"},
    )
    assert again.status_code == 409
    # 已有的 http 建議仍在（不同網址），加入後就不再建議
    client.post(
        f"/api/services/{world['front']['id']}/internal-access",
        json={"url": "http://192.168.50.31:3000"},
    )
    assert [s["url"] for s in client.get(url).json()] == ["http://192.168.50.32:3000/"]


def test_internal_access_reuses_existing_external_endpoint(client, world):
    external = _endpoint(
        client,
        "http://192.168.50.31:3000",
        {"scope": "external", "method": "direct", "service_id": world["front"]["id"]},
    )
    client.post(
        f"/api/services/{world['front']['id']}/internal-access",
        json={"url": "http://192.168.50.31:3000/"},
    )
    endpoint = client.get(f"/api/access-endpoints/{external['id']}").json()
    assert sorted(r["scope"] for r in endpoint["routes"]) == ["external", "internal"]
    assert len(client.get("/api/access-endpoints").json()) == 1


def test_no_suggestions_without_port_or_ip(client, world):
    no_port = client.post(
        "/api/services", json={"name": "無 Port", "host_device_id": world["vm"]["id"]}
    ).json()
    assert client.get(f"/api/services/{no_port['id']}/access-suggestions").json() == []
    bare = make_device(client, "無 IP", "虛擬機")
    lonely = client.post(
        "/api/services",
        json={
            "name": "孤立",
            "host_device_id": bare["id"],
            "ports": [{"host_port": 80, "transport": "tcp", "app_protocol": "http"}],
        },
    ).json()
    assert client.get(f"/api/services/{lonely['id']}/access-suggestions").json() == []


def test_internal_suggestions_only_use_web_host_ports(client, world):
    ports = [
        {"purpose": "管理", "host_port": 3300, "container_port": 3000, "app_protocol": "http"},
        {"purpose": "DNS", "host_port": 53, "transport": "udp", "app_protocol": "dns"},
        {"host_port": 9000},
        {"container_port": 8080, "app_protocol": "http"},
        {"host_port": 8443, "transport": "udp", "app_protocol": "https"},
        {"purpose": "安全管理", "host_port": 8443, "transport": "tcp", "app_protocol": "https"},
    ]
    service = client.post(
        "/api/services",
        json={"name": "AdGuard Home", "host_device_id": world["vm"]["id"], "ports": ports},
    ).json()
    suggestions = client.get(f"/api/services/{service['id']}/access-suggestions").json()
    assert [(s["url"], s["service_port"]["purpose"]) for s in suggestions] == [
        ("http://192.168.50.31:3300/", "管理"),
        ("http://192.168.50.32:3300/", "管理"),
        ("https://192.168.50.31:8443/", "安全管理"),
        ("https://192.168.50.32:8443/", "安全管理"),
    ]


# ── 待確認紀錄 ──


def _review(client, **fields):
    with Session(client.app.state.engine) as db:
        review = AccessReview(source="tunnel_hostname", source_id=13, reason="conflict", **fields)
        db.add(review)
        db.commit()
        return review.id


def test_review_listed_not_counted_and_blocks_delete(client, world):
    review_id = _review(
        client,
        original=json.dumps(
            {"hostname": "conflict.example.com", "service_id": world["back"]["id"]}
        ),
        service_id=world["back"]["id"],
        tunnel_id=world["tunnel"]["id"],
        nginx_site_id=world["site"]["id"],
    )
    [review] = client.get("/api/access-reviews").json()
    assert review["id"] == review_id
    assert review["original"]["hostname"] == "conflict.example.com"
    assert (review["service"]["name"], review["tunnel"]["name"], review["nginx_site"]["name"]) == (
        "後端",
        "home",
        "app.example.com:80",
    )
    back = _service(client, world["back"])
    assert (back["access"]["scope"], back["pending_reviews"]) == ("none", 1)
    for url in [
        f"/api/services/{world['back']['id']}",
        f"/api/tunnels/{world['tunnel']['id']}",
        f"/api/nginx-sites/{world['site']['id']}",
    ]:
        response = client.delete(url)
        assert response.status_code == 409
        assert {"kind": "待確認紀錄", "id": review_id, "name": "conflict.example.com"} in (
            response.json()["detail"]["conflicts"]
        )


def test_resolve_review_creates_route_and_removes_review_atomically(client, world):
    review_id = _review(client, original=json.dumps({"hostname": "conflict.example.com"}))
    bad = client.post(
        f"/api/access-reviews/{review_id}/resolve",
        json={
            "url": "https://conflict.example.com",
            "route": {"scope": "external", "method": "nginx"},
        },
    )
    assert bad.status_code == 422
    assert bad.json()["detail"]["field"] == "route.nginx_site_id"
    assert len(client.get("/api/access-reviews").json()) == 1
    assert client.get("/api/access-endpoints").json() == []

    # 網址已存在時沿用
    existing = _endpoint(client, "https://conflict.example.com", _nginx(world))
    resolved = client.post(
        f"/api/access-reviews/{review_id}/resolve",
        json={"url": "https://conflict.example.com/", "route": _tunnel_nginx(world)},
    )
    assert resolved.status_code == 200
    assert resolved.json()["id"] == existing["id"]
    assert len(resolved.json()["routes"]) == 2
    assert client.get("/api/access-reviews").json() == []


def test_dismiss_review(client, world):
    review_id = _review(client, original=json.dumps({"name": "舊直連"}))
    assert client.delete(f"/api/access-reviews/{review_id}").status_code == 204
    assert client.get("/api/access-reviews").json() == []
