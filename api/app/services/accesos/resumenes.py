"""Resúmenes diarios (para siempre, sin IP), purga a 30 días y rangos de los bots.

El día es el día UTC: es como se guarda `ts`. Al cruzar con GSC, que cuenta por día
del Pacífico, hay que convertir (lo hace el panel).
"""
from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta

import httpx
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.accesos.clasificador import registro
from app.services.accesos.verificacion import extraer_prefijos

logger = logging.getLogger(__name__)

DIAS_DETALLE = 30
# Lo que va al resumen por página: lo que importa para posicionar y para la IA.
RECURSOS_DE_PAGINA = ("pagina", "robots", "sitemap", "llms")
CLASES_FUERA_DE_PAGINAS = ("propio", "escaner", "script", "navegador_sospechoso")

_SQL_DIARIO = """
INSERT INTO access_daily (day, agent_class, agent_name, verification, resource_type,
                          status_class, country, ai_referral, hits, bytes, ips, paths,
                          duration_ms_sum)
SELECT CAST(:dia AS date), agent_class, agent_name, coalesce(verification, ''), resource_type,
       (status / 100)::text || 'xx', coalesce(country, ''), coalesce(ai_referral, ''),
       count(*), coalesce(sum(bytes), 0), count(DISTINCT ip), count(DISTINCT path),
       coalesce(sum(duration_ms), 0)
FROM access_log
WHERE ts >= :ini AND ts < :fin
GROUP BY agent_class, agent_name, coalesce(verification, ''), resource_type,
         (status / 100)::text || 'xx', coalesce(country, ''), coalesce(ai_referral, '')
"""

_SQL_PAGINAS = """
INSERT INTO access_page_daily (day, path, page_type, agent_class, agent_name, hits, hits_2xx,
                               hits_3xx, hits_4xx, hits_5xx, verificados, last_ts)
SELECT CAST(:dia AS date), path, max(page_type), agent_class,
       CASE WHEN agent_class = 'persona_probable' THEN 'personas' ELSE agent_name END,
       count(*),
       count(*) FILTER (WHERE status BETWEEN 200 AND 299),
       count(*) FILTER (WHERE status BETWEEN 300 AND 399),
       count(*) FILTER (WHERE status BETWEEN 400 AND 499),
       count(*) FILTER (WHERE status >= 500),
       count(*) FILTER (WHERE verification = 'verificado'),
       max(ts)
FROM access_log
WHERE ts >= :ini AND ts < :fin
  AND resource_type IN :recursos
  AND agent_class NOT IN :fuera
GROUP BY path, agent_class,
         CASE WHEN agent_class = 'persona_probable' THEN 'personas' ELSE agent_name END
"""


def _limites(dia: date) -> tuple[datetime, datetime]:
    ini = datetime(dia.year, dia.month, dia.day, tzinfo=UTC)
    return ini, ini + timedelta(days=1)


def recalcular_dia(db: Session, dia: date) -> int:
    """Rehace los dos resúmenes de un día desde `access_log`. Idempotente."""
    from sqlalchemy import bindparam

    ini, fin = _limites(dia)
    hay = db.execute(text("SELECT count(*) FROM access_log WHERE ts >= :ini AND ts < :fin"),
                     {"ini": ini, "fin": fin}).scalar() or 0
    if not hay:
        return 0   # sin detalle (ya purgado o sin datos): no se borra lo resumido
    db.execute(text("DELETE FROM access_daily WHERE day = :dia"), {"dia": dia})
    db.execute(text("DELETE FROM access_page_daily WHERE day = :dia"), {"dia": dia})
    params = {"dia": dia, "ini": ini, "fin": fin}
    db.execute(text(_SQL_DIARIO), params)
    db.execute(
        text(_SQL_PAGINAS).bindparams(bindparam("recursos", expanding=True),
                                      bindparam("fuera", expanding=True)),
        {**params, "recursos": list(RECURSOS_DE_PAGINA), "fuera": list(CLASES_FUERA_DE_PAGINAS)},
    )
    db.commit()
    return int(hay)


