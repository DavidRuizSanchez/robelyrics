"""Series temporales del panel de accesos: peticiones por día (u hora) cortadas por la
dimensión que se elija, con los mismos filtros que el explorador (02-12-2026).

Dos fuentes, y la respuesta dice cuál ha usado:
  - `access_daily`, para siempre, cuando los filtros y la dimensión caben en él
    (visitante, bot, verificación, recurso, familia de estado, país, asistente) y el
    grano es el día;
  - `access_log`, solo los últimos 30 días, para todo lo demás: código exacto, tipo
    de página, ruta, user-agent completo, IP, referer, tamaño u hora.

Las dimensiones abiertas (bots, rutas, user-agents…) se quedan con las `TOP` series de
más peso en el periodo y el resto se suma en «otros»: una serie más no se pinta con un
color inventado.
"""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from app.services.accesos.consultas import Filtros, _rango, _where

TOP = 8
MADRID = ZoneInfo("Europe/Madrid")
GRUPOS = {
    "personas": ("persona_probable",),
    "buscadores": ("buscador",),
    "ia": ("ia_entrenamiento", "ia_busqueda", "ia_usuario", "agente"),
    "otros": ("herramienta_seo", "preview", "servicio", "otro_bot"),
    "ruido": ("escaner", "script", "navegador_sospechoso"),
}


def _case_grupo(col: str) -> str:
    ramas = " ".join(f"WHEN {col} IN ({', '.join(repr(c) for c in cls)}) THEN '{g}'"
                     for g, cls in GRUPOS.items())
    return f"CASE {ramas} WHEN {col} = 'propio' THEN 'propio' ELSE 'otros' END"


# dimensión → (expresión sobre el detalle `a`, expresión sobre `access_daily` o None)
DIMENSIONES: dict[str, tuple[str, str | None]] = {
    "grupo": (_case_grupo("a.agent_class"), _case_grupo("agent_class")),
    "clase": ("a.agent_class", "agent_class"),
    "agente": ("CASE WHEN a.agent_class = 'persona_probable' THEN 'Personas' "
               "ELSE a.agent_name END",
               "CASE WHEN agent_class = 'persona_probable' THEN 'Personas' "
               "ELSE agent_name END"),
    "verificacion": ("coalesce(a.verification, '')", "verification"),
    "recurso": ("a.resource_type", "resource_type"),
    "status_familia": ("(a.status / 100)::text || 'xx'", "status_class"),
    "pais": ("coalesce(a.country, '')", "country"),
    "asistente": ("coalesce(a.ai_referral, '')", "ai_referral"),
    "status": ("a.status::text", None),
    "pagina": ("coalesce(a.page_type, '')", None),
    "ruta": ("a.path", None),
    "ua": ("coalesce(u.ua, '')", None),
}


def _where_resumen(f: Filtros) -> tuple[str, dict, list] | None:
    """Los filtros traducidos a `access_daily`, o None si alguno no cabe en él."""
    if (f.ip or f.path or f.referer or f.pagina or f.ua or f.bytes_min is not None
            or f.bytes_max is not None or f.hora_desde is not None
            or f.hora_hasta is not None):
        return None
    d0, d1 = _rango(f.desde, f.hasta)
    cond = ["day BETWEEN :d0 AND :d1"]
    p: dict = {"d0": d0, "d1": d1}
    expand: list = []
    if f.clases:
        cond.append("agent_class IN :clases")
        p["clases"] = f.clases
        expand.append(bindparam("clases", expanding=True))
    elif not f.incluir_propio:
        cond.append("agent_class <> 'propio'")
    for col, val in (("agent_name", f.agente), ("verification", f.verificacion),
                     ("resource_type", f.recurso),
                     ("country", f.pais.upper() if f.pais else None),
                     ("ai_referral", f.asistente)):
        if val:
            cond.append(f"{col} = :{col}")
            p[col] = val
    if f.status:
        if f.status == "error":
            cond.append("status_class IN ('4xx', '5xx')")
        elif f.status.endswith("xx") and f.status[0].isdigit():
            cond.append("status_class = :status_class")
            p["status_class"] = f.status
        else:
            return None  # un código exacto solo está en el detalle
    return " AND ".join(cond), p, expand


