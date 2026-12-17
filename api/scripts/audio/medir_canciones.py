"""Mide el audio de estudio de cada canción y busca sus referencias (corre en la MAC).

YouTube bloquea al servidor, así que esto corre en la Mac, en un entorno aparte con
librosa (`scripts/audio/requirements-mac.txt`), sin tocar ninguna base de datos: lee
el JSON de `exportar_canciones` y escribe otro que `importar_medidas` lleva a prod.

Por canción:
- **Audio** (pista «Topic» de YouTube, sin cookies: si YouTube pide iniciar sesión, la
  canción queda `bloqueado` y se reintenta otro día). Se guarda en bruto: tempo y su
  estabilidad, croma medio (12 valores) y la intensidad en dB cada 0,5 s. El audio se
  borra al acabar.
- **Referencias**: songbpm (tempo y tonalidad), lacuerda y acordesweb (acordes: el
  recuento y una huella; no se guarda la transcripción). Petición normal, una cada
  5 s (el Crawl-delay de lacuerda), y la página tiene que ser de ESA canción. El
  script se identifica (`USER_AGENT`): Cloudflare de songbpm rechaza el agente por
  defecto de Python desde diciembre de 2026, y no nos disfrazamos de navegador. Se
  busca por el título y por el título sin coletilla: «Emparedado (Rock transgresivo)»
  es «Emparedado» en esas webs.

Qué se afirma lo decide `app.services.song_audio` en prod, no este script.

Uso (desde api/):
    python3 -m venv ~/.venvs/audio && ~/.venvs/audio/bin/pip install -r scripts/audio/requirements-mac.txt
    ~/.venvs/audio/bin/python -m scripts.audio.medir_canciones \
        --canciones canciones_audio.json --salida medidas_audio.json [--solo 54 94] [--limite 20]
    # Rellenar solo las referencias de lo ya medido, sin volver a bajar el audio:
    ~/.venvs/audio/bin/python -m scripts.audio.medir_canciones \
        --canciones canciones_audio.json --salida medidas_audio.json --solo-referencias
"""
from __future__ import annotations

import argparse
import difflib
import html
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from app.services.song_audio import _norm, acordes_de_texto, huella_de_acordes, tonalidad_inglesa

HOP_S = 0.5
PAUSA_WEB_S = 5          # Crawl-delay de lacuerda; se aplica a todas las webs
PAUSA_YOUTUBE_S = 20
MAX_BLOQUEOS_SEGUIDOS = 3
USER_AGENT = "entreinteriores-medidor-audio/1.0 (+https://entreinteriores.com)"
_ultima_peticion = 0.0


# --------------------------------------------------------------------------- #
# Web: petición normal y con pausa
# --------------------------------------------------------------------------- #
def pedir(url: str) -> tuple[int, str]:
    """GET identificado (`USER_AGENT`), una petición cada PAUSA_WEB_S."""
    global _ultima_peticion
    espera = PAUSA_WEB_S - (time.time() - _ultima_peticion)
    if espera > 0:
        time.sleep(espera)
    _ultima_peticion = time.time()
    try:
        peticion = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(peticion, timeout=20) as r:
            crudo = r.read()
            codigo = r.status
    except urllib.error.HTTPError as e:
        return e.code, ""
    except (urllib.error.URLError, TimeoutError) as e:
        return 0, str(e)
    try:
        return codigo, crudo.decode("utf-8")
    except UnicodeDecodeError:
        return codigo, crudo.decode("latin1")


def _texto(fragmento: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"(?i)<br\s*/?>", "\n", fragmento)))


def slug_guiones(titulo: str) -> str:
    return _norm(titulo).replace(" ", "-")


def titulos_de_busqueda(titulo: str) -> list[str]:
    """El título y, si lleva coletilla entre paréntesis al final, el título sin ella."""
    base = re.sub(r"\s*\([^()]*\)\s*$", "", titulo).strip()
    return [titulo] + ([base] if base and base != titulo else [])


def es_la_cancion(titulo_pagina: str, titulo: str) -> bool:
    """¿La página es de esta canción? Exacto si el título es corto; si no, parecido ≥ 0,85."""
    a, b = _norm(titulo_pagina), _norm(titulo)
    if not a or not b:
        return False
    if len(b) < 10:
        return a == b
    return a == b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.85


# --------------------------------------------------------------------------- #
# Referencias
# --------------------------------------------------------------------------- #
def songbpm(artista: str, titulo: str) -> dict | None:
    for t in titulos_de_busqueda(titulo):
        r = _songbpm(artista, t)
        if r:
            return r
    return None


