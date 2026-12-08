"""device_icons

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-07 21:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 內建類型（0002 種子）的預設圖示，依名稱比對；改過名或自建的類型維持 generic。
# 刻意複製在遷移內而不引用應用程式碼，日後調整對照不會改寫已執行過的遷移。
DEFAULT_TYPE_ICONS = {
    "路由器": "router",
    "交換器": "switch",
    "AP": "access_point",
    "NAS": "nas",
    "伺服器": "server",
    "迷你主機": "desktop",
    "Proxmox 主機": "hypervisor",
    "虛擬機": "vm",
    "LXC 容器": "container",
    "硬碟": "hdd",
    "SSD": "ssd",
    "記憶體": "memory",
    "UPS": "ups",
    "VPS": "cloud",
    "行動裝置": "phone",
    "IoT": "smart_home",
    "娛樂": "tv",
}


# 新增類型圖示（非空，預設 generic）與設備指定圖示（可空＝跟隨類型），並為內建類型配上預設圖示。
def upgrade() -> None:
    # 與 0007 相同：SQLite 直接 ADD COLUMN，不用 batch 重建被設備參照的 device_types
    op.add_column(
        "device_types",
        sa.Column("icon", sa.String(length=32), server_default="generic", nullable=False),
    )
    op.add_column("devices", sa.Column("icon", sa.String(length=32), nullable=True))
    for name, icon in DEFAULT_TYPE_ICONS.items():
        op.execute(
            sa.text("UPDATE device_types SET icon = :icon WHERE name = :name").bindparams(
                icon=icon, name=name
            )
        )


# 回復時移除兩欄；設備另外指定的圖示會遺失，其他資料不受影響。
def downgrade() -> None:
    op.execute("ALTER TABLE devices DROP COLUMN icon")
    op.execute("ALTER TABLE device_types DROP COLUMN icon")
