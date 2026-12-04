"""Email semanal al admin con el banco de propuestas editoriales.

Lista TODAS las propuestas en estado `proposed`, agrupadas:
  - ACTUALIDAD: noticias, efemérides de Robe, aniversarios de discos.
  - REPOSITORIO: evergreens y spotlights (fondo de armario).

Programar se hace desde el panel unificado /biblioteca/admin/blog (tope
`WEEKLY_CAP`/semana). Ojo: /biblioteca/admin/calendario es un redirect.

Desde el 19-10-2026 cada tema de fondo trae el análisis «¿ampliar o contenido
nuevo?» (`content_placement`) y botones de un clic: uno por página que se puede
ampliar, «contenido nuevo» y «rechazar». Un correo no admite un desplegable
fiable, así que el selector son esos botones. Ninguno publica: fusionar solo
PREPARA el borrador, que llega en otro correo con el antes/después.

Cron: lunes, después del scraper.

Uso:
    python -m scripts.blog.notify_proposals
    python -m scripts.blog.notify_proposals --dry-run
"""
from __future__ import annotations

import argparse
import logging
import os

from app.db.models import ContentProposal
from app.db.session import SessionLocal
from app.services.publishing import WEEKLY_CAP

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

ACTUALIDAD_KINDS = ("news", "anniversary", "album-anniversary")
KIND_LABEL = {
    "news": "Noticia",
    "anniversary": "Efeméride de Robe",
    "album-anniversary": "Aniversario de disco",
    "spotlight": "Análisis de canción",
    "evergreen": "Tema de fondo",
}


def _accion_url(p: ContentProposal, action: str, target: str | None = None,
                keywords: list[str] | None = None) -> str:
    from app.config import get_settings
    from app.services.auth import create_proposal_action_token

    token = create_proposal_action_token(p.id, action, target=target, keywords=keywords)
    return f"{get_settings().site_url.rstrip('/')}/api/public/proposal-action?token={token}"


def _boton(url: str, label: str, *, principal: bool) -> str:
    # Legible en cualquier cliente (19-11-2026, David no podía leer el correo): el principal
    # relleno con texto oscuro en negrita; el secundario, borde y texto claros sólidos.
    if principal:
        estilo = "background:#e85050;border:1px solid #e85050;color:#0d0b0a;font-weight:bold;"
    else:
        estilo = "background:transparent;border:1px solid #c9bfae;color:#f4eee3;"
    return (f'<a href="{url}" style="display:inline-block;padding:8px 12px;margin:6px 6px 0 0;'
            f'{estilo}text-decoration:none;'
            f"font-family:Arial,Helvetica,sans-serif;font-size:13px;letter-spacing:0.5px;"
            f'">{label}</a>')


def _placement_html(p: ContentProposal, admin_url: str = "") -> str:
    """Un bloque por grupo de keywords: su destino, su evidencia y sus botones.

    Cada keyword va a SU página (borrador #40: «necesito droga y amor» acabó en
    /extremoduro). Un correo no admite conmutadores fiables, así que desactivar
    keywords se hace en el panel: cada propuesta lleva el enlace.
    """
    if not p.placement:
        return ""
    from html import escape

    from app.services import content_placement as cp

    mono = "font-family:Arial,Helvetica,sans-serif;"
    bloques = []
    for g in cp.grupos(p.placement):
        kws = g.get("keywords") or []
        botones = []
        for opt in cp.selector_options(g):
            if opt["value"] in ("new", "skip"):
                continue
            label = escape(opt["label"]) + (" ★" if opt.get("recommended") else "")
            botones.append(_boton(_accion_url(p, "merge", opt["value"], kws), label,
                                  principal=bool(opt.get("recommended"))))
        evid = escape(" ".join((g.get("reasons") or [])[:2])[:400])
        # «cubierto» siempre trae confianza alta (la fuerza el reparto): no informa.
        conf = ("" if g.get("decision") == "cubierto"
                else f' <span style="color:#e85050;">· seguridad '
                     f'{escape(g.get("confidence") or "")}</span>')
        bloques.append(
            f'<div style="margin:10px 0 0;padding:8px 0 0;border-top:1px solid '
            f'#3b342e;">'
            f'<p style="{mono}font-size:12px;color:#c9bfae;margin:0;">'
            f'{escape(" · ".join(kws))}</p>'
            # La frase de `headline` se lee como frase: sin mayúsculas ni tracking.
            f'<p style="font-family:Georgia,serif;font-size:16px;color:#f4eee3;'
            f'margin:4px 0 2px;line-height:1.45;">{escape(cp.headline(g))}{conf}</p>'
            f'<p style="font-family:Georgia,serif;font-size:13px;color:#d4cbbb;'
            f'margin:0;line-height:1.5;">{evid}</p>'
            f'<p style="margin:2px 0 0;">{"".join(botones)}</p></div>'
        )
    pie = [_boton(_accion_url(p, "new"), "aprobar lo que quede como contenido nuevo",
                  principal=False),
           _boton(_accion_url(p, "discard"), "rechazar", principal=False)]
    if admin_url:
        pie.append(_boton(admin_url, "ajustar keywords en el panel →", principal=False))
    return "".join(bloques) + f'<p style="margin:8px 0 0;">{"".join(pie)}</p>'


