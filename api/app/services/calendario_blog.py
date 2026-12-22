"""El calendario del blog se revisa con DÍAS de margen, no el día D.

El 01-12-2026 el blog no publicó, y no era mala suerte: de 17 piezas programadas, 11
estaban `retenida` desde que se prepararon. Cada una se iba a caer el día que le
tocaba, la repesca gastaba sus tres intentos en otras retenidas y el aviso llegaba a
las 08:00 del mismo día, cuando ya no había nada que hacer. En noviembre, 20 de 30
días sin post.

Esto mira los próximos `VENTANA_DIAS` y deja el calendario en algo que de verdad sale:

- **Atemporal que no sale sola** (retenida o «para tu lectura» sin forzar): sale del
  calendario (vuelve a aprobadas con su motivo) y su día se tapa con la siguiente que
  ya PASÓ el juicio, si la hay.
- **Efeméride que no sale sola**: su día es su día, así que no se mueve. Se reescribe
  sola UNA vez (el cron de borradores la escribe y la juzga con búsqueda amplia); si
  sigue retenida a `AVISO_DIAS` de su fecha, se avisa para que David la lea.
- **Noticia sin artículo descargable** a `AVISO_DIAS` o menos: aviso para pegar el
  texto en el panel. El día D se descartaría sin remedio.
- **Nada publicable en los próximos `AVISO_DIAS`**: aviso.
- **Retenidas del banco** (02-12-2026, criterio de David): lo que el juez retiene se
  reescribe solo con sus motivos delante (`REESCRIBIR_POR_DIA` al día, una vez cada
  pieza), y si aun así no pasa llega UNA vez con su texto y el enlace «Publicar tal
  cual». Antes se quedaba parado para siempre: nada lo volvía a intentar. Solo se ofrece
  el botón cuando lo que frena es el juicio de estilo (juez o foco), que es lo único que
  ese botón salta: un botón que no puede funcionar no se ofrece.

Solo se avisa de lo que se puede accionar; lo que el sistema arregla solo va en el
mismo correo como contexto, nunca en uno propio. Es puro salvo `articulo_de`, que lo
inyecta el script (descarga la noticia) para poder probarlo sin red.
"""
from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from app.db.models import ContentProposal
from app.services import publishing
from app.services.publishing import fecha_atada, sale_sola

logger = logging.getLogger(__name__)

VENTANA_DIAS = 7
AVISO_DIAS = 3
# Retenidas que se mandan a reescribir por día: cada una son minutos de redactor y juez.
REESCRIBIR_POR_DIA = 3
# Lo que «Publicar tal cual» salta (`force_publish`): el juicio de estilo. Lo demás
# (citas, hechos, fuentes, artículo) frena igual, así que con eso no se ofrece.
BLOQUEOS_DE_ESTILO = ("rigor", "foco")
# Una noticia sin evento por delante caduca: el 21-12-2026 iba a salir la #641, creada
# el 14-12, contando en presente un acto del 10-12 («de 10.00 a 14.00 los seguidores
# pueden dejar mensajes»). Ninguna guarda la miraba porque no tenía `event_date`.
MAX_DIAS_NOTICIA = 5
# Dos piezas de disco entero (su historia, su aniversario) sobre el mismo disco no salen
# tan seguidas: la #578 («Cómo se hizo Se nos lleva el aire», 21-12) calcaba el post 83
# (el aniversario del mismo disco, 15-12): mismas secciones y mismas citas de Robe.
DIAS_ENTRE_PIEZAS_DE_DISCO = 60


@dataclass
class Aviso:
    tipo: str          # efemeride_retenida | noticia_sin_articulo | sin_nada | retenida_para_ti
    texto: str
    clave: str         # lo que entra en la firma: el mismo aviso no se repite


@dataclass
class Revision:
    desprogramadas: list[str] = field(default_factory=list)
    adelantadas: list[str] = field(default_factory=list)
    reescritas: list[str] = field(default_factory=list)
    descartadas: list[str] = field(default_factory=list)
    avisos: list[Aviso] = field(default_factory=list)

    def firma(self) -> str:
        claves = sorted(a.clave for a in self.avisos)
        return hashlib.sha256("|".join(claves).encode()).hexdigest()[:64]

    def hay_algo(self) -> bool:
        return bool(self.desprogramadas or self.adelantadas or self.reescritas
                    or self.descartadas or self.avisos)


