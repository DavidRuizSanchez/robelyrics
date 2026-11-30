"""Fichas de prensa por zona para la campaña del homenaje a Robe (aniversario del 10-12-2026).

    python3 api/scripts/pr/build_press_homenaje.py

Corre en el HOST. Cada correo de la campaña habla de la zona del medio, y lo que
dice de ella sale de aquí, no de memoria: así la cifra del correo es la misma que
ve el periodista al abrir la página.

Dos fuentes, que NO se mezclan:

- **El mapa** (`web/components/estudio/mapa-robe/datos-mapa-robe.json`): los hitos
  de su vida y los lugares de cada zona. Es lo que pinta /estudios/mapa-de-robe.
- **El estudio del repertorio** (`PROV` de `web/components/estudio/datos-repertorio.ts`):
  conciertos documentados por provincia en setlist.fm, a 06-10-2026. Es lo que
  pinta /estudios/repertorio-en-directo-extremoduro-robe y lo que va en una línea
  a los medios que no lo conocen. Lleva atribución a setlist.fm.

Los conciertos que pinta el MAPA (815 filas con nivel A/B/C, incluidas las de
fecha desconocida) son otro recuento y no se citan en prensa: el número de
conciertos de una zona siempre es el del estudio.

Escribe en `data/estudio/homenaje/prensa/zonas/` (fuera de git): un Markdown por
zona y `zonas.json` con lo mismo en datos, para montar los correos.
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
MAPA = REPO / "web" / "components" / "estudio" / "mapa-robe" / "datos-mapa-robe.json"
REPERTORIO = REPO / "web" / "components" / "estudio" / "datos-repertorio.ts"
SALIDA = REPO / "data" / "estudio" / "homenaje" / "prensa" / "zonas"

URL_MAPA = "https://entreinteriores.com/estudios/mapa-de-robe"
URL_ESTUDIO = "https://entreinteriores.com/estudios/repertorio-en-directo-extremoduro-robe"
CORTE_ESTUDIO = "06-10-2026"

# La provincia del mapa y la del estudio se escriben igual (las dos salen de la
# misma normalización), pero se comprueba al cruzar: una que no case se avisa.


def _slug(texto: str) -> str:
    plano = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plano.lower()).strip("-")


def cargar_prov() -> dict:
    texto = REPERTORIO.read_text(encoding="utf-8")
    m = re.search(r"export const PROV: Record<string, Provincia> = (\{.*?\});\n", texto, re.S)
    if not m:
        raise SystemExit("No encuentro PROV en datos-repertorio.ts")
    return json.loads(m.group(1))


def puesto(prov: dict, nombre: str) -> int | None:
    """Puesto de la provincia por conciertos, solo si no empata con otra."""
    if nombre not in prov:
        return None
    n = prov[nombre]["n"]
    mayores = sum(1 for v in prov.values() if v["n"] > n)
    empatadas = sum(1 for v in prov.values() if v["n"] == n)
    return mayores + 1 if empatadas == 1 else None


def construir() -> list[dict]:
    datos = json.loads(MAPA.read_text(encoding="utf-8"))
    prov = cargar_prov()
    nodos = {n["id"]: n for n in datos["nodos"]}
    etapas = {e["n"]: e["nombre"] for e in datos["etapas"]}

    zonas: dict[tuple[str, str], dict] = defaultdict(
        lambda: {"lugares": [], "hitos": set()}
    )
    for p in datos["puntos"]:
        clave = (p["pais"], p["prov"])
        z = zonas[clave]
        z["lugares"].append({
            "lugar": p["lugar"],
            "vivio": bool(p.get("vida")),
            "grabo": bool(p.get("grab")),
            "premio": bool(p.get("premio")),
            "en_letras": p.get("letras") or [],
        })
        z["hitos"].update(p.get("nodos") or [])

    salida = []
    for (pais, provincia), z in zonas.items():
        hitos = [nodos[h] for h in z["hitos"] if h in nodos]
        orden = {n["id"]: i for i, n in enumerate(datos["nodos"])}
        hitos.sort(key=lambda n: orden[n["id"]])
        est = prov.get(provincia) if pais == "España" else None
        salida.append({
            "zona": provincia if pais == "España" else pais,
            "pais": pais,
            "slug": _slug(provincia if pais == "España" else pais),
            "hitos": [
                {"id": n["id"], "fecha": n["f"], "titulo": n["t"], "lugar": n.get("l") or "",
                 "nota": n.get("n") or "", "etapa": etapas.get(n["e"], "")}
                for n in hitos
            ],
            "lugares_mapa": sorted({x["lugar"] for x in z["lugares"]}),
            "vivio_en": sorted({x["lugar"] for x in z["lugares"] if x["vivio"]}),
            "grabo_en": sorted({x["lugar"] for x in z["lugares"] if x["grabo"]}),
            "premios_en": sorted({x["lugar"] for x in z["lugares"] if x["premio"]}),
            "en_sus_letras": sorted({f'{x["lugar"]} («{c}»)' for x in z["lugares"]
                                     for c in x["en_letras"]}),
            "estudio": None if not est else {
                "conciertos": est["n"],
                "puesto": puesto(prov, provincia),
                "ciudades": est["ciudades"],
                "n_ciudades": est["n_ciudades"],
                "primero": est["primer"],
                "ultimo": est["ultimo"],
                "corte": CORTE_ESTUDIO,
                "fuente": "setlist.fm (índice), estudio de Entre Interiores",
            },
        })
    # Lo que más da de sí primero: hitos, luego conciertos.
    salida.sort(key=lambda z: (-len(z["hitos"]), -((z["estudio"] or {}).get("conciertos") or 0)))
    return salida


def markdown(z: dict) -> str:
    lineas = [f"# {z['zona']}", ""]
    lineas.append(f"Mapa: {URL_MAPA}")
    if z["hitos"]:
        lineas += ["", f"## Hitos de su vida aquí ({len(z['hitos'])})", ""]
        for h in z["hitos"]:
            lugar = f" · {h['lugar'].title()}" if h["lugar"] else ""
            lineas.append(f"- **{h['fecha']}** — {h['titulo']}{lugar} ({h['id']}, etapa «{h['etapa']}»)")
            if h["nota"]:
                lineas.append(f"  - {h['nota']}")
    lineas += ["", f"## Lugares en el mapa ({len(z['lugares_mapa'])})", "", ", ".join(z["lugares_mapa"])]
    for titulo, clave in (("Vivió en", "vivio_en"), ("Grabó en", "grabo_en"),
                          ("Premios y homenajes en", "premios_en"), ("En sus letras", "en_sus_letras")):
        if z[clave]:
            lineas.append(f"- {titulo}: {', '.join(z[clave])}")
    e = z["estudio"]
    if e:
        lineas += ["", f"## Conciertos documentados (estudio del repertorio, setlist.fm, a {e['corte']})", ""]
        puesto_txt = f", {e['puesto']}.ª provincia de España" if e["puesto"] and e["puesto"] <= 10 else ""
        lineas.append(f"- {e['conciertos']} conciertos{puesto_txt}, en {e['n_ciudades']} localidades, de {e['primero']} a {e['ultimo']}.")
        lineas.append("- Ciudades con más: " + ", ".join(f"{c['c']} {c['n']}" for c in e["ciudades"]))
        lineas.append(f"- Estudio: {URL_ESTUDIO}")
    return "\n".join(lineas) + "\n"


def main() -> None:
    zonas = construir()
    SALIDA.mkdir(parents=True, exist_ok=True)
    for z in zonas:
        (SALIDA / f"{z['slug']}.md").write_text(markdown(z), encoding="utf-8")
    (SALIDA / "zonas.json").write_text(json.dumps(zonas, ensure_ascii=False, indent=1), encoding="utf-8")
    con_hitos = [z for z in zonas if z["hitos"]]
    print(f"{len(zonas)} zonas · {len(con_hitos)} con hitos · en {SALIDA}")
    sin_estudio = [z["zona"] for z in zonas if z["pais"] == "España" and not z["estudio"]]
    if sin_estudio:
        print("Provincias del mapa sin cifra en el estudio:", ", ".join(sorted(sin_estudio)))


if __name__ == "__main__":
    main()
