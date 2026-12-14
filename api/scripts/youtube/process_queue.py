"""Daemon LOCAL (Mac, IP residencial): transcribe y empuja a prod los vídeos
aprobados en la cola de ingesta.

Corre en el contenedor api EN LOCAL (lo lanza launchd vía docker exec). Habla
SOLO con producción por HTTP — NO toca la BD local. Esquiva el antibot de
YouTube porque la descarga sale por la IP residencial de casa.

Por cada vídeo `approved` en prod (prod ya los da en orden A > B > C y con el
tope semanal aplicado, ver `app.services.corpus_ritmo`):
  0. subtítulos de YouTube, que son gratis. Whisper solo si no los hay, o si es
     un nivel A con subtítulos automáticos de menos de 20 min (la voz pide
     calidad). Si no hay subtítulos y Whisper ya no cabe en el mes, se deja para
     otro mes SIN reclamarlo ni gastar intento.
  1. claim   → lo marca `processing` (evita que dos pasadas lo pisen).
  2. yt-dlp (bestaudio) → ffmpeg (16 kHz mono, segmentos 20 min) → Whisper (es).
  3. complete → POST de la transcripción y de por dónde fue (`via`) con la
     duración: de ahí sale el gasto del mes.
  Si algo falla → fail (suma intento; se reintenta en la siguiente pasada).

Config (vars de entorno, ya en el .env del contenedor):
  PROD_API_URL    base de la API de prod (p.ej. https://entreinteriores.com/api)
  INGEST_API_KEY  bearer compartido con prod
  OPENAI_API_KEY  para Whisper

Uso:
    python -m scripts.youtube.process_queue
    python -m scripts.youtube.process_queue --max 3   # tope por pasada (smoke)
"""
from __future__ import annotations

import argparse
import logging
import os
import tempfile
from urllib.parse import urlparse

import httpx
from openai import OpenAI

