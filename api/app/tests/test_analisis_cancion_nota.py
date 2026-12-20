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


def _sin_metodo3(monkeypatch):
    """Los tests de antes del método 3 (18-12-2026): dos vueltas, piso 70 y un juicio."""
    from app.services import draft_generator as dg

    monkeypatch.setattr(dg, "MAX_REESCRITURAS_POR_TIPO", {})
    monkeypatch.setattr(dg, "OBJETIVO_POR_TIPO", {})
    monkeypatch.setattr(dg, "CONFIRMACIONES_POR_TIPO", {})


def _juzgar_con(monkeypatch, veredictos, *, repeticiones=None, metodo3=False):
    from app.services import draft_generator as dg

    if not metodo3:
        _sin_metodo3(monkeypatch)

    vistos = []

    def regenera(db, p, persist=True, juzgar=True):
        vistos.append(dg._CORRECCIONES.get())
        p.body_md = f"v{len(vistos)}"
        return True

    seq = iter(veredictos)
    monkeypatch.setattr(dg, "hechos_de_propuesta", lambda db, p: "")
    monkeypatch.setattr(dg, "_juzgar", lambda db, p, hard, **kw: next(seq))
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


# --------------------------------------------------------------------------- #
# S6. El fact-check sabe de qué canción va la pieza
# --------------------------------------------------------------------------- #
class _ClienteQueAnota:
    """Cliente de OpenAI de mentira que guarda lo que se le pide."""

    def __init__(self):
        self.mensajes = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, messages, **_k):
        self.mensajes.append(messages)
        return SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(content='{"claims": []}'))])


def test_el_extractor_sabe_de_que_cancion_va_la_pieza():
    # #490: «La canción ocupa la pista 11 de Agila», bajo «## En Agila», se extraía
    # como «Agila ocupa la pista 11 de Agila» y frenaba un dato correcto.
    from app.services.fact_check import extract_claims

    cli = _ClienteQueAnota()
    extract_claims("## En «Agila»\n\nLa canción ocupa la pista 11.", client=cli,
                   cancion="Correcaminos ¡Estate al loro!")
    usuario = cli.mensajes[0][-1]["content"]
    assert "«Correcaminos ¡Estate al loro!»" in usuario and "la canción" in usuario
    # Sin canción, el mensaje es el de siempre.
    cli2 = _ClienteQueAnota()
    extract_claims("Texto.", client=cli2)
    assert cli2.mensajes[0][-1]["content"].startswith("ARTÍCULO:")


def test_la_cascada_pasa_la_cancion_y_devuelve_lo_no_confirmado(monkeypatch):
    from app.services import blog_gates, editorial_review, fact_check, publishing, source_guard
    from app.services.fact_check import Claim, FactCheckReport, Verdict

    vistas = {}

    def check_body(db, cuerpo, **kw):
        vistas.update(kw)
        malo = Claim(text="Hammond en 1994", type="other",
                     quote="Iñaki Antón añadió arreglos de órgano Hammond")
        return FactCheckReport(verdicts=[Verdict(malo, "unverifiable", source="web")])

    monkeypatch.setattr(editorial_review, "review",
                        lambda *a, **k: EditorialVerdict("pass", 82, ["ok"], None))
    monkeypatch.setattr(publishing, "gates_deterministas", lambda db, p: None)
    monkeypatch.setattr(source_guard, "nombres_de_fuentes", lambda db: [])
    monkeypatch.setattr(blog_gates, "nombres_dudosos", lambda db, c: [])
    monkeypatch.setattr(fact_check, "check_body", check_body)
    j = blog_gates.cascada_en_seco(None, kind="spotlight", subject="t", title="t",
                                   body_md="x", foco=False, cancion="Jesucristo García")
    assert vistas["cancion"] == "Jesucristo García"
    assert j.bloquea == "facts"
    assert j.sin_confirmar == ["Iñaki Antón añadió arreglos de órgano Hammond"]


def test_cancion_de_solo_en_un_analisis_de_cancion():
    from app.services.draft_generator import cancion_de

    class _Db:
        def get(self, modelo, pk):
            return SimpleNamespace(title="Standby") if pk == 7 else None

    assert cancion_de(_Db(), _propuesta()) == "Standby"
    assert cancion_de(_Db(), _propuesta(kind="album-anniversary", source_type="album")) == ""


