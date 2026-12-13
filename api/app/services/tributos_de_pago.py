"""Un tributo que cobra entrada no se promociona.

Criterio de David (13-12-2026): los conciertos "homenaje" de pago ("Robe con
orquesta", "el tributo más fiel") son gente ganando dinero con la música de Robe y
de su banda. La web no les hace publicidad, y menos en nombre de un homenaje.

Lo que se busca es la PROMOCIÓN de un espectáculo de tributo con entrada, no
cualquier "homenaje a Robe": una calle, una placa, un mural o un acto institucional
no son un grupo tributo cobrando. Por eso hacen falta las dos señales a la vez, un
espectáculo de tributo y dinero (entradas, precio, euros, taquilla).

Si en el texto sale alguien de Los Robe o de Extremoduro, no se descarta: un
concierto con ellos es su trabajo, y a ellos se les da brillo.

Determinista y sin red, como `source_guard`. Descartar de más deja un día sin
noticia, que es lo correcto; dejar pasar una promo es lo que molestó.
"""
from __future__ import annotations

import re
import unicodedata

# Espectáculos de tributo. No vale "homenaje a Robe" a secas: lo es una calle.
_TRIBUTO = re.compile(
    r"\b("
    r"bandas? tributo|grupos? tributo|bandas? homenaje|grupos? homenaje|"
    r"tributo a (robe|extremoduro|roberto iniesta)|"
    r"(concierto|espectaculo|show|gira) (de )?(tributo|homenaje)|"
    r"el tributo mas fiel|mejor tributo|"
    r"sinfonico extremo|en clave sinfonica|(robe|extremoduro) sinfonic[oa]|"
    r"(robe|extremoduro) con orquesta|versiones de (robe|extremoduro)"
    r")\b"
)

# Dinero: lo que convierte un homenaje en un negocio que promocionamos.
_DINERO = re.compile(
    r"(\bentradas?\b|\bprecio|\btaquilla|\bventa anticipada|\babono|"
    r"\d+\s?(€|euros?\b)|€\s?\d+|\bticketmaster|\bentradium|\bticketea|"
    r"\bwegow|\bentradas\.com|\bgiglon|\bdice\.fm)"
)

# Los Robe (los 6 músicos que sigue la cuenta oficial @robe.es, leído el
# 12-12-2026, y en `band_memberships`) y Extremoduro. Con ellos en el cartel es su
# trabajo, no un tributo ajeno. Van por nombre y no por "Los Robe": el post #65 se
# inventó un tributo con ese nombre.
_MUSICOS_DE_ROBE = re.compile(
    r"\b("
    r"lorenzo gonzalez|woody amores|alber fuentes|carlitos perez|"
    r"david lerman|alvaro rodriguez barroso|"
    r"uoho|inaki anton|jose ignacio cantera|miguel colino"
    r")\b"
)


def _norm(texto: str) -> str:
    sin_tildes = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in sin_tildes if not unicodedata.combining(c)).lower()


def promo_tributo_de_pago(titulo: str, cuerpo: str = "") -> str | None:
    """El motivo si el texto promociona un tributo con entrada; None si no.

    `cuerpo` es el artículo entero cuando lo hay. Sin él se juzga solo el titular,
    que casi nunca trae el precio, así que se deja pasar.
    """
    texto = _norm(f"{titulo}\n{cuerpo}")
    tributo = _TRIBUTO.search(texto)
    if not tributo:
        return None
    if _MUSICOS_DE_ROBE.search(texto):
        return None
    dinero = _DINERO.search(texto)
    if not dinero:
        return None
    return (
        f"promociona un tributo de pago («{tributo.group(0)}», «{dinero.group(0).strip()}»): "
        "no se hace publicidad de tributos que cobran entrada (David, 13-12-2026)"
    )
