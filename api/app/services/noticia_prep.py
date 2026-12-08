"""Una noticia se juzga y se reescribe ANTES de su día, como el resto del blog.

Hasta el 02-12-2026 las noticias no pasaban por `juzgar_borrador`: llegaban al día D sin
veredicto y allí las juzgaba UNA sola tirada del juez, sin su artículo delante, sin voto
por mayoría y sin reescritura. Lo que tumbaba se quedaba retenido para siempre. Ese día
cayeron «El rey de la baraja» (#564) y la del Pleno Infantil de Cáceres (#567), y otra
(#574) se descartó porque Google News falló al resolver su enlace un segundo después de
haberlo resuelto bien.

Aquí cada noticia, con días de margen:

1. Baja su artículo (o el texto pegado en el panel), con un reintento si el fallo es
   pasajero. Sin artículo no se juzga: decide el día D (`materialize_proposals`).
2. Si la escribió el motor de antes del redactor por historias, se reescribe con él.
3. Pasa la cascada de siempre (`blog_gates.cascada_en_seco`) con el ARTÍCULO como
   material del juez y lo de casa para comprobar hechos.
4. Si no pasa por estilo, se reescribe con los motivos del juez delante, hasta
   `MAX_REESCRITURAS_NOTICIA` veces. Aquí, a diferencia de otras piezas, sí van los
   motivos que piden un dato: el artículo está delante y el dato está en él.

El veredicto se guarda igual que en `juzgar_borrador`. Las guardas de verdad del día D
(`source_grounding`, citas, fuentes, fact_check, gate final) no cambian.
"""
from __future__ import annotations

import logging
import re
import time
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, date, datetime

logger = logging.getLogger(__name__)

# El redactor por historias se encendió en prod el 23-11-2026 (`BLOG_NOTICIAS_HISTORIAS`).
# Lo creado hasta ese día lo escribió el motor de secciones: «## Quién es Nacho Nava»,
# fechas relativas, confesiones. Se reescribe antes de juzgarlo.
NOTICIAS_HISTORIAS_DESDE = datetime(2026, 11, 24, tzinfo=UTC)

MAX_REESCRITURAS_NOTICIA = 2

# Lo que se reescribe con los motivos del juez delante. «facts» no: reescribir para
# esquivar una comprobación de hechos es enseñar a esquivarla.
_REESCRIBIBLE = ("rigor", "completeness", "fuentes")

# Estados de `article_extract` que pueden arreglarse solos. `unresolved` está aquí aunque
# `article_extract` lo dé por definitivo: el 02-12-2026 el mismo enlace de Google News se
# resolvió a las 08:01:05 y falló a las 08:01:06. Google falla a rachas.
PASAJEROS = {"unreachable", "unresolved", "no_extractor"}

# Lo que el juez pide arreglar, para el redactor por historias.
CORRECCIONES_NOTICIA: ContextVar[str] = ContextVar("CORRECCIONES_NOTICIA", default="")

# Fechas relativas: en una noticia que se lee días después, «este viernes» no dice cuándo.
_FECHA_RELATIVA = re.compile(
    r"\b(?:este|esta|el pasado|la pasada|el próximo|la próxima|el último)\s+"
    r"(?:lunes|martes|miércoles|jueves|viernes|sábado|domingo|fin de semana|semana|mes)\b"
    r"|\b(?:ayer|anteayer|antes de ayer|pasado mañana)\b"
    r"|\b(?:la semana pasada|la semana que viene|el mes pasado|el mes que viene)\b",
    re.IGNORECASE,
)
_CITA = re.compile(r"«[^»]*»")


def fechas_relativas(texto: str) -> list[str]:
    """Las fechas relativas del texto, sin contar lo que va citado entre «»."""
    fuera = _CITA.sub(" ", texto or "")
    return [m.group(0) for m in _FECHA_RELATIVA.finditer(fuera)]


# El estado de la última descarga de cada propuesta, para quien solo recibe el texto
# (`materialize_proposals._articulo_de_propuesta`) y necesita saber si el fallo es pasajero.
_ULTIMO_ESTADO: dict[int, str] = {}


def ultimo_estado(proposal_id) -> str | None:
    return _ULTIMO_ESTADO.get(proposal_id)


