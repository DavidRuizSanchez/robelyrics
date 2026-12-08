"""Los resultados de Google llegan envueltos en `google.com/goto?url=…`.

Medido el 08-12-2026 con DataForSEO: TODAS las URLs orgánicas venían como
`https://google.com/goto?url=CAES…` y su `domain` decía `google.com`. Así, nada de lo
que abre las páginas de resultados funcionaba: `_material_web` del análisis de canción
y `material_web` de los discos descargaban la redirección (o se quedaban en
`consent.google.com`, que `fetch_article` da por «sin artículo»), y `serp_intent`
clasificaba cada SERP por un dominio que era siempre Google. `resolve_poisoned_results`
no lo arregla y cobra el doble (mismo día, misma consulta).

Lo que sí funciona: el `breadcrumb` trae el dominio real («https://findevalencia.es ›
evento») sin abrir nada, y la redirección, seguida a mano, acaba en la página de
verdad (301 a www.google.com, 302 al destino). Se sigue salto a salto y se para en el
primer host que no es de Google: no hace falta descargar la página de destino.

Pero si se piden muchas seguidas desde la misma IP, Google deja de redirigir y sirve una
página intermedia sin el destino (medido el mismo día: 5 de 8 resueltas en la primera
tanda, 0 de 8 en la segunda). Eso no se esquiva: se resuelve solo lo que se va a abrir,
de una en una y con pausa, y si Google frena se deja de pedir un rato (`url_de`).
"""
from __future__ import annotations

import logging
import time
from urllib.parse import urljoin, urlparse

import httpx

logger = logging.getLogger(__name__)

MAX_SALTOS = 6
# Mismo navegador que `article_extract`: sin disfrazar nada.
_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def _host(url: str) -> str:
    try:
        return (urlparse(url).netloc or "").lower().split(":")[0]
    except ValueError:
        return ""


def es_de_google(url: str) -> bool:
    h = _host(url)
    return h == "google.com" or h.endswith(".google.com")


def es_goto(url: str) -> bool:
    return es_de_google(url) and urlparse(url).path.rstrip("/") in ("/goto", "/url")


def dominio_de_breadcrumb(breadcrumb: str | None) -> str:
    """«https://www.findevalencia.es › evento» → «findevalencia.es». Vacío si no es una URL
    (Google pone ahí a veces «2 reacciones · hace 2 años»)."""
    primero = (breadcrumb or "").split("›")[0].strip()
    if not primero.startswith("http"):
        return ""
    h = _host(primero)
    return h[4:] if h.startswith("www.") else h


def resolver(url: str, *, timeout: float = 8.0, client: httpx.Client | None = None
             ) -> str | None:
    """El destino real de un `goto`, o None si no se llega. Una URL que no es `goto` se
    devuelve tal cual."""
    if not es_goto(url):
        return url
    propio = client is None
    c = client or httpx.Client(timeout=timeout, headers={"User-Agent": _UA})
    try:
        actual = url
        for _ in range(MAX_SALTOS):
            r = c.get(actual, follow_redirects=False)
            destino = r.headers.get("location")
            if not destino or r.status_code not in (301, 302, 303, 307, 308):
                return None
            actual = urljoin(actual, destino)
            if not es_de_google(actual):
                return actual
        return None
    except httpx.HTTPError as exc:
        logger.info("[serp_goto] no se pudo resolver %s: %s", url[:60], exc)
        return None
    finally:
        if propio:
            c.close()


PAUSA_S = 0.8
FRENO_S = 300
_CACHE: dict[str, str | None] = {}
_frenado_hasta = 0.0


def dominio_de_item(item: dict) -> str:
    """El dominio real de un resultado orgánico de DataForSEO: el del breadcrumb, o el
    `domain` si no es el de Google (que es lo que pone cuando la URL viene envuelta)."""
    d = dominio_de_breadcrumb(item.get("breadcrumb"))
    if d:
        return d
    d = (item.get("domain") or "").lower().removeprefix("www.")
    return "" if d == "google.com" or d.endswith(".google.com") else d


def url_de(hit: dict) -> str:
    """La URL que se puede abrir de un resultado de `web_research`, o "" si no se sabe.

    Una a una, con pausa y con caché. Si Google sirve su página intermedia, se deja de
    pedir durante `FRENO_S` segundos: insistir es justo lo que hace que frene."""
    global _frenado_hasta
    url = hit.get("url") or ""
    if not es_goto(url):
        return url
    if url in _CACHE:
        return _CACHE[url] or ""
    if time.monotonic() < _frenado_hasta:
        return ""
    destino = resolver(url)
    _CACHE[url] = destino
    if destino is None:
        _frenado_hasta = time.monotonic() + FRENO_S
        logger.info("[serp_goto] Google no redirige: se deja de resolver %d s", FRENO_S)
        return ""
    time.sleep(PAUSA_S)
    return destino
