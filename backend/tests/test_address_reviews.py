import json

import pytest
from sqlalchemy.orm import Session

from app.models import IpAssignment, NginxLocation
from tests.helpers import make_device, make_interface


def _nic(client, device, mac, ip):
    nic = make_interface(client, device["id"], mac=mac)
    response = client.post(f"/api/interfaces/{nic['id']}/ip-assignments", json={"ip": ip})
    assert response.status_code == 201, response.text
    return response.json()


def _move(client, assignment, ip):
    response = client.put(f"/api/ip-assignments/{assignment['id']}", json={"ip": ip})
    assert response.status_code == 200, response.text


@pytest.fixture
def world(client):
    """VM-1（.31）跑 App:3000；NAS-1（.20）跑站台 app.example.com，`/` → App、`/api/` 以 IP upstream 指向 App。
    Tunnel home 部署在迷你主機（.40）；Tunnel + Nginx 的內部位址指向 NAS。"""
    vm = make_device(client, "VM-1", "虛擬機")
    vm_ip = _nic(client, vm, "00:11:32:00:60:01", "192.168.50.31")
    nas = make_device(client, "NAS-1", "NAS")
    nas_ip = _nic(client, nas, "00:11:32:00:60:02", "192.168.50.20")
    mini = make_device(client, "迷你主機-1", "迷你主機")
    _nic(client, mini, "00:11:32:00:60:03", "192.168.50.40")
    app = client.post(
        "/api/services",
        json={
            "name": "App",
            "host_device_id": vm["id"],
            "ports": [{"host_port": 3000, "transport": "tcp", "app_protocol": "http"}],
        },
    ).json()
    site = client.post(
        "/api/nginx-sites", json={"host_device_id": nas["id"], "server_name": "app.example.com"}
    ).json()
    client.post(
        f"/api/nginx-sites/{site['id']}/locations", json={"path": "/", "service_id": app["id"]}
    )
    upstream = client.post(
        f"/api/nginx-sites/{site['id']}/locations",
        json={
            "path": "/api/",
            "upstream": "http://192.168.50.31:3000/v1/",
            "service_id": app["id"],
        },
    ).json()
    tunnel = client.post(
        "/api/tunnels", json={"name": "home", "connectors": [{"device_id": mini["id"]}]}
    ).json()
    shared = client.post(
        "/api/access-endpoints",
        json={
            "url": "http://192.168.50.31:3000",
            "routes": [
                {"scope": "internal", "method": "direct", "service_id": app["id"]},
                {"scope": "external", "method": "direct", "service_id": app["id"]},
            ],
        },
    ).json()
    proxied = client.post(
        "/api/access-endpoints",
        json={
            "url": "https://app.example.com",
            "routes": [
                {
                    "scope": "external",
                    "method": "tunnel_nginx",
                    "tunnel_id": tunnel["id"],
                    "nginx_site_id": site["id"],
                    "internal_address": "http://192.168.50.20:80",
                }
            ],
        },
    ).json()
    return locals()


def _issues(client, **params):
    return client.get("/api/address-reviews", params=params).json()


def _keyed(client):
    return {(i["kind"], i["field"], i["ip"]): i for i in _issues(client)}


# ── 2.1 比對規則 ──


def test_no_issue_when_configured_ips_match(client, world):
    assert _issues(client) == []


def test_three_kinds_of_address_follow_their_target_host(client, world):
    _move(client, world["vm_ip"], "192.168.50.32")
    _move(client, world["nas_ip"], "192.168.50.30")
    issues = _keyed(client)
    assert set(issues) == {
        ("route", "url", "192.168.50.31"),
        ("route", "url", "192.168.50.31"),
        ("location", "upstream", "192.168.50.31"),
        ("route", "internal_address", "192.168.50.20"),
    }
    # 同一網址下兩條直接連線各自是一筆
    assert len([i for i in _issues(client) if i["field"] == "url"]) == 2
    tunnel = issues[("route", "internal_address", "192.168.50.20")]
    # 經 Nginx 的 Tunnel 以站台主機為準，不套用 Connector 或後端服務的 IP
    assert (tunnel["device"]["name"], tunnel["candidates"]) == (
        "NAS-1",
        [{"ip": "192.168.50.30", "value": "http://192.168.50.30:80"}],
    )
    upstream = issues[("location", "upstream", "192.168.50.31")]
    assert upstream["candidates"] == [
        {"ip": "192.168.50.32", "value": "http://192.168.50.32:3000/v1/"}
    ]
    assert upstream["value"] == "http://192.168.50.31:3000/v1/"
    assert upstream["context"] == "app.example.com:80 /api/"
    assert upstream["held"] is False


def test_extra_nic_keeps_original_ip_valid(client, world):
    _nic(client, world["vm"], "00:11:32:00:60:09", "192.168.50.39")
    assert _issues(client) == []