@dataclass(frozen=True)
class Articulo:
    texto: str
    estado: str          # "ok", "pegado" o el estado de `article_extract`
    url: str = ""        # la URL real del artículo (resuelto el enlace de Google News)
    enlaces: tuple = ()  # los enlaces que salen de su página (`ficha_evento`)

    @property
    def pasajero(self) -> bool:
        return not self.texto and self.estado in PASAJEROS


def articulo_de_propuesta(db, p, *, intentos: int = 2, pausa_s: float = 3.0) -> Articulo:
    """El texto con el que se comprueba una noticia: el pegado en el alta por URL o,
    si no, el artículo descargado. Nunca el resumen del RSS ni el titular."""
    from sqlalchemy import select

    from app.db.models import UrlIngestJob
    from app.services.article_extract import fetch_article
    from app.services.noticia_ampliada import bloque

    # Lo comprobado fuera del artículo va DELANTE (`noticia_ampliada`): así lo ven el
    # redactor y todas las guardas, y ningún recorte de [:4000] se lo lleva.
    def con_ampliacion(texto: str, ficha: str = "") -> str:
        return "\n\n".join(x for x in (ficha, bloque(getattr(p, "ampliacion", None)), texto)
                           if x and x.strip())

    pegado = db.execute(
        select(UrlIngestJob.body_text)
        .where(UrlIngestJob.proposal_id == p.id, UrlIngestJob.body_text.is_not(None))
        .order_by(UrlIngestJob.id.desc()).limit(1)
    ).scalar_one_or_none()
    if pegado and pegado.strip():
        _ULTIMO_ESTADO[p.id] = "pegado"
        return Articulo(con_ampliacion(pegado), "pegado")
    if not p.source_url:
        _ULTIMO_ESTADO[p.id] = "unreachable"
        return Articulo("", "unreachable")
    estado = "unreachable"
    for i in range(max(1, intentos)):
        try:
            r = fetch_article(p.source_url)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[noticia] no se pudo bajar %s: %s", p.source_url[:80], exc)
            r = None
        if r is not None and r.ok and r.text:
            _ULTIMO_ESTADO[p.id] = "ok"
            # La ficha del evento de la propia página (fecha, lugar, precio), que el
            # cuerpo no lleva: la #618 se tumbó por no decir cuándo ni dónde, y su página
            # lo decía (`ficha_evento`).
            return Articulo(con_ampliacion(r.text, r.ficha), "ok", r.final_url or "",
                            r.enlaces)
        estado = r.status if r is not None else "unreachable"
        if estado not in PASAJEROS:
            break
        if i + 1 < intentos:
            time.sleep(pausa_s)
    logger.info("[noticia] #%s sin artículo (%s): %s", p.id, estado, (p.source_url or "")[:80])
    _ULTIMO_ESTADO[p.id] = estado
    return Articulo("", estado)


def _redactor_viejo(p) -> bool:
    rr = p.review_reasons if isinstance(p.review_reasons, dict) else {}
    if rr.get("redactor") == "historias":
        return False
    creada = p.created_at
    if creada is None:
        return False
    if creada.tzinfo is None:
        creada = creada.replace(tzinfo=UTC)
    return creada < NOTICIAS_HISTORIAS_DESDE


_CAMPOS = ("title", "excerpt", "body_md", "meta_title", "meta_description")


def _reescribir(db, p, articulo: str, correcciones: str = "", *, hoy: date | None = None) -> bool:
    """Escribe la noticia de nuevo con su artículo. False si no sale un cuerpo publicable
    (entonces la propuesta queda como estaba)."""
    from app.services.news_research import research_and_write

    token = CORRECCIONES_NOTICIA.set(correcciones[:1500])
    try:
        rw = research_and_write(db=db, headline=p.title, source_excerpt=articulo,
                                matched_term=(p.target_keyword or p.title),
                                today=hoy or date.today())
    finally:
        CORRECCIONES_NOTICIA.reset(token)
    cuerpo = (rw.get("body_md") or "").strip()
    if not rw.get("is_relevant", True) or len(cuerpo) < 300:
        logger.info("[noticia] #%s: la reescritura no dio cuerpo (%s)", p.id,
                    rw.get("motivo") or f"{len(cuerpo)} caracteres")
        return False
    p.title = (rw.get("title") or p.title)[:240]
    p.body_md = cuerpo
    p.excerpt = (rw.get("excerpt") or p.excerpt or "")[:200] or None
    if rw.get("meta_title"):
        p.meta_title = rw["meta_title"][:60]
    if rw.get("meta_description"):
        p.meta_description = rw["meta_description"][:155]
    return True