def _render(actualidad: list, repositorio: list, admin_url: str,
            temas: list | None = None) -> tuple[str, str]:
    temas = temas or []
    def _item_html(p: ContentProposal) -> str:
        angle = (
            f'<p style="font-family:Georgia,serif;font-style:italic;font-size:15px;'
            f'color:#ddd5c7;margin:4px 0 0;line-height:1.5;">{p.angle}</p>'
            if p.angle else ""
        )
        kw_html = ""
        activas = [k for k in (p.keywords or []) if not k.get("excluded")]
        kws = sorted(activas, key=lambda k: -(k.get("volume") or 0))[:6]
        if kws:
            total = sum(int(k.get("volume") or 0) for k in activas)
            chips = " ".join(
                f'<span style="font-family:Arial,Helvetica,sans-serif;font-size:12px;'
                f'color:#d4cbbb;border:1px solid #5c544b;'
                f'padding:1px 5px;">{k.get("keyword")} '
                f'<b style="color:#e85050;">{k.get("volume") or 0}</b></span>'
                for k in kws
            )
            kw_html = (
                f'<p style="font-family:Arial,Helvetica,sans-serif;font-size:12px;'
                f'color:#bfb5a3;margin:8px 0 4px;">'
                f'KEYWORDS · {total} búsquedas/mes</p><p style="margin:0;line-height:1.9;">'
                f'{chips}</p>'
            )
        return (
            f'<li style="margin:0 0 14px;padding:12px 14px;'
            f'background:#191512;border-left:3px solid #e85050;">'
            f'<p style="font-family:Arial,Helvetica,sans-serif;font-size:12px;'
            f'letter-spacing:1px;text-transform:uppercase;font-weight:bold;color:#c9bfae;'
            f'margin:0 0 4px;">{KIND_LABEL.get(p.kind, p.kind)}</p>'
            f'<p style="font-family:Georgia,serif;font-size:16px;color:#f4eee3;'
            f'margin:0;font-weight:bold;">{p.title}</p>{angle}{kw_html}'
            f'{_placement_html(p, admin_url)}</li>'
        )

    def _section(titulo: str, items: list) -> str:
        if not items:
            return ""
        lis = "".join(_item_html(p) for p in items)
        return (
            f'<p style="font-family:Arial,Helvetica,sans-serif;font-size:13px;'
            f'letter-spacing:1.5px;text-transform:uppercase;font-weight:bold;color:#e85050;'
            f'margin:24px 0 10px;">{titulo} ({len(items)})</p>'
            f'<ul style="list-style:none;padding:0;margin:0;">{lis}</ul>'
        )

    n = len(actualidad) + len(repositorio) + len(temas)
    html = f"""\
<!doctype html>
<html lang="es">
<body style="margin:0;padding:32px;background:#0d0b0a;color:#f4eee3;font-family:Georgia,serif;">
  <div style="max-width:640px;margin:0 auto;padding:32px;border:1px solid #3b342e;background:#141110;">
    <p style="font-family:Arial,Helvetica,sans-serif;font-size:12px;letter-spacing:1.5px;text-transform:uppercase;font-weight:bold;color:#e85050;margin:0 0 12px;">
      entre interiores · banco de propuestas
    </p>
    <h1 style="font-family:Georgia,serif;font-size:25px;color:#f4eee3;margin:0 0 8px;line-height:1.2;">
      {n} propuesta{'s' if n != 1 else ''} esperando en el banco
    </h1>
    <p style="font-family:Georgia,serif;font-style:italic;color:#d4cbbb;font-size:16px;margin:0 0 8px;line-height:1.6;">
      Entra al panel del blog y programa las que quieras. Máximo {WEEKLY_CAP} por semana.
      Lo que no programes se queda en el banco para más adelante.
    </p>
    {_section("Actualidad", actualidad)}
    {_section("Temas nuevos con material", temas)}
    {_section("Repositorio de fondo", repositorio)}
    <div style="margin:32px 0 0;padding:18px 0 0;border-top:1px solid #3b342e;text-align:center;">
      <a href="{admin_url}" style="display:inline-block;padding:14px 28px;border:1px solid #e85050;background:#e85050;color:#0d0b0a;text-decoration:none;font-family:Arial,Helvetica,sans-serif;font-size:14px;letter-spacing:1px;text-transform:uppercase;font-weight:bold;">
        abrir el panel del blog
      </a>
    </div>
  </div>
</body>
</html>"""

    text_lines = [f"{n} propuestas en el banco editorial.", ""]
    for label, items in (("ACTUALIDAD", actualidad), ("TEMAS NUEVOS", temas),
                         ("REPOSITORIO", repositorio)):
        if not items:
            continue
        text_lines.append(f"== {label} ({len(items)}) ==")
        for p in items:
            text_lines.append(f"· [{KIND_LABEL.get(p.kind, p.kind)}] {p.title}")
            if p.placement:
                from app.services import content_placement as cp

                for g in cp.grupos(p.placement):
                    text_lines.append(f"    [{', '.join(g.get('keywords') or [])}] → "
                                      f"{cp.headline(g)} ({g.get('confidence')})")
        text_lines.append("")
    text_lines.append(f"Programar en: {admin_url}")
    return html, "\n".join(text_lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    with SessionLocal() as db:
        proposed = (
            db.query(ContentProposal)
            .filter(ContentProposal.status == "proposed")
            .order_by(ContentProposal.created_at.desc())
            .all()
        )
        actualidad = [p for p in proposed if p.kind in ACTUALIDAD_KINDS]
        # Los temas nuevos (`ideas_temas`) van aparte: son posts que llenan un día, no
        # ampliaciones, y pasaron la puerta de material (04-12-2026).
        temas = [p for p in proposed if p.source_type == "tema"]
        repositorio = [p for p in proposed
                       if p.kind not in ACTUALIDAD_KINDS and p.source_type != "tema"]
        logger.info(
            "Propuestas en banco: %d actualidad, %d repositorio",
            len(actualidad), len(repositorio),
        )

        if not proposed:
            logger.info("Banco vacío, no se envía email")
            return

        site = os.environ.get("SITE_URL", "https://entreinteriores.com").rstrip("/")
        admin_url = f"{site}/biblioteca/admin/blog"
        html, text = _render(actualidad, repositorio, admin_url, temas)

        if args.dry_run:
            print(text)
            return

        admin_email = os.environ.get("ADMIN_EMAIL")
        if not admin_email:
            logger.warning("ADMIN_EMAIL no configurado, no se envía")
            return
        from app.services.email import EmailError, send_email
        try:
            send_email(
                to=admin_email,
                subject=f"📋 {len(proposed)} propuestas en el banco editorial",
                html=html,
                text=text,
            )
            logger.info("Email de propuestas enviado a %s", admin_email)
        except EmailError as e:
            logger.error("Fallo al enviar email: %s", e)


if __name__ == "__main__":
    main()
