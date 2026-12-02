"""GA4 por página de entrada, día y fuente → `ga4_page_daily` (02-12-2026).

Dos pasos, como `gsc_diario`, porque el token vive solo en la Mac (es el mismo de GSC,
`~/.config/entreinteriores/gsc-token.json`, que ya trae `analytics.readonly`):

  descargar  (MAC)   sesiones por día × página de entrada × fuente/medio, a un JSON.
  cargar     (PROD)  ese JSON a la tabla (upsert), con el asistente de cada fuente.

GA4 solo cuenta a quien acepta las cookies, así que frente a los logs es una
proporción, no una conciliación. Su día es el de la zona horaria de la propiedad, no el
UTC de los logs. Una respuesta vacía es un fallo (token caducado, cuota): no se escribe
nada y sale con 1.

Uso:
  python -m scripts.accesos.ga4_diario descargar --dias 10 --out ga4_page_daily.json
  python -m scripts.accesos.ga4_diario cargar --fichero /app/data/accesos/ga4_page_daily.json
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                    stream=sys.stderr)
logger = logging.getLogger(__name__)
LAG = 1          # el día de ayer en GA4 aún se está procesando
PAGINA = 100000


def ruta(landing: str) -> str:
    """La página de entrada como la guardan los logs: sin query y sin barra final. Una
    vacía no es la portada (GA4 la manda así a veces, medido el 01-12-2026): va a
    `(not set)`, como lo que GA4 no conoce."""
    if not (landing or "").strip():
        return "(not set)"
    p = landing.split("?", 1)[0].split("#", 1)[0] or "/"
    return p if p == "/" else p.rstrip("/") or "/"


def cmd_descargar(args) -> int:
    from app.services import ga4_client

    fin = datetime.now(UTC).date() - timedelta(days=LAG)
    ini = fin - timedelta(days=args.dias - 1)
    prop = ga4_client.property_id()
    filas, offset = [], 0
    while True:
        lote = ga4_client.run_report({
            "dateRanges": [{"startDate": ini.isoformat(), "endDate": fin.isoformat()}],
            "dimensions": [{"name": "date"}, {"name": "landingPage"},
                           {"name": "sessionSource"}, {"name": "sessionMedium"}],
            "metrics": [{"name": "sessions"}, {"name": "engagedSessions"}],
            "limit": PAGINA, "offset": offset,
        }, prop)
        filas += lote
        if len(lote) < PAGINA:
            break
        offset += PAGINA
    if not filas:
        logger.error("GA4 no devolvió nada (%s..%s): ¿token caducado? No se escribe.", ini, fin)
        return 1
    datos = {
        "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "propiedad": prop, "desde": ini.isoformat(), "hasta": fin.isoformat(),
        "filas": [{"day": f"{r['date'][:4]}-{r['date'][4:6]}-{r['date'][6:]}",
                   "path": ruta(r["landingPage"]), "source": r["sessionSource"],
                   "medium": r["sessionMedium"], "sessions": int(r["sessions"]),
                   "engaged_sessions": int(r["engagedSessions"])} for r in filas],
    }
    Path(args.out).write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
    logger.info("GA4 %s..%s: %d filas, %d sesiones → %s", ini, fin, len(filas),
                sum(f["sessions"] for f in datos["filas"]), args.out)
    return 0


def agregar(filas: list[dict]) -> list[dict]:
    """Suma las filas que caen en la misma clave tras normalizar la ruta (`/x` y `/x/`)
    y pone el asistente de cada fuente con el mismo criterio que los logs."""
    from app.services.accesos.recursos import referencia_ia

    agregado: dict[tuple, dict] = {}
    for f in filas:
        k = (f["day"], f["path"][:1000], f["source"][:255], f["medium"][:64])
        a = agregado.setdefault(k, {"day": k[0], "path": k[1], "source": k[2], "medium": k[3],
                                    "asistente": referencia_ia(k[2], "", ""),
                                    "sessions": 0, "engaged_sessions": 0})
        a["sessions"] += f["sessions"]
        a["engaged_sessions"] += f["engaged_sessions"]
    return list(agregado.values())


def cmd_cargar(args) -> int:
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    from app.db.models import Ga4PageDaily
    from app.db.session import SessionLocal

    datos = json.loads(Path(args.fichero).read_text(encoding="utf-8"))
    valores = agregar(datos.get("filas", []))
    if not valores:
        logger.error("fichero sin filas: no se toca nada")
        return 1
    with SessionLocal() as db:
        for i in range(0, len(valores), 2000):
            stmt = pg_insert(Ga4PageDaily).values(valores[i:i + 2000])
            stmt = stmt.on_conflict_do_update(
                constraint="uq_ga4_page_daily",
                set_={c: getattr(stmt.excluded, c)
                      for c in ("asistente", "sessions", "engaged_sessions")})
            db.execute(stmt)
        db.commit()
    logger.info("cargadas %d filas, %d sesiones (%s..%s)", len(valores),
                sum(v["sessions"] for v in valores), datos.get("desde"), datos.get("hasta"))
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
