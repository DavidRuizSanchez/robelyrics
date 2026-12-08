"""El armazón común de todos los correos: el del domingo, para el resto.

Hasta el 30-11-2026 cada correo escribía su `<body>` a mano. Todos llevaban el
fondo en el body (Gmail lo quita), texto en `rgba` (Outlook no lo entiende) con
contrastes de 3,2, letra de 10 px y ningún viewport. Y en Gmail para iPhone con
modo oscuro se veían al revés: fondo blanco y texto oscuro. El correo del
domingo se arregló así en el PR #192, probado en el iPhone de David:

- El fondo va en una tabla a todo el ancho con `bgcolor` y además como
  `background-image`, que Gmail no invierte.
- El texto va dentro de dos capas (`capa`) con `mix-blend-mode`, que solo casan
  en Gmail (mete un `<u>` delante del body) y deshacen la inversión. Las fotos
  van FUERA de las capas.

`marco` monta el armazón y `blindar` adapta el HTML que ya escribía cada
remitente, para no reescribir quince tarjetas a mano: pasa los `rgba` a HEX con
un contraste mínimo, repite cada fondo como imagen y sube a 12 px la letra más
pequeña.
"""
from __future__ import annotations

import html as _html
import re

# Paleta en HEX. Contrastes WCAG sobre el fondo: papel 15,6 · resumen 12,4 ·
# secundario 8,5 · pie 6,4 · acento 5,3. Blanco sobre granate, 6,3.
C_FONDO = "#0d0b0a"
C_TARJETA = "#16130f"
C_LINEA = "#2b2622"
C_PAPEL = "#ede4d3"
C_RESUMEN = "#d6ccbb"
C_SECUNDARIO = "#b3a999"
C_PIE = "#9c9284"
C_ACENTO = "#e85050"
C_GRANATE = "#a83a3a"
C_OCRE = "#b08a2a"
C_OCRE_BOTON = "#7d6320"

MONO = "'Courier New',monospace"
LETRA_MINIMA = 12


def fondo(color: str) -> str:
    """Estilo de fondo que Gmail no invierte."""
    return f"background:{color};background-image:linear-gradient({color},{color});"


def capa(contenido: str) -> str:
    """Envuelve TEXTO para que Gmail en modo oscuro no lo invierta. Nunca fotos."""
    return f'<div class="gm-s"><div class="gm-d">{contenido}</div></div>'


def etiqueta(texto: str, color: str = C_ACENTO, margen: str = "0 0 10px") -> str:
    return (
        f'<p style="margin:{margen};font-family:{MONO};font-size:12px;'
        f'line-height:18px;letter-spacing:1.5px;text-transform:uppercase;color:{color};">'
        f"{texto}</p>"
    )


def boton(url: str, texto: str, color: str = C_GRANATE, *, secundario: bool = False) -> str:
    """Botón de tabla, de más de 44 px de alto. El secundario va con borde y sin relleno.

    Pensado para el cuerpo de `marco(capas=True)`: no lleva capa propia (dos
    capas anidadas volverían a invertir el texto).
    """
    if secundario:
        celda = f"border:1px solid {C_SECUNDARIO};"
        color_texto = C_PAPEL
    else:
        celda = f"background:{color};"
        color_texto = "#ffffff"
    bgcolor = "" if secundario else f' bgcolor="{color}"'
    return (
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
        'style="display:inline-table;margin:14px 8px 0 0;">'
        f'<tr><td{bgcolor} style="{celda}border-radius:2px;">'
        f'<a href="{url}" style="display:inline-block;padding:13px 22px;'
        f"font-family:Georgia,serif;font-size:16px;line-height:20px;font-weight:bold;"
        f'color:{color_texto};text-decoration:none;">{texto}</a>'
        "</td></tr></table>"
    )


# --------------------------------------------------------------------------- #
# blindar: el HTML que ya escribía cada remitente, legible en todos los clientes
# --------------------------------------------------------------------------- #
_RGBA = re.compile(
    r"rgba\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*([0-9.]+)\s*\)", re.I
)
# `color:` como propiedad, no el final de `background-color:` ni de `border-color:`.
_COLOR_TEXTO = re.compile(
    r"(?<![-\w])(color\s*:\s*)" + _RGBA.pattern, re.I
)
_FONDO_HEX = re.compile(
    r"(?<![-\w])(background(?:-color)?\s*:\s*)(#[0-9a-fA-F]{6}|#[0-9a-fA-F]{3})\s*;?"
)
_LETRA = re.compile(r"font-size\s*:\s*(\d+(?:\.\d+)?)px", re.I)


def _hex(r: float, g: float, b: float) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(max(0, min(255, round(c))) for c in (r, g, b)))


def _mezcla(r: int, g: int, b: int, a: float, sobre: str = C_FONDO) -> str:
    fr, fg, fb = (int(sobre[i:i + 2], 16) for i in (1, 3, 5))
    a = max(0.0, min(1.0, a))
    return _hex(r * a + fr * (1 - a), g * a + fg * (1 - a), b * a + fb * (1 - a))


