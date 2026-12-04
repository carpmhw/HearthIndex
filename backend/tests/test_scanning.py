import json
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import NotificationLog, ScanRun
from app.services import scanning
from app.services.scanning import ScanError, parse_arp_scan, parse_nmap_xml
from tests.helpers import make_device, make_interface

ARP_OUTPUT = """192.168.50.1\tf0:2f:74:00:00:05\tASUSTek COMPUTER INC.
192.168.50.52\tda:a1:19:00:00:01\t(Unknown: locally administered)
192.168.50.52\tda:a1:19:00:00:01\t(Unknown: locally administered) (DUP: 2)
"""

NMAP_XML = """<?xml version="1.0"?>
<nmaprun>
<host><status state="up"/><address addr="192.168.50.14" addrtype="ipv4"/></host>
<host><status state="up"/><address addr="192.168.50.10" addrtype="ipv4"/>
<address addr="00:11:32:00:00:06" addrtype="mac" vendor="Synology"/></host>
</nmaprun>"""


@pytest.fixture
def seen(app_settings, tmp_path: Path):
    path = tmp_path / "scan.json"
    app_settings.scanner_fixture = path

    def write(*hosts: tuple[str, str]) -> None:
        path.write_text(json.dumps([{"ip": ip, "mac": mac} for ip, mac in hosts]))

    write()
    return write


def _scan(client) -> dict:
    response = client.post("/api/scan/run")
    assert response.status_code == 200, response.text
    return response.json()


def _phone(client, mac="A4:83:E7:12:34:56", ip="192.168.50.52"):
    device = make_device(client, "手機", "行動裝置")
    nic = make_interface(client, device["id"], mac=mac)
    if ip:
        client.post(f"/api/interfaces/{nic['id']}/ip-assignments", json={"ip": ip})
    return device


def _device(client, device_id):
    return client.get(f"/api/devices/{device_id}").json()


def test_parse_arp_scan_dedupes():
    hosts = parse_arp_scan(ARP_OUTPUT)
    assert [(h.ip, h.mac) for h in hosts] == [
        ("192.168.50.1", "F0:2F:74:00:00:05"),
        ("192.168.50.52", "DA:A1:19:00:00:01"),
    ]


def test_parse_nmap_skips_hosts_without_mac():
    assert [(h.ip, h.mac) for h in parse_nmap_xml(NMAP_XML)] == [
        ("192.168.50.10", "00:11:32:00:00:06")
    ]