def test_unconfigured_unrelated_and_non_ip_addresses_are_skipped(client, world):
    bare = make_device(client, "無配置", "虛擬機")
    lonely = client.post(
        "/api/services",
        json={
            "name": "孤立",
            "host_device_id": bare["id"],
            "ports": [{"host_port": 80, "transport": "tcp", "app_protocol": "http"}],
        },
    ).json()
    for url, route in [
        # 主機沒有任何配置 IP
        (
            "http://192.168.50.77",
            {"scope": "internal", "method": "direct", "service_id": lonely["id"]},
        ),
        # 沒有服務關聯的位址
        (
            "http://192.168.50.78",
            {"scope": "internal", "method": "direct", "internal_address": "http://192.168.50.79"},
        ),
        # 網域、容器名稱、localhost、回環位址
        (
            "https://name.example.com",
            {
                "scope": "external",
                "method": "tunnel",
                "tunnel_id": world["tunnel"]["id"],
                "internal_address": "http://app:3000",
                "service_id": world["app"]["id"],
            },
        ),
        (
            "https://local.example.com",
            {
                "scope": "external",
                "method": "tunnel",
                "tunnel_id": world["tunnel"]["id"],
                "internal_address": "http://localhost:3000",
                "service_id": world["app"]["id"],
            },
        ),
        (
            "https://loop.example.com",
            {
                "scope": "external",
                "method": "tunnel",
                "tunnel_id": world["tunnel"]["id"],
                "internal_address": "http://127.0.0.1:3000",
                "service_id": world["app"]["id"],
            },
        ),
    ]:
        assert (
            client.post("/api/access-endpoints", json={"url": url, "routes": [route]}).status_code
            == 201
        )
    assert _issues(client) == []


def test_observed_ip_change_alone_is_not_a_move(client, world):
    with Session(client.app.state.engine) as db:
        db.get(IpAssignment, world["vm_ip"]["id"]).observed_ip = "192.168.50.99"
        db.commit()
    assert _issues(client) == []


# ── 2.2／2.3 保留與確認更新 ──


def test_hold_suppresses_until_configuration_changes_again(client, world):
    _move(client, world["nas_ip"], "192.168.50.30")
    [issue] = _issues(client)
    body = {"kind": issue["kind"], "record_id": issue["record_id"], "field": issue["field"]}
    assert client.post("/api/address-reviews/hold", json=body).status_code == 200
    # 保留後預設不再提示；include_held 仍列出可手動更新，紀錄本身不變
    [held] = _issues(client, include_held=True)
    assert held["held"] is True
    assert held["value"] == "http://192.168.50.20:80"
    assert _issues(client) == []
    # 主機配置再次改變：重新比對並提示
    _move(client, world["nas_ip"], "192.168.50.33")
    [again] = _issues(client)
    assert (again["held"], [c["ip"] for c in again["candidates"]]) == (False, ["192.168.50.33"])


def test_apply_replaces_only_host_and_keeps_scheme_port_path(client, world):
    _move(client, world["vm_ip"], "192.168.50.32")
    upstream = next(i for i in _issues(client) if i["field"] == "upstream")
    response = client.post(
        "/api/address-reviews/apply",
        json={
            "kind": "location",
            "record_id": upstream["record_id"],
            "field": "upstream",
            "ip": "192.168.50.32",
        },
    )
    assert response.status_code == 200, response.text
    site = client.get(f"/api/nginx-sites/{world['site']['id']}").json()
    assert [loc["upstream"] for loc in site["locations"] if loc["path"] == "/api/"] == [
        "http://192.168.50.32:3000/v1/"
    ]
    assert not any(i["field"] == "upstream" for i in _issues(client))


def test_apply_moves_only_selected_route_of_shared_endpoint(client, world):
    client.post(
        f"/api/nginx-sites/{world['site']['id']}/snapshots",
        json={"content": "server { proxy_pass http://192.168.50.31:3000; }"},
    )
    _move(client, world["vm_ip"], "192.168.50.32")
    internal = next(i for i in _issues(client) if i["field"] == "url" and i["scope"] == "internal")
    response = client.post(
        "/api/address-reviews/apply",
        json={
            "kind": "route",
            "record_id": internal["record_id"],
            "field": "url",
            "ip": "192.168.50.32",
        },
    )
    assert response.status_code == 200, response.text
    endpoints = {e["url"]: e for e in client.get("/api/access-endpoints").json()}
    assert [r["scope"] for r in endpoints["http://192.168.50.32:3000/"]["routes"]] == ["internal"]
    # 同一網址的外網路徑保留原址
    assert [r["scope"] for r in endpoints["http://192.168.50.31:3000/"]["routes"]] == ["external"]
    # 歷史快照不變
    [snapshot] = client.get(f"/api/nginx-sites/{world['site']['id']}/snapshots").json()
    assert "192.168.50.31" in snapshot["content"]

    # 外網那條移到已存在的相符網址：沿用該網址
    external = next(i for i in _issues(client) if i["field"] == "url")
    moved = client.post(
        "/api/address-reviews/apply",
        json={
            "kind": "route",
            "record_id": external["record_id"],
            "field": "url",
            "ip": "192.168.50.32",
        },
    )
    assert moved.status_code == 200
    target = next(
        e
        for e in client.get("/api/access-endpoints").json()
        if e["url"] == "http://192.168.50.32:3000/"
    )
    assert sorted(r["scope"] for r in target["routes"]) == ["external", "internal"]


