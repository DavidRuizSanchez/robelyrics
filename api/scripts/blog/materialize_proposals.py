"""Materializa las propuestas programadas: cuando llega su `scheduled_for`,
crea el `Post` desde el borrador ya generado y lo publica.

Cron diario. Para cada `ContentProposal` con status='scheduled' y
`scheduled_for <= hoy`:
  1. Se asegura de que tenga borrador (`body_md`). Normalmente ya se generó al
     APROBARLA (`draft_generator.generate_proposal_draft`); si no, lo genera
     ahora como red de seguridad.
  2. Crea el `Post` copiando el borrador (cuerpo, foto, meta, entidades ya
     saneados y enlazados) y lo publica vía `auto_publish_post`.
  3. Marca la propuesta como `used` con `post_id`.

REPESCA DEL HUECO: si la propuesta del día muere en un gate (rigor, caducidad,
cita no veraz…), el día se quedaba SIN publicación y nadie lo repescaba. Ahora
se adelanta la siguiente propuesta ADELANTABLE de la cola —solo lo atemporal:
nunca una efeméride ni una noticia con `event_date`, que tienen su día atado—
hasta `BACKFILL_MAX` intentos. El tope es lo que impide que un día con el juez
duro se lleve por delante media cola.

Uso:
    python -m scripts.blog.materialize_proposals
    python -m scripts.blog.materialize_proposals --dry-run
    python -m scripts.blog.materialize_proposals --no-backfill
"""
from __future__ import annotations

import argparse
import logging
import re
import unicodedata
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import select

from app.db.models import ContentProposal, Post
from app.db.session import SessionLocal
from app.services.draft_generator import generate_proposal_draft
from app.services.editorial_review import review as editorial_review
from app.services.fact_check import check_body, correct_body
from app.services.focus_check import check_focus
from app.services.publishing import auto_publish_post, backfill_candidates, propose_for_review
from app.services.tributos_de_pago import promo_tributo_de_pago

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

# Cuántas propuestas se prueban como máximo para tapar el hueco de un día. Cada
# intento fallido DESCARTA su propuesta, así que el tope es el freno: sin él, un
# día con el gate exigente vaciaría la cola entera de una sentada.
BACKFILL_MAX = 3

# Hasta aquí, las noticias se redactaban SIN su artículo: los enlaces de Google
# News no se resolvían y `fetch_article_text` devolvía el banner de cookies de
# Google (arreglado en 825aebc, 22-09-2026). Un borrador de antes de esta fecha
# no se publica tal cual: se vuelve a escribir con el artículo delante. Así salió
# el cartel inventado de Flores Amarillas 2027 (post #65), escrito el 14-09 y
# publicado el 12-10 con el cuerpo de entonces.
NEWS_GROUNDING_SINCE = datetime(2026, 9, 23, tzinfo=UTC)


def _descartar(p: ContentProposal, motivo: str) -> None:
    """Descarta dejando rastro: el motivo y quién (antes solo iba en un correo)."""
    p.status = "discarded"
    p.discard_reason = motivo[:2000]
    p.discarded_by = "sistema"
    p.discarded_at = datetime.now(UTC)


def _retener(p: ContentProposal, bloquea: str, motivos: list[str], score: int | None) -> None:
    """La pieza no pasa hoy, pero NO se tira (David, 18-11-2026: que pase; retener es el
    último recurso). Vuelve a aprobadas sin fecha, con el motivo a la vista en el panel,
    y el hueco del día lo tapa la repesca."""
    p.status = "approved"
    p.scheduled_for = None
    p.review_verdict = "retenida"
    p.review_score = score
    from app.services.draft_generator import con_nota
    p.review_reasons = con_nota({"pasa": False, "bloquea": bloquea, "motivos": motivos[:6],
                                 "score": score, "faltan_datos": []},
                                getattr(p, "review_reasons", None))
    p.reviewed_at = datetime.now(UTC)


def _notify_admin(subject: str, text: str) -> None:
    """Aviso best-effort al admin (p.ej. publicación caducada cancelada)."""
    import os

    admin_email = os.getenv("ADMIN_EMAIL")
    if not admin_email:
        logger.info("ADMIN: %s — %s", subject, text)
        return
    try:
        from app.services.correo_marco import marco_texto
        from app.services.email import send_email
        send_email(to=admin_email, subject=subject,
                   html=marco_texto(text, titular=subject,
                                    etiqueta_superior="entre interiores · blog"),
                   text=text)
    except Exception as exc:  # noqa: BLE001
        logger.warning("aviso admin falló (%s); %s", exc, text)


