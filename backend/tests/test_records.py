from datetime import timedelta

import pytest

from app.services.secrets_guard import find_secret
from tests.helpers import make_device, make_interface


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
    body = {"name": name, "connectors": [{"device_id": host_id}], **fields}
    response = client.post("/api/tunnels", json=body)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def stack(client):
    """Proxmox-1 → VM-1 → Homepage，NAS-1 跑 Nginx，迷你主機跑 cloudflared。"""
    proxmox = make_device(client, "Proxmox-1", "Proxmox 主機")
    vm = make_device(client, "VM-1", "虛擬機", installed_in_id=proxmox["id"])
    nas = make_device(client, "NAS-1", "NAS")
    nic = make_interface(client, nas["id"], mac="00:11:32:00:00:06")
    client.post(f"/api/interfaces/{nic['id']}/ip-assignments", json={"ip": "192.168.50.10"})
    mini = make_device(client, "迷你主機-1", "迷你主機")
    homepage = _service(client, vm["id"], ports=[{"host_port": 3000}], exposure="tunnel")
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
    kuma = _service(
        client, vps["id"], "Uptime Kuma", ports=[{"host_port": 3001}], deploy_method="docker"
    )
    assert kuma["host"] == {"id": vps["id"], "name": "VPS-1"}
    names = [
        s["name"] for s in client.get("/api/services", params={"host_device_id": vps["id"]}).json()
    ]
    assert names == ["Uptime Kuma"]


def test_service_validation(client):
    host = make_device(client, "VPS-1", "VPS")
    base = {"name": "X", "host_device_id": host["id"]}
    assert (
        client.post("/api/services", json={**base, "ports": [{"host_port": 70000}]}).status_code
        == 422
    )
    assert (
        client.post("/api/services", json={**base, "monitor_url": "kuma/status/1"}).status_code
        == 422
    )
    # 手動對外方式與直接公開網址已移除：舊欄位不被接受也不會輸出
    legacy = {**base, "exposure": "direct_port", "direct_public_url": "https://x.example.com:8443"}
    created = client.post("/api/services", json=legacy).json()
    assert not {"exposure", "direct_public_url", "public_urls"} & created.keys()
    assert created["access"] == {"scope": "none", "methods": [], "entries": []}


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


# ── Tunnel ──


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
