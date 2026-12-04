"""Tarea diaria del pipeline de Instagram.

Selecciona los temas del día desde `news_items`, encola los posts de noticias
y difunde los artículos nuevos del blog. Deja todo preparado (imagen + caption)
para que solo haya que aprobarlo y publicarlo.

IMPORTANTE: desde jul-2026 los items nacen en estado `proposed`, NO `pending`
(`config.estado_inicial()`). Antes las noticias entraban directas a la cola de
publicación y salían sin que nadie las hubiera visto; ahora todo pasa por el
panel (/biblioteca/admin/instagram), donde se previsualiza como se verá en el
feed, se aprueba y opcionalmente se programa a una hora concreta. Se sigue
generando imagen y caption aquí para que esa previsualización sea la real.
Con `IG_AUTO_APPROVE=true` se vuelve al automatismo anterior.

Pensado para correr una vez al día (cron, p.ej. 08:00).

Uso:
    python -m scripts.instagram.prepare_daily
    python -m scripts.instagram.prepare_daily --dry-run   (no llama a la IA de imagen)
    python -m scripts.instagram.prepare_daily --no-news   (pausa solo las noticias)
"""
from __future__ import annotations

import argparse
import logging
import os
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select

from app.db.models import InstagramQueueItem, Post
from app.db.session import SessionLocal
from app.services.instagram import config, newsroom, publisher, topics

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def _next_position(db) -> int:
    """Siguiente `position` libre: al final de la cola de publicación. Así los
    posts que encola el cron respetan el orden manual del admin (no se cuelan
    delante de lo ya reordenado a mano)."""
    max_pos = db.execute(
        select(func.coalesce(func.max(InstagramQueueItem.position), -1))
    ).scalar_one()
    return int(max_pos) + 1

# Pausa del grifo de NOTICIAS (el blog y el evergreen siguen corriendo).
# Existe porque una noticia se escribe con lo que trae el RSS, y cuando el
# extracto viene vacío eso es SOLO el titular: en sep-2026 el 83,5% de las
# noticias encoladas se escribieron así y alguna acabó afirmando cosas que
# ninguna fuente decía. Mientras el camino de noticias no exija material real,
# esto permite cerrarlo sin tocar el resto del pipeline.
NEWS_PAUSED = os.getenv("IG_NEWS_PAUSED", "false").strip().lower() in (
    "1", "true", "yes", "si", "sí",
)

# Slot bajo para que los posts del blog tengan prioridad en la cola.
BLOG_SLOT = 0
# Solo se difunden artículos del blog publicados en los últimos N días, para
# no inundar Instagram con el histórico la primera vez que corre.
BLOG_LOOKBACK_DAYS = 2


