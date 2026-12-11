"""De las líneas de OCR de un libro (`ocr_vision.swift`) a un texto que `import_book
--texto` sabe leer: párrafos separados por una línea en blanco, `# ` para un capítulo
y `## ` para un apartado.

Para los libros que solo existen en papel (11-12-2026): David fotografía las páginas
o las escanea a PDF, se pasan por Vision en la Mac y esto rehace el texto. Corre en
el HOST y no escribe nada en el repo: **el libro no entra en el repo** (es público).

Lo que hace, y por qué:

- **Párrafos por la geometría**, no por el texto: una línea con sangría o con más
  aire encima abre párrafo. Unir todo en un bloque juntaría párrafos de temas
  distintos en el mismo pasaje.
- **Fuera cabeceras y números de página**: lo que se repite arriba o abajo en
  varias páginas (el título del libro, el del capítulo) y lo que es solo un número.
  Si no, «De profundis 143» se colaría en mitad de una frase.
- **Palabras partidas**: «compo-» + «sición» → «composición». Solo cuando lo que
  sigue empieza en minúscula; «Robe-» + «Uoho» es otra cosa.
- **Dos páginas por foto**: si las líneas se reparten a ambos lados del centro,
  se lee primero la de la izquierda.
- Un párrafo que no termina en punto al final de una página sigue en la siguiente.

Lo dudoso (confianza baja de Vision) se lista al final para revisarlo a mano.

Uso (en la Mac):
    swift api/scripts/research/ocr_vision.swift /tmp/libro.json fotos/*.jpg
    python api/scripts/research/libro_a_texto.py /tmp/libro.json /tmp/libro.txt
    # revisar /tmp/libro.txt (capítulos con «# »), copiarlo al contenedor y:
    python -m scripts.research.import_book --texto /tmp/libro.txt --slug … --dry-run
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import unicodedata
from collections import Counter
from dataclasses import dataclass

MARGEN_VERTICAL = 0.08  # franja de arriba y de abajo donde viven cabeceras y folios
REPETICIONES_CABECERA = 3
SANGRIA = 0.015  # fracción del ancho de la página
AIRE = 1.6  # veces el interlineado habitual
CONFIANZA_DUDOSA = 0.5
_FIN_DE_FRASE = re.compile(r"[.!?…»”\"):]$")


@dataclass
class Linea:
    texto: str
    x: float
    y: float
    w: float
    h: float
    confianza: float = 1.0


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s)
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").lower()
    return re.sub(r"[\d\W_]+", " ", s).strip()


def columnas(lineas: list[Linea]) -> list[list[Linea]]:
    """Una foto con dos páginas abiertas: cada línea a su lado del centro."""
    if len(lineas) < 8:
        return [lineas]
    izq = [ln for ln in lineas if ln.x + ln.w <= 0.52]
    der = [ln for ln in lineas if ln.x >= 0.48]
    if len(izq) >= 0.3 * len(lineas) and len(der) >= 0.3 * len(lineas):
        resto = [ln for ln in lineas if ln not in izq and ln not in der]
        return [izq + [ln for ln in resto if ln.x < 0.5], der + [ln for ln in resto if ln.x >= 0.5]]
    return [lineas]


def cabeceras(paginas: list[list[Linea]]) -> set[str]:
    """Textos (normalizados) que se repiten en la franja de arriba o abajo."""
    vistas: Counter[str] = Counter()
    for lineas in paginas:
        en_borde = {_norm(ln.texto) for ln in lineas
                    if ln.y < MARGEN_VERTICAL or ln.y + ln.h > 1 - MARGEN_VERTICAL}
        vistas.update(t for t in en_borde if t)
    return {t for t, n in vistas.items() if n >= REPETICIONES_CABECERA}


def es_ruido(ln: Linea, repetidas: set[str]) -> bool:
    texto = ln.texto.strip()
    if not texto or re.fullmatch(r"[\divxlcIVXLC.\-–— ]{1,8}", texto):
        return True  # folio
    en_borde = ln.y < MARGEN_VERTICAL or ln.y + ln.h > 1 - MARGEN_VERTICAL
    return en_borde and _norm(texto) in repetidas


def unir(previo: str, siguiente: str) -> str:
    if re.search(r"\w-$", previo) and siguiente[:1].islower():
        return previo[:-1] + siguiente
    return f"{previo} {siguiente}"


def parrafos_de_columna(lineas: list[Linea]) -> list[tuple[str, bool]]:
    """[(párrafo, abre_con_sangria)] de una columna, en orden de lectura."""
    lineas = sorted(lineas, key=lambda ln: (round(ln.y, 3), ln.x))
    if not lineas:
        return []
    margen = sorted(ln.x for ln in lineas)[max(0, len(lineas) // 10)]
    ancho = max(ln.x + ln.w for ln in lineas) - margen
    saltos = [b.y - a.y for a, b in zip(lineas, lineas[1:], strict=False) if b.y > a.y]
    interlineado = statistics.median(saltos) if saltos else 0.0
    out: list[tuple[str, bool]] = []
    previa: Linea | None = None
    for ln in lineas:
        sangria = ln.x - margen > SANGRIA
        abre = (previa is None or sangria
                or (interlineado and ln.y - previa.y > AIRE * interlineado)
                or (_FIN_DE_FRASE.search(previa.texto.strip())
                    and previa.x + previa.w < margen + 0.75 * ancho))
        if abre:
            out.append((ln.texto.strip(), sangria))
        else:
            out[-1] = (unir(out[-1][0], ln.texto.strip()), out[-1][1])
        previa = ln
    return out


def texto_del_libro(paginas_json: list[dict]) -> tuple[str, list[str]]:
    """(texto, dudosas). Los capítulos los marca una persona con «# » al revisar:
    adivinarlos por el tamaño de letra confunde un título con una cita destacada."""
    paginas = [[Linea(ln["texto"], ln["x"], ln["y"], ln["w"], ln["h"], ln.get("confianza", 1.0))
                 for ln in p["lineas"]] for p in paginas_json]
    columnas_en_orden = [c for lineas in paginas for c in columnas(lineas)]
    repetidas = cabeceras(columnas_en_orden)
    dudosas: list[str] = []
    parrafos: list[str] = []
    for i, col in enumerate(columnas_en_orden, start=1):
        limpias = [ln for ln in col if not es_ruido(ln, repetidas)]
        dudosas += [f"pág. {i}: {ln.texto}" for ln in limpias if ln.confianza < CONFIANZA_DUDOSA]
        for j, (p, sangria) in enumerate(parrafos_de_columna(limpias)):
            sigue = (j == 0 and parrafos and not sangria
                     and not _FIN_DE_FRASE.search(parrafos[-1]))
            if sigue:
                parrafos[-1] = unir(parrafos[-1], p)
            else:
                parrafos.append(p)
    return "\n\n".join(parrafos) + "\n", dudosas


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("ocr_json")
    ap.add_argument("salida_txt")
    args = ap.parse_args()
    with open(args.ocr_json, encoding="utf-8") as f:
        paginas = json.load(f)
    texto, dudosas = texto_del_libro(paginas)
    with open(args.salida_txt, "w", encoding="utf-8") as f:
        f.write(texto)
    print(f"{len(paginas)} páginas · {len(texto.strip().split(chr(10) * 2))} párrafos · {len(texto)} car.")
    if dudosas:
        print(f"{len(dudosas)} líneas dudosas (revisar a mano):", file=sys.stderr)
        for d in dudosas[:50]:
            print("  " + d, file=sys.stderr)


if __name__ == "__main__":
    main()
