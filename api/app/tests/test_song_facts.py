"""Datos de la grabación de una canción (`song_facts`), con datos reales de MusicBrainz y
Wikipedia copiados el 11-12-2026."""
from app.services import song_facts as sf

NOMBRES = {"inaki anton": "Uoho", "jose ignacio cantera": "Iñaki Cantera",
           "miguel colino": "Miguel Colino", "roberto iniesta ojea": "Robe", "robe": "Robe"}

# Grabación de «Menamoro» (recording 72aa708a-…), tal como la devuelve MusicBrainz.
MENAMORO = {
    "id": "72aa708a-d9c7-4cf9-b163-c103d5c3f8b5", "title": "Menamoro", "length": 189586,
    "relations": [
        {"type": "instrument", "attributes": ["electric guitar"], "artist": {"name": "Iñaki Antón"}},
        {"type": "instrument", "attributes": ["drums (drum set)"],
         "artist": {"name": "José Ignacio Cantera"}},
        {"type": "instrument", "attributes": ["electric bass guitar"],
         "artist": {"name": "Miguel Colino"}},
        {"type": "instrument", "attributes": ["electric guitar"], "artist": {"name": "Robe"}},
        {"type": "producer", "attributes": [], "artist": {"name": "Iñaki Antón"}},
        {"type": "vocal", "attributes": [], "artist": {"name": "Robe"}},
        {"type": "mixed at", "place": {"name": "La Casa de Iñaki"}, "begin": "2002-01",
         "end": "2002-01"},
        {"type": "recorded at", "place": {"name": "La Casa de Iñaki"}, "begin": "2001-10",
         "end": "2002-01"},
    ],
}


def test_una_pista_da_musicos_grabacion_y_duracion():
    lineas = [d.linea() for d in sf.datos_de_pista(MENAMORO, NOMBRES)]
    assert lineas[0] == ("Músicos de la grabación de la canción: Uoho (guitarra eléctrica), "
                         "Iñaki Cantera (batería), Miguel Colino (bajo eléctrico) y Robe "
                         "(guitarra eléctrica y voz).")
    assert lineas[1] == ("Grabación de la canción: grabada en La Casa de Iñaki (entre octubre "
                         "de 2001 y enero de 2002); mezclada en La Casa de Iñaki (enero de "
                         "2002); producción de Uoho.")
    assert lineas[2] == "Duración de la canción: 3:10."


def test_sin_relaciones_no_inventa_nada():
    assert sf.datos_de_pista({"id": "x", "title": "Y", "relations": []}, NOMBRES) == []


def test_dos_estudios_de_mezcla_van_en_una_frase():
    rec = {"id": "x", "relations": [
        {"type": "mixed at", "place": {"name": "Box Studios"}},
        {"type": "mixed at", "place": {"name": "Lorentzo Records"}}]}
    assert sf.datos_de_pista(rec, {})[0].valor == "mezclada en Box Studios y Lorentzo Records"


def test_el_nombre_es_el_de_nuestra_ficha():
    assert sf.nombre_de_casa(NOMBRES, "Iñaki Antón") == "Uoho"
    assert sf.nombre_de_casa({"inaki anton gil": "Uoho"}, "Iñaki Antón") == "Uoho"
    # Una sola palabra no basta para casar dentro de un nombre más largo.
    assert sf.nombre_de_casa({"robe iniesta": "Robe"}, "Iniesta") == "Iniesta"


PERSONAL_SNLA = """== Personal ==
*[[Roberto Iniesta|Robe]]: Canciones, [[voz (música)|voz]] y [[guitarra]].
*Álvaro Rodríguez Barroso: [[Piano]] y [[Órgano Hammond|Hammond]].
*David Lerman: [[Bajo eléctrico|Bajo]], [[clarinete]] y coros.
*Woody Amores: [[Guitarra]] y coros.

== Recepción ==
"""


def test_el_personal_del_disco_se_lee_de_wikipedia():
    assert sf.personal_wikipedia(PERSONAL_SNLA) == [
        ("Robe", "Canciones, voz y guitarra"),
        ("Álvaro Rodríguez Barroso", "Piano y Hammond"),
        ("David Lerman", "Bajo, clarinete y coros"),
        ("Woody Amores", "Guitarra y coros")]


def test_un_cargo_tecnico_no_es_un_musico():
    """«Tú en tu casa…» lo trae al revés, y se colaba «Ingeniero de sonido» (11-12-2026)."""
    texto = "== Personal ==\n*Ingeniero de sonido: J. J. Serrano\n*Robe: voz\n"
    assert sf.personal_wikipedia(texto) == [("Robe", "voz")]


def test_la_linea_del_disco_dice_que_no_es_de_la_pista():
    d = sf.DatoCancion("musicos_disco", "Robe (voz)")
    assert "no dice quién toca en esta canción" in d.linea()


def test_el_liston_da_la_musica_por_cubierta_con_estos_datos():
    from app.services.piece_checklist import liston

    hechos = ("«Menamoro» es una canción de Extremoduro, del disco «Yo, minoría absoluta» "
              "(2002).\n" + sf.datos_de_pista(MENAMORO, NOMBRES)[0].linea())
    claves = [p.clave for p in liston("song-analysis", hechos).exigibles]
    assert "musica" in claves
