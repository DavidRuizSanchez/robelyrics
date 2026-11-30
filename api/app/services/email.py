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

import httpx

from app.config import get_settings

RESEND_API_URL = "https://api.resend.com/emails"


def _site_url() -> str:
    """URL pública absoluta del site, usada para que los emails enlacen a
    imágenes y rutas accesibles desde cualquier cliente de email."""
    import os
    return os.environ.get("SITE_URL", "https://entreinteriores.com").rstrip("/")


def _email_logo_header() -> str:
    """Bloque HTML con el logo bomba de Entre Interiores (Robe en bote,
    ballenas, sol y nube, mecha encendida) centrado, listo para inyectar al
    inicio del <body> de los emails. Usa una URL absoluta para que Gmail y
    otros clientes lo carguen.

    Nota: en local con SITE_URL=http://localhost:..., Gmail/clientes externos
    no podrán descargar la imagen. En prod (entreinteriores.com) sí.
    """
    base = _site_url()
    return f"""\
<table role="presentation" cellpadding="0" cellspacing="0" border="0" align="center" style="margin:0 auto 24px;">
  <tr>
    <td align="center">
      <a href="{base}" style="text-decoration:none;display:inline-block;">
        <img src="{base}/logo-bomba-light-256.png"
             width="128" height="128"
             alt="Entre Interiores · Robe en bote, ballenas, sol y nube"
             style="display:block;border:0;outline:none;width:128px;height:128px;" />
      </a>
    </td>
  </tr>
</table>"""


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


def render_verify_email(verify_url: str) -> tuple[str, str]:
    """Devuelve (html, text) para el email de verificación de cuenta nueva."""
    html = f"""\
<!doctype html>
<html lang="es">
<body style="margin:0;padding:32px;background:#0d0b0a;color:#ede4d3;font-family:Georgia,serif;">
  {_email_logo_header()}
  <div style="max-width:520px;margin:0 auto;padding:32px;border:1px solid rgba(237,228,211,0.08);background:rgba(237,228,211,0.02);">
    <p style="font-family:'Courier New',monospace;font-size:10px;letter-spacing:3px;text-transform:uppercase;color:#e85050;margin:0 0 12px;">
      entre interiores
    </p>
    <h1 style="font-family:Georgia,serif;font-size:28px;color:#ede4d3;margin:0 0 16px;">
      Confirma tu email
    </h1>
    <p style="font-style:italic;line-height:1.6;color:rgba(237,228,211,0.7);font-size:16px;margin:0 0 24px;">
      Hola, hemos recibido tu solicitud de acceso al cancionero íntimo.
      Confirma tu email pulsando el botón. El enlace caduca en 24&nbsp;horas.
    </p>
    <p style="margin:32px 0;text-align:center;">
      <a href="{verify_url}" style="display:inline-block;padding:14px 28px;border:1px solid #e85050;color:#e85050;text-decoration:none;font-family:'Courier New',monospace;font-size:11px;letter-spacing:3px;text-transform:uppercase;">
        verificar email
      </a>
    </p>
    <p style="font-family:'Courier New',monospace;font-size:10px;letter-spacing:1px;color:rgba(237,228,211,0.4);margin:24px 0 0;">
      Si no solicitaste esto, ignora este email.
    </p>
  </div>
</body>
</html>"""
    text = (
        "Confirma tu email en Entre Interiores.\n\n"
        f"Pulsa el siguiente enlace (caduca en 24h):\n{verify_url}\n\n"
        "Si no solicitaste esto, ignora este mensaje."
    )
    return html, text


