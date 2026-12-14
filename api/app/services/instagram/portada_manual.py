"""Cambiar SOLO la imagen de un post de Instagram desde el panel, con indicaciones.

El 14-12-2026 llegó retenido el #662, una noticia sobre el documental «Robe, el
buen guerrero», con la contraportada de *Rock Transgresivo* de imagen (su titular
decía «el poeta del rock transgresivo»). La única salida era «rehacer material»,
que vuelve a escribir el texto entero: para arreglar una foto se perdía un texto
ya revisado.

En un carrusel solo la portada (diapositiva 0) lleva imagen; el resto son
tarjetas de texto. Así que aquí se repinta esa diapositiva con el titular, la
categoría y el verso que ya tenía (`item.portada`, que guarda `prepare`) y la
imagen nueva, y no se toca nada más del post salvo el crédito del pie.

Las indicaciones se leen sin modelo de lenguaje, por reglas que se pueden
predecir, en este orden:

1. Una URL de imagen → esa imagen. El resto del texto, si lo hay, es su crédito.
2. «portada», «contraportada», «carátula», «disco» o «álbum» + el título de un
   disco del catálogo → su portada (o su contraportada).
3. «foto», «fotografía» o «retrato» + el nombre de una persona con ficha
   publicada → la foto de su ficha, que es la que ya se sabe que es suya. Sin
   pedir foto, nombrar a alguien no cambia nada: «un escenario vacío en homenaje
   a Robe» es una escena, no un retrato.
4. Cualquier otra cosa → arte propio con las indicaciones como dirección.
   Vacío → arte propio nuevo a partir del titular.

Lo que no se puede cumplir se dice y no se cambia nada: pedir «una foto» de algo
que no es una persona con ficha no se sustituye por otra cosa en silencio.
"""
from __future__ import annotations

import contextlib
import logging
import os
import random
import re
import unicodedata
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Album, InstagramQueueItem, Person
from app.services.instagram import album_cover, carousel, config, imaging

logger = logging.getLogger(__name__)

# Formatos en los que la imagen es una foto fija que se puede cambiar. Un reel,
# un clip o una captura de la web tienen su propio material.
FORMATOS_CON_IMAGEN = ("IMAGE", "CAROUSEL")

_PIDE_PORTADA = re.compile(r"\b(portada|contraportada|caratula)\b", re.I)
_PIDE_DISCO = re.compile(r"\b(portada|contraportada|caratula|disco|album)\b", re.I)
_PIDE_CONTRA = re.compile(r"\bcontraportada\b", re.I)
_PIDE_FOTO = re.compile(r"\b(foto|fotografia|retrato)\b", re.I)
_URL = re.compile(r"https?://\S+")

# `image_origin` con el que queda el post según de dónde salga la imagen.
ORIGEN = {"url": "a_mano", "portada": "portada", "ficha": "ficha", "arte": "ia_a_mano"}


class IndicacionNoValida(ValueError):
    """Lo pedido no se puede cumplir tal cual. No se ha tocado nada."""


class ImagenNoUsable(RuntimeError):
    """La imagen elegida no se ha podido usar. No se ha tocado nada."""


@dataclass
class Eleccion:
    fuente: str              # "url" | "portada" | "ficha" | "arte"
    url: str = ""
    credito: str = ""
    kind: str = "photo"      # tratamiento de `imaging` ("cover" = portada frontal)
    detalle: str = ""        # qué se ha elegido, dicho para quien lo pidió
    escena: str = ""         # dirección del arte


def _plano(s: str) -> str:
    """Sin tildes, para buscar con reglas que no dependan de cómo se escriba."""
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()


def _aparece(texto: str, nombre: str) -> bool:
    """¿El nombre está en el texto como palabras completas? Sin mirar mayúsculas:
    aquí escribe una persona que pide algo, no un titular que hay que interpretar."""
    palabras = _plano(nombre).split()
    if not palabras:
        return False
    patron = r"(?<!\w)" + r"\s+".join(re.escape(w) for w in palabras) + r"(?!\w)"
    return re.search(patron, _plano(texto), re.I) is not None


def _absoluta(url: str) -> str:
    return config.SITE_URL + url if url.startswith("/") else url


def _limpiar_credito(texto: str) -> str:
    txt = re.sub(r"^\s*(cr[eé]dito|foto|autor[a]?)\s*:\s*", "", texto.strip(), flags=re.I)
    return re.sub(r"\s+", " ", txt).strip(" ·-—–")


