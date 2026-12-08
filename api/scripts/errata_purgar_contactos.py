"""Borra el email y el nombre de quien avisó de una errata a los 6 meses de cerrarla.

Se piden solo para contestar o dar las gracias (formulario público, 08-12-2026).
Lo dice la política de privacidad (`/legal/privacidad#erratas`): si se cambia el
plazo aquí, se cambia allí. El aviso en sí (qué estaba mal) se conserva.

    python -m scripts.errata_purgar_contactos [--dry-run]
"""
from __future__ import annotations

import argparse
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, update

from app.db.models import ErrataReport
from app.db.session import SessionLocal

PLAZO = timedelta(days=183)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    corte = datetime.now(UTC) - PLAZO
    cond = (
        ErrataReport.resolved_at.is_not(None),
        ErrataReport.resolved_at < corte,
        or_(ErrataReport.contact_email.is_not(None), ErrataReport.contact_name.is_not(None)),
    )
    with SessionLocal() as db:
        if args.dry_run:
            n = db.query(ErrataReport).filter(*cond).count()
            print(f"[dry-run] se vaciarían {n} contactos")
            return
        res = db.execute(update(ErrataReport).where(*cond).values(contact_email=None, contact_name=None))
        db.commit()
        print(f"contactos vaciados: {res.rowcount}")


if __name__ == "__main__":
    main()