def render_reset_password_email(reset_url: str) -> tuple[str, str]:
    """Devuelve (html, text) para el email de reseteo de contraseña.
    TTL más corto (30 min) y advertencia explícita ante ignorar."""
    html = f"""\
<!doctype html>
<html lang="es">
<body style="margin:0;padding:32px;background:#0d0b0a;color:#ede4d3;font-family:Georgia,serif;">
  {_email_logo_header()}
  <div style="max-width:520px;margin:0 auto;padding:32px;border:1px solid rgba(237,228,211,0.08);background:rgba(237,228,211,0.02);">
    <p style="font-family:'Courier New',monospace;font-size:10px;letter-spacing:3px;text-transform:uppercase;color:#e85050;margin:0 0 12px;">
      entre interiores
    </p>
    <h1 style="font-family:Georgia,serif;font-size:28px;color:#ede4d3;margin:0 0 16px;">
      Restablecer contraseña
    </h1>
    <p style="font-style:italic;line-height:1.6;color:rgba(237,228,211,0.7);font-size:16px;margin:0 0 24px;">
      Hemos recibido una petición para restablecer tu contraseña.
      Pulsa el botón para elegir una nueva. El enlace caduca en 30&nbsp;minutos.
    </p>
    <p style="margin:32px 0;text-align:center;">
      <a href="{reset_url}" style="display:inline-block;padding:14px 28px;border:1px solid #e85050;color:#e85050;text-decoration:none;font-family:'Courier New',monospace;font-size:11px;letter-spacing:3px;text-transform:uppercase;">
        elegir nueva contraseña
      </a>
    </p>
    <p style="font-family:'Courier New',monospace;font-size:10px;letter-spacing:1px;color:rgba(237,228,211,0.4);margin:24px 0 0;line-height:1.6;">
      Si no solicitaste esto, ignora este email — tu contraseña sigue intacta.
      Si recibes muchos avisos como éste sin haberlos pedido, contáctanos.
    </p>
  </div>
</body>
</html>"""
    text = (
        "Restablecer contraseña en Entre Interiores.\n\n"
        f"Pulsa el siguiente enlace (caduca en 30 min):\n{reset_url}\n\n"
        "Si no solicitaste esto, ignora este mensaje — tu contraseña sigue intacta."
    )
    return html, text


def render_newsletter_confirm_email(confirm_url: str) -> tuple[str, str]:
    """Email de doble opt-in: la persona se suscribió a la newsletter y debe
    confirmar pinchando el link. Sin confirmar, no recibe nada más."""
    html = f"""\
<!doctype html>
<html lang="es">
<body style="margin:0;padding:32px;background:#0d0b0a;color:#ede4d3;font-family:Georgia,serif;">
  {_email_logo_header()}
  <div style="max-width:520px;margin:0 auto;padding:32px;border:1px solid rgba(237,228,211,0.08);background:rgba(237,228,211,0.02);">
    <p style="font-family:'Courier New',monospace;font-size:10px;letter-spacing:3px;text-transform:uppercase;color:#e85050;margin:0 0 12px;">
      entre interiores
    </p>
    <h1 style="font-family:Georgia,serif;font-size:28px;color:#ede4d3;margin:0 0 16px;">
      Confirma tu suscripción
    </h1>
    <p style="font-style:italic;line-height:1.6;color:rgba(237,228,211,0.7);font-size:16px;margin:0 0 24px;">
      Te has apuntado a recibir las entradas de <em>De manera urgente</em>, el
      diario de Entre Interiores. Confirma que quieres que te lleguen los avisos
      pulsando aquí abajo — sin esto, no enviaremos nada.
    </p>
    <p style="margin:32px 0;text-align:center;">
      <a href="{confirm_url}" style="display:inline-block;padding:14px 28px;border:1px solid #e85050;color:#e85050;text-decoration:none;font-family:'Courier New',monospace;font-size:11px;letter-spacing:3px;text-transform:uppercase;">
        confirmar suscripción
      </a>
    </p>
    <p style="font-family:'Courier New',monospace;font-size:10px;letter-spacing:1px;color:rgba(237,228,211,0.4);margin:24px 0 0;line-height:1.6;">
      Si no fuiste tú quien se apuntó, ignora este email — no se hará nada con tu
      dirección. Sin tu confirmación tu email no entra en la lista.
    </p>
  </div>
</body>
</html>"""
    text = (
        "Confirma tu suscripción a Entre Interiores · De manera urgente.\n\n"
        f"Pulsa este enlace para activar la suscripción:\n{confirm_url}\n\n"
        "Si no fuiste tú quien se apuntó, ignora este email."
    )
    return html, text


# Paleta del correo en HEX, nunca rgba: Outlook no entiende rgba y Gmail no
# siempre lo respeta. Contrastes WCAG medidos sobre el fondo (#0d0b0a):
# papel 15,6 · resumen 12,4 · secundario 8,5 · pie 6,4 · acento 5,3; texto
# blanco sobre el botón granate, 6,3. El pie de antes (papel al 40 %) daba 3,25.
_C_FONDO = "#0d0b0a"
_C_TARJETA = "#16130f"
_C_LINEA = "#2b2622"
_C_PAPEL = "#ede4d3"
_C_RESUMEN = "#d6ccbb"
_C_SECUNDARIO = "#b3a999"
_C_PIE = "#9c9284"
_C_ACENTO = "#e85050"
_C_GRANATE = "#a83a3a"
_C_OCRE = "#b08a2a"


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


