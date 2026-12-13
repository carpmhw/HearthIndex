"""Nginx 站台的單一 upstream 改為多條 Location 規則。

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-13 05:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_KEPT_COLUMNS = "id, host_device_id, server_name, listen_port, ssl_source, config_path, notes"


# 重建 nginx_sites（SQLite 無法直接移除帶外鍵的欄位）。遷移在外鍵開啟的交易中執行，
# 不能關閉外鍵：RENAME 會把 tunnel_hostnames 的參照改指向暫存表，批次重建的 DROP 也會觸發 RESTRICT。
# 因此先延後外鍵檢查、把資料複製到無約束的備份表，刪表後以原名重建並插回同樣的 id，
# 插回時 SQLite 會撤銷延後的違規計數；最後以 foreign_key_check 確認參照完整後恢復立即檢查。
# 呼叫前不得已有以 CASCADE 參照站台的子表資料（刪表的隱含 DELETE 會連帶刪除）。
def _rebuild_sites(backup_select: str, with_upstream: bool) -> None:
    op.execute("PRAGMA defer_foreign_keys = ON")
    op.execute(f"CREATE TABLE _nginx_sites_backup AS {backup_select}")
    op.drop_table("nginx_sites")
    columns = [
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("host_device_id", sa.Integer(), nullable=False),
        sa.Column("server_name", sa.String(length=255), nullable=False),
    ]
    constraints = [
        sa.ForeignKeyConstraint(
            ["host_device_id"],
            ["devices.id"],
            name=op.f("fk_nginx_sites_host_device_id_devices"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_nginx_sites")),
        sa.UniqueConstraint(
            "host_device_id",
            "server_name",
            "listen_port",
            name=op.f("uq_nginx_sites_host_device_id"),
        ),
    ]
    if with_upstream:
        columns.append(sa.Column("upstream_service_id", sa.Integer(), nullable=True))
        constraints.append(
            sa.ForeignKeyConstraint(
                ["upstream_service_id"],
                ["services.id"],
                name=op.f("fk_nginx_sites_upstream_service_id_services"),
                ondelete="RESTRICT",
            )
        )
    columns += [
        sa.Column("listen_port", sa.Integer(), nullable=False),
        sa.Column("ssl_source", sa.String(length=24), nullable=False),
        sa.Column("config_path", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
    ]
    op.create_table("nginx_sites", *columns, *constraints)
    names = _KEPT_COLUMNS + (", upstream_service_id" if with_upstream else "")
    op.execute(f"INSERT INTO nginx_sites ({names}) SELECT {names} FROM _nginx_sites_backup")
    op.drop_table("_nginx_sites_backup")
    violations = op.get_bind().execute(sa.text("PRAGMA foreign_key_check")).all()
    if violations:
        raise RuntimeError(f"重建 nginx_sites 後外鍵不一致：{violations}")
    # 延後設定會持續到交易提交；同一交易內後續的遷移與寫入仍須立即檢查外鍵
    op.execute("PRAGMA defer_foreign_keys = OFF")


# 有 upstream 服務的站台轉為 `/` 規則並保留服務關聯，位址留空不猜測；沒有 upstream 的站台保持空規則。
# 設定快照以 owner 多型參照站台 id，重建時 id 不變，快照不受影響。
def upgrade() -> None:
    bind = op.get_bind()
    roots = bind.execute(
        sa.text(
            "SELECT id, upstream_service_id FROM nginx_sites WHERE upstream_service_id IS NOT NULL"
        )
    ).all()
    _rebuild_sites(f"SELECT {_KEPT_COLUMNS} FROM nginx_sites", with_upstream=False)
    op.create_table(
        "nginx_locations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("site_id", sa.Integer(), nullable=False),
        sa.Column("path", sa.String(length=255), nullable=False),
        sa.Column("upstream", sa.String(length=255), nullable=True),
        sa.Column("service_id", sa.Integer(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["service_id"],
            ["services.id"],
            name=op.f("fk_nginx_locations_service_id_services"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["site_id"],
            ["nginx_sites.id"],
            name=op.f("fk_nginx_locations_site_id_nginx_sites"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_nginx_locations")),
        sa.UniqueConstraint("site_id", "path", name=op.f("uq_nginx_locations_site_id")),
    )
    for site_id, service_id in roots:
        bind.execute(
            sa.text(
                "INSERT INTO nginx_locations (site_id, path, service_id) VALUES (:site, '/', :service)"
            ),
            {"site": site_id, "service": service_id},
        )


# 降版只能保留 `/` 規則的服務；其他路徑與位址無法以單欄表示而遺失，需要完整回復請還原備份。
def downgrade() -> None:
    backup = (
        f"SELECT {_KEPT_COLUMNS}, (SELECT l.service_id FROM nginx_locations l "
        "WHERE l.site_id = nginx_sites.id AND l.path = '/') AS upstream_service_id FROM nginx_sites"
    )
    op.execute(f"CREATE TABLE _nginx_roots AS {backup}")
    op.drop_table("nginx_locations")
    _rebuild_sites("SELECT * FROM _nginx_roots", with_upstream=True)
    op.drop_table("_nginx_roots")
