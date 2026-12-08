"""GA4 por página de entrada (`scripts/accesos/ga4_diario.py`): la parte pura."""
from __future__ import annotations

from scripts.accesos.ga4_diario import agregar, ruta


def test_ruta_como_la_guardan_los_logs():
    assert ruta("/robe/") == "/robe"
    assert ruta("/discografia?artist=robe") == "/discografia"
    assert ruta("/") == "/" and ruta("/?utm_source=x") == "/"
    assert ruta("") == "(not set)"
    assert ruta("(not set)") == "(not set)"


def _f(path, source, medium="referral", s=1, e=0):
    return {"day": "2026-11-20", "path": path, "source": source, "medium": medium,
            "sessions": s, "engaged_sessions": e}


def test_agregar_suma_rutas_iguales_y_pone_el_asistente():
    filas = agregar([_f("/robe", "chatgpt.com", s=2, e=1), _f("/robe", "chatgpt.com", s=1),
                     _f("/robe", "google", "organic", s=5, e=3)])
    por_fuente = {f["source"]: f for f in filas}
    assert len(filas) == 2
    assert por_fuente["chatgpt.com"]["sessions"] == 3
    assert por_fuente["chatgpt.com"]["engaged_sessions"] == 1
    assert por_fuente["chatgpt.com"]["asistente"] == "chatgpt"
    assert por_fuente["google"]["asistente"] is None
