"""OCR de un libro en papel → texto para `import_book --texto` (11-12-2026).

La fixture es la salida REAL de `ocr_vision.swift` sobre tres páginas sintéticas
(texto escrito para el test, no de ningún libro): cabecera «DE PROFUNDIS» repetida,
folios 101-103, sangrías, una palabra partida y un párrafo que salta de página."""
from __future__ import annotations

import json
from pathlib import Path

from scripts.research import libro_a_texto as lt
from scripts.research.import_book import comprobar_integridad, leer_texto, trocear

FIXTURE = Path(__file__).parent / "fixtures" / "ocr_paginas_sinteticas.json"


def _texto():
    return lt.texto_del_libro(json.loads(FIXTURE.read_text(encoding="utf-8")))[0]


def test_fuera_cabeceras_y_folios():
    texto = _texto()
    assert "PROFUNDIS" not in texto
    assert not any(n in texto for n in ("101", "102", "103"))


def test_la_palabra_partida_se_une():
    assert "la composición saliera" in _texto()


def test_un_parrafo_sigue_en_la_pagina_siguiente():
    parrafos = _texto().strip().split("\n\n")
    assert len(parrafos) == 4
    assert parrafos[1].endswith("hasta terminar la frase.")


def test_un_guion_ante_mayuscula_no_se_come():
    assert lt.unir("Robe-", "Uoho") == "Robe- Uoho"
    assert lt.unir("compo-", "sición") == "composición"


def test_dos_paginas_en_una_foto_se_leen_por_orden():
    izq = [lt.Linea(f"izquierda {i}", 0.08, 0.1 + i * 0.05, 0.38, 0.02) for i in range(6)]
    der = [lt.Linea(f"derecha {i}", 0.56, 0.1 + i * 0.05, 0.38, 0.02) for i in range(6)]
    cols = lt.columnas(sorted(izq + der, key=lambda ln: ln.y))
    assert [c[0].texto for c in cols] == ["izquierda 0", "derecha 0"]


def test_el_texto_revisado_entra_por_import_book(tmp_path):
    ruta = tmp_path / "libro.txt"
    ruta.write_text("# Capítulo uno\n\n" + _texto() + "\n## Un apartado\n\nÚltimo párrafo.\n",
                    encoding="utf-8")
    docs = leer_texto(str(ruta))
    secciones = trocear(docs)
    comprobar_integridad(docs, secciones)
    assert secciones[0].capitulo == "Capítulo uno"
    assert secciones[-1].apartado == "Un apartado"
    assert secciones[-1].parrafos == ["Último párrafo."]
