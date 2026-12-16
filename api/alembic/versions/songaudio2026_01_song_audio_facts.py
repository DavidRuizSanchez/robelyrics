"""`song_audio_facts`: lo que se mide del audio de estudio de cada canción.

Medido en la Mac (`scripts.audio.medir_canciones`) e importado con
`scripts.audio.importar_medidas`. Ver `models.SongAudioFacts`.

Revision ID: songaudio2026_01
Revises: igrehacer2026_01
"""
from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "songaudio2026_01"
down_revision: str | None = "igrehacer2026_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "song_audio_facts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("song_id", sa.Integer(),
                  sa.ForeignKey("songs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("youtube_id", sa.String(length=32), nullable=True),
        sa.Column("estado", sa.String(length=16), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("medido_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duracion_audio", sa.Integer(), nullable=True),
        sa.Column("medida", postgresql.JSONB(), nullable=True),
        sa.Column("referencias", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.UniqueConstraint("song_id", name="uq_song_audio_facts_song"),
    )


def downgrade() -> None:
    op.drop_table("song_audio_facts")
