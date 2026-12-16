"""Productor y estudio desde las biografías cuando Wikipedia no los da (16-12-2026).

El texto de los libros no entra en el repo: los pasajes de aquí son inventados, con la
forma de los de verdad."""
from types import SimpleNamespace

from app.services import album_facts
from app.services.album_facts import Dato, tramos_de_biografia, validar_extraccion

CAPITULO = (
    "Disco inventado: otras texturas. El décimo disco salió en mayo. Ese trabajo contiene "
    "seis canciones. " + "Relleno sin datos. " * 120
    + "La grabación, las mezclas y la masterización se llevaron a cabo en La Casa de "
    "Prueba, y el guitarrista se encargó también de producirlo. Pepe Sonido fue el técnico "
    "de sonido."
)
OTRA_SECCION = (
    "Capítulo sin el título en la cabecera. " + "Más relleno. " * 30
    + "El martes llegaba al fin Disco inventado, en CD y vinilo. Los créditos señalan que "
    "se grabó en varias fases de 2010 y principios de 2011, con Juan Productor dirigiendo "
    "la producción. Colaboraron: Ana Coros (coros) y Luis Percusión (percusión)."
    + " Final." * 400
    + " Aquí se habla del disco inventado en minúscula, que no cuenta."
)
FILAS = [
    (11, "Libro · Historia · Disco inventado: otras texturas", CAPITULO),
    (12, "Libro · 14 Un capítulo cualquiera", OTRA_SECCION),
    (13, "Libro · 15 Otro", "Nada que ver con el disco."),
]


def test_tramos_capitulo_entero_y_ventanas_en_el_resto():
    tramos = tramos_de_biografia(FILAS, "Disco inventado")
    ids = [s for s, _ in tramos]
    assert ids[0] == 11 and tramos[0][1] == CAPITULO  # el capítulo del disco, entero
    assert 12 in ids and 13 not in ids
    ventana = next(t for s, t in tramos if s == 12)
    assert "Juan Productor" in ventana
    assert "en minúscula" not in ventana  # «disco inventado» sin mayúscula no es el disco


def test_tramos_respetan_el_tope(monkeypatch):
    monkeypatch.setattr(album_facts, "MAX_MATERIAL_BIOGRAFIA", 500)
    tramos = tramos_de_biografia(FILAS, "Disco inventado")
    assert sum(len(t) for _, t in tramos) <= 500


def test_valida_solo_lo_que_esta_literal_en_el_libro():
    tramos = tramos_de_biografia(FILAS, "Disco inventado")
    extraccion = {
        # Cita con otras comillas y otro espaciado: vale (se compara sin puntuación).
        "productor": {"valor": "Juan Productor",
                      "cita": "con Juan  Productor dirigiendo la producción"},
        "estudio": {"valor": "La Casa de Prueba",
                    "cita": "la masterización se llevaron a cabo en La Casa de Prueba"},
        # Cita inventada: no está en el libro.
        "grabacion": {"valor": "2009", "cita": "se grabó durante todo el año 2009 en Madrid"},
        # Valor que no está en su cita.
        "tecnico": {"valor": "Otro Señor", "cita": "Pepe Sonido fue el técnico de sonido"},
        "musicos": {"valor": ["Ana Coros", "Luis Percusión"],
                    "cita": "Colaboraron: Ana Coros (coros) y Luis Percusión (percusión)"},
    }
    datos = validar_extraccion(extraccion, tramos)
    lineas = [d.linea() for d in datos]
    assert "Producción: participó Juan Productor." in lineas
    assert "Grabación: La Casa de Prueba." in lineas
    assert "Músicos invitados: Ana Coros y Luis Percusión." in lineas
    assert not any("2009" in x or "Otro Señor" in x for x in lineas)
    prod = next(d for d in datos if d.campo == "productor")
    assert prod.fuentes[0]["url"] == "interpretation_sources:12"


def test_sin_nombre_no_hay_productor():
    """«El guitarrista se encargó de producirlo» no da un productor."""
    tramos = tramos_de_biografia(FILAS, "Disco inventado")
    datos = validar_extraccion({"productor": {
        "valor": "el guitarrista",
        "cita": "y el guitarrista se encargó también de producirlo"}}, tramos)
    # La cita está en el libro y «guitarrista» está en ella: lo que lo tumba es que un
    # productor tiene que ser un nombre propio.
    assert datos == []
    datos = validar_extraccion({"productor": {
        "valor": "El guitarrista",
        "cita": "y el guitarrista se encargó también de producirlo"}}, tramos)
    assert datos == []  # «El» al principio de frase no es un nombre