def _enqueue_news(db, today: date, prepare: bool) -> int:
    """Encola los posts de noticias del día. Devuelve cuántos."""
    already = db.execute(
        select(InstagramQueueItem.id).where(
            InstagramQueueItem.day == today,
            InstagramQueueItem.slot >= 1,
            # Solo cuentan las NOTICIAS. Un clip de `propose_clips` (07:50, slot 2) o el
            # evergreen del lunes también llevan `day=hoy` y `slot>=1`, y daban el día por
            # cubierto: del 22-11 al 04-12-2026 se saltaron las noticias 9 de 13 días.
            InstagramQueueItem.content_type == "news",
            InstagramQueueItem.blog_post_id.is_(None),
            # Los descartados/fallidos no "ocupan" el día: si se reseteó la cola
            # hoy, queremos poder volver a seleccionar temas.
            InstagramQueueItem.status.notin_(("discarded", "failed")),
        )
    ).first()
    if already is not None:
        logger.info("Ya había posts de noticias para hoy; no se duplican.")
        return 0

    temas = topics.select(db, count=config.POSTS_PER_DAY)
    logger.info("%d temas seleccionados:", len(temas))
    queued = 0
    for slot, tema in enumerate(temas, start=1):
        item = InstagramQueueItem(
            news_item_id=tema.get("news_item_id"),
            day=today,
            slot=slot,
            position=_next_position(db),
            title=tema["title"][:300],
            category=tema.get("category"),
            summary=tema.get("summary"),
            source_name=tema.get("source"),
            # La URL del MEDIO, ya resuelta: `tema["url"]` suele ser un enlace
            # de Google News, y el «fuente ↗» del panel llevaba allí en vez de al
            # artículo — justo el clic que hacía falta para cazar un post dudoso.
            source_url=tema.get("url_medio") or tema.get("url") or None,
            status=config.estado_inicial(),
        )
        db.add(item)
        db.commit()
        db.refresh(item)
        logger.info("  %d. [%s] %s", slot, item.category, item.title)
        if prepare:
            try:
                publisher.prepare(db, item)
            except (publisher.SinMaterial, newsroom.SujetoNoIdentificado,
                    newsroom.TextoNoPublicable) as falta:
                # Sin artículo no hay post: se descarta con su motivo en vez de
                # dejarlo a medias en el panel. `topics.select` ya filtra por
                # esto, así que llegar aquí significa que el material se perdió
                # entre la selección y la preparación.
                item.status = "discarded"
                item.error = str(falta)[:1000]
                db.commit()
                logger.warning("  Descartado %s: %s", item.id, falta)
                continue
            except Exception as exc:  # noqa: BLE001
                logger.error("  No se pudo preparar el item %s: %s", item.id, exc)
        queued += 1
    return queued


def _enqueue_blog(db, today: date, prepare: bool) -> int:
    """Encola posts de IG para los artículos nuevos del blog. Devuelve cuántos."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=BLOG_LOOKBACK_DAYS)
    nuevos = db.execute(
        select(Post)
        .where(
            Post.status == "published",
            Post.published_at.is_not(None),
            Post.published_at >= cutoff,
        )
        .order_by(Post.published_at)
    ).scalars().all()

    ya_difundidos = set(
        db.execute(
            select(InstagramQueueItem.blog_post_id).where(
                InstagramQueueItem.blog_post_id.is_not(None)
            )
        ).scalars().all()
    )

    queued = 0
    for post in nuevos:
        if post.id in ya_difundidos:
            continue
        item = InstagramQueueItem(
            blog_post_id=post.id,
            day=today,
            slot=BLOG_SLOT,
            position=_next_position(db),
            title=post.title[:300],
            category="Blog",
            summary=post.excerpt,
            source_name="Entre Interiores · Blog",
            source_url=f"{config.SITE_URL}/blog/{post.slug}",
            status=config.estado_inicial(),
        )
        db.add(item)
        db.commit()
        db.refresh(item)
        logger.info("  Blog: «%s» encolado", post.title)
        if prepare:
            try:
                publisher.prepare(db, item)
            except Exception as exc:  # noqa: BLE001
                logger.error("  No se pudo preparar el post del blog %s: %s", item.id, exc)
        queued += 1
    return queued


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Solo encola; no genera imágenes ni captions.",
    )
    parser.add_argument(
        "--no-news",
        action="store_true",
        help="No encola noticias (el blog sí). Equivale a IG_NEWS_PAUSED=true.",
    )
    args = parser.parse_args()
    prepare = not args.dry_run

    today = date.today()
    logger.info("Pipeline Instagram · tarea diaria · %s", today)

    sin_noticias = args.no_news or NEWS_PAUSED
    if sin_noticias:
        logger.warning(
            "NOTICIAS EN PAUSA (--no-news / IG_NEWS_PAUSED): no se encola ninguna. "
            "El blog y el evergreen siguen su curso."
        )

    with SessionLocal() as db:
        news = 0 if sin_noticias else _enqueue_news(db, today, prepare)
        blog = _enqueue_blog(db, today, prepare)

    logger.info(
        "Tarea diaria completada: %d posts de noticias%s + %d del blog encolados.",
        news, " (EN PAUSA)" if sin_noticias else "", blog,
    )


if __name__ == "__main__":
    main()
