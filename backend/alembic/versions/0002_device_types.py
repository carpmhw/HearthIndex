"""device_types

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-04 21:01:37.868052
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    categories = op.create_table(
        "device_categories",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_device_categories")),
        sa.UniqueConstraint("name", name=op.f("uq_device_categories_name")),
    )
    types = op.create_table(
        "device_types",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("is_physical", sa.Boolean(), nullable=False),
        sa.Column("field_definitions", sa.JSON(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["device_categories.id"],
            name=op.f("fk_device_types_category_id_device_categories"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_device_types")),
        sa.UniqueConstraint("name", name=op.f("uq_device_types_name")),
    )
    _seed(categories, types)


def _text(key: str, label: str) -> dict:
    return {"key": key, "label": label, "type": "text", "options": [], "required": False}


def _number(key: str, label: str) -> dict:
    return {"key": key, "label": label, "type": "number", "options": [], "required": False}


def _date(key: str, label: str) -> dict:
    return {"key": key, "label": label, "type": "date", "options": [], "required": False}


def _bool(key: str, label: str) -> dict:
    return {"key": key, "label": label, "type": "boolean", "options": [], "required": False}


_NETWORK = [_text("firmware_version", "韌體版本"), _text("admin_url", "管理網址")]
_VIRTUAL = [
    _number("vmid", "VMID"),
    _number("vcpu", "vCPU"),
    _number("memory_gb", "記憶體（GB）"),
    _number("disk_gb", "磁碟大小（GB）"),
    _text("os", "作業系統"),
    _bool("autostart", "開機自動啟動"),
]
_DISK = [
    _text("capacity", "容量"),
    _text("interface", "介面"),
    _text("slot", "槽位"),
    _number("power_on_hours", "通電時數"),
    {
        "key": "smart_status",
        "label": "SMART 狀態",
        "type": "select",
        "options": ["良好", "警告", "故障"],
        "required": False,
    },
]

# 規格書列出的預設類別與類型：(類別, [(類型, 是否實體設備, 專屬欄位)])。
# UPS 的 battery_replaced_on 是第二期計算電池更換提醒所依賴的固定識別鍵。
SEED = [
    ("網路", [("路由器", True, _NETWORK), ("交換器", True, _NETWORK), ("AP", True, _NETWORK)]),
    (
        "主機",
        [
            (
                "NAS",
                True,
                [
                    _number("bay_count", "槽數"),
                    _text("raid_type", "RAID 類型"),
                    _text("os", "作業系統"),
                ],
            ),
            ("伺服器", True, [_text("os", "作業系統")]),
            ("迷你主機", True, [_text("os", "作業系統")]),
            ("Proxmox 主機", True, [_text("pve_version", "虛擬化平台版本")]),
        ],
    ),
    ("虛擬化", [("虛擬機", False, _VIRTUAL), ("LXC 容器", False, _VIRTUAL)]),
    (
        "元件",
        [
            ("硬碟", True, _DISK),
            ("SSD", True, _DISK),
            (
                "記憶體",
                True,
                [_text("capacity", "容量"), _text("interface", "規格"), _text("slot", "槽位")],
            ),
        ],
    ),
    (
        "電源",
        [
            (
                "UPS",
                True,
                [_number("va_capacity", "VA 容量"), _date("battery_replaced_on", "電池上次更換日")],
            )
        ],
    ),
    (
        "雲端",
        [
            (
                "VPS",
                False,
                [
                    _text("provider", "供應商"),
                    _text("plan", "方案"),
                    _text("public_ip", "公網 IP"),
                    _number("monthly_fee", "月費"),
                    _date("renewal_date", "續約日"),
                ],
            )
        ],
    ),
    ("終端", [("行動裝置", True, []), ("IoT", True, []), ("娛樂", True, [])]),
]


# 以資料遷移寫入預設值：只有全新資料庫會得到，使用者刪除後不會被補回。
def _seed(categories: sa.Table, types: sa.Table) -> None:
    category_rows = []
    type_rows = []
    type_id = 0
    for category_id, (category_name, entries) in enumerate(SEED, start=1):
        category_rows.append({"id": category_id, "name": category_name, "sort_order": category_id})
        for order, (type_name, physical, fields) in enumerate(entries, start=1):
            type_id += 1
            type_rows.append(
                {
                    "id": type_id,
                    "category_id": category_id,
                    "name": type_name,
                    "is_physical": physical,
                    "field_definitions": fields,
                    "sort_order": order,
                }
            )
    op.bulk_insert(categories, category_rows)
    op.bulk_insert(types, type_rows)


def downgrade() -> None:
    op.drop_table("device_types")
    op.drop_table("device_categories")
