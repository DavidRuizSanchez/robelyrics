"""Mantenimiento diario de los logs de acceso (02-12-2026).

  --rangos      baja los rangos de IP publicados por cada operador de bots
  --resumenes   rehace los resúmenes de ayer y hoy (o de `--dias N` atrás)
  --purgar      borra el detalle de más de 30 días (con él, las IPs)

Sin opciones hace las tres, en ese orden. Va en el cron diario de prod.
"""
from __future__ import annotations

import argparse
import logging
from datetime import UTC, datetime, timedelta

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rangos", action="store_true")
    ap.add_argument("--resumenes", action="store_true")
    ap.add_argument("--purgar", action="store_true")
    ap.add_argument("--dias", type=int, default=1, help="días atrás a resumir (además de hoy)")
    ap.add_argument("--todo", action="store_true", help="resumir todos los días con detalle")
    args = ap.parse_args()
    todo = not (args.rangos or args.resumenes or args.purgar)

    from app.db.session import SessionLocal
    from app.services.accesos import resumenes

    with SessionLocal() as db:
        if todo or args.rangos:
            print("rangos:", resumenes.descargar_rangos(db))
        if todo or args.resumenes:
            hoy = datetime.now(UTC).date()
            dias = (resumenes.dias_con_detalle(db) if args.todo
                    else [hoy - timedelta(days=i) for i in range(args.dias, -1, -1)])
            for d in dias:
                print(f"resumen {d}: {resumenes.recalcular_dia(db, d)} peticiones")
        if todo or args.purgar:
            print("purgadas:", resumenes.purgar(db))
        for t in resumenes.tamano(db):
            print(f"  {t['tabla']:20} {t['bytes'] / 1e6:8.1f} MB  {t['filas']:>9} filas")


if __name__ == "__main__":
    main()
