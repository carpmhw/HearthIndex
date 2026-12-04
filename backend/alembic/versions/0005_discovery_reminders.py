"""discovery_reminders

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-04 22:04:25.508488
"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.db
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "notification_log",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("link", sa.String(length=200), nullable=True),
        sa.Column("created_at", app.db.UTCDateTime(), nullable=False),
        sa.Column("next_attempt_at", app.db.UTCDateTime(), nullable=False),
        sa.Column("sent_at", app.db.UTCDateTime(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("retries", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_log")),
    )
    op.create_table(
        "notification_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("quiet_start", sa.String(length=5), nullable=True),
        sa.Column("quiet_end", sa.String(length=5), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_settings")),
    )
    op.create_table(
        "reminder_acks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("source_type", sa.String(length=16), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("acked_at", app.db.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reminder_acks")),
        sa.UniqueConstraint(
            "source_type", "source_id", "due_date", name=op.f("uq_reminder_acks_source_type")
        ),
    )
    op.create_table(
        "reminder_check_runs",
        sa.Column("check_date", sa.Date(), nullable=False),
        sa.Column("ran_at", app.db.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("check_date", name=op.f("pk_reminder_check_runs")),
    )
    op.create_table(
        "reminder_deliveries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("source_type", sa.String(length=16), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("threshold_days", sa.Integer(), nullable=False),
        sa.Column("sent_at", app.db.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reminder_deliveries")),
        sa.UniqueConstraint(
            "source_type",
            "source_id",
            "due_date",
            "threshold_days",
            name=op.f("uq_reminder_deliveries_source_type"),
        ),
    )
    op.create_table(
        "reminder_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("warranty_days", sa.JSON(), nullable=False),
        sa.Column("battery_days", sa.JSON(), nullable=False),
        sa.Column("battery_life_years", sa.Integer(), nullable=False),
        sa.Column("daily_check_time", sa.String(length=5), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reminder_settings")),
    )
    op.create_table(
        "scan_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("started_at", app.db.UTCDateTime(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("trigger", sa.String(length=16), nullable=False),
        sa.Column("found_count", sa.Integer(), nullable=False),
        sa.Column("new_count", sa.Integer(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scan_runs")),
    )
    op.create_table(
        "scan_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("interval_minutes", sa.Integer(), nullable=False),
        sa.Column("cidrs", sa.JSON(), nullable=False),
        sa.Column("tool", sa.String(length=16), nullable=False),
        sa.Column("offline_threshold", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scan_settings")),
    )
    op.create_table(
        "renewals",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("device_id", sa.Integer(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("cost", sa.Double(), nullable=True),
        sa.Column("currency", sa.String(length=8), nullable=True),
        sa.Column("reminder_days", sa.JSON(), nullable=False),
        sa.Column("auto_renew", sa.Boolean(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["device_id"],
            ["devices.id"],
            name=op.f("fk_renewals_device_id_devices"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_renewals")),
    )
    op.create_table(
        "discovered_hosts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("mac", sa.String(length=17), nullable=False),
        sa.Column("last_ip", sa.String(length=15), nullable=True),
        sa.Column("vendor", sa.String(length=128), nullable=True),
        sa.Column("first_seen_at", app.db.UTCDateTime(), nullable=False),
        sa.Column("last_seen_at", app.db.UTCDateTime(), nullable=False),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("interface_id", sa.Integer(), nullable=True),
        sa.Column("notified", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["interface_id"],
            ["interfaces.id"],
            name=op.f("fk_discovered_hosts_interface_id_interfaces"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_discovered_hosts")),
        sa.UniqueConstraint("mac", name=op.f("uq_discovered_hosts_mac")),
    )
    op.create_table(
        "interface_presence",
        sa.Column("interface_id", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=8), nullable=False),
        sa.Column("missed_count", sa.Integer(), nullable=False),
        sa.Column("last_ip", sa.String(length=15), nullable=True),
        sa.Column("last_seen_at", app.db.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["interface_id"],
            ["interfaces.id"],
            name=op.f("fk_interface_presence_interface_id_interfaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("interface_id", name=op.f("pk_interface_presence")),
    )

    # 單列設定表的預設值：掃描預設關閉、掃描規格書建議的網段；每日 09:00 檢查到期。
    op.execute(
        "INSERT INTO scan_settings (id, enabled, interval_minutes, cidrs, tool, offline_threshold) "
        "VALUES (1, 0, 30, '[\"192.168.50.0/24\"]', 'arp-scan', 3)"
    )
    op.execute(
        "INSERT INTO reminder_settings "
        "(id, warranty_days, battery_days, battery_life_years, daily_check_time) "
        "VALUES (1, '[30]', '[30]', 3, '09:00')"
    )
    op.execute("INSERT INTO notification_settings (id) VALUES (1)")


def downgrade() -> None:
    op.drop_table("interface_presence")
    op.drop_table("discovered_hosts")
    op.drop_table("renewals")
    op.drop_table("scan_settings")
    op.drop_table("scan_runs")
    op.drop_table("reminder_settings")
    op.drop_table("reminder_deliveries")
    op.drop_table("reminder_check_runs")
    op.drop_table("reminder_acks")
    op.drop_table("notification_settings")
    op.drop_table("notification_log")
