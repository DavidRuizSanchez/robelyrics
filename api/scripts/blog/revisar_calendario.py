"""Revisa el calendario del blog con días de margen (`app/services/calendario_blog`).

Cron diario a las 07:00 UTC, una hora antes del materializador: saca del calendario lo
que el juez ya tumbó, tapa sus días con lo que sí pasa, manda a reescribir una vez
las efemérides retenidas y avisa SOLO de lo que necesita la mano de David (efeméride
que sigue sin pasar, noticia sin artículo, días sin nada publicable). Un correo por
novedad: si el aviso es el mismo que el último, no se repite.

Uso:
    python -m scripts.blog.revisar_calendario --dry-run
    python -m scripts.blog.revisar_calendario
"""
from __future__ import annotations

import argparse
import logging
from datetime import UTC, date, datetime

from sqlalchemy import select

from app.db.models import NotificationDigest
from app.db.session import SessionLocal
from app.services.calendario_blog import correo, revisar

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

_KIND = "blog_calendario"
_SITE = "https://entreinteriores.com"


def _ya_avisado(db, firma: str) -> bool:
    last = db.execute(
        select(NotificationDigest).where(NotificationDigest.kind == _KIND)
        .order_by(NotificationDigest.sent_at.desc()).limit(1)
    ).scalar_one_or_none()
    return last is not None and last.signature == firma


def _enlace_publicar(p) -> str:
    """«Publicar tal cual» de una retenida: el mismo enlace firmado del correo de propuestas."""
    from app.config import get_settings
    from app.services.auth import create_proposal_action_token

    token = create_proposal_action_token(p.id, "force")
    return f"{get_settings().site_url.rstrip('/')}/api/public/proposal-action?token={token}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true", help="dice lo que haría, sin tocar nada")
    args = ap.parse_args()

    from scripts.blog.materialize_proposals import _articulo_de_propuesta

    with SessionLocal() as db:
        rev = revisar(db, date.today(), articulo_de=_articulo_de_propuesta,
                      aplicar=not args.dry_run, enlace_publicar=_enlace_publicar)
        asunto, texto = correo(rev, _SITE)
        for linea in texto.splitlines():
            logger.info("%s%s", "(dry-run) " if args.dry_run else "", linea)
        if args.dry_run:
            db.rollback()
            return
        db.commit()
        if not rev.avisos:
            logger.info("Calendario: nada que avisar")
            return
        firma = rev.firma()
        if _ya_avisado(db, firma):
            logger.info("Calendario: el mismo aviso que la última vez, no se repite")
            return
        from html import escape

        from app.config import get_settings
        from app.services.email import send_email

        to = get_settings().admin_email
        if not to:
            logger.warning("Sin ADMIN_EMAIL: no se avisa")
            return
        send_email(to=to, subject=asunto, text=texto,
                   html=("<pre style='font-family:monospace;white-space:pre-wrap'>"
                         f"{escape(texto)}</pre>"))
        db.add(NotificationDigest(kind=_KIND, signature=firma, sent_at=datetime.now(UTC)))
        db.commit()
        logger.info("Calendario: aviso enviado (%d)", len(rev.avisos))


if __name__ == "__main__":
    main()
