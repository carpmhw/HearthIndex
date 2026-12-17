"""服務關聯的資料流向：類型預設流向、關聯個別覆寫，新增內建類型「資料寫入」。

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-17 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 內建類型的初始流向，依不可更名的代碼決定；未列出的代碼與自訂類型為 none（無方向）
DEFAULT_FLOWS = {
    "proxy": "forward",
    "notification": "forward",
    "data_write": "forward",
    "message_queue": "forward",
    "metrics_scrape": "reverse",
    "data_query": "reverse",
    "api": "both",
    "database": "both",
    "cache": "both",
    "health_check": "both",
    "gateway": "both",
    "auth": "both",
}


# 加欄位並依代碼回填預設，再把「資料寫入」插在「其他」之前（其他與自訂類型的排序順延一位）。
# 既有關聯的覆寫一律為 NULL＝跟隨類型；同名的自訂類型不會被改成內建，新項目改用「（內建）」加流水號。
def upgrade() -> None:
    with op.batch_alter_table("dependency_kinds") as batch:
        batch.add_column(
            sa.Column("default_flow", sa.String(length=16), server_default="none", nullable=False)
        )
    with op.batch_alter_table("service_dependencies") as batch:
        batch.add_column(sa.Column("flow_override", sa.String(length=16), nullable=True))

    conn = op.get_bind()
    for code, flow in DEFAULT_FLOWS.items():
        conn.execute(
            sa.text("UPDATE dependency_kinds SET default_flow = :flow WHERE code = :code"),
            {"flow": flow, "code": code},
        )
    if conn.execute(sa.text("SELECT 1 FROM dependency_kinds WHERE code = 'data_write'")).first():
        return
    names = set(conn.execute(sa.text("SELECT name FROM dependency_kinds")).scalars())
    name = "資料寫入"
    if name in names:
        name, serial = "資料寫入（內建）", 2
        while name in names:
            name = f"資料寫入（內建）{serial}"
            serial += 1
    other = conn.execute(
        sa.text("SELECT sort_order FROM dependency_kinds WHERE code = 'other'")
    ).scalar()
    if other is None:
        position = (
            conn.execute(sa.text("SELECT MAX(sort_order) FROM dependency_kinds")).scalar() or 0
        ) + 1
    else:
        position = other
        conn.execute(
            sa.text(
                "UPDATE dependency_kinds SET sort_order = sort_order + 1 WHERE sort_order >= :p"
            ),
            {"p": position},
        )
    conn.execute(
        sa.text(
            "INSERT INTO dependency_kinds (code, name, sort_order, default_flow) "
            "VALUES ('data_write', :name, :position, 'forward')"
        ),
        {"name": name, "position": position},
    )


# 降版遺失流向設定；使用「資料寫入」的關聯一併刪除，類型本身也移除（其他類型的排序不還原，不影響顯示順序）
def downgrade() -> None:
    conn = op.get_bind()
    kind_id = conn.execute(
        sa.text("SELECT id FROM dependency_kinds WHERE code = 'data_write'")
    ).scalar()
    if kind_id is not None:
        conn.execute(
            sa.text("DELETE FROM service_dependencies WHERE kind_id = :id"), {"id": kind_id}
        )
        conn.execute(sa.text("DELETE FROM dependency_kinds WHERE id = :id"), {"id": kind_id})
    # 用 SQLite 原生 DROP COLUMN：批次重建 dependency_kinds 會在外鍵開啟時被關聯的 RESTRICT 擋下
    op.execute("ALTER TABLE service_dependencies DROP COLUMN flow_override")
    op.execute("ALTER TABLE dependency_kinds DROP COLUMN default_flow")
