"""Servicio de publicación.

Política editorial: **nada se publica automáticamente**. Los scripts cron
crean posts en estado `pending_review` y envían email al admin con botones
de aprobar/rechazar (firmados con JWT) + enlace al panel admin. La
publicación efectiva ocurre cuando el admin aprueba — desde el email o
desde el panel.

API:
- `propose_for_review(post, notify=True)` → setea pending_review y manda
  mail con preview + acciones. Llamado por todos los scripts cron.
- `auto_publish_post(post)` → marca published y hace revalidate Next.
  Llamado por el endpoint admin (panel o mail one-click). El email NO se
  manda aquí: la newsletter es un único digest semanal (cron dominical
  `send_newsletter` → `dispatch_to_all_confirmed`).
- `schedule_or_publish(post)` → DEPRECATED, alias de propose_for_review
  por compatibilidad con scripts viejos.
- `flush_scheduled_due(db)` → cron diario que promueve `scheduled` a
  `published` (legacy del flujo anterior con cap móvil; mantenido por si
  queda algún post encolado).
- `notify_review_queue(db, post=None)` → avisa al admin de la cola de
  revisión. Sin `post`, para los scripts que crean en LOTE y avisan una
  sola vez al terminar.
- `backfill_candidates(db, today)` → propuestas ADELANTABLES para tapar el
  hueco de un día que se quedó sin post (lo atemporal: ni efemérides ni
  eventos). La usa `materialize_proposals` cuando un gate tumba la del día.
"""
from __future__ import annotations

import logging
import os
from datetime import UTC, datetime, timedelta
from typing import NotRequired, TypedDict

import httpx
from sqlalchemy import and_, case, or_
from sqlalchemy.orm import Session

from app.db.models import Post

logger = logging.getLogger(__name__)

# Techo de publicaciones por semana natural y ventana móvil para el cap.
WEEKLY_CAP = 4
WINDOW_DAYS = 7

# Días de la semana para el reparto automático (lunes=0): lunes, martes, jueves,
# sábado. El n-ésimo post de la semana cae en PUBLISH_SLOT_DAYS[n].
PUBLISH_SLOT_DAYS = [1, 3, 5, 0]

# Kinds que ignoran el cap porque tienen fecha calendario obligatoria.
CAP_EXEMPT_KINDS = {"anniversary", "album-anniversary"}

# Veredictos del juicio al preparar con los que una pieza NO sale sola el día D
# (`materialize_proposals` la retiene en 0,02 s). Tenerlas en el calendario o en la
# repesca es programar un día sin post: el 01-12-2026 la repesca gastó sus tres
# intentos en dos retenidas y una noticia sin artículo.
VEREDICTOS_QUE_NO_SALEN = ("retenida", "para_tu_lectura")

# Kinds en pausa: no se proponen, no se programan y no salen solos el día D. Es la ÚNICA
# lista: el 05-12-2026 el autoprogramador del panel volvió a meter dos análisis de canción
# en el calendario (#595 y #522) porque la pausa vivía en dos sitios que él no leía.
# Vacía desde el 11-12-2026: los análisis de canción vuelven, ya con material musical
# propio (grabación, estructura, biografía autorizada) y solo sale lo que pasa el juez.
# Para pausar un kind otra vez: frozenset({"spotlight"}).
EN_PAUSA: frozenset[str] = frozenset()


def en_pausa(kind: str | None) -> bool:
    return (kind or "") in EN_PAUSA


# Nota mínima para salir sola, por kind. Un «pasa» del juez llega desde 50 (con
# reparos), y los análisis de canción con 58 eran correctos pero planos: «no describe
# cómo suena», «repite la formación» (medido el 11-12-2026). Vuelven del parón con el
# listón de un buen post, no con el de un aprobado raspado. Por debajo, solo con
# «publicar tal cual».
PISO_POR_KIND: dict[str, int] = {"spotlight": 70}


def por_debajo_del_piso(p) -> bool:
    piso = PISO_POR_KIND.get(getattr(p, "kind", None) or "")
    return piso is not None and (getattr(p, "review_score", None) or 0) < piso


def sale_sola(p) -> bool:
    """¿Puede publicarse esta propuesta el día D sin que nadie la toque?

    No, si el juicio al preparar la retuvo o la dejó para que la lea David, salvo que
    él la haya forzado («publicar tal cual»). Tampoco si su kind está en pausa o no
    llega a la nota mínima de su kind."""
    if p.force_publish:
        return True
    return (not en_pausa(getattr(p, "kind", None))
            and p.review_verdict not in VEREDICTOS_QUE_NO_SALEN
            and not por_debajo_del_piso(p))