def _build_chronicle(db, p: ContentProposal, today) -> dict | None:
    """Si el evento de `p` ya pasó, intenta reconstruir una CRÓNICA en pasado a
    partir de material web real. Devuelve el dict de `research_and_write` (modo
    crónica) o None si no hay material suficiente (→ se cancelará la publicación).

    Anti-invención: la generación en modo crónica pasa por la verificación
    factual contra el material; si el material no sostiene un relato, el cuerpo
    queda demasiado corto y se descarta (mejor cancelar que inventar lo ocurrido).
    """
    from app.services.news_research import research_and_write, web_research

    subject = (p.target_keyword or p.title or "").strip()
    year = p.event_date.year if p.event_date else today.year
    hits = web_research(f"crónica resumen qué pasó {subject} {year}", n=6)
    if len(hits) < 2:
        logger.info("  sin material de crónica para «%s»", subject)
        return None
    excerpt = "\n".join(f"- {h['title']}: {h['snippet']}" for h in hits)
    if p.body_md:
        excerpt += (
            "\n\nBORRADOR PREVIO (estaba en FUTURO; reconviértelo a crónica en "
            f"pasado, solo lo que el material confirme):\n{p.body_md[:2000]}"
        )
    rw = research_and_write(
        db=db, headline=p.title, source_excerpt=excerpt,
        matched_term=subject, today=today, tense="cronica",
    )
    if not rw.get("body_md") or len((rw["body_md"] or "").strip()) < 400:
        logger.info("  crónica insuficiente tras verificación para «%s»", subject)
        return None
    return rw


def _handle_expired(db, p: ContentProposal, today, *, dry_run: bool) -> str:
    """Evento ya pasado: reconvierte a crónica si hay material real, o cancela.
    Devuelve 'rewritten' | 'cancelled'."""
    logger.info("  ⏰ evento caducado (event_date %s < hoy %s)", p.event_date, today)
    if dry_run:
        return "rewritten"  # en dry-run no decidimos, solo informamos
    cron = _build_chronicle(db, p, today)
    if cron:
        p.title = (cron.get("title") or p.title)[:240]
        p.body_md = cron.get("body_md") or p.body_md
        p.excerpt = (cron.get("excerpt") or p.excerpt or "")[:200] or None
        if cron.get("meta_title"):
            p.meta_title = cron["meta_title"][:60]
        if cron.get("meta_description"):
            p.meta_description = cron["meta_description"][:155]
        db.commit()
        logger.info("  ↪ reconvertida a CRÓNICA en pasado")
        return "rewritten"
    # Sin crónica: no se publica nada caducado.
    _descartar(p, f"evento caducado ({p.event_date}) sin crónica posible")
    db.commit()
    _notify_admin(
        f"🗑 Publicación caducada cancelada: {p.title}",
        f"El evento (event_date {p.event_date}) ya pasó y no se encontró crónica. "
        f"La propuesta #{p.id} se ha descartado para no publicar algo obsoleto.",
    )
    logger.info("  ✗ cancelada (caducada sin crónica) — propuesta #%s descartada", p.id)
    return "cancelled"


def _slugify(text: str, max_len: int = 90) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    ascii_only = nfkd.encode("ascii", "ignore").decode("ascii")
    ascii_only = re.sub(r"[^a-zA-Z0-9]+", "-", ascii_only).strip("-").lower()
    return ascii_only[:max_len] or "post"


def _unique_slug(db, base: str) -> str:
    slug = base
    i = 2
    while db.execute(select(Post).where(Post.slug == slug)).scalar_one_or_none():
        slug = f"{base}-{i}"
        i += 1
    return slug


def _articulo_de_propuesta(db, p: ContentProposal) -> str:
    """El texto con el que se comprueba una noticia (`noticia_prep.articulo_de_propuesta`):
    el pegado en el alta por URL o el artículo re-descargado. Nunca el resumen del RSS."""
    from app.services.noticia_prep import articulo_de_propuesta

    return articulo_de_propuesta(db, p).texto


# Días que se aplaza una noticia cuyo artículo falla por algo PASAJERO (red, Google News
# que no resuelve a rachas) antes de darla por perdida. El 02-12-2026 la #574 se descartó
# para siempre por un fallo de un segundo.
MAX_DIAS_SIN_ARTICULO = 3


def _reescribir_noticia_vieja(db, p: ContentProposal, articulo: str, today) -> bool:
    """Vuelve a escribir con el motor actual una noticia redactada sin artículo."""
    from app.services.news_research import research_and_write

    created = p.created_at if p.created_at.tzinfo else p.created_at.replace(tzinfo=UTC)
    if created >= NEWS_GROUNDING_SINCE:
        return True
    logger.info("  ⚠ borrador de noticia anterior al %s → se reescribe con su artículo",
                NEWS_GROUNDING_SINCE.date())
    rw = research_and_write(
        db=db, headline=p.title, source_excerpt=articulo,
        matched_term=(p.target_keyword or p.title), today=today,
    )
    if not rw.get("is_relevant", True) or len((rw.get("body_md") or "").strip()) < 300:
        return False
    p.title = (rw.get("title") or p.title)[:240]
    p.body_md = rw["body_md"]
    p.excerpt = (rw.get("excerpt") or p.excerpt or "")[:200] or None
    if rw.get("meta_title"):
        p.meta_title = rw["meta_title"][:60]
    if rw.get("meta_description"):
        p.meta_description = rw["meta_description"][:155]
    db.commit()
    return True


