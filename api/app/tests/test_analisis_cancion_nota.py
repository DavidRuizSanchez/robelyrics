"""Que los análisis de canción lleguen a la nota (medición del 16-12-2026).

Con el redactor de siempre pasaban 4 de 8. Lo que les quitaba puntos, con los motivos
literales del juez: lo que «pasaba» con 58 no se reescribía nunca, el tensado del juez
devolvía las cautelas que el redactor ya había quitado, el orden de las pistas se
deducía mal y las repeticiones solo las veía el juez. Cada test fija una pieza.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import ARRAY, JSON, MetaData, Text, create_engine
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Session

from app.services.blog_gates import Juicio
from app.services.editorial_review import EditorialVerdict


def _propuesta(**kw):
    base = dict(id=1, kind="spotlight", title="Análisis", target_keyword="Viajando por el interior",
                body_md="v0", excerpt=None, meta_title=None, meta_description=None,
                entities=[], review_verdict=None, review_score=None, review_reasons=None,
                reviewed_at=None, review_attempts=0, source_type="song", source_id=7)
    base.update(kw)
    return SimpleNamespace(**base)


# --------------------------------------------------------------------------- #
# S1. Lo que pasa por debajo del piso se reescribe
# --------------------------------------------------------------------------- #
def test_bajo_el_piso():
    from app.services.draft_generator import bajo_el_piso

    analisis = _propuesta()
    assert bajo_el_piso(analisis, Juicio(True, None, ["x"], 58))
    assert not bajo_el_piso(analisis, Juicio(True, None, [], 72))
    # Lo que no pasa ya va por el camino de siempre (rigor, foco…), no por el piso.
    assert not bajo_el_piso(analisis, Juicio(False, "rigor", ["x"], 58))
    # Un kind sin piso no se reescribe por la nota.
    assert not bajo_el_piso(_propuesta(kind="album-anniversary"), Juicio(True, None, [], 58))


def _juzgar_con(monkeypatch, veredictos, *, repeticiones=None):
    from app.services import draft_generator as dg

    vistos = []

    def regenera(db, p, persist=True, juzgar=True):
        vistos.append(dg._CORRECCIONES.get())
        p.body_md = f"v{len(vistos)}"
        return True

    seq = iter(veredictos)
    monkeypatch.setattr(dg, "hechos_de_propuesta", lambda db, p: "")
    monkeypatch.setattr(dg, "_juzgar", lambda db, p, hard: next(seq))
    monkeypatch.setattr(dg, "generate_proposal_draft", regenera)
    monkeypatch.setattr(dg, "_corta", lambda p: False)
    monkeypatch.setattr(dg, "repeticiones_para_el_redactor",
                        lambda p: list(repeticiones or []), raising=False)
    p = _propuesta()
    dg.juzgar_borrador(None, p)
    return p, vistos


def test_un_58_que_pasa_se_reescribe_y_se_queda_la_mejor(monkeypatch):
    # #595 sacó 58 al prepararse y 72/72/78 en tres juicios posteriores: con una vuelta
    # más habría llegado. Antes no se le daba ninguna.
    p, vistos = _juzgar_con(monkeypatch, [
        Juicio(True, None, ["cautelas repetidas"], 58, "v0"),
        Juicio(True, None, [], 74, "v1 tensado"),
    ])
    assert vistos == ["cautelas repetidas"]
    assert p.review_score == 74 and p.body_md == "v1 tensado"


def test_si_la_reescritura_baja_se_queda_la_de_antes(monkeypatch):
    p, vistos = _juzgar_con(monkeypatch, [
        Juicio(True, None, ["genérica"], 58, "v0"),
        Juicio(True, None, ["peor"], 52, "v1"),
        Juicio(True, None, ["peor aún"], 48, "v2"),
    ])
    assert len(vistos) == 2                       # dos vueltas, como el resto
    assert p.review_score == 58 and p.body_md == "v0"


def test_una_reescritura_que_deja_de_pasar_no_sustituye_a_la_que_pasaba(monkeypatch):
    # Más nota pero frenada por hechos: no se cambia un texto que pasa por uno que no.
    p, _ = _juzgar_con(monkeypatch, [
        Juicio(True, None, ["genérica"], 58, "v0"),
        Juicio(False, "facts", ["sin confirmar: x"], 80, "v1"),
        Juicio(False, "facts", ["sin confirmar: y"], 82, "v2"),
    ])
    assert p.review_score == 58 and p.body_md == "v0"


def test_las_repeticiones_del_linter_llegan_al_redactor(monkeypatch):
    _, vistos = _juzgar_con(monkeypatch, [
        Juicio(True, None, ["cautelas"], 58, "v0"),
        Juicio(True, None, [], 74, "v1"),
    ], repeticiones=["Quita estas repeticiones: «calma» ×4"])
    assert "«calma» ×4" in vistos[0] and "cautelas" in vistos[0]


def test_repeticiones_para_el_redactor_lee_el_linter():
    from app.services.draft_generator import repeticiones_para_el_redactor

    calma = ("La calma llega pronto. Después la calma se rompe. Vuelve la calma al final. "
             "Y la calma se queda. Otra vez la calma, siempre la calma. ") * 3
    avisos = repeticiones_para_el_redactor(_propuesta(body_md=calma))
    assert avisos and "calma" in avisos[0]
    assert repeticiones_para_el_redactor(_propuesta(body_md="Un texto corto y limpio.")) == []


# --------------------------------------------------------------------------- #
# S2. Las cautelas: más variantes, y se limpian también después del tensado
# --------------------------------------------------------------------------- #
# Frases literales de los análisis medidos el 16-12-2026.
CAUTELAS_REALES = [
    "Los créditos no bastan para atribuirles un papel concreto en cada instrumento.",
    "El material no permite afirmar quién tocó el solo final.",
    "Es una lectura posible, pero no es un sentido confirmado por Robe.",
    "La grabación se cita sin ofrecer una explicación de por qué se eligió ese estudio.",
    "Los créditos no especifican quién toca la guitarra acústica.",
]


@pytest.mark.parametrize("frase", CAUTELAS_REALES)
def test_las_variantes_de_cautela_se_quitan(frase):
    from app.services.source_guard import quitar_confesiones

    texto = f"La canción abre con un riff seco. {frase} El estribillo vuelve tres veces."
    limpio, quitadas = quitar_confesiones(texto)
    assert frase not in limpio and quitadas
    assert "riff seco" in limpio and "tres veces" in limpio


def test_una_frase_normal_no_es_una_cautela():
    from app.services.source_guard import quitar_confesiones

    texto = "Robe explica en la letra que el viaje es hacia dentro. Lo grabó en 2004."
    limpio, quitadas = quitar_confesiones(texto)
    assert quitadas == [] and "hacia dentro" in limpio


def test_el_tensado_del_juez_no_devuelve_las_cautelas(monkeypatch):
    # #576 y #490 llevaban «la letra no explica» estando en la lista: la había metido
    # el tensado, que reescribe con un modelo después de las limpiezas.
    from app.services import blog_gates, editorial_review, publishing, source_guard

    tensado = ("La canción abre con un riff seco. La letra no explica a quién se dirige. "
               "El estribillo vuelve tres veces.")
    monkeypatch.setattr(editorial_review, "review",
                        lambda *a, **k: EditorialVerdict("revise", 74, ["ok"], tensado))
    monkeypatch.setattr(publishing, "gates_deterministas", lambda db, p: None)
    monkeypatch.setattr(source_guard, "nombres_de_fuentes", lambda db: [])
    monkeypatch.setattr(blog_gates, "nombres_dudosos", lambda db, c: [])
    j = blog_gates.cascada_en_seco(None, kind="spotlight", subject="X", title="t",
                                   body_md="original", foco=False, usar_web=False)
    assert j.pasa and "no explica" not in j.cuerpo
    assert "riff seco" in j.cuerpo and "tres veces" in j.cuerpo


# --------------------------------------------------------------------------- #
# S3. Las pistas vecinas salen del catálogo
# --------------------------------------------------------------------------- #
@pytest.fixture()
def catalogo():
    from app.db.models import Album, Artist, Base, Song

    # El catálogo entero: `_hard_facts` sigue leyendo temas, créditos… tras las pistas.
    md = MetaData()
    for tabla in Base.metadata.sorted_tables:
        t = tabla.to_metadata(md)
        for col in t.columns:
            if isinstance(col.type, (JSONB, ARRAY)):
                col.type = JSON()
            elif isinstance(col.type, TSVECTOR):
                col.type = Text()
            sd = col.server_default
            if sd is not None and "::" in str(getattr(sd, "arg", "")):
                col.server_default = None
        t.indexes.clear()
    engine = create_engine("sqlite://")
    md.create_all(engine)
    with Session(engine) as s:
        art = Artist(slug="extremoduro", name="Extremoduro")
        al = Album(artist=art, title="Yo, minoría absoluta", slug="yo-minoria-absoluta",
                   year=2002, kind="studio")
        otro = Album(artist=art, title="Otro disco", slug="otro", year=1990, kind="studio")
        titulos = ["Puta", "Ama, ama, ama y ensancha el alma", "Hoy te la meto", "Golfa"]
        for n, t in enumerate(titulos, 1):
            s.add(Song(album=al, title=t, slug=f"s{n}", track_number=n))
        # Una pista 2 de OTRO disco no puede colarse como vecina.
        s.add(Song(album=otro, title="Intrusa", slug="intrusa", track_number=2))
        s.commit()
        yield s


def _facts(db, titulo, monkeypatch):
    from app.db.models import Song
    from app.services import deep_research, song_facts

    monkeypatch.setattr(song_facts, "datos_de_cancion", lambda db, s: [])
    song = db.query(Song).filter(Song.title == titulo).one()
    return deep_research._hard_facts(db, "song", song, titulo)


def test_las_vecinas_de_una_pista_salen_del_catalogo(catalogo, monkeypatch):
    f = _facts(catalogo, "Hoy te la meto", monkeypatch)
    assert "pista 3 de 4" in f
    assert "justo antes de «Hoy te la meto» va «Ama, ama, ama y ensancha el alma»" in f
    assert "justo después de «Hoy te la meto» va «Golfa»" in f
    assert "Intrusa" not in f


def test_la_primera_abre_y_la_ultima_cierra(catalogo, monkeypatch):
    primera = _facts(catalogo, "Puta", monkeypatch)
    assert "«Puta» abre el disco" in primera and "justo antes" not in primera
    ultima = _facts(catalogo, "Golfa", monkeypatch)
    assert "«Golfa» cierra el disco" in ultima and "justo después" not in ultima
