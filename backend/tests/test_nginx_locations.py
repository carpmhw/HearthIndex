import pytest

from tests.helpers import make_device, make_interface


@pytest.fixture
def stack(client):
    """NAS-1 跑 Nginx；VM-1 有兩個 IP，跑前端（3000）與後端（8000）。"""
    nas = make_device(client, "NAS-1", "NAS")
    vm = make_device(client, "VM-1", "虛擬機")
    for mac, ip in [("00:11:32:00:00:21", "192.168.50.31"), ("00:11:32:00:00:22", "192.168.50.32")]:
        nic = make_interface(client, vm["id"], mac=mac)
        added = client.post(f"/api/interfaces/{nic['id']}/ip-assignments", json={"ip": ip})
        assert added.status_code == 201, added.text
    web = client.post(
        "/api/services", json={"name": "前端", "host_device_id": vm["id"], "port": 3000}
    ).json()
    api = client.post(
        "/api/services", json={"name": "後端", "host_device_id": vm["id"], "port": 8000}
    ).json()
    site = client.post(
        "/api/nginx-sites",
        json={"host_device_id": nas["id"], "server_name": "home.example.com", "listen_port": 443},
    ).json()
    return {"nas": nas, "vm": vm, "web": web, "api": api, "site": site}


def _add(client, site_id, **body):
    return client.post(f"/api/nginx-sites/{site_id}/locations", json=body)


def test_site_has_multiple_independent_locations(client, stack):
    site = stack["site"]["id"]
    root = _add(client, site, path="/", service_id=stack["web"]["id"])
    api = _add(
        client,
        site,
        path="/api/",
        upstream="http://192.168.50.31:8000",
        service_id=stack["api"]["id"],
    )
    ws = _add(client, site, path="/ws/", upstream="http://socket:9000", notes="WebSocket")
    assert [r.status_code for r in (root, api, ws)] == [201, 201, 201]
    assert ws.json() == {
        "id": ws.json()["id"],
        "site_id": site,
        "path": "/ws/",
        "upstream": "http://socket:9000",
        "service": None,
        "notes": "WebSocket",
    }
    assert root.json()["service"] == {"id": stack["web"]["id"], "name": "前端"}

    # 編輯一筆不影響其他規則
    edited = client.put(
        f"/api/nginx-locations/{api.json()['id']}",
        json={"path": "/api/v2/", "upstream": "http://backend_pool", "service_id": None},
    )
    assert edited.status_code == 200, edited.text
    assert client.delete(f"/api/nginx-locations/{ws.json()['id']}").status_code == 204

    out = client.get(f"/api/nginx-sites/{site}").json()
    assert [(loc["path"], loc["upstream"]) for loc in out["locations"]] == [
        ("/", None),
        ("/api/v2/", "http://backend_pool"),
    ]
    assert "upstream" not in out


@pytest.mark.parametrize(
    "upstream",
    [
        "http://socket:9000",
        "http://my_app-1:8080/api/",
        "https://localhost",
        "http://192.168.50.31:3000",
        "http://[::1]:8080",
    ],
)
def test_upstream_accepts_ip_host_container_and_localhost(client, stack, upstream):
    response = _add(client, stack["site"]["id"], path="/", upstream=upstream)
    assert response.status_code == 201, response.text


@pytest.mark.parametrize(
    "upstream",
    [
        "socket:9000",
        "ftp://files",
        "http://user:pw@socket:9000",
        "http://socket:99999",
        "http://bad host",
    ],
)
def test_upstream_format_rejected(client, stack, upstream):
    response = _add(client, stack["site"]["id"], path="/", upstream=upstream)
    assert response.status_code == 422


@pytest.mark.parametrize("path", ["api/", "", "/a b"])
def test_path_must_be_prefix_starting_with_slash(client, stack, path):
    response = _add(client, stack["site"]["id"], path=path, upstream="http://socket:9000")
    assert response.status_code == 422


def test_path_keeps_case_and_trailing_slash(client, stack):
    site = stack["site"]["id"]
    assert _add(client, site, path="/API", upstream="http://a").status_code == 201
    assert _add(client, site, path="/api", upstream="http://a").status_code == 201
    assert _add(client, site, path="/api/", upstream="http://a").status_code == 201