def fecha_atada(p) -> bool:
    """Efeméride, evento o fecha sugerida propia: su día es su día y no se mueve."""
    return bool(p.kind in CAP_EXEMPT_KINDS or p.event_date or p.recommended_date)

# A partir de cuántos días esperando en `pending_review` una entrada se considera
# que «se está pudriendo». Vive aquí, y no en el script del digest ni en el
# frontend, porque lo consumen los tres: el correo diario lo usa para el aviso y
# la API lo sirve al panel (`stale`) para que ambos digan LO MISMO. Duplicarlo en
# TypeScript era la forma segura de que dejaran de coincidir sin que nadie lo viera.
REVIEW_ROT_DAYS = 30

# Cuántas fichas con botones caben en el correo de revisión sin que sea un
# ladrillo. Lo que no cabe se nombra al pie: nunca desaparece en silencio.
MAX_REVIEW_EMAIL_ITEMS = 15

# Antelación mínima (días) para publicar una noticia de un evento ANTES de que
# ocurra. Una pieza "a futuro" debe salir con margen, no el mismo día.
EVENT_LEAD_DAYS = 3


def primer_dia_libre(db: Session, *, desde=None, horizonte_dias: int = 60):
    """El primer día, desde mañana, sin ninguna propuesta programada.

    Lo usa «Publicar tal cual» del correo de retenidas: la pieza que David da por buena
    sale cuanto antes sin quitarle el día a otra."""
    from app.db.models import ContentProposal

    hoy = desde or _now().date()
    ocupados = {
        d for (d,) in db.query(ContentProposal.scheduled_for)
        .filter(ContentProposal.status == "scheduled")
        .filter(ContentProposal.scheduled_for.isnot(None))
        .filter(ContentProposal.scheduled_for > hoy)
        .all()
    }
    for i in range(1, horizonte_dias + 1):
        dia = hoy + timedelta(days=i)
        if dia not in ocupados:
            return dia
    return hoy + timedelta(days=horizonte_dias + 1)


def recommended_from_event(event_date, today, *, lead_days: int = EVENT_LEAD_DAYS):
    """Fecha SUGERIDA de publicación para una noticia con `event_date` futura:
    `event_date − lead_days`, nunca antes de mañana. Devuelve None si el evento
    ya pasó o no hay fecha (no se sugiere nada; la caducidad se ocupa del resto)."""
    from datetime import date as _date
    from datetime import timedelta as _td

    if not event_date or not isinstance(event_date, _date):
        return None
    if event_date <= today:
        return None
    suggested = event_date - _td(days=lead_days)
    tomorrow = today + _td(days=1)
    return max(suggested, tomorrow)


def backfill_candidates(db: Session, today, *, exclude_ids=(), limit: int = 3) -> list:
    """Propuestas ADELANTABLES para tapar el hueco de un día que se quedó sin post.

    Solo lo ATEMPORAL: programadas a futuro, sin efeméride (`CAP_EXEMPT_KINDS`,
    que tienen día de calendario obligatorio) y sin `event_date` (una noticia con
    evento sale con su antelación calculada, `EVENT_LEAD_DAYS`; adelantarla la
    desvirtúa). Es el mismo «cubo 3» del auto-scheduler del panel.

    Las más próximas primero: se roba el hueco que menos futuro rompe. Adelantar
    NO gasta cap semanal — mueve una publicación, no la añade, y encima el día
    de hoy quedó libre al morir su propuesta.

    Se exige `body_md`: adelantar es sacar algo que YA estaba listo. Sin borrador
    habría que lanzar el motor profundo dentro del cron, que es lo más caro del
    camino y tarda minutos; eso no es adelantar, es improvisar.
    """
    from app.db.models import ContentProposal

    # Además de las programadas a futuro, las APROBADAS sin fecha que ya pasaron el
    # juicio al preparar: el 18-11-2026 había 39 aprobadas y «ninguna adelantable»,
    # porque solo se miraban las programadas. Va detrás de `BLOG_REPESCA_APROBADAS=1`:
    # en esa cola hay diez variantes de «La evolución musical…» y no puede salir
    # ninguna sola hasta que David la limpie.
    programadas = and_(ContentProposal.status == "scheduled",
                       ContentProposal.scheduled_for.isnot(None),
                       ContentProposal.scheduled_for > today)
    cond = programadas
    if os.environ.get("BLOG_REPESCA_APROBADAS") == "1":
        cond = or_(programadas, and_(ContentProposal.status == "approved",
                                     ContentProposal.scheduled_for.is_(None),
                                     ContentProposal.review_verdict == "pasa"))
    q = (
        db.query(ContentProposal).filter(cond)
        # Lo que el juez ya tumbó no tapa ningún hueco: se retendría otra vez.
        .filter(or_(ContentProposal.force_publish.is_(True),
                    ContentProposal.review_verdict.is_(None),
                    ContentProposal.review_verdict.notin_(VEREDICTOS_QUE_NO_SALEN)))
        .filter(ContentProposal.kind.notin_(CAP_EXEMPT_KINDS))
        .filter(ContentProposal.event_date.is_(None))
        .filter(ContentProposal.body_md.isnot(None))
        # Cinturón extra: una fecha sugerida propia (efeméride que no viaja en el
        # `kind`) también es fecha atada.
        .filter(or_(ContentProposal.recommended_date.is_(None),
                    ContentProposal.recommended_date == today))
    )
    if exclude_ids:
        q = q.filter(ContentProposal.id.notin_(list(exclude_ids)))
    # Primero lo que YA pasó el juicio: sale sin volver a tirar los dados del juez.
    ya_juzgada = case((ContentProposal.review_verdict == "pasa", 0), else_=1)
    return q.order_by(ya_juzgada, ContentProposal.scheduled_for.nulls_last(),
                      ContentProposal.review_score.desc().nulls_last(),
                      ContentProposal.id).limit(limit).all()


