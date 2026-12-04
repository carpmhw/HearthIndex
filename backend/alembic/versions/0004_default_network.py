"""default network and zones

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-04 21:10:00
"""

import ipaddress
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (分區名稱, 起, 迄, 對應的類別名稱或類型名稱)；類別名稱會展開為該類別下所有類型。
ZONES = [
    ("網路與主機", "192.168.50.2", "192.168.50.49", ["網路", "主機", "虛擬化", "元件", "電源"]),
    ("行動", "192.168.50.50", "192.168.50.99", ["行動裝置"]),
    ("IoT", "192.168.50.100", "192.168.50.149", ["IoT"]),
    ("娛樂", "192.168.50.150", "192.168.50.199", ["娛樂"]),
]


# 寫入規格書建議的預設網段與四個分區；以名稱查類型 id，使用者在此之前不可能改動，對照必然成立。
def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(
        sa.text("INSERT INTO networks (id, name, cidr) VALUES (1, '家用內網', '192.168.50.0/24')")
    )
    rows = conn.execute(
        sa.text(
            "SELECT t.id, t.name, c.name FROM device_types t "
            "JOIN device_categories c ON c.id = t.category_id"
        )
    ).all()
    for zone_id, (name, start, end, targets) in enumerate(ZONES, start=1):
        conn.execute(
            sa.text(
                "INSERT INTO network_zones (id, network_id, name, start_int, end_int) "
                "VALUES (:id, 1, :name, :start, :end)"
            ),
            {
                "id": zone_id,
                "name": name,
                "start": int(ipaddress.IPv4Address(start)),
                "end": int(ipaddress.IPv4Address(end)),
            },
        )
        for type_id, type_name, category_name in rows:
            if type_name in targets or category_name in targets:
                conn.execute(
                    sa.text(
                        "INSERT INTO network_zone_device_types (zone_id, device_type_id) "
                        "VALUES (:zone, :type)"
                    ),
                    {"zone": zone_id, "type": type_id},
                )


def downgrade() -> None:
    op.execute("DELETE FROM network_zone_device_types")
    op.execute("DELETE FROM network_zones")
    op.execute("DELETE FROM networks")
