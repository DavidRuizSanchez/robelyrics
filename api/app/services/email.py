"""Servicio de envío de emails. Dos backends:

  1. SMTP genérico (compatible con Gmail vía app-password). Es la opción
     recomendada para uso personal, sin necesidad de dominio. Si SMTP_HOST,
     SMTP_USER y SMTP_PASSWORD están configurados, se usa este.

  2. Resend (preferido en producción con dominio verificado). Si solo está
     RESEND_API_KEY, se usa éste.

Si ninguno está configurado, las funciones loguean por stderr en lugar de
enviar — útil para desarrollo sin claves.
"""
from __future__ import annotations

import smtplib
import sys
from email.message import EmailMessage
from html import escape as html_escape

import httpx

from app.config import get_settings
from app.services.correo_marco import (
    C_ACENTO,
    C_FONDO,
    C_GRANATE,
    C_LINEA,
    C_OCRE,
    C_PAPEL,
    C_PIE,
    C_RESUMEN,
    C_SECUNDARIO,
    C_TARJETA,
    boton,
    marco,
)

RESEND_API_URL = "https://api.resend.com/emails"


def _site_url() -> str:
    """URL pública absoluta del site, usada para que los emails enlacen a
    imágenes y rutas accesibles desde cualquier cliente de email."""
    import os
    return os.environ.get("SITE_URL", "https://entreinteriores.com").rstrip("/")


class EmailError(Exception):
    pass


def send_email(to: str, subject: str, html: str, text: str | None = None) -> str | None:
    """Envía un email. Devuelve un identificador (Message-ID o id de Resend),
    o None si solo se logueó en stderr.

    Selecciona backend según configuración: SMTP > Resend > log.
    """
    settings = get_settings()

    if settings.smtp_host and settings.smtp_user and settings.smtp_password:
        return _send_smtp(settings, to, subject, html, text)

    if settings.resend_api_key:
        return _send_resend(settings, to, subject, html, text)

    print(
        f"[email:dev] sin SMTP_* ni RESEND_API_KEY; loggeando · to={to} subject={subject!r}",
        file=sys.stderr,
    )
    print(f"[email:dev] body html → {html[:300]}...", file=sys.stderr)
    return None


def _send_smtp(settings, to: str, subject: str, html: str, text: str | None) -> str:
    msg = EmailMessage()
    from_addr = settings.smtp_from or settings.smtp_user
    msg["Subject"] = subject
    msg["From"] = f"{settings.smtp_from_name} <{from_addr}>"
    msg["To"] = to
    msg.set_content(text or "Confirma tu email visitando el enlace.")
    msg.add_alternative(html, subtype="html")

    try:
        # Gmail (587) y la mayoría de proveedores: STARTTLS.
        # Para puerto 465 (SMTPS) usaríamos SMTP_SSL — no contemplado de momento
        # porque app-password de Gmail funciona perfectamente con 587.
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as s:
            s.ehlo()
            s.starttls()
            s.ehlo()
            s.login(settings.smtp_user, settings.smtp_password)
            s.send_message(msg)
    except (smtplib.SMTPException, OSError) as e:
        raise EmailError(f"smtp error: {type(e).__name__}: {e}") from e

    return msg["Message-ID"] or "smtp-sent"