def _juzgar(db, p, articulo: str):
    from app.services.blog_gates import Juicio, cascada_en_seco
    from app.services.historias_disco import anios_de_fechas, nota_de_fechas
    from app.services.news_research import NOTICIAS_POR_HISTORIAS, material_de_casa

    por_historias = bool(NOTICIAS_POR_HISTORIAS.get())
    casa = material_de_casa(db, f"{p.title}\n{articulo[:6000]}")
    # El año que el artículo fija sin escribirlo («el próximo sábado, 26 de diciembre»),
    # delante, como hace el día D: sin la nota, la comprobación de hechos daba por «sin
    # confirmar» el 2026 de «Sinfónico Extremo» (#589, 02-12-2026).
    nota = nota_de_fechas(anios_de_fechas(f"{p.title}\n{articulo}", date.today()))
    juicio = cascada_en_seco(
        db, kind="news", subject=(p.target_keyword or p.title or "").strip(),
        title=p.title or "", body_md=p.body_md or "",
        hard_facts=f"{nota}\n\n{articulo}".strip()[:4000],
        material_propio=casa, tensar=not por_historias, foco=not por_historias)
    relativas = fechas_relativas(juicio.cuerpo or p.body_md or "")
    if relativas:
        motivo = (f"fecha relativa «{relativas[0]}»: pon el día exacto si el artículo deja "
                  "saberlo; si no, quita la referencia")
        if juicio.pasa:
            return Juicio(False, "rigor", [motivo], juicio.score, juicio.cuerpo)
        juicio.motivos = [*juicio.motivos, motivo]
    return juicio


def ampliar_noticia(p, texto: str, *, url: str = "", enlaces: tuple = (),
                    hoy: date | None = None) -> tuple[str, bool]:
    """(texto con lo comprobado delante, ¿trae datos que el cuerpo no tenía?).

    La primera vez que se prepara una noticia (o si la búsqueda falló la anterior) se
    buscan sus datos fuera (`noticia_ampliada`) y se guardan en `p.ampliacion`. La ficha
    del evento de su propia página ya viene en `texto` (`articulo_de_propuesta`). Si una
    de las dos aporta algo, la noticia se reescribe una vez con ello: el cuerpo que había
    se escribió sin esos datos.
    """
    from app.services.ficha_evento import CABECERA as CAB_FICHA
    from app.services.google_news_url import is_google_news
    from app.services.noticia_ampliada import ampliar, bloque

    previa = p.ampliacion if isinstance(getattr(p, "ampliacion", None), dict) else None
    if previa is not None and not previa.get("fallo"):
        if previa.get("aplicada"):
            return texto, False
        # Ya se buscó, pero la reescritura con esos datos no salió (#618, 08-12-2026: el
        # cron la amplió, el redactor tiró el cuerpo y se quedó el de antes, sin la fecha
        # ni el lugar). `texto` ya los trae delante (`articulo_de_propuesta`): otra vez.
        return texto, bool(bloque(previa)) or CAB_FICHA in texto
    try:
        a = ampliar(p.title or "", texto, hoy=hoy or date.today(), enlaces=list(enlaces),
                    url_noticia=url or ("" if is_google_news(p.source_url or "")
                                        else (p.source_url or "")))
    except Exception as exc:  # noqa: BLE001
        # Ampliar es un plus: si se cae, la noticia sigue con su artículo y se reintenta.
        logger.warning("[noticia] #%s: la ampliación falló: %s", p.id, exc)
        return texto, False
    p.ampliacion = a.to_dict()
    extra = bloque(a)
    logger.info("[noticia] #%s ampliada: %d dato(s) comprobado(s)%s", p.id, len(a.hechos),
                f" ({a.motivo})" if a.motivo else "")
    nuevo = "\n\n".join(x for x in (extra, texto) if x)
    return nuevo, bool(extra) or CAB_FICHA in texto


