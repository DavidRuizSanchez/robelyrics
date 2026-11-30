"""Carpeta de prensa del homenaje a Robe: `web/public/prensa/mapa-de-robe/`.

    python3 api/scripts/pr/build_press_kit.py

Corre en el HOST, después de `build_press_homenaje.py`, `build_press_mapas.py` y
de pasar los SVG a PNG. Se sirve en https://entreinteriores.com/prensa/mapa-de-robe/
y cada correo enlaza el mapa de su zona y el ZIP.

Qué entra:
- `mapas/`: el mapa entero y uno por zona, con el nombre que usa la prensa de allí
  (bizkaia.png, no vizcaya.png).
- `ilustraciones/`: SOLO las que parten de una foto con licencia libre (CC0, CC BY o
  CC BY-SA, según `CREDITOS.csv`) o de ninguna foto. Las que se hicieron a partir de
  una foto de prensa se ven en la web, pero no se reparten para que otro medio las
  publique: eso ya sería redistribuir una obra derivada de una foto con derechos.
- `CREDITOS.txt`: el crédito de cada fichero, que tiene que viajar con la imagen.
- `mapa-de-robe-prensa.zip`: todo lo anterior junto.
"""
from __future__ import annotations

import csv
import json
import shutil
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
HOMENAJE = REPO / "data" / "estudio" / "homenaje"
MAPAS_PNG = HOMENAJE / "prensa" / "mapas_png"
CREDITOS = HOMENAJE / "CREDITOS.csv"
IMAGENES_WEB = REPO / "web" / "public" / "estudios-img" / "mapa-de-robe"
SALIDA = REPO / "web" / "public" / "prensa" / "mapa-de-robe"
# Índice que lee la página /prensa/mapa-de-robe: una carpeta de `public/` no tiene índice.
MANIFIESTO = REPO / "web" / "components" / "prensa" / "kit-mapa-robe.json"
ZONAS = HOMENAJE / "prensa" / "zonas" / "zonas.json"
MAPA = REPO / "web" / "components" / "estudio" / "mapa-robe" / "datos-mapa-robe.json"
NOMBRE_ZONA = {"vizcaya": "Bizkaia", "guipuzcoa": "Gipuzkoa", "alava": "Araba/Álava", "baleares": "Illes Balears"}

NOMBRE_PRENSA = {"vizcaya": "bizkaia", "guipuzcoa": "gipuzkoa", "alava": "araba-alava",
                 "baleares": "illes-balears"}

# Las ilustraciones que se reparten. Lugares, objetos y retratos cuya foto de
# partida tiene licencia libre, o que no parten de ninguna foto (los objetos).
ILUSTRACIONES = [
    "homenaje_robe_flores", "obj_flores_amarillas", "lugar_hospital_cruces",
    "lugar_plasencia_catedral", "lugar_plaza_mayor_plasencia", "lugar_torre_lucia",
    "lugar_berriz", "lugar_muxika", "lugar_la_zubia", "lugar_teatro_romano",
    "lugar_toledo", "lugar_palacio_deportes", "lugar_wizink", "lugar_la_cubierta",
]
LIBRES = ("CC0", "CC BY")  # CC BY-SA empieza también por «CC BY»


def creditos() -> dict[str, dict]:
    with CREDITOS.open(encoding="utf-8") as fh:
        return {r["id"]: r for r in csv.DictReader(fh)}


def linea_credito(ident: str, cred: dict | None) -> str:
    # Se dice que es IA (decisión de David, 30-11-2026): muchos medios tienen normas
    # sobre imágenes generadas, y tienen que poder decidir con ese dato delante.
    base = "Ilustración de Entre Interiores, generada con IA"
    if cred is None:
        return f"{ident}.jpg · {base} (sin foto de partida)."
    lic = cred["licencia"]
    texto = (f"{ident}.jpg · {base}, a partir de una foto de {cred['autor']} "
             f"({cred['medio']}, {lic}: {cred['url_origen']}).")
    if "SA" in lic:
        texto += f" La ilustración se comparte con la misma licencia ({lic})."
    return texto


def main() -> None:
    cred = creditos()
    if SALIDA.exists():
        shutil.rmtree(SALIDA)
    (SALIDA / "mapas").mkdir(parents=True)
    (SALIDA / "ilustraciones").mkdir()

    zonas = {z["slug"]: z["zona"] for z in json.loads(ZONAS.read_text(encoding="utf-8"))}
    pies = {i["id"]: i["p"] for n in json.loads(MAPA.read_text(encoding="utf-8"))["nodos"] for i in (n.get("i") or [])}
    manifiesto = {"mapas": [], "ilustraciones": []}
    for png in sorted(MAPAS_PNG.glob("*.png")):
        destino = NOMBRE_PRENSA.get(png.stem, png.stem)
        shutil.copy2(png, SALIDA / "mapas" / f"{destino}.png")
        nombre = "El mapa entero" if png.stem == "mapa-entero" else NOMBRE_ZONA.get(png.stem, zonas.get(png.stem, png.stem))
        manifiesto["mapas"].append({"archivo": f"mapas/{destino}.png", "nombre": nombre})
    manifiesto["mapas"].sort(key=lambda m: (m["nombre"] != "El mapa entero", m["nombre"]))

    lineas = [
        "Homenaje a Robe por el primer aniversario de su muerte: el mapa de su vida",
        "https://entreinteriores.com/estudios/mapa-de-robe",
        "",
        "Puedes publicar estas imágenes para hablar del homenaje, con su crédito.",
        "",
        "MAPAS",
        "Mapas: Entre Interiores. Contornos: click_that_hood (provincias) y Natural Earth (dominio público).",
        "",
        "ILUSTRACIONES",
    ]
    for ident in ILUSTRACIONES:
        c = cred.get(ident)
        if c is not None and not c["licencia"].startswith(LIBRES):
            raise SystemExit(f"{ident}: su foto de partida es «{c['licencia']}», no se reparte")
        origen = IMAGENES_WEB / f"{ident}.jpg"
        if not origen.exists():
            raise SystemExit(f"falta {origen}")
        shutil.copy2(origen, SALIDA / "ilustraciones" / f"{ident}.jpg")
        lineas.append(linea_credito(ident, c))
        manifiesto["ilustraciones"].append({
            "archivo": f"ilustraciones/{ident}.jpg",
            "pie": pies.get(ident, "Ilustración").replace("Ilustración · ", ""),
            "credito": linea_credito(ident, c).split(" · ", 1)[1],
        })
    (SALIDA / "CREDITOS.txt").write_text("\n".join(lineas) + "\n", encoding="utf-8")

    zip_path = SALIDA / "mapa-de-robe-prensa.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(SALIDA.rglob("*")):
            if f.is_file() and f != zip_path:
                z.write(f, f.relative_to(SALIDA))
    manifiesto["zip"] = {"archivo": zip_path.name, "mb": round(zip_path.stat().st_size / 1e6, 1)}
    MANIFIESTO.parent.mkdir(parents=True, exist_ok=True)
    MANIFIESTO.write_text(json.dumps(manifiesto, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    total = sum(f.stat().st_size for f in SALIDA.rglob("*") if f.is_file())
    print(f"{len(list((SALIDA / 'mapas').iterdir()))} mapas · {len(ILUSTRACIONES)} ilustraciones · "
          f"{total / 1e6:.1f} MB en {SALIDA}")


if __name__ == "__main__":
    main()