def _songbpm(artista: str, titulo: str) -> dict | None:
    url = f"https://songbpm.com/@{artista}/{slug_guiones(titulo)}"
    codigo, s = pedir(url)
    if codigo != 200:
        return None
    t = re.sub(r"\s+", " ", _texto(s))
    m = re.search(r"(.+?) is an? [\w ]+ song by .+? with a tempo of (\d+) BPM.*?"
                  r"long with an? ([A-G][#♯b♭]?)(?:/[A-G][#♯b♭]?)? key and an? (\w+) mode", t)
    titulo_pag = re.search(r"<title>BPM and key for (.+?) by ", s)
    if not m or not titulo_pag or not es_la_cancion(html.unescape(titulo_pag.group(1)), titulo):
        return None
    dur = re.search(r"Duration (\d+):(\d+)", t)
    return {"url": url, "tempo": int(m.group(2)),
            "tonalidad": tonalidad_inglesa(m.group(3), m.group(4)),
            "duracion": int(dur.group(1)) * 60 + int(dur.group(2)) if dur else None}


_listas_lacuerda: dict[str, list[tuple[str, str]]] = {}


def lacuerda(artista: str, titulo: str) -> dict | None:
    for t in titulos_de_busqueda(titulo):
        r = _lacuerda(artista, t)
        if r:
            return r
    return None


def _lacuerda(artista: str, titulo: str) -> dict | None:
    if artista not in _listas_lacuerda:
        codigo, s = pedir(f"https://acordes.lacuerda.net/{artista}/")
        _listas_lacuerda[artista] = (re.findall(
            r"<a href=['\"]([a-z0-9_]+)['\"][^>]*>([^<]+)", s) if codigo == 200 else [])
    candidatos = [(href, nombre) for href, nombre in _listas_lacuerda[artista]
                  if es_la_cancion(nombre, titulo)]
    if not candidatos:
        return None
    href = max(candidatos, key=lambda c: difflib.SequenceMatcher(
        None, _norm(c[1]), _norm(titulo)).ratio())[0]
    url = f"https://acordes.lacuerda.net/{artista}/{href}.shtml"
    codigo, s = pedir(url)
    m = re.search(r"<div id=t_body><PRE>(.*?)</PRE>", s, re.S | re.I)
    return _acordes("lacuerda", url, _texto(m.group(1))) if codigo == 200 and m else None


def acordesweb(artista: str, titulo: str) -> dict | None:
    for t in titulos_de_busqueda(titulo):
        r = _acordesweb(artista, t)
        if r:
            return r
    return None


def _acordesweb(artista: str, titulo: str) -> dict | None:
    url = f"https://www.acordesweb.com/cancion/{artista}/{slug_guiones(titulo)}"
    codigo, s = pedir(url)
    t = re.search(r"<title>([^<]+?) - ", s)
    m = re.search(r"<pre[^>]*>(.*?)</pre>", s, re.S | re.I)
    if codigo != 200 or not t or not m or not es_la_cancion(html.unescape(t.group(1)), titulo):
        return None
    return _acordes("acordesweb", url, _texto(m.group(1)))


def _acordes(web: str, url: str, texto: str) -> dict | None:
    seq = acordes_de_texto(texto)
    if len(seq) < 4:
        return None
    return {"web": web, "url": url, "conteo": dict(Counter(seq)), "n": len(seq),
            "huella": huella_de_acordes(seq)}


# --------------------------------------------------------------------------- #
# Audio
# --------------------------------------------------------------------------- #
class Bloqueado(RuntimeError):
    """YouTube pide iniciar sesión. No se rodea: se reintenta otro día."""


class SinAudio(RuntimeError):
    """El vídeo no existe o es privado."""


def bajar_audio(youtube_id: str, destino: str) -> None:
    import yt_dlp

    with tempfile.TemporaryDirectory() as tmp:
        op = {"format": "bestaudio[ext=m4a]/bestaudio/best",
              "outtmpl": os.path.join(tmp, "a.%(ext)s"),
              "quiet": True, "noprogress": True, "no_warnings": True}
        try:
            with yt_dlp.YoutubeDL(op) as ydl:
                ydl.extract_info(f"https://www.youtube.com/watch?v={youtube_id}", download=True)
        except Exception as exc:  # noqa: BLE001 — se clasifica por el mensaje de yt-dlp
            msg = str(exc)
            if "Sign in to confirm" in msg:
                raise Bloqueado(msg[:300]) from exc
            if re.search(r"Video unavailable|Private video|has been removed", msg):
                raise SinAudio(msg[:300]) from exc
            raise
        ficheros = [f for f in os.listdir(tmp) if f.startswith("a.")]
        if not ficheros:
            raise RuntimeError("yt-dlp no dejó audio")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", os.path.join(tmp, ficheros[0]),
                        "-ac", "1", "-ar", "22050", destino], check=True)