def test_missing_tool_becomes_scan_error(monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError

    monkeypatch.setattr(subprocess, "run", missing)
    with pytest.raises(ScanError, match="找不到掃描工具"):
        scanning.ArpScanScanner().scan(["192.168.50.0/24"])


def test_timeout_becomes_scan_error(monkeypatch):
    def slow(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="arp-scan", timeout=120)

    monkeypatch.setattr(subprocess, "run", slow)
    with pytest.raises(ScanError, match="逾時"):
        scanning.NmapScanner().scan(["192.168.50.0/24"])


def test_permission_error_mentions_net_raw(monkeypatch):
    def denied(*args, **kwargs):
        return subprocess.CompletedProcess(args, 1, "", "pcap_activate: Operation not permitted")

    monkeypatch.setattr(subprocess, "run", denied)
    with pytest.raises(ScanError, match="NET_RAW"):
        scanning.ArpScanScanner().scan(["192.168.50.0/24"])


def test_default_settings(client):
    assert client.get("/api/scan/settings").json() == {
        "enabled": False,
        "interval_minutes": 30,
        "cidrs": ["192.168.50.0/24"],
        "tool": "arp-scan",
        "offline_threshold": 3,
    }


def test_settings_validation(client):
    base = client.get("/api/scan/settings").json()
    assert (
        client.put("/api/scan/settings", json={**base, "interval_minutes": 15}).status_code == 422
    )
    assert (
        client.put("/api/scan/settings", json={**base, "offline_threshold": 11}).status_code == 422
    )
    assert (
        client.put("/api/scan/settings", json={**base, "cidrs": ["10.0.0.5/24"]}).status_code == 422
    )
    ok = client.put(
        "/api/scan/settings", json={**base, "cidrs": ["192.168.50.0/24", "10.0.0.0/24"]}
    )
    assert ok.json()["cidrs"] == ["192.168.50.0/24", "10.0.0.0/24"]


def test_registered_phone_comes_online(client, seen, clock):
    phone = _phone(client)
    seen(("192.168.50.52", "A4:83:E7:12:34:56"))
    run = _scan(client)
    assert run["found_count"] == 1 and run["new_count"] == 0 and run["trigger"] == "manual"
    detail = _device(client, phone["id"])
    assert detail["online_status"] == "online"
    assert detail["last_seen_at"].startswith("2026-12-04T02:00")
    assert detail["interfaces"][0]["ip_assignments"][0]["observed_ip"] == "192.168.50.52"
    assert detail["interfaces"][0]["ip_assignments"][0]["anomaly"] is False


def test_reserved_ip_mismatch_is_anomaly_and_recovers(client, seen):
    tv = make_device(client, "電視", "娛樂")
    nic = make_interface(client, tv["id"], mac="B8:27:EB:00:00:04")
    client.post(f"/api/interfaces/{nic['id']}/ip-assignments", json={"ip": "192.168.50.150"})
    seen(("192.168.50.183", "B8:27:EB:00:00:04"))
    _scan(client)
    assert client.get("/api/ip-anomalies").json() == [
        {
            "assignment_id": 1,
            "device_id": tv["id"],
            "device_name": "電視",
            "ip": "192.168.50.150",
            "observed_ip": "192.168.50.183",
        }
    ]
    seen(("192.168.50.150", "B8:27:EB:00:00:04"))
    _scan(client)
    assert client.get("/api/ip-anomalies").json() == []


def test_iot_missing_twice_stays_online(client, seen, clock):
    plug = _phone(client, mac="3C:22:FB:00:00:03", ip="192.168.50.100")
    seen(("192.168.50.100", "3C:22:FB:00:00:03"))
    _scan(client)
    seen()
    _scan(client)
    _scan(client)
    assert _device(client, plug["id"])["online_status"] == "online"
    seen(("192.168.50.100", "3C:22:FB:00:00:03"))
    _scan(client)
    seen()
    for _ in range(3):
        _scan(client)
    assert _device(client, plug["id"])["online_status"] == "offline"


def test_never_seen_or_out_of_range_is_unknown(client, seen):
    vps = make_device(client, "VPS-1", "VPS")
    make_interface(client, vps["id"], mac="52:54:00:00:00:01")
    _scan(client)
    assert _device(client, vps["id"])["online_status"] == "unknown"
    assert _device(client, vps["id"])["interfaces"][0]["presence"] == "unknown"


def test_failed_scan_changes_nothing(client, seen, app_settings):
    phone = _phone(client)
    seen(("192.168.50.52", "A4:83:E7:12:34:56"))
    _scan(client)
    app_settings.scanner_fixture.write_text("not json")

    class Broken:
        def scan(self, cidrs):
            raise ScanError("權限不足（容器需要 NET_RAW）")

    with Session(client.app.state.engine) as db:
        run = scanning.run_scan(db, Broken(), client.app.state.runtime.clock, "manual", Path("x"))
        assert run.error.startswith("權限不足")
    assert _device(client, phone["id"])["online_status"] == "online"


def test_concurrent_manual_scan_conflicts(client, seen):
    lock = client.app.state.runtime._scan_lock
    lock.acquire()
    try:
        response = client.post("/api/scan/run")
    finally:
        lock.release()
    assert response.status_code == 409


def test_runs_listed_and_purged_after_30_days(client, seen, clock):
    _scan(client)
    assert len(client.get("/api/scan/runs").json()) == 1
    clock.advance(timedelta(days=31))
    with Session(client.app.state.engine) as db:
        scanning.purge_old(db, clock.now())
        db.commit()
        assert db.scalars(select(ScanRun)).all() == []


def test_vendor_lookup_uses_oui_file(client, seen, app_settings):
    app_settings.oui_path.write_text("F02F74\tASUSTek COMPUTER INC.\n")
    scanning._oui_table.cache_clear()
    seen(("192.168.50.1", "F0:2F:74:00:00:05"), ("192.168.50.77", "DA:A1:19:00:00:01"))
    _scan(client)
    hosts = {h["mac"]: h for h in client.get("/api/discovered-hosts").json()}
    assert hosts["F0:2F:74:00:00:05"]["vendor"] == "ASUSTek COMPUTER INC."
    assert hosts["DA:A1:19:00:00:01"]["vendor"] == "私人 MAC（無廠牌）"
    with Session(client.app.state.engine) as db:
        titles = [n.title for n in db.scalars(select(NotificationLog))]
    assert titles == ["發現新設備", "發現新設備"]
