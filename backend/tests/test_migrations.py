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
    # 17 個 0002 內建類型＋0009 新增的雲端廠商
    assert len([v for v in icons.values() if v != "generic"]) == 18
    assert device_icon_nullable == [True]


# 升級到 0008、以 prepare(conn) 布置舊資料後升級到 head，回傳類型與設備供電的查詢結果
def _upgrade_from_0008(tmp_path, prepare):
    engine = make_engine(tmp_path / "old.db")
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0008")
        prepare(conn)
        command.upgrade(config, "head")
        types = {
            row.name: row
            for row in conn.execute(
                text(
                    "SELECT t.name, t.is_physical, t.can_host, t.icon, t.field_definitions, c.name AS category "
                    "FROM device_types t JOIN device_categories c ON c.id = t.category_id"
                )
            )
        }
        devices = {
            row.name: (row.power_supply, row.power_source_id)
            for row in conn.execute(text("SELECT name, power_supply, power_source_id FROM devices"))
        }
    engine.dispose()
    return types, devices


_INSERT_DEVICE = text(
    "INSERT INTO devices (id, name, type_id, power_supply, power_source_id, status, purchase_date_precision, confidence, attributes, created_at, updated_at) "
    "SELECT :id, :name, id, :supply, :source, 'active', 'unknown', 'unknown', '{}', '2026-01-01 00:00:00', '2026-01-01 00:00:00' "
    "FROM device_types WHERE name = :type"
)


def test_upgrade_clears_power_of_virtual_devices_and_adds_cloud_provider(tmp_path):
    def prepare(conn):
        conn.execute(
            _INSERT_DEVICE,
            {"id": 1, "name": "UPS-1", "type": "UPS", "supply": "unknown", "source": None},
        )
        conn.execute(
            _INSERT_DEVICE, {"id": 2, "name": "NAS-1", "type": "NAS", "supply": "ups", "source": 1}
        )
        conn.execute(
            _INSERT_DEVICE,
            {"id": 3, "name": "VM-1", "type": "虛擬機", "supply": "ups", "source": 1},
        )
        conn.execute(
            _INSERT_DEVICE,
            {"id": 4, "name": "VPS-1", "type": "VPS", "supply": "mains", "source": None},
        )

    types, devices = _upgrade_from_0008(tmp_path, prepare)
    # 實體設備保留，非實體設備的供電一律清除
    assert devices["NAS-1"] == ("ups", 1)
    assert devices["VM-1"] == ("unknown", None)
    assert devices["VPS-1"] == ("unknown", None)
    provider = types["雲端廠商"]
    assert (provider.category, provider.is_physical, provider.can_host, provider.icon) == (
        "雲端",
        0,
        1,
        "cloud",
    )
    assert provider.field_definitions == "[]"


def test_upgrade_keeps_existing_cloud_provider_type(tmp_path):
    def prepare(conn):
        conn.execute(
            text(
                "INSERT INTO device_types (category_id, name, is_physical, can_host, icon, field_definitions, sort_order) "
                "SELECT category_id, '雲端廠商', 1, 0, 'server', '[]', 50 FROM device_types WHERE name = 'NAS'"
            )
        )

    types, _ = _upgrade_from_0008(tmp_path, prepare)
    provider = types["雲端廠商"]
    assert (provider.category, provider.is_physical, provider.can_host, provider.icon) == (
        "主機",
        1,
        0,
        "server",
    )


def test_unavailable_defaults(tmp_path):
    engine = make_engine(tmp_path / "old.db")
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0009")
        conn.execute(
            _INSERT_DEVICE,
            {"id": 1, "name": "舊 NAS", "type": "NAS", "supply": "unknown", "source": None},
        )
        command.upgrade(config, "head")
        row = conn.execute(text("SELECT * FROM devices WHERE id = 1")).one()
        assert row.purchase_date_unavailable == 0
        assert row.serial_number_reason is None
    engine.dispose()


def test_upgrade_creates_cloud_category_when_missing(tmp_path):
    def prepare(conn):
        # 使用者把「雲端」類別改了名
        conn.execute(text("UPDATE device_categories SET name = '外部主機' WHERE name = '雲端'"))

    types, _ = _upgrade_from_0008(tmp_path, prepare)
    assert types["雲端廠商"].category == "雲端"
    assert types["VPS"].category == "外部主機"