def test_un_nombre_dentro_de_otro_no_es_el_productor():
    """Medido en prod con Material defectuoso: de «La Casa de Iñaki, y el guitarrista se
    encargó también de producirlo» el modelo sacó «Iñaki» como productor."""
    tramos = tramos_de_biografia(FILAS, "Disco inventado")
    cita = ("se llevaron a cabo en La Casa de Prueba, y el guitarrista se encargó también "
            "de producirlo")
    assert validar_extraccion({"productor": {"valor": "Prueba", "cita": cita}}, tramos) == []
    assert validar_extraccion({"productor": {"valor": "Casa", "cita": cita}}, tramos) == []
    # Tras un punto o dos puntos, el nombre está suelto.
    assert album_facts._nombre_suelto("Pepe Sonido", "producirlo. Pepe Sonido fue el técnico")
    assert not album_facts._nombre_suelto("Pepe", "producirlo. Pepe Sonido fue el técnico")


def test_grabacion_sin_fecha_y_musicos_sueltos():
    """La grabación necesita una fecha, y de los músicos solo entran los nombres que
    están en su cita: el resto se tira uno a uno."""
    tramos = tramos_de_biografia(FILAS, "Disco inventado")
    datos = validar_extraccion({
        "grabacion": {"valor": "La grabación, las mezclas y la masterización",
                      "cita": "La grabación, las mezclas y la masterización se llevaron a cabo"},
        "musicos": {"valor": "Ana Coros, Nadie Inventado y Luis Percusión",
                    "cita": "Colaboraron: Ana Coros (coros) y Luis Percusión (percusión)"},
    }, tramos)
    assert [d.linea() for d in datos] == ["Músicos invitados: Ana Coros y Luis Percusión."]
    datos = validar_extraccion({"grabacion": {
        "valor": "varias fases de 2010 y principios de 2011",
        "cita": "se grabó en varias fases de 2010 y principios de 2011"}}, tramos)
    assert [d.linea() for d in datos] == ["Grabación: varias fases de 2010 y principios de 2011."]


def test_datos_de_biografia_no_pisa_wikipedia_y_avisa_si_falla(monkeypatch):
    album = SimpleNamespace(slug="disco-inventado", title="Disco inventado", year=2011,
                            artist_id=1)
    db = SimpleNamespace(get=lambda modelo, i: SimpleNamespace(name="Extremoduro"))
    monkeypatch.setattr(album_facts, "_filas_de_biografias", lambda db: FILAS)
    monkeypatch.setattr(album_facts, "_extraer_con_llm", lambda *a, **k: {
        "productor": {"valor": "Juan Productor",
                      "cita": "con Juan Productor dirigiendo la producción"},
        "estudio": {"valor": "La Casa de Prueba",
                    "cita": "se llevaron a cabo en La Casa de Prueba"},
        "tecnico": {"valor": "Pepe Sonido", "cita": "Pepe Sonido fue el técnico de sonido"},
    })
    ya = [Dato("productor", "Alguien de Wikipedia", [])]
    datos, completo = album_facts.datos_de_biografia(db, album, ya)
    assert completo
    campos = [d.campo for d in datos]
    assert "productor" not in campos  # Wikipedia + corpus mandan
    assert "estudio" in campos and "seccion" in campos

    def revienta(*a, **k):
        raise RuntimeError("sin clave")

    monkeypatch.setattr(album_facts, "_extraer_con_llm", revienta)
    datos, completo = album_facts.datos_de_biografia(db, album, [])
    assert datos == [] and completo is False  # no se guarda caché: se reintenta


def test_un_disco_sin_tramos_no_llama_al_modelo(monkeypatch):
    album = SimpleNamespace(slug="x", title="Ninguno", year=2000, artist_id=1)
    monkeypatch.setattr(album_facts, "_filas_de_biografias", lambda db: FILAS)

    def no_llamar(*a, **k):
        raise AssertionError("no debía llamar al modelo")

    monkeypatch.setattr(album_facts, "_extraer_con_llm", no_llamar)
    assert album_facts.datos_de_biografia(SimpleNamespace(), album, []) == ([], True)


def test_el_punto_del_ocr_tras_unas_comillas_se_quita():
    assert album_facts._nombres("María «Cebolleta». Martín, Gino Pavone") == [
        "María «Cebolleta» Martín", "Gino Pavone"]
    assert album_facts._nombre_suelto(
        "María «Cebolleta» Martín", "colaboraciones: María «Cebolleta». Martín cantó")
