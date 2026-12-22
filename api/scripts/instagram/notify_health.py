"""Aviso al admin cuando Instagram deja de publicar.

El 24-ago-2026 Meta restringió la cuenta y la publicación se paró. Nadie se
enteró hasta el 4 de septiembre, once días después, porque NADA vigilaba esto:
`publish_next` termina con `sys.exit(1)` cuando falla, pero ese código lo
recogía el cron y lo tiraba a un log de 8 MB que no lee nadie.

Va aparte del digest de las 09:15 (`scripts.notify_review`) a propósito: aquel
corta en seco si no hay erratas ni posts por revisar, así que una caída de IG en
una semana tranquila habría quedado silenciada — exactamente el fallo que esto
viene a cerrar. Lo que sí se reutiliza es su maquinaria: `send_email` y la firma
anti-spam en `notification_digests`.

Cuatro motivos para sonar, de más grave a menos:
  1. La publicación está parada ahora mismo (cortacircuitos abierto). El motivo
     lo redacta `publicacion_bloqueada` y distingue el bloqueo de cuenta de una
     racha de fallos con el mismo código.
  2. Llevamos ALERT_STALE_H sin publicar TENIENDO material. Este es el detector
     que no depende de reconocer ningún código: cubre el cron muerto, docker
     caído, Cloudinary y cualquier bug futuro.
  3. Hay posts que agotaron sus intentos y ya no volverán solos.
  4. La cola está vacía (leve: no es una avería, es que falta material).

Silencio por defecto. La firma lleva la sequía por TRAMOS (2/4/7/14/30 días), no
en horas: si no cambia nada no hay correo diario, pero al empeorar vuelve a sonar.

Uso:
  python -m scripts.instagram.notify_health
  python -m scripts.instagram.notify_health --dry-run
  python -m scripts.instagram.notify_health --force
"""
from __future__ import annotations

import argparse
import hashlib
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.config import get_settings
from app.db.models import InstagramPostEvidence, InstagramQueueItem, NotificationDigest
from app.db.session import SessionLocal
from app.services.instagram import config, publisher

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

_SITE = "https://entreinteriores.com"
_KIND = "instagram_health"
# Un retenido avisa UNA vez. Hasta el 22-12-2026 la firma llevaba la LISTA de
# retenidos y cada post nuevo cambiaba la lista: el correo volvía a contar los
# de días anteriores (#684 y #685 el 19, el 20 y el 22). Ahora cada aviso deja
# una fila por post y motivo, y solo se cuenta lo que no tiene fila.
_KIND_RETENIDO = "instagram_retenido"

# Cada cuánto se repite un aviso que no ha cambiado. Más corto que el del digest
# editorial (14 días): esto es una avería, no una tarea que pueda esperar.
REMINDER_DAYS = 3

# Tramos de sequía para la firma. Sin ellos el correo saldría cada día (las horas
# cambian siempre); con ellos suena al entrar en cada escalón.
TRAMOS_DIAS = (2, 4, 7, 14, 30)


def _tramo(dias: float) -> int:
    """El escalón de sequía en el que estamos."""
    escalon = 0
    for t in TRAMOS_DIAS:
        if dias >= t:
            escalon = t
    return escalon


def _motivos_de_retencion(db, ids: list[int]) -> dict[int, str]:
    """Por qué está retenido cada item que no trae `error`.

    El gate final deja su motivo en `error`, pero una guarda que pide revisión
    al preparar (p. ej. «menciona el fallecimiento de Robe») lo deja en los
    avisos de la evidencia, y el correo decía solo «pide revisión» (#572,
    26-11-2026). Se enseñan los avisos que retienen; los informativos no.
    """
    if not ids:
        return {}
    filas = db.execute(
        select(InstagramPostEvidence.item_id, InstagramPostEvidence.avisos).where(
            InstagramPostEvidence.item_id.in_(ids)
        )
    ).all()
    motivos = {}
    for item_id, avisos in filas:
        retienen = [
            a for a in (avisos or []) if a and not publisher.es_aviso_informativo(a)
        ]
        if retienen:
            motivos[int(item_id)] = " · ".join(retienen)
    return motivos


def _clave_retenido(item_id: int, motivo: str) -> str:
    """Post y motivo: si se rehace y se retiene por OTRA cosa, se vuelve a avisar."""
    huella = hashlib.sha256((motivo or "").encode()).hexdigest()[:16]
    return f"{item_id}:{huella}"


