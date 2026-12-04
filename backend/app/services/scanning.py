"""區網掃描：執行 arp-scan／nmap（唯讀，不碰路由器）、查 MAC 廠牌，並把結果寫回網卡狀態與待確認清單。"""

import functools
import ipaddress
import json
import re
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

from app.clock import Clock
from app.models import (
    Device,
    DiscoveredHost,
    Interface,
    InterfacePresence,
    IpAssignment,
    ScanRun,
    ScanSettings,
)
from app.services import addressing
from app.services.notifications import NotificationEvent, enqueue

SCAN_TIMEOUT_SECONDS = 120
RUN_RETENTION = timedelta(days=30)


@dataclass(frozen=True)
class SeenHost:
    ip: str
    mac: str


# 掃描無法完成（工具不存在、權限不足、逾時）；訊息會寫入掃描紀錄。
class ScanError(Exception):
    pass


class Scanner(Protocol):
    # 掃描指定網段，回傳看到的 (IP, MAC)；失敗時拋出 ScanError。
    def scan(self, cidrs: list[str]) -> list[SeenHost]: ...


# 執行外部指令（不經 shell）；把找不到工具、逾時與非零結束碼都轉成 ScanError。
def _run(command: list[str]) -> str:
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=SCAN_TIMEOUT_SECONDS, check=False
        )
    except FileNotFoundError:
        raise ScanError(f"找不到掃描工具：{command[0]}") from None
    except subprocess.TimeoutExpired:
        raise ScanError(f"掃描逾時（超過 {SCAN_TIMEOUT_SECONDS} 秒）") from None
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        message = detail[-1] if detail else f"結束碼 {result.returncode}"
        if "permission" in message.lower() or "operation not permitted" in message.lower():
            message = f"權限不足（容器需要 NET_RAW）：{message}"
        raise ScanError(message)
    return result.stdout


# 同一 MAC 可能因 ARP 重複回應出現多次，只保留第一筆。
def _dedupe(hosts: list[SeenHost]) -> list[SeenHost]:
    seen: dict[str, SeenHost] = {}
    for host in hosts:
        seen.setdefault(host.mac, host)
    return list(seen.values())


_ARP_LINE = re.compile(r"^(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F:]{17})\b")


# 解析 `arp-scan --plain` 的輸出（每行：IP、MAC、廠牌）。
def parse_arp_scan(output: str) -> list[SeenHost]:
    hosts = []
    for line in output.splitlines():
        match = _ARP_LINE.match(line.strip())
        if match:
            hosts.append(SeenHost(ip=match[1], mac=addressing.normalize_mac(match[2])))
    return _dedupe(hosts)


# 解析 `nmap -sn -oX -` 的 XML 輸出；沒有 MAC 的主機（例如掃描機本身）略過。
def parse_nmap_xml(output: str) -> list[SeenHost]:
    hosts = []
    for host in ET.fromstring(output).iter("host"):
        ip = mac = None
        for address in host.iter("address"):
            if address.get("addrtype") == "ipv4":
                ip = address.get("addr")
            elif address.get("addrtype") == "mac":
                mac = address.get("addr")
        if ip and mac:
            hosts.append(SeenHost(ip=ip, mac=addressing.normalize_mac(mac)))
    return _dedupe(hosts)


# arp-scan 掃描；--plain 只輸出結果行，逐一網段執行。
class ArpScanScanner:
    # 掃描每個網段並合併結果。
    def scan(self, cidrs: list[str]) -> list[SeenHost]:
        hosts: list[SeenHost] = []
        for cidr in cidrs:
            hosts += parse_arp_scan(_run(["arp-scan", "--plain", "--retry=2", cidr]))
        return _dedupe(hosts)


# nmap ping 掃描；--privileged 讓具 NET_RAW 檔案權限的非 root 使用者也能取得 MAC。
class NmapScanner:
    # 掃描每個網段並合併結果。
    def scan(self, cidrs: list[str]) -> list[SeenHost]:
        hosts: list[SeenHost] = []
        for cidr in cidrs:
            hosts += parse_nmap_xml(_run(["nmap", "-sn", "-n", "--privileged", "-oX", "-", cidr]))
        return _dedupe(hosts)


# 端對端測試用：從 JSON 檔讀取 [{ip, mac}]，檔案不存在時視為什麼都沒看到。
class FixtureScanner:
    def __init__(self, path: Path) -> None:
        self._path = path

    # 讀取測試檔內容作為掃描結果。
    def scan(self, cidrs: list[str]) -> list[SeenHost]:
        if not self._path.exists():
            return []
        rows = json.loads(self._path.read_text(encoding="utf-8"))
        return [SeenHost(ip=r["ip"], mac=addressing.normalize_mac(r["mac"])) for r in rows]


# 依設定的工具建立掃描器；設定測試檔時一律使用測試掃描器。
def build_scanner(tool: str, fixture: Path | None) -> Scanner:
    if fixture is not None:
        return FixtureScanner(fixture)
    return NmapScanner() if tool == "nmap" else ArpScanScanner()