def _send_resend(settings, to: str, subject: str, html: str, text: str | None) -> str:
    payload = {
        "from": settings.resend_from_email,
        "to": [to],
        "subject": subject,
        "html": html,
    }
    if text:
        payload["text"] = text

    try:
        with httpx.Client(timeout=10) as client:
            r = client.post(
                RESEND_API_URL,
                headers={
                    "Authorization": f"Bearer {settings.resend_api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
    except httpx.HTTPError as e:
        raise EmailError(f"resend http error: {e}") from e

    if r.status_code >= 400:
        raise EmailError(f"resend {r.status_code}: {r.text[:300]}")

    return r.json().get("id", "resend-sent")


def _parrafos(*textos: str) -> str:
    return "".join(
        f'<p style="margin:0 0 14px;font-family:Georgia,serif;font-size:17px;'
        f'line-height:27px;color:{_C_RESUMEN};">{t}</p>'
        for t in textos
    )


def _aviso(texto: str) -> str:
    return (
        f'<p style="margin:22px 0 0;font-family:Georgia,serif;font-size:14px;'
        f'line-height:22px;color:{_C_PIE};">{texto}</p>'
    )


def render_verify_email(verify_url: str) -> tuple[str, str]:
    """Devuelve (html, text) para el email de verificación de cuenta nueva."""
    html = marco(
        _parrafos(
            "Hola, hemos recibido tu solicitud de acceso al cancionero íntimo. "
            "Confirma tu email pulsando el botón. El enlace caduca en 24&nbsp;horas."
        )
        + boton(verify_url, "Verificar mi email →")
        + _aviso("Si no lo solicitaste tú, ignora este correo."),
        titular="Confirma tu email",
        preheader="Confirma tu email para entrar en Entre Interiores. El enlace caduca en 24 horas.",
    )
    text = (
        "Confirma tu email en Entre Interiores.\n\n"
        f"Pulsa el siguiente enlace (caduca en 24h):\n{verify_url}\n\n"
        "Si no solicitaste esto, ignora este mensaje."
    )
    return html, text


def render_reset_password_email(reset_url: str) -> tuple[str, str]:
    """Devuelve (html, text) para el email de reseteo de contraseña.
    TTL más corto (30 min) y advertencia explícita ante ignorar."""
    html = marco(
        _parrafos(
            "Hemos recibido una petición para restablecer tu contraseña. "
            "Pulsa el botón para elegir una nueva. El enlace caduca en 30&nbsp;minutos."
        )
        + boton(reset_url, "Elegir nueva contraseña →")
        + _aviso(
            "Si no lo solicitaste tú, ignora este correo: tu contraseña sigue intacta. "
            "Si te llegan muchos avisos como este sin haberlos pedido, escríbenos."
        ),
        titular="Restablecer contraseña",
        preheader="Elige una contraseña nueva. El enlace caduca en 30 minutos.",
    )
    text = (
        "Restablecer contraseña en Entre Interiores.\n\n"
        f"Pulsa el siguiente enlace (caduca en 30 min):\n{reset_url}\n\n"
        "Si no solicitaste esto, ignora este mensaje — tu contraseña sigue intacta."
    )
    return html, text


def render_newsletter_confirm_email(confirm_url: str) -> tuple[str, str]:
    """Email de doble opt-in: la persona se suscribió a la newsletter y debe
    confirmar pinchando el link. Sin confirmar, no recibe nada más."""
    html = marco(
        _parrafos(
            "Te has apuntado a recibir las entradas de <em>De manera urgente</em>, el "
            "diario de Entre Interiores. Confirma que quieres que te lleguen los avisos "
            "pulsando aquí abajo: sin esto, no enviaremos nada."
        )
        + boton(confirm_url, "Confirmar suscripción →")
        + _aviso(
            "Si no fuiste tú quien se apuntó, ignora este correo: no se hará nada con tu "
            "dirección. Sin tu confirmación, tu email no entra en la lista."
        ),
        titular="Confirma tu suscripción",
        etiqueta_superior="entre interiores · de manera urgente",
        preheader="Un clic y te llegarán las entradas del diario de Entre Interiores.",
    )
    text = (
        "Confirma tu suscripción a Entre Interiores · De manera urgente.\n\n"
        f"Pulsa este enlace para activar la suscripción:\n{confirm_url}\n\n"
        "Si no fuiste tú quien se apuntó, ignora este email."
    )
    return html, text


# Paleta: la de `correo_marco`, que es la de todos los correos.
_C_FONDO = C_FONDO
_C_TARJETA = C_TARJETA
_C_LINEA = C_LINEA
_C_PAPEL = C_PAPEL
_C_RESUMEN = C_RESUMEN
_C_SECUNDARIO = C_SECUNDARIO
_C_PIE = C_PIE
_C_ACENTO = C_ACENTO
_C_GRANATE = C_GRANATE
_C_OCRE = C_OCRE


def _imagen_para_correo(url: str | None) -> str | None:
    """La cabecera del post, a 2x del ancho del correo y en JPG.

    Cloudinary sirve el original, que puede pesar varios MB; aquí se pide a
    1160 px (el correo mide 580) y en JPG, porque Outlook no pinta WebP ni AVIF.
    Una URL de otro sitio se usa tal cual.
    """
    if not url:
        return None
    marca = "/image/upload/"
    if "res.cloudinary.com" in url and marca in url:
        antes, despues = url.split(marca, 1)
        return f"{antes}{marca}w_1160,c_limit,q_auto,f_jpg/{despues}"
    return url


def _boton(url: str, texto: str, color: str) -> str:
    """Botón a prueba de clientes de correo: celda con fondo y enlace con padding.

    Mide más de 44 px de alto, que es lo mínimo para acertar con el dedo.
    """
    return f"""\
<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:18px 0 0;">
  <tr>
    <td bgcolor="{color}" style="background:{color};background-image:linear-gradient({color},{color});border-radius:2px;">
      <div class="gm-s"><div class="gm-d"><a href="{url}" style="display:inline-block;padding:14px 26px;font-family:Georgia,serif;font-size:17px;line-height:20px;font-weight:bold;color:#ffffff;text-decoration:none;">{texto}</a></div></div>
    </td>
  </tr>
</table>"""


def _etiqueta(texto: str, color: str) -> str:
    return (
        f'<p style="margin:0 0 10px;font-family:\'Courier New\',monospace;font-size:12px;'
        f'line-height:18px;letter-spacing:1.5px;text-transform:uppercase;color:{color};">'
        f"{texto}</p>"
    )


def bloque_ig_semana(ig: dict, *, arriba: bool = True) -> tuple[str, str]:
    """La sección «esta semana en nuestro Instagram» (`services.ig_semana`): (html, texto).

    Una tarjeta con su etiqueta, el título y los párrafos, con los enlaces a los
    posts. `arriba=False` quita el margen superior (va sola, en el correo de
    aprobación)."""
    from app.services.ig_semana import parrafos_html, texto_plano

    ps = "".join(
        f'<p style="margin:0 0 14px;font-family:Georgia,serif;font-size:17px;line-height:27px;'
        f'color:{_C_RESUMEN};">{p}</p>'
        for p in parrafos_html(ig["cuerpo_md"], _C_ACENTO)
    )
    titulo = html_escape(ig["titulo"])
    html_ = f"""\
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:{'32px' if arriba else '0'} 0 0;">
  <tr>
    <td style="padding:0 0 4px;">
      <div class="gm-s"><div class="gm-d">{_etiqueta("esta semana en nuestro instagram", _C_SECUNDARIO)}</div></div>
    </td>
  </tr>
  <tr>
    <td class="pad" bgcolor="{_C_TARJETA}" style="background:{_C_TARJETA};background-image:linear-gradient({_C_TARJETA},{_C_TARJETA});border:1px solid {_C_LINEA};padding:18px 22px 8px;">
      <div class="gm-s"><div class="gm-d">
      <h3 style="margin:0 0 12px;font-family:Georgia,serif;font-size:21px;line-height:27px;font-weight:normal;color:{_C_PAPEL};">{titulo}</h3>
      {ps}
      </div></div>
    </td>
  </tr>
</table>
"""
    texto = f"{ig['titulo']}\n\n{texto_plano(ig['cuerpo_md'])}\n"
    return html_, texto


def render_newsletter_digest_email(
    posts: list[dict],
    unsubscribe_url: str,
    site_url: str,
    estudios: list[dict] | None = None,
    medios: list[dict] | None = None,
    ig: dict | None = None,
) -> tuple[str, str]:
    """Digest de novedades. Recibe lista de posts con
    {title, excerpt, url, kind_label, published_at_human, image?, image_alt?} y,
    opcionalmente, estudios con {title, excerpt, url, published_at_human} y
    piezas de prensa con {url, medio, formato, titulo, nota, publicada}.

    La prensa va en su bloque, «entre interiores en los medios», al final: es lo
    que han contado otros, no lo que hemos publicado nosotros.

    Los estudios van en bloque APARTE y DESPUÉS de los posts, no mezclados: una
    entrada del diario se lee en cinco minutos y un estudio es otra cosa. Y van
    aparte porque antes no iban: el digest solo llevaba posts, así que un estudio
    solo viajaba como un enlace dentro del cuerpo de uno, que el correo no manda.
    `estudios` es opcional para no romper a quien ya llama con tres argumentos.

    Maquetación (29-11-2026, el correo de «Mayéutica» se leía mal en el móvil):
    - El fondo va en una tabla que ocupa todo el ancho, con `bgcolor`, y no en el
      `<body>`: Gmail quita los estilos del body y el texto color papel quedaba
      sobre blanco (contraste 1,26).
    - Márgenes de 16-24 px, no 64: en un móvil de 375 px el texto se quedaba en
      una columna de 245.
    - Ninguna letra por debajo de 12 px, cuerpo a 17, y el botón es un botón.
    - Preheader oculto con el resumen: es lo que se lee en la bandeja de entrada.
    - Gmail para iPhone con modo oscuro lo invertía entero (fondo blanco, logo
      casi invisible, etiquetas rosa pálido). Ver el comentario del <style>.
    """
    posts_html = ""
    posts_text_parts: list[str] = []
    for i, p in enumerate(posts):
        imagen = _imagen_para_correo(p.get("image"))
        alt = p.get("image_alt") or p["title"]
        bloque_imagen = (
            f"""\
  <tr>
    <td style="padding:0;">
      <a href="{p['url']}" style="text-decoration:none;display:block;">
        <img src="{imagen}" width="580" alt="{alt}"
             style="display:block;width:100%;max-width:580px;height:auto;border:0;outline:none;" />
      </a>
    </td>
  </tr>"""
            if imagen else ""
        )
        separacion = "0" if i == 0 else "24px"
        posts_html += f"""\
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{_C_TARJETA}" style="background:{_C_TARJETA};background-image:linear-gradient({_C_TARJETA},{_C_TARJETA});border:1px solid {_C_LINEA};margin:{separacion} 0 0;">
{bloque_imagen}
  <tr>
    <td class="pad" bgcolor="{_C_TARJETA}" style="background:{_C_TARJETA};background-image:linear-gradient({_C_TARJETA},{_C_TARJETA});padding:24px 26px 28px;">
      <div class="gm-s"><div class="gm-d">
      {_etiqueta(f"{p['kind_label']} · {p['published_at_human']}", _C_ACENTO)}
      <h2 style="margin:0 0 12px;font-family:Georgia,serif;font-size:26px;line-height:32px;font-weight:normal;color:{_C_PAPEL};">
        <a href="{p['url']}" style="color:{_C_PAPEL};text-decoration:none;">{p['title']}</a>
      </h2>
      <p style="margin:0;font-family:Georgia,serif;font-size:17px;line-height:27px;color:{_C_RESUMEN};">
        {p.get('excerpt') or ''}
      </p>
      </div></div>
      {_boton(p['url'], "Leer la entrada →", _C_GRANATE)}
    </td>
  </tr>
</table>
"""
        posts_text_parts.append(
            f"· {p['title']}\n  {p.get('excerpt') or ''}\n  {p['url']}\n"
        )

    estudios = estudios or []
    estudios_html = ""
    estudios_text_parts: list[str] = []
    if estudios:
        estudios_html = f"""\
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:{'32px' if posts else '0'} 0 0;">
  <tr>
    <td style="padding:0 0 4px;">
      <div class="gm-s"><div class="gm-d">{_etiqueta("datos propios", _C_OCRE)}</div></div>
    </td>
  </tr>
"""
        for e in estudios:
            estudios_html += f"""\
  <tr>
    <td class="pad" bgcolor="{_C_TARJETA}" style="background:{_C_TARJETA};background-image:linear-gradient({_C_TARJETA},{_C_TARJETA});border:1px solid {_C_LINEA};border-left:3px solid {_C_OCRE};padding:22px 26px 26px;">
      <div class="gm-s"><div class="gm-d">
      <h2 style="margin:0 0 12px;font-family:Georgia,serif;font-size:24px;line-height:30px;font-weight:normal;color:{_C_PAPEL};">
        <a href="{e['url']}" style="color:{_C_PAPEL};text-decoration:none;">{e['title']}</a>
      </h2>
      <p style="margin:0;font-family:Georgia,serif;font-size:17px;line-height:27px;color:{_C_RESUMEN};">
        {e.get('excerpt') or ''}
      </p>
      </div></div>
      {_boton(e['url'], "Ver el estudio →", "#7d6320")}
    </td>
  </tr>
  <tr><td style="height:16px;line-height:16px;font-size:0;">&nbsp;</td></tr>
"""
            estudios_text_parts.append(
                f"· {e['title']}\n  {e.get('excerpt') or ''}\n  {e['url']}\n"
            )
        estudios_html += "</table>\n"

    # «Esta semana en nuestro Instagram» va después de lo publicado y antes de la
    # prensa: es lo nuestro, pero no es una entrada del diario.
    ig_html, ig_texto = bloque_ig_semana(ig, arriba=bool(posts or estudios)) if ig else ("", "")

    medios = medios or []
    medios_html = ""
    medios_text_parts: list[str] = []
    if medios:
        medios_html = f"""\
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:{'32px' if (posts or estudios or ig) else '0'} 0 0;">
  <tr>
    <td style="padding:0 0 4px;">
      <div class="gm-s"><div class="gm-d">{_etiqueta("entre interiores en los medios", _C_SECUNDARIO)}</div></div>
    </td>
  </tr>
"""
        for m in medios:
            medios_html += f"""\
  <tr>
    <td class="pad" bgcolor="{_C_TARJETA}" style="background:{_C_TARJETA};background-image:linear-gradient({_C_TARJETA},{_C_TARJETA});border:1px solid {_C_LINEA};padding:18px 22px 20px;">
      <div class="gm-s"><div class="gm-d">
      {_etiqueta(f"{m['formato']} · {m['medio']}", _C_ACENTO)}
      <h3 style="margin:0 0 8px;font-family:Georgia,serif;font-size:21px;line-height:27px;font-weight:normal;color:{_C_PAPEL};">
        <a href="{m['url']}" style="color:{_C_PAPEL};text-decoration:none;">{m['titulo']}</a>
      </h3>
      <p style="margin:0 0 12px;font-family:Georgia,serif;font-size:16px;line-height:25px;color:{_C_RESUMEN};">
        {m['nota']}
      </p>
      <a href="{m['url']}" style="font-family:Georgia,serif;font-size:16px;line-height:24px;font-weight:bold;color:{_C_ACENTO};text-decoration:underline;">Leer en {m['medio']}&nbsp;↗</a>
      </div></div>
    </td>
  </tr>
  <tr><td style="height:12px;line-height:12px;font-size:0;">&nbsp;</td></tr>
"""
            medios_text_parts.append(
                f"· {m['formato']} en {m['medio']}: {m['titulo']}\n  {m['nota']}\n  {m['url']}\n"
            )
        medios_html += "</table>\n"

    # El asunto y el titular los pone quien llama; aquí solo se nombra lo que hay.
    if posts and estudios:
        intro = (
            "Una entrada nueva y un estudio" if len(posts) == 1 and len(estudios) == 1
            else f"{len(posts)} entradas y {len(estudios)} estudios"
        )
    elif estudios:
        intro = "Un estudio nuevo" if len(estudios) == 1 else f"{len(estudios)} estudios nuevos"
    elif not posts and (medios or ig):
        intro = ""
    else:
        intro = (
            "Una nueva entrada" if len(posts) == 1
            else f"{len(posts)} entradas nuevas"
        )

    # Lo que enseña la bandeja de entrada antes de abrir: el resumen de lo
    # primero, no «entre interiores · de manera urgente».
    primero = (posts or estudios or [{}])[0]
    if intro:
        titular = f"{intro} en el diario"
    elif ig:
        titular = "Esta semana en nuestro Instagram"
    else:
        titular = "Entre Interiores en los medios"
    preheader = (primero.get("excerpt") or (ig["titulo"] if ig else "")
                 or (medios[0]["nota"] if medios else "") or titular).strip()

    pie = (
        f"Recibes este correo porque te suscribiste en "
        f'<a href="{site_url}" style="color:{_C_SECUNDARIO};">entreinteriores.com</a>. '
        f"Si ya no quieres recibirlos, "
        f'<a href="{unsubscribe_url}" style="color:{_C_ACENTO};">date de baja aquí</a>, '
        f"sin preguntas."
    )
    # Las fotos de las tarjetas van fuera de las capas: cada bloque envuelve él
    # su texto (ver `correo_marco`).
    html = marco(
        posts_html + estudios_html + ig_html + medios_html,
        titular=titular,
        etiqueta_superior="entre interiores · de manera urgente",
        entradilla=(
            "Lo último que se ha publicado sobre Robe y Extremoduro en "
            "Entre Interiores. Tómatelo con calma."
        ),
        preheader=preheader,
        pie=pie,
        site_url=site_url,
        capas=False,
    )
    text = (
        f"{titular} · Entre Interiores · De manera urgente.\n\n"
        + "\n".join(posts_text_parts)
        + (
            "\nDATOS PROPIOS\n\n" + "\n".join(estudios_text_parts)
            if estudios_text_parts else ""
        )
        + ("\nESTA SEMANA EN NUESTRO INSTAGRAM\n\n" + ig_texto if ig_texto else "")
        + (
            "\nENTRE INTERIORES EN LOS MEDIOS\n\n" + "\n".join(medios_text_parts)
            if medios_text_parts else ""
        )
        + f"\n--\nDarse de baja: {unsubscribe_url}\n"
        + f"Web: {site_url}\n"
    )
    return html, text


def render_newsletter_invite_email(confirm_url: str) -> tuple[str, str]:
    """Email one-shot a usuarios YA registrados invitándoles a la newsletter.
    A diferencia del confirm normal, este reconoce al destinatario como
    persona que ya está dentro del sitio y pide confirmar la suscripción al
    diario."""
    html = marco(
        _parrafos(
            "Como ya tienes cuenta aquí, te aviso de primera mano: hemos abierto "
            "<strong>De manera urgente</strong>, una sección de noticias y memoria "
            "sobre Robe y Extremoduro, escrita desde el cariño y a su ritmo.",
            "Si te apetece que te llegue un aviso cuando se publique algo, confirma "
            "con un clic. Sin spam, y te das de baja cuando quieras.",
        )
        + boton(confirm_url, "Sí, apúntame al diario →")
        + _aviso(
            "Si no te apetece, no hagas nada y no recibirás más correos sobre esto. "
            "Tu cuenta sigue intacta. Te escribimos hoy y se acabó."
        ),
        titular="Hemos abierto un diario en Entre Interiores",
        etiqueta_superior="entre interiores · de manera urgente",
        preheader="De manera urgente: noticias y memoria sobre Robe y Extremoduro.",
    )
    text = (
        "Hemos abierto un diario en Entre Interiores: De manera urgente.\n\n"
        "Como ya tienes cuenta, te lo aviso por si te apetece recibir un\n"
        "email cada vez que publiquemos algo. Confirma con un clic:\n\n"
        f"{confirm_url}\n\n"
        "Si no te apetece, no hagas nada — no recibirás más correos sobre esto."
    )
    return html, text


def render_admin_review_email(
    posts: list[dict],
    admin_panel_url: str,
    nota_final: str = "",
) -> tuple[str, str]:
    """Email al admin con la lista de posts pending_review y botones
    aprobar/rechazar directos (one-click, JWT-firmados).

    Cada item en `posts` debe tener: title, kind_label, excerpt (opcional),
    source_name (opcional), source_url (opcional), approve_url, reject_url,
    admin_url (vista detalle), blocked_reason (opcional).

    `blocked_reason`: un gate retiene la pieza. Entonces NO se pinta «aprobar»,
    porque ese botón vuelve al tronco de publicación y se encuentra el mismo gate:
    ofrecerlo era pedir un clic que no podía funcionar, y cada clic devolvía un
    correo idéntico. El post SIGUE en la lista, con el motivo a la vista: sacarlo
    recrearía el embudo de piezas que no aparecían en ningún correo.

    `nota_final`: aviso al pie, para cuando la cola no cabe entera en el correo.
    """
    site_url = _site_url()

    items_html = ""
    items_text: list[str] = []
    for p in posts:
        excerpt_html = (
            f'<p style="margin:0 0 12px;font-family:Georgia,serif;font-size:16px;'
            f'line-height:25px;color:{_C_RESUMEN};">{p["excerpt"]}</p>'
            if p.get("excerpt") else ""
        )
        source_html = ""
        if p.get("source_name") and p.get("source_url"):
            source_html = (
                f'<p style="margin:0 0 4px;font-family:Georgia,serif;font-size:14px;'
                f'color:{_C_SECUNDARIO};">Fuente: '
                f'<a href="{p["source_url"]}" style="color:{_C_ACENTO};">'
                f'{p["source_name"]}&nbsp;↗</a></p>'
            )
        bloqueo = (p.get("blocked_reason") or "").strip()
        bloqueo_html = ""
        principal = boton(p["approve_url"], "Aprobar")
        if bloqueo:
            bloqueo_html = (
                f'<p style="margin:0 0 12px;padding:10px 12px;border-left:3px solid {_C_ACENTO};'
                f'font-family:Georgia,serif;font-size:15px;line-height:23px;color:{_C_PAPEL};">'
                f'<strong style="color:{_C_ACENTO};">Retenida.</strong> {bloqueo}</p>'
            )
            # Sin botón «aprobar»: no puede funcionar hasta corregir el texto.
            principal = boton(p["admin_url"], "Corregir →")
        items_html += f"""\
<div style="margin:0 0 22px;padding:20px 22px 22px;border:1px solid {_C_LINEA};border-left:3px solid {_C_GRANATE};">
  {_etiqueta(p["kind_label"], _C_ACENTO)}
  <h2 style="margin:0 0 10px;font-family:Georgia,serif;font-size:22px;line-height:28px;font-weight:normal;color:{_C_PAPEL};">
    {p["title"]}
  </h2>
  {excerpt_html}
  {bloqueo_html}
  {source_html}
  {principal}{boton(p["reject_url"], "Rechazar", secundario=True)}
  <p style="margin:12px 0 0;font-family:Georgia,serif;font-size:15px;">
    <a href="{p["admin_url"]}" style="color:{_C_SECUNDARIO};">Ver completo en el panel →</a>
  </p>
</div>"""
        items_text.append(
            f"· [{p['kind_label']}] {p['title']}\n"
            + (f"  RETENIDA: {bloqueo}\n  corregir: {p['admin_url']}\n" if bloqueo
               else f"  aprobar: {p['approve_url']}\n")
            + f"  rechazar: {p['reject_url']}\n"
            f"  ver: {p['admin_url']}\n"
        )

    nota_html = (
        f'<p style="margin:8px 0 0;font-family:Georgia,serif;font-size:15px;'
        f'line-height:23px;color:{_C_SECUNDARIO};">{nota_final}</p>'
        if nota_final else ""
    )

    n = len(posts)
    headline = (
        "Una entrada para revisar"
        if n == 1
        else f"{n} entradas para revisar"
    )
    html = marco(
        items_html + nota_html + boton(admin_panel_url, "Ver todos los pendientes →", secundario=True),
        titular=headline,
        etiqueta_superior="entre interiores · admin",
        entradilla=(
            "Aprueba con un clic desde aquí, o entra al panel para ver y editar antes "
            "de publicar. Nada se manda a los suscriptores hasta que apruebes."
        ),
        preheader=", ".join(p["title"] for p in posts[:3]),
        ancho=620,
    )

    text = (
        f"{headline} en Entre Interiores:\n\n"
        + "\n".join(items_text)
        + (f"\n{nota_final}\n" if nota_final else "")
        + f"\n\nPanel admin: {admin_panel_url}\n"
        f"Web: {site_url}\n"
    )
    return html, text
