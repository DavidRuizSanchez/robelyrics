"""`content_proposals.ampliacion`: lo que se comprobó fuera del artículo de una noticia.

Desde el 08-12-2026 cada noticia se completa con datos de otras fuentes (la web oficial,
o dos independientes que coinciden): fechas, lugares, precios, quién participa. Se guarda
con la propuesta lo que se buscó, lo que se afirmó con su tramo literal y su URL, y lo que
se descartó y por qué, para que el día D escriba con lo mismo y se pueda enseñar de dónde
sale cada dato (`noticia_ampliada`).

Revision ID: ampliacion2026_01
Revises: erratacontacto2026_01
"""
from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "ampliacion2026_01"
down_revision: str | None = "erratacontacto2026_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("content_proposals",
                  sa.Column("ampliacion", postgresql.JSONB(astext_type=sa.Text()),
                            nullable=True))


def downgrade() -> None:
    op.drop_column("content_proposals", "ampliacion")
