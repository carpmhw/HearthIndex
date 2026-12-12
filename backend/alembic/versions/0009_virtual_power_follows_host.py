"""virtual_power_follows_host

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-12 20:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CLOUD_CATEGORY = "雲端"
CLOUD_PROVIDER = "雲端廠商"


# 非實體設備的供電改為跟隨宿主：清除既有非實體設備的供電設定；並補上預設類型「雲端廠商」，
# 讓 VPS 可以安裝於廠商設備。全新資料庫也會跑這支遷移，所以新舊資料庫都有這個類型。
def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(
        sa.text(
            "UPDATE devices SET power_supply = 'unknown', power_source_id = NULL "
            "WHERE type_id IN (SELECT id FROM device_types WHERE is_physical = 0)"
        )
    )

    # 類型名稱全域唯一：使用者已自建同名類型時保留原樣，不新增也不改它
    if conn.execute(
        sa.text("SELECT 1 FROM device_types WHERE name = :name"), {"name": CLOUD_PROVIDER}
    ).first():
        return

    category_id = conn.execute(
        sa.text("SELECT id FROM device_categories WHERE name = :name"), {"name": CLOUD_CATEGORY}
    ).scalar()
    if category_id is None:
        # 「雲端」類別被改名或刪除時另外建立，排在所有類別最後
        conn.execute(
            sa.text(
                "INSERT INTO device_categories (name, sort_order) "
                "SELECT :name, COALESCE(MAX(sort_order), 0) + 1 FROM device_categories"
            ),
            {"name": CLOUD_CATEGORY},
        )
        category_id = conn.execute(
            sa.text("SELECT id FROM device_categories WHERE name = :name"),
            {"name": CLOUD_CATEGORY},
        ).scalar()

    conn.execute(
        sa.text(
            "INSERT INTO device_types (category_id, name, is_physical, can_host, icon, field_definitions, sort_order) "
            "SELECT :category_id, :name, 0, 1, 'cloud', '[]', COALESCE(MAX(sort_order), 0) + 1 "
            "FROM device_types WHERE category_id = :category_id"
        ),
        {"category_id": category_id, "name": CLOUD_PROVIDER},
    )


# 回復時只移除本遷移建立、且尚無設備使用的「雲端廠商」（以建立時的標記比對，避免刪到使用者自建的同名類型）。
# 清除的供電設定無法還原。
def downgrade() -> None:
    op.execute(
        sa.text(
            "DELETE FROM device_types WHERE name = :name AND is_physical = 0 AND can_host = 1 "
            "AND icon = 'cloud' AND id NOT IN (SELECT type_id FROM devices)"
        ).bindparams(name=CLOUD_PROVIDER)
    )
