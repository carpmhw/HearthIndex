from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.clock import FakeClock
from app.config import Settings
from app.main import create_app


# 每個測試使用獨立的暫存 SQLite 檔與靜態目錄，啟動時跑完整遷移，避免測試間互相污染。
@pytest.fixture
def app_settings(tmp_path: Path) -> Settings:
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<!doctype html><title>HearthIndex</title>")
    return Settings(
        database_path=tmp_path / "test.db",
        static_dir=static_dir,
        scheduler_enabled=False,
        oui_path=tmp_path / "oui.tsv",
        telegram_bot_token=None,
        telegram_chat_id=None,
    )


# 測試預設時間：2026-12-04 10:00（台北時間），各測試可再前進。
@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(datetime(2026, 12, 4, 2, 0, tzinfo=UTC))


# 未登入的用戶端；進入 with 區塊會觸發 lifespan（執行遷移）。
@pytest.fixture
def anon_client(app_settings: Settings, clock: FakeClock) -> Iterator[TestClient]:
    with TestClient(create_app(app_settings, clock)) as client:
        yield client


ADMIN = {"username": "admin", "password": "correct horse battery"}


# 已完成首次設定並登入的用戶端，業務 API 測試多半從這裡開始。
@pytest.fixture
def client(anon_client: TestClient) -> TestClient:
    response = anon_client.post("/api/auth/setup", json=ADMIN)
    assert response.status_code == 201
    return anon_client
