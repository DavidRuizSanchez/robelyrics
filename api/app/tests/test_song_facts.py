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


def test_una_pista_da_musicos_y_grabacion_sin_duracion():
    lineas = [d.linea() for d in sf.datos_de_pista(MENAMORO, NOMBRES)]
    assert lineas[0] == ("Músicos de la grabación de la canción: Uoho (guitarra eléctrica), "
                         "Iñaki Cantera (batería), Miguel Colino (bajo eléctrico) y Robe "
                         "(guitarra eléctrica y voz).")
    assert lineas[1] == ("Grabación de la canción: grabada en La Casa de Iñaki (entre octubre "
                         "de 2001 y enero de 2002); mezclada en La Casa de Iñaki (enero de "
                         "2002); producción de Uoho.")
    # Sin duración: cada fuente la redondea a su manera y el fact-check la tumbaba.
    assert len(lineas) == 2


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


# Las líneas reales de «Menamoro» en `lines` (prod, 11-12-2026): (estrofa, texto, segundo).
MENAMORO_LINEAS = [
    (0, "Yo del aire me enamoro", 33), (0, "Y hago siempre lo que quiero", 36),
    (0, "Vámonos de vuelta al moro", 40), (0, "Y nos llaman los culeros", 43),
    (0, "Que traemos, dentro del culo", 45), (0, "Un pedacito del cielo", 47),
    (1, "¿Quién me registra en los controles?", 64), (1, "¿Dónde esta el dedo acusador?", 67),
    (1, "Jefe, ¡vengo de coger flores", 70), (1, "De una frontera del amor!", 73),
    (1, "No vi la playa, pero sé de la espuma", 77),
    (1, "Y un acantilado baja de tu cintura", 80),
    (1, "¿Alguien quiere comprar algo pa' poder fumar?", 84),
    (1, "Y toser, y toser, y toser, y esputar", 91), (1, "Y toser y toser, y toser y flipar", 98),
    (2, "De un sitio a otro todo cambia", 114), (2, "Yo hago siempre lo que quiero", 117),
    (2, "De Colombia hasta Tailandia", 120), (2, "Y nos llaman los culeros", 124),
    (2, "Que traemos dentro del culo", 126), (2, "Un pedacito del cielo", 127),
    (3, "¿Quién me registra en los controles?", 144), (3, "¿Dónde esta el dedo acusador?", 148),
    (3, "Jefe, vengo de coger flores", 151), (3, "De una frontera del amor", 154),
    (3, "No vi la playa, pero sé de la espuma", 158),
    (3, "Y un acantilado baja de tu cintura", 161),
    (3, "¿Alguien quiere comprar algo pa' poder fumar?", 164),
    (3, "Y toser, y toser, y toser, y esputar", 171), (3, "Y toser y toser, y toser y flipar", 178),
    (4, "*Robe tosiendo*", None),
]


def test_la_estructura_sale_de_la_letra_sincronizada():
    d = sf.estructura(MENAMORO_LINEAS, 190)
    assert d is not None and d.campo == "estructura"
    v = d.valor
    assert v.startswith("4 estrofas")  # la acotación «*Robe tosiendo*» no es estrofa
    assert ("la 2.ª y la 4.ª estrofa son idénticas de principio a fin (empiezan «¿Quién me "
            "registra en los controles? / ¿Dónde esta el dedo acusador?»)") in v
    assert "la voz entra en el 0:33" in v
    assert "del 0:47 al 1:04" in v and "del 1:38 al 1:54" in v and "del 2:07 al 2:24" in v
    assert "solo" not in v and "guitarra" not in v  # un hueco no dice qué suena
    assert "dura" not in v  # 12 s del último verso al final: no es un cierre que contar
    assert d.linea().startswith("Estructura de la canción")


def test_sin_tiempos_no_se_inventa_el_ritmo():
    sin = [(e, t, None) for e, t, _ in MENAMORO_LINEAS]
    v = sf.estructura(sin, 190).valor
    assert "voz entra" not in v and "sin un verso nuevo" not in v
    assert "son idénticas de principio a fin" in v
    assert sf.estructura(sin[:3], 190) is None


def test_el_cierre_se_dice_aproximado():
    v = sf.estructura(MENAMORO_LINEAS, 230).valor
    assert "tras el último verso (arranca en el 2:58) quedan unos 50 segundos" in v


def test_dos_bloques_que_empiezan_igual_se_cuentan_juntos():
    """So payaso: la 2.ª=4.ª y la 6.ª=8.ª empiezan igual y cambian después. Dichos por
    separado con el mismo inicio, el redactor leía otra cosa (18-12-2026)."""
    a = ["So payaso", "Y me tiemblan los pies a su lado", "Y le doy lo que quiere"]
    b = ["So payaso", "Y me tiemblan los pies a su lado", "Y me voy de su lado"]
    lineas = []
    for e, versos in enumerate([["Intro uno", "Intro dos"], a, ["Otra", "Más"], a,
                                ["Hago casas de cartón", "Y bebo"], b, ["Una", "Dos"], b]):
        lineas += [(e, v, None) for v in versos]
    v = sf.estructura(lineas, None).valor
    assert ("la 2.ª, la 4.ª, la 6.ª y la 8.ª estrofa empiezan igual, «So payaso / Y me "
            "tiemblan los pies a su lado», pero no son todas idénticas: la 2.ª es igual que "
            "la 4.ª, y la 6.ª es igual que la 8.ª") in v
    assert "de principio a fin" not in v


def test_un_verso_cantado_varias_veces_seguidas_se_cuenta():
    """Posado: el último verso de la primera estrofa va cuatro veces seguidas. Sin el dato
    el juez tumbaba «cuatro veces» por no poder comprobarlo (18-12-2026)."""
    lineas = [(0, "¿Y qué me importa si te marchas mañana?", None),
              (0, "Pegando brincos me iré como una rana", None)]
    lineas += [(0, "Y en los nenúfares me aposaré", None)] * 4
    lineas += [(1, "Sucio, miro suave y luego rompo", None), (1, "Y calma", None),
               (1, "Dos veces", None), (1, "Dos veces", None)]
    v = sf.estructura(lineas, None).valor
    assert "en la 1.ª estrofa, «Y en los nenúfares me aposaré» se canta cuatro veces " \
           "seguidas" in v
    assert "«Dos veces» se canta" not in v   # dos seguidas no se cuentan


def test_solo_es_elegible_para_analisis_con_los_cuatro_datos_y_un_momento_de_sonido():
    from app.services.song_facts import DatoCancion, elegible_para_analisis

    def d(campo, valor="x"):
        return DatoCancion(campo, valor, [])
    momento = d("sonido", "hacia el 0:49 la canción sube de forma clara")
    assert elegible_para_analisis([d("musicos"), d("grabacion"), d("estructura"), momento])
    assert elegible_para_analisis([d("musicos_disco"), d("grabacion"), d("estructura"),
                                   momento])
    # Solo la tonalidad (Viajando, 18-12-2026): no hay cómo suena.
    assert not elegible_para_analisis([d("musicos"), d("grabacion"), d("estructura"),
                                       d("sonido", "la grabación está en mi menor")])
    assert not elegible_para_analisis([d("musicos"), d("grabacion"), momento])
