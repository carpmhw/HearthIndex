from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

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


def test_upgrade_moves_site_upstream_to_root_location(tmp_path):
    engine = make_engine(tmp_path / "old.db")
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0010")
        conn.execute(
            _INSERT_DEVICE,
            {"id": 1, "name": "NAS-1", "type": "NAS", "supply": "unknown", "source": None},
        )
        conn.execute(
            text(
                "INSERT INTO services (id, name, host_device_id, deploy_method, exposure) "
                "VALUES (1, 'Homepage', 1, 'docker', 'tunnel')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO nginx_sites (id, host_device_id, server_name, upstream_service_id, listen_port, ssl_source) "
                "VALUES (1, 1, 'home.example.com', 1, 443, 'letsencrypt'), (2, 1, 'idle.example.com', NULL, 80, 'none')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO config_snapshots (owner_type, owner_id, content, content_sha256, created_at) "
                "VALUES ('nginx_site', 1, 'server {}', 'x', '2026-01-01 00:00:00')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO tunnels (id, name, config_method, host_device_id, install_method) VALUES (1, 'home', 'config_yml', 1, 'docker')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO tunnel_hostnames (id, tunnel_id, hostname, nginx_site_id, internal_address, access_protected) "
                "VALUES (1, 1, 'home.example.com', 1, 'http://192.168.50.10:443', 0)"
            )
        )
        command.upgrade(config, "head")
        locations = conn.execute(
            text("SELECT site_id, path, upstream, service_id FROM nginx_locations ORDER BY id")
        ).all()
        site_columns = [row[1] for row in conn.execute(text("PRAGMA table_info(nginx_sites)"))]
        sites = conn.execute(
            text("SELECT id, server_name, listen_port, ssl_source FROM nginx_sites ORDER BY id")
        ).all()
        snapshots = conn.execute(text("SELECT owner_id, content FROM config_snapshots")).all()
        fk_violations = conn.execute(text("PRAGMA foreign_key_check")).all()
        hostname_fks = {
            row[2]: row[3]
            for row in conn.execute(text("PRAGMA foreign_key_list(tunnel_hostnames)"))
        }
        # 重建後外鍵仍有效：被公開網址經由的站台不能直接刪除
        blocked = False
        try:
            with conn.begin_nested():
                conn.execute(text("DELETE FROM nginx_sites WHERE id = 1"))
        except IntegrityError:
            blocked = True
        # 降版只保留 `/` 規則的服務
        command.downgrade(config, "0010")
        restored = conn.execute(
            text("SELECT id, upstream_service_id FROM nginx_sites ORDER BY id")
        ).all()
        downgraded_violations = conn.execute(text("PRAGMA foreign_key_check")).all()
    engine.dispose()
    # 有 upstream 的站台轉為 `/` 規則保留服務，不猜測位址；沒有 upstream 的站台保持空規則
    assert locations == [(1, "/", None, 1)]
    assert "upstream_service_id" not in site_columns
    assert sites == [
        (1, "home.example.com", 443, "letsencrypt"),
        (2, "idle.example.com", 80, "none"),
    ]
    assert snapshots == [(1, "server {}")]
    assert fk_violations == []
    assert hostname_fks["nginx_sites"] == "nginx_site_id"
    assert blocked
    assert restored == [(1, 1), (2, None)]
    assert downgraded_violations == []


