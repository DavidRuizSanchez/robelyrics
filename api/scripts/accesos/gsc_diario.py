"""Search Console por página y día → `gsc_page_daily` (02-12-2026).

Dos pasos, porque el token de GSC vive solo en la Mac (como en merge_watch):

  descargar  (MAC)   clics, impresiones y posición por página y día de los últimos N
                     días, a un JSON.
  cargar     (PROD)  ese JSON a la tabla (upsert por día y página).

Lo lanza `infra/local/archivar_logs.sh` cada día. Una respuesta vacía de GSC es un
fallo (token caducado, cuota), nunca «cero clics»: no se escribe nada y sale con 1.

Uso:
  python -m scripts.accesos.gsc_diario descargar --dias 10 --out gsc_page_daily.json
  python -m scripts.accesos.gsc_diario cargar --fichero /app/data/accesos/gsc_page_daily.json
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                    stream=sys.stderr)
logger = logging.getLogger(__name__)
LAG = 3          # GSC no tiene los últimos ~3 días cerrados
PAGINA = 25000


def cmd_descargar(args) -> int:
    from app.services import gsc_client

    fin = datetime.now(UTC).date() - timedelta(days=LAG)
    ini = fin - timedelta(days=args.dias - 1)
    filas, inicio = [], 0
    while True:
        lote = gsc_client.search_analytics({
            "startDate": ini.isoformat(), "endDate": fin.isoformat(),
            "dimensions": ["date", "page"], "rowLimit": PAGINA, "startRow": inicio,
            "dataState": "final",
        })
        filas += lote
        if len(lote) < PAGINA:
            break
        inicio += PAGINA
    if not filas:
        logger.error("GSC no devolvió nada (%s..%s): ¿token caducado? No se escribe.", ini, fin)
        return 1
    datos = {
        "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "desde": ini.isoformat(), "hasta": fin.isoformat(),
        "filas": [{"day": r["keys"][0], "path": urlsplit(r["keys"][1]).path or "/",
                   "clicks": int(r.get("clicks", 0)), "impressions": int(r.get("impressions", 0)),
                   "position": round(float(r.get("position", 0)), 2)} for r in filas],
    }
    Path(args.out).write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
    logger.info("GSC %s..%s: %d filas → %s", ini, fin, len(filas), args.out)
    return 0


def cmd_cargar(args) -> int:
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    from app.db.models import GscPageDaily
    from app.db.session import SessionLocal

    datos = json.loads(Path(args.fichero).read_text(encoding="utf-8"))
    # Una misma ruta puede venir dos veces (con y sin www, http/https): se suman.
    agregado: dict[tuple[str, str], dict] = {}
    for f in datos.get("filas", []):
        k = (f["day"], f["path"][:1000])
        a = agregado.setdefault(k, {"day": f["day"], "path": k[1], "clicks": 0,
                                    "impressions": 0, "_pos": 0.0})
        a["clicks"] += f["clicks"]
        a["impressions"] += f["impressions"]
        a["_pos"] += f["position"] * f["impressions"]
    valores = [{"day": a["day"], "path": a["path"], "clicks": a["clicks"],
                "impressions": a["impressions"],
                "position": round(a["_pos"] / a["impressions"], 2) if a["impressions"] else 0}
               for a in agregado.values()]
    if not valores:
        logger.error("fichero sin filas: no se toca nada")
        return 1
    with SessionLocal() as db:
        for i in range(0, len(valores), 2000):
            stmt = pg_insert(GscPageDaily).values(valores[i:i + 2000])
            stmt = stmt.on_conflict_do_update(
                constraint="uq_gsc_page_daily",
                set_={c: getattr(stmt.excluded, c) for c in ("clicks", "impressions", "position")})
            db.execute(stmt)
        db.commit()
    logger.info("cargadas %d filas (%s..%s)", len(valores), datos.get("desde"), datos.get("hasta"))
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("descargar")
    d.add_argument("--dias", type=int, default=10)
    d.add_argument("--out", required=True)
    c = sub.add_parser("cargar")
    c.add_argument("--fichero", required=True)
    args = ap.parse_args()
    sys.exit({"descargar": cmd_descargar, "cargar": cmd_cargar}[args.cmd](args))


if __name__ == "__main__":
    main()
