"""`errata_reports.contact_email/contact_name`: a quién contestar.

Hasta el 08-12-2026 quien avisaba sin sesión quedaba como «anónimo» y no había
forma de darle las gracias ni de pedirle la fuente (erratas #54 y #55). El
formulario pide ahora email (obligatorio) y nombre (opcional). Se borran a los
6 meses de cerrar el aviso (`scripts/errata_purgar_contactos.py`).

Revision ID: erratacontacto2026_01
Revises: temas2026_01
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "erratacontacto2026_01"
down_revision: str | None = "temas2026_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("errata_reports", sa.Column("contact_email", sa.String(254), nullable=True))
    op.add_column("errata_reports", sa.Column("contact_name", sa.String(120), nullable=True))


def downgrade() -> None:
    op.drop_column("errata_reports", "contact_name")
    op.drop_column("errata_reports", "contact_email")
