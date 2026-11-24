"""Datos e imágenes de «El mapa de Robe» (homenaje del primer aniversario) para la web.

    python3 api/scripts/pr/build_mapa_robe.py

Corre en el HOST, no en docker: lee la carpeta de trabajo del homenaje
(`data/estudio/homenaje/`, fuera de git a propósito: ledger, fuentes descargadas e
ilustraciones en bruto) y escribe en `web/`:

- `web/components/estudio/mapa-robe/datos-mapa-robe.json`: etapas, hitos, lugares y
  contornos del mapa. Generado: no se edita a mano. Si cambia un hito, se cambia en
  `nodos_web.json` y se vuelve a correr esto.
- `web/public/estudios-img/mapa-de-robe/`: cada ilustración o portada a 1000 px, y su
  miniatura en `min/`. La web no carga nunca la grande para pintar una miniatura.

Lo que viaja además del texto, para no tener que rehacer nada al lanzar:
- `v` en cada concierto: el nivel de evidencia (A/B/C) del dataset de conciertos.
- `creditos`: autor, medio y licencia de la foto de la que parte cada ilustración
  (`CREDITOS.csv`); la página los enseña juntos al final.
De setlist.fm solo llega el recuento de setlists por ciudad, nunca sus filas.

Hasta el lanzamiento la página NO está en el registro de estudios (`web/lib/estudios.ts`
y `api/app/services/estudios.py`): solo se ve en la vista previa del admin.
"""
from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image

RAIZ = Path(__file__).resolve().parents[3]
H = RAIZ / "data" / "estudio" / "homenaje"
ASSETS = H / "prototipo_assets"
WEB = RAIZ / "web"
SALIDA_JSON = WEB / "components" / "estudio" / "mapa-robe" / "datos-mapa-robe.json"
IMG = WEB / "public" / "estudios-img" / "mapa-de-robe"
RUTA_IMG = "/estudios-img/mapa-de-robe"
LADO, LADO_MIN = 1000, 200
# Casas, en orden (ledger C-01, C-19, C-26; Muxika, etapa 5)
VIVE = ["plasencia", "rubi", "la-zubia", "muxika"]


def imagen(ilu: str) -> tuple[str, str]:
    """Copia la ilustración a la web (grande + miniatura) y devuelve sus dos rutas."""
    origen = next(p for p in (ASSETS / f"{ilu}.jpg", ASSETS / f"{ilu}.png") if p.exists())
    im = Image.open(origen).convert("RGB")
    grande = im.copy()
    grande.thumbnail((LADO, LADO))
    grande.save(IMG / f"{ilu}.jpg", quality=80, optimize=True, progressive=True)
    mini = im.copy()
    mini.thumbnail((LADO_MIN, LADO_MIN))
    mini.save(IMG / "min" / f"{ilu}.jpg", quality=78, optimize=True)
    return f"{RUTA_IMG}/{ilu}.jpg", f"{RUTA_IMG}/min/{ilu}.jpg"


def main() -> int:
    if not H.exists():
        print(f"No está la carpeta del homenaje: {H}", file=sys.stderr)
        return 1
    subprocess.run([sys.executable, "-I", str(H / "mapa" / "datos_web.py")], check=True, capture_output=True)
    web = json.loads((H / "nodos_web.json").read_text())
    pies = json.loads((H / "ilustraciones_web.json").read_text())
    base = json.loads((H / "mapa" / "mapa_base.json").read_text())
    puntos = json.loads((H / "mapa" / "puntos_web.json").read_text())
    # Créditos de las ilustraciones hechas a partir de una foto (CREDITOS.csv, con su evidencia):
    # Commons con su licencia y prensa con autor y medio (criterio de David, 24-11-2026).
    creditos = {r["id"]: r for r in csv.DictReader(open(H / "CREDITOS.csv"))}

    (IMG / "min").mkdir(parents=True, exist_ok=True)
    usadas: set[str] = set()
    nodos = []
    for n in web["nodos"]:
        ilus = n.get("ilu") or []
        ilus = [ilus] if isinstance(ilus, str) else ilus
        figuras = []
        for ilu in ilus:
            s, m = imagen(ilu)
            usadas.add(ilu)
            figuras.append({"id": ilu, "s": s, "m": m, "p": pies[ilu]})
        nodos.append({"id": n["id"], "e": n["etapa"], "f": n["fecha"], "t": n["titulo"], "l": n.get("lugar", ""),
                      "n": n.get("nota", ""), "i": figuras, "h": bool(n.get("homenaje")),
                      "pts": [p["id"] for p in puntos if n["id"] in p["nodos"]]})

    # La ilustración de un LUGAR (lugar_*) también sale en la ficha de su punto del mapa
    for p in puntos:
        for nid in p["nodos"]:
            n = next(x for x in nodos if x["id"] == nid)
            lugar = next((f for f in n["i"] if f["id"].startswith("lugar_")), None)
            if lugar:
                p["i"], p["p"] = lugar["s"], lugar["p"]
                break

    etapas = [{"n": e["n"], "nombre": e["nombre"], "anios": e["anios"], "intro": e["intro"],
               "hitos": sum(1 for x in nodos if x["e"] == e["n"]),
               "lugares": sum(1 for p in puntos if e["n"] in p["etapas"])} for e in web["etapas"]]
    # Un crédito por imagen, en el orden en que salen los hitos. Lo que no está en CREDITOS.csv es
    # una portada (de sus autores) o un objeto dibujado sin foto: si no, el build se para.
    lista_creditos, vistos = [], set()
    for n in nodos:
        for f in n["i"]:
            if f["id"] in vistos:
                continue
            vistos.add(f["id"])
            r = creditos.get(f["id"])
            if r is None:
                if not (f["id"].startswith("disco_") or f["id"].startswith("obj_")):
                    raise SystemExit(f"{f['id']}: ilustración sin crédito en CREDITOS.csv")
                continue
            lista_creditos.append({"t": f["p"].removeprefix("Ilustración · "), "g": r["grupo"], "a": r["autor"],
                                   "md": r["medio"], "l": r["licencia"], "lu": r["url_licencia"], "u": r["url_origen"],
                                   "w": r["palabra"], "x": r["nota"]})
    datos = {"etapas": etapas, "nodos": nodos, "puntos": puntos, "base": base, "vive": VIVE, "creditos": lista_creditos,
             "n_espana": sum(1 for p in puntos if p["pais"] == "España"),
             "n_america": sum(1 for p in puntos if p["pais"] != "España" and p["n"])}
    SALIDA_JSON.parent.mkdir(parents=True, exist_ok=True)
    SALIDA_JSON.write_text(json.dumps(datos, ensure_ascii=False, separators=(",", ":")))

    # Lo que ya no usa ningún hito, fuera (si no, la carpeta pública acumula restos)
    for f in list(IMG.glob("*.jpg")) + list((IMG / "min").glob("*.jpg")):
        if f.stem not in usadas:
            f.unlink()
    peso = sum(f.stat().st_size for f in IMG.rglob("*.jpg"))
    print(f"{len(nodos)} hitos · {len(puntos)} lugares · {len(usadas)} imágenes ({peso / 1e6:.1f} MB) · "
          f"JSON {SALIDA_JSON.stat().st_size / 1024:.0f} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
