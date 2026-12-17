import json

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
        command.upgrade(config, "0011")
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
        command.upgrade(config, "0012")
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


# 第 4 期升級前的舊資料：Tunnel 公開網址與服務手填的對外方式
def _prepare_legacy_access(conn):
    for device_id, name in [(1, "NAS-1"), (2, "VM-1")]:
        conn.execute(
            _INSERT_DEVICE,
            {"id": device_id, "name": name, "type": "NAS", "supply": "unknown", "source": None},
        )
    conn.execute(
        text(
            "INSERT INTO services (id, name, host_device_id, deploy_method, exposure, direct_public_url) VALUES "
            "(1, 'Homepage', 2, 'docker', 'tunnel', NULL), "
            "(2, 'Kuma', 2, 'docker', 'direct_port', 'https://Status.Example.com:443'), "
            "(3, '舊直連', 2, 'docker', 'direct_port', NULL), "
            "(4, '壞網址', 2, 'docker', 'direct_port', 'https://user:pw@x.example.com/?a=1'), "
            "(5, '孤立', 2, 'docker', 'tunnel', NULL), "
            "(6, '不對外', 2, 'docker', 'none', NULL), "
            "(7, 'API', 2, 'docker', 'tunnel', NULL)"
        )
    )
    conn.execute(
        text(
            "INSERT INTO nginx_sites (id, host_device_id, server_name, listen_port, ssl_source) "
            "VALUES (1, 1, 'home.example.com', 80, 'none')"
        )
    )
    conn.execute(
        text(
            "INSERT INTO nginx_locations (site_id, path, service_id) VALUES (1, '/', 1), (1, '/api/', 7)"
        )
    )
    conn.execute(
        text("INSERT INTO tunnels (id, name, config_method) VALUES (1, 'home', 'dashboard')")
    )
    conn.execute(
        text(
            "INSERT INTO tunnel_connectors (tunnel_id, device_id, install_method) VALUES (1, 1, 'docker')"
        )
    )
    conn.execute(
        text(
            "INSERT INTO tunnel_hostnames (id, tunnel_id, hostname, service_id, nginx_site_id, "
            "internal_address, access_protected, notes) VALUES "
            "(11, 1, 'home.example.com', NULL, 1, 'http://192.168.50.10:80', 1, '主頁'), "
            "(12, 1, 'status.example.com', 2, NULL, 'http://localhost:3001', 0, NULL), "
            "(13, 1, 'conflict.example.com', 7, 1, 'http://192.168.50.10:80', 0, NULL), "
            "(14, 1, '*.wild.example.com', NULL, NULL, 'http://localhost:8080', 0, NULL)"
        )
    )
    conn.execute(
        text(
            "INSERT INTO config_snapshots (owner_type, owner_id, content, content_sha256, created_at) VALUES "
            "('tunnel', 1, 'tunnel: home', 'x', '2026-01-01 00:00:00'), "
            "('nginx_site', 1, 'server {}', 'y', '2026-01-01 00:00:00')"
        )
    )


