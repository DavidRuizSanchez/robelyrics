"""Rastreador propio, tipo Screaming Frog (02-12-2026).

El monitor de cambios solo visita las URLs del sitemap. Esto recorre la web como un
buscador: desde la portada, siguiendo los enlaces internos, para saber

  - a qué profundidad queda cada página (clics desde la portada);
  - cuántas páginas la enlazan, en total y desde el cuerpo (`<main>`, sin menú ni pie);
  - qué páginas del sitemap no enlaza nadie (huérfanas);
  - qué enlaces internos llevan a una redirección o a un error. Es lo que explica
    que Googlebot reciba 3xx: cada uno es un rastreo de más.

Puro salvo `rastrear`, que recibe el cliente HTTP (los tests le pasan uno falso).
"""
from __future__ import annotations

import logging
import re
from collections import deque
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

USER_AGENT = "EntreInteriores-Monitor/1.0 (+https://entreinteriores.com)"
HOSTS = {"entreinteriores.com", "www.entreinteriores.com"}
# `cdn-cgi` es de Cloudflare (el enlace de protección de email sale en todas las
# páginas): a través del Next interno da 404 y no es nuestro.
FUERA = re.compile(r"^/(biblioteca|api|_next|cdn-cgi|login|logout|registro|sesion|"
                   r"olvide-password|reset-password|verificar-email)(/|$)")
_RECURSO = re.compile(r"\.(png|jpe?g|gif|webp|avif|svg|ico|css|js|xml|txt|pdf|json|csv|zip|"
                      r"mp3|mp4)$", re.I)


def normalizar(href: str, desde: str, base_host: str | None = None) -> str | None:
    """Ruta interna de un enlace, sin query ni fragmento, o None si no es una página
    nuestra que rastrear."""
    if not href or href.startswith(("mailto:", "tel:", "javascript:", "#")):
        return None
    url = urlsplit(urljoin(f"https://entreinteriores.com{desde}", href))
    if url.scheme not in ("http", "https"):
        return None
    if url.hostname not in HOSTS and url.hostname != base_host:
        return None
    path = url.path or "/"
    if path != "/":
        path = path.rstrip("/")
    if FUERA.match(path) or _RECURSO.search(path):
        return None
    return path


def enlaces(html: str, path: str) -> tuple[set[str], set[str], bool]:
    """(todos los enlaces internos, los del cuerpo `<main>`, si la página es noindex)."""
    soup = BeautifulSoup(html, "html.parser")
    todos = {p for a in soup.find_all("a", href=True) if (p := normalizar(a["href"], path))}
    main = soup.find("main")
    cuerpo = ({p for a in main.find_all("a", href=True) if (p := normalizar(a["href"], path))}
              if main else set())
    robots = " ".join(m.get("content", "") for m in soup.find_all("meta", attrs={"name": "robots"}))
    return todos - {path}, cuerpo - {path}, "noindex" in robots.lower()


@dataclass
class Pagina:
    path: str
    depth: int | None = None
    status: int = 0
    redirect_to: str | None = None
    noindex: bool = False
    in_sitemap: bool = False
    inlinks: set[str] = field(default_factory=set)
    inlinks_main: set[str] = field(default_factory=set)


def rastrear(client, base: str, sitemap: set[str], *, maximo: int = 3000) -> dict[str, Pagina]:
    """Recorrido en anchura desde la portada. `client.get(url)` → respuesta con
    `status_code`, `headers` y `text` (sin seguir redirecciones)."""
    paginas: dict[str, Pagina] = {p: Pagina(p, in_sitemap=True) for p in sitemap}
    paginas.setdefault("/", Pagina("/"))
    paginas["/"].depth = 0
    cola: deque[str] = deque(["/"])
    vistas: set[str] = set()
    while cola and len(vistas) < maximo:
        path = cola.popleft()
        if path in vistas:
            continue
        vistas.add(path)
        pag = paginas[path]
        try:
            r = client.get(base.rstrip("/") + path)
        except Exception as exc:  # noqa: BLE001 — una página caída no para el rastreo
            logger.warning("[rastreo] %s: %s", path, exc)
            continue
        pag.status = r.status_code
        if 300 <= r.status_code < 400:
            destino = normalizar(r.headers.get("location", ""), path, urlsplit(base).hostname)
            pag.redirect_to = destino
            # El destino puede estar ya en el diccionario por venir del sitemap, sin
            # profundidad ni visita: se le da la de la redirección y se encola igual.
            if destino and destino != path:
                d = paginas.setdefault(destino, Pagina(destino))
                if d.depth is None:
                    d.depth = pag.depth
                    cola.append(destino)
            continue
        if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
            continue
        todos, cuerpo, pag.noindex = enlaces(r.text, path)
        for destino in todos:
            d = paginas.setdefault(destino, Pagina(destino))
            d.inlinks.add(path)
            if destino in cuerpo:
                d.inlinks_main.add(path)
            if d.depth is None:
                d.depth = (pag.depth or 0) + 1
                cola.append(destino)
    # Las del sitemap a las que no se llega por enlaces: se piden igual para saber su
    # estado, pero se quedan sin profundidad (huérfanas).
    for path, pag in paginas.items():
        if path not in vistas and pag.in_sitemap and len(vistas) < maximo:
            vistas.add(path)
            try:
                r = client.get(base.rstrip("/") + path)
                pag.status = r.status_code
                if 300 <= r.status_code < 400:
                    pag.redirect_to = normalizar(r.headers.get("location", ""), path,
                                                 urlsplit(base).hostname)
            except Exception:  # noqa: BLE001
                pass
    return paginas


def sitemap_paths(xml: str) -> set[str]:
    return {p for loc in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml or "")
            if (p := normalizar(loc, "/"))}
