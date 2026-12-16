"""«Esta semana en nuestro Instagram»: la sección del boletín que cuenta lo reseñable.

Idea de David (17-12-2026): lo que ha pasado en @entreinterioresrobe, contado con
transparencia y en tono de humor, con enlaces a los posts. Por ejemplo, que dos
miembros de Los Robe corrigieran un post y cómo se arregló. Las semanas sin nada que
contar la sección no sale: no hay fila, o no hay ninguna aprobada.

**Lo escribe Claude y lo aprueba David.** `scripts.blog.ig_semana borrador` guarda el
texto como `borrador` y manda a David un correo con la vista previa exacta y dos
botones. Solo lo `aprobado` entra en el boletín del domingo. Cambiar algo es otro
borrador, que descarta el anterior: lo que se aprueba es un texto concreto.

El texto vive en la BD y no en el repo, que es público. Habla de personas reales y
de conversaciones con ellas, y **lo privado no se cuenta**: ni se cita ni se
parafrasea un mensaje directo.

Formato del cuerpo: párrafos separados por una línea en blanco y enlaces
`[texto](url)`. Nada más, para que el correo lo pinte igual en cualquier cliente.
"""
from __future__ import annotations

import html
import re
from datetime import UTC, datetime, timedelta

VENTANA_DIAS = 8      # lo aprobado hace más no se manda: ya no es «esta semana»
MAX_TITULO = 120
_ENLACE = re.compile(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)")
_URL_SUELTA = re.compile(r"https?://\S+")
_HOSTS = {"instagram.com", "www.instagram.com", "entreinteriores.com",
          "www.entreinteriores.com"}


def _host(url: str) -> str:
    m = re.match(r"https?://([^/?#]+)", url)
    return (m.group(1).lower() if m else "")


def problemas(titulo: str, cuerpo: str) -> list[str]:
    """Lo que impide guardar el borrador. Vacío = se puede mandar a aprobar."""
    out: list[str] = []
    titulo = (titulo or "").strip()
    cuerpo = (cuerpo or "").strip()
    if not titulo:
        out.append("falta el título")
    elif len(titulo) > MAX_TITULO:
        out.append(f"el título pasa de {MAX_TITULO} caracteres")
    if not cuerpo:
        out.append("el cuerpo está vacío")
    texto = f"{titulo}\n{cuerpo}"
    # Reglas de la voz de la casa (voice.py): sin raya larga y nunca «Robe Iniesta».
    if "—" in texto or "–" in texto:
        out.append("lleva raya larga (— o –): la voz de la casa no la usa")
    if re.search(r"\bRobe\s+Iniesta\b", texto, re.I):
        out.append("dice «Robe Iniesta»: es Robe o Roberto Iniesta")
    for _, url in _ENLACE.findall(cuerpo):
        if _host(url) not in _HOSTS:
            out.append(f"enlace fuera de nuestro Instagram y de la web: {url}")
    if _URL_SUELTA.search(_ENLACE.sub("", cuerpo)):
        out.append("hay una URL suelta: los enlaces van como [texto](url)")
    return out


def _segmentos(parrafo: str) -> list[tuple[str, str | None]]:
    """(texto, url) en orden; url None para el texto normal."""
    out: list[tuple[str, str | None]] = []
    pos = 0
    for m in _ENLACE.finditer(parrafo):
        if m.start() > pos:
            out.append((parrafo[pos:m.start()], None))
        out.append((m.group(1), m.group(2)))
        pos = m.end()
    if pos < len(parrafo):
        out.append((parrafo[pos:], None))
    return out


def parrafos(cuerpo: str) -> list[str]:
    return [" ".join(p.split()) for p in re.split(r"\n\s*\n", (cuerpo or "").strip()) if p.strip()]


def parrafos_html(cuerpo: str, color_enlace: str) -> list[str]:
    """Cada párrafo en HTML seguro: el texto escapado y los enlaces como <a>."""
    out = []
    for p in parrafos(cuerpo):
        trozos = []
        for texto, url in _segmentos(p):
            t = html.escape(texto, quote=False)
            if url:
                trozos.append(f'<a href="{html.escape(url)}" style="color:{color_enlace};'
                              f'text-decoration:underline;">{t}</a>')
            else:
                trozos.append(t)
        out.append("".join(trozos))
    return out


def texto_plano(cuerpo: str) -> str:
    """Para la versión de texto del correo: «texto (url)»."""
    return "\n\n".join(_ENLACE.sub(lambda m: f"{m.group(1)} ({m.group(2)})", p)
                       for p in parrafos(cuerpo))


def entra(estado: str, aprobado_at: datetime | None, desde: datetime | None,
          ahora: datetime | None = None) -> bool:
    """¿Entra esta sección en el próximo correo de un suscriptor cuyo último envío
    fue `desde`? Aprobada, después de ese envío y de los últimos VENTANA_DIAS: a
    quien se acaba de suscribir no se le manda la de hace un mes."""
    if estado != "aprobado" or aprobado_at is None:
        return False
    ahora = ahora or datetime.now(UTC)
    if aprobado_at < ahora - timedelta(days=VENTANA_DIAS):
        return False
    return desde is None or aprobado_at > desde


def pendiente(db, desde: datetime | None):
    """La sección aprobada más reciente que le toca a ese suscriptor, o None."""
    from sqlalchemy import select

    from app.db.models import NewsletterIgSemana

    ahora = datetime.now(UTC)
    fila = db.execute(
        select(NewsletterIgSemana)
        .where(NewsletterIgSemana.estado == "aprobado",
               NewsletterIgSemana.aprobado_at >= ahora - timedelta(days=VENTANA_DIAS))
        .order_by(NewsletterIgSemana.aprobado_at.desc()).limit(1)
    ).scalar_one_or_none()
    if fila is None or not entra(fila.estado, fila.aprobado_at, desde, ahora):
        return None
    return fila


def a_dict(fila) -> dict:
    return {"id": fila.id, "titulo": fila.titulo, "cuerpo_md": fila.cuerpo_md}


def correo_de_aprobacion(fila, site_url: str) -> tuple[str, str, str]:
    """(asunto, html, texto) del correo a David: la sección tal cual saldrá y los
    botones. Aprobar no envía nada: la sección espera al boletín del domingo."""
    from app.services.auth import create_ig_semana_token
    from app.services.correo_marco import marco
    from app.services.email import _C_GRANATE, _C_SECUNDARIO, _boton, bloque_ig_semana

    api = f"{site_url}/api/public/ig-semana-action?token="
    aprobar = api + create_ig_semana_token(fila.id, "approve")
    descartar = api + create_ig_semana_token(fila.id, "discard")
    bloque, texto_bloque = bloque_ig_semana(a_dict(fila), arriba=False)
    cuerpo = (
        bloque
        + _boton(aprobar, "Aprobar: sale el domingo", _C_GRANATE)
        + _boton(descartar, "Descartar", _C_SECUNDARIO)
    )
    asunto = f"Para aprobar · Esta semana en nuestro Instagram · {fila.titulo}"
    cuerpo_html = marco(
        cuerpo, titular="Esta semana en nuestro Instagram",
        etiqueta_superior="entre interiores · para aprobar",
        entradilla=("Así saldrá en el boletín del domingo. Si quieres cambiar algo, "
                    "dímelo y te mando otro borrador; este se descartará."),
        site_url=site_url, capas=False,
    )
    texto = (f"Para aprobar: esta semana en nuestro Instagram\n\n{texto_bloque}\n\n"
             f"Aprobar: {aprobar}\nDescartar: {descartar}\n")
    return asunto, cuerpo_html, texto
