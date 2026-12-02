"""Ingesta de los logs de acceso de Caddy en `access_log` (02-12-2026).

El fichero vive en el contenedor `caddy` (root, modo 600) y el api no lo monta, así
que el cron del host se lo pasa por la entrada estándar:

  docker exec caddy cat /data/access-entreinteriores.log \\
    | docker compose exec -T api python -m scripts.accesos.ingest --stdin

Por defecto solo mira lo posterior a lo último que ya entró (menos 10 min). Con
`--todo` lo mira todo, para cargar ficheros antiguos (backfill): repetir no duplica.
Admite ficheros `.gz` con `--fichero`.
"""
from __future__ import annotations

import argparse
import gzip
import io
import logging
import sys

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def _lineas(args):
    if args.stdin:
        yield from io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace")
    for ruta in args.fichero or []:
        abrir = gzip.open if ruta.endswith(".gz") else open
        with abrir(ruta, "rt", encoding="utf-8", errors="replace") as fh:
            yield from fh


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stdin", action="store_true")
    ap.add_argument("--fichero", action="append", help="ruta (.log o .log.gz); repetible")
    ap.add_argument("--todo", action="store_true", help="sin corte por la última fecha")
    ap.add_argument("--sin-dns", action="store_true", help="sin DNS inverso (más rápido)")
    ap.add_argument("--reclasificar", action="store_true",
                    help="rehace la clase y la verificación de lo ya cargado (tras cambiar "
                         "data/agentes.yaml); implica --todo")
    args = ap.parse_args()
    if not args.stdin and not args.fichero:
        ap.error("--stdin o --fichero")

    from app.db.session import SessionLocal
    from app.services.accesos import ingesta
    from app.services.accesos.verificacion import DnsInverso

    class _SinDns(DnsInverso):
        def nombre_confirmado(self, ip):  # noqa: D401
            return None

    with SessionLocal() as db:
        desde = None if (args.todo or args.reclasificar) else ingesta.ultimo_ts(db)
        fuente = "stdin" if args.stdin else ",".join(args.fichero)[:255]
        res = ingesta.ingerir(db, _lineas(args), fuente=fuente, desde=desde,
                              dns=_SinDns() if args.sin_dns else None,
                              reclasificar=args.reclasificar)
    nuevas = "nuevas o reclasificadas" if args.reclasificar else "nuevas"
    print(f"leídas {res.leidas} · {nuevas} {res.insertadas} · repetidas {res.repetidas} · "
          f"antiguas {res.antiguas} · inválidas {res.invalidas}")
    if res.por_clase:
        print("nuevas por clase:", dict(sorted(res.por_clase.items(), key=lambda x: -x[1])))


if __name__ == "__main__":
    main()
