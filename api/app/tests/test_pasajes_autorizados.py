"""La biografía autorizada llega al juez del análisis de canción (11-12-2026)."""
from __future__ import annotations

from app.services.corpus_for_queries import tramos_autorizados

MENAMORO = ("De profundis · Yo, minoría absoluta",
            "Relleno " * 200 + "el guitarrista Batiz le metió el slide a «Menamoro», en donde "
            "Javi Isasi trompeteó." + " Más relleno" * 200, [91])


def test_una_cancion_solo_de_las_secciones_que_la_citan():
    otra = ("De profundis · Agila", "En «Menamoro» no se dice nada aquí.", [12])
    out = tramos_autorizados([MENAMORO, otra], "Menamoro", song_id=91, ventana=100)
    assert out.startswith("[BIOGRAFÍAS")
    assert "lo dijo él" in out  # marca qué es de Robe y qué cuenta el autor
    assert "Javi Isasi trompeteó" in out
    assert "no se dice nada" not in out
    assert len(out) < 400  # el tramo, no la sección entera


def test_un_titulo_corriente_en_la_prosa_no_cuenta():
    """«Salir» casa con cualquier frase: sin cita entre «» ni vínculo, nada."""
    filas = [("De profundis · Agila", "Tuvieron que salir de gira enseguida.", [7])]
    assert tramos_autorizados(filas, "Salir", song_id=7) == ""
    assert tramos_autorizados(filas, "Salir", song_id=8) == ""


def test_un_disco_por_el_encabezado_de_su_seccion():
    filas = [("De profundis · Yo, minoría absoluta: el brillo",
              "Yo, minoría absoluta fue grabado en La Casa de Iñaki.", []),
             ("De profundis · Agila", "Antes de Yo, minoría absoluta hubo Agila.", [])]
    out = tramos_autorizados(filas, "Yo, minoría absoluta")
    assert "La Casa de Iñaki" in out and "hubo Agila" not in out


def test_un_titulo_cortisimo_no_busca():
    assert tramos_autorizados([MENAMORO], "Yo") == ""
