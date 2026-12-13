"""服務關聯：類型（含內建種子）與有向關聯表。

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-13 22:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 內建類型的穩定代碼與預設名稱；名稱之後可改，代碼不變
BUILTIN_KINDS = [
    ("proxy", "代理轉發"),
    ("shared_network", "共用網路"),
    ("gateway", "網路閘道"),
    ("api", "API 呼叫"),
    ("auth", "身分驗證"),
    ("database", "資料庫"),
    ("cache", "快取"),
    ("data_query", "資料查詢"),
    ("message_queue", "訊息佇列"),
    ("metrics_scrape", "監控採集"),
    ("health_check", "健康檢查"),
    ("notification", "通知發送"),
    ("other", "其他"),
]


# 建表並寫入內建類型；既有服務沒有手填關聯，不從備註或網路設定生成
def upgrade() -> None:
    kinds = op.create_table(
        "dependency_kinds",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=True),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dependency_kinds")),
        sa.UniqueConstraint("code", name=op.f("uq_dependency_kinds_code")),
        sa.UniqueConstraint("name", name=op.f("uq_dependency_kinds_name")),
    )
    op.bulk_insert(
        kinds,
        [
            {"code": code, "name": name, "sort_order": i}
            for i, (code, name) in enumerate(BUILTIN_KINDS)
        ],
    )
    op.create_table(
        "service_dependencies",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("source_service_id", sa.Integer(), nullable=False),
        sa.Column("target_service_id", sa.Integer(), nullable=False),
        sa.Column("kind_id", sa.Integer(), nullable=False),
        sa.Column("target_port_id", sa.Integer(), nullable=True),
        sa.Column("path", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["kind_id"],
            ["dependency_kinds.id"],
            name=op.f("fk_service_dependencies_kind_id_dependency_kinds"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_service_id"],
            ["services.id"],
            name=op.f("fk_service_dependencies_source_service_id_services"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["target_port_id"],
            ["service_ports.id"],
            name=op.f("fk_service_dependencies_target_port_id_service_ports"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["target_service_id"],
            ["services.id"],
            name=op.f("fk_service_dependencies_target_service_id_services"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_service_dependencies")),
    )


# 降版遺失所有關聯與自訂類型；服務、埠與網路設定不受影響
def downgrade() -> None:
    op.drop_table("service_dependencies")
    op.drop_table("dependency_kinds")