class PublishResult(TypedDict):
    action: str  # "published" | "scheduled" | "pending_review" | "rejected" (retirado)
    post_id: int
    scheduled_for: datetime | None
    # Por qué NO se publicó, cuando un gate lo retiene. Hasta que existieron, el
    # 409 del one-click y el del panel culpaban SIEMPRE al guard de citas con un
    # texto fijo: el 24-09-2026 se midió en prod un post que ese guard daba por
    # bueno (7 citas, 0 bloqueantes) y al que frenaba el gate de completitud. El
    # motivo solo vivía en el log, así que la pantalla mentía y no había forma de
    # saberlo desde fuera.
    blocked_by: NotRequired[str]   # "lyrics" | "rigor" | "completeness"
    reason: NotRequired[str]       # frase humana: qué verso, qué omisión


# --------------------------------------------------------------------------- #
# Núcleo: scheduler
# --------------------------------------------------------------------------- #
def _now() -> datetime:
    return datetime.now(UTC)


def _occupied_dates(db: Session, *, look_ahead_days: int = 60) -> list[datetime]:
    """Devuelve las fechas relevantes para calcular el cap.

    Incluye:
      - Publicados en los últimos 7+ días (necesario para ver si llenan ventana).
      - Scheduled futuros (porque cuentan al hueco que ocuparán).
    Excluye aniversarios — no cuentan contra el cap.
    """
    now = _now()
    horizon_past = now - timedelta(days=WINDOW_DAYS + 1)
    horizon_future = now + timedelta(days=look_ahead_days)

    rows = (
        db.query(Post.kind, Post.status, Post.published_at, Post.scheduled_for)
        .filter(
            or_(
                (Post.status == "published") & (Post.published_at >= horizon_past),
                (Post.status == "scheduled") & (Post.scheduled_for > now) & (Post.scheduled_for < horizon_future),
            )
        )
        .all()
    )
    dates: list[datetime] = []
    for kind, status, pub_at, sched_at in rows:
        if kind in CAP_EXEMPT_KINDS:
            continue
        dt = pub_at if status == "published" else sched_at
        if dt is not None:
            dates.append(dt)
    dates.sort()
    return dates


def _next_publish_slot(db: Session) -> datetime:
    """Primer instante a partir de `now()` donde, contando publicados y
    scheduled, la ventana de 7 días previos tiene `< WEEKLY_CAP` posts no
    exentos.
    """
    now = _now()
    dates = _occupied_dates(db)
    candidate = now

    # Avanza candidate iterativamente. Cada iteración salta al momento en que
    # el siguiente post deja la ventana de 7 días.
    for _ in range(50):  # cota de seguridad
        window_start = candidate - timedelta(days=WINDOW_DAYS)
        in_window = [d for d in dates if window_start < d <= candidate]
        if len(in_window) < WEEKLY_CAP:
            return candidate
        # Lleno. Avanza al momento en que sale el más antiguo de la ventana.
        oldest_in_window = min(in_window)
        candidate = oldest_in_window + timedelta(days=WINDOW_DAYS, minutes=1)

    # Fallback defensivo
    logger.warning("publishing._next_publish_slot saturó 50 iteraciones")
    return now + timedelta(days=WINDOW_DAYS)


