"""Rastreo propio de la web, tipo Screaming Frog (02-12-2026).

Recorre la web desde la portada siguiendo enlaces internos y guarda en `crawl_pages`
profundidad, enlaces entrantes, estado y redirecciones. Va contra el Next interno
(`--base http://web:3000`), sin Cloudflare: no cuenta en los logs ni gasta caché.

  python -m scripts.accesos.rastrear --base http://web:3000
"""
from __future__ import annotations

import argparse
import logging
import os
from datetime import UTC, datetime

import httpx

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default=os.environ.get("MONITOR_BASE_URL", "").strip()
                    or "https://entreinteriores.com")
    ap.add_argument("--maximo", type=int, default=3000)
    ap.add_argument("--sitemap", help="URL del sitemap (por defecto, <base>/sitemap.xml)")
    args = ap.parse_args()

    from app.db.models import CrawlPage
    from app.db.session import SessionLocal
    from app.services.accesos import rastreo

    with httpx.Client(timeout=30, follow_redirects=False,
                      headers={"User-Agent": rastreo.USER_AGENT}) as client:
        r = client.get(args.sitemap or args.base.rstrip("/") + "/sitemap.xml", timeout=120,
                       follow_redirects=True)
        r.raise_for_status()
        sitemap = rastreo.sitemap_paths(r.text)
        if not sitemap:
            raise SystemExit("sitemap vacío: no se toca nada")
        paginas = rastreo.rastrear(client, args.base, sitemap, maximo=args.maximo)

    ahora = datetime.now(UTC)
    with SessionLocal() as db:
        db.query(CrawlPage).delete()
        db.add_all(CrawlPage(
            path=p.path[:1000], depth=p.depth, status=p.status,
            redirect_to=(p.redirect_to or None) and p.redirect_to[:1000], noindex=p.noindex,
            in_sitemap=p.in_sitemap, inlinks=len(p.inlinks), inlinks_main=len(p.inlinks_main),
            ejemplo_origen=min(p.inlinks)[:1000] if p.inlinks else None, crawled_at=ahora,
        ) for p in paginas.values())
        db.commit()
    huerfanas = sum(1 for p in paginas.values() if p.in_sitemap and not p.inlinks and p.path != "/")
    no200 = sum(1 for p in paginas.values() if p.inlinks and p.status and p.status != 200)
    logger.info("rastreadas %d (sitemap %d) · huérfanas %d · enlazadas que no dan 200: %d",
                len(paginas), len(sitemap), huerfanas, no200)


if __name__ == "__main__":
    main()