def _recorta(texto: str, tope: int) -> str:
    """Recorta por palabra, con «…», para que un título no acabe en «cantante de»."""
    texto = (texto or "").strip()
    if len(texto) <= tope:
        return texto
    corte = texto[: tope - 1].rsplit(" ", 1)[0].rstrip(" ,;:·—-")
    return f"{corte}…"


def _gather(db) -> dict:
    ahora = datetime.now(UTC)
    bloqueado, motivo, desde = publisher.publicacion_bloqueada(db)

    ultimo = db.execute(
        select(func.max(InstagramQueueItem.published_at)).where(
            InstagramQueueItem.status == "published"
        )
    ).scalar_one_or_none()
    if ultimo is not None and ultimo.tzinfo is None:
        ultimo = ultimo.replace(tzinfo=UTC)
    if ultimo is None:
        # Nunca se publicó nada: el suelo es el item más antiguo de la cola, o
        # ahora mismo si la cola está vacía. Sin esto, una instalación nueva no
        # avisaría jamás porque `horas_sin_publicar` sería infinito o nulo.
        ultimo = db.execute(
            select(func.min(InstagramQueueItem.created_at))
        ).scalar_one_or_none()
        if ultimo is not None and ultimo.tzinfo is None:
            ultimo = ultimo.replace(tzinfo=UTC)
    horas = (ahora - ultimo).total_seconds() / 3600 if ultimo else 0.0

    publicables = db.execute(
        select(func.count(InstagramQueueItem.id)).where(publisher._publicable())
    ).scalar_one()

    condenados = db.execute(
        select(func.count(InstagramQueueItem.id)).where(
            InstagramQueueItem.status == "failed",
            InstagramQueueItem.attempts >= config.MAX_PUBLISH_ATTEMPTS,
        )
    ).scalar_one()

    codigos = db.execute(
        select(InstagramQueueItem.error_code, func.count(InstagramQueueItem.id))
        .where(
            InstagramQueueItem.status == "failed",
            InstagramQueueItem.error_code.is_not(None),
        )
        .group_by(InstagramQueueItem.error_code)
        .order_by(func.count(InstagramQueueItem.id).desc())
        .limit(5)
    ).all()

    # Retenidos: lo que el gate final (o una guarda) sacó de la cola hasta que lo
    # mire una persona. No sale solo, así que si nadie avisa se queda ahí.
    retenidos = db.execute(
        select(InstagramQueueItem.id, InstagramQueueItem.title, InstagramQueueItem.error)
        .where(
            InstagramQueueItem.needs_human.is_(True),
            InstagramQueueItem.status.in_(("pending", "prepared", "failed")),
        )
        .order_by(InstagramQueueItem.id)
    ).all()
    motivos = _motivos_de_retencion(db, [int(i) for i, _t, e in retenidos if not e])

    # Cuánto de lo publicado esta semana lleva arte IA. Se cuenta solo lo que
    # tiene el origen registrado (desde el 09-11-2026).
    desde_semana = ahora - timedelta(days=7)
    origenes = db.execute(
        select(InstagramQueueItem.image_origin, func.count(InstagramQueueItem.id))
        .where(
            InstagramQueueItem.status == "published",
            InstagramQueueItem.published_at >= desde_semana,
            InstagramQueueItem.image_origin.is_not(None),
        )
        .group_by(InstagramQueueItem.image_origin)
    ).all()
    con_origen = sum(n for _o, n in origenes)
    con_ia = sum(n for o, n in origenes if o == "ia")

    todos = [
        (int(i), t or "", e or motivos.get(int(i), "")) for i, t, e in retenidos
    ]
    claves = {_clave_retenido(i, m) for i, _t, m in todos}
    avisados = set(
        db.execute(
            select(NotificationDigest.signature).where(
                NotificationDigest.kind == _KIND_RETENIDO,
                NotificationDigest.signature.in_(claves or {""}),
            )
        ).scalars()
    )

    return {
        "ia_semana": (con_ia, con_origen),
        # Los que aún no se han contado en un correo. Los ya avisados siguen
        # esperando, pero no hacen sonar otro correo.
        "retenidos": [r for r in todos if _clave_retenido(r[0], r[2]) not in avisados],
        "retenidos_conocidos": [r for r in todos if _clave_retenido(r[0], r[2]) in avisados],
        "bloqueado": bloqueado,
        "motivo": motivo,
        "desde": desde,
        "ultimo": ultimo,
        "horas_sin_publicar": horas,
        "publicables": int(publicables),
        "condenados": int(condenados),
        "codigos": [(c or "-", int(n)) for c, n in codigos],
    }


