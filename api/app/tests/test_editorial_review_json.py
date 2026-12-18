"""El juez reintenta con más presupuesto cuando su JSON llega cortado (18-12-2026: 4 de
16 juicios de análisis de canción quedaban sin veredicto por eso)."""

from types import SimpleNamespace

import pytest

from app.services import editorial_review as er


class _Cliente:
    def __init__(self, respuestas, topes):
        self._respuestas = list(respuestas)
        self._topes = topes
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self._topes.append(kw.get("max_completion_tokens"))
        contenido = self._respuestas.pop(0)
        return SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(content=contenido), finish_reason="length")])


def _con(monkeypatch, respuestas):
    topes: list = []
    monkeypatch.setattr("openai.OpenAI", lambda **k: _Cliente(respuestas, topes))
    monkeypatch.setattr(er, "openai_chat_kwargs",
                        lambda tier, **k: {"model": "x",
                                           "max_completion_tokens": k["max_completion_tokens"]})
    return topes


def test_un_json_cortado_se_reintenta_con_mas_presupuesto(monkeypatch):
    topes = _con(monkeypatch, ['{"score": 78, "reasons": ["Incluye versos', '{"score": 78}'])
    assert er._juzgar_json("k", "sys", "user") == {"score": 78}
    assert topes == list(er.PRESUPUESTO_JUEZ)


def test_si_tampoco_llega_entero_el_juez_sigue_caido(monkeypatch):
    _con(monkeypatch, ['{"score": 7', '{"score": 7'])
    with pytest.raises(ValueError):
        er._juzgar_json("k", "sys", "user")


def test_un_json_entero_no_gasta_un_segundo_intento(monkeypatch):
    topes = _con(monkeypatch, ['{"score": 82}'])
    assert er._juzgar_json("k", "sys", "user") == {"score": 82}
    assert topes == [er.PRESUPUESTO_JUEZ[0]]