def render_newsletter_digest_email(
    posts: list[dict],
    unsubscribe_url: str,
    site_url: str,
    estudios: list[dict] | None = None,
    medios: list[dict] | None = None,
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

    medios = medios or []
    medios_html = ""
    medios_text_parts: list[str] = []
    if medios:
        medios_html = f"""\
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:{'32px' if (posts or estudios) else '0'} 0 0;">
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
    elif not posts and medios:
        intro = ""
    else:
        intro = (
            "Una nueva entrada" if len(posts) == 1
            else f"{len(posts)} entradas nuevas"
        )

    # Lo que enseña la bandeja de entrada antes de abrir: el resumen de lo
    # primero, no «entre interiores · de manera urgente».
    primero = (posts or estudios or [{}])[0]
    titular = f"{intro} en el diario" if intro else "Entre Interiores en los medios"
    preheader = (primero.get("excerpt") or (medios[0]["nota"] if medios else "") or titular).strip()
    relleno = "&#847;&zwnj;&nbsp;" * 40  # que el cliente no rellene con el cuerpo

    base = site_url.rstrip("/")
    html = f"""\
<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="dark">
<meta name="supported-color-schemes" content="dark">
<title>{titular} · Entre Interiores</title>
<style>
  @media only screen and (max-width:620px) {{
    .marco {{ padding:20px 12px 28px !important; }}
    .pad {{ padding:20px 18px 24px !important; }}
  }}
  /* Gmail para iPhone con modo oscuro invierte los colores de un correo oscuro:
     el fondo negro pasa a blanco y el texto claro a oscuro. Los fondos van
     también como background-image, que no invierte, y estas dos capas, que solo
     casan dentro de Gmail (pone un <u> delante del body), deshacen la inversión
     del texto. Las fotos van fuera, para que no se alteren. */
  u + .body .gm-s {{ background:#000; mix-blend-mode:screen; }}
  u + .body .gm-d {{ background:#000; mix-blend-mode:difference; }}
</style>
</head>
<body class="body" style="margin:0;padding:0;background:{_C_FONDO};">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:{_C_FONDO};font-size:1px;line-height:1px;">{preheader}{relleno}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{_C_FONDO}" style="background:{_C_FONDO};background-image:linear-gradient({_C_FONDO},{_C_FONDO});">
  <tr>
    <td align="center" class="marco" bgcolor="{_C_FONDO}" style="background:{_C_FONDO};background-image:linear-gradient({_C_FONDO},{_C_FONDO});padding:32px 16px 40px;">
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{_C_FONDO}" style="max-width:580px;background:{_C_FONDO};background-image:linear-gradient({_C_FONDO},{_C_FONDO});">
        <tr>
          <td align="center" style="padding:0 0 24px;">
            <a href="{base}" style="text-decoration:none;display:inline-block;">
              <img src="{base}/logo-bomba-light-256.png" width="88" height="88"
                   alt="Entre Interiores"
                   style="display:block;border:0;outline:none;width:88px;height:88px;" />
            </a>
          </td>
        </tr>
        <tr>
          <td style="padding:0 2px 22px;">
            <div class="gm-s"><div class="gm-d">
            {_etiqueta("entre interiores · de manera urgente", _C_ACENTO)}
            <h1 style="margin:0 0 8px;font-family:Georgia,serif;font-size:30px;line-height:36px;font-weight:normal;color:{_C_PAPEL};">
              {titular}
            </h1>
            <p style="margin:0;font-family:Georgia,serif;font-style:italic;font-size:17px;line-height:26px;color:{_C_SECUNDARIO};">
              Lo último que se ha publicado sobre Robe y Extremoduro en
              Entre Interiores. Tómatelo con calma.
            </p>
            </div></div>
          </td>
        </tr>
        <tr>
          <td>
            {posts_html}
            {estudios_html}
            {medios_html}
          </td>
        </tr>
        <tr>
          <td style="padding:28px 2px 0;">
            <div class="gm-s"><div class="gm-d">
            <p style="margin:0;padding:18px 0 0;border-top:1px solid {_C_LINEA};font-family:Georgia,serif;font-size:13px;line-height:21px;color:{_C_PIE};">
              Recibes este correo porque te suscribiste en
              <a href="{site_url}" style="color:{_C_SECUNDARIO};">entreinteriores.com</a>.
              Si ya no quieres recibirlos,
              <a href="{unsubscribe_url}" style="color:{_C_ACENTO};">date de baja aquí</a>,
              sin preguntas.
            </p>
            </div></div>
          </td>
        </tr>
      </table>
    </td>
  </tr>
</table>
</body>
</html>"""
    text = (
        f"{titular} · Entre Interiores · De manera urgente.\n\n"
        + "\n".join(posts_text_parts)
        + (
            "\nDATOS PROPIOS\n\n" + "\n".join(estudios_text_parts)
            if estudios_text_parts else ""
        )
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
    html = f"""\
<!doctype html>
<html lang="es">
<body style="margin:0;padding:32px;background:#0d0b0a;color:#ede4d3;font-family:Georgia,serif;">
  {_email_logo_header()}
  <div style="max-width:560px;margin:0 auto;padding:32px;border:1px solid rgba(237,228,211,0.08);background:rgba(237,228,211,0.02);">
    <p style="font-family:'Courier New',monospace;font-size:10px;letter-spacing:3px;text-transform:uppercase;color:#e85050;margin:0 0 12px;">
      entre interiores · de manera urgente
    </p>
    <h1 style="font-family:Georgia,serif;font-size:26px;color:#ede4d3;margin:0 0 16px;line-height:1.2;">
      Hemos abierto un diario en Entre Interiores
    </h1>
    <p style="font-style:italic;line-height:1.7;color:rgba(237,228,211,0.75);font-size:16px;margin:0 0 14px;">
      Como ya tienes cuenta aquí, te aviso de primera mano: hemos abierto
      <strong>De manera urgente</strong>, una sección de noticias y memoria
      sobre Robe y Extremoduro, escrita desde el cariño y a su
      ritmo.
    </p>
    <p style="font-style:italic;line-height:1.7;color:rgba(237,228,211,0.75);font-size:16px;margin:0 0 14px;">
      Si te apetece que te llegue un aviso cuando se publique algo,
      confirma con un clic. Sin spam, baja en cualquier momento.
    </p>
    <p style="margin:32px 0;text-align:center;">
      <a href="{confirm_url}" style="display:inline-block;padding:14px 28px;border:1px solid #e85050;color:#e85050;text-decoration:none;font-family:'Courier New',monospace;font-size:11px;letter-spacing:3px;text-transform:uppercase;">
        sí, apúntame al diario
      </a>
    </p>
    <p style="font-family:'Courier New',monospace;font-size:10px;letter-spacing:1px;color:rgba(237,228,211,0.4);margin:24px 0 0;line-height:1.7;">
      Si no te apetece, no hagas nada y no recibirás más correos sobre
      esto. Tu cuenta sigue intacta. Te escribimos hoy y se acabó.
    </p>
  </div>
</body>
</html>"""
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
            f'<p style="font-family:Georgia,serif;font-style:italic;font-size:13px;'
            f'color:rgba(237,228,211,0.7);margin:8px 0 12px;line-height:1.5;">'
            f'{p["excerpt"]}</p>'
            if p.get("excerpt") else ""
        )
        source_html = ""
        if p.get("source_name") and p.get("source_url"):
            source_html = (
                f'<p style="font-family:\'Courier New\',monospace;font-size:10px;'
                f'color:rgba(237,228,211,0.5);margin:0 0 12px;">Fuente: '
                f'<a href="{p["source_url"]}" style="color:#e85050;text-decoration:none;">'
                f'{p["source_name"]} ↗</a></p>'
            )
        bloqueo = (p.get("blocked_reason") or "").strip()
        bloqueo_html = ""
        aprobar_html = (
            f'<a href="{p["approve_url"]}" style="display:inline-block;padding:10px 18px;'
            f'margin-right:8px;background:#a83a3a;color:#fff;text-decoration:none;'
            f"font-family:'Courier New',monospace;font-size:10px;letter-spacing:2px;"
            f'text-transform:uppercase;">aprobar</a>'
        )
        if bloqueo:
            bloqueo_html = (
                f'<p style="font-family:\'Courier New\',monospace;font-size:11px;'
                f'color:#e85050;margin:0 0 12px;line-height:1.5;">'
                f'RETENIDA · {bloqueo}</p>'
            )
            # Sin botón «aprobar»: no puede funcionar hasta corregir el texto.
            aprobar_html = (
                f'<a href="{p["admin_url"]}" style="display:inline-block;padding:10px 18px;'
                f'margin-right:8px;background:#a83a3a;color:#fff;text-decoration:none;'
                f"font-family:'Courier New',monospace;font-size:10px;letter-spacing:2px;"
                f'text-transform:uppercase;">corregir →</a>'
            )
        items_html += f"""\
<div style="margin:0 0 24px;padding:18px 18px 16px;background:rgba(237,228,211,0.03);border-left:3px solid #a83a3a;">
  <p style="font-family:'Courier New',monospace;font-size:10px;letter-spacing:2px;text-transform:uppercase;color:rgba(237,228,211,0.5);margin:0 0 6px;">
    {p["kind_label"]}
  </p>
  <p style="font-family:Georgia,serif;font-size:18px;color:#ede4d3;margin:0 0 6px;line-height:1.3;font-weight:bold;">
    {p["title"]}
  </p>
  {excerpt_html}
  {bloqueo_html}
  {source_html}
  <p style="margin:14px 0 0;">
    {aprobar_html}
    <a href="{p["reject_url"]}" style="display:inline-block;padding:10px 18px;margin-right:8px;border:1px solid rgba(237,228,211,0.3);color:rgba(237,228,211,0.7);text-decoration:none;font-family:'Courier New',monospace;font-size:10px;letter-spacing:2px;text-transform:uppercase;">
      rechazar
    </a>
    <a href="{p["admin_url"]}" style="display:inline-block;padding:10px 18px;color:rgba(237,228,211,0.5);text-decoration:none;font-family:'Courier New',monospace;font-size:10px;letter-spacing:2px;text-transform:uppercase;">
      ver completo →
    </a>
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
        f'<p style="font-family:\'Courier New\',monospace;font-size:11px;'
        f'color:rgba(237,228,211,0.55);margin:24px 0 0;text-align:center;">'
        f'{nota_final}</p>'
        if nota_final else ""
    )

    n = len(posts)
    headline = (
        "Una entrada para revisar"
        if n == 1
        else f"{n} entradas para revisar"
    )
    html = f"""\
<!doctype html>
<html lang="es">
<body style="margin:0;padding:32px;background:#0d0b0a;color:#ede4d3;font-family:Georgia,serif;">
  {_email_logo_header()}
  <div style="max-width:620px;margin:0 auto;padding:32px;border:1px solid rgba(237,228,211,0.08);background:rgba(237,228,211,0.02);">
    <p style="font-family:'Courier New',monospace;font-size:10px;letter-spacing:3px;text-transform:uppercase;color:#a83a3a;margin:0 0 12px;">
      entre interiores · admin
    </p>
    <h1 style="font-family:Georgia,serif;font-size:26px;color:#ede4d3;margin:0 0 8px;line-height:1.2;">
      {headline}
    </h1>
    <p style="font-family:Georgia,serif;font-style:italic;color:rgba(237,228,211,0.6);font-size:14px;margin:0 0 28px;line-height:1.6;">
      Aprueba con un clic desde aquí, o entra al panel para ver y editar
      antes de publicar. Nada se manda a los suscriptores hasta que apruebes.
    </p>
    {items_html}
    {nota_html}
    <div style="margin:32px 0 0;padding:18px 0 0;border-top:1px solid rgba(237,228,211,0.08);text-align:center;">
      <a href="{admin_panel_url}" style="font-family:'Courier New',monospace;font-size:11px;letter-spacing:3px;text-transform:uppercase;color:#a83a3a;text-decoration:none;">
        ver todos los pendientes →
      </a>
    </div>
  </div>
</body>
</html>"""

    text = (
        f"{headline} en Entre Interiores:\n\n"
        + "\n".join(items_text)
        + (f"\n{nota_final}\n" if nota_final else "")
        + f"\n\nPanel admin: {admin_panel_url}\n"
        f"Web: {site_url}\n"
    )
    return html, text
