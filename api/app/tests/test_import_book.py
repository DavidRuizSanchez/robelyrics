"""Un libro entero entra al corpus troceado, sin perder nada y como FONDO.

El epub es sintético y se monta aquí: el repo es público y ningún libro real entra
en él, ni como fixture.
"""
from __future__ import annotations

import zipfile

import pytest

from app.services import corpus_for_queries as cfq
from scripts.research import import_book as ib

_OPF = """<?xml version="1.0"?>
<package><manifest>
<item id="cubierta.xhtml" href="Text/cubierta.xhtml"/>
<item id="x1.xhtml" href="Text/1.xhtml"/>
<item id="x2.xhtml" href="Text/2.xhtml"/>
<item id="notas.xhtml" href="Text/notas.xhtml"/>
</manifest><spine>
<itemref idref="cubierta.xhtml"/><itemref idref="x1.xhtml"/>
<itemref idref="x2.xhtml"/><itemref idref="notas.xhtml"/>
</spine></package>"""


def _xhtml(cuerpo: str) -> str:
    return f"<html><head><title>no cuenta</title></head><body>{cuerpo}</body></html>"


@pytest.fixture
def epub(tmp_path):
    ruta = tmp_path / "libro.epub"
    largo = "".join(f"<p>Párrafo largo número {i} con texto de relleno para el tope.</p>"
                    for i in range(40))
    with zipfile.ZipFile(ruta, "w") as z:
        z.writestr("OEBPS/content.opf", _OPF)
        z.writestr("OEBPS/Text/cubierta.xhtml", _xhtml("<h1>PORTADA</h1><p>Créditos</p>"))
        z.writestr("OEBPS/Text/1.xhtml", _xhtml(
            "<h1>EL PRIMER CAPÍTULO</h1><p>Arranque antes de cualquier apartado.</p>"
            "<h2>Un apartado</h2><h3>Amor sufriente</h3>"
            "<p>«Jesucristo García» es una canción de amor. Sucede, no obstante, que…</p>"
            "<p class='verso'>«Y perdí la cuenta de las veces que te amé»</p>"
            "<h3>Otro apartado</h3><p>Sin canciones citadas.</p>"))
        z.writestr("OEBPS/Text/2.xhtml", _xhtml(
            f"<h1>SEGUNDO</h1><h2>Muy largo</h2>{largo}<div>Texto suelto en un div.</div>"))
        z.writestr("OEBPS/Text/notas.xhtml", _xhtml(
            "<h1>Notas</h1><div><p>[1] Una nota al pie.</p></div>"))
    return str(ruta)


_TITULOS = [(1, "Jesucristo García"), (2, "Jesucristo García (En directo)"),
            (3, "Sucede"), (4, "Salir"), (5, "¡Qué sonrisa tan rara!"), (6, "Si te vas...")]


def test_se_salta_lo_que_no_es_el_libro(epub):
    nombres = [n for n, _b, _t in ib.leer_epub(epub)]
    assert not any("cubierta" in n for n in nombres)
    assert [n.rsplit("/", 1)[1] for n in nombres] == ["1.xhtml", "2.xhtml", "notas.xhtml"]


def test_una_seccion_por_apartado_y_con_su_capitulo(epub):
    secciones = ib.trocear(ib.leer_epub(epub))
    cabeceras = [(s.capitulo, s.apartado) for s in secciones][:3]
    assert cabeceras == [("EL PRIMER CAPÍTULO", ""),
                         ("EL PRIMER CAPÍTULO", "Un apartado · Amor sufriente"),
                         ("EL PRIMER CAPÍTULO", "Un apartado · Otro apartado")]


def test_una_seccion_larga_se_parte_por_parrafos(epub):
    secciones = ib.trocear(ib.leer_epub(epub), max_chars=500)
    largas = [s for s in secciones if s.apartado == "Muy largo"]
    assert len(largas) > 1
    assert [s.parte for s in largas] == list(range(1, len(largas) + 1))
    assert all(len(s.texto) <= 500 for s in largas)


def test_no_se_pierde_nada_ni_lo_que_va_fuera_de_un_parrafo(epub):
    documentos = ib.leer_epub(epub)
    secciones = ib.trocear(documentos)
    ib.comprobar_integridad(documentos, secciones)  # no aborta
    todo = "\n".join(s.texto for s in secciones)
    assert "Texto suelto en un div." in todo
    assert "[1] Una nota al pie." in todo
    assert "no cuenta" not in todo  # el <head>