def _motivo(p: ContentProposal) -> str:
    rr = p.review_reasons if isinstance(p.review_reasons, dict) else {}
    motivos = "; ".join(rr.get("motivos") or [])
    nota = f"nota {p.review_score}, " if p.review_score is not None else ""
    return f"{nota}{rr.get('bloquea') or 'juez'}: {motivos[:240] or 'sin motivo'}"


def _dia(x) -> date | None:
    if x is None:
        return None
    return x.date() if isinstance(x, datetime) else x


def noticia_caducada(p: ContentProposal, dia: date) -> str:
    """Motivo si la noticia `p` ya no es noticia el `dia` que le toca, o "".

    Lo que cuenta es cuándo entró la noticia (`created_at`: el agregador la recoge el día
    que sale el artículo). Un evento que aún no ha pasado la mantiene viva; uno que ya
    pasó, no."""
    if p.kind != "news" or p.force_publish:
        return ""
    evento = _dia(p.event_date)
    if evento is not None and evento >= dia:
        return ""
    entro = _dia(p.created_at)
    if entro is None or (dia - entro).days <= MAX_DIAS_NOTICIA:
        return ""
    return (f"noticia caducada: entró el {entro:%d-%m} y saldría el {dia:%d-%m}, "
            f"más de {MAX_DIAS_NOTICIA} días después"
            + (f", con el evento ya pasado ({evento:%d-%m})" if evento else ""))


_CLAVE_CATALOGO = re.compile(r"^catalogo:album_(\d+):")
_CLAVE_ANIVERSARIO = re.compile(r"^album-anniversary:(.+)_(\d{4})$")


def disco_entero(db: Session, content_key: str | None) -> int | None:
    """El id del disco si la pieza va de un disco ENTERO (su historia o su aniversario),
    o None. Un análisis de canción no cuenta: dos canciones del mismo disco son dos
    piezas distintas."""
    ck = content_key or ""
    m = _CLAVE_CATALOGO.match(ck)
    if m:
        return int(m.group(1))
    m = _CLAVE_ANIVERSARIO.match(ck)
    if m:
        from app.db.models import Album

        al = db.query(Album).filter(Album.slug == m.group(1)).first()
        return al.id if al is not None else None
    return None


def repite_disco(db: Session, p: ContentProposal, dia: date) -> str:
    """Motivo si `p` es una pieza de disco entero y ese disco ya tuvo otra publicada
    hace menos de `DIAS_ENTRE_PIEZAS_DE_DISCO`, o ""."""
    from app.db.models import Post

    disco = disco_entero(db, p.content_key)
    if disco is None:
        return ""
    desde = dia - timedelta(days=DIAS_ENTRE_PIEZAS_DE_DISCO)
    recientes = (
        db.query(Post)
        .filter(Post.status == "published")
        .filter(Post.published_at.isnot(None))
        .filter(Post.content_key.isnot(None))
        .order_by(Post.published_at.desc())
        .all()
    )
    for post in recientes:
        publicado = _dia(post.published_at)
        if publicado is None or publicado < desde:
            break
        if post.content_key != p.content_key and disco_entero(db, post.content_key) == disco:
            return (f"repite disco: el post {post.id} («{post.title}», {publicado:%d-%m}) "
                    f"ya va del mismo disco entero")
    return ""


def _programadas(db: Session, desde: date, hasta: date) -> list[ContentProposal]:
    return (
        db.query(ContentProposal)
        .filter(ContentProposal.status == "scheduled")
        .filter(ContentProposal.scheduled_for.isnot(None))
        .filter(ContentProposal.scheduled_for >= desde)
        .filter(ContentProposal.scheduled_for <= hasta)
        .order_by(ContentProposal.scheduled_for, ContentProposal.id)
        .all()
    )


def _tapar(db: Session, dia: date, rev: Revision) -> None:
    """Pone en `dia` la siguiente atemporal que YA pasó el juicio (o que David forzó).

    Solo esas: adelantar algo sin juzgar es volver a jugarse el día. Se coge la más
    próxima, que es la que menos futuro rompe."""
    cand = (
        db.query(ContentProposal)
        .filter(ContentProposal.status == "scheduled")
        .filter(ContentProposal.scheduled_for > dia)
        .filter(ContentProposal.body_md.isnot(None))
        .filter((ContentProposal.review_verdict == "pasa")
                | (ContentProposal.force_publish.is_(True)))
        .order_by(ContentProposal.scheduled_for, ContentProposal.id)
        .all()
    )
    for c in cand:
        if fecha_atada(c) or c.kind == "news":
            continue
        rev.adelantadas.append(f"«{c.title}» (#{c.id}): del {c.scheduled_for} al {dia}")
        c.scheduled_for = dia
        return


