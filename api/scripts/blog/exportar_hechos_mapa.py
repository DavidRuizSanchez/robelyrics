"""Exporta los momentos del mapa del homenaje a `data/temas/hechos_mapa.md`.

El api no ve `web/` (contextos de build separados) y los temas del blog necesitan esos
hechos, que están verificados (ledger del homenaje). Se corre EN LOCAL cada vez que cambie
`web/components/estudio/mapa-robe/datos-mapa-robe.json`; el test
`test_ideas_temas.test_hechos_mapa_al_dia` avisa si se desincronizan.

    python -m scripts.blog.exportar_hechos_mapa
"""
from __future__ import annotations

import json
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
ORIGEN = RAIZ / "web" / "components" / "estudio" / "mapa-robe" / "datos-mapa-robe.json"
DESTINO = RAIZ / "data" / "temas" / "hechos_mapa.md"


def lineas(datos: dict) -> list[str]:
    out = []
    for n in datos["nodos"]:
        lugar = f" ({n['l'].title()})" if n.get("l") else ""
        nota = f" {n['n']}" if n.get("n") else ""
        out.append(f"- {n['f'].capitalize()}: {n['t']}{lugar}.{nota}".replace("..", "."))
    return out


def main() -> None:
    datos = json.loads(ORIGEN.read_text(encoding="utf-8"))
    cabecera = ("# Hechos del mapa del homenaje\n\n"
                "Generado por scripts/blog/exportar_hechos_mapa.py. No editar a mano.\n\n")
    DESTINO.parent.mkdir(parents=True, exist_ok=True)
    DESTINO.write_text(cabecera + "\n".join(lineas(datos)) + "\n", encoding="utf-8")
    print(f"{len(datos['nodos'])} momentos → {DESTINO}")


if __name__ == "__main__":
    main()