def dias_con_detalle(db: Session) -> list[date]:
    filas = db.execute(text(
        "SELECT DISTINCT CAST(ts AT TIME ZONE 'UTC' AS date) FROM access_log ORDER BY 1")).all()
    return [f[0] for f in filas]


def purgar(db: Session, ahora: datetime | None = None) -> int:
    """Borra el detalle de más de 30 días, y con él las IPs. Antes se asegura de que
    los días que se van tienen su resumen."""
    ahora = ahora or datetime.now(UTC)
    limite = ahora - timedelta(days=DIAS_DETALLE)
    for dia in dias_con_detalle(db):
        if _limites(dia)[1] <= limite:
            resumido = db.execute(text("SELECT 1 FROM access_daily WHERE day = :d LIMIT 1"),
                                  {"d": dia}).first()
            if not resumido:
                recalcular_dia(db, dia)
    n = db.execute(text("DELETE FROM access_log WHERE ts < :lim"), {"lim": limite}).rowcount
    db.execute(text("DELETE FROM user_agents u WHERE last_seen < :lim AND NOT EXISTS "
                    "(SELECT 1 FROM access_log a WHERE a.ua_id = u.id)"), {"lim": limite})
    db.commit()
    return int(n or 0)


def descargar_rangos(db: Session, cliente: httpx.Client | None = None) -> dict[str, int]:
    """Baja los rangos de cada fuente de `data/agentes.yaml` y los sustituye.

    Si una fuente falla o viene vacía, se conserva lo que había: mejor un rango de
    ayer que dejar a Googlebot sin verificar (o marcarlo «no_coincide»)."""
    from app.db.models import BotIpRange

    cliente = cliente or httpx.Client(timeout=30, follow_redirects=True,
                                      headers={"User-Agent": "EntreInteriores-Monitor/1.0"})
    out: dict[str, int] = {}
    ahora = datetime.now(UTC)
    for fuente, urls in (registro().get("fuentes_ip") or {}).items():
        prefijos: list[str] = []
        try:
            for url in urls:
                r = cliente.get(url)
                r.raise_for_status()
                prefijos += extraer_prefijos(r.text)
        except httpx.HTTPError as exc:
            logger.warning("[accesos] rangos de %s: %s (se conservan los anteriores)", fuente, exc)
            out[fuente] = -1
            continue
        if not prefijos:
            logger.warning("[accesos] rangos de %s: vacío (se conservan los anteriores)", fuente)
            out[fuente] = 0
            continue
        db.query(BotIpRange).filter(BotIpRange.fuente == fuente).delete()
        db.add_all(BotIpRange(fuente=fuente, cidr=c, fetched_at=ahora) for c in set(prefijos))
        db.commit()
        out[fuente] = len(set(prefijos))
    # Rangos comprobados a mano (whois), con su evidencia en data/agentes.yaml.
    for fuente, cidrs in (registro().get("rangos_manuales") or {}).items():
        db.query(BotIpRange).filter(BotIpRange.fuente == fuente).delete()
        db.add_all(BotIpRange(fuente=fuente, cidr=c, fetched_at=ahora) for c in cidrs)
        db.commit()
        out[fuente] = len(cidrs)
    return out


def tamano(db: Session) -> list[dict]:
    """Tamaño en disco y filas de cada tabla de logs (para vigilar el presupuesto)."""
    filas = db.execute(text("""
        SELECT c.relname, pg_total_relation_size(c.oid), coalesce(s.n_live_tup, 0)
        FROM pg_class c LEFT JOIN pg_stat_user_tables s ON s.relid = c.oid
        WHERE c.relkind = 'r' AND c.relname IN ('access_log', 'access_daily', 'access_page_daily', 'user_agents',
                          'bot_ip_ranges', 'log_ingest_runs', 'gsc_page_daily')
        ORDER BY 2 DESC""")).all()
    return [{"tabla": t, "bytes": int(b), "filas": int(n)} for t, b, n in filas]
