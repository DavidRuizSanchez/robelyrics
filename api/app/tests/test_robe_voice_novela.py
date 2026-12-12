"""La novela de Robe es su voz, pero es ficción: lo que escribe fichas y posts no la ve, y
el consultorio y «Como lo diría Robe» la enseñan como lo que ESCRIBIÓ, nunca como algo
que le pasó."""
from __future__ import annotations

from types import SimpleNamespace

from app.services import retrieval


class _Qdrant:
    def __init__(self, puntos):
        self.puntos, self.filtros = puntos, []

    def query_points(self, collection_name, query, limit, query_filter, score_threshold):
        self.filtros.append(query_filter)
        return SimpleNamespace(points=self.puntos)


def _punto(tipo, titulo, frag, url=None, fecha=None, score=0.6):
    return SimpleNamespace(score=score, payload={
        "tipo": tipo, "titulo": titulo, "fragmento": frag, "url": url, "fecha": fecha})


def _tipos_excluidos(flt):
    return [v for c in (flt.must_not or []) for v in c.match.any]


def test_por_defecto_la_novela_no_entra(monkeypatch):
    q = _Qdrant([])
    monkeypatch.setattr(retrieval, "get_qdrant", lambda: q)
    retrieval.search_robe_voice([0.1], k=3)
    assert "robe_prose" in _tipos_excluidos(q.filtros[-1])


def test_con_novela_un_pasaje_y_dicho_como_su_obra(monkeypatch):
    t = "El viaje íntimo de la locura · PRIMERA PARTE · CAPÍTULO PRIMERO"
    q = _Qdrant([
        _punto("robe_prose", t, f"{t} El cerezo dormido parecía muerto. Esperó.",
               url="https://entreinteriores.com/_ref/el-viaje/texto#004", fecha="2009-01-01"),
        _punto("robe_prose", t + " (2)", "otro trozo de la novela."),
        _punto("robe_interview", "Entrevista en RockFM", "Yo escribo cuando me sale.",
               url="https://rockfm.fm/x"),
    ])
    monkeypatch.setattr(retrieval, "get_qdrant", lambda: q)
    out = retrieval.search_robe_voice([0.1], k=3, novela="con")
    assert _tipos_excluidos(q.filtros[-1]) == []
    assert [o["tipo"] for o in out] == ["robe_prose", "robe_interview"]
    novela = out[0]
    assert novela["titulo"] == "Robe, en «El viaje íntimo de la locura» (2009)"
    assert novela["fragmento"] == "El cerezo dormido parecía muerto. Esperó."
    assert novela["url"] is None  # la url de referencia del libro no existe
    assert out[1]["url"] == "https://rockfm.fm/x"


def test_recortar_frases_empieza_y_acaba_en_frase():
    texto = "mitad de una frase. " + "Una frase entera que cuenta algo. " * 30
    corto = retrieval.recortar_frases(texto, maximo=120)
    assert corto.startswith("Una frase") and corto.endswith(".") and len(corto) <= 120


def test_el_consultorio_etiqueta_la_novela_como_ficcion_y_la_biografia_como_suya():
    from app.services import consult
    prompt = consult._build_user_prompt("¿Qué es la locura?", [], [
        consult.Passage(tipo="robe_prose", titulo="El viaje", fragmento="El cerezo."),
        consult.Passage(tipo="biografia_autorizada", titulo="De profundis", fragmento="Nació.",
                        author_is_robe=False)])
    assert "FICCIÓN" in prompt and "NO te pasó a ti" in prompt
    assert "TU BIOGRAFÍA AUTORIZADA" in prompt
