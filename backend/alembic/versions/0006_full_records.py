"""full_records

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-04 23:03:44.107756
"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.db
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "config_snapshots",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("owner_type", sa.String(length=16), nullable=False),
        sa.Column("owner_id", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("created_at", app.db.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_config_snapshots")),
    )
    op.create_table(
        "attachments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("device_id", sa.Integer(), nullable=False),
        sa.Column("stored_name", sa.String(length=64), nullable=False),
        sa.Column("original_name", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=64), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("uploaded_at", app.db.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["device_id"],
            ["devices.id"],
            name=op.f("fk_attachments_device_id_devices"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_attachments")),
        sa.UniqueConstraint("stored_name", name=op.f("uq_attachments_stored_name")),
    )
    op.create_table(
        "services",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("host_device_id", sa.Integer(), nullable=False),
        sa.Column("port", sa.Integer(), nullable=True),
        sa.Column("deploy_method", sa.String(length=16), nullable=False),
        sa.Column("exposure", sa.String(length=16), nullable=False),
        sa.Column("direct_public_url", sa.String(length=255), nullable=True),
        sa.Column("backup_method", sa.String(length=255), nullable=True),
        sa.Column("monitor_url", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["host_device_id"],
            ["devices.id"],
            name=op.f("fk_services_host_device_id_devices"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_services")),
    )
    op.create_table(
        "tunnels",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("tunnel_uuid", sa.String(length=36), nullable=True),
        sa.Column("config_method", sa.String(length=16), nullable=False),
        sa.Column("host_device_id", sa.Integer(), nullable=False),
        sa.Column("install_method", sa.String(length=16), nullable=False),
        sa.Column("created_on", sa.Date(), nullable=True),
        sa.Column("credentials_location", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["host_device_id"],
            ["devices.id"],
            name=op.f("fk_tunnels_host_device_id_devices"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tunnels")),
        sa.UniqueConstraint("tunnel_uuid", name=op.f("uq_tunnels_tunnel_uuid")),
    )
    op.create_table(
        "nginx_sites",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("host_device_id", sa.Integer(), nullable=False),
        sa.Column("server_name", sa.String(length=255), nullable=False),
        sa.Column("upstream_service_id", sa.Integer(), nullable=True),
        sa.Column("listen_port", sa.Integer(), nullable=False),
        sa.Column("ssl_source", sa.String(length=24), nullable=False),
        sa.Column("config_path", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["host_device_id"],
            ["devices.id"],
            name=op.f("fk_nginx_sites_host_device_id_devices"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["upstream_service_id"],
            ["services.id"],
            name=op.f("fk_nginx_sites_upstream_service_id_services"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_nginx_sites")),
        sa.UniqueConstraint(
            "host_device_id",
            "server_name",
            "listen_port",
            name=op.f("uq_nginx_sites_host_device_id"),
        ),
    )
    op.create_table(
        "tunnel_hostnames",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tunnel_id", sa.Integer(), nullable=False),
        sa.Column("hostname", sa.String(length=255), nullable=False),
        sa.Column("service_id", sa.Integer(), nullable=True),
        sa.Column("nginx_site_id", sa.Integer(), nullable=True),
        sa.Column("internal_address", sa.String(length=255), nullable=False),
        sa.Column("access_protected", sa.Boolean(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["nginx_site_id"],
            ["nginx_sites.id"],
            name=op.f("fk_tunnel_hostnames_nginx_site_id_nginx_sites"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["service_id"],
            ["services.id"],
            name=op.f("fk_tunnel_hostnames_service_id_services"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tunnel_id"],
            ["tunnels.id"],
            name=op.f("fk_tunnel_hostnames_tunnel_id_tunnels"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tunnel_hostnames")),
        sa.UniqueConstraint("hostname", name=op.f("uq_tunnel_hostnames_hostname")),
    )


def downgrade() -> None:
    op.drop_table("tunnel_hostnames")
    op.drop_table("nginx_sites")
    op.drop_table("tunnels")
    op.drop_table("services")
    op.drop_table("attachments")
    op.drop_table("config_snapshots")
