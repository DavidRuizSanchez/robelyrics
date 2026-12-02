"""Líneas del log de Caddy → `access_log`, idempotente.

Se puede leer el mismo fichero las veces que haga falta: cada línea entra una vez
(`line_hash` único + `ON CONFLICT DO NOTHING`). El cron horario vuelve a leer el
fichero vivo entero, y por eso hay un `desde`: lo anterior a lo último que ya entró
(menos un margen) ni se clasifica.

Lo de más de 30 días no entra nunca: la política de privacidad no deja guardar más
tiempo una IP, y para el pasado ya están los resúmenes.
"""
from __future__ import annotations

import hashlib
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.services.accesos.clasificador import clasificar
from app.services.accesos.parseo import Peticion, parsear
from app.services.accesos.recursos import (
    ARTISTAS_POR_DEFECTO,
    referencia_ia,
    tipo_pagina,
    tipo_recurso,
)
from app.services.accesos.verificacion import DnsInverso, Rangos, verificar

logger = logging.getLogger(__name__)

DIAS_DETALLE = 30
MARGEN = timedelta(minutes=10)
LOTE = 2000


@dataclass
class Resultado:
    leidas: int = 0
    insertadas: int = 0
    repetidas: int = 0
    antiguas: int = 0
    invalidas: int = 0
    por_clase: dict[str, int] = field(default_factory=dict)


def fila(p: Peticion, rangos: Rangos, artistas: frozenset[str] = ARTISTAS_POR_DEFECTO,
         dns: DnsInverso | None = None) -> dict:
    """La fila de `access_log` de una petición, sin `ua_id` (lo pone la ingesta)."""
    c = clasificar(p)
    recurso = tipo_recurso(p.path, p.rsc)
    return {
        "ts": p.ts, "method": p.method, "path": p.path, "query": p.query,
        "status": p.status, "bytes": p.bytes, "duration_ms": p.duration_ms,
        "ip": p.ip, "country": p.country, "via_cloudflare": p.via_cloudflare,
        "referer": p.referer, "referer_host": p.referer_host,
        "ai_referral": referencia_ia(p.referer_host, p.query, p.ua) if not c.es_bot else None,
        "resource_type": recurso,
        "page_type": tipo_pagina(p.path, artistas) if recurso == "pagina" else None,
        "agent_class": c.clase, "agent_name": c.nombre[:64],
        "verification": verificar(c, p.ip, p.signature_agent, rangos, dns),
        "signature_agent": p.signature_agent, "next_cache": p.next_cache,
        "cf_ray": p.cf_ray, "line_hash": p.line_hash,
        "_ua": p.ua, "_operador": c.operador,
    }


def cargar_rangos(db: Session) -> Rangos:
    from app.db.models import BotIpRange

    return Rangos.desde(db.execute(select(BotIpRange.fuente, BotIpRange.cidr)).all())


def artistas(db: Session) -> frozenset[str]:
    try:
        slugs = {r[0] for r in db.execute(text("select slug from artists")).all()}
    except Exception:  # noqa: BLE001 — sin catálogo, las dos de siempre
        db.rollback()
        return ARTISTAS_POR_DEFECTO
    return frozenset(slugs) or ARTISTAS_POR_DEFECTO


def ultimo_ts(db: Session) -> datetime | None:
    from app.db.models import AccessLog

    return db.execute(select(func.max(AccessLog.ts))).scalar()


