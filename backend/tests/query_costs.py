"""查詢成本基準的共用工具：固定種子的資料快照，以及會回報每個請求 SQL 數的應用工廠。

後端 test_query_costs.py 與前端 e2e/46-query-costs.spec.ts 共用，讓兩邊量的是同一份資料。
只寫入呼叫端指定的獨立 SQLite，不碰開發、一般 E2E 或正式資料。
"""

import hashlib
import random
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.clock import FakeClock
from app.config import Settings
from app.db import make_engine
from app.main import create_app
from app.migrations import upgrade_to_head
from app.models import (
    AccessEndpoint,
    AccessReview,
    AccessRoute,
    ConfigSnapshot,
    DependencyKind,
    Device,
    DeviceType,
    DiscoveredHost,
    Interface,
    InterfacePresence,
    IpAssignment,
    Network,
    NetworkZone,
    NginxLocation,
    NginxSite,
    NotificationLog,
    Renewal,
    ScanRun,
    ScanSettings,
    Service,
    ServiceDependency,
    ServiceNetwork,
    ServicePort,
    Tunnel,
    TunnelConnector,
)

SEED = 20261223
# 資料與「現在」都固定，剩餘天數與輸出大小才不會隨執行日期改變
NOW = datetime(2026, 12, 4, 2, 0, tzinfo=UTC)
SQL_COUNT_HEADER = "X-SQL-Count"

_sql_count: ContextVar[list[int] | None] = ContextVar("sql_count", default=None)


# 建立有固定內容的資料庫並回傳內容雜湊；雜湊相同即代表前後量測用的是同一份快照。
# 每台設備兩張網卡、每個服務一個入口；其他關聯依筆數等比例增加，網段、分區與類型數固定，
# 因此兩種規模的 SQL 差異只會來自逐筆查詢。
def build_snapshot(path: Path, devices: int, services: int) -> str:
    engine = make_engine(path)
    upgrade_to_head(engine)
    with Session(engine) as db:
        _seed(db, devices, services)
        db.commit()
    with engine.connect() as conn:
        # 只比對排序後的資料列：資料表約束與多對多資料列的寫入順序每次不同，不影響內容與輸出。
        # 排除遷移版本，之後只新增遷移、沒有改動資料時仍可和舊結果比較
        dump = conn.connection.driver_connection.iterdump()
        rows = sorted(
            line
            for line in dump
            if line.startswith("INSERT") and not line.startswith('INSERT INTO "alembic_version"')
        )
    engine.dispose()
    return hashlib.sha256("\n".join(rows).encode()).hexdigest()


# 第 i 台設備在 10.<octet>.0.0/16 的位址與整數值；避開前 256 個位址，不會用到網路位址
def _ip(second_octet: int, i: int) -> tuple[str, int]:
    offset = i + 256
    value = (10 << 24) + (second_octet << 16) + offset
    return f"10.{second_octet}.{offset >> 8}.{offset & 255}", value


