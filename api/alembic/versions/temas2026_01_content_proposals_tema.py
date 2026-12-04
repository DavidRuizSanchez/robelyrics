"""`content_proposals.tema`: la ficha de un tema del blog (consultas, términos, web).

Las ideas de TEMA (`ideas_temas`, 04-12-2026) no apuntan a una entidad: para escribirlas
el redactor necesita las consultas y los términos con los que se midió su material. Se
guardan con la propuesta para que el borrador lea lo mismo que midió la puerta.

Revision ID: temas2026_01
Revises: logs2026_03
"""
from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "temas2026_01"
down_revision: str | None = "logs2026_03"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("content_proposals",
                  sa.Column("tema", postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column("content_proposals", "tema")
