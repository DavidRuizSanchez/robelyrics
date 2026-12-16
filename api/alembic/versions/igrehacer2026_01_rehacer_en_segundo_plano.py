"""`instagram_queue.rehacer_*`: «rehacer material» en segundo plano.

`prepare` tarda varios minutos y Cloudflare corta a los 100 s, así que desde el
panel solo se veía un 524. Ahora la petición reserva el post y el trabajo corre en
el servidor. Ver `models.InstagramQueueItem.rehacer_desde`.

Revision ID: igrehacer2026_01
Revises: whispergasto2026_01
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "igrehacer2026_01"
down_revision: str | None = "whispergasto2026_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("instagram_queue",
                  sa.Column("rehacer_desde", sa.DateTime(timezone=True), nullable=True))
    op.add_column("instagram_queue", sa.Column("rehacer_error", sa.Text(), nullable=True))
    op.add_column("instagram_queue", sa.Column("rehacer_aviso", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("instagram_queue", "rehacer_aviso")
    op.drop_column("instagram_queue", "rehacer_error")
    op.drop_column("instagram_queue", "rehacer_desde")
