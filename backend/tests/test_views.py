import json

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models import IpAssignment
from tests.helpers import make_device, make_interface


def _assign(client, device, ip, mac=None):
    nic = make_interface(client, device["id"], mac=mac)
    response = client.post(f"/api/interfaces/{nic['id']}/ip-assignments", json={"ip": ip})
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def world(client):
    """Proxmox-1 → VM-1 → Homepage（經 Tunnel home、Nginx 對外）、UPS-1 供電給 NAS-1 與路由器。"""
    router = make_device(client, "路由器", "路由器")
    switch = make_device(client, "Switch-1", "交換器")
    ups = make_device(client, "UPS-1", "UPS")
    proxmox = make_device(
        client, "Proxmox-1", "Proxmox 主機", power_supply="ups", power_source_id=ups["id"]
    )
    vm = make_device(client, "VM-1", "虛擬機", installed_in_id=proxmox["id"])
    nas = make_device(client, "NAS-1", "NAS", power_supply="ups", power_source_id=ups["id"])
    client.put(
        f"/api/devices/{router['id']}",
        json={
            "name": "路由器",
            "type_id": router["type_id"],
            "power_supply": "ups",
            "power_source_id": ups["id"],
        },
    )
    for i in range(4):
        make_device(
            client, f"硬碟 {i}", "硬碟", installed_in_id=nas["id"], attributes={"capacity": "4TB"}
        )
    tv = make_device(client, "電視", "娛樂")
    make_interface(client, tv["id"], connected_to_id=switch["id"], port="Port 3")
    make_interface(client, switch["id"], connected_to_id=router["id"], port="LAN 1")
    homepage = client.post(
        "/api/services", json={"name": "Homepage", "host_device_id": vm["id"]}
    ).json()
    site = client.post(
        "/api/nginx-sites",
        json={
            "host_device_id": nas["id"],
            "server_name": "home.example.com",
        },
    ).json()
    client.post(
        f"/api/nginx-sites/{site['id']}/locations", json={"path": "/", "service_id": homepage["id"]}
    )
    tunnel = client.post(
        "/api/tunnels", json={"name": "home", "connectors": [{"device_id": proxmox["id"]}]}
    ).json()
    endpoint = client.post(
        "/api/access-endpoints",
        json={
            "url": "https://home.example.com",
            "routes": [
                {
                    "scope": "external",
                    "method": "tunnel_nginx",
                    "tunnel_id": tunnel["id"],
                    "nginx_site_id": site["id"],
                    "internal_address": "http://192.168.50.10:80",
                    "dns_provider": "cloudflare",
                    "access_protected": True,
                }
            ],
        },
    )
    assert endpoint.status_code == 201, endpoint.text
    return locals()


# ── 設備詳細頁 ──


def test_proxmox_overview_shows_vm_services_and_urls(client, world):
    data = client.get(f"/api/devices/{world['proxmox']['id']}/overview").json()
    [service] = data["services"]
    assert service["name"] == "Homepage" and service["on_child"] is True
    assert service["host"]["name"] == "VM-1"
    [entry] = service["access"]["entries"]
    assert (entry["url"], entry["scope"], entry["tunnel"]["name"]) == (
        "https://home.example.com/",
        "external",
        "home",
    )
    assert service["access"]["scope"] == "external"
    assert [t["name"] for t in data["tunnels"]] == ["home"]
    assert data["power_source"]["name"] == "UPS-1"


def test_nas_overview_lists_disks_and_sites(client, world):
    data = client.get(f"/api/devices/{world['nas']['id']}/overview").json()
    assert len(data["children"]) == 4
    assert data["children"][0]["attributes"] == {"capacity": "4TB"}
    assert [s["name"] for s in data["nginx_sites"]] == ["home.example.com"]
    assert data["services"] == [] and data["attachments"] == []


def test_ups_overview_lists_powered_devices(client, world):
    data = client.get(f"/api/devices/{world['ups']['id']}/overview").json()
    assert sorted(p["name"] for p in data["powered_devices"]) == ["NAS-1", "Proxmox-1", "路由器"]


def test_vm_overview_parent_chain(client, world):
    data = client.get(f"/api/devices/{world['vm']['id']}/overview").json()
    assert [p["name"] for p in data["parent_chain"]] == ["Proxmox-1"]
    assert data["services"][0]["on_child"] is False


# ── IP 總覽 ──


def _overview(client):
    return client.get("/api/networks/1/overview").json()


def _status(data, ip):
    return next(a for a in data["addresses"] if a["ip"] == ip)


def test_free_address_and_zone(client):
    data = _overview(client)
    assert len(data["addresses"]) == 254
    entry = _status(data, "192.168.50.52")
    assert entry["status"] == "free" and entry["zone_name"] == "行動"


