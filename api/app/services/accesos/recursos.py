"""Qué se pidió: tipo de recurso, tipo de página y si llega desde un asistente de IA.

El tipo de página sigue las mismas reglas que `url_resolver` (secciones y rutas
fijas), pero sin tocar la BD: se clasifican miles de rutas por pasada y para un
informe basta con la forma de la URL. Lo que exige la BD (si la ficha existe) ya
lo dice el status de la respuesta.
"""
from __future__ import annotations

import re
from functools import lru_cache

from app.services.url_resolver import SECTIONS, STATIC_PATHS

ARTISTAS_POR_DEFECTO = frozenset({"extremoduro", "robe"})

_IMAGEN = re.compile(r"\.(png|jpe?g|gif|webp|avif|svg|ico)$", re.I)
_ESTATICO = re.compile(r"\.(js|css|map|woff2?|ttf|otf|txt|xml|json|webmanifest|pdf|csv)$", re.I)


def tipo_recurso(path: str, rsc: bool = False) -> str:
    """pagina · rsc · next_static · next_image · imagen · api · robots · sitemap · llms ·
    well_known · feed · estatico · otro."""
    p = path or "/"
    if p == "/robots.txt":
        return "robots"
    if p.startswith("/sitemap") and p.endswith(".xml"):
        return "sitemap"
    if p in ("/llms.txt", "/llms-full.txt"):
        return "llms"
    if p.startswith("/.well-known/"):
        return "well_known"
    if p.startswith("/_next/static/"):
        return "next_static"
    if p.startswith("/_next/image"):
        return "next_image"
    if p.startswith("/api/"):
        return "api"
    if p.endswith(("/feed", "/rss", ".rss", "/feed.xml", "/rss.xml")):
        return "feed"
    if _IMAGEN.search(p) or p.startswith("/album-covers/"):
        return "imagen"
    if _ESTATICO.search(p):
        return "estatico"
    if rsc:
        return "rsc"
    return "pagina"


def tipo_pagina(path: str, artistas: frozenset[str] = ARTISTAS_POR_DEFECTO) -> str | None:
    """portada · hub · discografia · legal · estudio · artist · album · song · person ·
    band · theme · place · concept · book · post · admin · cuenta · otra.

    `None` si el recurso no es una página."""
    p = (path or "/").rstrip("/") or "/"
    if p == "/":
        return "portada"
    if p.startswith("/biblioteca"):
        return "admin"
    if p.startswith("/legal"):
        return "legal"
    if p.startswith("/discografia"):
        return "discografia"
    if p in ("/login", "/logout", "/registro", "/olvide-password", "/reset-password",
             "/verificar-email", "/sesion", "/newsletter"):
        return "cuenta"
    segs = [s for s in p.split("/") if s]
    if segs[0] == "estudios":
        return "estudio" if len(segs) == 2 else "hub"
    if segs[0] in SECTIONS:
        return SECTIONS[segs[0]] if len(segs) == 2 else ("hub" if len(segs) == 1 else "otra")
    if segs[0] in artistas and 1 <= len(segs) <= 3:
        return ("artist", "album", "song")[len(segs) - 1]
    if p in STATIC_PATHS:
        return "hub"
    return "otra"


# --------------------------------------------------------------------------- #
# Personas que llegan desde un asistente de IA
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=1)
def _referencias() -> tuple[tuple[str, tuple[str, ...]], ...]:
    from app.services.accesos.clasificador import registro

    return tuple((k, tuple(v)) for k, v in registro().get("referencias_ia", {}).items())


@lru_cache(maxsize=1)
def _apps() -> tuple[tuple[str, re.Pattern], ...]:
    from app.services.accesos.clasificador import registro

    return tuple((k, re.compile(v, re.I)) for k, v in registro().get("apps_ia", {}).items())


def referencia_ia(referer_host: str | None, query: str, ua: str) -> str | None:
    """El asistente del que llega la visita: por el Referer, por `utm_source` (ChatGPT
    añade `utm_source=chatgpt.com` a sus enlaces) o porque es la app del asistente
    abriendo la web dentro de sí misma (Gemini en iOS)."""
    host = (referer_host or "").lower()
    m = re.search(r"(?:^|&)utm_source=([^&]+)", query or "")
    utm = m.group(1).lower() if m else ""
    for nombre, dominios in _referencias():
        for d in dominios:
            if host == d or host.endswith("." + d) or utm == d or utm.startswith(d):
                return nombre
    for nombre, patron in _apps():
        if patron.search(ua or ""):
            return nombre
    return None