# --------------------------------------------------------------------------- #
# S7. Lo que el fact-check no confirma se quita y se vuelve a juzgar
# --------------------------------------------------------------------------- #
CUERPO_466 = (
    "## La grabación\n\n"
    "La canción se grabó en 1989 y abre con una guitarra seca que marca el paso. "
    "En la regrabación de 1994 Iñaki Antón añadió arreglos de órgano Hammond. "
    "La voz entra a los doce segundos y no vuelve a callarse hasta el final. "
    "El estribillo se repite tres veces y cada vez suena más cansado."
)
HAMMOND = "En la regrabación de 1994 Iñaki Antón añadió arreglos de órgano Hammond"


def _limpiar_con(monkeypatch, veredictos, *, limpiar=True, cuerpo=CUERPO_466):
    from app.services import draft_generator as dg

    vistos = []
    seq = iter(veredictos)

    def juzgar(db, p, hard, **kw):
        vistos.append(p.body_md)
        j = next(seq)
        j.cuerpo = j.cuerpo or p.body_md
        return j

    monkeypatch.setattr(dg, "_juzgar", juzgar)
    monkeypatch.setattr(dg, "_corta", lambda p: False)
    p = _propuesta(body_md=cuerpo)
    j = dg._juzgar_sin_lo_no_confirmado(None, p, "", limpiar=limpiar)
    return p, j, vistos


def test_se_quita_lo_no_confirmado_y_pasa(monkeypatch):
    p, j, vistos = _limpiar_con(monkeypatch, [
        Juicio(False, "facts", ["sin confirmar: Hammond"], 82, sin_confirmar=[HAMMOND]),
        Juicio(True, None, [], 82),
    ])
    assert j.pasa and len(vistos) == 2
    assert "Hammond" not in vistos[1] and "Hammond" not in p.body_md
    assert "guitarra seca" in p.body_md and "doce segundos" in p.body_md


def test_si_sin_la_frase_lo_frena_otro_filtro_se_deja_como_estaba(monkeypatch):
    p, j, _ = _limpiar_con(monkeypatch, [
        Juicio(False, "facts", ["sin confirmar: Hammond"], 82, sin_confirmar=[HAMMOND]),
        Juicio(False, "rigor", ["corta"], 40),
    ])
    assert j.bloquea == "facts" and p.body_md == CUERPO_466


def test_sin_limpiar_o_sin_la_frase_literal_no_se_toca(monkeypatch):
    # El backlog del cron solo juzga: no reescribe ni quita.
    p, j, vistos = _limpiar_con(monkeypatch, [
        Juicio(False, "facts", ["x"], 82, sin_confirmar=[HAMMOND])], limpiar=False)
    assert len(vistos) == 1 and p.body_md == CUERPO_466
    # Una cita que no está literal en el texto no se quita a ciegas.
    p, j, vistos = _limpiar_con(monkeypatch, [
        Juicio(False, "facts", ["x"], 82, sin_confirmar=["una frase que no está"])])
    assert len(vistos) == 1 and p.body_md == CUERPO_466


def test_juzgar_borrador_limpia_antes_de_decidir(monkeypatch):
    from app.services import draft_generator as dg

    seq = iter([Juicio(False, "facts", ["Hammond"], 82, sin_confirmar=[HAMMOND]),
                Juicio(True, None, [], 82)])

    def juzgar(db, p, hard, **kw):
        j = next(seq)
        j.cuerpo = p.body_md
        return j

    _sin_metodo3(monkeypatch)
    monkeypatch.setattr(dg, "hechos_de_propuesta", lambda db, p: "")
    monkeypatch.setattr(dg, "_juzgar", juzgar)
    monkeypatch.setattr(dg, "_corta", lambda p: False)
    p = _propuesta(body_md=CUERPO_466)
    dg.juzgar_borrador(None, p)
    assert p.review_verdict == "pasa" and "Hammond" not in p.body_md


