"""Exporta las canciones que se pueden medir (corre en PROD).

Saca a la salida estándar un JSON con las canciones originales de estudio que tienen
su audio enlazado en YouTube, para que `medir_canciones` las mida en la Mac:

    docker compose … run --rm --no-deps -T api python -m scripts.audio.exportar_canciones \
        > canciones_audio.json
"""
from __future__ import annotations

import json
import sys

from sqlalchemy import select

from app.db.models import Album, Artist, Song
from app.db.session import SessionLocal
from app.services.versiones import es_original


def main() -> None:
    db = SessionLocal()
    try:
        filas = db.execute(
            select(Song, Album, Artist).join(Album, Song.album_id == Album.id)
            .join(Artist, Album.artist_id == Artist.id)
            .where(Song.youtube_id.is_not(None)).order_by(Song.id)).all()
        out = [{"id": s.id, "titulo": s.title, "artista": ar.slug, "artista_nombre": ar.name,
                "disco": al.title, "youtube_id": s.youtube_id,
                "youtube_calidad": s.youtube_match_quality,
                "duracion": s.youtube_duration_sec or s.duration_sec}
               for s, al, ar in filas if es_original(s, al)]
    finally:
        db.close()
    json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
    print(f"{len(out)} canciones", file=sys.stderr)


if __name__ == "__main__":
    main()
