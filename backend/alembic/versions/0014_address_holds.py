"""記錄使用者保留原值的 IP 差異。

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-13 15:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# 只新增可空欄位；既有位址不回填、不改寫，升級後所有差異都會重新比對並提示
def upgrade() -> None:
    op.add_column("access_routes", sa.Column("address_holds", sa.Text(), nullable=True))
    op.add_column("nginx_locations", sa.Column("address_holds", sa.Text(), nullable=True))


# 移除欄位只會遺失「已保留」的紀錄，位址本身不受影響
def downgrade() -> None:
    op.drop_column("nginx_locations", "address_holds")
    op.drop_column("access_routes", "address_holds")
