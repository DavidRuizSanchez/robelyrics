"""Imagen de disco para ilustrar un post sobre ese disco (aniversarios,
efemérides musicales, "canción del día", reseñas…).

Fuentes (todas arte oficial del propio disco → uso editorial de riesgo mínimo):
  - La portada auto-alojada en la web (`/album-covers/<slug>.jpg`).
  - Imágenes adicionales (contraportada, libreto, disco…) recogidas de Cover
    Art Archive por `scripts/instagram/fetch_album_media.py` en
    `data/album_media.json`.

Para dar variedad, entre posts distintos sobre el mismo disco se rota la imagen
de forma determinista por tema.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import unicodedata
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Album
from app.services.instagram import config

logger = logging.getLogger(__name__)

_MEDIA_PATH = Path("/app/data/album_media.json")
_media_cache: dict[str, list[dict]] | None = None


def _norm(s: str) -> str:
    """Minúsculas sin acentos, espacios colapsados (matching robusto)."""
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return " ".join(s.lower().split())


def _sin_tildes(s: str) -> str:
    """Sin acentos pero CON sus mayúsculas: hacen falta para `nombra_disco`."""
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()


def nombra_disco(texto: str, titulo: str) -> bool:
    """¿El texto NOMBRA el disco, como nombre propio y con palabras completas?

    Antes bastaba con que el título apareciera dentro del texto en minúsculas, y
    el #662 (13-12-2026), una noticia sobre el documental «Robe, el buen
    guerrero», salió con la contraportada de *Rock Transgresivo* porque su
    titular decía «el poeta del rock transgresivo»: el estilo, no el disco. Es la
    misma regla que ya tiene el enlazador (`entity_resolver`): un nombre propio
    solo casa si lleva alguna mayúscula.
    """
    palabras = _sin_tildes(titulo).split()
    if not palabras:
        return False
    patron = (r"(?<!\w)" + r"\s+".join(re.escape(w) for w in palabras) + r"(?!\w)")
    return any(
        any(c.isupper() for c in m.group(0))
        for m in re.finditer(patron, _sin_tildes(texto), re.IGNORECASE)
    )


def _load_media() -> dict[str, list[dict]]:
    """Carga (cacheada) las imágenes adicionales por slug. {} si no existe."""
    global _media_cache
    if _media_cache is None:
        try:
            _media_cache = json.loads(_MEDIA_PATH.read_text())
        except Exception:  # noqa: BLE001 — fichero ausente o ilegible
            _media_cache = {}
    return _media_cache


def _disco_de_cancion(db: Session, song_id: int) -> tuple[str, str, str | None] | None:
    """(título, slug, portada) del disco ORIGINAL de una canción ya identificada.

    La canción tiene que venir identificada (verso del post, clip por consenso,
    ficha del blog): aquí no se buscan títulos de canción en texto libre, que es
    donde está la colisión («en la carrera» → «La Carrera»).
    """
    from app.db.models import Song
    from app.services.versiones import version_original

    song = db.get(Song, song_id)
    if song is None:
        return None
    song = version_original(db, song)
    if song is None or song.album is None:
        return None
    return _norm(song.album.title), song.album.slug, song.album.cover_url


def find(db: Session, topic: dict, *, song_id: int | None = None) -> dict | None:
    """Si el tema va de un disco de la discografía, devuelve {'url','kind'}.

    Primero el disco nombrado en el texto (el título más largo que aparezca, el
    más específico). Si no se nombra ninguno pero el post va de una canción ya
    identificada (`song_id`), la portada de SU disco: una cita de «Destrozares»
    va con la portada de «Destrozares», no con arte inventado.
    """
    text = (f"{topic.get('title', '')} {topic.get('summary', '')} "
            f"{topic.get('headline', '')}").strip()
    best = None  # (titulo_norm, slug, cover_url)
    if text:
        rows = db.execute(select(Album.title, Album.slug, Album.cover_url)).all()
        for title, slug, cover in rows:
            nt = _norm(title)
            if (len(nt) >= 5 and (best is None or len(nt) > len(best[0]))
                    and nombra_disco(text, title)):
                best = (nt, slug, cover)
    if best is None and song_id:
        best = _disco_de_cancion(db, song_id)
    if best is None:
        return None

    _, slug, cover = best
    candidatos: list[str] = []
    if cover:
        url = config.SITE_URL + cover if cover.startswith("/") else cover
        candidatos.append(url)
    # Solo imágenes visualmente fuertes (portada propia + contraportada/libreto);
    # se descartan disco (Medium, redondo/recargado), tray, matrix/runout y la
    # "Front" de CAA (redundante con la portada auto-alojada).
    _UTILES = ("back", "booklet")
    for media in _load_media().get(slug, []):
        t = (media.get("type") or "").lower()
        if media.get("url") and any(u in t for u in _UTILES):
            candidatos.append(media["url"])
    # Dedup preservando orden.
    candidatos = list(dict.fromkeys(candidatos))
    if not candidatos:
        return None

    seed = int(hashlib.md5(
        (topic.get("title") or slug).encode()).hexdigest(), 16)
    idx = seed % len(candidatos)
    elegido = candidatos[idx]
    # La portada frontal (índice 0) lleva tratamiento suave; las imágenes
    # adicionales (contra, libreto, disco) van más oscuras para que el texto
    # se lea sobre arte más recargado.
    kind = "cover" if idx == 0 else "photo"
    logger.info("[cover] disco «%s» (%d imágenes, idx=%d) -> %s",
                slug, len(candidatos), idx, elegido)
    return {"url": elegido, "kind": kind}
