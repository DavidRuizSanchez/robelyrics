"""Avisa cuando Google ya ha sacado del índice la biblioteca y el login (08-12-2026).

El 08-12 GSC tenía 87 fichas de `/biblioteca/*` «indexadas aunque bloqueadas por
robots.txt». Se quitaron `/biblioteca/` y `/login` del robots.txt para que Google
pudiera leer su noindex (PR #231). David: cuando estén fuera del índice, se vuelven a
bloquear en robots.txt, login incluido. Este script dice cuándo.

  comprobar  (MAC)  Inspecciona con la URL Inspection API las 87 URLs y /login. Escribe
                    el resultado en --out e imprime «QUEDAN n» (n = las que siguen
                    indexadas). El token de GSC vive en la Mac.
  avisar     (PROD) Manda el correo a ADMIN_EMAIL con el resultado (--resumen).

Lo orquesta infra/local/vigilar_biblioteca.sh (launchd, lunes). Una URL cuenta como
desindexada cuando su coverageState no dice que esté indexada («Excluded by 'noindex'
tag», «Page with redirect», «URL is unknown to Google»…). Si una inspección falla,
cuenta como pendiente: no se avisa con datos a medias.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                    stream=sys.stderr)
logger = logging.getLogger(__name__)

SITE = "https://entreinteriores.com"
LISTA = "biblioteca_desindexado/urls_indexadas_bloqueadas_2026-12-08.txt"
EXTRA = ["/login"]


def _dir_datos() -> Path:
    for p in (Path("/app/data"), Path(__file__).resolve().parents[3] / "data"):
        if p.exists():
            return p
    raise SystemExit("no encuentro data/")


def leer_lista(path: Path) -> list[str]:
    return [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()
            if ln.strip().startswith("/")]


def sigue_indexada(coverage: str | None) -> bool:
    """«Indexed, though blocked by robots.txt», «Submitted and indexed»… sí; «Crawled -
    currently not indexed», «Excluded by 'noindex' tag»… no. Sin dato: sí (pendiente)."""
    if not coverage:
        return True
    c = coverage.lower()
    return "indexed" in c and "not indexed" not in c


def cmd_comprobar(args) -> None:
    from concurrent.futures import ThreadPoolExecutor

    import httpx

    from app.services import gsc_client

    paths = leer_lista(Path(args.lista) if args.lista else _dir_datos() / LISTA) + EXTRA
    token = gsc_client._access_token()  # noqa: SLF001 — mismo token, otro endpoint
    if not token:
        raise SystemExit("sin token de GSC (python -m scripts.seo.gsc_reauth)")

    def una(path: str):
        try:
            r = httpx.post(
                "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect",
                headers={"Authorization": f"Bearer {token}"},
                json={"inspectionUrl": SITE + path, "siteUrl": gsc_client.SITE_URL},
                timeout=90)
            r.raise_for_status()
            idx = r.json().get("inspectionResult", {}).get("indexStatusResult", {})
            return path, {"coverageState": idx.get("coverageState"),
                          "robotsTxtState": idx.get("robotsTxtState"),
                          "indexingState": idx.get("indexingState"),
                          "lastCrawlTime": idx.get("lastCrawlTime")}
        except Exception as exc:  # noqa: BLE001
            logger.warning("inspección de %s falló: %s", path, exc)
            return path, {"error": str(exc)[:200]}

    with ThreadPoolExecutor(max_workers=8) as pool:
        res = dict(pool.map(una, paths))
    quedan = sorted(p for p, i in res.items() if sigue_indexada(i.get("coverageState")))
    salida = {"comprobado": datetime.now(UTC).isoformat(timespec="seconds"),
              "total": len(paths), "quedan": quedan, "urls": res}
    Path(args.out).write_text(json.dumps(salida, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"QUEDAN {len(quedan)}")


def cmd_avisar(args) -> None:
    from app.config import get_settings
    from app.services.email import send_email

    r = json.loads(Path(args.resumen).read_text(encoding="utf-8"))
    to = get_settings().admin_email
    if not to:
        raise SystemExit("sin ADMIN_EMAIL")
    texto = (
        f"Comprobado en GSC el {r['comprobado'][:10]}: de las {r['total']} URLs vigiladas "
        f"(las {r['total'] - 1} de /biblioteca que salían «indexadas aunque bloqueadas por "
        "robots.txt» el 08-12-2026, más /login), ya no queda ninguna indexada.\n\n"
        "Ya se pueden volver a poner /biblioteca/ y /login en el Disallow de "
        "web/app/robots.ts (lo que acordamos el 08-12). Pídeselo a Claude: es un PR del "
        "web y quitar el comentario que explica por qué no estaban.\n"
    )
    send_email(to=to, subject="[Entre Interiores] La biblioteca ya está fuera de Google",
               html="<p>" + texto.replace("\n\n", "</p><p>").replace("\n", "<br>") + "</p>",
               text=texto)
    logger.info("aviso enviado a %s", to)


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("comprobar")
    c.add_argument("--out", required=True)
    c.add_argument("--lista", help="por defecto, data/" + LISTA)
    a = sub.add_parser("avisar")
    a.add_argument("--resumen", required=True)
    args = ap.parse_args()
    {"comprobar": cmd_comprobar, "avisar": cmd_avisar}[args.cmd](args)


if __name__ == "__main__":
    main()