# 載入 OUI 對照檔（前綴六碼 → 廠牌），結果快取；檔案不存在時回傳空表。
@functools.cache
def _oui_table(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    table = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        prefix, _, vendor = line.partition("\t")
        table[prefix] = vendor
    return table


# 以 MAC 前綴離線查廠牌；私人隨機 MAC 沒有對應廠牌。
def lookup_vendor(mac: str, oui_path: Path) -> str | None:
    if addressing.is_private_mac(mac):
        return "私人 MAC（無廠牌）"
    return _oui_table(oui_path).get(mac.replace(":", "")[:6])


# 取得單列掃描設定。
def get_settings(db: Session) -> ScanSettings:
    return db.get(ScanSettings, 1)


# 判斷 IP 是否落在任一掃描網段。
def _in_scan_range(ip: str | None, networks: list[ipaddress.IPv4Network]) -> bool:
    return ip is not None and any(ipaddress.IPv4Address(ip) in n for n in networks)


# 把一次掃描結果寫入資料庫（單一交易）：
# 1. 比對到的網卡：更新設備最後上線時間、對應網段 IP 配置的觀測 IP、在線狀態歸零。
# 2. 之前看過、仍在掃描範圍內但這次沒看到的網卡：未回應次數 +1，達門檻改為離線。
# 3. 比對不到的 MAC：upsert 待確認紀錄，首次出現時排入「新設備出現」通知。
def apply_results(
    db: Session,
    hosts: list[SeenHost],
    now: datetime,
    settings: ScanSettings,
    oui_path: Path,
) -> tuple[int, int]:
    networks = [ipaddress.IPv4Network(c) for c in settings.cidrs]
    interfaces = db.scalars(
        select(Interface)
        .where(Interface.mac.is_not(None))
        .options(
            selectinload(Interface.ip_assignments).selectinload(IpAssignment.network),
            selectinload(Interface.device),
        )
    ).all()
    by_mac = {i.mac: i for i in interfaces}
    presence = {p.interface_id: p for p in db.scalars(select(InterfacePresence))}
    seen_interface_ids: set[int] = set()
    new_count = 0

    for host in hosts:
        interface = by_mac.get(host.mac)
        if interface is not None:
            seen_interface_ids.add(interface.id)
            device: Device = interface.device
            device.last_seen_at = now
            ip = ipaddress.IPv4Address(host.ip)
            for assignment in interface.ip_assignments:
                if addressing.ip_in_network_hosts(ip, addressing.network_of(assignment.network)):
                    assignment.observed_ip = host.ip
            record = presence.get(interface.id)
            if record is None:
                record = InterfacePresence(interface_id=interface.id, last_seen_at=now)
                db.add(record)
            record.state = "online"
            record.missed_count = 0
            record.last_ip = host.ip
            record.last_seen_at = now
            continue

        discovered = db.scalar(select(DiscoveredHost).where(DiscoveredHost.mac == host.mac))
        if discovered is None:
            discovered = DiscoveredHost(
                mac=host.mac,
                first_seen_at=now,
                last_seen_at=now,
                status="pending",
                vendor=lookup_vendor(host.mac, oui_path),
            )
            db.add(discovered)
            new_count += 1
        elif discovered.status == "bound":
            # 已綁定的 MAC 卻比對不到網卡：網卡被刪除或 MAC 被改掉，回到待確認但不重複通知。
            discovered.status = "pending"
            discovered.interface_id = None
        discovered.last_ip = host.ip
        discovered.last_seen_at = now
        if not discovered.notified:
            discovered.notified = True
            private = "（私人隨機 MAC）" if addressing.is_private_mac(host.mac) else ""
            enqueue(
                db,
                NotificationEvent(
                    "new_device",
                    "發現新設備",
                    f"MAC {host.mac}{private}\nIP {host.ip}\n廠牌 {discovered.vendor or '不明'}",
                    "/discovered",
                ),
                now,
            )

    for interface_id, record in presence.items():
        if interface_id in seen_interface_ids or not _in_scan_range(record.last_ip, networks):
            continue
        record.missed_count += 1
        if record.missed_count >= settings.offline_threshold:
            record.state = "offline"
    return len(hosts), new_count


# 執行一次掃描並記錄：掃描失敗只寫入錯誤紀錄，不變更任何設備或網卡狀態。
def run_scan(db: Session, scanner: Scanner, clock: Clock, trigger: str, oui_path: Path) -> ScanRun:
    settings = get_settings(db)
    now = clock.now()
    run = ScanRun(started_at=now, trigger=trigger)
    try:
        hosts = scanner.scan(list(settings.cidrs))
    except ScanError as exc:
        run.error = str(exc)
    else:
        run.found_count, run.new_count = apply_results(db, hosts, now, settings, oui_path)
    run.duration_ms = int((clock.now() - now).total_seconds() * 1000)
    db.add(run)
    db.commit()
    return run


# 清除超過保留期限的掃描紀錄。
def purge_old(db: Session, now: datetime) -> None:
    db.execute(delete(ScanRun).where(ScanRun.started_at < now - RUN_RETENTION))


# 網卡在線狀態：沒有紀錄或最後 IP 已不在掃描範圍時為未知。
def interface_state(record: InterfacePresence | None, cidrs: list[str]) -> str:
    if record is None:
        return "unknown"
    if not _in_scan_range(record.last_ip, [ipaddress.IPv4Network(c) for c in cidrs]):
        return "unknown"
    return record.state


# 設備在線狀態取網卡中最佳者：在線 > 離線 > 未知。
def device_state(states: list[str]) -> str:
    for state in ("online", "offline"):
        if state in states:
            return state
    return "unknown"