def _materialize_one(db, p: ContentProposal, today) -> str:
    """Pasa UNA propuesta por toda la cascada de gates y, si los supera, la publica.

    Devuelve qué pasó con ella:
      'published'  → salió a la web.
      'review'     → se creó el Post pero espera al humano (hay email con botón).
      'discarded'  → murió en un gate; el hueco del día queda por tapar.
      'skipped'    → no se pudo ni intentar (sin borrador generable).
    """
    # 0. CADUCIDAD: si el evento de la noticia ya pasó, reconvertir a
    #    crónica (si hay material) o cancelar (no publicar nada obsoleto).
    caducada = bool(p.event_date and p.event_date < today)
    if caducada and _handle_expired(db, p, today, dry_run=False) == "cancelled":
        return "discarded"

    # 0b. UNA NOTICIA SE COMPRUEBA CON SU ARTÍCULO. Sin artículo no hay post (ni
    #     con force_publish: es veracidad, no gusto). Y un borrador escrito antes
    #     de que se pudieran leer los artículos se vuelve a escribir.
    fuente_noticia = ""
    reescrita_hoy = False
    if p.kind == "news":
        from app.services.noticia_prep import PASAJEROS, ultimo_estado

        fuente_noticia = _articulo_de_propuesta(db, p)
        estado = ultimo_estado(p.id) or "desconocido"
        rr = p.review_reasons if isinstance(p.review_reasons, dict) else {}
        fallos = int(rr.get("fallos_articulo") or 0)
        if not fuente_noticia and estado in PASAJEROS and fallos + 1 < MAX_DIAS_SIN_ARTICULO:
            # Pasajero: se aparta al día siguiente sin descartarla. Cuenta como caída de
            # hoy (la repesca tapa el hueco), no como pérdida de la pieza.
            p.review_reasons = {**rr, "fallos_articulo": fallos + 1}
            p.scheduled_for = today + timedelta(days=1)
            db.commit()
            logger.info("  ↷ artículo no disponible (%s, %d/%d): se reintenta mañana",
                        estado, fallos + 1, MAX_DIAS_SIN_ARTICULO)
            return "skipped"
        if not fuente_noticia:
            _descartar(p, "noticia sin artículo descargable ni texto pegado")
            db.commit()
            _notify_admin(
                f"🗑 Noticia sin artículo: {p.title}",
                f"La propuesta #{p.id} no tiene artículo descargable ({p.source_url}) "
                "ni texto pegado, así que no hay con qué comprobar lo que afirma. "
                "No se publica. Si el medio bloquea la descarga, el alta por URL "
                "del panel deja pegar el cuerpo del artículo.",
            )
            logger.info("  ✗ DESCARTADA: noticia sin artículo con el que comprobarla")
            return "discarded"
        # Lo que ya estaba en el banco antes del criterio de David (13-12-2026)
        # tampoco sale: un tributo que cobra entrada no se promociona. Con
        # force_publish manda la persona que lo ha forzado.
        motivo_tributo = None if p.force_publish else promo_tributo_de_pago(p.title, fuente_noticia)
        if motivo_tributo:
            _descartar(p, motivo_tributo)
            db.commit()
            logger.info("  ✗ DESCARTADA: %s", motivo_tributo)
            return "discarded"
        creada = p.created_at if p.created_at.tzinfo else p.created_at.replace(tzinfo=UTC)
        reescrita_hoy = creada < NEWS_GROUNDING_SINCE
        if not _reescribir_noticia_vieja(db, p, fuente_noticia, today):
            _descartar(p, "noticia vieja: la reescritura con su artículo no dio cuerpo")
            db.commit()
            _notify_admin(
                f"🗑 Noticia vieja sin cuerpo publicable: {p.title}",
                f"La propuesta #{p.id} se redactó antes del {NEWS_GROUNDING_SINCE.date()} "
                "sin leer su artículo, y al reescribirla con él no ha salido un cuerpo "
                "publicable. No se publica.",
            )
            logger.info("  ✗ DESCARTADA: la reescritura con el artículo no dio cuerpo")
            return "discarded"

    # 0c. NOTICIA SIN JUZGAR: se prepara ahora como se habría preparado días antes
    #     (`noticia_prep`: reescritura con su artículo si es del motor viejo, tres tiradas
    #     del juez con el artículo delante y hasta dos reescrituras con sus motivos).
    if p.kind == "news" and p.review_verdict is None and not p.force_publish and p.body_md:
        from app.services.blog_gates import JuezCaido
        from app.services.noticia_prep import preparar_noticia

        try:
            preparar_noticia(db, p, hoy=today, articulo=fuente_noticia,
                             ya_reescrita=reescrita_hoy)
            db.commit()
        except JuezCaido as exc:
            db.rollback()
            logger.warning("  juez caído al preparar la noticia (%s): sigue el camino de "
                           "siempre", exc)
        except Exception:  # noqa: BLE001 — si la preparación falla, el juez de siempre
            db.rollback()
            logger.exception("  falló la preparación de la noticia: sigue el camino de "
                             "siempre")
        # Si quedó retenida, la para el paso 1a como a cualquier pieza juzgada al preparar.

    # 1. Asegurar borrador (normalmente ya hecho al aprobar).
    if not p.body_md:
        logger.info("  sin borrador, generando ahora (red de seguridad)")
        if not generate_proposal_draft(db, p):
            logger.error("  no se pudo generar body para propuesta %s", p.id)
            return "skipped"

    # 1·pre. GUARD DE POLÍTICA NUEVA: nada que no haya pasado por el pipeline
    #   actual (scoring de engagement + motor profundo) se publica. La señal
    #   es `quality_tier`: si falta, la propuesta se generó con el motor viejo
    #   (one-shot flaco → "paja"). Se REGENERA antes de los gates. Las noticias
    #   conservan el cuerpo del scraper (no hay entidad que profundizar): solo
    #   se les backfillea el score. El override del admin lo salta.
    #   Una noticia que ya tiene veredicto no se vuelve a juzgar aquí: el juicio de
    #   `noticia_prep` la REESCRIBE si la cree del redactor viejo, y así el 03 y el
    #   04-12-2026 salieron textos distintos de los que David había aprobado.
    if not p.force_publish and p.quality_tier is None:
        logger.info("  ⚠ sin quality_tier (motor viejo) → regeneración con pipeline nuevo")
        if p.kind != "news":
            p.body_md = None  # fuerza cuerpo por el motor profundo
        ya_juzgada = p.kind == "news" and p.review_verdict is not None
        if not generate_proposal_draft(db, p, juzgar=not ya_juzgada):
            _notify_admin(
                f"⏸ No publicada (regen falló): {p.title}",
                f"La propuesta #{p.id} no tenía quality_tier (motor viejo) y la "
                "regeneración con el pipeline nuevo falló. NO se publica; requiere "
                "revisión manual para no sacar contenido flojo.",
            )
            logger.info("  ✗ regen falló → no se publica (propuesta #%s)", p.id)
            return "discarded"
        logger.info("  ↪ regenerada (tier %s)", p.quality_tier)

    # 1a. JUZGADA AL PREPARAR (plan del blog, 18-11-2026): la cascada ya corrió días
    #     antes (`draft_generator.juzgar_borrador`). Lo retenido no sale; lo que pasó no
    #     vuelve a tirar los dados del foco y del juez (tienen varianza medida). Citas,
    #     hechos y voz sí se vuelven a mirar abajo: son deterministas o baratos.
    if p.review_verdict in ("retenida", "para_tu_lectura") and not p.force_publish:
        motivos = (p.review_reasons or {}).get("motivos") or []
        _retener(p, (p.review_reasons or {}).get("bloquea") or "rigor", motivos, p.review_score)
        db.commit()
        logger.info("  ⏸ RETENIDA al preparar: %s", "; ".join(motivos)[:200])
        return "discarded"
    ya_juzgada = p.review_verdict == "pasa"

    # 1b. GATE DE FOCO: nada se publica desviado del tema (relleno sobre
    #     el lugar/sede/contexto ajeno). Si se puede recortar limpio, se
    #     recorta; si no, va a revisión humana.
    review_focus = False
    subject = (p.target_keyword or p.title or "").strip()
    # Ya juzgada, o publicada «tal cual» por una persona que la ha leído: el foco no
    # recorta el texto que se aprobó.
    # Tampoco en una noticia del redactor por historias: su cuerpo es el hecho y, debajo,
    # el contexto de casa. El foco tomaba «Otros reconocimientos a Robe» por desvío y lo
    # recortaba (medido el 23-11-2026 con el cuadro: foco 65, recorte de la sección).
    from app.services.news_research import NOTICIAS_POR_HISTORIAS
    por_historias = p.kind == "news" and NOTICIAS_POR_HISTORIAS.get()
    freport = (check_focus(p.body_md, subject)
               if not (ya_juzgada or p.force_publish or por_historias) else None)
    if freport is not None and not freport.ok:
        if freport.trimmed_body_md:
            p.body_md = freport.trimmed_body_md
            db.commit()
            logger.info("  foco: recortado (score %d, deriva: %s)",
                        freport.score, ", ".join(freport.drift_headings) or "—")
        else:
            review_focus = True
            logger.info("  foco BAJO (score %d) sin recorte limpio → revisión",
                        freport.score)

    # 1c. GATE DE RIGOR EDITORIAL: nada genérico/relleno se publica. Si se
    #     puede tensar, se tensa; si es flojo sin remedio (faltan HECHOS),
    #     se DESCARTA y se avisa (no se publica y punto). El override del
    #     admin (`force_publish`) lo salta — publica bajo su criterio.
    if p.force_publish:
        review_focus = False  # el admin fuerza: no bloquear por calidad
        logger.info("  ⚡ force_publish: se salta el gate de calidad")
    elif ya_juzgada:
        logger.info("  ✓ rigor ya juzgado al preparar (score %s)", p.review_score)
    else:
        when = None
        if p.event_date:
            when = "past" if p.event_date < today else "future"
        # Una noticia, con su artículo delante: sin él el juez no sabe qué datos trae.
        verdict = editorial_review(p.body_md, kind=p.kind, subject=subject,
                                   event_when=when, material=fuente_noticia[:4000] or None)
        if verdict.verdict == "reject":
            # Ya no se tira: vuelve a aprobadas con el motivo (la de «Destrozares» murió
            # aquí el 18-11-2026 sin reintento). Para el día cuenta como caída.
            _retener(p, "rigor", verdict.reasons, verdict.score)
            db.commit()
            _notify_admin(
                f"⏸ Retenida por rigor: {p.title}",
                f"La propuesta #{p.id} no llega hoy al listón editorial (score "
                f"{verdict.score}): {'; '.join(verdict.reasons) or 'genérica/relleno'}. "
                "No se publica, pero no se descarta: vuelve a aprobadas, con el motivo, "
                "en /biblioteca/admin/blog.",
            )
            logger.info("  ⏸ RETENIDA por rigor (score %d): %s",
                        verdict.score, "; ".join(verdict.reasons))
            return "discarded"
        if verdict.verdict == "revise" and verdict.tightened_body_md:
            p.body_md = verdict.tightened_body_md
            db.commit()
            logger.info("  rigor: tensado (score %d)", verdict.score)

    # 1d. Medios: embebe vídeos referenciados como enlace (URL desnuda).
    from app.services.text_sanitizer import embed_youtube_links
    embedded = embed_youtube_links(p.body_md)
    if embedded and embedded != p.body_md:
        p.body_md = embedded
        db.commit()

    # 2. Crear el Post copiando el borrador ya saneado/enlazado.
    slug = _unique_slug(db, _slugify(p.title))
    post = Post(
        slug=slug,
        kind=p.kind,
        status="draft",
        title=p.title[:240],
        excerpt=p.excerpt,
        body_md=p.body_md,
        meta_title=p.meta_title[:60] if p.meta_title else None,
        meta_description=p.meta_description[:155] if p.meta_description else None,
        target_keyword=p.target_keyword,
        target_keyword_slug=p.target_keyword_slug,
        content_key=p.content_key,
        source_url=p.source_url,
        source_name=p.source_name,
        hero_image_url=p.hero_image_url,
        hero_image_alt=p.hero_image_alt,
        hero_image_attribution=p.hero_image_attribution,
        hero_image_license=p.hero_image_license,
        hero_image_source_url=p.hero_image_source_url,
        entities=p.entities or [],
        event_date=p.event_date,
        video=p.video,
        videos=p.videos,
        engagement_score=p.engagement_score,
        quality_tier=p.quality_tier,
        force_publish=p.force_publish,
    )
    db.add(post)
    db.commit()
    db.refresh(post)

    # 3. GATE FACTUAL antes de publicar. Auto-corrige las contradicciones
    #    canónicas de BD (canción↔álbum↔año); si la verificación web
    #    detecta algo dudoso (to_review), el post NO se auto-publica: va a
    #    revisión humana. Solo lo que pasa LIMPIO se publica solo.
    # Con el MISMO material que el juicio al preparar (datos duros + material propio): sin
    # él, un dato de la casa que la web no encuentra («n.º 1 sus dos primeras semanas»)
    # mandaba a revisión una pieza que el juicio previo ya había dado por buena (19-11-2026).
    casa_noticia = ""
    try:
        from app.services.draft_generator import hechos_de_propuesta, material_propio_de_propuesta
        # En una noticia, también su artículo (o el texto pegado): es la fuente con la
        # que se escribió, y sin él «un valor postal de 5 euros» iba a la web.
        # Y el material de casa con el que se le dio contexto (fichas y noticias ya
        # publicadas): se reúne igual que al escribirla.
        if fuente_noticia:
            from app.services.news_research import material_de_casa
            casa_noticia = material_de_casa(db, f"{post.title}\n{fuente_noticia[:6000]}")
        material_dia_d = "\n\n".join(x for x in (fuente_noticia, casa_noticia,
                                                   hechos_de_propuesta(db, p),
                                                   material_propio_de_propuesta(db, p)) if x)
    except Exception:  # noqa: BLE001 — sin material, la web como siempre
        logger.exception("  no se pudo reunir el material de la propuesta %s", p.id)
        material_dia_d = ""
    # La canción y su letra, como al preparar: sin ellas, «"El patio de mi casa" aparece en
    # la canción» volvía a quedar sin confirmar el día D (#678, 22-12-2026).
    try:
        from app.services.draft_generator import cancion_de, letra_de
        cancion_dia_d, letra_dia_d = cancion_de(db, p), letra_de(db, p)
    except Exception:  # noqa: BLE001 — sin ellas, el fact-check como antes
        cancion_dia_d, letra_dia_d = "", ""
    report = check_body(db, post.body_md, use_web=True, material=material_dia_d,
                        cancion=cancion_dia_d, letra=letra_dia_d)
    skipped: list = []
    if report.autofixes:
        fixed, skipped = correct_body(db, post.body_md, report)
        if fixed and fixed != post.body_md:
            post.body_md = fixed
            db.commit()
            db.refresh(post)
            logger.info("  fact-check: %d hecho(s) corregido(s) contra BD",
                        len(report.autofixes) - len(skipped))

    # 3b. GATE DE CITAS DE LETRA (determinista, BLOQUEANTE, NO evadible ni
    #     con force_publish): un verso inventado o una cita de una canción
    #     sin letra verificable en el corpus NO se publica JAMÁS. La zona
    #     gris (coincidencia parcial / posible misatribución) va a revisión.
    from app.services.lyric_guard import check_lyrics
    lyric_report = check_lyrics(db, post.body_md)
    if lyric_report.blocking:
        db.delete(post)
        _descartar(p, "cita de letra no veraz: " + "; ".join(
            f"«{v.quote[:60]}» → {v.reason}" for v in lyric_report.blocking)[:1500])
        db.commit()
        detalle = "; ".join(f"«{v.quote[:60]}» → {v.reason}"
                            for v in lyric_report.blocking)
        _notify_admin(
            f"🗑 Descartada por CITA NO VERAZ: {p.title}",
            f"La propuesta #{p.id} cita versos que no existen en la letra real "
            f"(o de una canción sin letra verificable): {detalle}. No se publica "
            "(regla de veracidad, no evadible ni con force_publish).",
        )
        logger.info("  ✗ DESCARTADA por citas no veraces: %s", detalle)
        return "discarded"

    # A revisión humana si la web detecta algo dudoso (to_review), si algún
    # hecho refutado no se pudo corregir limpio (skipped → reformular), si
    # una cita de letra queda en zona gris, o si el gate de FOCO marcó deriva.
    # La VERACIDAD (datos + citas) NO es evadible por force_publish: siempre
    # va a revisión humana. force_publish solo salta rigor/foco (gustos).
    needs_review = report.to_review + skipped
    lyric_review = lyric_report.to_review
    # 3c. La voz es nuestra (criterio de David, 19-10-2026): un post que nombra a
    #     un analista, un blog o el medio del que sale la noticia no se publica
    #     solo. No se borra la frase a ciegas: en una noticia, «según X, el
    #     concierto será el 5 de junio» se llevaría el dato por delante.
    from app.services.source_guard import fuentes_nombradas, nombres_de_fuentes
    fuentes = fuentes_nombradas(post.body_md, nombres_de_fuentes(db))
    # 3d. Lo que la noticia no dice no se afirma (post #65, 12-10-2026). Va a
    #     revisión, no se recorta solo: aquí ya hay un post y lo decide una persona.
    grounding = None
    if p.kind == "news":
        from app.services import source_grounding
        from app.services.news_research import entity_dossiers, noticias_de_casa
        # Lo propio (fichas, formación, créditos, y las noticias que ya publicamos, que
        # dan el contexto) se puede nombrar aunque la noticia no lo traiga; lo que no
        # vale es ponerlo en un cartel. Con el material de casa entero, que es de donde
        # sale el contexto: sin la lista de reconocimientos, «Teatro de Rojas de Toledo»
        # mandaba a revisión la noticia del cuadro (medido el 23-11-2026).
        try:
            propio = "\n\n".join([
                entity_dossiers(db, " ".join([p.title or "", fuente_noticia[:4000]])),
                casa_noticia, noticias_de_casa(db)])
        except Exception as exc:  # noqa: BLE001 — sin dossier, más estricto, no menos
            logger.warning("  dossier para la noticia falló (%s): se comprueba sin él", exc)
            db.rollback()
            propio = ""
        # Con el año que el artículo determina sin escribirlo («sábado 15 de mayo»), o
        # la frase que lo lleva se toma por no dicha.
        from app.services.historias_disco import anios_de_fechas, nota_de_fechas
        nota = nota_de_fechas(anios_de_fechas(f"{p.title}\n{fuente_noticia}", today))
        grounding = source_grounding.revisar(
            post.body_md, f"{nota}\n\n{fuente_noticia}".strip(),
            casa=source_grounding.nombres_de_casa(db), propio=propio or "",
        )
        if grounding.ok:
            grounding = None
        else:
            logger.info("  noticia REVISAR: %s", grounding.motivo())
    if needs_review or lyric_review or review_focus or fuentes or grounding:
        for v in needs_review:
            logger.info("  fact-check REVISAR: %s · %s", v.claim.type, v.claim.subject)
        for v in lyric_review:
            logger.info("  cita REVISAR: «%s» · %s", v.quote[:50], v.reason)
        if review_focus:
            logger.info("  foco REVISAR: deriva no recortable")
        if lyric_review:
            # Con el motivo: el gate de citas vuelve a correr al aprobar, así que
            # el correo tiene que ofrecer «corregir», no un «aprobar» que no
            # puede funcionar. Sin `blocked_by` se borraba el motivo.
            from app.services.publishing import _motivo_citas
            propose_for_review(db, post, blocked_by="lyrics",
                               reason=_motivo_citas(lyric_report))
        elif grounding:
            propose_for_review(db, post, blocked_by="noticia", reason=grounding.motivo())
        elif fuentes:
            propose_for_review(
                db, post, blocked_by="fuentes",
                reason="Nombra fuentes externas (la voz es nuestra; solo Robe se cita "
                       "con su medio): " + " · ".join(f"«{f[:90]}»" for f, _ in fuentes[:3]))
        else:
            propose_for_review(db, post)
        p.status = "used"
        p.post_id = post.id
        db.commit()
        logger.info("  ⚠ a revisión humana (%d dato(s), %d cita(s)%s): /blog/%s",
                    len(needs_review), len(lyric_review),
                    ", +foco" if review_focus else "", slug)
        return "review"

    # 4. Limpio → publicar (revalidate de Next; el email es el digest dominical).
    #    factcheck=False y rigor=False: los gates de arriba ya verificaron
    #    (capa web + foco + rigor editorial); no repetir.
    auto_publish_post(db, post, factcheck=False, rigor=False)
    p.status = "used"
    p.post_id = post.id
    db.commit()
    logger.info("  ✓ publicado como /blog/%s", slug)
    return "published"