# --------------------------------------------------------------------------- #
# Hooks post-publicación
# --------------------------------------------------------------------------- #
def revalidate_paths(paths: list[str], *, tags: list[str] | None = None,
                     layouts: list[str] | None = None) -> None:
    """Pide a Next.js que revalide estas rutas. No bloquea si falla.

    Cualquier ruta, no solo las del blog: desde que la web pública se sirve
    cacheada (ISR, 17-09-2026), una ficha SEO tocada en BD puede tardar en
    reflejarse, y quien acaba de aprobar un cambio y no lo ve lo da por roto.
    """
    if not paths and not layouts:
        return
    token = os.environ.get("REVALIDATE_TOKEN")
    if not token:
        logger.info("REVALIDATE_TOKEN no configurado, salto revalidate")
        return
    base = os.environ.get("WEB_INTERNAL_URL", "http://web:3000").rstrip("/")
    url = f"{base}/api/revalidate"
    payload: dict = {"paths": paths}
    if tags:
        payload["tags"] = tags
    # `["/"]` vacía la caché del sitio entero. OJO: el 12-11-2026 eso dejó en 404 las
    # rutas con `dynamicParams = false` hasta reiniciar el web. Mejor rutas concretas.
    if layouts:
        payload["layouts"] = layouts
    try:
        with httpx.Client(timeout=5.0) as client:
            resp = client.post(url, headers={"X-Revalidate-Token": token}, json=payload)
            resp.raise_for_status()
    except httpx.HTTPError as exc:
        logger.warning("Revalidate failed for %s: %s", ", ".join(paths), exc)


def _revalidate_next(slug: str) -> None:
    """Revalida /blog y /blog/{slug} tras publicar un post."""
    revalidate_paths(["/blog", f"/blog/{slug}"], tags=["posts"])


# --------------------------------------------------------------------------- #
# API pública
# --------------------------------------------------------------------------- #
def propose_for_review(
    db: Session, post: Post, *, notify: bool = True,
    blocked_by: str | None = None, reason: str | None = None,
) -> PublishResult:
    """Pone el post en `pending_review` y manda email al admin (si notify).

    También linkifica el `body_md` reemplazando la primera mención de cada
    entidad detectada por un link a su página local (si existe en el
    corpus) o a Wikidata. Esto se hace ANTES del primer commit para que
    el admin vea el contenido ya enlazado en el panel y en el mail.

    Idempotente: si ya está en pending_review, no rompe.
    """
    if post.status in {"published", "rejected"}:
        logger.info(
            "Post %s ya está en estado terminal (%s); no se propone",
            post.id, post.status,
        )
        return {
            "action": post.status,
            "post_id": post.id,
            "scheduled_for": None,
        }

    # Normalizar jerarquía de headings (H1→H2…) y enlazado interno automático
    # a todo el corpus (máx. 4 enlaces, los más relevantes).
    if post.body_md:
        from app.services.entity_resolver import (
            autolink_corpus,
            build_corpus_index,
            load_link_stats,
        )
        from app.services.text_sanitizer import normalize_headings
        new_body = normalize_headings(post.body_md) or post.body_md
        new_body = autolink_corpus(
            new_body, build_corpus_index(db), 
            link_stats=load_link_stats(),
        )
        # Después del autolink, no antes: el autolink también mete URLs (esas,
        # construidas desde la BD, pasan limpias) y lo que hay que cazar son las
        # que se inventó el LLM al escribir el cuerpo.
        from app.services.url_resolver import guard_internal_links

        _links = guard_internal_links(db, new_body)
        if _links.changed:
            logger.info("Post %s: enlaces internos → %s", post.id, _links.summary())
            new_body = _links.body_md
        if new_body != post.body_md:
            post.body_md = new_body
            logger.info("Post %s: headings normalizados + autolink corpus", post.id)

    # Retirada: el MISMO gate la vuelve a frenar y nadie ha tocado el cuerpo desde
    # el primer frenazo (editar limpia `review_blocked_*`). Volver a la cola solo
    # la mandaría otra vez en el correo, en bucle; criterio de David (09-10-2026):
    # si no se puede publicar, que desaparezca. No se borra nada: queda en
    # `rejected` con su motivo y se rescata editándola en el panel.
    if blocked_by and post.review_blocked_at and post.review_blocked_by == blocked_by:
        post.status = "rejected"
        post.scheduled_for = None
        post.review_blocked_reason = (
            f"retirado: frenado dos veces por el gate «{blocked_by}». {reason or ''}"
        ).strip()[:2000]
        db.commit()
        logger.warning("Post %s retirado: el gate %s lo frena por segunda vez",
                       post.id, blocked_by)
        return {"action": "rejected", "post_id": post.id, "scheduled_for": None,
                "blocked_by": blocked_by, "reason": post.review_blocked_reason}

    if post.status != "pending_review":
        post.status = "pending_review"
    # Por qué está retenido, para que lo vea quien abra el panel o el correo. Se
    # limpia solo en cuanto alguien toca el cuerpo (`admin.py`, PUT del post): el
    # motivo de ayer no describe el texto de hoy.
    if blocked_by:
        post.review_blocked_at = _now()
        post.review_blocked_reason = (reason or "")[:2000] or None
        post.review_blocked_by = blocked_by
    elif reason is None and blocked_by is None:
        # Entrada normal a revisión (no la retiene ningún gate): si traía un
        # bloqueo viejo, ya no aplica.
        post.review_blocked_at = None
        post.review_blocked_reason = None
        post.review_blocked_by = None
    # Y se le quita la fecha: si venía de `scheduled`, esa fecha ya no programa
    # nada (`flush_scheduled_due` solo mira los `scheduled`) pero el panel la
    # seguía pintando como si el post fuera a salir ese día. El desprogramado
    # manual del panel ya lo hacía; este camino se había quedado atrás.
    post.scheduled_for = None
    db.commit()
    db.refresh(post)

    if notify:
        notify_review_queue(db, post)

    out: PublishResult = {
        "action": "pending_review", "post_id": post.id, "scheduled_for": None,
    }
    if blocked_by:
        out["blocked_by"] = blocked_by
    if reason:
        out["reason"] = reason
    return out