def _color_de_texto(m: re.Match) -> str:
    """Un texto semitransparente pasa a un color de la paleta con contraste.

    Mezclarlo tal cual daría lo mismo que se veía: el papel al 35 % sobre el
    fondo es un 2,9. Se sube al escalón que corresponde a su peso.
    """
    prefijo = m.group(1)
    r, g, b, a = int(m.group(2)), int(m.group(3)), int(m.group(4)), float(m.group(5))
    if a >= 0.85:
        color = _mezcla(r, g, b, a)
    elif a >= 0.7:
        color = C_RESUMEN
    elif a >= 0.5:
        color = C_SECUNDARIO
    else:
        color = C_PIE
    return f"{prefijo}{color}"


def _rgba_restante(m: re.Match) -> str:
    # Bordes y fondos: la mezcla es exacta. Un divisor por debajo del 20 % no se
    # veía (el papel al 8 % es #1f1c1a sobre el fondo): sube a la línea de la paleta.
    if float(m.group(4)) < 0.2:
        return C_LINEA
    return _mezcla(int(m.group(1)), int(m.group(2)), int(m.group(3)), float(m.group(4)))


def _fondo_como_imagen(m: re.Match) -> str:
    color = m.group(2)
    if len(color) == 4:
        color = "#" + "".join(c * 2 for c in color[1:])
    return f"{m.group(1)}{color};background-image:linear-gradient({color},{color});"


def _letra_minima(m: re.Match) -> str:
    return f"font-size:{max(float(m.group(1)), LETRA_MINIMA):g}px"


def _luminancia(color: str) -> float:
    canales = []
    for i in (1, 3, 5):
        c = int(color[i:i + 2], 16) / 255
        canales.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    r, g, b = canales
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contraste(color: str, sobre: str = C_FONDO) -> float:
    """Contraste WCAG entre dos colores HEX de seis cifras."""
    a, b = sorted((_luminancia(color), _luminancia(sobre)), reverse=True)
    return (a + 0.05) / (b + 0.05)


_TEXTO_HEX = re.compile(r"(?<![-\w])(color\s*:\s*)(#[0-9a-fA-F]{6}|#[0-9a-fA-F]{3})\b")
_ENLACE = re.compile(r"<a\b[^>]*>", re.I)


def _texto_legible(m: re.Match) -> str:
    """Un gris pensado para fondo blanco (#666, #888) no se lee sobre el negro."""
    color = m.group(2)
    if len(color) == 4:
        color = "#" + "".join(c * 2 for c in color[1:])
    if contraste(color.lower()) < 4.5:
        color = C_PIE
    return f"{m.group(1)}{color}"


def _enlace_con_color(m: re.Match) -> str:
    """Un enlace sin color propio saldría azul de navegador sobre el negro."""
    etiqueta_a = m.group(0)
    if re.search(r"(?<![-\w])color\s*:", etiqueta_a, re.I):
        return etiqueta_a
    estilo = re.search(r"style\s*=\s*(['\"])", etiqueta_a, re.I)
    if estilo:
        pos = estilo.end()
        return f"{etiqueta_a[:pos]}color:{C_ACENTO};{etiqueta_a[pos:]}"
    return etiqueta_a[:2] + f' style="color:{C_ACENTO};"' + etiqueta_a[2:]


def blindar(html: str, *, en_capa: bool = False) -> str:
    """Adapta HTML escrito a mano: sin rgba, letra ≥ 12 px y fondos según dónde van.

    Fuera de las capas, un fondo se repite como imagen, que Gmail no invierte.
    DENTRO de las capas va al revés: las capas deshacen la inversión de todo lo
    que Gmail invierte (texto, bordes, fondos de color), así que un fondo como
    imagen, que no se invirtió, saldría deshecho y claro. Ahí se queda en color.
    """
    html = _COLOR_TEXTO.sub(_color_de_texto, html)
    html = _RGBA.sub(_rgba_restante, html)
    # Texto granate sobre el fondo: 2,9 de contraste. Pasa al acento (5,3).
    html = re.sub(r"(?<![-\w])(color\s*:\s*)#a83a3a", rf"\g<1>{C_ACENTO}", html, flags=re.I)
    # Texto del color del fondo: solo se escribe así sobre un botón relleno, y
    # sobre el granate da 2,8. Pasa a blanco (6,3).
    html = re.sub(r"(?<![-\w])(color\s*:\s*)#0d0b0a", r"\g<1>#ffffff", html, flags=re.I)
    html = _TEXTO_HEX.sub(_texto_legible, html)
    html = _ENLACE.sub(_enlace_con_color, html)
    if en_capa:
        html = re.sub(r"background-image\s*:\s*linear-gradient\([^)]*\)\s*;?", "", html)
    else:
        html = _FONDO_HEX.sub(_fondo_como_imagen, html)
        # Un fondo que ya traía su imagen no la lleva dos veces.
        html = re.sub(
            r"(background-image:linear-gradient\((#[0-9a-f]{6}),\2\);)\s*"
            r"background-image:linear-gradient\(\2,\2\);?",
            r"\1", html,
        )
    # Etiquetas en mono con 3 px entre letras: en un móvil se partían en dos líneas.
    html = re.sub(r"letter-spacing\s*:\s*([3-9](?:\.\d+)?)px", "letter-spacing:2px", html)
    return _LETRA.sub(_letra_minima, html)