def _cola_de_aprobacion(db) -> str:
    """Coletilla con lo que espera un clic. Un día sin post casi nunca es solo el
    de hoy: si hay piezas en `pending_review`, el post del día está a un botón.
    """
    n = db.query(Post.id).filter(Post.status == "pending_review").count()
    if not n:
        return ""
    return (f"\n\nOjo: hay {n} post(s) esperando tu aprobación en "
            "/biblioteca/admin/blog. Aprobar uno tapa el día al instante.")


def _backfill(db, today, caidas: list[ContentProposal]) -> str:
    """Tapa el hueco del día adelantando la siguiente propuesta ADELANTABLE.

    Solo se llama cuando lo programado para hoy murió del todo. Cada candidato
    pasa por los MISMOS gates: si también lo tumban, se descarta igual que en su
    día y se prueba el siguiente, hasta `BACKFILL_MAX`. Devuelve el resultado del
    que cubrió el hueco, o 'none' si el día se queda sin post.
    """
    perdidas = "; ".join(f"«{c.title}» (#{c.id}, {_que_paso(c)})" for c in caidas)
    # Se piden de más: una noticia sin artículo se salta sin gastar intento.
    candidatos = backfill_candidates(db, today, limit=BACKFILL_MAX * 3)
    if not candidatos:
        logger.info("Repesca: no hay ninguna propuesta adelantable en la cola")
        _notify_admin(
            "⚠️ Hoy no se publica (sin recambio en la cola)",
            f"Lo programado para hoy se cayó: {perdidas}. No queda ninguna propuesta "
            "ADELANTABLE con la que taparlo (las que hay son efemérides o tienen "
            "fecha de evento, y esas no se adelantan). Hoy el blog no publica."
            + _cola_de_aprobacion(db),
        )
        return "none"

    logger.info("Repesca: %d candidato(s) adelantable(s)", len(candidatos))
    probados: list[str] = []
    saltadas: list[str] = []
    for cand in candidatos:
        if len(probados) >= BACKFILL_MAX:
            break
        origen = cand.scheduled_for
        if cand.kind == "news" and not cand.force_publish and not _articulo_de_propuesta(db, cand):
            # Sin artículo, `_materialize_one` la DESCARTARÍA y gastaría el intento: así
            # murió la #568 el 01-12-2026. Se queda en su sitio y el aviso lo cuenta.
            logger.info("[news] %s: sin artículo descargable, no se adelanta", cand.title)
            saltadas.append(f"«{cand.title}» (#{cand.id}, del {origen}): noticia sin artículo "
                            "descargable; pega el texto en el panel o no saldrá en su día")
            continue
        logger.info("[%s] %s (programada %s → ADELANTADA a hoy)",
                    cand.kind, cand.title, origen)
        # La fecha se mueve ANTES de materializar: así queda la traza del día en
        # que salió de verdad. Su hueco futuro se queda libre; recolocarlo es
        # cosa del panel, no de este cron.
        cand.scheduled_for = today
        cand.status = "scheduled"  # una aprobada sin fecha también puede tapar el hueco
        db.commit()
        resultado = _materialize_one(db, cand, today)
        probados.append(f"«{cand.title}» (#{cand.id}, era del {origen}) → "
                        f"{resultado if resultado in ('published', 'review') else _que_paso(cand)}")
        if resultado in ("published", "review"):
            _notify_admin(
                f"✅ Hueco cubierto: se adelantó «{cand.title}»",
                f"Lo programado para hoy se cayó: {perdidas}.\n\n"
                f"En su lugar se ha adelantado «{cand.title}» (#{cand.id}), que estaba "
                f"programada para el {origen}. Resultado: {resultado}"
                + ("  (esperando tu aprobación)." if resultado == "review" else "  (publicada).")
                + f"\n\nSu hueco del {origen} queda libre en el calendario."
                + (_cola_de_aprobacion(db) if resultado == "review" else ""),
            )
            return resultado

    detalle = "\n".join(f"- {t}" for t in probados) or "- (ninguna se pudo probar)"
    extra = ("\n\nSaltadas sin gastar intento:\n" + "\n".join(f"- {t}" for t in saltadas)
             if saltadas else "")
    logger.info("Repesca agotada: %d candidato(s) probado(s), ninguno pasó", len(probados))
    _notify_admin(
        f"⚠️ Hoy no se publica ({len(probados)} recambio(s) probado(s))",
        f"Lo programado para hoy se cayó: {perdidas}.\n\n"
        f"Se intentó taparlo con {len(probados)} propuesta(s) de la cola y ninguna "
        f"pasó los gates:\n{detalle}{extra}\n\nTope por run: {BACKFILL_MAX}."
        + _cola_de_aprobacion(db),
    )
    return "none"