def notify_review_queue(db: Session, post: Post | None = None) -> None:
    """Avisa al admin de la cola de revisión, con botones aprobar/rechazar.

    `post` es el que dispara el aviso y va el primero de la lista. Puede ser None:
    lo usan los scripts que crean posts EN LOTE, que avisan UNA vez al terminar en
    vez de mandar un correo por pieza (el correo ya es consolidado, así que ocho
    llamadas seguidas eran ocho correos casi idénticos). Si falla, log warning y
    ya: el post se queda en pending_review igualmente."""
    admin_email = os.environ.get("ADMIN_EMAIL")
    if not admin_email:
        logger.info("ADMIN_EMAIL no configurado, salto notify admin review")
        return

    site_url = os.environ.get("SITE_URL", "https://entreinteriores.com").rstrip("/")
    admin_panel_url = f"{site_url}/biblioteca/admin/blog"

    from app.services.auth import create_admin_action_token
    from app.services.email import (
        EmailError,
        render_admin_review_email,
        send_email,
    )

    # Los que llevan MÁS esperando, primero. Antes iba `desc()` con tope de 10 y
    # el efecto era un embudo que se atascaba solo: pasada la decena, los del
    # fondo no volvían a aparecer en ningún correo y solo eran alcanzables desde
    # el panel. El post que dispara este aviso va el primero, que es la novedad.
    todos = (
        db.query(Post)
        .filter(Post.status == "pending_review")
        .order_by(Post.created_at.asc())
        .all()
    )
    if not todos:
        return
    todos.sort(key=lambda x: (post is None or x.id != post.id, x.created_at))
    pendings = todos[:MAX_REVIEW_EMAIL_ITEMS]
    restantes = len(todos) - len(pendings)

    kind_label = {
        "editorial": "Editorial",
        "news": "Noticia",
        "anniversary": "Efeméride",
        "album-anniversary": "Aniversario de disco",
        "spotlight": "Spotlight",
        "evergreen": "Evergreen",
    }

    items = []
    for p in pendings:
        approve_token = create_admin_action_token(p.id, "approve")
        reject_token = create_admin_action_token(p.id, "reject")
        bloqueo = getattr(p, "review_blocked_reason", None)
        items.append({
            "title": p.title,
            "kind_label": kind_label.get(p.kind, p.kind),
            "excerpt": p.excerpt,
            "source_name": p.source_name,
            "source_url": p.source_url,
            "approve_url": f"{site_url}/api/public/admin-action?token={approve_token}",
            "reject_url": f"{site_url}/api/public/admin-action?token={reject_token}",
            # Una pieza retenida se corrige en su editor, no en el planificador.
            "admin_url": (f"{site_url}/biblioteca/admin/posts/{p.id}" if bloqueo
                          else f"{site_url}/biblioteca/admin/blog"),
            "blocked_reason": bloqueo,
        })

    nota = ""
    if restantes:
        nota = (f"Y {restantes} más esperando desde hace más tiempo. "
                "Están todas en el panel.")
    html, text = render_admin_review_email(items, admin_panel_url, nota)
    subject = (
        f"📰 Una entrada para revisar — «{pendings[0].title}»"
        if len(todos) == 1
        else f"📰 {len(todos)} entradas para revisar en Entre Interiores"
    )
    try:
        send_email(to=admin_email, subject=subject, html=html, text=text)
        logger.info("Admin review email enviado (%d de %d pendings)",
                    len(pendings), len(todos))
    except EmailError as exc:
        logger.warning("Admin review email failed: %s", exc)


# Nombre anterior, conservado porque los tests y los scripts viejos lo usan.
_notify_admin_review = notify_review_queue