def revisar(db: Session, hoy: date, *,
            articulo_de: Callable[[Session, ContentProposal], str] | None = None,
            aplicar: bool = True,
            enlace_publicar: Callable[[ContentProposal], str] | None = None) -> Revision:
    """Revisa lo programado de mañana a `VENTANA_DIAS` y lo deja publicable.

    Con `aplicar=False` no toca nada: dice lo que haría (para el `--dry-run`)."""
    rev = Revision()
    manana = hoy + timedelta(days=1)
    limite_aviso = hoy + timedelta(days=AVISO_DIAS)

    for p in _programadas(db, manana, hoy + timedelta(days=VENTANA_DIAS)):
        dia = p.scheduled_for
        sobra = noticia_caducada(p, dia) or (
            "" if p.force_publish else repite_disco(db, p, dia))
        if sobra:
            if fecha_atada(p) and p.kind != "news":
                # Su día es su día (un aniversario): no se descarta solo, se avisa.
                rev.avisos.append(Aviso(
                    "repetida",
                    f"«{p.title}» (#{p.id}) sale el {dia:%d-%m}, pero {sobra}. Decide si "
                    "sale, se reescribe con otro enfoque o se descarta.",
                    f"rep:{p.id}"))
                continue
            rev.descartadas.append(f"«{p.title}» (#{p.id}, era del {dia}) · {sobra}")
            if aplicar:
                p.status, p.scheduled_for = "discarded", None
                p.discard_reason, p.discarded_by = sobra, "calendario"
                p.discarded_at = datetime.now().astimezone()
                db.flush()
                _tapar(db, dia, rev)
            continue
        if not sale_sola(p):
            if not fecha_atada(p):
                rev.desprogramadas.append(f"«{p.title}» (#{p.id}, era del {dia}) · {_motivo(p)}")
                if aplicar:
                    p.status, p.scheduled_for = "approved", None
                    db.flush()
                    _tapar(db, dia, rev)
                continue
            rr = p.review_reasons if isinstance(p.review_reasons, dict) else {}
            if not rr.get("reescrita_auto") and p.body_md:
                rev.reescritas.append(f"«{p.title}» (#{p.id}, {dia}) · {_motivo(p)}")
                if aplicar:
                    # Lo mismo que «Reescribir» en el panel, conservando la nota del
                    # editor: el cron de cada 5 minutos la escribe y la juzga otra vez.
                    nuevas = {"reescrita_auto": hoy.isoformat()}
                    if rr.get("nota"):
                        nuevas["nota"] = rr["nota"]
                    p.body_md, p.review_verdict, p.review_score = None, None, None
                    p.reviewed_at, p.review_reasons = None, nuevas
                continue
            if dia <= limite_aviso:
                rev.avisos.append(Aviso(
                    "efemeride_retenida",
                    f"La efeméride «{p.title}» (#{p.id}) sale el {dia:%d-%m} y no pasa el "
                    f"juez ({_motivo(p)}). Ya se reescribió sola una vez. Léela en el panel: "
                    "«Reescribir» con una nota, o «Publicar tal cual» si te vale.",
                    f"efe:{p.id}:{p.review_score}"))
            continue
        if (p.kind == "news" and not p.force_publish and articulo_de is not None
                and dia <= limite_aviso and not (articulo_de(db, p) or "").strip()):
            rev.avisos.append(Aviso(
                "noticia_sin_articulo",
                f"La noticia «{p.title}» (#{p.id}) sale el {dia:%d-%m} y su artículo no se "
                f"puede descargar ({p.source_url or 'sin URL'}). Sin él se descartará ese "
                "día: pega el cuerpo en el alta por URL del panel.",
                f"news:{p.id}"))

    _retenidas_del_banco(db, hoy, rev, aplicar=aplicar, enlace_publicar=enlace_publicar)

    # ¿Sale algo en los próximos días? Después de los cambios de arriba.
    publicables = [p for p in _programadas(db, manana, limite_aviso)
                   if sale_sola(p) and p.status == "scheduled"]
    if not publicables:
        rev.avisos.append(Aviso(
            "sin_nada",
            f"Del {manana:%d-%m} al {limite_aviso:%d-%m} no hay nada programado que pueda "
            "salir solo. Programa algo que haya pasado el juez o prepara una pieza a mano.",
            f"vacio:{manana.isoformat()}"))
    return rev