def _que_paso(p: ContentProposal) -> str:
    """Lo que de verdad le pasó a una pieza caída, con su motivo. El correo decía
    «discarded» de todas, y dos de las tres del 01-12-2026 seguían vivas (retenidas)."""
    if p.status == "discarded":
        return f"descartada: {(p.discard_reason or 'sin motivo')[:200]}"
    if p.review_verdict in ("retenida", "para_tu_lectura"):
        rr = p.review_reasons if isinstance(p.review_reasons, dict) else {}
        motivo = "; ".join(rr.get("motivos") or [])[:200] or "sin motivo"
        nota = f", nota {p.review_score}" if p.review_score is not None else ""
        return (f"retenida por {rr.get('bloquea') or 'el juez'}{nota}, vuelve a aprobadas "
                f"sin fecha: {motivo}")
    return p.status


def _publicado_hoy(db, today) -> bool:
    """¿Ha salido YA algún post hoy, por el camino que sea?

    El cron de efemérides (`publish_anniversary`) publica por su cuenta, y una
    segunda pasada de este mismo script tampoco debe sumar. Sin esto, la repesca
    podría poner un segundo post encima del que ya salió.
    """
    inicio = datetime.combine(today, time.min, tzinfo=UTC)
    return (
        db.query(Post.id)
        .filter(Post.status == "published")
        .filter(Post.published_at >= inicio)
        .first()
        is not None
    )


