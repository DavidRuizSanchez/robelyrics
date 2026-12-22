"""El fact-check de un análisis de canción mira la letra de SU canción (#678, 22-12-2026).

«La canción infantil «El patio de mi casa» aparece en «El día de la bestia»» quedó sin
confirmar y retuvo la pieza: la letra iba en el material sin decir de qué canción era, y
el juez leyó el título como el de la película. El verso está en la letra cuatro veces."""

from app.services import fact_check
from app.services.fact_check import tramo_de_letra

LETRA = """Vi a la Virgen María, cansada de ser virgen
Metida en un portal
El patio de mi casa es particular;
Cuando llueve, se moja, como los demás
El patio de mi casa está lleno de tíos:
Unos son malincuentes, otros, asesinos (Pata)"""

AFIRMACION = "La canción infantil «El patio de mi casa» aparece en «El día de la bestia»."


def test_el_tramo_lleva_la_cancion_y_los_versos_citados():
    tramo = tramo_de_letra(AFIRMACION, LETRA, "El día de la bestia")
    assert tramo.startswith("Letra de la canción «El día de la bestia»")
    assert "El patio de mi casa es particular;" in tramo
    assert "El patio de mi casa está lleno de tíos:" in tramo
    assert "Virgen" not in tramo


def test_sin_tildes_ni_signos():
    tramo = tramo_de_letra("Dice «cansada de ser virgen».", LETRA, "El día de la bestia")
    assert "Vi a la Virgen María, cansada de ser virgen" in tramo


def test_lo_que_no_esta_en_la_letra_no_da_tramo():
    assert tramo_de_letra("Canta «el patio de tu casa»", LETRA, "El día de la bestia") == ""
    # El título de la canción no cuenta como cita: no está en la letra ni la prueba.
    assert tramo_de_letra("Es «El día de la bestia».", LETRA, "El día de la bestia") == ""
    # Una palabra suelta casaría con cualquier cosa.
    assert tramo_de_letra("Habla del «portal».", LETRA, "El día de la bestia") == ""


def test_sin_cancion_o_sin_letra_no_hace_nada():
    assert tramo_de_letra(AFIRMACION, LETRA, "") == ""
    assert tramo_de_letra(AFIRMACION, "", "El día de la bestia") == ""


def _preparar(monkeypatch, claim, veredicto_juez):
    monkeypatch.setattr(fact_check, "extract_claims", lambda body, **k: [claim])
    monkeypatch.setattr(fact_check, "extract_catalog_claims", lambda body, idx: [])
    monkeypatch.setattr(fact_check, "build_catalog_index", lambda db: None)
    monkeypatch.setattr(fact_check, "_resolve_db", lambda idx, c: None)
    vistos = []
    monkeypatch.setattr("app.services.web_verify.classify_with_evidence",
                        lambda c, ev: vistos.append(ev) or veredicto_juez)
    web = []
    monkeypatch.setattr(fact_check, "resolve_claim",
                        lambda *a, **k: web.append(1) or fact_check.Verdict(
                            claim, "unverifiable", evidence="", source="web"))
    return vistos, web


def test_check_body_confirma_con_la_letra(monkeypatch):
    claim = fact_check.Claim(text=AFIRMACION, type="other")
    vistos, web = _preparar(monkeypatch, claim, "supported")
    rep = fact_check.check_body(None, "x", cancion="El día de la bestia", letra=LETRA)
    assert rep.verdicts[0].status == "confirmed" and rep.to_review == []
    assert vistos and vistos[0].startswith("Letra de la canción «El día de la bestia»")
    assert web == []


def test_si_el_juez_no_lo_respalda_sigue_su_camino(monkeypatch):
    claim = fact_check.Claim(text=AFIRMACION, type="other")
    vistos, web = _preparar(monkeypatch, claim, "not_found")
    rep = fact_check.check_body(None, "x", cancion="El día de la bestia", letra=LETRA)
    assert rep.verdicts[0].status == "unverifiable"
    assert web == [1]


def test_sin_letra_no_cambia_nada(monkeypatch):
    claim = fact_check.Claim(text=AFIRMACION, type="other")
    vistos, web = _preparar(monkeypatch, claim, "supported")
    fact_check.check_body(None, "x")
    assert vistos == [] and web == [1]


def test_el_juez_de_un_analisis_ve_la_biografia_de_su_cancion(monkeypatch):
    """#678: el juez de rigor no veía el pasaje del libro y tachaba el encargo."""
    from types import SimpleNamespace

    from app.services import blog_gates
    from app.services import draft_generator as dg

    visto = {}

    def _cascada(db, **kw):
        visto["hard"] = kw["hard_facts"]
        return blog_gates.Juicio(True, None, [], 80, kw["body_md"])

    monkeypatch.setattr(blog_gates, "cascada_en_seco", _cascada)
    monkeypatch.setattr(dg, "letra_de", lambda db, p: "")
    monkeypatch.setattr(dg, "material_propio_de_propuesta", lambda db, p: "")
    monkeypatch.setattr(dg, "cancion_de", lambda db, p: "El día de la bestia")
    monkeypatch.setattr(dg, "tipo_pieza_de", lambda p: "song-analysis")
    monkeypatch.setattr("app.services.corpus_for_queries.pasajes_autorizados",
                        lambda db, t, **k: "[BIOGRAFÍAS] compuesta por encargo para la película")
    p = SimpleNamespace(id=678, kind="spotlight", source_type="song", source_id=55,
                        title="«El día de la bestia»", target_keyword=None, body_md="x",
                        review_reasons=None)
    dg._juzgar(None, p, "HECHOS DUROS", tensar=False)
    assert visto["hard"].startswith("HECHOS DUROS")
    assert "compuesta por encargo para la película" in visto["hard"]


def test_sin_cancion_el_juez_sigue_con_los_hechos(monkeypatch):
    from types import SimpleNamespace

    from app.services import draft_generator as dg

    monkeypatch.setattr(dg, "cancion_de", lambda db, p: "")
    p = SimpleNamespace(source_id=None)
    assert dg.biografia_para_el_juez(None, p) == ""