def _problemas(data: dict) -> list[str]:
    """Qué está mal, en cristiano. Vacío = todo bien y no hay correo."""
    fuera = []
    if data["bloqueado"]:
        # El motivo viene ya redactado desde `publicacion_bloqueada`: dice
        # "Meta está bloqueando" solo cuando eso es lo que se sabe. Prefijarlo
        # aquí a ciegas convertía un fallo de descarga en una acusación falsa.
        fuera.append(data["motivo"])
    if (
        data["horas_sin_publicar"] >= config.ALERT_STALE_H
        and data["publicables"] > 0
    ):
        fuera.append(
            f"{data['horas_sin_publicar'] / 24:.1f} días sin publicar teniendo "
            f"{data['publicables']} post(s) listos"
        )
    if data["condenados"]:
        fuera.append(
            f"{data['condenados']} post(s) agotaron sus intentos y ya no vuelven solos"
        )
    if data["publicables"] == 0 and not data["bloqueado"]:
        fuera.append("la cola está vacía: no hay nada que publicar")
    con_ia, con_origen = data.get("ia_semana", (0, 0))
    if con_origen >= 4 and con_ia * 2 > con_origen:
        # Más de la mitad con arte IA: algo en la cadena de fotos se ha roto
        # (un CDN que no responde, la visión caída). La IA es el último recurso.
        fuera.append(
            f"{con_ia} de {con_origen} posts de esta semana han salido con arte IA: "
            f"revisa por qué no se encuentran portadas ni fotos"
        )
    for item_id, titulo, error in data.get("retenidos", []):
        fuera.append(
            f"#{item_id} «{_recorta(titulo, 90)}» está retenido y no saldrá hasta "
            f"que lo revises en el panel. Motivo: "
            f"{_recorta(error, 300) or 'pide revisión (sin motivo registrado)'}"
        )
    return fuera


def _asunto(data: dict, problemas: list[str]) -> str:
    """Lo primero que se lee. Si lo único es un retenido, el motivo, no el título."""
    retenidos = data.get("retenidos") or []
    if retenidos and problemas and problemas[0].startswith(f"#{retenidos[0][0]} "):
        item_id, _titulo, motivo = retenidos[0]
        extra = f" (y {len(retenidos) - 1} más)" if len(retenidos) > 1 else ""
        return _recorta(
            f"#{item_id} retenido{extra}: {motivo or 'pide revisión'}", 90
        )
    return _recorta(problemas[0], 90)


def _signature(data: dict) -> str:
    partes = [
        "b:" + (data["motivo"] or "-" if data["bloqueado"] else "-"),
        f"t:{_tramo(data['horas_sin_publicar'] / 24)}",
        f"c:{data['condenados']}",
        f"v:{int(data['publicables'] == 0)}",
        # Sin los retenidos: van aparte (`_KIND_RETENIDO`) y cada uno suena una vez.
        "ia:" + str(int(data.get("ia_semana", (0, 0))[0] * 2
                        > data.get("ia_semana", (0, 0))[1] >= 4)),
    ]
    return hashlib.sha256("|".join(partes).encode()).hexdigest()[:64]