def test_si_falta_texto_aborta(epub):
    documentos = ib.leer_epub(epub)
    secciones = ib.trocear(documentos)
    secciones[1].parrafos.pop()
    with pytest.raises(SystemExit):
        ib.comprobar_integridad(documentos, secciones)


def test_solo_vincula_el_titulo_entero_entre_comillas():
    texto = ("«Jesucristo García» es de amor. Sucede, no obstante, que… "
             "«meterme mil rayas, salir y beber» y «¡Qué sonrisa tan rara!» y «Si te vas…»")
    assert ib.canciones_citadas(texto, _TITULOS) == [1, 2, 5, 6]


def test_las_filas_llevan_url_estable_y_cabecera(epub):
    secciones = ib.trocear(ib.leer_epub(epub))
    filas = ib.filas(secciones, slug="libro", titulo_libro="Libro", titulos=_TITULOS)
    amor = next(f for f in filas if f["url"].endswith("-amor-sufriente"))
    assert amor["url"] == "https://entreinteriores.com/_ref/libro/texto#002-amor-sufriente"
    assert amor["title"] == "Libro · EL PRIMER CAPÍTULO · Un apartado · Amor sufriente"
    assert amor["content_raw"].startswith(amor["title"] + "\n\n")
    assert amor["song_ids"] == [1, 2]
    assert len({f["url"] for f in filas}) == len(filas)
    again = ib.filas(ib.trocear(ib.leer_epub(epub)), slug="libro", titulo_libro="Libro",
                     titulos=_TITULOS)
    assert [f["url"] for f in again] == [f["url"] for f in filas]


def test_el_libro_es_fondo_y_no_se_descarta():
    assert cfq.atribucion({"kind": "book", "author": "Un Autor"})
    bloque = cfq.bloque_material([{"kind": "book", "fragmento": "Es una canción de amor.",
                                   "consulta": "jesucristo garcia"}])
    assert bloque.startswith("FONDO")
    propio, fondo = cfq.separar_material("[book · Libro]\nTexto del libro")
    assert not propio and fondo


def _epub_novela(tmp_path):
    """Novela con partes en documentos sueltos (solo un h1), como El viaje íntimo de la locura."""
    opf = """<?xml version="1.0"?><package><manifest>
<item id="a" href="Text/primera.xhtml"/><item id="b" href="Text/p1.xhtml"/>
<item id="c" href="Text/segunda.xhtml"/><item id="d" href="Text/s1.xhtml"/>
<item id="e" href="Text/epilogo.xhtml"/><item id="f" href="Text/refin.xhtml"/>
</manifest><spine><itemref idref="a"/><itemref idref="b"/><itemref idref="c"/>
<itemref idref="d"/><itemref idref="e"/><itemref idref="f"/></spine></package>"""
    ruta = tmp_path / "novela.epub"
    con_titulo = lambda t, c: f"<html><head><title>{t}</title></head><body>{c}</body></html>"  # noqa: E731
    with zipfile.ZipFile(ruta, "w") as z:
        z.writestr("OEBPS/content.opf", opf)
        z.writestr("OEBPS/Text/primera.xhtml", _xhtml("<h1>PRIMERA PARTE</h1>"))
        z.writestr("OEBPS/Text/p1.xhtml", _xhtml("<h2>CAPÍTULO PRIMERO</h2><p>Uno.</p>"))
        z.writestr("OEBPS/Text/segunda.xhtml", _xhtml("<h1>SEGUNDA PARTE</h1>"))
        z.writestr("OEBPS/Text/s1.xhtml", _xhtml("<h2>CAPÍTULO PRIMERO</h2><p>Dos.</p>"))
        z.writestr("OEBPS/Text/epilogo.xhtml", _xhtml("<h1>EPÍLOGO</h1><p>Fin.</p>"))
        z.writestr("OEBPS/Text/refin.xhtml", con_titulo("Refín", "<p>Cómo que fin.</p>"))
    return str(ruta)


def test_la_parte_titula_sus_capitulos_y_el_epilogo_la_cierra(tmp_path):
    docs = ib.leer_epub(_epub_novela(tmp_path))
    secciones = ib.trocear(docs)
    ib.comprobar_integridad(docs, secciones)
    assert [(s.capitulo, s.apartado) for s in secciones] == [
        ("PRIMERA PARTE", "CAPÍTULO PRIMERO"), ("SEGUNDA PARTE", "CAPÍTULO PRIMERO"),
        ("EPÍLOGO", ""), ("Refín", "")]


def test_la_novela_entra_como_prosa_de_robe():
    assert "robe_prose" in ib.KINDS