# --------------------------------------------------------------------------- #
# Método 3 (18-12-2026): objetivo 78, hasta cuatro vueltas y la decisión de la medición
# --------------------------------------------------------------------------- #
def test_decide_con_tres_juicios_del_texto_que_se_guarda(monkeypatch):
    """Entre interiores: 58 en el bucle (borrador en crudo), 82/82/82 su versión tensada."""
    from app.services import draft_generator as dg

    vistos = []

    def juzgar(db, p, hard, tensar=None):
        vistos.append((p.body_md, tensar))
        if tensar is False:
            return Juicio(True, None, [], 82, "re-tensado")
        return Juicio(True, None, ["plana"], 58, "tensado")

    monkeypatch.setattr(dg, "MAX_REESCRITURAS_POR_TIPO", {})
    monkeypatch.setattr(dg, "OBJETIVO_POR_TIPO", {})
    monkeypatch.setattr(dg, "hechos_de_propuesta", lambda db, p: "")
    monkeypatch.setattr(dg, "_juzgar", juzgar)
    monkeypatch.setattr(dg, "_corta", lambda p: False)
    monkeypatch.setattr(dg, "generate_proposal_draft", lambda *a, **k: False)
    p = _propuesta(body_md="crudo")
    dg.juzgar_borrador(None, p)
    # Se juzga y se guarda la versión tensada, sin volver a tensarla.
    assert vistos[1:] == [("tensado", False)] * 3
    assert p.body_md == "tensado" and p.review_verdict == "pasa" and p.review_score == 82


def test_cuenta_el_peor_de_los_tres(monkeypatch):
    p, _ = _juzgar_con(monkeypatch, [
        Juicio(True, None, [], 80, "v0"),
        Juicio(True, None, [], 82, "x"), Juicio(True, None, [], 68, "x"),
        Juicio(True, None, [], 80, "x"),
    ], metodo3=True)
    assert p.review_score == 68 and p.body_md == "v0"


def test_un_juicio_que_no_pasa_lo_retiene(monkeypatch):
    p, _ = _juzgar_con(monkeypatch, [
        Juicio(True, None, [], 80, "v0"),
        Juicio(True, None, [], 78, "x"),
        Juicio(False, "rigor", ["no dice cómo suena"], 60, "x"),
    ], metodo3=True)
    assert p.review_verdict != "pasa"


def test_lo_que_un_juicio_no_confirma_se_quita(monkeypatch):
    """Cabezabajo, 18-12-2026: solo un juicio de tres cazó a Milindris."""
    from app.services import draft_generator as dg

    milindris = "Milindris toca otro instrumento en «Cabezabajo»."
    cuerpo = ("La canción abre con la tempestad y no la suelta en toda la letra. " * 6
              + milindris + " " + "Y vuelve la tempestad al final de cada estrofa. " * 6)
    seq = iter([Juicio(True, None, [], 80),
                Juicio(False, "facts", ["sin confirmar"], 80, sin_confirmar=[milindris]),
                Juicio(True, None, [], 80), Juicio(True, None, [], 80),
                Juicio(True, None, [], 82)])

    def juzgar(db, p, hard, **kw):
        j = next(seq)
        j.cuerpo = p.body_md
        return j

    monkeypatch.setattr(dg, "hechos_de_propuesta", lambda db, p: "")
    monkeypatch.setattr(dg, "_juzgar", juzgar)
    monkeypatch.setattr(dg, "_corta", lambda p: False)
    p = _propuesta(body_md=cuerpo)
    dg.juzgar_borrador(None, p)
    assert p.review_verdict == "pasa" and "Milindris" not in p.body_md


# --------------------------------------------------------------------------- #
# Como mucho cuatro versos en todo el texto (David, 19-12-2026)
# --------------------------------------------------------------------------- #
LETRA_POEMA = """Quise mirar
Y entré dentro de mi interior
Si se va
Mi cuerpo se evapora y pierde solidez
Y flota en el vacío de la soledad
En cada bocanada
Salgo desde nada (Eh-eh-eh-eh, eh-ah)
Para que veas el mar
Para que veas el mal
Si se va
Mi cuerpo se evapora y pierde solidez"""


def test_versos_citados_cuenta_lineas_distintas():
    from app.services.historias_disco import versos_citados

    texto = ("Arranca con «Quise mirar / Y entré dentro de mi interior». El estribillo, «Si se "
             "va», vuelve con «Mi cuerpo se evapora y pierde solidez» y otra vez «Si se va».")
    assert len(versos_citados(texto, LETRA_POEMA)) == 4   # el estribillo repetido cuenta una