def _should_send(db, problemas: list[str], signature: str) -> tuple[bool, str]:
    if not problemas:
        return False, "Instagram va bien"
    last = db.execute(
        select(NotificationDigest)
        .where(NotificationDigest.kind == _KIND)
        .order_by(NotificationDigest.sent_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if last is None:
        return True, "primer aviso"
    if last.signature != signature:
        return True, "ha cambiado algo"
    sent_at = last.sent_at
    if sent_at.tzinfo is None:
        sent_at = sent_at.replace(tzinfo=UTC)
    edad = datetime.now(UTC) - sent_at
    if edad >= timedelta(days=REMINDER_DAYS):
        return True, f"recordatorio ({edad.days} días sin avisar)"
    return False, "lo mismo que el último aviso"


def _build_html(data: dict, problemas: list[str]) -> str:
    fecha = data["ultimo"].strftime("%d-%m-%Y %H:%M UTC") if data["ultimo"] else "nunca"
    p = ["<ul style='line-height:1.7;margin:0 0 16px;padding:0 0 0 20px'>"]
    p += [f"<li>{x}</li>" for x in problemas]
    p.append("</ul>")
    conocidos = data.get("retenidos_conocidos") or []
    if conocidos:
        ids = ", ".join(f"#{i}" for i, _t, _m in conocidos)
        p.append(
            f"<p style='color:#9a8f80'>Y {len(conocidos)} retenido(s) que ya te "
            f"conté siguen esperando: {ids}.</p>"
        )
    p.append(
        f"<p style='color:#9a8f80'>Última publicación: <b>{fecha}</b> · "
        f"en cola: <b>{data['publicables']}</b> · "
        f"sin intentos: <b>{data['condenados']}</b></p>"
    )
    if data["codigos"]:
        filas = "".join(
            f"<tr><td style='padding:2px 12px 2px 0'><code>{c}</code></td>"
            f"<td>{n}</td></tr>"
            for c, n in data["codigos"]
        )
        p.append(
            "<p style='color:#9a8f80'>Códigos de error en la cola:</p>"
            f"<table style='color:#ede4d3'>{filas}</table>"
        )
    if data["bloqueado"] and (data["motivo"] or "").startswith("25/2207050"):
        p.append(
            "<p style='background:#2a1414;padding:12px;border-left:3px solid #a83a3a'>"
            "<b>Esto lo tienes que resolver tú, no se arregla solo.</b><br>"
            "Meta ha restringido la cuenta. Entra en "
            "<a style='color:#a83a3a' href='https://www.instagram.com/'>instagram.com</a> "
            "<b>desde el navegador</b> con @entreinterioresrobe y completa lo que "
            "pida (Estado de la cuenta / verificación de identidad). Mientras tanto "
            "el sistema no gasta nada: ha dejado de subir imágenes y de crear "
            "publicaciones que Meta iba a rechazar.</p>"
        )
    if data["condenados"]:
        p.append(
            "<p style='color:#9a8f80'>Para devolver a la cola lo recuperable y "
            "descartar lo caducado:<br>"
            "<code style='color:#ede4d3'>python -m scripts.instagram.recover_failed "
            "--dry-run</code></p>"
        )
    p.append(
        f"<p><a style='color:#a83a3a' href='{_SITE}/biblioteca/admin/instagram'>"
        "Abrir el panel de Instagram</a></p>"
    )
    from app.services.correo_marco import marco

    return marco(
        "".join(p),
        titular="Instagram · algo va mal",
        etiqueta_superior="entre interiores · instagram",
        preheader="; ".join(problemas)[:140],
    )


def main() -> None:
    ap = argparse.ArgumentParser(description="Aviso de salud del pipeline de Instagram.")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="manda aunque no haya novedad")
    args = ap.parse_args()

    to = get_settings().admin_email
    if not to:
        logger.warning("Sin ADMIN_EMAIL configurado; no se envía.")
        return

    db = SessionLocal()
    try:
        data = _gather(db)
        problemas = _problemas(data)
        signature = _signature(data)
        send, why = _should_send(db, problemas, signature)
        if data["retenidos"] and not send:
            send, why = True, "retenido nuevo"
        logger.info(
            "IG: %.1f h sin publicar · %d en cola · %d sin intentos · bloqueado=%s",
            data["horas_sin_publicar"], data["publicables"], data["condenados"],
            data["bloqueado"],
        )
        if not send and not args.force:
            logger.info("No se envía aviso: %s.", why)
            return
        if not problemas:
            problemas = ["(sin problemas; enviado con --force)"]

        subject = f"[Entre Interiores] Instagram: {_asunto(data, problemas)}"
        html = _build_html(data, problemas)
        if args.dry_run:
            logger.info("(dry-run) enviaría a %s (%s): %s", to, why, subject)
            for x in problemas:
                logger.info("  · %s", x)
            return

        from app.services.email import send_email

        mid = send_email(to, subject, html)
        ahora = datetime.now(UTC)
        db.add(NotificationDigest(kind=_KIND, signature=signature, sent_at=ahora))
        for item_id, _titulo, motivo in data["retenidos"]:
            db.add(NotificationDigest(
                kind=_KIND_RETENIDO, signature=_clave_retenido(item_id, motivo),
                sent_at=ahora,
            ))
        db.commit()
        logger.info("Aviso enviado a %s (%s, id=%s)", to, why, mid)
    finally:
        db.close()


if __name__ == "__main__":
    main()
