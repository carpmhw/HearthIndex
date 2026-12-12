"""記錄設備序號與購買日無法補齊的原因。

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-13 02:55:22.072307
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# 舊資料缺值仍待確認，不因升級而停止提醒。
def upgrade() -> None:
    op.add_column("devices", sa.Column("serial_number_reason", sa.String(16)))
    op.add_column(
        "devices",
        sa.Column(
            "purchase_date_unavailable", sa.Boolean(), server_default=sa.false(), nullable=False
        ),
    )


# 直接移除新增欄位，避免重建設備表時觸發從屬資料的連鎖刪除。
def downgrade() -> None:
    op.drop_column("devices", "purchase_date_unavailable")
    op.drop_column("devices", "serial_number_reason")
