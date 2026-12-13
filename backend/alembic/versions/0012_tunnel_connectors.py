"""Tunnel 的執行主機與安裝方式移到多筆 Connector，並移除憑證存放位置。

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-13 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_KEPT_COLUMNS = "id, name, tunnel_uuid, config_method, created_on, notes"
_HOSTNAME_COLUMNS = (
    "id, tunnel_id, hostname, service_id, nginx_site_id, internal_address, access_protected, notes"
)


# 重建 tunnels（SQLite 無法直接移除帶外鍵的欄位）。遷移在外鍵開啟的交易中執行，做法同 0011：
# 延後外鍵檢查、複製到無約束的備份表、刪表後以原名重建並插回同樣的 id。
# 與 0011 不同的是 tunnel_hostnames 以 CASCADE 參照通道，刪表的隱含 DELETE 會連帶刪除公開網址，
# 因此公開網址也先備份，通道插回後再以原 id 插回；最後以 foreign_key_check 確認參照完整。
# 呼叫前不得有其他 CASCADE 參照通道的資料（例如 tunnel_connectors），否則會被一併刪除。
def _rebuild_tunnels(backup_select: str, with_legacy: bool) -> None:
    op.execute("PRAGMA defer_foreign_keys = ON")
    op.execute(f"CREATE TABLE _tunnels_backup AS {backup_select}")
    op.execute("CREATE TABLE _tunnel_hostnames_backup AS SELECT * FROM tunnel_hostnames")
    op.drop_table("tunnels")
    columns = [
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("tunnel_uuid", sa.String(length=36), nullable=True),
        sa.Column("config_method", sa.String(length=16), nullable=False),
    ]
    constraints = [
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tunnels")),
        sa.UniqueConstraint("tunnel_uuid", name=op.f("uq_tunnels_tunnel_uuid")),
    ]
    names = _KEPT_COLUMNS
    if with_legacy:
        columns += [
            sa.Column("host_device_id", sa.Integer(), nullable=False),
            sa.Column("install_method", sa.String(length=16), nullable=False),
        ]
        constraints.append(
            sa.ForeignKeyConstraint(
                ["host_device_id"],
                ["devices.id"],
                name=op.f("fk_tunnels_host_device_id_devices"),
                ondelete="RESTRICT",
            )
        )
        names += ", host_device_id, install_method"
    columns.append(sa.Column("created_on", sa.Date(), nullable=True))
    if with_legacy:
        columns.append(sa.Column("credentials_location", sa.String(length=255), nullable=True))
    columns.append(sa.Column("notes", sa.Text(), nullable=True))
    op.create_table("tunnels", *columns, *constraints)
    op.execute(f"INSERT INTO tunnels ({names}) SELECT {names} FROM _tunnels_backup")
    op.execute(
        f"INSERT INTO tunnel_hostnames ({_HOSTNAME_COLUMNS}) "
        f"SELECT {_HOSTNAME_COLUMNS} FROM _tunnel_hostnames_backup"
    )
    op.drop_table("_tunnel_hostnames_backup")
    op.drop_table("_tunnels_backup")
    violations = op.get_bind().execute(sa.text("PRAGMA foreign_key_check")).all()
    if violations:
        raise RuntimeError(f"重建 tunnels 後外鍵不一致：{violations}")
    # 延後設定會持續到交易提交；同一交易內後續的遷移與寫入仍須立即檢查外鍵
    op.execute("PRAGMA defer_foreign_keys = OFF")


# 每條通道以原主機與安裝方式建立第一筆 Connector；設定檔路徑與備註留空。
# 憑證存放位置依決議直接刪除，不轉存到備註或其他欄位。通道 id、公開網址與快照（以 owner_id 參照）不變。
def upgrade() -> None:
    bind = op.get_bind()
    deployments = bind.execute(
        sa.text("SELECT id, host_device_id, install_method FROM tunnels ORDER BY id")
    ).all()
    _rebuild_tunnels(f"SELECT {_KEPT_COLUMNS} FROM tunnels", with_legacy=False)
    op.create_table(
        "tunnel_connectors",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tunnel_id", sa.Integer(), nullable=False),
        sa.Column("device_id", sa.Integer(), nullable=False),
        sa.Column("install_method", sa.String(length=16), nullable=False),
        sa.Column("config_path", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["device_id"],
            ["devices.id"],
            name=op.f("fk_tunnel_connectors_device_id_devices"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tunnel_id"],
            ["tunnels.id"],
            name=op.f("fk_tunnel_connectors_tunnel_id_tunnels"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tunnel_connectors")),
    )
    for tunnel_id, device_id, install_method in deployments:
        bind.execute(
            sa.text(
                "INSERT INTO tunnel_connectors (tunnel_id, device_id, install_method) "
                "VALUES (:tunnel, :device, :method)"
            ),
            {"tunnel": tunnel_id, "device": device_id, "method": install_method},
        )
    count = bind.execute(sa.text("SELECT COUNT(*) FROM tunnel_connectors")).scalar()
    if count != len(deployments):
        raise RuntimeError(f"Connector 數量 {count} 與通道數 {len(deployments)} 不一致")


# 降版只能以最早的 Connector 還原單一主機；其他 Connector 與設定檔路徑遺失，憑證位置無法復原。
def downgrade() -> None:
    first = "(SELECT c.{col} FROM tunnel_connectors c WHERE c.tunnel_id = tunnels.id ORDER BY c.id LIMIT 1)"
    op.execute(
        f"CREATE TABLE _tunnel_first AS SELECT {_KEPT_COLUMNS}, "
        f"{first.format(col='device_id')} AS host_device_id, "
        f"{first.format(col='install_method')} AS install_method FROM tunnels"
    )
    op.drop_table("tunnel_connectors")
    _rebuild_tunnels("SELECT * FROM _tunnel_first", with_legacy=True)
    op.drop_table("_tunnel_first")