def test_service_only_location(client, stack):
    response = _add(client, stack["site"]["id"], path="/", service_id=stack["web"]["id"])
    assert response.status_code == 201
    assert response.json()["upstream"] is None


def test_location_without_target_rejected(client, stack):
    response = _add(client, stack["site"]["id"], path="/", upstream="  ", notes="待補")
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "upstream"


def test_unknown_service_rejected(client, stack):
    response = _add(client, stack["site"]["id"], path="/", service_id=99999)
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "service_id"


def test_duplicate_path_conflicts(client, stack):
    site = stack["site"]["id"]
    _add(client, site, path="/api/", upstream="http://a")
    response = _add(client, site, path="/api/", upstream="http://b")
    assert response.status_code == 409
    assert response.json()["detail"]["field"] == "path"
    other = _add(client, site, path="/other/", upstream="http://b").json()
    moved = client.put(
        f"/api/nginx-locations/{other['id']}", json={"path": "/api/", "upstream": "http://b"}
    )
    assert moved.status_code == 409
    # 不同站台可以有相同路徑
    second = client.post(
        "/api/nginx-sites",
        json={"host_device_id": stack["nas"]["id"], "server_name": "b.example.com"},
    ).json()
    assert _add(client, second["id"], path="/api/", upstream="http://a").status_code == 201


def test_secrets_rejected(client, stack):
    site = stack["site"]["id"]
    token = "eyJhIjoiMTIzNDU2Nzg5MDEyMzQ1Njc4OTAxMjM0NTY3ODkwIn0"
    upstream = _add(client, site, path="/", upstream=f"http://socket/?t={token}")
    assert upstream.status_code == 422
    assert upstream.json()["detail"]["field"] == "upstream"
    notes = _add(client, site, path="/", upstream="http://a", notes="-----BEGIN PRIVATE KEY-----")
    assert notes.status_code == 422
    assert notes.json()["detail"]["field"] == "notes"


def test_missing_site_or_location_is_404(client, stack):
    assert _add(client, 99999, path="/", upstream="http://a").status_code == 404
    assert (
        client.put(
            "/api/nginx-locations/99999", json={"path": "/", "upstream": "http://a"}
        ).status_code
        == 404
    )
    assert client.delete("/api/nginx-locations/99999").status_code == 404


def test_deleting_site_removes_its_locations(client, stack):
    site = stack["site"]["id"]
    location = _add(client, site, path="/", service_id=stack["web"]["id"]).json()
    assert client.delete(f"/api/nginx-sites/{site}").status_code == 204
    assert client.delete(f"/api/nginx-locations/{location['id']}").status_code == 404
    # 規則隨站台刪除後，服務不再被參照
    assert client.delete(f"/api/services/{stack['web']['id']}").status_code == 204


def test_upstream_suggestions_list_every_host_ip(client, stack):
    response = client.get(f"/api/services/{stack['web']['id']}/upstream-suggestions")
    assert response.status_code == 200
    assert response.json() == ["http://192.168.50.31:3000", "http://192.168.50.32:3000"]
    no_port = client.post(
        "/api/services", json={"name": "無 Port", "host_device_id": stack["vm"]["id"]}
    ).json()
    assert client.get(f"/api/services/{no_port['id']}/upstream-suggestions").json() == [
        "http://192.168.50.31",
        "http://192.168.50.32",
    ]
    bare = make_device(client, "沒有 IP", "虛擬機")
    lonely = client.post(
        "/api/services", json={"name": "孤立", "host_device_id": bare["id"], "port": 80}
    ).json()
    assert client.get(f"/api/services/{lonely['id']}/upstream-suggestions").json() == []


# ── 反查、刪除保護、Tunnel 路徑與關聯圖 ──