def run(db, today, *, dry_run: bool = False, backfill: bool = True) -> dict:
    """Materializa lo programado para hoy y, si el día se queda sin post, repesca.

    Separado de `main()` para poder probarlo con una sesión de test.
    """
    due = (
        db.query(ContentProposal)
        .filter(ContentProposal.status == "scheduled")
        .filter(ContentProposal.scheduled_for.isnot(None))
        .filter(ContentProposal.scheduled_for <= today)
        .order_by(ContentProposal.scheduled_for)
        .all()
    )
    logger.info("Propuestas a materializar hoy: %d", len(due))

    if dry_run:
        for p in due:
            logger.info("[%s] %s (programada %s)", p.kind, p.title, p.scheduled_for)
            if p.event_date and p.event_date < today:
                logger.info("  ⏰ [dry-run] evento caducado (%s)", p.event_date)
        if backfill:
            for cand in backfill_candidates(db, today, limit=BACKFILL_MAX):
                logger.info("  [dry-run] recambio disponible: [%s] %s (del %s)",
                            cand.kind, cand.title, cand.scheduled_for)
        return {"due": len(due), "dry_run": True}

    caidas: list[ContentProposal] = []
    cubierto = False
    for p in due:
        logger.info("[%s] %s (programada %s)", p.kind, p.title, p.scheduled_for)
        resultado = _materialize_one(db, p, today)
        if resultado in ("published", "review"):
            cubierto = True
        else:
            caidas.append(p)

    # REPESCA: el día solo se tapa si NADA salió y algo se cayó. Si lo de hoy está
    # esperando aprobación humana, no se adelanta nada: el post existe y sacar otro
    # encima publicaría dos. Si hoy no tocaba publicar, tampoco se inventa un día.
    repesca = "off"
    if backfill and not cubierto and caidas:
        if _publicado_hoy(db, today):
            logger.info("Repesca: hoy ya hay un post publicado por otra vía, no se adelanta nada")
            repesca = "ya_publicado"
        else:
            repesca = _backfill(db, today, caidas)

    return {"due": len(due), "caidas": len(caidas), "cubierto": cubierto, "repesca": repesca}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-backfill", action="store_true",
                        help="no adelantar nada si el post del día se cae")
    args = parser.parse_args()

    with SessionLocal() as db:
        run(db, date.today(), dry_run=args.dry_run, backfill=not args.no_backfill)


if __name__ == "__main__":
    main()
