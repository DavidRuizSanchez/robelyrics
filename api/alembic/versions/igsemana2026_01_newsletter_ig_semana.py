"""`newsletter_ig_semana`: la sección «esta semana en nuestro Instagram» del boletín.

Ver `models.NewsletterIgSemana` y `services.ig_semana`.

Revision ID: igsemana2026_01
Revises: songaudio2026_01
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "igsemana2026_01"
down_revision: str | None = "songaudio2026_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "newsletter_ig_semana",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("titulo", sa.String(length=200), nullable=False),
        sa.Column("cuerpo_md", sa.Text(), nullable=False),
        sa.Column("estado", sa.String(length=16), nullable=False),
        sa.Column("aprobado_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
    )
    op.create_index("ix_newsletter_ig_semana_estado_aprobado",
                    "newsletter_ig_semana", ["estado", "aprobado_at"])


def downgrade() -> None:
    op.drop_index("ix_newsletter_ig_semana_estado_aprobado", table_name="newsletter_ig_semana")
    op.drop_table("newsletter_ig_semana")
