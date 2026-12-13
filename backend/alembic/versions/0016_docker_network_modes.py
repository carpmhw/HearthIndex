"""服務記錄 Docker 網路模式、自訂網路名稱與共用網路的對象服務。

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-13 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# 只新增從屬表，不回填：既有服務沒有資料列＝網路模式未指定，映射與服務 id 不動
def upgrade() -> None:
    op.create_table(
        "service_networks",
        sa.Column("service_id", sa.Integer(), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=True),
        sa.Column("target_service_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["service_id"],
            ["services.id"],
            name=op.f("fk_service_networks_service_id_services"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["target_service_id"],
            ["services.id"],
            name=op.f("fk_service_networks_target_service_id_services"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("service_id", name=op.f("pk_service_networks")),
    )


# 降版只會遺失網路設定，服務與映射不受影響
def downgrade() -> None:
    op.drop_table("service_networks")