def _retenidas_del_banco(db: Session, hoy: date, rev: Revision, *, aplicar: bool,
                         enlace_publicar: Callable[[ContentProposal], str] | None) -> None:
    """Reescribe una vez lo retenido y ofrece «Publicar tal cual» de lo que sigue sin pasar."""
    retenidas = (
        db.query(ContentProposal)
        .filter(ContentProposal.status.in_(("approved", "scheduled")))
        .filter(ContentProposal.review_verdict.in_(("retenida", "para_tu_lectura")))
        .filter(ContentProposal.force_publish.is_(False))
        .filter(ContentProposal.body_md.isnot(None))
        .filter(~ContentProposal.kind.in_(tuple(publishing.EN_PAUSA)))
        .order_by(ContentProposal.scheduled_for.nulls_last(), ContentProposal.reviewed_at)
        .all()
    )
    mandadas = 0
    for p in retenidas:
        rr = p.review_reasons if isinstance(p.review_reasons, dict) else {}
        bloquea = rr.get("bloquea") or "rigor"
        # Una noticia ya se reescribió al prepararla (`noticia_prep`, hasta dos veces).
        reescrita = (p.kind == "news" and rr.get("redactor") == "historias") or bool(
            rr.get("reescrita_auto")) or (p.review_attempts or 0) > 1
        if not reescrita and p.kind != "news":
            if mandadas >= REESCRIBIR_POR_DIA or bloquea not in (*BLOQUEOS_DE_ESTILO,
                                                                 "fuentes", "completeness"):
                continue
            mandadas += 1
            rev.reescritas.append(f"«{p.title}» (#{p.id}) · {_motivo(p)}")
            if aplicar:
                # Como «Reescribir» del panel, con los motivos del juez como nota: el cron
                # de cada 5 minutos la escribe y la juzga (con hasta dos reescrituras más).
                motivos = "; ".join(rr.get("motivos") or [])[:600]
                nota = "; ".join(x for x in (rr.get("nota"), motivos) if x)
                p.body_md, p.review_verdict, p.review_score = None, None, None
                p.reviewed_at = None
                p.review_reasons = {"reescrita_auto": hoy.isoformat(),
                                    **({"nota": nota} if nota else {})}
            continue
        if (enlace_publicar is None or rr.get("avisada")
                or bloquea not in BLOQUEOS_DE_ESTILO):
            continue
        extracto = (p.body_md or "").strip()
        if len(extracto) > 1500:
            extracto = extracto[:1500].rsplit(" ", 1)[0] + " […]"
        rev.avisos.append(Aviso(
            "retenida_para_ti",
            f"«{p.title}» (#{p.id}) no pasa el juez ({_motivo(p)}) y ya se reescribió "
            "sola. Léela: si te vale, sale tal cual el primer día libre con este enlace "
            f"(las comprobaciones de hechos se pasan igual):\n  {enlace_publicar(p)}\n\n"
            + "\n".join(f"    {x}" for x in extracto.splitlines()),
            f"ret:{p.id}:{p.review_score}"))
        if aplicar:
            p.review_reasons = {**rr, "avisada": hoy.isoformat()}


def correo(rev: Revision, site: str) -> tuple[str, str]:
    """Asunto y texto plano del aviso. Solo se manda si hay `avisos`."""
    n = len(rev.avisos)
    asunto = f"📅 Blog: {n} cosa(s) que mirar antes de que se caiga un día"
    partes = ["Lo que necesita tu mano:"]
    partes += [f"- {a.texto}" for a in rev.avisos]
    if rev.desprogramadas or rev.adelantadas or rev.reescritas or rev.descartadas:
        partes.append("\nLo que ya se ha hecho solo:")
        partes += [f"- Descartada (se puede recuperar en el panel): {t}"
                   for t in rev.descartadas]
        partes += [f"- Fuera del calendario (no pasa el juez): {t}" for t in rev.desprogramadas]
        partes += [f"- Adelantada para tapar el hueco: {t}" for t in rev.adelantadas]
        partes += [f"- Mandada a reescribir: {t}" for t in rev.reescritas]
    partes.append(f"\nPanel: {site}/biblioteca/admin/blog")
    return asunto, "\n".join(partes)