from app.config import get_settings
from app.services.corpus_ritmo import WHISPER_EN_A_HASTA_S
from scripts.research.common import clean_text
from scripts.research.fetch_youtube import fetch_subtitles
from scripts.research.transcribe_juancares import (
    audio_duration_s,
    download_audio,
    min_chars_for,
    split_audio,
    transcribe,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

MIN_CHARS = 100  # tope del suelo; el real lo escala min_chars_for() con la duración


def _base_and_headers() -> tuple[str, dict]:
    settings = get_settings()
    base = os.environ.get("PROD_API_URL", settings.prod_api_url).rstrip("/")
    key = os.environ.get("INGEST_API_KEY", settings.ingest_api_key or "")
    if not key:
        raise SystemExit("INGEST_API_KEY no configurado: no puedo hablar con prod")
    return base, {"Authorization": f"Bearer {key}"}


def es_youtube(it: dict) -> bool:
    host = (urlparse(it.get("url") or "").hostname or "").removeprefix("www.")
    return not host or host in ("youtube.com", "youtu.be", "m.youtube.com")


# Unos subtítulos que no llegan al final, o que se callan un buen rato por en
# medio, no son el vídeo entero: el corpus tiene que tener TODO lo que se dice
# (David, 14-12-2026). Medido ese día sobre los 26 vídeos que entraron por
# subtítulos: todos cubren del 97 al 102 % de la duración de YouTube y el hueco
# más largo es de 72 s (música). Whisper, en esos mismos tramos, deja huecos de
# hasta 85 s. Los umbrales dejan pasar eso y cazan un corte de verdad.
COBERTURA_MINIMA = 0.9
HUECO_MAXIMO_S = 180.0
HUECO_MAXIMO_FRACCION = 0.15


def subtitulos_incompletos(tramos: list[dict], duracion_s: float | None) -> str | None:
    """Por qué unos subtítulos no cubren el vídeo entero, o None si lo cubren.

    `duracion_s` es la de YouTube (la apunta `detect_uploads`), no la del último
    subtítulo: medir con la propia transcripción daría siempre el 100 %.
    """
    if not tramos:
        return "no traen texto"
    fin = tramos[-1]["end_s"]
    total = duracion_s or fin
    tope = max(HUECO_MAXIMO_S, HUECO_MAXIMO_FRACCION * total)
    if duracion_s and fin < COBERTURA_MINIMA * duracion_s:
        return f"acaban en el minuto {fin / 60:.1f} de {duracion_s / 60:.1f}"
    if tramos[0]["start_s"] > tope:
        return f"empiezan en el minuto {tramos[0]['start_s'] / 60:.1f}"
    for antes, despues in zip(tramos, tramos[1:], strict=False):
        hueco = despues["start_s"] - antes["end_s"]
        if hueco > tope:
            return f"se callan {hueco:.0f} s desde el minuto {antes['end_s'] / 60:.1f}"
    return None


def elegir_via(it: dict, subtitulos: tuple[list[dict], bool] | None) -> str | None:
    """`subtitulos`, `whisper` o None (no cabe en el mes: se deja para otro)."""
    whisper_ok = it.get("whisper_ok", True)
    if subtitulos:
        tramos, automaticos = subtitulos
        falta = subtitulos_incompletos(tramos, it.get("duration_s"))
        if falta:
            # Incompletos no valen: Whisper, o esperar a que quepa en el mes.
            logger.info("[·] %s: los subtítulos %s; va por Whisper", it.get("video_id"), falta)
            return "whisper" if whisper_ok else None
        dur = it.get("duration_s") or (tramos[-1]["end_s"] if tramos else 0.0)
        if (it.get("nivel") == "A" and automaticos and dur <= WHISPER_EN_A_HASTA_S
                and whisper_ok):
            return "whisper"
        return "subtitulos"
    return "whisper" if whisper_ok else None


def _por_subtitulos(it: dict, subtitulos: tuple[list[dict], bool]) -> tuple[str, list, float]:
    tramos, _ = subtitulos
    texto = clean_text(" ".join(t["text"] for t in tramos)) or ""
    dur = it.get("duration_s") or tramos[-1]["end_s"]
    return texto, tramos, dur


def _procesar(http: httpx.Client, base: str, openai: OpenAI, it: dict) -> bool:
    """Reclama, transcribe y empuja UN vídeo. False si otra pasada lo tiene.

    `transcribe` devuelve `(texto, tramos)` desde que se guardan los tiempos
    (23-09-2026). Aquí se seguía tratando como texto: `clean_text` recibía la
    tupla y el primer vídeo aprobado habría fallado tres veces seguidas. Los
    tramos viajan a prod, que los guarda en `source_segments`.
    """
    item_id, vid = it["id"], it["video_id"]
    title = it.get("title") or vid
    # Un audio suelto (un pódcast de iVoox) no tiene subtítulos de YouTube.
    subtitulos = fetch_subtitles(vid) if es_youtube(it) else None
    via = elegir_via(it, subtitulos)
    if via is None:
        logger.info("[·] %s sin subtítulos y sin presupuesto de Whisper este mes: espera", vid)
        return False
    claim = http.post(f"{base}/ingest/youtube/{item_id}/claim")
    if claim.status_code == 409:
        # Otra pasada se lo llevó (el launchd dispara cada 15 min y una
        # manual puede solaparse). No es un fallo nuestro y no se reporta
        # como tal: se salta y ya.
        logger.info("[·] %s lo está haciendo otra pasada: %s",
                    vid, claim.json().get("detail", "")[:60])
        return False
    claim.raise_for_status()
    if via == "subtitulos":
        text, tramos, dur = _por_subtitulos(it, subtitulos)
    else:
        with tempfile.TemporaryDirectory() as td:
            audio = download_audio(vid, td, url=None if es_youtube(it) else it["url"])
            if not audio:
                raise RuntimeError("yt-dlp no devolvió audio")
            dur = audio_duration_s(audio)
            chunks = split_audio(audio, td)
            texto_crudo, tramos = transcribe(openai, chunks)
            text = clean_text(texto_crudo) or ""
    floor = min_chars_for(dur, ceiling=MIN_CHARS)
    if len(text) < floor:
        raise RuntimeError(
            f"transcripción demasiado corta ({len(text)} chars < {floor} "
            f"para {dur and round(dur)}s de audio)"
        )
    resp = http.post(
        f"{base}/ingest/youtube/{item_id}/complete",
        json={"content_clean": text, "title": it.get("title"), "segments": tramos,
              "via": via, "duration_s": dur},
    )
    resp.raise_for_status()
    logger.info("[✓] %s · %s · %d chars · %d tramos · %s", vid, via, len(text), len(tramos),
                title[:55])
    return True


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--max", type=int, default=None, help="Tope de vídeos por pasada.")
    args = ap.parse_args()

    base, headers = _base_and_headers()
    settings = get_settings()
    openai = OpenAI(api_key=os.environ.get("OPENAI_API_KEY") or settings.openai_api_key)

    try:
        from yt_dlp.version import __version__ as ytdlp_version
    except Exception:  # noqa: BLE001
        ytdlp_version = None

    with httpx.Client(timeout=60, headers=headers) as http:
        r = http.get(f"{base}/ingest/youtube/pending",
                     params={"ytdlp": ytdlp_version} if ytdlp_version else None)
        r.raise_for_status()
        items = r.json()
        if args.max:
            items = items[: args.max]
        logger.info("%d vídeos aprobados pendientes", len(items))

        n_ok = n_fail = 0
        for it in items:
            item_id = it["id"]
            vid = it["video_id"]
            try:
                if not _procesar(http, base, openai, it):
                    continue
                n_ok += 1
            except Exception as e:  # noqa: BLE001
                n_fail += 1
                msg = f"{type(e).__name__}: {e}"
                # Un 4xx de prod trae el motivo REAL en el cuerpo; sin esto, un
                # rechazo de validación se registraba como «422» a secas y había que
                # ir a leer el router para saber qué campo lo había tumbado.
                if isinstance(e, httpx.HTTPStatusError):
                    msg += f" · respuesta: {e.response.text[:300]}"
                logger.warning("[✗] %s: %s", vid, msg)
                try:
                    http.post(
                        f"{base}/ingest/youtube/{item_id}/fail",
                        json={"error": msg[:2000], "ytdlp_version": ytdlp_version},
                    )
                except Exception:  # noqa: BLE001
                    logger.warning("no pude reportar el fallo de %s a prod", vid)

    logger.info("Pasada terminada: %d OK · %d fallos", n_ok, n_fail)


if __name__ == "__main__":
    main()
