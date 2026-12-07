"""device_form_pickers

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-06 22:50:38.999485
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 預設的主機類型；依名稱比對，使用者改過名的類型視同自訂類型，由類型頁手動開啟。
HOST_TYPES = ("NAS", "伺服器", "迷你主機", "Proxmox 主機")


# 新增類型的可安裝其他設備標記與設備供電方式，並依既有資料推得初始值：
# 預設主機類型開啟標記，已指定供電來源（只會是設備）的設備視為接在 UPS 上。
def upgrade() -> None:
    # SQLite 可直接 ADD COLUMN；不用 batch，避免重建被設備參照的 device_types 時觸發外鍵檢查。
    op.add_column(
        "device_types",
        sa.Column("can_host", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column(
        "devices",
        sa.Column("power_supply", sa.String(length=16), server_default="unknown", nullable=False),
    )

    op.execute(
        sa.text("UPDATE device_types SET can_host = 1 WHERE name IN :names").bindparams(
            sa.bindparam("names", value=list(HOST_TYPES), expanding=True)
        )
    )
    op.execute("UPDATE devices SET power_supply = 'ups' WHERE power_source_id IS NOT NULL")


# 回復時移除兩欄；供電設備關係本身保存在 power_source_id，不受影響。
# 同 upgrade，以 SQLite 原生 DROP COLUMN 取代 batch 重建，避免既有設備參照時外鍵失敗。
def downgrade() -> None:
    op.execute("ALTER TABLE devices DROP COLUMN power_supply")
    op.execute("ALTER TABLE device_types DROP COLUMN can_host")
