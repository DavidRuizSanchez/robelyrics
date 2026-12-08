"""Transcribir un concierto por trozos: los tiempos tienen que ser del bolo entero.

Si un trozo no suma su arranque, un estribillo del minuto 12 queda en el minuto 2
y el clip corta otra cosa.
"""
from __future__ import annotations

from types import SimpleNamespace

from scripts.instagram.transcribir_concierto import (
    TROZO_S,
    inicios_de_trozo,
    tramos_del_trozo,
)


def test_inicios_cubren_el_audio_y_tiran_el_resto_minimo():
    assert inicios_de_trozo(35 * 60) == [0, 300, 600, 900, 1200, 1500, 1800]
    assert inicios_de_trozo(600.5) == [0, 300]          # 0,5 s sueltos no van a Whisper
    assert inicios_de_trozo(601.5) == [0, 300, 600]
    assert inicios_de_trozo(0.4) == []


def test_tramos_llevan_el_desplazamiento_del_trozo():
    seg = SimpleNamespace(start=12.345, end=15.0, text=" hola", no_speech_prob=0.1,
                          avg_logprob=-0.4)
    sin_extras = SimpleNamespace(start=1.0, end=2.0, text=" x")
    tramos = tramos_del_trozo([seg, sin_extras], 2 * TROZO_S)
    assert tramos[0] == {"start_s": 612.35, "end_s": 615.0, "text": " hola",
                         "no_speech_prob": 0.1, "avg_logprob": -0.4}
    assert tramos[1]["start_s"] == 601.0
    assert tramos[1]["no_speech_prob"] is None


def test_trozo_sin_segmentos_no_rompe():
    assert tramos_del_trozo(None, 300) == []