def test_upgrade_converts_legacy_access_to_endpoints_and_reviews(tmp_path):
    engine = make_engine(tmp_path / "old.db")
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0012")
        _prepare_legacy_access(conn)
        command.upgrade(config, "head")
        endpoints = conn.execute(
            text("SELECT id, scheme, host, port, path FROM access_endpoints ORDER BY host")
        ).all()
        routes = conn.execute(
            text(
                "SELECT e.host, r.scope, r.method, r.dns_provider, r.cf_proxy, r.access_protected, "
                "r.internal_address, r.service_id, r.nginx_site_id, r.tunnel_id, r.notes "
                "FROM access_routes r JOIN access_endpoints e ON e.id = r.endpoint_id "
                "ORDER BY e.host, r.method"
            )
        ).all()
        reviews = conn.execute(
            text(
                "SELECT source, source_id, reason, service_id, tunnel_id, nginx_site_id, original "
                "FROM access_reviews ORDER BY source, source_id"
            )
        ).all()
        tables = set(
            conn.execute(text("SELECT name FROM sqlite_master WHERE type = 'table'")).scalars()
        )
        service_columns = {row[1] for row in conn.execute(text("PRAGMA table_info(services)"))}
        snapshots = conn.execute(text("SELECT COUNT(*) FROM config_snapshots")).scalar()
        connectors = conn.execute(text("SELECT COUNT(*) FROM tunnel_connectors")).scalar()
        locations = conn.execute(text("SELECT COUNT(*) FROM nginx_locations")).scalar()
        fk_violations = conn.execute(text("PRAGMA foreign_key_check")).all()
        # 待確認紀錄仍保護參照的服務
        blocked = False
        try:
            with conn.begin_nested():
                conn.execute(text("DELETE FROM services WHERE id = 3"))
        except IntegrityError:
            blocked = True
    engine.dispose()

    # 等價的 Kuma 直連網址與 status Tunnel 網址合併為一個入口；萬用字元網址不建立入口
    assert [(e.scheme, e.host, e.port, e.path) for e in endpoints] == [
        ("https", "home.example.com", 443, "/"),
        ("https", "status.example.com", 443, "/"),
    ]
    assert routes == [
        (
            "home.example.com",
            "external",
            "tunnel_nginx",
            "unknown",
            None,
            1,
            "http://192.168.50.10:80",
            None,
            1,
            1,
            "主頁",
        ),
        ("status.example.com", "external", "direct", "unknown", None, 0, None, 2, None, None, None),
        (
            "status.example.com",
            "external",
            "tunnel",
            "unknown",
            None,
            0,
            "http://localhost:3001",
            2,
            None,
            1,
            None,
        ),
    ]
    by_source = {(r.source, r.source_id): r for r in reviews}
    # 手選 API 與站台根路徑（Homepage）衝突：保留原關聯，不建立路徑
    conflict = by_source[("tunnel_hostname", 13)]
    assert (conflict.reason, conflict.service_id, conflict.tunnel_id, conflict.nginx_site_id) == (
        "conflict",
        7,
        1,
        1,
    )
    assert json.loads(conflict.original)["hostname"] == "conflict.example.com"
    assert by_source[("tunnel_hostname", 14)].reason == "unparsable"
    assert by_source[("service", 3)][2:4] == ("missing_url", 3)
    unparsable = by_source[("service", 4)]
    assert (unparsable.reason, unparsable.service_id) == ("unparsable", 4)
    assert (
        json.loads(unparsable.original)["direct_public_url"] == "https://user:pw@x.example.com/?a=1"
    )
    assert by_source[("service", 5)][2:4] == ("missing_url", 5)
    # Homepage 由站台根路徑推得、API 已有衝突紀錄、不對外的服務不需核對
    assert set(by_source) == {
        ("tunnel_hostname", 13),
        ("tunnel_hostname", 14),
        ("service", 3),
        ("service", 4),
        ("service", 5),
    }
    assert "tunnel_hostnames" not in tables
    assert not {"exposure", "direct_public_url"} & service_columns
    assert (snapshots, connectors, locations) == (2, 1, 2)
    assert fk_violations == []
    assert blocked


def test_downgrade_restores_legacy_access_where_representable(tmp_path):
    engine = make_engine(tmp_path / "old.db")
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0012")
        _prepare_legacy_access(conn)
        command.upgrade(config, "0013")
        command.downgrade(config, "0012")
        hostnames = dict(
            conn.execute(text("SELECT hostname, service_id FROM tunnel_hostnames")).all()
        )
        services = {
            row.id: (row.exposure, row.direct_public_url)
            for row in conn.execute(text("SELECT id, exposure, direct_public_url FROM services"))
        }
        fk_violations = conn.execute(text("PRAGMA foreign_key_check")).all()
    engine.dispose()
    # 外網 https 根網址的 Tunnel 路徑與待確認紀錄中的原主機名稱都放回
    assert hostnames == {
        "home.example.com": None,
        "status.example.com": 2,
        "conflict.example.com": 7,
        "*.wild.example.com": None,
    }
    assert services[2] == ("direct_port", "https://status.example.com/")
    assert services[7][0] == "tunnel"
    assert fk_violations == []


