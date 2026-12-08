"""Search Console por página y día y rastreo propio, para cruzar con los logs de acceso.

Fase F3 del plan de logs (02-12-2026): qué páginas rastrea Googlebot y cuáles reciben
impresiones o clics. La tabla la llena la Mac (el token de GSC vive allí).

Revision ID: logs2026_02
Revises: logs2026_01
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "logs2026_02"
down_revision: str | None = "logs2026_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "gsc_page_daily",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("day", sa.Date, nullable=False, index=True),
        sa.Column("path", sa.String(1000), nullable=False),
        sa.Column("clicks", sa.Integer, nullable=False, server_default="0"),
        sa.Column("impressions", sa.Integer, nullable=False, server_default="0"),
        sa.Column("position", sa.Float, nullable=False, server_default="0"),
        sa.UniqueConstraint("day", "path", name="uq_gsc_page_daily"),
    )
    op.create_index("ix_gsc_page_daily_path", "gsc_page_daily", ["path"])
    # Rastreo propio tipo Screaming Frog (app/services/accesos/rastreo.py).
    op.create_table(
        "crawl_pages",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("path", sa.String(1000), nullable=False, unique=True),
        sa.Column("depth", sa.Integer),
        sa.Column("status", sa.Integer, nullable=False, server_default="0"),
        sa.Column("redirect_to", sa.String(1000)),
        sa.Column("noindex", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("in_sitemap", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("inlinks", sa.Integer, nullable=False, server_default="0"),
        sa.Column("inlinks_main", sa.Integer, nullable=False, server_default="0"),
        sa.Column("ejemplo_origen", sa.String(1000)),
        sa.Column("crawled_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("crawl_pages")
    op.drop_index("ix_gsc_page_daily_path", table_name="gsc_page_daily")
    op.drop_table("gsc_page_daily")