# --------------------------------------------------------------------------- #
# Motivos de bloqueo: lo que el gate ya sabe, dicho en una frase
# --------------------------------------------------------------------------- #
def _motivo_citas(lr) -> str:
    """Qué verso retiene la pieza. El `LyricVerdict` ya trae el verso, la canción
    atribuida y la que sí lo contiene; hasta ahora solo se logueaba `summary()`
    («N citas · N bloqueantes»), que no dice qué corregir."""
    ofensores = lr.blocking + lr.to_review
    if not ofensores:
        return "una cita de letra no se puede verificar contra el corpus"
    v = ofensores[0]
    verso = (v.quote or "").strip().replace("\n", " ")
    if len(verso) > 140:
        verso = verso[:139] + "…"
    frase = f"el verso «{verso}»"
    if v.attributed_song:
        frase += f", atribuido a «{v.attributed_song}»"
    frase += f": {v.reason}" if v.reason else " no se verifica contra el corpus"
    if len(ofensores) > 1:
        frase += f" (y {len(ofensores) - 1} cita(s) más)"
    return frase


def _motivo_rigor(v) -> str:
    razones = "; ".join((v.reasons or [])[:3])
    return (f"el editor jefe lo rechaza (score {v.score})"
            + (f": {razones}" if razones else ""))


def _motivo_completitud(rep) -> str:
    """Solo lo que RETIENE la pieza. `rep.motivos` mezcla la omisión bloqueante
    con erratas de datos (un disco que falta), que no retienen nada: meterlas en
    el mensaje haría creer que hay que corregirlas para poder publicar."""
    return "; ".join(m for m in rep.motivos if "no menciona que Robe" in m) or \
        "; ".join(rep.motivos)


def gates_deterministas(db: Session, post: Post) -> tuple[str, str] | None:
    """Los dos gates sin LLM del tronco de publicación: `(gate, motivo)` si
    alguno retiene la pieza, None si pasa.

    Viven aparte para que el botón «programar» los pase AL PULSAR: antes
    programar solo cambiaba el estado, el frenazo llegaba a las 08:15 y la pieza
    volvía al correo sin que nadie supiera por qué (09-10-2026).

    - CITAS DE LETRA (BLOQUEANTE, NO evadible ni con force_publish): un verso
      inventado o una cita de canción sin letra verificable no se publica jamás.
    - COMPLETITUD sobre Robe: un texto puede estar impecable de forma y engañar
      por lo que calla — el caso que lo motiva recorría la discografía entera y
      no decía que Robe había muerto en diciembre de 2025. Va con reglas y no
      dentro del juez LLM a propósito: una omisión se ve con reglas, y el juez
      tiene varianza (tres pasadas dieron revise, reject y reject).
    """
    try:
        from app.services.lyric_guard import check_lyrics
        lr = check_lyrics(db, post.body_md or "")
        if lr.blocking or lr.to_review:
            logger.warning("CITAS retienen post %s (%s)", post.id, lr.summary())
            return "lyrics", _motivo_citas(lr)
    except Exception as exc:  # noqa: BLE001
        logger.warning("lyric-guard falló: %s", exc)
    # AÑO DE DISCO (BLOQUEANTE): «Disco» (AAAA) tiene que cuadrar con el
    # catálogo. «Iros todos a tomar por culo (1992)» salió el 09-10-2026.
    try:
        from app.services.fact_check import pares_disco_anio_falsos
        falsos = pares_disco_anio_falsos(db, post.body_md or "")
        if falsos:
            logger.warning("AÑO DE DISCO retiene post %s (%s)", post.id, "; ".join(falsos))
            return "facts", "año de disco falso: " + "; ".join(falsos[:3])
    except Exception as exc:  # noqa: BLE001
        logger.warning("disco-año falló: %s", exc)
    try:
        from app.services.sensitive_topics import revisar as revisar_sensible
        rep = revisar_sensible(
            db, kind=post.kind,
            subject=(post.target_keyword or post.title or "").strip(),
            body_md=post.body_md or "",
        )
        if rep.necesita_revision:
            logger.warning("COMPLETITUD retiene post %s (%s)", post.id, "; ".join(rep.motivos))
            return "completeness", _motivo_completitud(rep)
        if rep.hay_erratas:
            # Datos que corregir, no motivo para retener la pieza.
            logger.info("post %s publica con erratas de datos: %s",
                        post.id, "; ".join(rep.motivos))
    except Exception as exc:  # noqa: BLE001
        logger.warning("completitud falló: %s", exc)
    return None