def test_mobile_zone_stats(client):
    for i in range(12):
        phone = make_device(client, f"手機 {i}", "行動裝置")
        _assign(client, phone, f"192.168.50.{50 + i}")
    zone = next(z for z in _overview(client)["zones"] if z["name"] == "行動")
    assert (zone["total"], zone["assigned"], zone["available"]) == (50, 12, 38)
    outside = next(z for z in _overview(client)["zones"] if z["zone_id"] is None)
    assert outside["total"] == 254 - 198


def test_assigned_and_anomaly(client):
    tv = make_device(client, "電視", "娛樂")
    phone = make_device(client, "手機", "行動裝置")
    _assign(client, tv, "192.168.50.150")
    _assign(client, phone, "192.168.50.52")
    with Session(client.app.state.engine) as db:
        db.execute(
            update(IpAssignment)
            .where(IpAssignment.ip == "192.168.50.150")
            .values(observed_ip="192.168.50.183")
        )
        db.commit()
    data = _overview(client)
    assert _status(data, "192.168.50.52")["status"] == "assigned"
    assert _status(data, "192.168.50.52")["device_name"] == "手機"
    assert _status(data, "192.168.50.150")["status"] == "anomaly"
    squatted = _status(data, "192.168.50.183")
    assert squatted["status"] == "anomaly" and squatted["device_name"] == "電視"


def test_unregistered_occupancy(client, app_settings, tmp_path):
    path = tmp_path / "scan.json"
    app_settings.scanner_fixture = path
    path.write_text(json.dumps([{"ip": "192.168.50.201", "mac": "3C:22:FB:00:11:22"}]))
    client.post("/api/scan/run")
    entry = _status(_overview(client), "192.168.50.201")
    assert entry["status"] == "unregistered"
    assert entry["discovered_id"] == client.get("/api/discovered-hosts").json()[0]["id"]


# ── 關聯圖 ──


def _graph(client, kind, **params):
    data = client.get(f"/api/graphs/{kind}", params=params).json()
    labels = {n["id"]: n["label"] for n in data["nodes"]}
    edges = {(labels[e["source"]], labels[e["target"]], e["label"]) for e in data["edges"]}
    return data, set(labels.values()), edges


def test_hosts_graph(client, world):
    _, labels, edges = _graph(client, "hosts")
    assert ("Proxmox-1", "VM-1", "安裝於") in edges
    assert ("VM-1", "Homepage", None) in edges
    assert not any(label.startswith("硬碟") for label in labels)


def test_graph_device_nodes_carry_icon(client, world):
    data, _, _ = _graph(client, "hosts")
    icons = {n["label"]: n["icon"] for n in data["nodes"]}
    assert icons["Proxmox-1"] == "hypervisor"
    assert icons["VM-1"] == "vm"
    assert icons["Homepage"] is None


def test_exposure_graph(client, world):
    _, _, edges = _graph(client, "exposure")
    assert ("https://home.example.com/", "home", "外網・Access") in edges
    assert ("home", "home.example.com", None) in edges  # Tunnel → Nginx 站台
    assert ("home.example.com", "/", None) in edges  # 站台 → Location
    assert ("/", "Homepage", None) in edges  # Location → 服務
    assert ("Homepage", "VM-1", None) in edges
    assert ("home", "Proxmox-1", "Connector") in edges  # 部署，不屬於轉送路徑


def test_power_graph(client, world):
    _, _, edges = _graph(client, "power")
    assert {e[1] for e in edges if e[0] == "UPS-1"} == {"NAS-1", "Proxmox-1", "路由器"}


def test_zones_graph(client):
    data, labels, edges = _graph(client, "zones")
    assert "IoT .100–.149" in labels and edges == set()
    iot = next(n for n in data["nodes"] if n["label"].startswith("IoT"))
    assert iot["link"].startswith("/ip-overview?network=1&zone=")


def test_wiring_graph(client, world):
    _, _, edges = _graph(client, "wiring")
    assert ("Switch-1", "電視", "Port 3・有線") in edges
    assert ("路由器", "Switch-1", "LAN 1・有線") in edges
    nas = world["nas"]
    make_interface(client, nas["id"], mac="00:11:32:00:00:06")
    unwired = client.get("/api/graphs/wiring").json()["unwired"]
    assert [u["name"] for u in unwired] == ["NAS-1"]


def test_retired_device_and_downstream_hidden(client, world):
    proxmox = world["proxmox"]
    body = {
        "name": "Proxmox-1",
        "type_id": proxmox["type_id"],
        "status": "retired",
        "power_supply": "ups",
        "power_source_id": world["ups"]["id"],
    }
    assert client.put(f"/api/devices/{proxmox['id']}", json=body).status_code == 200
    _, labels, _ = _graph(client, "hosts")
    assert "Proxmox-1" not in labels and "VM-1" not in labels and "Homepage" not in labels
    _, labels, _ = _graph(client, "hosts", include_retired=True)
    assert {"Proxmox-1", "VM-1", "Homepage"} <= labels