def medir_audio(ruta: str) -> dict:
    import librosa
    import numpy as np

    y, sr = librosa.load(ruta, sr=22050, mono=True)
    onset = librosa.onset.onset_strength(y=y, sr=sr)
    tempo = float(librosa.feature.tempo(onset_envelope=onset, sr=sr)[0])
    local = librosa.feature.tempo(onset_envelope=onset, sr=sr, aggregate=None)
    croma = librosa.feature.chroma_cqt(y=librosa.effects.harmonic(y), sr=sr).mean(axis=1)
    hop = int(sr * HOP_S)
    rms = librosa.feature.rms(y=y, frame_length=2 * hop, hop_length=hop)[0]
    rms_db = librosa.amplitude_to_db(rms, ref=np.max)
    return {"tempo": round(tempo, 1),
            "tempo_estable": round(float(np.mean(np.abs(local - tempo) < 0.06 * tempo)), 2),
            "croma": [round(float(x), 4) for x in croma],
            "rms_db": [round(float(x), 1) for x in rms_db], "hop_s": HOP_S,
            "duracion": round(len(y) / sr, 1), "librosa": librosa.__version__}


def medir(c: dict) -> dict:
    fila = {"youtube_id": c["youtube_id"], "medido_at": datetime.now(UTC).isoformat()}
    with tempfile.TemporaryDirectory() as tmp:
        wav = os.path.join(tmp, "a.wav")
        try:
            bajar_audio(c["youtube_id"], wav)
        except Bloqueado as exc:
            return {**fila, "estado": "bloqueado", "error": str(exc)}
        except SinAudio as exc:
            return {**fila, "estado": "sin_audio", "error": str(exc)}
        except Exception as exc:  # noqa: BLE001
            return {**fila, "estado": "error", "error": f"{type(exc).__name__}: {exc}"[:300]}
        medida = medir_audio(wav)
    return {**fila, "estado": "medido", "duracion_audio": int(round(medida["duracion"])),
            "medida": medida, "referencias": referencias_de(c)}


def referencias_de(c: dict) -> dict:
    return {"songbpm": songbpm(c["artista"], c["titulo"]),
            "acordes": [a for a in (lacuerda(c["artista"], c["titulo"]),
                                    acordesweb(c["artista"], c["titulo"])) if a]}



def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--canciones", required=True)
    ap.add_argument("--salida", required=True)
    ap.add_argument("--solo", nargs="*", type=int)
    ap.add_argument("--limite", type=int)
    ap.add_argument("--rehacer", action="store_true", help="vuelve a medir lo ya medido")
    ap.add_argument("--pausa-youtube", type=int, default=PAUSA_YOUTUBE_S)
    ap.add_argument("--solo-referencias", action="store_true",
                    help="vuelve a buscar las referencias de lo ya medido, sin bajar el audio")
    args = ap.parse_args()

    canciones = json.loads(Path(args.canciones).read_text())
    salida = Path(args.salida)
    hechas = json.loads(salida.read_text()) if salida.exists() else {}
    if args.solo_referencias:
        rellenar_referencias(canciones, hechas, salida, args.solo)
        return
    pendientes = [c for c in canciones
                  if (not args.solo or c["id"] in args.solo)
                  and (args.rehacer or hechas.get(str(c["id"]), {}).get("estado")
                       not in ("medido", "sin_audio"))]
    if args.limite:
        pendientes = pendientes[:args.limite]
    print(f"{len(pendientes)} canciones por medir", flush=True)
    bloqueos = 0
    for n, c in enumerate(pendientes, 1):
        if n > 1:
            time.sleep(args.pausa_youtube)
        r = medir(c)
        hechas[str(c["id"])] = r
        salida.write_text(json.dumps(hechas, ensure_ascii=False))
        refs = r.get("referencias") or {}
        print(f"[{n}/{len(pendientes)}] #{c['id']} {c['titulo']}: {r['estado']}"
              + (f" · songbpm {'sí' if refs.get('songbpm') else 'no'}"
                 f" · acordes {len(refs.get('acordes') or [])}" if r["estado"] == "medido" else
                 f" · {r.get('error', '')[:90]}"), flush=True)
        bloqueos = bloqueos + 1 if r["estado"] == "bloqueado" else 0
        if bloqueos >= MAX_BLOQUEOS_SEGUIDOS:
            # Insistir solo empeora la reputación de la IP: se para y se reintenta otro día.
            print(f"YouTube ha bloqueado {bloqueos} seguidas: paro. Lo pendiente se "
                  "reintenta en la próxima pasada.", flush=True)
            break


def rellenar_referencias(canciones: list[dict], hechas: dict, salida: Path,
                         solo: list[int] | None) -> None:
    medidas = [c for c in canciones if (not solo or c["id"] in solo)
               and hechas.get(str(c["id"]), {}).get("estado") == "medido"]
    print(f"{len(medidas)} canciones medidas: busco sus referencias", flush=True)
    for n, c in enumerate(medidas, 1):
        refs = referencias_de(c)
        hechas[str(c["id"])]["referencias"] = refs
        salida.write_text(json.dumps(hechas, ensure_ascii=False))
        bpm = refs.get("songbpm") or {}
        print(f"[{n}/{len(medidas)}] #{c['id']} {c['titulo']}: songbpm "
              f"{bpm.get('tempo', 'no')} {bpm.get('tonalidad') or ''}"
              f" · acordes {len(refs.get('acordes') or [])}", flush=True)


if __name__ == "__main__":
    main()