def _disco(db: Session, texto: str) -> tuple[str, str, str | None] | None:
    """(título, slug, portada) del disco del catálogo nombrado; el más largo gana
    («Grandes éxitos y fracasos. Episodio primero» antes que «Grandes éxitos…»)."""
    mejor = None
    for titulo, slug, portada in db.execute(
        select(Album.title, Album.slug, Album.cover_url)
    ).all():
        if (len(titulo.strip()) >= 3 and _aparece(texto, titulo)
                and (mejor is None or len(titulo) > len(mejor[0]))):
            mejor = (titulo, slug, portada)
    return mejor


def _persona(db: Session, texto: str) -> Person | None:
    """La persona con ficha publicada que nombra el texto (el nombre más largo)."""
    from app.services.person_visibility import persona_publicada

    mejor: tuple[int, Person] | None = None
    for p in db.execute(select(Person).where(persona_publicada())).scalars():
        for nombre in (p.stage_name, p.full_name):
            if (nombre and len(nombre.strip()) >= 3 and _aparece(texto, nombre)
                    and (mejor is None or len(nombre) > mejor[0])):
                mejor = (len(nombre), p)
    return mejor[1] if mejor else None


def interpretar(db: Session, indicaciones: str) -> Eleccion:
    """Qué imagen se pide. Determinista: la misma frase da siempre la misma fuente."""
    texto = (indicaciones or "").strip()
    plano = _plano(texto)

    # 1) Una URL manda sobre todo lo demás: es la decisión más explícita posible.
    m = _URL.search(texto)
    if m:
        url = m.group(0).rstrip(").,;»\"'")
        credito = _limpiar_credito((texto[: m.start()] + " " + texto[m.end():]).strip())
        return Eleccion(fuente="url", url=url, credito=credito,
                        detalle=f"la imagen de {url[:80]}")

    # 2) Una portada de disco.
    if _PIDE_DISCO.search(plano):
        disco = _disco(db, texto)
        if disco is not None:
            titulo, slug, portada = disco
            if _PIDE_CONTRA.search(plano):
                traseras = [
                    x["url"] for x in album_cover._load_media().get(slug, [])
                    if x.get("url") and "back" in (x.get("type") or "").lower()
                ]
                if not traseras:
                    raise IndicacionNoValida(
                        f"No tenemos la contraportada de «{titulo}». "
                        f"Pide su portada o pega la URL de la imagen."
                    )
                return Eleccion(fuente="portada", url=traseras[0], kind="photo",
                                detalle=f"la contraportada de «{titulo}»")
            if not portada:
                raise IndicacionNoValida(f"«{titulo}» no tiene portada guardada.")
            return Eleccion(fuente="portada", url=_absoluta(portada), kind="cover",
                            detalle=f"la portada de «{titulo}»")
        if _PIDE_PORTADA.search(plano):
            raise IndicacionNoValida(
                "Pides una portada, pero no encuentro ningún disco del catálogo en "
                f"«{texto[:120]}». Escribe el título del disco tal cual."
            )

    # 3) La foto de la ficha de una persona (la que ya sabemos que es suya).
    if _PIDE_FOTO.search(plano):
        persona = _persona(db, texto)
        if persona is not None and persona.image_url:
            from app.services.instagram.publisher import _clean_credit

            credito = _clean_credit(persona.image_attribution or "")
            lic = (persona.image_license or "").strip()
            if credito and lic and lic.lower() not in credito.lower():
                credito += f" · {lic}"
            nombre = persona.stage_name or persona.full_name
            return Eleccion(fuente="ficha", url=_absoluta(persona.image_url),
                            credito=credito, detalle=f"la foto de la ficha de {nombre}")
        if persona is not None:
            raise IndicacionNoValida(
                f"{persona.stage_name or persona.full_name} no tiene foto en su "
                f"ficha. Pega la URL de una foto o describe una ilustración."
            )
        raise IndicacionNoValida(
            "Pides una foto, pero solo puedo poner la de la ficha de una persona "
            "(escribe su nombre) o una que pegues con su URL. Si te vale una "
            "ilustración, descríbela sin la palabra «foto»."
        )

    # 4) Arte propio, con las indicaciones como dirección.
    return Eleccion(fuente="arte", escena=texto,
                    detalle=f"arte propio: «{texto[:120]}»" if texto else "arte propio nuevo")


def _titular_de_respaldo(item: InstagramQueueItem) -> str:
    """Para los posts preparados antes de que se guardara `item.portada`: la
    primera línea del caption, que en una noticia es el titular escrito. Si no,
    el título del item."""
    primera = (item.caption or "").strip().split("\n", 1)[0].strip()
    return primera or item.title or ""


