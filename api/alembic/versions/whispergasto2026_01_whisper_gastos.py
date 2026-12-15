"""`whisper_gastos`: lo que se paga a Whisper fuera de la cola de ingesta.

Los conciertos y los tiempos recuperados con `backfill_segments --whisper` se
transcriben en la Mac y no pasan por `youtube_ingest_queue`, de donde
`corpus_ritmo` deducía el gasto del mes: el correo del corpus decía 0,00 $ y el
tope de 15 $ no los veía. Ver `models.WhisperGasto`.

Revision ID: whispergasto2026_01
Revises: igportada2026_01
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "whispergasto2026_01"
down_revision: str | None = "igportada2026_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "whisper_gastos",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ocurrido_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("minutos", sa.Float(), nullable=False),
        sa.Column("origen", sa.String(length=40), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=True),
        sa.Column("url", sa.Text(), nullable=False),
        sa.UniqueConstraint("origen", "url", "ocurrido_at", name="uq_whisper_gastos_evento"),
        sa.CheckConstraint("minutos >= 0", name="ck_whisper_gastos_minutos"),
    )
    op.create_index("ix_whisper_gastos_ocurrido_at", "whisper_gastos", ["ocurrido_at"])


def downgrade() -> None:
    op.drop_index("ix_whisper_gastos_ocurrido_at", table_name="whisper_gastos")
    op.drop_table("whisper_gastos")
