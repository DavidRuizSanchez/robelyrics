"""Logs de acceso de Caddy: peticiones (30 días), resúmenes diarios y rangos de bots.

Petición de David (02-12-2026): un panel para saber quién visita la web (buscadores,
IA, agentes, personas) y cruzarlo con GSC, GA4 y el rastreo. Ver
`app/services/accesos/`. El tamaño de la BD se controla por diseño: el detalle con IP
se borra a los 30 días y lo que queda son resúmenes sin IP.

Revision ID: logs2026_01
Revises: vidfecha2026_01
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "logs2026_01"
down_revision: str | None = "vidfecha2026_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_agents",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("ua_hash", sa.String(40), nullable=False, unique=True),
        sa.Column("ua", sa.Text, nullable=False),
        sa.Column("agent_class", sa.String(24), nullable=False),
        sa.Column("agent_name", sa.String(64), nullable=False),
        sa.Column("operador", sa.String(64)),
        sa.Column("first_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "access_log",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("method", sa.String(8), nullable=False, server_default=""),
        sa.Column("path", sa.String(1000), nullable=False),
        sa.Column("query", sa.String(500), nullable=False, server_default=""),
        sa.Column("status", sa.SmallInteger, nullable=False),
        sa.Column("bytes", sa.Integer, nullable=False, server_default="0"),
        sa.Column("duration_ms", sa.Integer, nullable=False, server_default="0"),
        sa.Column("ua_id", sa.Integer, sa.ForeignKey("user_agents.id", ondelete="SET NULL")),
        sa.Column("ip", sa.String(64)),
        sa.Column("country", sa.String(2)),
        sa.Column("via_cloudflare", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("referer", sa.String(500)),
        sa.Column("referer_host", sa.String(255)),
        sa.Column("ai_referral", sa.String(32)),
        sa.Column("resource_type", sa.String(16), nullable=False),
        sa.Column("page_type", sa.String(16)),
        sa.Column("agent_class", sa.String(24), nullable=False),
        sa.Column("agent_name", sa.String(64), nullable=False),
        sa.Column("verification", sa.String(16)),
        sa.Column("signature_agent", sa.String(255)),
        sa.Column("next_cache", sa.String(8)),
        sa.Column("cf_ray", sa.String(32)),
        sa.Column("line_hash", sa.String(40), nullable=False, unique=True),
    )
    # BRIN en el tiempo: las filas entran en orden y casi todas las consultas filtran
    # por fecha. Ocupa una fracción de un btree.
    op.execute("CREATE INDEX ix_access_log_ts_brin ON access_log USING brin (ts)")
    op.create_index("ix_access_log_class_ts", "access_log", ["agent_class", "ts"])
    op.create_index("ix_access_log_path", "access_log", ["path"])
    op.create_index("ix_access_log_ip", "access_log", ["ip"])

    op.create_table(
        "access_daily",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("day", sa.Date, nullable=False, index=True),
        sa.Column("agent_class", sa.String(24), nullable=False),
        sa.Column("agent_name", sa.String(64), nullable=False),
        sa.Column("verification", sa.String(16), nullable=False, server_default=""),
        sa.Column("resource_type", sa.String(16), nullable=False),
        sa.Column("status_class", sa.String(3), nullable=False),
        sa.Column("country", sa.String(2), nullable=False, server_default=""),
        sa.Column("ai_referral", sa.String(32), nullable=False, server_default=""),
        sa.Column("hits", sa.Integer, nullable=False, server_default="0"),
        sa.Column("bytes", sa.BigInteger, nullable=False, server_default="0"),
        sa.Column("ips", sa.Integer, nullable=False, server_default="0"),
        sa.Column("paths", sa.Integer, nullable=False, server_default="0"),
        sa.Column("duration_ms_sum", sa.BigInteger, nullable=False, server_default="0"),
        sa.UniqueConstraint("day", "agent_class", "agent_name", "verification", "resource_type",
                            "status_class", "country", "ai_referral", name="uq_access_daily"),
    )
    op.create_table(
        "access_page_daily",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("day", sa.Date, nullable=False, index=True),
        sa.Column("path", sa.String(1000), nullable=False),
        sa.Column("page_type", sa.String(16)),
        sa.Column("agent_class", sa.String(24), nullable=False),
        sa.Column("agent_name", sa.String(64), nullable=False),
        sa.Column("hits", sa.Integer, nullable=False, server_default="0"),
        sa.Column("hits_2xx", sa.Integer, nullable=False, server_default="0"),
        sa.Column("hits_3xx", sa.Integer, nullable=False, server_default="0"),
        sa.Column("hits_4xx", sa.Integer, nullable=False, server_default="0"),
        sa.Column("hits_5xx", sa.Integer, nullable=False, server_default="0"),
        sa.Column("verificados", sa.Integer, nullable=False, server_default="0"),
        sa.Column("last_ts", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("day", "path", "agent_class", "agent_name",
                            name="uq_access_page_daily"),
    )
    op.create_index("ix_access_page_daily_path", "access_page_daily", ["path"])

    op.create_table(
        "bot_ip_ranges",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("fuente", sa.String(32), nullable=False),
        sa.Column("cidr", sa.String(64), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_bot_ip_ranges_fuente", "bot_ip_ranges", ["fuente"])

    op.create_table(
        "log_ingest_runs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("fuente", sa.String(255), nullable=False, server_default=""),
        sa.Column("leidas", sa.Integer, nullable=False, server_default="0"),
        sa.Column("insertadas", sa.Integer, nullable=False, server_default="0"),
        sa.Column("repetidas", sa.Integer, nullable=False, server_default="0"),
        sa.Column("antiguas", sa.Integer, nullable=False, server_default="0"),
        sa.Column("invalidas", sa.Integer, nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_table("log_ingest_runs")
    op.drop_index("ix_bot_ip_ranges_fuente", table_name="bot_ip_ranges")
    op.drop_table("bot_ip_ranges")
    op.drop_index("ix_access_page_daily_path", table_name="access_page_daily")
    op.drop_table("access_page_daily")
    op.drop_table("access_daily")
    op.drop_table("access_log")
    op.drop_table("user_agents")