def con_credito(caption: str, credito: str) -> str:
    """El caption con el crédito de la imagen NUEVA al pie (o sin crédito).

    El crédito es siempre el último párrafo y abre con 📷 (`captions.build`). Se
    quita solo ese: nada más del texto se toca.
    """
    partes = (caption or "").rstrip().split("\n\n")
    if partes and partes[-1].lstrip().startswith("📷"):
        partes = partes[:-1]
    texto = "\n\n".join(partes).rstrip()
    if credito:
        texto += f"\n\n📷 {credito}"
    return texto


def _actualizar_evidencia(db: Session, item: InstagramQueueItem, eleccion: Eleccion,
                          indicaciones: str) -> None:
    from app.db.models import InstagramPostEvidence

    fila = db.execute(
        select(InstagramPostEvidence).where(InstagramPostEvidence.item_id == item.id)
    ).scalar_one_or_none()
    if fila is None:
        return
    fila.photo_source = {"url": "a_mano", "portada": "portada", "ficha": "ficha_propia",
                         "arte": "arte_propio"}[eleccion.fuente]
    fila.photo_verdict = "elegida_a_mano"
    fila.photo_reason = (
        f"Cambiada desde el panel: {eleccion.detalle}."
        + (f" Indicaciones: «{indicaciones.strip()[:300]}»." if indicaciones.strip() else "")
    )
    fila.photo_query = None
    fila.photo_page_url = eleccion.url or None
    fila.photo_site = None
    fila.photo_evidence = []


def regenerar(db: Session, item: InstagramQueueItem, indicaciones: str = "") -> Eleccion:
    """Repinta la portada del post con otra imagen. Si algo falla, no cambia nada."""
    if item.status == "published":
        raise IndicacionNoValida("Ya está publicado: su imagen ya no se puede cambiar.")
    if item.media_type not in FORMATOS_CON_IMAGEN:
        raise IndicacionNoValida(
            "Este post no lleva una foto fija (es un vídeo o una captura de la web): "
            "su imagen no se cambia desde aquí."
        )
    pieza = next((m for m in item.media if m.position == 0), None)
    if pieza is None and not item.image_path:
        raise IndicacionNoValida("Este post aún no tiene material: prepáralo primero.")

    eleccion = interpretar(db, indicaciones)

    spec = item.portada or {}
    titular = (spec.get("headline") or "").strip() or _titular_de_respaldo(item)
    from app.services.instagram.publisher import fecha_de_publicacion

    topic: dict = {
        "title": titular,
        "headline": titular,
        "category": spec.get("category") or item.category or "Actualidad",
        "verse": spec.get("verse") or {},
        "fecha_publicacion": fecha_de_publicacion(item),
        # Fichero nuevo: si algo sale mal, la portada de antes sigue intacta.
        "item_id": f"{item.id}m{random.randrange(10**6):06d}",
    }
    if eleccion.url:
        topic["image_hint"] = eleccion.url
        topic["image_kind"] = eleccion.kind
    else:
        topic["ai_seed"] = random.randrange(1, 10**6)
        if eleccion.escena:
            topic["ai_subject"] = (
                f"{titular}. Visual direction from the editor (in Spanish): {eleccion.escena}"
            )

    ruta, uso_foto = imaging.generate(topic, slot=item.slot or 1)
    fallo = None
    if eleccion.url and not uso_foto:
        fallo = (f"No se ha podido bajar {eleccion.detalle}. No se ha cambiado nada: "
                 f"prueba con otra URL.")
    elif not eleccion.url and topic.get("fondo_usado") == "degradado":
        fallo = ("El generador de arte no ha respondido. No se ha cambiado nada: "
                 "prueba otra vez en un rato.")
    if fallo:
        with contextlib.suppress(OSError):
            os.remove(ruta)
        raise ImagenNoUsable(fallo)

    total = len(item.media)
    if item.media_type == "CAROUSEL" and total > 1:
        carousel._marcar_portada(ruta, total)

    anterior = pieza.local_path if pieza is not None else item.image_path
    if pieza is not None:
        pieza.local_path = ruta
        # Lo subido era la portada vieja: si se quedara, `publish` no subiría la
        # nueva (salta lo que ya tiene URL).
        pieza.url = None
        pieza.cloudinary_public_id = None
        pieza.ig_container_id = None
        pieza.width = pieza.height = None
    item.image_path = ruta
    item.image_url = None
    item.image_origin = ORIGEN[eleccion.fuente]
    item.caption = con_credito(item.caption or "", eleccion.credito)
    _actualizar_evidencia(db, item, eleccion, indicaciones)
    db.commit()

    if anterior and anterior != ruta and os.path.exists(anterior):
        with contextlib.suppress(OSError):
            os.remove(anterior)
    logger.info("[IG] item %s: portada cambiada a mano → %s", item.id, eleccion.detalle)
    return eleccion
