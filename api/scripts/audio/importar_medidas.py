"""Lleva a `song_audio_facts` lo que midió la Mac (corre en PROD).

Lee el JSON de `medir_canciones` ({song_id: fila}) y hace upsert por canción. En seco
por defecto: imprime, de cada canción, la línea de «cómo suena» que se afirmaría con
las reglas de `app.services.song_audio`, para revisarla antes de aplicar.

    docker cp medidas_audio.json robelyrics-api:/tmp/medidas_audio.json
    docker exec robelyrics-api python -m scripts.audio.importar_medidas \
        --medidas /tmp/medidas_audio.json [--aplicar] [--solo 54 94]

Dos cosas que no hace, a propósito:
- **No degrada una medida buena.** Si la canción ya está `medido` y la fila nueva es un
  bloqueo o un error (otra pasada de la Mac), se deja la que había.
- **No importa la medida de otro vídeo.** Si el `youtube_id` de la canción cambió desde
  que se exportó, la medida es de otro audio y se salta con su motivo.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from sqlalchemy import select

from app.db.models import Line, Song, SongAudioFacts
from app.services.song_audio import sonido

ESTADOS = ("medido", "bloqueado", "sin_audio", "error")


def decidir(fila_nueva: dict, actual: SongAudioFacts | None, song: Song | None) -> str | None:
    """None si se importa; si no, el motivo por el que se salta."""
    if song is None:
        return "la canción ya no existe"
    if fila_nueva.get("estado") not in ESTADOS:
        return f"estado desconocido: {fila_nueva.get('estado')!r}"
    if fila_nueva.get("youtube_id") != song.youtube_id:
        return (f"el vídeo de la canción cambió ({fila_nueva.get('youtube_id')} → "
                f"{song.youtube_id}): la medida es de otro audio")
    if (actual is not None and actual.estado == "medido"
            and fila_nueva["estado"] != "medido"):
        return f"ya estaba medida; la fila nueva es «{fila_nueva['estado']}»"
    return None


def _fecha(texto: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(texto) if texto else None
    except ValueError:
        return None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--medidas", required=True, help="JSON de medir_canciones, o - (stdin)")
    ap.add_argument("--aplicar", action="store_true", help="escribe en la BD")
    ap.add_argument("--solo", nargs="*", type=int)
    args = ap.parse_args()

    crudo = sys.stdin.read() if args.medidas == "-" else Path(args.medidas).read_text()
    medidas = {int(k): v for k, v in json.loads(crudo).items()
               if not args.solo or int(k) in args.solo}

    from app.db.session import SessionLocal  # aquí: los tests importan `decidir` sin BD

    db = SessionLocal()
    cuenta = {"importadas": 0, "saltadas": 0, "con_sonido": 0}
    try:
        for song_id, fila in sorted(medidas.items()):
            song = db.get(Song, song_id)
            actual = db.execute(select(SongAudioFacts).where(
                SongAudioFacts.song_id == song_id)).scalar_one_or_none()
            titulo = song.title if song else "?"
            motivo = decidir(fila, actual, song)
            if motivo:
                cuenta["saltadas"] += 1
                print(f"· #{song_id} {titulo}: se salta — {motivo}")
                continue

            linea = None
            if fila["estado"] == "medido":
                lineas = db.execute(select(Line.start_seconds, Line.text)
                                    .where(Line.song_id == song_id)
                                    .order_by(Line.line_index)).all()
                linea = sonido(fila.get("medida") or {}, fila.get("referencias") or {},
                               [tuple(x) for x in lineas], fila.get("duracion_audio"))
                cuenta["con_sonido"] += bool(linea)
                redactor = sonido(fila.get("medida") or {}, fila.get("referencias") or {},
                                  [tuple(x) for x in lineas], fila.get("duracion_audio"),
                                  para_redactor=True)
            print(f"{'✓' if linea else '–'} #{song_id} {titulo} [{fila['estado']}]: "
                  + (linea or fila.get("error") or "nada afirmable"))
            if linea:
                # Lo que de verdad le llega al redactor: sin cifras de intensidad.
                print(f"    al redactor: {redactor}")

            cuenta["importadas"] += 1
            if not args.aplicar:
                continue
            if actual is None:
                actual = SongAudioFacts(song_id=song_id)
                db.add(actual)
            actual.youtube_id = fila.get("youtube_id")
            actual.estado = fila["estado"]
            actual.error = fila.get("error")
            actual.medido_at = _fecha(fila.get("medido_at"))
            actual.duracion_audio = fila.get("duracion_audio")
            actual.medida = fila.get("medida")
            actual.referencias = fila.get("referencias")
        if args.aplicar:
            db.commit()
        else:
            db.rollback()
    finally:
        db.close()
    print(f"\n{cuenta['importadas']} importables ({cuenta['con_sonido']} con algo que "
          f"afirmar), {cuenta['saltadas']} saltadas."
          + ("" if args.aplicar else " EN SECO: no se ha escrito nada (--aplicar)."))


if __name__ == "__main__":
    main()
