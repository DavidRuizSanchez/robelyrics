"""Consultas del panel de logs (`/biblioteca/admin/accesos`).

Dos fuentes, y el panel dice siempre cuál usa:
  - `access_log`: cada petición, solo los últimos 30 días (con IP). El explorador.
  - `access_daily` / `access_page_daily`: resúmenes por día, para siempre. Las
    tendencias y los listados por página.

Los días y las horas de los filtros son UTC, como se guardan: el panel convierte a
hora de Madrid al pintar.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from app.services.accesos.clasificador import CLASES_BOT, CLASES_IA

CLASES_SIN_RUIDO = ("propio",)
MAX_LIMIT = 500
MAX_CSV = 50_000


def _rango(desde: date | None, hasta: date | None, dias: int = 30) -> tuple[date, date]:
    hasta = hasta or datetime.now(UTC).date()
    desde = desde or hasta - timedelta(days=dias - 1)
    return desde, hasta


def _ts(d: date, fin: bool = False) -> datetime:
    base = datetime(d.year, d.month, d.day, tzinfo=UTC)
    return base + timedelta(days=1) if fin else base


# --------------------------------------------------------------------------- resumen
def resumen(db: Session, desde: date | None = None, hasta: date | None = None) -> dict:
    d0, d1 = _rango(desde, hasta)
    p = {"d0": d0, "d1": d1}
    por_dia = db.execute(text("""
        SELECT day, agent_class, sum(hits) FROM access_daily
        WHERE day BETWEEN :d0 AND :d1 GROUP BY day, agent_class ORDER BY day"""), p).all()
    por_clase = db.execute(text("""
        SELECT agent_class, sum(hits), sum(bytes) FROM access_daily
        WHERE day BETWEEN :d0 AND :d1 GROUP BY agent_class ORDER BY 2 DESC"""), p).all()
    agentes = db.execute(text("""
        SELECT agent_class, agent_name, sum(hits),
               sum(hits) FILTER (WHERE verification = 'verificado'),
               sum(hits) FILTER (WHERE verification = 'no_coincide'),
               sum(hits) FILTER (WHERE verification = 'firmado'),
               sum(hits) FILTER (WHERE resource_type = 'pagina')
        FROM access_daily WHERE day BETWEEN :d0 AND :d1
          AND agent_class IN :bots
        GROUP BY agent_class, agent_name ORDER BY 3 DESC LIMIT 60""").bindparams(
        bindparam("bots", expanding=True)), {**p, "bots": sorted(CLASES_BOT - {"escaner", "script"})}).all()
    ia_dia = db.execute(text("""
        SELECT day, agent_class, sum(hits) FROM access_daily
        WHERE day BETWEEN :d0 AND :d1 AND agent_class IN :ia
        GROUP BY day, agent_class ORDER BY day""").bindparams(bindparam("ia", expanding=True)),
        {**p, "ia": sorted(CLASES_IA)}).all()
    desde_ia = db.execute(text("""
        SELECT ai_referral, sum(hits) FILTER (WHERE resource_type = 'pagina') FROM access_daily
        WHERE day BETWEEN :d0 AND :d1 AND ai_referral <> '' AND agent_class = 'persona_probable'
        GROUP BY ai_referral ORDER BY 2 DESC"""), p).all()
    # GA4 en el mismo periodo: sesiones que entran desde un asistente. Solo ve a quien
    # acepta las cookies, así que es una proporción de lo que cuentan los logs.
    ga4_ia = db.execute(text("""
        SELECT asistente, sum(sessions) FROM ga4_page_daily
        WHERE day BETWEEN :d0 AND :d1 AND asistente IS NOT NULL
        GROUP BY asistente ORDER BY 2 DESC"""), p).all()
    ga4_hasta = db.execute(text("SELECT max(day) FROM ga4_page_daily")).scalar()
    googlebot = db.execute(text("""
        SELECT day, sum(hits), sum(hits) FILTER (WHERE verification = 'verificado')
        FROM access_daily WHERE day BETWEEN :d0 AND :d1 AND agent_name = 'Googlebot'
          AND resource_type = 'pagina' GROUP BY day ORDER BY day"""), p).all()
    nuevos = db.execute(text("""
        SELECT u.agent_class, u.agent_name, u.ua, u.first_seen,
               (SELECT count(*) FROM access_log a WHERE a.ua_id = u.id)
        FROM user_agents u
        WHERE u.first_seen >= :desde AND u.agent_class IN :bots
          -- Con menos de una semana de histórico todo parecería nuevo.
          AND u.first_seen >= (SELECT min(first_seen) FROM user_agents) + interval '7 days'
        ORDER BY 5 DESC LIMIT 15""").bindparams(bindparam("bots", expanding=True)),
        {"desde": datetime.now(UTC) - timedelta(days=7),
         "bots": sorted(CLASES_BOT - {"escaner", "script"})}).all()
    # El eje empieza en el primer día con datos: antes del 16-11-2026 no hay log.
    primero = db.execute(text("SELECT min(day) FROM access_daily")).scalar()
    if primero and primero > d0:
        d0 = primero
    return {
        "desde": d0.isoformat(), "hasta": d1.isoformat(),
        "por_dia": [{"dia": d.isoformat(), "clase": c, "hits": int(h)} for d, c, h in por_dia],
        "por_clase": [{"clase": c, "hits": int(h), "bytes": int(b or 0)} for c, h, b in por_clase],
        "agentes": [{"clase": c, "nombre": n, "hits": int(h), "verificados": int(v or 0),
                     "no_coincide": int(x or 0), "firmados": int(f or 0), "paginas": int(pg or 0)}
                    for c, n, h, v, x, f, pg in agentes],
        "ia_por_dia": [{"dia": d.isoformat(), "clase": c, "hits": int(h)} for d, c, h in ia_dia],
        "desde_asistentes": [{"asistente": a, "visitas": int(v or 0)} for a, v in desde_ia],
        "ga4_desde_asistentes": [{"asistente": a, "sesiones": int(v or 0)} for a, v in ga4_ia],
        "ga4_hasta": ga4_hasta.isoformat() if ga4_hasta else None,
        "googlebot_por_dia": [{"dia": d.isoformat(), "hits": int(h), "verificados": int(v or 0)}
                              for d, h, v in googlebot],
        "agentes_nuevos": [{"clase": c, "nombre": n, "ua": ua, "first_seen": fs.isoformat(),
                            "hits": int(h)} for c, n, ua, fs, h in nuevos],
    }


# --------------------------------------------------------------------------- explorador
@dataclass
class Filtros:
    desde: date | None = None
    hasta: date | None = None
    clases: list[str] = field(default_factory=list)
    agente: str | None = None
    verificacion: str | None = None
    status: str | None = None          # "404", "4xx" o "error" (4xx y 5xx)
    recurso: str | None = None
    pagina: str | None = None
    pais: str | None = None
    ip: str | None = None              # prefijo
    path: str | None = None            # contiene
    referer: str | None = None         # host contiene
    asistente: str | None = None
    bytes_min: int | None = None
    bytes_max: int | None = None
    hora_desde: int | None = None      # 0-23, hora de Madrid
    hora_hasta: int | None = None
    incluir_propio: bool = False
    ua: str | None = None              # user-agent exacto (para pulsar en la gráfica)


def _where(f: Filtros) -> tuple[str, dict, list]:
    d0, d1 = _rango(f.desde, f.hasta)
    cond = ["ts >= :t0", "ts < :t1"]
    p: dict = {"t0": _ts(d0), "t1": _ts(d1, fin=True)}
    expand: list = []
    if f.clases:
        cond.append("agent_class IN :clases")
        p["clases"] = f.clases
        expand.append(bindparam("clases", expanding=True))
    elif not f.incluir_propio:
        cond.append("agent_class <> 'propio'")
    for col, val in (("agent_name", f.agente), ("verification", f.verificacion),
                     ("resource_type", f.recurso), ("page_type", f.pagina),
                     ("country", f.pais.upper() if f.pais else None),
                     ("ai_referral", f.asistente)):
        if val:
            cond.append(f"{col} = :{col}")
            p[col] = val
    if f.status:
        if f.status == "error":
            cond.append("status >= 400")
        elif f.status.endswith("xx") and f.status[0].isdigit():
            cond.append("status / 100 = :status_cl")
            p["status_cl"] = int(f.status[0])
        elif f.status.isdigit():
            cond.append("status = :status")
            p["status"] = int(f.status)
    if f.ua:
        cond.append("ua_id IN (SELECT id FROM user_agents WHERE ua = :ua)")
        p["ua"] = f.ua
    if f.ip:
        cond.append("ip LIKE :ip")
        p["ip"] = f.ip.strip() + "%"
    if f.path and f.path.startswith("="):
        # Ruta exacta («=/»): lo que pone la gráfica al pulsar una ruta. «Contiene /»
        # casaría con todas.
        cond.append("path = :path")
        p["path"] = f.path[1:].strip()
    elif f.path:
        cond.append("path ILIKE :path")
        p["path"] = f"%{f.path.strip()}%"
    if f.referer:
        cond.append("referer_host ILIKE :referer")
        p["referer"] = f"%{f.referer.strip()}%"
    if f.bytes_min is not None:
        cond.append("bytes >= :bmin")
        p["bmin"] = f.bytes_min
    if f.bytes_max is not None:
        cond.append("bytes <= :bmax")
        p["bmax"] = f.bytes_max
    if f.hora_desde is not None or f.hora_hasta is not None:
        cond.append("extract(hour FROM ts AT TIME ZONE 'Europe/Madrid') BETWEEN :h0 AND :h1")
        p["h0"] = f.hora_desde if f.hora_desde is not None else 0
        p["h1"] = f.hora_hasta if f.hora_hasta is not None else 23
    return " AND ".join(cond), p, expand


_COLUMNAS = ("a.id, a.ts, a.method, a.path, a.query, a.status, a.bytes, a.duration_ms, a.ip, "
             "a.country, a.via_cloudflare, a.referer_host, a.ai_referral, a.resource_type, "
             "a.page_type, a.agent_class, a.agent_name, a.verification, a.signature_agent, "
             "a.next_cache, u.ua")


def _fila(r) -> dict:
    return {
        "id": r.id, "ts": r.ts.isoformat(), "method": r.method, "path": r.path,
        "query": r.query, "status": r.status, "bytes": r.bytes, "duration_ms": r.duration_ms,
        "ip": r.ip, "country": r.country, "via_cloudflare": r.via_cloudflare,
        "referer_host": r.referer_host, "asistente": r.ai_referral,
        "recurso": r.resource_type, "pagina": r.page_type, "clase": r.agent_class,
        "agente": r.agent_name, "verificacion": r.verification, "firma": r.signature_agent,
        "next_cache": r.next_cache, "ua": r.ua,
    }


def peticiones(db: Session, f: Filtros, offset: int = 0, limit: int = 100) -> dict:
    where, p, expand = _where(f)
    limit = max(1, min(limit, MAX_LIMIT))
    total = db.execute(text(f"SELECT count(*) FROM access_log WHERE {where}").bindparams(*expand),
                       p).scalar() or 0
    # Se filtra en una subconsulta: `user_agents` también tiene agent_class y agent_name.
    filas = db.execute(text(
        f"SELECT {_COLUMNAS} FROM (SELECT * FROM access_log WHERE {where} "
        "ORDER BY ts DESC OFFSET :off LIMIT :lim) a "
        "LEFT JOIN user_agents u ON u.id = a.ua_id ORDER BY a.ts DESC"
    ).bindparams(*expand), {**p, "off": max(0, offset), "lim": limit}).all()
    facetas = {}
    for col, nombre in (("agent_class", "clase"), ("resource_type", "recurso"),
                        ("(status / 100)::text || 'xx'", "status"), ("country", "pais"),
                        ("verification", "verificacion")):
        filas_f = db.execute(text(
            f"SELECT {col}, count(*) FROM access_log WHERE {where} GROUP BY 1 ORDER BY 2 DESC "
            "LIMIT 20").bindparams(*expand), p).all()
        facetas[nombre] = [{"valor": v, "n": int(n)} for v, n in filas_f]
    return {"total": int(total), "offset": offset, "limit": limit,
            "filas": [_fila(r) for r in filas], "facetas": facetas,
            "detalle_desde": _detalle_desde(db)}


def peticiones_csv(db: Session, f: Filtros) -> str:
    where, p, expand = _where(f)
    filas = db.execute(text(
        f"SELECT {_COLUMNAS} FROM (SELECT * FROM access_log WHERE {where} "
        f"ORDER BY ts DESC LIMIT {MAX_CSV}) a "
        "LEFT JOIN user_agents u ON u.id = a.ua_id ORDER BY a.ts DESC"
    ).bindparams(*expand), p).all()
    buf = io.StringIO()
    w = csv.writer(buf)
    cabecera = list(_fila(filas[0]).keys()) if filas else ["ts"]
    w.writerow(cabecera)
    for r in filas:
        w.writerow([_fila(r)[k] for k in cabecera])
    return buf.getvalue()


def _detalle_desde(db: Session) -> str | None:
    v = db.execute(text("SELECT min(ts) FROM access_log")).scalar()
    return v.isoformat() if v else None


# --------------------------------------------------------------------------- páginas
_GRUPOS = {
    "googlebot": "agent_name LIKE 'Googlebot%'",
    "bing": "agent_name = 'Bingbot'",
    "ia_entrenamiento": "agent_class = 'ia_entrenamiento'",
    "ia_busqueda": "agent_class = 'ia_busqueda'",
    "ia_usuario": "agent_class IN ('ia_usuario', 'agente')",
    "personas": "agent_class = 'persona_probable'",
}


def paginas(db: Session, desde: date | None = None, hasta: date | None = None,
            orden: str = "googlebot", limit: int = 300) -> dict:
    """Cada página con sus visitas por grupo, la última de Googlebot, su estado en el
    monitor (sitemap, status, noindex) y lo que dice Search Console en el mismo periodo.

    El periodo empieza como pronto el primer día con logs, para que GSC y el rastreo se
    comparen sobre las mismas fechas (GSC cuenta por día del Pacífico y los logs por
    día UTC: a escala de semanas da igual, a escala de un día no)."""
    d0, d1 = _rango(desde, hasta)
    primero = db.execute(text("SELECT min(day) FROM access_page_daily")).scalar()
    if primero and primero > d0:
        d0 = primero
    sumas = ", ".join(f"coalesce(sum(hits) FILTER (WHERE {c}), 0) AS {g}"
                      for g, c in _GRUPOS.items())
    ordenes = {**{g: f"{g} DESC" for g in _GRUPOS}, "clics": "clics DESC",
               "impresiones": "impresiones DESC",
               # Las menos enlazadas desde el cuerpo primero: candidatas a enlazado interno.
               "pocos_enlaces": "c.inlinks_main ASC NULLS LAST, c.inlinks ASC",
               "profundidad": "c.depth DESC NULLS LAST",
               "ga4": "coalesce(a4.ga4_sesiones, 0) DESC"}
    orden = ordenes.get(orden, "googlebot DESC")
    p = {"d0": d0, "d1": d1, "lim": max(1, min(limit, 2000))}
    base = f"""
        WITH v AS (
            SELECT path, max(page_type) AS page_type, {sumas},
                   max(last_ts) FILTER (WHERE agent_name LIKE 'Googlebot%') AS ultimo_googlebot,
                   coalesce(sum(hits_3xx + hits_4xx + hits_5xx)
                            FILTER (WHERE agent_name LIKE 'Googlebot%'), 0) AS googlebot_no_200
            FROM access_page_daily WHERE day BETWEEN :d0 AND :d1 GROUP BY path
        ),
        g AS (
            SELECT path, sum(clicks) AS clics, sum(impressions) AS impresiones,
                   CASE WHEN sum(impressions) > 0
                        THEN sum(position * impressions) / sum(impressions) END AS posicion
            FROM gsc_page_daily WHERE day BETWEEN :d0 AND :d1 GROUP BY path
        ),
        a4 AS (
            SELECT path, sum(sessions) AS ga4_sesiones,
                   sum(sessions) FILTER (WHERE asistente IS NOT NULL) AS ga4_desde_ia,
                   sum(sessions) FILTER (WHERE medium = 'organic') AS ga4_organico
            FROM ga4_page_daily WHERE day BETWEEN :d0 AND :d1 GROUP BY path
        ),
        rutas AS (
            SELECT path FROM v
            UNION SELECT path FROM page_snapshots WHERE in_sitemap AND status = 200
            UNION SELECT path FROM g
            UNION SELECT path FROM crawl_pages WHERE status = 200 AND inlinks > 0
            UNION SELECT path FROM a4 WHERE path LIKE '/%'
        )"""
    filas = db.execute(text(base + f"""
        SELECT r.path, v.page_type,
               {", ".join(f"coalesce(v.{g}, 0) AS {g}" for g in _GRUPOS)},
               v.ultimo_googlebot, coalesce(v.googlebot_no_200, 0),
               s.in_sitemap, s.status, s.campos->>'robots', s.campos->>'x_robots',
               coalesce(g.clics, 0) AS clics, coalesce(g.impresiones, 0) AS impresiones, g.posicion,
               c.depth, c.inlinks, c.inlinks_main, c.status,
               coalesce(a4.ga4_sesiones, 0), coalesce(a4.ga4_desde_ia, 0),
               coalesce(a4.ga4_organico, 0)
        FROM rutas r
        LEFT JOIN v ON v.path = r.path
        LEFT JOIN page_snapshots s ON s.path = r.path
        LEFT JOIN g ON g.path = r.path
        LEFT JOIN crawl_pages c ON c.path = r.path
        LEFT JOIN a4 ON a4.path = r.path
        ORDER BY {orden}, r.path
        LIMIT :lim"""), p).all()
    out = []
    n = len(_GRUPOS)
    for r in filas:
        vals = list(r)
        grupos = dict(zip(_GRUPOS, (int(x) for x in vals[2:2 + n]), strict=True))
        resto = vals[2 + n:]
        robots = " ".join(x or "" for x in resto[4:6]).lower()
        out.append({"path": vals[0], "pagina": vals[1], **grupos,
                    "ultimo_googlebot": resto[0].isoformat() if resto[0] else None,
                    "googlebot_no_200": int(resto[1]),
                    "en_sitemap": resto[2], "status_monitor": resto[3],
                    "noindex": "noindex" in robots,
                    "clics": int(resto[6]), "impresiones": int(resto[7]),
                    "posicion": round(float(resto[8]), 1) if resto[8] is not None else None,
                    "profundidad": resto[9], "enlaces": resto[10], "enlaces_cuerpo": resto[11],
                    "status_rastreo": resto[12], "ga4_sesiones": int(resto[13]),
                    "ga4_desde_ia": int(resto[14]), "ga4_organico": int(resto[15])})
    # Las cifras de cabecera se cuentan sobre TODAS las páginas, no sobre las filas que
    # caben en la tabla (con LIMIT cambiaban según el orden elegido).
    m = db.execute(text(base + """
        SELECT
          (SELECT count(*) FROM page_snapshots s WHERE s.in_sitemap AND s.status = 200
             AND NOT EXISTS (SELECT 1 FROM v WHERE v.path = s.path AND v.googlebot > 0)),
          (SELECT count(*) FROM page_snapshots s WHERE s.in_sitemap AND s.status = 200
             AND EXISTS (SELECT 1 FROM v WHERE v.path = s.path AND v.googlebot > 0)),
          (SELECT count(*) FROM page_snapshots WHERE in_sitemap AND status = 200),
          (SELECT count(*) FROM v WHERE googlebot_no_200 > 0),
          (SELECT count(*) FROM v WHERE googlebot > 0
             AND NOT EXISTS (SELECT 1 FROM page_snapshots s WHERE s.path = v.path AND s.in_sitemap)),
          (SELECT count(*) FROM v WHERE ia_usuario > 0),
          (SELECT count(*) FROM v WHERE googlebot > 0 AND page_type IS NOT NULL
             AND NOT EXISTS (SELECT 1 FROM g WHERE g.path = v.path AND g.impresiones > 0)),
          (SELECT count(*) FROM g WHERE impresiones > 0
             AND NOT EXISTS (SELECT 1 FROM v WHERE v.path = g.path AND v.googlebot > 0)),
          (SELECT max(day) FROM gsc_page_daily),
          (SELECT count(*) FROM v WHERE googlebot_no_200 > 0 AND EXISTS
             (SELECT 1 FROM crawl_pages c WHERE c.path = v.path AND c.inlinks > 0
                AND c.status <> 200))"""), p).one()
    rastreo = rastreo_resumen(db)
    # Proporción GA4 / GSC en el periodo: cuánto de lo que Google manda llega a GA4
    # (consentimiento de cookies). Solo sobre los días que tienen las dos fuentes.
    g4 = db.execute(text("""
        WITH dias AS (SELECT day FROM gsc_page_daily WHERE day BETWEEN :d0 AND :d1
                      INTERSECT SELECT day FROM ga4_page_daily)
        SELECT (SELECT sum(clicks) FROM gsc_page_daily WHERE day IN (SELECT day FROM dias)),
               (SELECT sum(sessions) FROM ga4_page_daily WHERE day IN (SELECT day FROM dias)
                  AND medium = 'organic' AND source = 'google'),
               (SELECT max(day) FROM ga4_page_daily)"""), p).one()
    return {"desde": d0.isoformat(), "hasta": d1.isoformat(), "filas": out,
            "sitemap_sin_googlebot": int(m[0]), "sitemap_con_googlebot": int(m[1]),
            "sitemap_total": int(m[2]), "googlebot_no_200": int(m[3]),
            "googlebot_fuera_sitemap": int(m[4]), "paginas_desde_asistentes": int(m[5]),
            "rastreadas_sin_impresiones": int(m[6]), "impresiones_sin_rastreo": int(m[7]),
            "gsc_hasta": m[8].isoformat() if m[8] else None,
            # De las que dan 3xx/4xx a Googlebot, cuántas enlaza todavía la web hacia una
            # redirección o un error (según el rastreo, que va sin parámetros: por eso se
            # exige que el rastreo también vea el no-200; `/discografia?artist=robe`
            # redirige y `/discografia` no). El resto son URLs viejas que Google recuerda.
            "googlebot_no_200_enlazadas": int(m[9]) if rastreo["fecha"] else None,
            "rastreo": rastreo,
            "gsc_clics_comparables": int(g4[0] or 0), "ga4_google_organico": int(g4[1] or 0),
            "ga4_hasta": g4[2].isoformat() if g4[2] else None}


def rastreo_resumen(db: Session) -> dict:
    """Lo accionable del último rastreo propio (`scripts/accesos/rastrear.py`)."""
    m = db.execute(text("""
        SELECT max(crawled_at), count(*) FILTER (WHERE status = 200),
               count(*) FILTER (WHERE in_sitemap AND inlinks = 0 AND path <> '/'),
               count(*) FILTER (WHERE in_sitemap AND inlinks > 0 AND inlinks_main = 0
                                AND path <> '/'),
               count(*) FILTER (WHERE depth > 3),
               count(*) FILTER (WHERE status = 200 AND NOT in_sitemap AND NOT noindex),
               max(depth)
        FROM crawl_pages""")).one()
    if not m[0]:
        return {"fecha": None}
    malos = db.execute(text("""
        SELECT path, status, redirect_to, inlinks, ejemplo_origen FROM crawl_pages
        WHERE inlinks > 0 AND status <> 200 ORDER BY inlinks DESC, path LIMIT 100""")).all()
    huerfanas = db.execute(text("""
        SELECT path, status FROM crawl_pages
        WHERE in_sitemap AND inlinks = 0 AND path <> '/' ORDER BY path LIMIT 100""")).all()
    fuera = db.execute(text("""
        SELECT path, inlinks, ejemplo_origen FROM crawl_pages
        WHERE status = 200 AND NOT in_sitemap AND NOT noindex
        ORDER BY inlinks DESC, path LIMIT 100""")).all()
    return {
        "fecha": m[0].isoformat(), "paginas_200": int(m[1]), "huerfanas": int(m[2]),
        "solo_menu": int(m[3]), "profundas": int(m[4]), "fuera_sitemap": int(m[5]),
        "profundidad_maxima": m[6],
        "enlaces_no_200": [{"path": a, "status": s, "redirige_a": r, "enlaces": int(n),
                            "ejemplo_origen": o} for a, s, r, n, o in malos],
        "lista_huerfanas": [{"path": a, "status": s} for a, s in huerfanas],
        "lista_fuera_sitemap": [{"path": a, "enlaces": int(n), "ejemplo_origen": o}
                                for a, n, o in fuera],
    }


# --------------------------------------------------------------------------- anomalías
def anomalias(db: Session, dias: int = 7) -> dict:
    p = {"t0": datetime.now(UTC) - timedelta(days=dias)}
    utiles = "agent_class IN ('persona_probable','buscador','ia_busqueda','ia_usuario','agente','ia_entrenamiento')"
    e404 = db.execute(text(f"""
        SELECT path, count(*), count(DISTINCT agent_name), string_agg(DISTINCT agent_class, ', ')
        FROM access_log WHERE ts >= :t0 AND status = 404 AND {utiles}
        GROUP BY path ORDER BY 2 DESC LIMIT 30"""), p).all()
    e5xx = db.execute(text("""
        SELECT path, status, count(*), max(ts) FROM access_log
        WHERE ts >= :t0 AND status >= 500 AND agent_class <> 'propio'
        GROUP BY path, status ORDER BY 3 DESC LIMIT 30"""), p).all()
    suplantados = db.execute(text("""
        SELECT agent_name, ip, country, count(*), max(ts) FROM access_log
        WHERE ts >= :t0 AND verification = 'no_coincide'
        GROUP BY agent_name, ip, country ORDER BY 4 DESC LIMIT 30"""), p).all()
    lentas = db.execute(text("""
        SELECT page_type,
               CASE WHEN agent_name LIKE 'Googlebot%' THEN 'Googlebot'
                    WHEN agent_class = 'persona_probable' THEN 'personas' ELSE 'otros bots' END,
               count(*), percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_ms),
               percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms)
        FROM access_log WHERE ts >= :t0 AND resource_type = 'pagina' AND page_type IS NOT NULL
          AND agent_class IN ('persona_probable','buscador','ia_busqueda','ia_usuario','agente')
        GROUP BY 1, 2 HAVING count(*) >= 10 ORDER BY 5 DESC"""), p).all()
    escaneres = db.execute(text("""
        SELECT count(*), count(DISTINCT ip) FROM access_log
        WHERE ts >= :t0 AND agent_class IN ('escaner', 'navegador_sospechoso')"""), p).first()
    return {
        "dias": dias,
        "errores_404": [{"path": a, "n": int(n), "agentes": int(g), "clases": c}
                        for a, n, g, c in e404],
        "errores_5xx": [{"path": a, "status": s, "n": int(n), "ultimo": t.isoformat()}
                        for a, s, n, t in e5xx],
        "suplantados": [{"agente": a, "ip": ip, "pais": pa, "n": int(n), "ultimo": t.isoformat()}
                        for a, ip, pa, n, t in suplantados],
        "lentas": [{"pagina": pg, "quien": q, "n": int(n), "p50": round(p50 or 0),
                    "p95": round(p95 or 0)} for pg, q, n, p50, p95 in lentas],
        "escaneres": {"peticiones": int(escaneres[0] or 0), "ips": int(escaneres[1] or 0)},
    }
