from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text

from alembic import command
from app.db import Base, make_engine
from app.migrations import ALEMBIC_DIR


def test_fresh_database_migrates_to_head(anon_client):
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    head = ScriptDirectory.from_config(config).get_current_head()
    with anon_client.app.state.engine.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == head


def test_models_match_migrations(anon_client):
    with anon_client.app.state.engine.connect() as conn:
        context = MigrationContext.configure(conn, opts={"render_as_batch": True})
        assert compare_metadata(context, Base.metadata) == []


def test_foreign_keys_enabled(anon_client):
    with anon_client.app.state.engine.connect() as conn:
        assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1


def test_upgrade_sets_can_host_and_power_supply(tmp_path):
    engine = make_engine(tmp_path / "old.db")
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0006")
        type_ids = dict(conn.execute(text("SELECT name, id FROM device_types")).all())
        conn.execute(
            text(
                "INSERT INTO device_types (category_id, name, is_physical, field_definitions, sort_order) SELECT category_id, '機櫃', 1, '[]', 99 FROM device_types WHERE name = 'NAS'"
            )
        )
        insert = text(
            "INSERT INTO devices (id, name, type_id, power_source_id, status, purchase_date_precision, confidence, attributes, created_at, updated_at) "
            "VALUES (:id, :name, :type_id, :power, 'active', 'unknown', 'unknown', '{}', '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        )
        conn.execute(insert, {"id": 1, "name": "UPS-1", "type_id": type_ids["UPS"], "power": None})
        conn.execute(insert, {"id": 2, "name": "NAS-1", "type_id": type_ids["NAS"], "power": 1})
        command.upgrade(config, "head")
        can_host = dict(conn.execute(text("SELECT name, can_host FROM device_types")).all())
        supply = dict(conn.execute(text("SELECT name, power_supply FROM devices")).all())
        # 有設備參照類型時仍可回復，供電設備關係保留
        command.downgrade(config, "0006")
        kept = conn.execute(text("SELECT power_source_id FROM devices WHERE id = 2")).scalar()
    engine.dispose()
    assert can_host["Proxmox 主機"] == 1
    assert can_host["機櫃"] == 0
    assert can_host["硬碟"] == 0
    assert supply == {"UPS-1": "unknown", "NAS-1": "ups"}
    assert kept == 1


def test_upgrade_sets_default_type_icons(tmp_path):
    engine = make_engine(tmp_path / "old.db")
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0007")
        conn.execute(
            text(
                "INSERT INTO device_types (category_id, name, is_physical, can_host, field_definitions, sort_order) SELECT category_id, '投影機', 1, 0, '[]', 99 FROM device_types WHERE name = 'NAS'"
            )
        )
        command.upgrade(config, "head")
        icons = dict(conn.execute(text("SELECT name, icon FROM device_types")).all())
        device_icon_nullable = [
            row[3] == 0
            for row in conn.execute(text("PRAGMA table_info(devices)"))
            if row[1] == "icon"
        ]
    engine.dispose()
    assert icons["路由器"] == "router"
    assert icons["IoT"] == "smart_home"
    assert icons["行動裝置"] == "phone"
    assert icons["投影機"] == "generic"
    assert len([v for v in icons.values() if v != "generic"]) == 17
    assert device_icon_nullable == [True]