def test_upgrade_moves_tunnel_deployment_to_connectors(tmp_path):
    engine = make_engine(tmp_path / "old.db")
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0011")
        for device_id, name in [(1, "迷你主機-1"), (2, "NAS-1")]:
            conn.execute(
                _INSERT_DEVICE,
                {"id": device_id, "name": name, "type": "NAS", "supply": "unknown", "source": None},
            )
        conn.execute(
            text(
                "INSERT INTO services (id, name, host_device_id, deploy_method, exposure) "
                "VALUES (1, 'Homepage', 2, 'docker', 'tunnel')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO tunnels (id, name, tunnel_uuid, config_method, host_device_id, install_method, "
                "created_on, credentials_location, notes) VALUES "
                "(3, 'home', 'c1744f8b-faa1-48a4-9e5c-02ac921467fa', 'config_yml', 1, 'system', '2026-01-02', "
                "'1Password / 舊憑證位置', '主要通道'), "
                "(4, 'lab', NULL, 'dashboard', 2, 'docker', NULL, NULL, NULL)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO tunnel_hostnames (id, tunnel_id, hostname, service_id, internal_address, access_protected) "
                "VALUES (7, 3, 'home.example.com', 1, 'http://192.168.50.10:80', 1), "
                "(8, 4, 'lab.example.com', NULL, 'http://localhost:8080', 0)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO config_snapshots (owner_type, owner_id, content, content_sha256, created_at) "
                "VALUES ('tunnel', 3, 'tunnel: home', 'x', '2026-01-01 00:00:00')"
            )
        )
        command.upgrade(config, "head")
        connectors = conn.execute(
            text(
                "SELECT tunnel_id, device_id, install_method, config_path, notes "
                "FROM tunnel_connectors ORDER BY tunnel_id"
            )
        ).all()
        tunnel_columns = {row[1] for row in conn.execute(text("PRAGMA table_info(tunnels)"))}
        tunnels = conn.execute(
            text(
                "SELECT id, name, tunnel_uuid, config_method, created_on, notes FROM tunnels ORDER BY id"
            )
        ).all()
        hostnames = conn.execute(
            text(
                "SELECT id, tunnel_id, hostname, service_id, access_protected FROM tunnel_hostnames ORDER BY id"
            )
        ).all()
        snapshots = conn.execute(
            text("SELECT owner_type, owner_id, content FROM config_snapshots")
        ).all()
        fk_violations = conn.execute(text("PRAGMA foreign_key_check")).all()
        dump = "\n".join(conn.connection.driver_connection.iterdump())
        # 外鍵仍有效：仍被 Connector 參照的設備不能直接刪除，刪除通道連帶刪除 Connector
        blocked = False
        try:
            with conn.begin_nested():
                conn.execute(text("DELETE FROM devices WHERE id = 1"))
        except IntegrityError:
            blocked = True
        with conn.begin_nested() as nested:
            conn.execute(text("DELETE FROM tunnels WHERE id = 4"))
            cascaded = conn.execute(
                text("SELECT COUNT(*) FROM tunnel_connectors WHERE tunnel_id = 4")
            ).scalar()
            nested.rollback()
        # 降版還原單一主機（取最早的 Connector），憑證位置無法復原
        command.downgrade(config, "0011")
        restored = conn.execute(
            text(
                "SELECT id, host_device_id, install_method, credentials_location FROM tunnels ORDER BY id"
            )
        ).all()
        restored_hostnames = conn.execute(text("SELECT COUNT(*) FROM tunnel_hostnames")).scalar()
    engine.dispose()
    assert connectors == [(3, 1, "system", None, None), (4, 2, "docker", None, None)]
    assert not {"host_device_id", "install_method", "credentials_location"} & tunnel_columns
    assert tunnels == [
        (3, "home", "c1744f8b-faa1-48a4-9e5c-02ac921467fa", "config_yml", "2026-01-02", "主要通道"),
        (4, "lab", None, "dashboard", None, None),
    ]
    assert hostnames == [(7, 3, "home.example.com", 1, 1), (8, 4, "lab.example.com", None, 0)]
    assert snapshots == [("tunnel", 3, "tunnel: home")]
    assert fk_violations == []
    # 舊的憑證位置直接刪除，不轉存到備註或其他欄位
    assert "舊憑證位置" not in dump
    assert blocked
    assert cascaded == 0
    assert restored == [(3, 1, "system", None), (4, 2, "docker", None)]
    assert restored_hostnames == 2