def _ua_ids(db: Session, filas: list[dict]) -> dict[str, int]:
    """Da de alta los user-agents nuevos y devuelve {hash: id}."""
    from app.db.models import UserAgent

    por_hash: dict[str, dict] = {}
    for f in filas:
        h = hashlib.sha1(f["_ua"].encode("utf-8", "replace")).hexdigest()
        f["_ua_hash"] = h
        v = por_hash.get(h)
        if not v:
            por_hash[h] = {"ua_hash": h, "ua": f["_ua"], "agent_class": f["agent_class"],
                           "agent_name": f["agent_name"], "operador": f["_operador"],
                           "first_seen": f["ts"], "last_seen": f["ts"]}
        else:
            v["first_seen"] = min(v["first_seen"], f["ts"])
            v["last_seen"] = max(v["last_seen"], f["ts"])
    if not por_hash:
        return {}
    stmt = pg_insert(UserAgent).values(list(por_hash.values()))
    stmt = stmt.on_conflict_do_update(
        index_elements=["ua_hash"],
        set_={
            "first_seen": func.least(UserAgent.first_seen, stmt.excluded.first_seen),
            "last_seen": func.greatest(UserAgent.last_seen, stmt.excluded.last_seen),
            # Si el registro de agentes mejora, la clase del diccionario se actualiza.
            "agent_class": stmt.excluded.agent_class,
            "agent_name": stmt.excluded.agent_name,
            "operador": stmt.excluded.operador,
        },
    )
    db.execute(stmt)
    filas_ids = db.execute(select(UserAgent.ua_hash, UserAgent.id)
                           .where(UserAgent.ua_hash.in_(list(por_hash)))).all()
    return dict(filas_ids)


def _volcar(db: Session, lote: list[dict], res: Resultado, reclasificar: bool = False) -> None:
    from app.db.models import AccessLog

    if not lote:
        return
    ids = _ua_ids(db, lote)
    valores = []
    vistos: set[str] = set()
    for f in lote:
        # Una línea repetida dentro del lote rompería el ON CONFLICT DO UPDATE.
        if f["line_hash"] in vistos:
            continue
        vistos.add(f["line_hash"])
        v = {k: val for k, val in f.items() if not k.startswith("_")}
        v["ua_id"] = ids.get(f["_ua_hash"])
        valores.append(v)
    stmt = pg_insert(AccessLog).values(valores)
    if reclasificar:
        # La clasificación se congela al entrar: si el registro de agentes cambia, esto
        # rehace las columnas derivadas de lo que ya estaba (el resto no se toca).
        stmt = stmt.on_conflict_do_update(index_elements=["line_hash"], set_={
            c: getattr(stmt.excluded, c) for c in (
                "agent_class", "agent_name", "verification", "resource_type", "page_type",
                "ai_referral", "ua_id")})
    else:
        stmt = stmt.on_conflict_do_nothing(index_elements=["line_hash"])
    stmt = stmt.returning(AccessLog.agent_class)
    insertadas = db.execute(stmt).scalars().all()
    db.commit()
    res.insertadas += len(insertadas)
    res.repetidas += len(lote) - len(insertadas)
    for clase in insertadas:
        res.por_clase[clase] = res.por_clase.get(clase, 0) + 1


def ingerir(db: Session, lineas: Iterable[str], *, fuente: str = "",
            desde: datetime | None = None, ahora: datetime | None = None,
            dns: DnsInverso | None = None, reclasificar: bool = False) -> Resultado:
    """Mete las líneas en `access_log`. `desde`: lo anterior no se mira (None = todo)."""
    from app.db.models import LogIngestRun

    ahora = ahora or datetime.now(UTC)
    limite = ahora - timedelta(days=DIAS_DETALLE)
    corte = max(limite, desde - MARGEN) if desde else limite
    rangos = cargar_rangos(db)
    arts = artistas(db)
    dns = dns if dns is not None else DnsInverso()
    run = LogIngestRun(fuente=fuente[:255])
    db.add(run)
    db.commit()

    res = Resultado()
    lote: list[dict] = []
    for linea in lineas:
        res.leidas += 1
        p = parsear(linea)
        if p is None:
            res.invalidas += 1
            continue
        if p.ts < corte:
            res.antiguas += 1
            continue
        lote.append(fila(p, rangos, arts, dns))
        if len(lote) >= LOTE:
            _volcar(db, lote, res, reclasificar)
            lote = []
    _volcar(db, lote, res, reclasificar)

    run.finished_at = datetime.now(UTC)
    run.leidas, run.insertadas, run.repetidas = res.leidas, res.insertadas, res.repetidas
    run.antiguas, run.invalidas = res.antiguas, res.invalidas
    db.commit()
    logger.info("[accesos] %s: %d leídas, %d nuevas, %d repetidas, %d antiguas, %d inválidas",
                fuente or "stdin", res.leidas, res.insertadas, res.repetidas, res.antiguas,
                res.invalidas)
    return res
