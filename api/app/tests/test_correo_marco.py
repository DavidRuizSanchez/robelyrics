"""El armazón común de los correos (`correo_marco`).

Lo que se vigila es lo que hacía ilegibles los correos antes del 30-11-2026: texto
en rgba con contraste de 3,2, letra de 10 px, enlaces azules de navegador sobre el
negro, y el fondo solo en el `<body>`, que Gmail quita.
"""
import re

from app.services import correo_marco as cm
from app.services.email import (
    render_admin_review_email,
    render_newsletter_confirm_email,
    render_newsletter_digest_email,
    render_newsletter_invite_email,
    render_reset_password_email,
    render_verify_email,
)

_PREHEADER = re.compile(r'<div style="display:none;[^"]*">.*?</div>', re.S)


def _sin_preheader(html: str) -> str:
    return _PREHEADER.sub("", html)


def _letras(html: str) -> list[float]:
    # El espaciador de las tablas lleva font-size:0 a propósito.
    return [float(x) for x in re.findall(r"font-size:\s*(\d+(?:\.\d+)?)px", _sin_preheader(html))
            if float(x) > 0]


def _correos() -> dict[str, str]:
    post = {"title": "T", "excerpt": "R", "url": "https://x/b", "kind_label": "Editorial",
            "published_at_human": "hoy", "image": "https://res.cloudinary.com/a/image/upload/v1/f.png"}
    revision = {"title": "T", "kind_label": "Noticia", "excerpt": "R", "source_name": "M",
                "source_url": "https://m", "approve_url": "https://x/ap", "reject_url": "https://x/re",
                "admin_url": "https://x/ad"}
    return {
        "verificar": render_verify_email("https://x/v")[0],
        "contraseña": render_reset_password_email("https://x/r")[0],
        "confirmar": render_newsletter_confirm_email("https://x/c")[0],
        "invitar": render_newsletter_invite_email("https://x/i")[0],
        "domingo": render_newsletter_digest_email([post], "https://x/baja", "https://x")[0],
        "revisión": render_admin_review_email([revision], "https://x/panel")[0],
        "revisión retenida": render_admin_review_email(
            [{**revision, "blocked_reason": "un verso"}], "https://x/panel")[0],
        "texto": cm.marco_texto("línea 1\n  línea 2 <b>", titular="Aviso"),
    }


def test_todos_los_correos_llevan_el_armazon():
    for nombre, html in _correos().items():
        assert 'name="viewport"' in html, nombre
        assert 'class="body"' in html, nombre
        assert "u + .body .gm-s" in html, nombre
        assert 'bgcolor="#0d0b0a"' in html, nombre
        assert "rgba(" not in html, nombre


def test_ninguna_letra_por_debajo_de_12():
    for nombre, html in _correos().items():
        assert min(_letras(html)) >= cm.LETRA_MINIMA, nombre


def test_ningun_enlace_sin_color():
    for nombre, html in _correos().items():
        for a in re.findall(r"<a\b[^>]*>", html):
            assert "color:" in a, (nombre, a)


def test_blindar_sube_el_texto_semitransparente():
    html = cm.blindar("<p style='color:rgba(237,228,211,0.35)'>x</p>")
    assert "color:#9c9284" in html
    assert cm.contraste("#9c9284") >= 4.5


def test_blindar_sube_los_grises_de_fondo_blanco():
    html = cm.blindar("<span style='color:#666'>x</span> <span style='color:#ede4d3'>y</span>")
    assert "color:#9c9284" in html
    assert "color:#ede4d3" in html  # lo que ya se leía no se toca


def test_blindar_no_toca_el_color_de_un_fondo():
    html = cm.blindar("<td style='background-color:#16130f;border-color:#2b2622'>x</td>")
    assert "background-color:#16130f" in html
    assert "border-color:#2b2622" in html


def test_granate_y_negro_como_texto():
    html = cm.blindar("<a style='background:#a83a3a;color:#0d0b0a'>a</a><p style='color:#a83a3a'>b</p>")
    assert "color:#ffffff" in html
    assert "color:#e85050" in html


def test_fondos_fuera_y_dentro_de_las_capas():
    fuera = cm.blindar("<div style='background:#191512'>x</div>")
    dentro = cm.blindar("<div style='background:#191512'>x</div>", en_capa=True)
    assert "background-image:linear-gradient(#191512,#191512)" in fuera
    assert "background-image" not in dentro


def test_el_domingo_deja_las_fotos_fuera_de_las_capas():
    html = _correos()["domingo"]
    capas = re.findall(r'<div class="gm-s"><div class="gm-d">(.*?)</div></div>', html, re.S)
    assert capas
    assert not any("<img" in c for c in capas)


def test_marco_texto_escapa_y_conserva_los_saltos():
    html = cm.marco_texto("a <b>\n  b", titular="T")
    assert "a &lt;b&gt;\n  b" in html
    assert "white-space:pre-wrap" in html


def test_una_retenida_sigue_sin_boton_de_aprobar():
    html = _correos()["revisión retenida"]
    assert "https://x/ap" not in html
    assert "Corregir" in html
