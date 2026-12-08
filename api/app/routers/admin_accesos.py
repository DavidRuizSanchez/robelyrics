"""Panel de logs de acceso (`/biblioteca/admin/accesos`, 02-12-2026).

Quién visita la web (buscadores, IA, agentes, personas), con filtros por todo lo que
guarda el log. Las consultas viven en `app/services/accesos/consultas.py`.
"""
from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.db.models import User
from app.db.session import get_db
from app.services.accesos import consultas, series
from app.services.accesos.resumenes import tamano
from app.services.auth import get_current_admin

router = APIRouter(prefix="/admin/accesos", tags=["admin"])
Db = Annotated[Session, Depends(get_db)]
Admin = Annotated[User, Depends(get_current_admin)]


def _filtros(
    desde: date | None = None, hasta: date | None = None,
    clase: Annotated[str | None, Query(description="clases separadas por comas")] = None,
    agente: str | None = None, verificacion: str | None = None, status: str | None = None,
    recurso: str | None = None, pagina: str | None = None, pais: str | None = None,
    ip: str | None = None, path: str | None = None, referer: str | None = None,
    asistente: str | None = None, bytes_min: int | None = None, bytes_max: int | None = None,
    hora_desde: int | None = None, hora_hasta: int | None = None, propio: bool = False,
    ua: str | None = None,
) -> consultas.Filtros:
    return consultas.Filtros(
        desde=desde, hasta=hasta,
        clases=[c.strip() for c in (clase or "").split(",") if c.strip()],
        agente=agente, verificacion=verificacion, status=status, recurso=recurso,
        pagina=pagina, pais=pais, ip=ip, path=path, referer=referer, asistente=asistente,
        bytes_min=bytes_min, bytes_max=bytes_max, hora_desde=hora_desde,
        hora_hasta=hora_hasta, incluir_propio=propio, ua=ua,
    )


Filtros = Annotated[consultas.Filtros, Depends(_filtros)]


@router.get("/resumen")
def resumen(desde: date | None = None, hasta: date | None = None, *, db: Db,
            _admin: Admin) -> dict:
    return consultas.resumen(db, desde, hasta)


@router.get("/peticiones")
def peticiones(f: Filtros, offset: int = 0, limit: int = 100, *, db: Db, _admin: Admin) -> dict:
    return consultas.peticiones(db, f, offset, limit)


@router.get("/peticiones.csv", response_class=PlainTextResponse)
def peticiones_csv(f: Filtros, *, db: Db, _admin: Admin) -> PlainTextResponse:
    return PlainTextResponse(
        consultas.peticiones_csv(db, f), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="peticiones.csv"'},
    )


@router.get("/serie")
def serie(f: Filtros, por: str = "grupo", grano: str = "auto", top: int = series.TOP, *,
          db: Db, _admin: Admin) -> dict:
    """Peticiones por día u hora cortadas por `por`, con los filtros del explorador."""
    return series.serie(db, f, por, grano, max(1, min(top, 12)))


@router.get("/paginas")
def paginas(desde: date | None = None, hasta: date | None = None, orden: str = "googlebot",
            limit: int = 300, *, db: Db, _admin: Admin) -> dict:
    return consultas.paginas(db, desde, hasta, orden, limit)


@router.get("/anomalias")
def anomalias(dias: int = 7, *, db: Db, _admin: Admin) -> dict:
    return consultas.anomalias(db, max(1, min(dias, 30)))


@router.get("/tamano")
def tamano_bd(*, db: Db, _admin: Admin) -> dict:
    filas = tamano(db)
    total = sum(t["bytes"] for t in filas)
    return {"tablas": filas, "total_bytes": total, "presupuesto_anual_bytes": 500_000_000}