def test_upgrade_adds_empty_address_holds_without_touching_addresses(tmp_path):
    engine = make_engine(tmp_path / "old.db")
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0013")
        conn.execute(
            _INSERT_DEVICE,
            {"id": 1, "name": "NAS-1", "type": "NAS", "supply": "unknown", "source": None},
        )
        conn.execute(
            text(
                "INSERT INTO nginx_sites (id, host_device_id, server_name, listen_port, ssl_source) "
                "VALUES (1, 1, 'a.example.com', 80, 'none')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO nginx_locations (site_id, path, upstream) VALUES (1, '/', 'http://192.168.50.9:80')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO access_endpoints (id, scheme, host, port, path) VALUES (1, 'http', '192.168.50.9', 80, '/')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO access_routes (endpoint_id, scope, method, access_protected, internal_address) "
                "VALUES (1, 'internal', 'direct', 0, 'http://192.168.50.9:80')"
            )
        )
        command.upgrade(config, "head")
        routes = conn.execute(
            text("SELECT internal_address, address_holds FROM access_routes")
        ).all()
        locations = conn.execute(text("SELECT upstream, address_holds FROM nginx_locations")).all()
        endpoints = conn.execute(text("SELECT host FROM access_endpoints")).scalars().all()
    engine.dispose()
    assert routes == [("http://192.168.50.9:80", None)]
    assert locations == [("http://192.168.50.9:80", None)]
    assert endpoints == ["192.168.50.9"]


# 升級到 0014、布置單一 Port 的舊服務與指向它的網址，回傳升級後的服務埠、網址與欄位
def test_upgrade_moves_single_port_to_service_ports(tmp_path):
    engine = make_engine(tmp_path / "old.db")
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0014")
        conn.execute(
            _INSERT_DEVICE,
            {"id": 1, "name": "VM-1", "type": "虛擬機", "supply": "unknown", "source": None},
        )
        conn.execute(
            text(
                "INSERT INTO services (id, name, host_device_id, port, deploy_method) VALUES "
                "(1, 'Gitea', 1, 3000, 'docker'), (2, 'Backup', 1, NULL, 'system')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO access_endpoints (id, scheme, host, port, path) VALUES (1, 'http', '192.168.50.9', 3000, '/')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO access_routes (endpoint_id, scope, method, access_protected, service_id) "
                "VALUES (1, 'internal', 'direct', 0, 1)"
            )
        )
        command.upgrade(config, "head")
        ports = conn.execute(
            text(
                "SELECT service_id, purpose, host_port, container_port, transport, app_protocol, notes "
                "FROM service_ports ORDER BY id"
            )
        ).all()
        service_columns = [row[1] for row in conn.execute(text("PRAGMA table_info(services)"))]
        endpoints = conn.execute(
            text("SELECT scheme, host, port, path FROM access_endpoints")
        ).all()
        routes = conn.execute(text("SELECT service_id, service_port_id FROM access_routes")).all()
        fk_violations = conn.execute(text("PRAGMA foreign_key_check")).all()
    engine.dispose()
    # 只轉成一筆原主機埠，不猜容器埠、用途或協定；沒有 Port 的服務沒有埠
    assert ports == [(1, None, 3000, None, "unspecified", "unspecified", None)]
    assert "port" not in service_columns
    # 網址照原值保留，既有路徑不會被自動指定目標埠
    assert endpoints == [("http", "192.168.50.9", 3000, "/")]
    assert routes == [(1, None)]
    assert fk_violations == []


def test_downgrade_keeps_first_host_port(tmp_path):
    engine = make_engine(tmp_path / "old.db")
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "head")
        conn.execute(
            _INSERT_DEVICE,
            {"id": 1, "name": "VM-1", "type": "虛擬機", "supply": "unknown", "source": None},
        )
        conn.execute(
            text(
                "INSERT INTO services (id, name, host_device_id, deploy_method) VALUES "
                "(1, 'AdGuard', 1, 'docker'), (2, '純容器', 1, 'docker'), (3, '無埠', 1, 'docker')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO service_ports (service_id, host_port, container_port, transport, app_protocol) VALUES "
                "(1, 3300, 3000, 'tcp', 'http'), (1, 53, NULL, 'udp', 'dns'), (2, NULL, 8080, 'tcp', 'http')"
            )
        )
        command.downgrade(config, "0014")
        ports = dict(conn.execute(text("SELECT id, port FROM services")).all())
    engine.dispose()
    # 降版只能保留第一個主機埠，其餘映射遺失（UPGRADING.md 說明不可無損降版）
    assert ports == {1: 3300, 2: None, 3: None}