def test_apply_conflict_rolls_back(client, world):
    # 新位址已有完全相同的路徑
    client.post(
        "/api/access-endpoints",
        json={
            "url": "http://192.168.50.32:3000",
            "routes": [{"scope": "internal", "method": "direct", "service_id": world["app"]["id"]}],
        },
    )
    _move(client, world["vm_ip"], "192.168.50.32")
    internal = next(i for i in _issues(client) if i["field"] == "url" and i["scope"] == "internal")
    response = client.post(
        "/api/address-reviews/apply",
        json={
            "kind": "route",
            "record_id": internal["record_id"],
            "field": "url",
            "ip": "192.168.50.32",
        },
    )
    assert response.status_code == 409
    shared = client.get(f"/api/access-endpoints/{world['shared']['id']}").json()
    assert sorted(r["scope"] for r in shared["routes"]) == ["external", "internal"]


def test_apply_rejects_ip_outside_candidates_and_stale_records(client, world):
    _move(client, world["nas_ip"], "192.168.50.30")
    [issue] = _issues(client)
    body = {"kind": "route", "record_id": issue["record_id"], "field": "internal_address"}
    assert (
        client.post("/api/address-reviews/apply", json={**body, "ip": "192.168.50.99"}).status_code
        == 422
    )
    # 配置恢復一致後已無差異
    _move(client, world["nas_ip"], "192.168.50.20")
    assert (
        client.post("/api/address-reviews/apply", json={**body, "ip": "192.168.50.30"}).status_code
        == 404
    )
    assert client.post("/api/address-reviews/hold", json=body).status_code == 404


def test_address_review_requires_login(anon_client):
    assert anon_client.get("/api/address-reviews").status_code == 401


def test_export_includes_held_fingerprints(client, world):
    _move(client, world["nas_ip"], "192.168.50.30")
    [issue] = _issues(client)
    client.post(
        "/api/address-reviews/hold",
        json={"kind": issue["kind"], "record_id": issue["record_id"], "field": issue["field"]},
    )
    routes = client.get("/api/export/json").json()["tables"]["access_routes"]
    held = [r for r in routes if r["address_holds"]]
    assert len(held) == 1
    assert "192.168.50.20" in held[0]["address_holds"]
    assert held[0]["internal_address"] == "http://192.168.50.20:80"


@pytest.mark.parametrize("method", ["direct", "tunnel"])
def test_internal_address_follows_service_host(client, world, method):
    """直接連線與 Tunnel 直連服務的內部位址，都以服務主機（VM）比對，不是站台主機。"""
    route = {
        "scope": "external",
        "method": method,
        "service_id": world["app"]["id"],
        "internal_address": "http://192.168.50.31:3000",
    }
    if method == "tunnel":
        route["tunnel_id"] = world["tunnel"]["id"]
    created = client.post(
        "/api/access-endpoints", json={"url": "https://direct.example.com", "routes": [route]}
    )
    assert created.status_code == 201, created.text
    route_id = created.json()["routes"][0]["id"]
    _move(client, world["vm_ip"], "192.168.50.32")
    [issue] = [i for i in _issues(client) if i["record_id"] == route_id and i["kind"] == "route"]
    assert (issue["field"], issue["ip"]) == ("internal_address", "192.168.50.31")
    assert issue["device"]["id"] == world["vm"]["id"]


def test_hold_fingerprint_lists_ips_in_address_order(client, world):
    """指紋存在資料庫：配置建立順序不同也要產生相同字串，否則已保留的差異會重新跳出。"""
    vm = world["vm"]
    _move(client, world["vm_ip"], "192.168.50.90")
    for mac, ip in (("00:11:32:00:60:11", "192.168.50.100"), ("00:11:32:00:60:12", "192.168.50.9")):
        _nic(client, vm, mac, ip)
    issue = _keyed(client)[("location", "upstream", "192.168.50.31")]
    ref = {k: issue[k] for k in ("kind", "record_id", "field")}
    assert client.post("/api/address-reviews/hold", json=ref).status_code == 200
    with Session(client.app.state.engine) as db:
        holds = json.loads(db.get(NginxLocation, issue["record_id"]).address_holds)
    ips = "192.168.50.9,192.168.50.90,192.168.50.100"
    assert holds == [f"upstream|192.168.50.31|{vm['id']}|{ips}"]


# ── 首頁的核對數 ──


def test_home_count_matches_unheld_issues(client, world):
    assert client.get("/api/home/address-reviews").json() == {"count": 0}
    _move(client, world["vm_ip"], "192.168.50.32")
    issues = _issues(client)
    assert client.get("/api/home/address-reviews").json() == {"count": len(issues)}
    held = {k: issues[0][k] for k in ("kind", "record_id", "field")}
    assert client.post("/api/address-reviews/hold", json=held).status_code == 200
    # 已保留的差異不計入，仍可在核對區勾選「顯示已保留」看到
    assert client.get("/api/home/address-reviews").json() == {"count": len(issues) - 1}
    assert len(_issues(client, include_held=True)) == len(issues)
