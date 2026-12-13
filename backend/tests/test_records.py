from datetime import timedelta

import pytest

from app.services.secrets_guard import find_secret
from tests.helpers import make_device, make_interface

TUNNEL_UUID = "c1744f8b-faa1-48a4-9e5c-02ac921467fa"


def _service(client, host_id, name="Homepage", **fields):
    response = client.post(
        "/api/services", json={"name": name, "host_device_id": host_id, **fields}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _site(client, host_id, server_name="home.example.com", **fields):
    body = {"host_device_id": host_id, "server_name": server_name, **fields}
    response = client.post("/api/nginx-sites", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _location(client, site_id, path, **fields):
    response = client.post(f"/api/nginx-sites/{site_id}/locations", json={"path": path, **fields})
    assert response.status_code == 201, response.text
    return response.json()


def _tunnel(client, host_id, name="home", **fields):
    response = client.post("/api/tunnels", json={"name": name, "host_device_id": host_id, **fields})
    assert response.status_code == 201, response.text
    return response.json()


def _hostname(client, tunnel_id, hostname, **fields):
    body = {"hostname": hostname, "internal_address": "http://localhost:3001", **fields}
    return client.post(f"/api/tunnels/{tunnel_id}/hostnames", json=body)


@pytest.fixture
def stack(client):
    """Proxmox-1 → VM-1 → Homepage，NAS-1 跑 Nginx，迷你主機跑 cloudflared。"""
    proxmox = make_device(client, "Proxmox-1", "Proxmox 主機")
    vm = make_device(client, "VM-1", "虛擬機", installed_in_id=proxmox["id"])
    nas = make_device(client, "NAS-1", "NAS")
    nic = make_interface(client, nas["id"], mac="00:11:32:00:00:06")
    client.post(f"/api/interfaces/{nic['id']}/ip-assignments", json={"ip": "192.168.50.10"})
    mini = make_device(client, "迷你主機-1", "迷你主機")
    homepage = _service(client, vm["id"], port=3000, exposure="tunnel")
    return {"proxmox": proxmox, "vm": vm, "nas": nas, "mini": mini, "homepage": homepage}


# ── 機密偵測 ──


@pytest.mark.parametrize(
    ("text", "rule", "line"),
    [
        ("a\n-----BEGIN PRIVATE KEY-----\nxx", "私鑰", 2),
        ("-----BEGIN RSA PRIVATE KEY-----", "私鑰", 1),
        (
            '{"AccountTag":"x","TunnelSecret":"abc=","TunnelID":"y"}',
            "Tunnel 憑證（TunnelSecret）",
            1,
        ),
        ("cloudflared tunnel run --token " + "A" * 40, "cloudflared token", 1),
        ("TUNNEL_TOKEN=" + "b" * 40, "cloudflared token", 1),
        (
            "x\ny\ntoken: eyJhIjoiMTIzNDU2Nzg5MDEyMzQ1Njc4OTAxMjM0NTY3ODkwIn0",
            "JWT／Base64 token",
            3,
        ),
        ('proxy_set_header Authorization "Basic dXNlcjpwYXNzd29yZA==";', "明文 Basic 認證", 1),
    ],
)
def test_secret_rules(text, rule, line):
    assert find_secret(text) == (rule, line)


def test_credentials_file_path_is_allowed():
    config = "tunnel: abc\ncredentials-file: /etc/cloudflared/abc.json\ningress:\n  - service: http_status:404"
    assert find_secret(config) is None


# ── 服務 ──


def test_service_on_vps(client):
    vps = make_device(client, "VPS-1", "VPS")
    kuma = _service(client, vps["id"], "Uptime Kuma", port=3001, deploy_method="docker")
    assert kuma["host"] == {"id": vps["id"], "name": "VPS-1"}
    names = [
        s["name"] for s in client.get("/api/services", params={"host_device_id": vps["id"]}).json()
    ]
    assert names == ["Uptime Kuma"]


def test_service_validation(client):
    host = make_device(client, "VPS-1", "VPS")
    base = {"name": "X", "host_device_id": host["id"]}
    assert client.post("/api/services", json={**base, "port": 70000}).status_code == 422
    assert (
        client.post("/api/services", json={**base, "monitor_url": "kuma/status/1"}).status_code
        == 422
    )
    tunnel_with_url = {**base, "exposure": "tunnel", "direct_public_url": "https://x.example.com"}
    assert client.post("/api/services", json=tunnel_with_url).status_code == 422
    direct = {**base, "exposure": "direct_port", "direct_public_url": "https://x.example.com:8443"}
    assert client.post("/api/services", json=direct).status_code == 201


def test_public_url_and_reverse_proxy_are_derived(client, stack):
    homepage = stack["homepage"]
    assert homepage["missing_tunnel_hostname"] is True
    site = _site(client, stack["nas"]["id"])
    _location(client, site["id"], "/", service_id=homepage["id"])
    tunnel = _tunnel(client, stack["mini"]["id"])
    _hostname(client, tunnel["id"], "home.example.com", service_id=homepage["id"])
    out = client.get(f"/api/services/{homepage['id']}").json()
    assert [u["hostname"] for u in out["public_urls"]] == ["home.example.com"]
    assert out["public_urls"][0]["tunnel_name"] == "home"
    assert [p["id"] for p in out["reverse_proxies"]] == [site["id"]]
    assert out["missing_tunnel_hostname"] is False
    found = client.get("/api/services", params={"q": "home.example"}).json()
    assert [s["name"] for s in found] == ["Homepage"]
    filtered = client.get("/api/services", params={"exposure": "tunnel"}).json()
    assert [s["name"] for s in filtered] == ["Homepage"]


def test_service_referenced_by_hostname_cannot_be_deleted(client, stack):
    tunnel = _tunnel(client, stack["mini"]["id"])
    _hostname(client, tunnel["id"], "status.example.com", service_id=stack["homepage"]["id"])
    response = client.delete(f"/api/services/{stack['homepage']['id']}")
    assert response.status_code == 409
    assert "status.example.com" in response.json()["detail"]["message"]


def test_device_hosting_service_cannot_be_deleted(client, stack):
    response = client.delete(f"/api/devices/{stack['vm']['id']}")
    assert response.status_code == 409
    assert response.json()["detail"]["conflicts"][0]["name"] == "Homepage"


# ── Nginx ──


def test_duplicate_site_on_same_host(client, stack):
    _site(client, stack["nas"]["id"], listen_port=443)
    body = {
        "host_device_id": stack["nas"]["id"],
        "server_name": "home.example.com",
        "listen_port": 443,
    }
    assert client.post("/api/nginx-sites", json=body).status_code == 409
    assert client.post("/api/nginx-sites", json={**body, "listen_port": 80}).status_code == 201


def test_snapshot_history_and_dedupe(client, stack, clock):
    site = _site(client, stack["nas"]["id"])
    url = f"/api/nginx-sites/{site['id']}/snapshots"
    first = client.post(url, json={"content": "server { listen 80; }"}).json()
    clock.advance(timedelta(hours=1))
    same = client.post(url, json={"content": "server { listen 80; }"}).json()
    assert same["id"] == first["id"]
    clock.advance(timedelta(hours=1))
    client.post(url, json={"content": "server { listen 443 ssl; }"})
    history = client.get(url).json()
    assert [h["content"] for h in history] == [
        "server { listen 443 ssl; }",
        "server { listen 80; }",
    ]
    modified = client.get(f"/api/nginx-sites/{site['id']}").json()["modified_at"]
    assert modified == history[0]["created_at"]


def test_snapshot_with_private_key_rejected(client, stack):
    site = _site(client, stack["nas"]["id"])
    content = "server {}\n-----BEGIN PRIVATE KEY-----\nMIIE..."
    response = client.post(f"/api/nginx-sites/{site['id']}/snapshots", json={"content": content})
    assert response.status_code == 422
    assert "第 2 行" in response.json()["detail"]["message"]
    assert client.get(f"/api/nginx-sites/{site['id']}/snapshots").json() == []


def test_site_used_by_hostname_cannot_be_deleted(client, stack):
    site = _site(client, stack["nas"]["id"])
    tunnel = _tunnel(client, stack["mini"]["id"])
    _hostname(client, tunnel["id"], "home.example.com", nginx_site_id=site["id"])
    assert client.delete(f"/api/nginx-sites/{site['id']}").status_code == 409


# ── Tunnel ──


def test_tunnel_uuid_validation_and_uniqueness(client, stack):
    host = stack["mini"]["id"]
    bad = client.post(
        "/api/tunnels", json={"name": "x", "host_device_id": host, "tunnel_uuid": "abc123"}
    )
    assert bad.status_code == 422
    _tunnel(client, host, tunnel_uuid=TUNNEL_UUID.upper())
    dup = client.post(
        "/api/tunnels", json={"name": "y", "host_device_id": host, "tunnel_uuid": TUNNEL_UUID}
    )
    assert dup.status_code == 409


def test_tunnel_credentials_json_rejected_but_path_allowed(client, stack):
    tunnel = _tunnel(
        client, stack["mini"]["id"], credentials_location="1Password / cloudflared home"
    )
    url = f"/api/tunnels/{tunnel['id']}/snapshots"
    bad = client.post(url, json={"content": '{"AccountTag":"a","TunnelSecret":"b"}'})
    assert bad.status_code == 422
    assert "憑證存放位置" in bad.json()["detail"]["message"]
    ok = client.post(
        url, json={"content": "tunnel: home\ncredentials-file: /etc/cloudflared/a.json"}
    )
    assert ok.status_code == 200
    field = client.put(
        f"/api/tunnels/{tunnel['id']}",
        json={"name": "home", "host_device_id": stack["mini"]["id"], "notes": "TunnelSecret: abc"},
    )
    assert field.status_code == 422


def test_hostname_unique_and_format(client, stack):
    a = _tunnel(client, stack["mini"]["id"], name="a")
    b = _tunnel(client, stack["mini"]["id"], name="b")
    assert (
        _hostname(client, a["id"], "Status.Example.com").json()["hostname"] == "status.example.com"
    )
    assert _hostname(client, b["id"], "status.example.com").status_code == 409
    assert _hostname(client, b["id"], "https://x.example.com/path").status_code == 422
    missing = client.post(f"/api/tunnels/{a['id']}/hostnames", json={"hostname": "y.example.com"})
    assert missing.status_code == 422


def test_suggest_nginx_site_from_internal_address(client, stack):
    site = _site(client, stack["nas"]["id"], listen_port=80)
    result = client.get(
        "/api/nginx-suggestions", params={"address": "http://192.168.50.10:80"}
    ).json()
    assert [s["id"] for s in result] == [site["id"]]
    implicit = client.get(
        "/api/nginx-suggestions", params={"address": "http://192.168.50.10"}
    ).json()
    assert [s["id"] for s in implicit] == [site["id"]]
    other = client.get(
        "/api/nginx-suggestions", params={"address": "http://192.168.50.10:8080"}
    ).json()
    assert other == []


def test_full_exposure_path(client, stack):
    site = _site(client, stack["nas"]["id"])
    _location(client, site["id"], "/", service_id=stack["homepage"]["id"])
    tunnel = _tunnel(client, stack["mini"]["id"])
    record = _hostname(
        client,
        tunnel["id"],
        "home.example.com",
        nginx_site_id=site["id"],
        internal_address="http://192.168.50.10:80",
    ).json()
    path = client.get(f"/api/tunnel-hostnames/{record['id']}/path").json()
    assert [p["label"] for p in path] == [
        "home.example.com",
        "home",
        "Nginx home.example.com",
        "Homepage",
        "VM-1",
        "Proxmox-1",
    ]
    assert path[-1]["link"] == f"/devices/{stack['proxmox']['id']}"


def test_delete_tunnel_cascades_hostnames_and_snapshots(client, stack):
    tunnel = _tunnel(client, stack["mini"]["id"])
    for name in ["a.example.com", "b.example.com", "c.example.com"]:
        _hostname(client, tunnel["id"], name)
    client.post(f"/api/tunnels/{tunnel['id']}/snapshots", json={"content": "tunnel: home"})
    assert len(client.get(f"/api/tunnels/{tunnel['id']}").json()["hostnames"]) == 3
    assert client.delete(f"/api/tunnels/{tunnel['id']}").status_code == 204
    assert client.get(f"/api/tunnels/{tunnel['id']}").status_code == 404
    again = _tunnel(client, stack["mini"]["id"], name="home2")
    assert _hostname(client, again["id"], "a.example.com").status_code == 201