# 寫入掃描範圍、設備與其網卡、待確認與到期項目，再接著寫入服務；所有隨機值都來自同一個固定種子
def _seed(db: Session, device_count: int, service_count: int) -> None:
    rng = random.Random(SEED)
    types = {t.name: t for t in db.scalars(select(DeviceType))}
    names = ["迷你主機", "NAS", "IoT", "虛擬機"]
    nets = []
    for octet in (10, 20):
        base = (10 << 24) + (octet << 16)
        nets.append(
            Network(
                name=f"基準網段 {octet}",
                cidr=f"10.{octet}.0.0/16",
                zones=[
                    NetworkZone(
                        name=f"分區 {octet}-{z}",
                        start_int=base + z * 32768 + 1,
                        end_int=base + z * 32768 + 32766,
                        device_types=[types[n] for n in names[z : z + 3]],
                    )
                    for z in range(2)
                ],
            )
        )
    db.add_all(nets)
    db.get(ScanSettings, 1).cidrs = ["10.10.0.0/16", "10.20.0.0/16"]

    devices: list[Device] = []
    for i in range(device_count):
        type_name = names[i % 4]
        # 首台當作交換器與宿主，永遠使用中
        status = "retired" if i % 20 == 19 else "transferred" if i % 20 == 18 else "active"
        devices.append(
            Device(
                # 直接指定 id，虛擬機才能在建立時就指向宿主；事後回填會觸發 updated_at 自動更新
                id=i + 1,
                installed_in_id=i - 2 if type_name == "虛擬機" else None,
                name=f"基準設備 {i:04d}",
                type_id=types[type_name].id,
                model=f"Model-{rng.randrange(1000):03d}",
                serial_number=f"SN{rng.randrange(10**9):09d}" if i % 3 else None,
                location=f"位置 {i % 8}",
                status=status,
                confidence=rng.choice(["confirmed", "estimated", "unknown"]),
                notes=f"第 {i} 台基準設備的備註",
                created_at=NOW,
                updated_at=NOW,
            )
        )
    db.add_all(devices)
    db.flush()
    presence = []
    for i, device in enumerate(devices):
        for n in range(2):
            ip, ip_int = _ip((10, 20)[n], i)
            nic = Interface(
                label=f"eth{n}",
                mac=f"10:{n:02X}:00:00:{i >> 8:02X}:{i & 255:02X}",
                connected_to_id=devices[0].id if i else None,
                port=f"port-{i}",
                ip_assignments=[
                    IpAssignment(
                        network_id=nets[n].id,
                        ip=ip,
                        ip_int=ip_int,
                        observed_ip="10.10.200.1" if n == 0 and i % 20 == 7 else ip,
                    )
                ],
            )
            device.interfaces.append(nic)
            # 約六成在線、兩成離線、兩成從未掃到
            state = rng.choices(["online", "offline", None], [6, 2, 2])[0]
            if state:
                presence.append((nic, state, ip))
    db.flush()
    db.add_all(
        InterfacePresence(interface_id=nic.id, state=state, last_ip=ip, last_seen_at=NOW)
        for nic, state, ip in presence
    )
    db.add_all(
        DiscoveredHost(
            mac=f"20:00:00:00:{i >> 8:02X}:{i & 255:02X}",
            last_ip=f"10.10.250.{i % 250 + 1}",
            first_seen_at=NOW,
            last_seen_at=NOW,
        )
        for i in range(device_count // 20)
    )
    db.add_all(
        Renewal(
            name=f"基準到期 {i}",
            kind="domain",
            device_id=devices[i].id,
            due_date=date(2026, 12, 10) + timedelta(days=i % 40),
            reminder_days=[30],
        )
        for i in range(device_count // 20)
    )
    _seed_services(db, [d for d in devices if d.status == "active"], service_count)
    _seed_operations(db, device_count)


# 首頁維運與活動的來源：掃描紀錄、每兩小時一筆的通知（大型快照才會超過 168 小時的統計範圍），以及每個站台兩版設定。
# 內容固定，不動用共用的隨機序列，前面各表的資料才不會跟著改變
def _seed_operations(db: Session, count: int) -> None:
    db.add_all(
        ScanRun(
            started_at=NOW - timedelta(minutes=30 * i),
            duration_ms=3000,
            trigger="schedule",
            found_count=count,
        )
        for i in range(count)
    )
    for i in range(count):
        created_at = NOW - timedelta(hours=2 * i)
        db.add(
            NotificationLog(
                event_type="new_device",
                title=f"基準通知 {i}",
                body="發現未登記的設備",
                created_at=created_at,
                next_attempt_at=created_at,
                status="failed" if i % 5 == 0 else "sent",
            )
        )
    db.flush()
    for site_id in db.scalars(select(NginxSite.id).order_by(NginxSite.id)).all():
        for version in range(2):
            content = f"# 站台 {site_id} 第 {version} 版\n" + "proxy_set_header Host $host;\n" * 60
            db.add(
                ConfigSnapshot(
                    owner_type="nginx_site",
                    owner_id=site_id,
                    content=content,
                    content_sha256=hashlib.sha256(content.encode()).hexdigest(),
                    created_at=NOW - timedelta(minutes=site_id, days=1 - version),
                )
            )


# 服務的關聯每 20 筆一輪：四種入口方式輪替，另含共用網路、服務關聯與待確認紀錄。
def _seed_services(db: Session, hosts: list[Device], count: int) -> None:
    services = [
        Service(
            name=f"基準服務 {j:04d}",
            # 相鄰兩筆同主機，才能共用網路
            host_device_id=hosts[(j // 2) % len(hosts)].id,
            notes=f"第 {j} 個基準服務的備註",
            ports=[
                ServicePort(
                    host_port=10000 + j, container_port=80, transport="tcp", app_protocol="http"
                ),
                ServicePort(container_port=9000, transport="tcp"),
            ],
        )
        for j in range(count)
    ]
    db.add_all(services)
    tunnel = Tunnel(name="基準 Tunnel", connectors=[TunnelConnector(device_id=hosts[0].id)])
    db.add(tunnel)
    db.flush()
    kind = db.scalar(select(DependencyKind).where(DependencyKind.code == "database"))
    for j, service in enumerate(services):
        if j % 10 == 1:
            service.network = ServiceNetwork(mode="service", target_service_id=services[j - 1].id)
        if j % 5 == 4:
            db.add(
                ServiceDependency(
                    source_service_id=service.id,
                    target_service_id=services[j - 2].id,
                    target_port_id=services[j - 2].ports[0].id,
                    kind_id=kind.id,
                )
            )
        if j % 20 == 6:
            db.add(
                AccessReview(
                    source="service",
                    source_id=service.id,
                    reason="missing_url",
                    original='{"name": "舊入口"}',
                    service_id=service.id,
                )
            )
        method = ("direct", "nginx", "tunnel", "tunnel_nginx")[j % 4]
        host = f"svc-{j:04d}.example.com"
        route = AccessRoute(scope="internal" if j % 4 < 2 else "external", method=method)
        if method in ("tunnel", "tunnel_nginx"):
            route.tunnel = tunnel
            route.internal_address = f"http://127.0.0.1:{10000 + j}"
        if method in ("nginx", "tunnel_nginx"):
            route.nginx_site = NginxSite(
                host_device_id=service.host_device_id,
                server_name=host,
                locations=[
                    NginxLocation(
                        path="/",
                        service_id=service.id,
                        service_port_id=service.ports[0].id,
                        # 部分規則寫著主機沒有配置的 IP，讓位址核對有差異可比對
                        upstream=f"http://10.99.0.1:{10000 + j}" if j % 20 == 1 else None,
                    )
                ],
            )
        else:
            route.service_id = service.id
            route.service_port_id = service.ports[0].id
        db.add(AccessEndpoint(scheme="https", host=host, port=443, path="/", routes=[route]))


# 在既有應用外加上每個請求的 SQL 數（回應標頭），供瀏覽器端量測；計數含登入驗證的查詢。
# 首頁會同時送出多個請求，因此以 ContextVar 分開計數，不能只看引擎總數的差。
def add_sql_counter(app: FastAPI) -> None:
    @event.listens_for(app.state.engine, "before_cursor_execute")
    def _count(*_args) -> None:
        counter = _sql_count.get()
        if counter is not None:
            counter[0] += 1

    app.add_middleware(_SqlCountMiddleware)


# 純 ASGI 中介層：只加一個標頭，不像 BaseHTTPMiddleware 會另開工作轉送內容而影響量測時間
class _SqlCountMiddleware:
    # Starlette 以 app 參數傳入下一層
    def __init__(self, app) -> None:
        self.app = app

    # 在送出回應標頭時寫入當下的計數；標頭之後才執行的 SQL 不計入，目前的路由都在回應前查完
    async def __call__(self, scope, receive, send) -> None:
        with count_sql() as counter:

            async def send_with_count(message) -> None:
                if message["type"] == "http.response.start":
                    header = (SQL_COUNT_HEADER.lower().encode(), str(counter[0]).encode())
                    message["headers"] = [*message["headers"], header]
                await send(message)

            await self.app(scope, receive, send_with_count)


# 在區塊內收集 SQL 數；計數器是可變 list，路由在執行緒池中執行時仍共用同一個物件
@contextmanager
def count_sql() -> Iterator[list[int]]:
    counter = [0]
    token = _sql_count.set(counter)
    try:
        yield counter
    finally:
        _sql_count.reset(token)


# 供 uvicorn --factory 使用；資料庫位置與靜態目錄由環境變數指定，時間固定為快照的「現在」。
def create_bench_app() -> FastAPI:
    app = create_app(Settings(scheduler_enabled=False), FakeClock(NOW))
    add_sql_counter(app)
    return app


# 兩種規模的筆數核對，寫在報告中讓讀者確認量到的資料
def snapshot_counts(db: Session) -> dict[str, int]:
    return {
        "devices": db.scalar(select(func.count()).select_from(Device)),
        "interfaces": db.scalar(select(func.count()).select_from(Interface)),
        "services": db.scalar(select(func.count()).select_from(Service)),
        "endpoints": db.scalar(select(func.count()).select_from(AccessEndpoint)),
    }


# python -m tests.query_costs <資料庫路徑> <設備數> <服務數>：建立快照並印出內容雜湊
if __name__ == "__main__":
    print(build_snapshot(Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])))
