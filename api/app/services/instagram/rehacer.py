"""«Rehacer material» de un post de Instagram, en SEGUNDO PLANO (16-12-2026).

`publisher.prepare` investiga, escribe, pasa las guardas y pinta: ~8,6 min con
el #662 (15-12-2026). Cloudflare corta cualquier petición a los 100 s, así que
desde el panel solo se veía un 524 y nunca el resultado (mismo caso que el alta de noticias
por URL, `url_ingest`).

Ahora la petición solo RESERVA el post y responde al momento; el trabajo corre en
el servidor con su propia sesión y sobrevive a cerrar la pestaña. Tres reglas:

- **La reserva es atómica** (`reservar`): un `UPDATE … WHERE` libre, no leer y
  luego escribir. Con varios workers, un doble clic lanzaría dos `prepare` sobre
  los mismos ficheros.
- **Mientras dura, el post no sale ni se toca.** El goteo lo salta
  (`publisher.sin_rehacer_en_curso`, dentro de `_publicable`) y el panel no deja
  publicarlo, descartarlo, editarlo ni cambiarle la imagen. La reserva caduca
  sola a los `CADUCA_REHACER_MIN`.
- **Si no sale, no es un fallo de publicación.** Un `failed` cuenta para el
  cortacircuitos de Meta y gasta la cola; aquí no ha fallado Meta. El material de
  antes sigue entero (se hace rollback) y el post queda RETENIDO (`needs_human`)
  con el motivo: si volviera al goteo, saldría con el texto que alguien pidió
  cambiar y que ya no está mirando.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.db.models import InstagramQueueItem
from app.services.instagram import newsroom, publisher

logger = logging.getLogger(__name__)

# Los fallos que no son una avería: dicen por qué no hay texto que publicar.
_MOTIVOS_CONOCIDOS = (
    newsroom.TextoNoPublicable,
    newsroom.SujetoNoIdentificado,
    publisher.TextoRetenido,
    publisher.SinMaterial,
)


def reservar(db: Session, item_id: int, ahora: datetime | None = None) -> bool:
    """Reserva el post para rehacerlo. False si ya se está rehaciendo, si está
    publicado o si no existe. Limpia el resultado de la vez anterior."""
    ahora = ahora or datetime.now(UTC)
    res = db.execute(
        update(InstagramQueueItem)
        .where(
            InstagramQueueItem.id == item_id,
            InstagramQueueItem.status != "published",
            publisher.sin_rehacer_en_curso(ahora),
        )
        .values(rehacer_desde=ahora, rehacer_error=None, rehacer_aviso=None)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return res.rowcount == 1


def ejecutar(item_id: int, *, sesion: Callable[[], Session] | None = None) -> None:
    """Rehace el material de un post ya reservado. Pensado para BackgroundTasks:
    abre su PROPIA sesión y nunca propaga excepciones (el resultado queda en el
    propio post)."""
    if sesion is None:
        from app.db.session import SessionLocal as sesion

    db = sesion()
    try:
        _ejecutar(db, item_id)
    finally:
        db.close()


def _ejecutar(db: Session, item_id: int) -> None:
    item = db.get(InstagramQueueItem, item_id)
    if item is None:
        logger.warning("[IG] rehacer: el item %s no existe", item_id)
        return
    try:
        publisher.prepare(db, item)
    except Exception as exc:  # noqa: BLE001 — el trabajo siempre termina contando algo
        if isinstance(exc, _MOTIVOS_CONOCIDOS):
            motivo = str(exc)
        else:
            logger.exception("[IG] rehacer: el item %s reventó", item_id)
            motivo = f"error inesperado: {exc}"
        db.rollback()
        item = db.get(InstagramQueueItem, item_id)
        if item is None:
            return
        item.rehacer_desde = None
        item.rehacer_error = motivo[:2000]
        if item.status != "published":
            item.needs_human = True
            item.error = (f"No se ha podido rehacer el material: {motivo}. Sigue el de "
                          f"antes; revísalo antes de que salga.")[:2000]
        db.commit()
        logger.warning("[IG] rehacer: item %s retenido: %s", item_id, motivo)
        return
    item.rehacer_desde = None
    db.commit()
    logger.info("[IG] rehacer: item %s rehecho", item_id)


def ejecutar_bloque(ids: list[int], *, sesion: Callable[[], Session] | None = None) -> None:
    """Rehace varios posts, uno detrás de otro. Cada uno se reserva AL EMPEZARLO:
    reservarlos todos al encolar haría caducar al tercero mientras espera (cada uno
    tarda minutos). El que ya se esté rehaciendo se salta."""
    if sesion is None:
        from app.db.session import SessionLocal as sesion

    for item_id in ids:
        db = sesion()
        try:
            if not reservar(db, item_id):
                logger.info("[IG] rehacer en bloque: el item %s ya está ocupado", item_id)
                continue
            _ejecutar(db, item_id)
        except Exception:  # noqa: BLE001 — un post no tumba al resto
            logger.exception("[IG] rehacer en bloque: el item %s reventó", item_id)
        finally:
            db.close()