def auto_publish_post(
    db: Session, post: Post, *, factcheck: bool = True, rigor: bool = True
) -> PublishResult:
    """Marca el post como publicado y revalida Next.js.

    NO manda email: la newsletter es un único digest semanal (cron dominical
    `send_newsletter`). Llamado:
      - Desde el endpoint admin (panel `/admin/posts/{id}/publish`).
      - Desde `/public/admin-action?token=...` (one-click desde email).
      - Desde materialize_proposals y flush_scheduled_due.

    `factcheck`: red de seguridad anti-alucinación común a TODOS los caminos de
    publicación (efeméride directa, aprobación manual, cron). Corrige errores de
    catálogo (canción↔álbum↔año) contra la BD, determinista y quirúrgico. Quien
    ya verificó antes (materialize_proposals) lo pasa en False para no repetir.

    `rigor`: gate editorial BLOQUEANTE (el "editor jefe"). Si la pieza es genérica/
    relleno y no se puede tensar, NO se publica: se enruta a `pending_review`. Quien
    ya lo corrió antes (materialize_proposals) lo pasa en False.

    Cuando un gate retiene la pieza se enruta con `notify=False`: el aviso ya salió
    cuando entró en la cola, y avisar aquí cerraba un BUCLE — el correo de revisión
    trae un botón «aprobar» que llama a esta función, así que cada clic sobre una
    pieza retenida generaba un correo idéntico al instante. Medido el 24-09-2026:
    un spotlight en cola devolvía correo nuevo en cada intento. Nada queda en
    silencio: el digest de las 09:15 firma por IDs de la cola y avisa igual. El
    motivo viaja en `blocked_by`/`reason` para que el 409 no tenga que adivinarlo.
    """
    if factcheck and post.body_md:
        try:
            from app.services.fact_check import check_body, correct_body
            # Para noticias activamos la capa web (el evento/protagonista no está
            # en el catálogo): así el camino de publicación manual también pasa
            # un control real, no solo el canónico de BD.
            rep = check_body(db, post.body_md, use_web=(post.kind == "news"))
            if rep.autofixes:
                fixed, skipped = correct_body(db, post.body_md, rep)
                if fixed and fixed != post.body_md:
                    post.body_md = fixed
                    db.flush()
                    logger.info(
                        "auto_publish: %d hecho(s) de catálogo corregido(s) en post %s",
                        len(rep.autofixes) - len(skipped), post.id,
                    )
        except Exception as exc:  # noqa: BLE001
            logger.warning("auto_publish fact-check falló: %s", exc)

    # Gate de FOCO para noticias: recorta la deriva temática (relleno sobre el
    # lugar/sede) antes de publicar. Best-effort: no bloquea, solo mejora.
    if factcheck and post.kind == "news" and post.body_md:
        try:
            from app.services.focus_check import check_focus
            subject = (post.target_keyword or post.title or "").strip()
            fr = check_focus(post.body_md, subject)
            if not fr.ok and fr.trimmed_body_md:
                post.body_md = fr.trimmed_body_md
                db.flush()
                logger.info("auto_publish: foco recortado en post %s (score %d)",
                            post.id, fr.score)
        except Exception as exc:  # noqa: BLE001
            logger.warning("auto_publish focus-check falló: %s", exc)

    # Embebe vídeos referenciados como enlace (URL desnuda → reproductor).
    if post.body_md:
        try:
            from app.services.text_sanitizer import embed_youtube_links
            emb = embed_youtube_links(post.body_md)
            if emb and emb != post.body_md:
                post.body_md = emb
                db.flush()
        except Exception as exc:  # noqa: BLE001
            logger.warning("auto_publish embed-youtube falló: %s", exc)

    # Gate de ENLACES INTERNOS (universal, NO bloqueante): una ruta inventada por
    # el LLM se reapunta a la real o se desenlaza. Va aquí, en el tronco común de
    # TODOS los caminos de publicación (efeméride, manual, cron), que es donde
    # están el resto de cortafuegos. Los cuatro que ya había miran el TEXTO;
    # este es el único que mira la URL.
    if post.body_md:
        from app.services.url_resolver import guard_internal_links

        _links = guard_internal_links(db, post.body_md)
        if _links.changed:
            logger.info("auto_publish: enlaces del post %s → %s",
                        post.id, _links.summary())
            post.body_md = _links.body_md
            db.flush()

    # Gate de RIGOR editorial (universal, BLOQUEANTE): si la pieza es genérica o
    # pura paja y no se puede salvar tensando, NO se publica → revisión humana.
    # El override del admin (`force_publish`) lo salta.
    if rigor and post.body_md and not getattr(post, "force_publish", False):
        try:
            from app.services.editorial_review import review as editorial_review
            subject = (post.target_keyword or post.title or "").strip()
            when = None
            if post.kind == "news" and post.event_date:
                when = "past" if post.event_date < _now().date() else "future"
            v = editorial_review(post.body_md, kind=post.kind, subject=subject, event_when=when)
            if v.verdict == "reject":
                logger.info("auto_publish: RIGOR rechaza post %s (score %d): %s",
                            post.id, v.score, "; ".join(v.reasons))
                return propose_for_review(db, post, notify=False,
                                          blocked_by="rigor",
                                          reason=_motivo_rigor(v))
            if v.verdict == "revise" and v.tightened_body_md:
                post.body_md = v.tightened_body_md
                db.flush()
                logger.info("auto_publish: RIGOR tensó post %s (score %d)", post.id, v.score)
        except Exception as exc:  # noqa: BLE001
            logger.warning("auto_publish rigor falló: %s", exc)

    # Gates de CITAS DE LETRA y de COMPLETITUD: deterministas, corren siempre
    # (independientes de factcheck/rigor). Ver `gates_deterministas`.
    if post.body_md:
        frenazo = gates_deterministas(db, post)
        if frenazo:
            gate, motivo = frenazo
            logger.warning("auto_publish: gate %s frena post %s → revisión", gate, post.id)
            return propose_for_review(db, post, notify=False, blocked_by=gate, reason=motivo)

    # Gate de RELEVANCIA de la IMAGEN hero (universal): una foto que no muestra al
    # sujeto NO llega a producción. Cortafuegos común a TODOS los caminos, incluidos
    # los que fijan el hero fuera de build_unique_hero (efeméride, scrape_news, admin
    # desde URL). Si falla, se REGENERA a imagen relevante (degrada a arte propio,
    # on-topic por construcción); si ni así hay imagen verificable, se publica SIN
    # imagen (mejor un post sin foto que con una foto equivocada).
    if post.hero_image_url:
        try:
            from app.services.hero_guard import verify_hero
            from app.services.hero_io import apply_hero, read_hero
            subject = (post.target_keyword or post.title or "").strip()
            verdict = verify_hero(read_hero(post), subject=subject, entities=post.entities or [])
            if not verdict.ok:
                logger.warning("auto_publish: HERO irrelevante en post %s (%s) → regenerando",
                               post.id, verdict.reason)
                from app.services.blog_hero import build_unique_hero, used_hero_urls
                used = used_hero_urls(db) - {post.hero_image_url}
                new_hero = build_unique_hero(
                    db, post.entities or [], subject, used=used, alt_label=post.title,
                )
                apply_hero(post, new_hero)  # verificado, o None → sin imagen
                db.flush()
        except Exception as exc:  # noqa: BLE001
            logger.warning("auto_publish hero-guard falló: %s", exc)

    if post.status != "published":
        post.status = "published"
        post.published_at = _now()
        post.scheduled_for = None
        db.flush()
    db.commit()
    db.refresh(post)

    _revalidate_next(post.slug)

    return {"action": "published", "post_id": post.id, "scheduled_for": None}


