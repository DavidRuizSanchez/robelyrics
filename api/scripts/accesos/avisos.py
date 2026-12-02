"""Correo semanal de avisos de los logs de acceso (`app/services/accesos/avisos.py`).

Lunes 07:15 UTC, después del rastreo del domingo. Solo lo accionable: sin avisos no hay
correo, y los mismos avisos que la última vez no se repiten hasta pasados 28 días.

    python -m scripts.accesos.avisos --dry-run
    python -m scripts.accesos.avisos
"""
from __future__ import annotations

import argparse
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="enseña el correo sin mandarlo")
    ap.add_argument("--html", help="con --dry-run, guarda el HTML en este fichero")
    args = ap.parse_args()

    from app.config import get_settings
    from app.db.models import NotificationDigest
    from app.db.session import SessionLocal
    from app.services.accesos import avisos as av

    ahora = datetime.now(UTC)
    with SessionLocal() as db:
        lista = av.calcular(db, ahora.date(), ahora)
        if not lista:
            logger.info("Accesos: nada que avisar esta semana")
            return
        asunto, texto, html = av.correo(lista, ahora.date(), get_settings().site_url)
        if args.dry_run:
            print(texto)
            if args.html:
                with open(args.html, "w") as f:
                    f.write(html)
            return
        firma = av.firma(lista)
        ultimo = db.execute(
            select(NotificationDigest).where(NotificationDigest.kind == av.KIND)
            .order_by(NotificationDigest.sent_at.desc()).limit(1)).scalar_one_or_none()
        if (ultimo is not None and ultimo.signature == firma
                and ahora - ultimo.sent_at < timedelta(days=av.RECORDATORIO_DIAS)):
            logger.info("Accesos: los mismos %d avisos que el %s, no se repiten",
                        len(lista), f"{ultimo.sent_at:%d-%m}")
            return
        to = get_settings().admin_email
        if not to:
            logger.warning("Sin ADMIN_EMAIL: no se avisa")
            return
        from app.services.email import send_email

        send_email(to=to, subject=asunto, html=html, text=texto)
        db.add(NotificationDigest(kind=av.KIND, signature=firma, sent_at=ahora))
        db.commit()
        logger.info("Accesos: correo enviado con %d avisos", len(lista))


if __name__ == "__main__":
    main()
