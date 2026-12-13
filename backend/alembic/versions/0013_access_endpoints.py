"""以存取網址與路徑取代 Tunnel 公開網址及服務手填的對外方式。

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-13 13:00:00.000000
"""

import json
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.services.access import is_ip, parse_endpoint_url

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# 建立存取網址、路徑與待確認紀錄三張表
def _create_tables() -> None:
    op.create_table(
        "access_endpoints",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("scheme", sa.String(length=5), nullable=False),
        sa.Column("host", sa.String(length=255), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("path", sa.String(length=255), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_access_endpoints")),
        sa.UniqueConstraint(
            "scheme", "host", "port", "path", name=op.f("uq_access_endpoints_scheme")
        ),
    )
    op.create_table(
        "access_routes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("endpoint_id", sa.Integer(), nullable=False),
        sa.Column("scope", sa.String(length=8), nullable=False),
        sa.Column("method", sa.String(length=16), nullable=False),
        sa.Column("dns_provider", sa.String(length=16), nullable=True),
        sa.Column("cf_proxy", sa.String(length=8), nullable=True),
        sa.Column("access_protected", sa.Boolean(), nullable=False),
        sa.Column("internal_address", sa.String(length=255), nullable=True),
        sa.Column("service_id", sa.Integer(), nullable=True),
        sa.Column("nginx_site_id", sa.Integer(), nullable=True),
        sa.Column("tunnel_id", sa.Integer(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["endpoint_id"],
            ["access_endpoints.id"],
            name=op.f("fk_access_routes_endpoint_id_access_endpoints"),
            ondelete="CASCADE",
        ),
        *_references("access_routes"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_access_routes")),
    )
    op.create_table(
        "access_reviews",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=32), nullable=False),
        sa.Column("original", sa.Text(), nullable=False),
        sa.Column("service_id", sa.Integer(), nullable=True),
        sa.Column("nginx_site_id", sa.Integer(), nullable=True),
        sa.Column("tunnel_id", sa.Integer(), nullable=True),
        *_references("access_reviews"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_access_reviews")),
    )


# 路徑與待確認紀錄共用的三個參照（服務、站台、通道），皆 RESTRICT；約束物件不能跨表共用，依表名各建一份
def _references(table: str) -> list[sa.ForeignKeyConstraint]:
    return [
        sa.ForeignKeyConstraint(
            [column],
            [f"{target}.id"],
            name=op.f(f"fk_{table}_{column}_{target}"),
            ondelete="RESTRICT",
        )
        for column, target in [
            ("service_id", "services"),
            ("nginx_site_id", "nginx_sites"),
            ("tunnel_id", "tunnels"),
        ]
    ]


# 轉換舊資料。每筆來源只會成為有效路徑或待確認紀錄，最後逐筆對帳：
# - Tunnel 公開網址 → https 根網址的外網路徑，保留通道、站台、服務、內部位址、Access 與備註；
#   DNS 代管未知就記為「不詳」，不推定為 Cloudflare。
#   經站台又手選服務、但站台根路徑 `/` 沒有指向同一服務 → 衝突，不建立路徑，原關聯留在待確認紀錄。
#   主機名稱無法成為網址（例如萬用字元）→ 無法解析。
# - 服務的直接公開網址 → 外網直接連線；解析失敗 → 無法解析；宣告直接開 Port 卻沒有網址 → 缺網址。
# - 宣告經 Tunnel 卻沒有任何路徑或待確認紀錄指向它 → 缺網址。不對外的服務不轉換。
# 等價網址合併為同一入口；完全相同的路徑只建立一次。不以手填的對外方式猜測服務。
def upgrade() -> None:
    bind = op.get_bind()
    hostnames = bind.execute(
        sa.text(
            "SELECT h.id, h.tunnel_id, h.hostname, h.service_id, h.nginx_site_id, "
            "h.internal_address, h.access_protected, h.notes, "
            "(SELECT l.service_id FROM nginx_locations l WHERE l.site_id = h.nginx_site_id AND l.path = '/') "
            "AS root_service_id FROM tunnel_hostnames h ORDER BY h.id"
        )
    ).all()
    services = bind.execute(
        sa.text(
            "SELECT id, name, exposure, direct_public_url FROM services "
            "WHERE exposure != 'none' ORDER BY id"
        )
    ).all()
    _create_tables()

    endpoints: dict[tuple, int] = {}
    routes: set[tuple] = set()
    reached: set[int] = set()
    reviewed: set[int] = set()
    handled = {"tunnel_hostname": 0, "service": 0}

    def endpoint_id(raw: str) -> int:
        key = tuple(parse_endpoint_url(raw))
        if key not in endpoints:
            endpoints[key] = bind.execute(
                sa.text(
                    "INSERT INTO access_endpoints (scheme, host, port, path) "
                    "VALUES (:scheme, :host, :port, :path) RETURNING id"
                ),
                dict(zip(("scheme", "host", "port", "path"), key, strict=True)),
            ).scalar_one()
        return endpoints[key]

    def add_route(endpoint: int, host: str, **fields) -> None:
        row = {
            "endpoint_id": endpoint,
            "scope": "external",
            "dns_provider": None if is_ip(host) else "unknown",
            "cf_proxy": None,
            "access_protected": False,
            "internal_address": None,
            "service_id": None,
            "nginx_site_id": None,
            "tunnel_id": None,
            "notes": None,
            **fields,
        }
        identity = tuple(v for k, v in sorted(row.items()) if k != "notes")
        if identity in routes:
            return
        routes.add(identity)
        bind.execute(
            sa.text(
                f"INSERT INTO access_routes ({', '.join(row)}) VALUES ({', '.join(':' + k for k in row)})"
            ),
            row,
        )

    def add_review(source: str, source_id: int, reason: str, original: dict, **refs) -> None:
        bind.execute(
            sa.text(
                "INSERT INTO access_reviews (source, source_id, reason, original, service_id, "
                "nginx_site_id, tunnel_id) VALUES (:source, :source_id, :reason, :original, "
                ":service_id, :nginx_site_id, :tunnel_id)"
            ),
            {
                "source": source,
                "source_id": source_id,
                "reason": reason,
                "original": json.dumps(original, ensure_ascii=False),
                "service_id": refs.get("service_id"),
                "nginx_site_id": refs.get("nginx_site_id"),
                "tunnel_id": refs.get("tunnel_id"),
            },
        )
        if refs.get("service_id"):
            reviewed.add(refs["service_id"])

    for h in hostnames:
        handled["tunnel_hostname"] += 1
        original = {k: v for k, v in h._mapping.items() if k != "root_service_id"}
        refs = {
            "service_id": h.service_id,
            "nginx_site_id": h.nginx_site_id,
            "tunnel_id": h.tunnel_id,
        }
        raw = f"https://{h.hostname}/"
        try:
            parse_endpoint_url(raw)
        except ValueError:
            add_review("tunnel_hostname", h.id, "unparsable", original, **refs)
            continue
        if h.nginx_site_id and h.service_id and h.root_service_id != h.service_id:
            add_review("tunnel_hostname", h.id, "conflict", original, **refs)
            continue
        common = {
            "access_protected": bool(h.access_protected),
            "internal_address": h.internal_address,
            "tunnel_id": h.tunnel_id,
            "notes": h.notes,
        }
        if h.nginx_site_id:
            add_route(
                endpoint_id(raw),
                h.hostname,
                method="tunnel_nginx",
                nginx_site_id=h.nginx_site_id,
                **common,
            )
            if h.root_service_id:
                reached.add(h.root_service_id)
        else:
            add_route(
                endpoint_id(raw), h.hostname, method="tunnel", service_id=h.service_id, **common
            )
            if h.service_id:
                reached.add(h.service_id)

    for s in services:
        handled["service"] += 1
        original = {
            "name": s.name,
            "exposure": s.exposure,
            "direct_public_url": s.direct_public_url,
        }
        if s.exposure == "direct_port":
            if not s.direct_public_url:
                add_review("service", s.id, "missing_url", original, service_id=s.id)
                continue
            try:
                key = parse_endpoint_url(s.direct_public_url)
            except ValueError:
                add_review("service", s.id, "unparsable", original, service_id=s.id)
                continue
            add_route(endpoint_id(s.direct_public_url), key.host, method="direct", service_id=s.id)
            reached.add(s.id)
    for s in services:
        if s.exposure == "tunnel" and s.id not in reached and s.id not in reviewed:
            add_review(
                "service",
                s.id,
                "missing_url",
                {"name": s.name, "exposure": s.exposure, "direct_public_url": s.direct_public_url},
                service_id=s.id,
            )

    if handled["tunnel_hostname"] != len(hostnames) or handled["service"] != len(services):
        raise RuntimeError("舊入口轉換對帳失敗")
    op.drop_table("tunnel_hostnames")
    op.drop_column("services", "direct_public_url")
    op.drop_column("services", "exposure")
    violations = bind.execute(sa.text("PRAGMA foreign_key_check")).all()
    if violations:
        raise RuntimeError(f"轉換存取網址後外鍵不一致：{violations}")


# 降版只能還原可以用舊結構表示的部分：外網 https 根網址的 Tunnel 路徑回到公開網址、
# 外網直接連線回到服務的直接公開網址，待確認紀錄中原本的公開網址照原值放回。
# 內網路徑、非根路徑、多重路徑等資訊無法保留，要完整回復請還原升級前備份。
def downgrade() -> None:
    bind = op.get_bind()
    op.add_column(
        "services",
        sa.Column("exposure", sa.String(length=16), server_default="none", nullable=False),
    )
    op.add_column("services", sa.Column("direct_public_url", sa.String(length=255)))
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
    bind.execute(
        sa.text(
            "INSERT OR IGNORE INTO tunnel_hostnames (tunnel_id, hostname, service_id, nginx_site_id, "
            "internal_address, access_protected, notes) "
            "SELECT r.tunnel_id, e.host, r.service_id, r.nginx_site_id, r.internal_address, "
            "r.access_protected, r.notes FROM access_routes r JOIN access_endpoints e ON e.id = r.endpoint_id "
            "WHERE r.scope = 'external' AND r.method IN ('tunnel', 'tunnel_nginx') "
            "AND e.scheme = 'https' AND e.port = 443 AND e.path = '/' ORDER BY r.id"
        )
    )
    for (original,) in bind.execute(
        sa.text("SELECT original FROM access_reviews WHERE source = 'tunnel_hostname'")
    ):
        row = json.loads(original)
        bind.execute(
            sa.text(
                "INSERT OR IGNORE INTO tunnel_hostnames (tunnel_id, hostname, service_id, nginx_site_id, "
                "internal_address, access_protected, notes) VALUES (:tunnel_id, :hostname, :service_id, "
                ":nginx_site_id, :internal_address, :access_protected, :notes)"
            ),
            {k: row[k] for k in row if k != "id"},
        )
    bind.execute(
        sa.text(
            "UPDATE services SET exposure = 'direct_port', direct_public_url = ("
            "SELECT e.scheme || '://' || e.host || "
            "CASE WHEN e.port IN (80, 443) THEN '' ELSE ':' || e.port END || e.path "
            "FROM access_routes r JOIN access_endpoints e ON e.id = r.endpoint_id "
            "WHERE r.service_id = services.id AND r.method = 'direct' AND r.scope = 'external' "
            "ORDER BY r.id LIMIT 1) WHERE id IN (SELECT service_id FROM access_routes "
            "WHERE method = 'direct' AND scope = 'external' AND service_id IS NOT NULL)"
        )
    )
    bind.execute(
        sa.text(
            "UPDATE services SET exposure = 'tunnel' WHERE exposure = 'none' AND id IN "
            "(SELECT service_id FROM tunnel_hostnames WHERE service_id IS NOT NULL)"
        )
    )
    op.drop_table("access_reviews")
    op.drop_table("access_routes")
    op.drop_table("access_endpoints")
