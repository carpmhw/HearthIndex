"""服務單一 Port 改為多筆連接埠，存取路徑與 Location 可指定目標埠。

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-13 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# 建表後逐筆把非空的舊 Port 轉為一筆主機埠：不猜容器埠、用途或協定（一律「未指定」），沒有 Port 的服務不建埠。
# 移除舊欄位前核對筆數、服務 id 與值完全一致，不一致就中止整個遷移（交易回滾），避免默默丟值。
# 既有存取網址與路徑不改寫，也不自動指定目標埠。
def upgrade() -> None:
    op.create_table(
        "service_ports",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("service_id", sa.Integer(), nullable=False),
        sa.Column("purpose", sa.String(length=128), nullable=True),
        sa.Column("host_port", sa.Integer(), nullable=True),
        sa.Column("container_port", sa.Integer(), nullable=True),
        sa.Column("transport", sa.String(length=16), nullable=False),
        sa.Column("app_protocol", sa.String(length=16), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["service_id"],
            ["services.id"],
            name=op.f("fk_service_ports_service_id_services"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_service_ports")),
    )
    conn = op.get_bind()
    conn.execute(
        sa.text(
            "INSERT INTO service_ports (service_id, host_port, transport, app_protocol) "
            "SELECT id, port, 'unspecified', 'unspecified' FROM services WHERE port IS NOT NULL ORDER BY id"
        )
    )
    expected = conn.execute(
        sa.text("SELECT id, port FROM services WHERE port IS NOT NULL ORDER BY id")
    ).all()
    moved = conn.execute(
        sa.text("SELECT service_id, host_port FROM service_ports ORDER BY service_id")
    ).all()
    if [tuple(r) for r in expected] != [tuple(r) for r in moved]:
        raise RuntimeError("服務 Port 轉換結果與原值不符，已中止升級")

    with op.batch_alter_table("access_routes", schema=None) as batch_op:
        batch_op.add_column(sa.Column("service_port_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            batch_op.f("fk_access_routes_service_port_id_service_ports"),
            "service_ports",
            ["service_port_id"],
            ["id"],
            ondelete="RESTRICT",
        )
    with op.batch_alter_table("nginx_locations", schema=None) as batch_op:
        batch_op.add_column(sa.Column("service_port_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            batch_op.f("fk_nginx_locations_service_port_id_service_ports"),
            "service_ports",
            ["service_port_id"],
            ["id"],
            ondelete="RESTRICT",
        )
    # 原生 DROP COLUMN，不重建 services：重建時的 DROP TABLE 會經 CASCADE 刪掉剛轉入的服務埠
    op.drop_column("services", "port")


# 降版無法無損：每個服務只放回第一筆（依 id）有主機埠的埠號，其餘埠、容器映射、協定、用途
# 與路徑／Location 指定的目標埠全部遺失。需要完整資料時應還原升級前的備份。
def downgrade() -> None:
    op.add_column("services", sa.Column("port", sa.Integer(), nullable=True))
    op.get_bind().execute(
        sa.text(
            "UPDATE services SET port = ("
            "SELECT host_port FROM service_ports p WHERE p.service_id = services.id "
            "AND p.host_port IS NOT NULL ORDER BY p.id LIMIT 1)"
        )
    )
    with op.batch_alter_table("nginx_locations", schema=None) as batch_op:
        batch_op.drop_constraint(
            batch_op.f("fk_nginx_locations_service_port_id_service_ports"), type_="foreignkey"
        )
        batch_op.drop_column("service_port_id")
    with op.batch_alter_table("access_routes", schema=None) as batch_op:
        batch_op.drop_constraint(
            batch_op.f("fk_access_routes_service_port_id_service_ports"), type_="foreignkey"
        )
        batch_op.drop_column("service_port_id")
    op.drop_table("service_ports")