def _dias(d0: date, d1: date) -> list[str]:
    return [(d0 + timedelta(days=i)).isoformat() for i in range((d1 - d0).days + 1)]


def _horas(d0: date, d1: date) -> list[str]:
    """Las horas de Madrid que cubre el rango de días UTC del filtro."""
    t = datetime.combine(d0, datetime.min.time(), UTC)
    fin = datetime.combine(d1 + timedelta(days=1), datetime.min.time(), UTC)
    out = []
    while t < fin:
        out.append(t.astimezone(MADRID).strftime("%Y-%m-%dT%H"))
        t += timedelta(hours=1)
    return out


def serie(db: Session, f: Filtros, por: str = "grupo", grano: str = "auto",
          top: int = TOP) -> dict:
    por = por if por in DIMENSIONES else "grupo"
    d0, d1 = _rango(f.desde, f.hasta)
    if grano not in ("dia", "hora"):
        grano = "hora" if (d1 - d0).days <= 2 else "dia"
    if grano == "hora" and (d1 - d0).days > 6:
        grano = "dia"  # 24 barras por día: más de una semana no se lee
    expr_detalle, expr_resumen = DIMENSIONES[por]
    w_resumen = _where_resumen(f) if grano == "dia" and expr_resumen else None

    if w_resumen:
        fuente = "resumen"
        where, p, expand = w_resumen
        primero = db.execute(text("SELECT min(day) FROM access_daily")).scalar()
        filas = db.execute(text(
            f"SELECT day::text, {expr_resumen}, sum(hits) FROM access_daily WHERE {where} "
            "GROUP BY 1, 2").bindparams(*expand), p).all()
    else:
        fuente = "detalle"
        where, p, expand = _where(f)
        primero_ts = db.execute(text("SELECT min(ts) FROM access_log")).scalar()
        primero = primero_ts.astimezone(UTC).date() if primero_ts else None
        cubo = ("to_char(a.ts AT TIME ZONE 'Europe/Madrid', 'YYYY-MM-DD\"T\"HH24')"
                if grano == "hora" else "(a.ts AT TIME ZONE 'UTC')::date::text")
        union = "LEFT JOIN user_agents u ON u.id = a.ua_id" if por == "ua" else ""
        filas = db.execute(text(
            f"SELECT {cubo}, {expr_detalle}, count(*) "
            f"FROM (SELECT * FROM access_log WHERE {where}) a {union} GROUP BY 1, 2"
        ).bindparams(*expand), p).all()

    # El eje empieza en el primer día con datos de la fuente: antes no hay nada que
    # contar, y unas barras a cero dirían «no vino nadie».
    if primero and primero > d0:
        d0 = primero
    cubos = _horas(d0, d1) if grano == "hora" else _dias(d0, d1)
    idx = {c: i for i, c in enumerate(cubos)}

    totales: dict[str, int] = {}
    for _, k, n in filas:
        totales[k] = totales.get(k, 0) + int(n)
    orden = sorted(totales, key=lambda k: (-totales[k], k))
    elegidas = orden if por == "grupo" else orden[:max(1, top)]
    resto = set(orden) - set(elegidas)
    series = {k: [0] * len(cubos) for k in elegidas}
    otros = [0] * len(cubos)
    for c, k, n in filas:
        i = idx.get(c)
        if i is None:
            continue
        (otros if k in resto else series[k])[i] += int(n)
    return {
        "fuente": fuente, "grano": grano, "por": por,
        "desde": d0.isoformat(), "hasta": d1.isoformat(), "cubos": cubos,
        "series": [{"key": k, "valores": series[k], "total": totales[k]} for k in elegidas],
        "otros": ({"valores": otros, "total": sum(totales[k] for k in resto), "n": len(resto)}
                  if resto else None),
        "total": sum(totales.values()),
    }
