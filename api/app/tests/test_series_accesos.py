"""Series del panel de accesos (`app/services/accesos/series.py`): la parte pura.

El SQL es de Postgres y el CI no lo levanta; los totales se cotejaron en local contra
recuentos directos de `access_log` (02-12-2026)."""
from __future__ import annotations

from datetime import date

from app.services.accesos.consultas import Filtros
from app.services.accesos.series import GRUPOS, _case_grupo, _horas, _where_resumen


def test_horas_de_madrid_para_un_dia_utc():
    h = _horas(date(2026, 11, 30), date(2026, 11, 30))
    assert len(h) == 24
    # Medianoche UTC es la una en Madrid (invierno).
    assert h[0] == "2026-11-30T01" and h[-1] == "2026-12-01T00"


def test_el_resumen_solo_sirve_si_los_filtros_caben():
    assert _where_resumen(Filtros(agente="Googlebot", status="4xx", pais="es")) is not None
    assert _where_resumen(Filtros(status="error")) is not None
    for f in (Filtros(status="404"), Filtros(path="/robe"), Filtros(ip="66.249"),
              Filtros(pagina="song"), Filtros(ua="curl/8"), Filtros(hora_desde=3)):
        assert _where_resumen(f) is None


def test_cada_clase_tiene_un_grupo():
    clases = [c for cls in GRUPOS.values() for c in cls]
    assert len(clases) == len(set(clases))
    expr = _case_grupo("agent_class")
    assert "'propio'" in expr and all(f"'{c}'" in expr for c in clases)
