"""Rastreador propio (`app/services/accesos/rastreo.py`, 02-12-2026), con un cliente falso."""
from __future__ import annotations

from dataclasses import dataclass, field

from app.services.accesos.rastreo import enlaces, normalizar, rastrear, sitemap_paths


@dataclass
class _Resp:
    status_code: int
    text: str = ""
    headers: dict = field(default_factory=dict)


def _html(cuerpo: list[str], menu: list[str] = (), robots: str = "") -> str:
    meta = f'<meta name="robots" content="{robots}">' if robots else ""
    nav = "".join(f'<a href="{h}">m</a>' for h in menu)
    main = "".join(f'<a href="{h}">c</a>' for h in cuerpo)
    return f"<html><head>{meta}</head><body><nav>{nav}</nav><main>{main}</main></body></html>"


class _Cliente:
    def __init__(self, web: dict[str, _Resp]):
        self.web = web
        self.pedidas: list[str] = []

    def get(self, url: str):
        path = url.removeprefix("http://web:3000")
        self.pedidas.append(path)
        if path not in self.web:
            return _Resp(404, "", {"content-type": "text/html"})
        return self.web[path]


def _ok(html: str) -> _Resp:
    return _Resp(200, html, {"content-type": "text/html; charset=utf-8"})


def test_normalizar_rutas_internas():
    assert normalizar("/robe/", "/") == "/robe"
    assert normalizar("https://entreinteriores.com/blog?page=2#x", "/") == "/blog"
    assert normalizar("destrozares", "/robe/") == "/robe/destrozares"
    assert normalizar("https://otra.com/robe", "/") is None
    assert normalizar("/biblioteca/admin", "/") is None
    assert normalizar("/_next/static/a.js", "/") is None
    assert normalizar("/og/robe.png", "/") is None
    assert normalizar("/datos/once-canciones.csv", "/") is None
    assert normalizar("/cdn-cgi/l/email-protection", "/") is None
    assert normalizar("mailto:hola@x.com", "/") is None
    # Una redirección del Next interno vuelve con su propio host.
    assert normalizar("http://web:3000/robe", "/", "web") == "/robe"


def test_enlaces_del_cuerpo_frente_a_menu_y_noindex():
    todos, cuerpo, noindex = enlaces(_html(["/a", "/b"], menu=["/a", "/c", "/"]), "/x")
    assert todos == {"/a", "/b", "/c", "/"}
    assert cuerpo == {"/a", "/b"}
    assert not noindex
    assert enlaces(_html([], robots="noindex, follow"), "/x")[2]


def test_profundidad_enlaces_entrantes_huerfanas_y_redirecciones():
    web = {
        "/": _ok(_html(["/robe", "/vieja"], menu=["/blog"])),
        "/robe": _ok(_html(["/robe/disco"], menu=["/blog"])),
        "/blog": _ok(_html([], menu=["/blog"])),
        "/robe/disco": _ok(_html(["/rota"])),
        # Enlace interno a una URL vieja: redirige a una página que solo está en el sitemap.
        "/vieja": _Resp(308, "", {"location": "http://web:3000/nueva"}),
        "/nueva": _ok(_html([])),
        "/huerfana": _ok(_html(["/robe"])),
    }
    cli = _Cliente(web)
    pags = rastrear(cli, "http://web:3000", {"/", "/robe", "/blog", "/nueva", "/huerfana"})

    assert pags["/"].depth == 0
    assert pags["/robe"].depth == 1 and pags["/blog"].depth == 1
    assert pags["/robe/disco"].depth == 2 and not pags["/robe/disco"].in_sitemap
    assert pags["/robe/disco"].inlinks_main == {"/robe"}
    # /blog sale en el menú de todas: muchos entrantes, ninguno desde el cuerpo.
    assert pags["/blog"].inlinks == {"/", "/robe"} and pags["/blog"].inlinks_main == set()
    # La redirección: el origen queda registrado y el destino, aunque ya viniera del
    # sitemap, se visita con la profundidad de quien redirige.
    assert pags["/vieja"].status == 308 and pags["/vieja"].redirect_to == "/nueva"
    assert pags["/vieja"].inlinks == {"/"}
    assert pags["/nueva"].depth == 1 and pags["/nueva"].status == 200
    # Enlace roto desde el cuerpo.
    assert pags["/rota"].status == 404 and pags["/rota"].inlinks_main == {"/robe/disco"}
    # La huérfana se pide para saber su estado, pero sin profundidad ni entrantes.
    assert pags["/huerfana"].status == 200 and pags["/huerfana"].depth is None
    assert pags["/huerfana"].inlinks == set()
    # Cada página se pide una sola vez.
    assert len(cli.pedidas) == len(set(cli.pedidas))


def test_maximo_corta_el_rastreo():
    web = {"/": _ok(_html([f"/p{i}" for i in range(50)]))}
    web.update({f"/p{i}": _ok(_html([])) for i in range(50)})
    cli = _Cliente(web)
    rastrear(cli, "http://web:3000", {"/"}, maximo=10)
    assert len(cli.pedidas) == 10


def test_sitemap_paths():
    xml = ("<urlset><url><loc>https://entreinteriores.com/</loc></url>"
           "<url><loc> https://entreinteriores.com/robe/ </loc></url>"
           "<url><loc>https://otra.com/x</loc></url></urlset>")
    assert sitemap_paths(xml) == {"/", "/robe"}