def test_upgrade_adds_unspecified_network_mode_and_keeps_ports(tmp_path):
    engine = make_engine(tmp_path / "old.db")
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0015")
        conn.execute(
            _INSERT_DEVICE,
            {"id": 1, "name": "VM-1", "type": "虛擬機", "supply": "unknown", "source": None},
        )
        conn.execute(
            text(
                "INSERT INTO services (id, name, host_device_id, deploy_method) VALUES "
                "(1, 'Gluetun', 1, 'docker'), (2, 'Backup', 1, 'system')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO service_ports (id, service_id, host_port, container_port, transport, app_protocol) "
                "VALUES (5, 1, 8080, 8080, 'tcp', 'http')"
            )
        )
        command.upgrade(config, "head")
        services = conn.execute(text("SELECT id FROM services ORDER BY id")).scalars().all()
        networks = conn.execute(text("SELECT * FROM service_networks")).all()
        ports = conn.execute(
            text("SELECT id, service_id, host_port, container_port FROM service_ports")
        ).all()
        fk_violations = conn.execute(text("PRAGMA foreign_key_check")).all()
    engine.dispose()
    # 舊服務的網路模式維持未指定，不推定為 Bridge；映射與服務 id 不變
    assert services == [1, 2]
    assert networks == []
    assert ports == [(5, 1, 8080, 8080)]
    assert fk_violations == []


BUILTIN_DEPENDENCY_KINDS = [
    ("proxy", "代理轉發", "forward"),
    ("shared_network", "共用網路", "none"),
    ("gateway", "網路閘道", "both"),
    ("api", "API 呼叫", "both"),
    ("auth", "身分驗證", "both"),
    ("database", "資料庫", "both"),
    ("cache", "快取", "both"),
    ("data_query", "資料查詢", "reverse"),
    ("message_queue", "訊息佇列", "forward"),
    ("metrics_scrape", "監控採集", "reverse"),
    ("health_check", "健康檢查", "both"),
    ("notification", "通知發送", "forward"),
    ("data_write", "資料寫入", "forward"),
    ("other", "其他", "none"),
]


def test_fresh_database_seeds_dependency_kinds(anon_client):
    with anon_client.app.state.engine.connect() as conn:
        kinds = conn.execute(
            text("SELECT code, name, default_flow FROM dependency_kinds ORDER BY sort_order")
        ).all()
    assert [tuple(k) for k in kinds] == BUILTIN_DEPENDENCY_KINDS


def test_upgrade_adds_dependency_tables_without_generating_relations(tmp_path):
    engine = make_engine(tmp_path / "old.db")
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0016")
        conn.execute(
            _INSERT_DEVICE,
            {"id": 1, "name": "VM-1", "type": "虛擬機", "supply": "unknown", "source": None},
        )
        conn.execute(
            text(
                "INSERT INTO services (id, name, host_device_id, deploy_method, notes) VALUES "
                "(1, 'gluetun', 1, 'docker', NULL), (2, 'qBittorrent', 1, 'docker', '依賴 gluetun')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO service_networks (service_id, mode, target_service_id) VALUES (2, 'service', 1)"
            )
        )
        command.upgrade(config, "head")
        kinds = conn.execute(text("SELECT code FROM dependency_kinds ORDER BY sort_order")).all()
        relations = conn.execute(text("SELECT * FROM service_dependencies")).all()
        networks = conn.execute(
            text("SELECT service_id, target_service_id FROM service_networks")
        ).all()
        fk_violations = conn.execute(text("PRAGMA foreign_key_check")).all()
    engine.dispose()
    assert [k[0] for k in kinds] == [code for code, _, _ in BUILTIN_DEPENDENCY_KINDS]
    # 不從備註或網路設定生成手填關聯；既有共用網路照舊
    assert relations == []
    assert networks == [(2, 1)]
    assert fk_violations == []


def _upgrade_from_0017(tmp_path, prepare):
    """建立 0017 的舊庫、以 prepare 寫入舊資料後升到最新版，回傳升級後的類型、關聯與外鍵檢查。"""
    engine = make_engine(tmp_path / "old.db")
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0017")
        prepare(conn)
        command.upgrade(config, "head")
        kinds = conn.execute(
            text(
                "SELECT id, code, name, default_flow, sort_order FROM dependency_kinds "
                "ORDER BY sort_order, id"
            )
        ).all()
        relations = conn.execute(
            text(
                "SELECT id, source_service_id, target_service_id, kind_id, target_port_id, path, "
                "flow_override FROM service_dependencies ORDER BY id"
            )
        ).all()
        fk_violations = conn.execute(text("PRAGMA foreign_key_check")).all()
    engine.dispose()
    return kinds, relations, fk_violations