def test_versos_citados_no_cuenta_titulos_ni_palabras_sueltas():
    from app.services.historias_disco import versos_citados

    texto = ("«[Poema sobrecogido](https://x/poema)» va antes de «Manué IV». De «mar» a "
             "«mal» hay una letra. «En cada bocanada / Salgo desde nada».")
    assert versos_citados(texto, LETRA_POEMA, ["Poema sobrecogido", "Manué IV"]) == [
        "en cada bocanada", "salgo desde nada eh eh eh eh eh ah"]


def test_versos_citados_sin_letra_no_cuenta_nada():
    from app.services.historias_disco import versos_citados

    assert versos_citados("«Quise mirar»", "") == []


def _con_tope(monkeypatch, cuerpo, *, juicio_cuerpo=""):
    from app.services import draft_generator as dg

    monkeypatch.setattr(dg, "_titulos_de_la_cancion", lambda db, p: [])
    p = _propuesta(body_md=cuerpo)
    return dg.con_tope_de_versos(None, p, Juicio(True, None, ["bien"], 82, juicio_cuerpo),
                                 LETRA_POEMA)


CINCO_VERSOS = ("«Quise mirar / Y entré dentro de mi interior». «Si se va». «En cada bocanada "
                "/ Salgo desde nada».")


def test_mas_de_cuatro_versos_no_pasa(monkeypatch):
    j = _con_tope(monkeypatch, CINCO_VERSOS)
    assert not j.pasa and j.bloquea == "versos" and j.score == 82
    assert j.motivos[0].startswith("cita 5 versos") and j.motivos[1:] == ["bien"]


def test_cuatro_versos_pasan_igual(monkeypatch):
    j = _con_tope(monkeypatch, "«Quise mirar». «Si se va». «En cada bocanada / Salgo desde nada».")
    assert j.pasa and j.bloquea is None and j.motivos == ["bien"]


def test_tambien_cuenta_lo_que_se_guardaria(monkeypatch):
    j = _con_tope(monkeypatch, "«Quise mirar».", juicio_cuerpo=CINCO_VERSOS)
    assert not j.pasa and j.bloquea == "versos"


def test_sin_letra_no_se_cuenta(monkeypatch):
    from app.services import draft_generator as dg

    j = dg.con_tope_de_versos(None, _propuesta(body_md=CINCO_VERSOS),
                              Juicio(True, None, [], 82), "")
    assert j.pasa


def test_los_versos_de_mas_se_devuelven_al_redactor(monkeypatch):
    motivo = "cita 9 versos de la letra y el máximo en todo el texto son 4"
    p, vistos = _juzgar_con(monkeypatch, [
        Juicio(False, "versos", [motivo], 80, "v0"),
        Juicio(True, None, [], 80, "v1"),
    ])
    assert vistos == [motivo]
    assert p.review_verdict == "pasa" and p.body_md == "v1"


def test_si_no_baja_de_cuatro_versos_queda_retenida(monkeypatch):
    motivo = "cita 9 versos de la letra y el máximo en todo el texto son 4"
    p, vistos = _juzgar_con(monkeypatch, [Juicio(False, "versos", [motivo], 80, "v")] * 3)
    assert len(vistos) == 2 and p.review_verdict == "retenida"


# --------------------------------------------------------------------------- #
# Los versos de más se quitan antes de juzgar (19-12-2026)
# --------------------------------------------------------------------------- #
def test_recortar_versos_se_queda_con_los_cuatro_primeros():
    from app.services.historias_disco import recortar_versos, versos_citados

    texto = ("## La letra\n\nArranca con «Quise mirar». Sigue con «Si se va». Luego «En cada "
             "bocanada / Salgo desde nada». Y remata con «Para que veas el mar». Lo que queda "
             "es la soledad.\n\n## El sonido\n\nLa voz entra tarde y el final se apaga.")
    limpio, quitadas = recortar_versos(texto, LETRA_POEMA)
    assert quitadas == ["Y remata con «Para que veas el mar»."]
    assert len(versos_citados(limpio, LETRA_POEMA)) == 4
    assert "Lo que queda es la soledad." in limpio and "## El sonido" in limpio


