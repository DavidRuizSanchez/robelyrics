"""GA4 por página de entrada, día y fuente, para cruzar con los logs de acceso.

Plan de logs, parte de GA4 (02-12-2026). La llena la Mac, donde vive el token
(`scripts/accesos/ga4_diario.py`). GA4 solo cuenta a quien acepta las cookies: el cruce
con los logs es una proporción, no una conciliación.

Revision ID: logs2026_03
Revises: logs2026_02
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "logs2026_03"
down_revision: str | None = "logs2026_02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ga4_page_daily",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("day", sa.Date, nullable=False, index=True),
        sa.Column("path", sa.String(1000), nullable=False),
        sa.Column("source", sa.String(255), nullable=False),
        sa.Column("medium", sa.String(64), nullable=False),
        sa.Column("asistente", sa.String(32)),
        sa.Column("sessions", sa.Integer, nullable=False, server_default="0"),
        sa.Column("engaged_sessions", sa.Integer, nullable=False, server_default="0"),
        sa.UniqueConstraint("day", "path", "source", "medium", name="uq_ga4_page_daily"),
    )
    op.create_index("ix_ga4_page_daily_path", "ga4_page_daily", ["path"])


def downgrade() -> None:
    op.drop_index("ix_ga4_page_daily_path", table_name="ga4_page_daily")
    op.drop_table("ga4_page_daily")