def _hostname(client, stack, hostname, **fields):
    tunnel = client.post(
        "/api/tunnels",
        json={"name": f"t-{hostname}", "connectors": [{"device_id": stack["nas"]["id"]}]},
    ).json()
    response = client.post(
        f"/api/tunnels/{tunnel['id']}/hostnames",
        json={
            "hostname": hostname,
            "internal_address": "http://192.168.50.31:443",
            "nginx_site_id": stack["site"]["id"],
            **fields,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _path(client, hostname):
    return client.get(f"/api/tunnel-hostnames/{hostname['id']}/path").json()


def test_reverse_proxy_lists_only_bound_locations(client, stack):
    site = stack["site"]["id"]
    _add(client, site, path="/", service_id=stack["web"]["id"])
    _add(client, site, path="/api/", service_id=stack["api"]["id"])
    # 只填位址的規則即使指向後端的 IP 與 Port，也不推測為後端
    _add(client, site, path="/raw/", upstream="http://192.168.50.31:8000")
    web = client.get(f"/api/services/{stack['web']['id']}").json()
    api = client.get(f"/api/services/{stack['api']['id']}").json()
    assert [
        (p["id"], p["server_name"], p["listen_port"], p["path"]) for p in web["reverse_proxies"]
    ] == [(site, "home.example.com", 443, "/")]
    assert [p["path"] for p in api["reverse_proxies"]] == ["/api/"]


def test_service_bound_by_location_cannot_be_deleted(client, stack):
    location = _add(client, stack["site"]["id"], path="/", service_id=stack["web"]["id"]).json()
    response = client.delete(f"/api/services/{stack['web']['id']}")
    assert response.status_code == 409
    assert response.json()["detail"]["conflicts"] == [
        {"kind": "Nginx 規則", "id": location["id"], "name": "home.example.com:443 /"}
    ]
    # 改綁其他服務後即可刪除
    client.put(
        f"/api/nginx-locations/{location['id']}",
        json={"path": "/", "service_id": stack["api"]["id"]},
    )
    assert client.delete(f"/api/services/{stack['web']['id']}").status_code == 204


def test_tunnel_path_uses_only_root_location(client, stack):
    site = stack["site"]["id"]
    _add(client, site, path="/api/", service_id=stack["api"]["id"])
    record = _hostname(client, stack, "home.example.com")
    # 沒有根路徑規則：不從子路徑任取服務
    assert [p["kind"] for p in _path(client, record)] == ["hostname", "tunnel", "nginx_site"]
    _add(client, site, path="/", service_id=stack["web"]["id"])
    path = _path(client, record)
    assert [p["label"] for p in path][3:] == ["前端", "VM-1"]
    assert path[3]["note"] is None


def test_manual_hostname_service_kept_and_conflict_flagged(client, stack):
    site = stack["site"]["id"]
    _add(client, site, path="/", service_id=stack["web"]["id"])
    record = _hostname(client, stack, "api.example.com", service_id=stack["api"]["id"])
    path = _path(client, record)
    service = next(p for p in path if p["kind"] == "service")
    assert service["label"] == "後端"
    assert "待核對" in service["note"]
    # 舊的手選服務不被覆寫
    tunnel = client.get(f"/api/tunnels/{record['tunnel_id']}").json()
    assert tunnel["hostnames"][0]["service"]["id"] == stack["api"]["id"]

    graph = client.get("/api/graphs/exposure").json()
    edge = next(
        e
        for e in graph["edges"]
        if e["source"] == f"nginx_site:{site}" and e["target"] == f"service:{stack['api']['id']}"
    )
    assert edge["label"] == "待核對"
    # 根路徑的前端不會因此被連到這個公開網址
    assert not any(e["target"] == f"service:{stack['web']['id']}" for e in graph["edges"])


def test_matching_service_has_no_conflict(client, stack):
    _add(client, stack["site"]["id"], path="/", service_id=stack["web"]["id"])
    record = _hostname(client, stack, "home.example.com", service_id=stack["web"]["id"])
    service = next(p for p in _path(client, record) if p["kind"] == "service")
    assert service["note"] is None


def test_export_includes_locations(client, stack):
    _add(client, stack["site"]["id"], path="/ws/", upstream="http://socket:9000")
    rows = client.get("/api/export/json").json()["tables"]["nginx_locations"]
    assert [(r["path"], r["upstream"], r["site_id"]) for r in rows] == [
        ("/ws/", "http://socket:9000", stack["site"]["id"])
    ]
    assert (
        "upstream_service_id"
        not in client.get("/api/export/json").json()["tables"]["nginx_sites"][0]
    )