def schedule_or_publish(db: Session, post: Post) -> PublishResult:
    """DEPRECATED: alias de `propose_for_review`. Nada se publica automáticamente.

    Mantenido para compatibilidad con scripts/llamadores anteriores; nuevos
    usos deben llamar directamente a `propose_for_review`.
    """
    return propose_for_review(db, post)


def flush_scheduled_due(db: Session) -> dict[str, int]:
    """Publica todos los posts en estado `scheduled` cuyo `scheduled_for`
    ya pasó. Llamado por cron diario.
    """
    now = _now()
    due = (
        db.query(Post)
        .filter(Post.status == "scheduled")
        .filter(Post.scheduled_for.isnot(None))
        .filter(Post.scheduled_for <= now)
        .order_by(Post.scheduled_for)
        .all()
    )
    published = 0
    for post in due:
        # Re-check del cap antes de publicar (puede que se haya llenado por
        # otras vías mientras estaba encolado).
        seven_ago = now - timedelta(days=WINDOW_DAYS)
        cnt = (
            db.query(Post)
            .filter(Post.status == "published")
            .filter(Post.published_at >= seven_ago)
            .filter(~Post.kind.in_(CAP_EXEMPT_KINDS))
            .count()
        )
        if cnt >= WEEKLY_CAP:
            new_slot = _next_publish_slot(db)
            post.scheduled_for = new_slot
            db.commit()
            logger.info(
                "Post %s re-encolado a %s (cap saturado al despertar)",
                post.id, new_slot.isoformat(),
            )
            continue
        # Programar ES la aprobación de una persona: mismos gates que el botón
        # «publicar» (sin factcheck ni rigor, que son juicios LLM que ya hizo
        # quien programó). Con los de serie, el editor jefe tumbaba a las 08:15
        # lo que se había aprobado y el post volvía al correo, en bucle. Los
        # gates deterministas (citas, completitud) corren igual.
        res = auto_publish_post(db, post, factcheck=False, rigor=False)
        if res.get("action") == "published":
            published += 1
    return {"due": len(due), "published": published}