# --------------------------------------------------------------------------- #
# El armazón
# --------------------------------------------------------------------------- #
def marco(
    cuerpo: str,
    *,
    titular: str,
    etiqueta_superior: str = "entre interiores",
    entradilla: str = "",
    preheader: str = "",
    pie: str = "",
    site_url: str | None = None,
    ancho: int = 580,
    capas: bool = True,
) -> str:
    """Correo completo con el armazón del domingo.

    `cuerpo` y `pie` se blindan. Con `capas=True` el cuerpo entero va dentro de
    las capas anti-inversión, que es lo correcto si no lleva fotos; quien pinta
    fotos pasa `capas=False`, envuelve él su texto con `capa` y pone los fondos
    fuera, como el correo del domingo.
    """
    from app.services.email import _site_url

    base = (site_url or _site_url()).rstrip("/")
    cuerpo = blindar(cuerpo, en_capa=capas)
    if capas:
        cuerpo = capa(cuerpo)
    pie = blindar(pie, en_capa=True)
    preheader = _html.escape(preheader.strip() or titular, quote=False)
    relleno = "&#847;&zwnj;&nbsp;" * 40
    entradilla_html = (
        f'<p style="margin:0;font-family:Georgia,serif;font-style:italic;font-size:17px;'
        f'line-height:26px;color:{C_SECUNDARIO};">{entradilla}</p>'
        if entradilla else ""
    )
    pie_html = (
        '<tr><td style="padding:28px 2px 0;">'
        + capa(
            f'<div style="margin:0;padding:18px 0 0;border-top:1px solid {C_LINEA};'
            f'font-family:Georgia,serif;font-size:13px;line-height:21px;color:{C_PIE};">'
            f"{pie}</div>"
        )
        + "</td></tr>"
        if pie else ""
    )
    cabecera = capa(
        etiqueta(etiqueta_superior)
        + f'<h1 style="margin:0 0 8px;font-family:Georgia,serif;font-size:28px;'
        f'line-height:34px;font-weight:normal;color:{C_PAPEL};">{titular}</h1>'
        + entradilla_html
    )
    return f"""\
<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="dark">
<meta name="supported-color-schemes" content="dark">
<title>{_html.escape(titular, quote=False)} · Entre Interiores</title>
<style>
  @media only screen and (max-width:620px) {{
    .marco {{ padding:20px 12px 28px !important; }}
    .pad {{ padding:20px 18px 24px !important; }}
  }}
  /* Gmail para iPhone con modo oscuro invierte los correos oscuros. Estas dos
     capas solo casan dentro de Gmail (pone un <u> delante del body) y deshacen
     la inversión del texto. Ver app/services/correo_marco.py. */
  u + .body .gm-s {{ background:#000; mix-blend-mode:screen; }}
  u + .body .gm-d {{ background:#000; mix-blend-mode:difference; }}
</style>
</head>
<body class="body" style="margin:0;padding:0;background:{C_FONDO};">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:{C_FONDO};font-size:1px;line-height:1px;">{preheader}{relleno}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{C_FONDO}" style="{fondo(C_FONDO)}">
  <tr>
    <td align="center" class="marco" bgcolor="{C_FONDO}" style="{fondo(C_FONDO)}padding:32px 16px 40px;">
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{C_FONDO}" style="max-width:{ancho}px;{fondo(C_FONDO)}">
        <tr>
          <td align="center" style="padding:0 0 24px;">
            <a href="{base}" style="color:{C_PAPEL};text-decoration:none;display:inline-block;">
              <img src="{base}/logo-bomba-light-256.png" width="88" height="88"
                   alt="Entre Interiores"
                   style="display:block;border:0;outline:none;width:88px;height:88px;" />
            </a>
          </td>
        </tr>
        <tr>
          <td style="padding:0 2px 22px;">
            {cabecera}
          </td>
        </tr>
        <tr>
          <td style="font-family:Georgia,serif;font-size:17px;line-height:27px;color:{C_RESUMEN};">
            {cuerpo}
          </td>
        </tr>
        {pie_html}
      </table>
    </td>
  </tr>
</table>
</body>
</html>"""


def marco_texto(texto: str, *, titular: str, etiqueta_superior: str = "entre interiores · admin") -> str:
    """Para los avisos que solo tienen texto (antes, un `<pre>` sobre blanco).

    Respeta los saltos y la alineación, en mono de 14 px, que es lo que permite
    leer las columnas de esos informes.
    """
    cuerpo = (
        f'<div style="margin:0;padding:20px 22px;{fondo(C_TARJETA)}border:1px solid {C_LINEA};'
        f"font-family:{MONO};font-size:14px;line-height:22px;color:{C_RESUMEN};"
        f'white-space:pre-wrap;word-break:break-word;">{_html.escape(texto, quote=False)}</div>'
    )
    return marco(cuerpo, titular=_html.escape(titular, quote=False),
                 etiqueta_superior=etiqueta_superior, preheader=texto[:140], ancho=640)
