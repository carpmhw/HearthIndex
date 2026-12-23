"""清單查詢成本：以固定快照核對 SQL 數不隨筆數成長。只驗證可重現的次數與大小，不驗證時間。"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.clock import FakeClock
from app.config import Settings
from app.main import create_app
from app.models import AccessRoute, NginxLocation
from tests.conftest import ADMIN
from tests.query_costs import (
    NOW,
    SQL_COUNT_HEADER,
    add_sql_counter,
    build_snapshot,
    snapshot_counts,
)


# 以指定筆數的獨立快照啟動應用並登入
@contextmanager
def _bench_client(tmp_path: Path, devices: int, services: int) -> Iterator[TestClient]:
    path = tmp_path / f"bench-{devices}-{services}.db"
    build_snapshot(path, devices, services)
    app = create_app(
        Settings(database_path=path, static_dir=tmp_path, scheduler_enabled=False),
        FakeClock(NOW),
    )
    add_sql_counter(app)
    with TestClient(app) as client:
        assert client.post("/api/auth/setup", json=ADMIN).status_code == 201
        yield client


# 讀取一個端點，回傳（筆數, SQL 數）
def _cost(client: TestClient, path: str) -> tuple[int, int]:
    response = client.get(path)
    assert response.status_code == 200, response.text
    return len(response.json()), int(response.headers[SQL_COUNT_HEADER])


def test_snapshot_is_reproducible(tmp_path):
    first = build_snapshot(tmp_path / "a.db", 20, 40)
    second = build_snapshot(tmp_path / "b.db", 20, 40)
    assert first == second
    assert first != build_snapshot(tmp_path / "c.db", 21, 40)
    with _bench_client(tmp_path, 20, 40) as client, client.app.state.session_factory() as db:
        assert snapshot_counts(db) == {
            "devices": 20,
            "interfaces": 40,
            "services": 40,
            "endpoints": 40,
        }


# 含篩選後的子集：完整清單的主機可能已被其他查詢順帶載入，會遮住缺少的預載
@pytest.mark.parametrize("path", ["/api/devices", "/api/services", "/api/services?via=direct"])
def test_list_sql_does_not_grow_with_rows(tmp_path, path):
    with _bench_client(tmp_path, 20, 40) as client:
        small_rows, small_sql = _cost(client, path)
    with _bench_client(tmp_path, 100, 200) as client:
        large_rows, large_sql = _cost(client, path)
    assert large_rows == small_rows * 5
    assert large_sql - small_sql <= 2, f"{path}: {small_sql} → {large_sql}"


# 設備詳細頁的服務區塊與清單共用整批載入：同樣的設備、掛更多服務時 SQL 不成長
def test_overview_sql_does_not_grow_with_services(tmp_path):
    costs = []
    for services in (40, 200):
        with _bench_client(tmp_path, 20, services) as client:
            response = client.get("/api/devices/1/overview")
            costs.append(
                (len(response.json()["services"]), int(response.headers[SQL_COUNT_HEADER]))
            )
    (few, few_sql), (many, many_sql) = costs
    assert many >= few * 3
    assert many_sql - few_sql <= 2, f"{few} 個服務 {few_sql} → {many} 個服務 {many_sql}"


# 首頁只需要兩個數字；大型資料下設備資料量至少減少八成，SQL 不隨設備數增加
def test_home_summary_replaces_full_list(tmp_path):
    with _bench_client(tmp_path, 20, 40) as client:
        small_sql = int(client.get("/api/home/devices").headers[SQL_COUNT_HEADER])
    with _bench_client(tmp_path, 500, 0) as client:
        summary = client.get("/api/home/devices")
        listed = client.get("/api/devices")
    devices = listed.json()
    assert summary.json() == {
        "total": len(devices),
        "online": sum(d["online_status"] == "online" for d in devices),
    }
    assert len(summary.content) <= len(listed.content) * 0.2
    assert int(summary.headers[SQL_COUNT_HEADER]) == small_sql


# 位址核對在首頁每次載入都會執行：主機與差異變多時 SQL 不成長。
# 快照的內部位址都是回環位址，不會產生差異，因此另外改成主機沒有配置的 IP
def test_address_review_sql_does_not_grow_with_hosts(tmp_path):
    costs = []
    for devices, services in ((20, 40), (100, 200)):
        with _bench_client(tmp_path, devices, services) as client:
            with client.app.state.session_factory() as db:
                stale = "http://10.99.0.1:80"
                db.execute(
                    update(AccessRoute)
                    .where(AccessRoute.internal_address.is_not(None))
                    .values(internal_address=stale)
                )
                db.execute(update(NginxLocation).values(upstream=stale))
                db.commit()
            response = client.get("/api/home/address-reviews")
            costs.append((response.json()["count"], int(response.headers[SQL_COUNT_HEADER])))
    (few, few_sql), (many, many_sql) = costs
    assert few > 0 and many == few * 5
    assert many_sql - few_sql <= 2, f"{few} 筆差異 {few_sql} → {many} 筆 {many_sql}"


# 批次載入後，清單中每筆服務的關聯都要歸到正確的服務：與逐筆讀取單一服務的結果完全相同
def test_batched_services_match_single_reads(tmp_path):
    with _bench_client(tmp_path, 20, 40) as client:
        listed = client.get("/api/services").json()
        assert listed == [client.get(f"/api/services/{s['id']}").json() for s in listed]
        # 快照確實涵蓋各種關聯，避免只比對到空清單
        for field in ("network_users", "published_ports", "uses", "used_by", "reverse_proxies"):
            assert any(s[field] for s in listed), field
        assert any(s["pending_reviews"] for s in listed)


# 影響推演整批讀取關聯；設備與服務增加時只會多走訪，不會多查詢。
def test_impact_query_count_is_constant(tmp_path):
    def cost(devices: int, services: int) -> tuple[int, int]:
        with _bench_client(tmp_path, devices, services) as client:
            hosts = [s["host"]["id"] for s in client.get("/api/services").json()]
            response = client.get(f"/api/impact/device/{max(hosts, key=hosts.count)}")
            assert response.status_code == 200, response.text
            return len(response.json()["items"]), int(response.headers[SQL_COUNT_HEADER])

    (few, small), (many, large) = cost(10, 20), cost(40, 160)
    assert many > few > 0
    assert large == small