def test_upgrade_empty_database_adds_flows_and_data_write(tmp_path):
    kinds, relations, fk_violations = _upgrade_from_0017(tmp_path, lambda conn: None)
    assert [(code, name, flow) for _, code, name, flow, _ in kinds] == BUILTIN_DEPENDENCY_KINDS
    assert relations == []
    assert fk_violations == []


def test_downgrade_drops_data_write_and_its_relations(tmp_path):
    engine = make_engine(tmp_path / "old.db")
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "head")
        conn.execute(
            _INSERT_DEVICE,
            {"id": 1, "name": "VM-1", "type": "虛擬機", "supply": "unknown", "source": None},
        )
        conn.execute(
            text(
                "INSERT INTO services (id, name, host_device_id, deploy_method) VALUES "
                "(1, 'Alloy', 1, 'docker'), (2, 'Prometheus', 1, 'docker')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO service_dependencies (source_service_id, target_service_id, kind_id, "
                "flow_override) SELECT 1, 2, id, 'both' FROM dependency_kinds "
                "WHERE code IN ('data_write', 'api')"
            )
        )
        command.downgrade(config, "0017")
        codes = conn.execute(text("SELECT code FROM dependency_kinds")).scalars().all()
        kept = conn.execute(text("SELECT COUNT(*) FROM service_dependencies")).scalar()
        fk_violations = conn.execute(text("PRAGMA foreign_key_check")).all()
    engine.dispose()
    assert "data_write" not in codes
    assert kept == 1
    assert fk_violations == []


def test_upgrade_sets_flows_by_code_and_keeps_relations_inheriting(tmp_path):
    def prepare(conn):
        conn.execute(
            _INSERT_DEVICE,
            {"id": 1, "name": "VM-1", "type": "虛擬機", "supply": "unknown", "source": None},
        )
        conn.execute(
            text(
                "INSERT INTO services (id, name, host_device_id, deploy_method) VALUES "
                "(1, 'Alloy', 1, 'docker'), (2, 'Exporter', 1, 'docker'), (3, 'Prometheus', 1, 'docker')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO service_ports (id, service_id, host_port, container_port, transport, app_protocol) "
                "VALUES (7, 2, 9100, NULL, 'tcp', 'http')"
            )
        )
        # 內建類型被改名、使用者自建了同名「資料寫入」與「監控採集」以外的自訂類型
        conn.execute(
            text("UPDATE dependency_kinds SET name = '指標採集' WHERE code = 'metrics_scrape'")
        )
        conn.execute(
            text(
                "INSERT INTO dependency_kinds (id, code, name, sort_order) VALUES "
                "(50, NULL, '資料寫入', 13), (51, NULL, '資料寫入（內建）', 14), (52, NULL, '監控採集', 15)"
            )
        )
        scrape = conn.execute(
            text("SELECT id FROM dependency_kinds WHERE code = 'metrics_scrape'")
        ).scalar()
        conn.execute(
            text(
                "INSERT INTO service_dependencies "
                "(id, source_service_id, target_service_id, kind_id, target_port_id, path) VALUES "
                "(1, 1, 2, :scrape, 7, '/metrics'), (2, 1, 3, 50, NULL, NULL)"
            ),
            {"scrape": scrape},
        )

    kinds, relations, fk_violations = _upgrade_from_0017(tmp_path, prepare)
    by_name = {name: (kind_id, code, flow) for kind_id, code, name, flow, _ in kinds}
    # 預設依穩定代碼決定，改名不影響；自訂類型（含同名者）一律無方向，保留原 id 與名稱
    assert by_name["指標採集"][1:] == ("metrics_scrape", "reverse")
    assert by_name["資料寫入"] == (50, None, "none")
    assert by_name["資料寫入（內建）"] == (51, None, "none")
    assert by_name["監控採集"] == (52, None, "none")
    # 新內建類型避開既有名稱、加流水號
    assert by_name["資料寫入（內建）2"][1:] == ("data_write", "forward")
    # 排序：資料寫入插在通知發送與其他之間，自訂類型仍在內建之後
    assert [k[2] for k in kinds][-6:] == [
        "通知發送",
        "資料寫入（內建）2",
        "其他",
        "資料寫入",
        "資料寫入（內建）",
        "監控採集",
    ]
    # 既有關聯一律繼承類型預設，來源、目標、埠與路徑不變
    scrape_id = by_name["指標採集"][0]
    assert relations == [
        (1, 1, 2, scrape_id, 7, "/metrics", None),
        (2, 1, 3, 50, None, None, None),
    ]
    assert fk_violations == []