def preparar_noticia(db, p, *, reescribir: bool = True, hoy: date | None = None,
                     articulo: str | None = None, ya_reescrita: bool = False):
    """Reescribe (si hace falta) y juzga una noticia, y guarda su veredicto.

    `articulo`: el texto ya descargado (el día D lo trae). `ya_reescrita`: se acaba de
    reescribir con su artículo, no hace falta otra vez.

    Devuelve el `Juicio`, o None si no hay artículo con el que hacerlo (lo decide el día D).
    Lanza `blog_gates.JuezCaido` si el juez no ha podido juzgar: entonces no se guarda nada.
    """
    from app.services.draft_generator import con_nota
    from app.services.publishing import fecha_atada, sale_sola

    if not (p.body_md or "").strip():
        return None
    url, enlaces = "", ()
    if articulo is None:
        bajado = articulo_de_propuesta(db, p)
        texto, url, enlaces = bajado.texto, bajado.url, bajado.enlaces
    else:
        texto = articulo
    if not texto:
        return None
    texto, ampliada = ampliar_noticia(p, texto, url=url, enlaces=enlaces, hoy=hoy)
    art = Articulo(texto, "ok")
    rr = p.review_reasons if isinstance(p.review_reasons, dict) else {}
    reescrituras = int(rr.get("reescrituras") or 0)

    viejo = _redactor_viejo(p)
    if reescribir and not ya_reescrita and (viejo or ampliada):
        logger.info("[noticia] #%s %s: se reescribe con su artículo", p.id,
                    "escrita con el motor viejo" if viejo
                    else "tiene datos nuevos comprobados")
        previo = {k: getattr(p, k) for k in _CAMPOS}
        if _reescribir(db, p, art.texto, hoy=hoy):
            reescrituras += 1
            if isinstance(getattr(p, "ampliacion", None), dict):
                p.ampliacion = {**p.ampliacion, "aplicada": True}
        elif viejo:
            from app.services.blog_gates import Juicio
            juicio = Juicio(False, "material", [
                "el artículo no da para una noticia con el redactor por historias"])
            return _guardar(p, juicio, reescrituras, con_nota, sale_sola, fecha_atada)
        else:
            # Reescribir con los datos nuevos es una mejora: si no sale (el verificador
            # tiene varianza medida), se queda el cuerpo de antes y se juzga como siempre.
            # En seco el 08-12-2026 la #618 se quedó «sin material» por esto.
            for k, v in previo.items():
                setattr(p, k, v)

    juicio = _juzgar(db, p, art.texto)
    intentos = 0
    while (not juicio.pasa and reescribir and intentos < MAX_REESCRITURAS_NOTICIA
           and juicio.bloquea in _REESCRIBIBLE):
        previo = {k: getattr(p, k) for k in _CAMPOS}
        intentos += 1
        if not _reescribir(db, p, art.texto, "; ".join(juicio.motivos), hoy=hoy):
            for k, v in previo.items():
                setattr(p, k, v)
            break
        reescrituras += 1
        nuevo = _juzgar(db, p, art.texto)
        logger.info("[noticia] #%s reescrita (%d): %s → %s", p.id, intentos,
                    juicio.score, nuevo.score)
        if nuevo.pasa or (nuevo.bloquea == juicio.bloquea
                          and (nuevo.score or 0) > (juicio.score or 0)):
            juicio = nuevo
        else:
            for k, v in previo.items():
                setattr(p, k, v)
    if juicio.cuerpo and reescribir:
        p.body_md = juicio.cuerpo
    return _guardar(p, juicio, reescrituras, con_nota, sale_sola, fecha_atada)


def _guardar(p, juicio, reescrituras, con_nota, sale_sola, fecha_atada):
    p.review_verdict = "pasa" if juicio.pasa else "retenida"
    p.review_score = juicio.score
    p.review_reasons = {**con_nota(juicio.to_dict(), getattr(p, "review_reasons", None)),
                        "redactor": "historias", "reescrituras": reescrituras}
    p.reviewed_at = datetime.now(UTC)
    p.review_attempts = (p.review_attempts or 0) + 1
    if getattr(p, "status", None) == "scheduled" and not sale_sola(p) and not fecha_atada(p):
        logger.info("[noticia] #%s sale del calendario (era del %s): no sale sola",
                    p.id, p.scheduled_for)
        p.status, p.scheduled_for = "approved", None
    logger.info("[noticia] #%s %s (score %s)%s", p.id, p.review_verdict, juicio.score,
                "" if juicio.pasa else f" — {juicio.bloquea}: {'; '.join(juicio.motivos)[:200]}")
    return juicio