def test_recortar_versos_repetir_uno_ya_citado_no_cuenta():
    from app.services.historias_disco import recortar_versos

    texto = ("«Quise mirar». «Si se va». «En cada bocanada / Salgo desde nada». Vuelve «Si se "
             "va», igual. Luego «Para que veas el mal». Y una frase más sin cita. Y otra.")
    limpio, quitadas = recortar_versos(texto, LETRA_POEMA)
    assert quitadas == ["Luego «Para que veas el mal»."]
    assert "Vuelve «Si se va», igual." in limpio


def test_recortar_versos_no_toca_parrafos_sin_versos_de_mas():
    from app.services.historias_disco import recortar_versos

    texto = ("- una lista\n- que no se toca\n\n«Quise mirar». «Si se va». «En cada bocanada / "
             "Salgo desde nada». Otra frase. Y otra más. «Para que veas el mar».")
    limpio, _ = recortar_versos(texto, LETRA_POEMA)
    assert limpio.startswith("- una lista\n- que no se toca\n\n")


def test_recortar_versos_quita_el_encabezado_que_se_queda_vacio():
    from app.services.historias_disco import recortar_versos

    texto = ("## Uno\n\n«Quise mirar». «Si se va». «En cada bocanada / Salgo desde nada». Una "
             "frase. Otra frase. Y otra.\n\n## Dos\n\n«Para que veas el mar».\n\n## Tres\n\n"
             "Sin versos aquí.")
    limpio, _ = recortar_versos(texto, LETRA_POEMA)
    assert "## Dos" not in limpio and "## Tres" in limpio


def test_recortar_versos_no_se_lleva_mas_de_la_mitad():
    from app.services.historias_disco import recortar_versos

    texto = ("«Quise mirar / Y entré dentro de mi interior / Si se va / Mi cuerpo se evapora y "
             "pierde solidez». «En cada bocanada». «Para que veas el mar».")
    assert recortar_versos(texto, LETRA_POEMA) is None


def test_recortar_versos_con_cuatro_no_hace_nada():
    from app.services.historias_disco import recortar_versos

    texto = "«Quise mirar». «Si se va». «En cada bocanada / Salgo desde nada»."
    assert recortar_versos(texto, LETRA_POEMA) == (texto, [])


def _recorte(monkeypatch, cuerpo, *, corta=False):
    from app.services import draft_generator as dg

    monkeypatch.setattr(dg, "letra_de", lambda db, p: LETRA_POEMA)
    monkeypatch.setattr(dg, "_titulos_de_la_cancion", lambda db, p: [])
    monkeypatch.setattr(dg, "_corta", lambda p: corta)
    p = _propuesta(body_md=cuerpo)
    return dg.recortar_versos_de_mas(None, p), p


SEIS_FRASES = ("«Quise mirar». «Si se va». «En cada bocanada / Salgo desde nada». Una frase. "
               "Otra. «Para que veas el mar».")


def test_recortar_versos_de_mas_cambia_el_cuerpo(monkeypatch):
    hecho, p = _recorte(monkeypatch, SEIS_FRASES)
    assert hecho and "Para que veas el mar" not in p.body_md


def test_recortar_versos_de_mas_no_deja_la_pieza_corta(monkeypatch):
    hecho, p = _recorte(monkeypatch, SEIS_FRASES, corta=True)
    assert not hecho and p.body_md == SEIS_FRASES


def test_el_juicio_con_limpieza_recorta_y_sin_limpieza_no(monkeypatch):
    from app.services import draft_generator as dg

    monkeypatch.setattr(dg, "letra_de", lambda db, p: LETRA_POEMA)
    monkeypatch.setattr(dg, "_titulos_de_la_cancion", lambda db, p: [])
    monkeypatch.setattr(dg, "_corta", lambda p: False)
    monkeypatch.setattr(dg, "_juzgar", lambda db, p, hard, **kw: Juicio(True, None, [], 80))
    p = _propuesta(body_md=SEIS_FRASES)
    dg._juzgar_sin_lo_no_confirmado(None, p, "", limpiar=False)
    assert p.body_md == SEIS_FRASES
    dg._juzgar_sin_lo_no_confirmado(None, p, "")
    assert "Para que veas el mar" not in p.body_md
