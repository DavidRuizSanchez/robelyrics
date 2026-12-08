"""Mapas de prensa del homenaje a Robe: el mapa entero y un recorte por zona, en SVG.

    python3 api/scripts/pr/build_press_mapas.py

Corre en el HOST, después de `build_press_homenaje.py`. Dibuja con la misma
base que la página (`base` de `datos-mapa-robe.json`: provincias ya proyectadas a
1000×720, Canarias y el recuadro de América) y los mismos puntos, así que lo que
recibe un medio es lo que verá en la web. Solo los lugares de la zona llevan
nombre; el resto del mapa queda en gris para situar.

Escribe `data/estudio/homenaje/prensa/mapas/<zona>.svg`. El PNG lo saca después
un navegador (cualquier Chrome), porque el texto necesita sus fuentes.
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
MAPA = REPO / "web" / "components" / "estudio" / "mapa-robe" / "datos-mapa-robe.json"
ZONAS = REPO / "data" / "estudio" / "homenaje" / "prensa" / "zonas" / "zonas.json"
SALIDA = REPO / "data" / "estudio" / "homenaje" / "prensa" / "mapas"

FONDO, TIERRA, LINEA = "#0d0b0a", "#1a1613", "#3a332d"
ZONA, PUNTO, OTRO, ORO, PAPEL, SUAVE = "#2b1b18", "#e85050", "#4a3f38", "#f0c53f", "#ede4d3", "#b3a999"

# Cómo se nombra la zona en el titular: la forma oficial que usa su prensa.
NOMBRE_PRENSA = {"Vizcaya": "Bizkaia", "Guipúzcoa": "Gipuzkoa", "Álava": "Araba/Álava",
                 "Baleares": "Illes Balears"}

ANCHO_PNG, ALTO_PNG = 1600, 1200  # 4:3


def _anillos(d: str) -> list[list[tuple[float, float]]]:
    anillos, actual = [], []
    for cmd, x, y in re.findall(r"([MLZ])\s*(?:(-?[\d.]+)\s+(-?[\d.]+))?", d):
        if cmd == "M":
            if actual:
                anillos.append(actual)
            actual = [(float(x), float(y))]
        elif cmd == "L":
            actual.append((float(x), float(y)))
        elif cmd == "Z" and actual:
            anillos.append(actual)
            actual = []
    if actual:
        anillos.append(actual)
    return anillos


def _dentro(px: float, py: float, d: str) -> bool:
    dentro = False
    for anillo in _anillos(d):
        n = len(anillo)
        for i in range(n):
            (x1, y1), (x2, y2) = anillo[i], anillo[(i + 1) % n]
            if (y1 > py) != (y2 > py) and px < (x2 - x1) * (py - y1) / (y2 - y1) + x1:
                dentro = not dentro
    return dentro


def _vista(puntos: list[dict], ancho: float, alto: float) -> tuple[float, float, float, float]:
    """Caja 4:3 alrededor de los puntos, con margen y un tamaño mínimo."""
    xs, ys = [p["x"] for p in puntos], [p["y"] for p in puntos]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    w = max(max(xs) - min(xs) + 110, 170)
    h = max(max(ys) - min(ys) + 100, 128)
    if w / h > 4 / 3:
        h = w * 3 / 4
    else:
        w = h * 4 / 3
    # La zona va un poco por debajo del centro: arriba van el titular y el subtítulo.
    x0 = min(max(cx - w / 2, -40), ancho - w + 40)
    y0 = min(max(cy - h / 2 - h * 0.08, -80), alto - h + 40)
    return x0, y0, w, h


def svg(base: dict, puntos: list[dict], zona: dict | None) -> str:
    ancho, alto = base["ancho"], base["alto"]
    if zona:
        de_zona = [p for p in puntos if (p["prov"] if p["pais"] == "España" else p["pais"]) == zona["zona"]]
        x0, y0, w, h = _vista(de_zona, ancho, alto)
        provincias_zona = {i for i, d in enumerate(base["provincias"])
                           if any(_dentro(p["x"], p["y"], d) for p in de_zona)}
    else:
        de_zona, provincias_zona = [], set()
        h = ancho * 3 / 4 + 80
        x0, y0, w = -20, -70, h * 4 / 3
    escala = w / 1000  # tamaños relativos a la vista, para que el recorte no los agrande
    trazo = 0.9 * escala

    partes = [f'<rect x="{x0 - 50}" y="{y0 - 50}" width="{w + 100}" height="{h + 100}" fill="{FONDO}"/>']
    for clave in ("recuadro_canarias", "recuadro_america"):
        x, y, rw, rh = base[clave]
        partes.append(f'<rect x="{x}" y="{y}" width="{rw}" height="{rh}" fill="none" '
                      f'stroke="{LINEA}" stroke-width="{trazo}" stroke-dasharray="{3*escala} {3*escala}"/>')
    for i, d in enumerate(base["provincias"] + base["canarias"] + base["america"]):
        relleno = ZONA if i in provincias_zona else TIERRA
        partes.append(f'<path d="{d}" fill="{relleno}" stroke="{LINEA}" stroke-width="{trazo}"/>')

    ids_zona = {p["id"] for p in de_zona}
    for p in puntos:
        if p["id"] in ids_zona:
            continue
        r = 2.4 * escala * (1.6 if not zona else 1)
        color = PUNTO if not zona else OTRO
        partes.append(f'<circle cx="{p["x"]}" cy="{p["y"]}" r="{r}" fill="{color}" opacity="{0.85 if not zona else 0.7}"/>')
    for p in de_zona:
        hito = bool(p.get("nodos"))
        r = (6 if hito else 4.2) * escala
        partes.append(f'<circle cx="{p["x"]}" cy="{p["y"]}" r="{r}" fill="{PUNTO}" '
                      f'stroke="{ORO if hito else PAPEL}" stroke-width="{(1.6 if hito else 0.8) * escala}"/>')
    # Rótulos después de los puntos, para que ninguno quede tapado. Un punto casi
    # encima de otro ya rotulado es el mismo sitio con otra grafía (Guernica y
    # Gernika-Lumo): no se rotula dos veces. Si un rótulo pisa a otro, se desplaza.
    fuente = 11 * escala
    cajas: list[tuple[float, float, float, float]] = []
    rotulados: list[tuple[float, float]] = []
    for p in sorted(de_zona, key=lambda p: -len(p.get("nodos") or [])):
        nombre = p["lugar"]
        if nombre == p["pais"] or any(abs(p["x"] - x) < 0.5 and abs(p["y"] - y) < 0.5 for x, y in rotulados):
            continue
        largo = len(nombre) * fuente * 0.66
        for dy in (0, 1.3, -1.3, 2.6, -2.6, 3.9):
            tx, ty = p["x"] + 8 * escala, p["y"] + 4 * escala + dy * fuente
            caja = (tx, ty - fuente, tx + largo, ty + 0.3 * fuente)
            if not any(caja[0] < c[2] and c[0] < caja[2] and caja[1] < c[3] and c[1] < caja[3] for c in cajas):
                break
        else:
            continue
        cajas.append(caja)
        rotulados.append((p["x"], p["y"]))
        partes.append(
            f'<text x="{tx}" y="{ty}" font-family="JetBrains Mono, Menlo, monospace" '
            f'font-size="{fuente}" letter-spacing="{0.6 * escala}" fill="{PAPEL}" '
            f'stroke="{FONDO}" stroke-width="{3 * escala}" paint-order="stroke">{html.escape(nombre.upper())}</text>'
        )

    titulo = "El mapa de su vida" + (f" · {NOMBRE_PRENSA.get(zona['zona'], zona['zona'])}" if zona else "")
    if zona:
        n_h, n_l = len(zona["hitos"]), len(zona["lugares_mapa"])
        sub = (f"{n_h} momento{'s' if n_h != 1 else ''} de la vida de Robe · " if n_h else "") + \
              f"{n_l} lugar{'es' if n_l != 1 else ''} en el mapa"
    else:
        sub = "La vida de Robe en 76 momentos y 243 lugares · 1962 — 2025"
    cab = (
        f'<text x="{x0 + 24 * escala}" y="{y0 + 44 * escala}" font-family="Spectral, Georgia, serif" '
        f'font-size="{34 * escala}" fill="{PAPEL}">{html.escape(titulo)}</text>'
        f'<text x="{x0 + 24 * escala}" y="{y0 + 70 * escala}" font-family="JetBrains Mono, Menlo, monospace" '
        f'font-size="{12 * escala}" letter-spacing="{1.2 * escala}" fill="{SUAVE}">{html.escape(sub.upper())}</text>'
    )
    pie = (
        f'<text x="{x0 + 24 * escala}" y="{y0 + h - 18 * escala}" font-family="JetBrains Mono, Menlo, monospace" '
        f'font-size="{10 * escala}" letter-spacing="{0.6 * escala}" fill="{SUAVE}">'
        f'ENTREINTERIORES.COM/ESTUDIOS/MAPA-DE-ROBE · CONTORNOS: CLICK_THAT_HOOD Y NATURAL EARTH</text>'
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{ANCHO_PNG}" height="{ALTO_PNG}" '
        f'viewBox="{x0:.1f} {y0:.1f} {w:.1f} {h:.1f}">' + "".join(partes) + cab + pie + "</svg>"
    )


def main() -> None:
    datos = json.loads(MAPA.read_text(encoding="utf-8"))
    zonas = json.loads(ZONAS.read_text(encoding="utf-8"))
    SALIDA.mkdir(parents=True, exist_ok=True)
    (SALIDA / "mapa-entero.svg").write_text(svg(datos["base"], datos["puntos"], None), encoding="utf-8")
    hechos = 1
    for z in zonas:
        if z["hitos"] or (z["estudio"] and z["estudio"]["conciertos"] >= 10):
            (SALIDA / f"{z['slug']}.svg").write_text(svg(datos["base"], datos["puntos"], z), encoding="utf-8")
            hechos += 1
    print(f"{hechos} mapas en {SALIDA}")


if __name__ == "__main__":
    main()
