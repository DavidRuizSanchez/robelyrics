"""`instagram_queue.portada`: con qué se pintó la portada de un post.

La imagen de un post se podía cambiar solo rehaciendo el material entero, que
vuelve a escribir el texto. Para regenerar SOLO la imagen desde el panel hace
falta repintar la portada con el mismo titular, la misma categoría y el mismo
verso que ya llevaba, y eso no se guardaba en ningún sitio: el titular lo
escribe el redactor y el caption puede abrir con otra frase.

Revision ID: igportada2026_01
Revises: ampliacion2026_01
"""
from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "igportada2026_01"
down_revision: str | None = "ampliacion2026_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("instagram_queue",
                  sa.Column("portada", postgresql.JSONB(astext_type=sa.Text()),
                            nullable=True))


def downgrade() -> None:
    op.drop_column("instagram_queue", "portada")
