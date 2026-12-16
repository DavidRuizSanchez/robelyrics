"""«Esta semana en nuestro Instagram»: guarda un borrador y se lo manda a David.

La sección la escribe Claude y la aprueba David (ver `app.services.ig_semana`). El
texto NO va en el repo, que es público: se pasa por un fichero o por stdin.

    # en seco: valida y enseña lo que se guardaría
    docker exec -i robelyrics-api python -m scripts.blog.ig_semana borrador \
        --titulo "Lo que ha pasado en nuestro Instagram" --fichero - < texto.md
    # de verdad: guarda y manda el correo con la vista previa y los botones
    … borrador --titulo "…" --fichero - --guardar < texto.md
    # qué hay
    docker exec robelyrics-api python -m scripts.blog.ig_semana listar

Un borrador nuevo DESCARTA los anteriores que aún podían salir (borradores y lo
aprobado en la ventana): si David pide un cambio, lo que se aprueba es el texto
nuevo, y la versión vieja no puede colarse en el boletín.
"""
from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select

from app.db.models import NewsletterIgSemana
from app.services import ig_semana


def _listar(db) -> None:
    filas = db.execute(select(NewsletterIgSemana)
                       .order_by(NewsletterIgSemana.id.desc()).limit(10)).scalars().all()
    if not filas:
        print("No hay ninguna.")
    for f in filas:
        cuando = f.aprobado_at.strftime("%d-%m %H:%M") if f.aprobado_at else "-"
        print(f"#{f.id} [{f.estado}] aprobada {cuando} · creada "
              f"{f.created_at:%d-%m %H:%M} · {f.titulo}")


def _borrador(db, titulo: str, cuerpo: str, guardar: bool) -> int:
    problemas = ig_semana.problemas(titulo, cuerpo)
    print(f"Título: {titulo}\n")
    print(ig_semana.texto_plano(cuerpo))
    print()
    if problemas:
        print("NO se puede guardar:")
        for p in problemas:
            print(f"  · {p}")
        return 1
    vivas = db.execute(select(NewsletterIgSemana).where(
        (NewsletterIgSemana.estado == "borrador")
        | ((NewsletterIgSemana.estado == "aprobado")
           & (NewsletterIgSemana.aprobado_at
              >= datetime.now(UTC) - timedelta(days=ig_semana.VENTANA_DIAS))))).scalars().all()
    for v in vivas:
        print(f"{'Descarta' if guardar else 'Descartaría'} #{v.id} [{v.estado}] «{v.titulo}»")
    if not guardar:
        print("EN SECO: no se ha guardado nada ni se ha mandado ningún correo (--guardar).")
        db.rollback()
        return 0

    from app.config import get_settings
    from app.services.email import _site_url, send_email

    destino = get_settings().admin_email
    if not destino:
        print("Falta ADMIN_EMAIL: no hay a quién mandar la vista previa. No se guarda.")
        return 1
    for v in vivas:
        v.estado = "descartado"
    fila = NewsletterIgSemana(titulo=titulo, cuerpo_md=cuerpo, estado="borrador")
    db.add(fila)
    db.flush()
    asunto, html, texto = ig_semana.correo_de_aprobacion(fila, _site_url())
    send_email(to=destino, subject=asunto, html=html, text=texto)
    db.commit()
    print(f"Guardado #{fila.id} como borrador y enviado a {destino} para aprobar.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="orden", required=True)
    b = sub.add_parser("borrador")
    b.add_argument("--titulo", required=True)
    b.add_argument("--fichero", required=True, help="fichero con el cuerpo, o - (stdin)")
    b.add_argument("--guardar", action="store_true", help="guarda y manda el correo")
    sub.add_parser("listar")
    args = ap.parse_args()

    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        if args.orden == "listar":
            _listar(db)
            return 0
        cuerpo = sys.stdin.read() if args.fichero == "-" else Path(args.fichero).read_text()
        return _borrador(db, args.titulo.strip(), cuerpo.strip(), args.guardar)
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
