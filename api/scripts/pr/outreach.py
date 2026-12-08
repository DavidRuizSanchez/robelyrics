"""Outreach del estudio: manda desde hola@ por Resend y lee las respuestas por IMAP.

Corre en el HOST, no en docker (la clave nunca entra en un contenedor ni en la imagen):

    python3 -I api/scripts/pr/outreach.py list
    python3 -I api/scripts/pr/outreach.py preview 1
    python3 -I api/scripts/pr/outreach.py send 1 --yes
    python3 -I api/scripts/pr/outreach.py replies
    python3 -I api/scripts/pr/outreach.py reply 2 --texto r.txt --adjunto a.png   # vista previa
    python3 -I api/scripts/pr/outreach.py reply 2 --texto r.txt --adjunto a.png --yes
    python3 -I api/scripts/pr/outreach.py followups
    python3 -I api/scripts/pr/outreach.py followup 7 --texto data/estudio/followups/7.txt   # vista previa
    python3 -I api/scripts/pr/outreach.py followup 7 --texto data/estudio/followups/7.txt --yes

Credenciales en ~/.config/correo-personal/credenciales.env, que solo se usan desde
RobeLyrics y Privado (hook `proteger-correo-personal.py`). Solo librería estándar.

Reglas que el script hace cumplir, no solo documenta:
  · Cada `send` es UN destinatario y exige `--yes`: la aprobación es uno a uno, en el
    chat, y nunca hay un «mandar todos».
  · No se manda dos veces: si «Mandado (fecha)» tiene valor, se niega.
  · `reply` contesta al ÚLTIMO correo recibido de ese medio, en su mismo hilo
    (In-Reply-To/References) y a quien lo escribió, que no siempre es la dirección
    a la que se mandó (redacción@ → el redactor jefe). Sin `--yes` solo enseña.
  · Solo texto plano y SIN seguimiento: el correo llega como lo escribiría una persona y
    el enlace llega limpio (es el backlink que se busca). Por eso Resend y no Brevo:
    Brevo convierte el texto en HTML y mete un píxel de aperturas por cualquier vía
    (API, SMTP, cabeceras X-Mailin-Track a 0). Medido el 07-10-2026.
  · `followup` insiste UNA vez y en el hilo del correo original: lo localiza por la copia
    en BCC que llega al Gmail y se cuelga de su Message-ID. Se niega si el medio ya
    respondió, si ya se insistió o si no han pasado DIAS_INSISTENCIA días.
  · La lectura es de SOLO LECTURA (`EXAMINE`): no marca nada como leído ni lo mueve.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import csv
import email
import email.header
import email.utils
import hashlib
import imaplib
import json
import ssl
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
CSV_PATH = REPO / "data" / "estudio" / "outreach.csv"
CREDENCIALES = Path.home() / ".config" / "correo-personal" / "credenciales.env"

REMITENTE = {"name": "David Ruiz · Entre Interiores", "email": "hola@entreinteriores.com"}
RESEND_URL = "https://api.resend.com/emails"
EXTRA = ["ID", "messageId", "Última comprobación", "Seguimiento (fecha)"]
DIAS_INSISTENCIA = 7
# El Python de python.org en macOS no trae CA raíz: sin esto, HTTPS falla con
# CERTIFICATE_VERIFY_FAILED, y `imaplib` sin contexto propio NO verifica el
# certificado del servidor. Se usa el almacén del sistema y se verifica siempre.
_CA_SISTEMA = Path("/etc/ssl/cert.pem")
TLS = ssl.create_default_context(cafile=str(_CA_SISTEMA) if _CA_SISTEMA.exists() else None)


# --------------------------------------------------------------------------- #
# CSV
# --------------------------------------------------------------------------- #
def leer() -> tuple[list[str], list[dict]]:
    with CSV_PATH.open(encoding="utf-8", newline="") as fh:
        r = csv.DictReader(fh)
        cols = list(r.fieldnames or [])
        filas = list(r)
    cambiado = False
    for c in EXTRA:
        if c not in cols:
            cols = ([c] if c == "ID" else []) + cols + ([] if c == "ID" else [c])
            cambiado = True
    for i, f in enumerate(filas, 1):
        if not f.get("ID"):
            f["ID"] = str(i)
            cambiado = True
        for c in EXTRA:
            f.setdefault(c, "")
    if cambiado:
        escribir(cols, filas)
    return cols, filas


def escribir(cols: list[str], filas: list[dict]) -> None:
    tmp = CSV_PATH.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(filas)
    tmp.replace(CSV_PATH)


def fila(filas: list[dict], ident: str) -> dict:
    for f in filas:
        if f["ID"] == ident:
            return f
    sys.exit(f"no hay fila con ID {ident}")


# --------------------------------------------------------------------------- #
# Credenciales
# --------------------------------------------------------------------------- #
def credencial(nombre: str) -> str:
    if not CREDENCIALES.exists():
        sys.exit(f"falta {CREDENCIALES}")
    for linea in CREDENCIALES.read_text(encoding="utf-8").splitlines():
        if linea.strip().startswith("#") or "=" not in linea:
            continue
        k, v = linea.split("=", 1)
        if k.strip() == nombre and v.strip():
            return v.strip()
    sys.exit(f"{nombre} está vacío en {CREDENCIALES}")


# --------------------------------------------------------------------------- #
# Comandos
# --------------------------------------------------------------------------- #
def cmd_list(_args) -> int:
    _, filas = leer()
    for f in filas:
        estado = f"mandado {f['Mandado (fecha)']}" if f["Mandado (fecha)"] else "pendiente"
        if f.get("Respuesta"):
            estado += " · respondió"
        print(f"{f['ID']:>3}  {f['Bloque'][:16]:<16} {f['Medio'][:34]:<34} {f['Email'][:34]:<34} {estado}")
    return 0


def _comprobar_enviable(f: dict) -> str | None:
    if f["Mandado (fecha)"]:
        return f"ya se mandó el {f['Mandado (fecha)']}"
    if "@" not in f["Email"] or f["Email"].lower().startswith("n/d"):
        return f"sin email válido: «{f['Email']}»"
    if not f["Asunto"].strip() or not f["Cuerpo"].strip():
        return "asunto o cuerpo vacío"
    return None


def cmd_preview(args) -> int:
    _, filas = leer()
    f = fila(filas, args.id)
    print(f"De:      {REMITENTE['name']} <{REMITENTE['email']}>")
    print(f"Para:    {f['Persona']} <{f['Email']}>")
    print(f"BCC:     {REMITENTE['email']}")
    print(f"Asunto:  {f['Asunto']}")
    print("-" * 72)
    print(f["Cuerpo"])
    print("-" * 72)
    motivo = _comprobar_enviable(f)
    print(f"NO SE PUEDE MANDAR: {motivo}" if motivo else "listo para mandar con: send "
          f"{f['ID']} --yes")
    return 0


def _resend(payload: dict, idempotencia: str) -> dict:
    req = urllib.request.Request(
        RESEND_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "authorization": f"Bearer {credencial('RESEND_API_KEY')}",
            "content-type": "application/json",
            # Identificarse tal cual; el UA por defecto de urllib lo bloquea Cloudflare.
            "user-agent": "entreinteriores-outreach/1.0 (+https://entreinteriores.com)",
            # Si la red corta tras enviar y se reintenta, Resend no lo manda dos veces.
            # Lleva el hash del texto: si se cancela y se reprograma con otro texto,
            # la misma clave devolvería el envío cancelado en vez de crear uno nuevo.
            "idempotency-key": idempotencia,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60, context=TLS) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        sys.exit(f"Resend respondió {e.code}: {e.read().decode('utf-8', 'replace')}")


def cmd_send(args) -> int:
    if not args.yes:
        sys.exit("falta --yes: cada envío necesita el OK explícito de David")
    cols, filas = leer()
    f = fila(filas, args.id)
    motivo = _comprobar_enviable(f)
    if motivo:
        sys.exit(f"no se manda: {motivo}")

    nombre = f["Persona"] if f["Persona"] and not f["Persona"].startswith("Redacción") else None
    remitente = email.utils.formataddr((REMITENTE["name"], REMITENTE["email"]))
    huella = hashlib.sha256(
        f"{f['Email']}|{f['Asunto']}|{f['Cuerpo']}|{args.at or ''}".encode()
    ).hexdigest()[:16]
    payload = {
        "from": remitente,
        "to": [email.utils.formataddr((nombre, f["Email"])) if nombre else f["Email"]],
        "bcc": [REMITENTE["email"]],
        "reply_to": remitente,
        "subject": f["Asunto"],
        # Solo `text`, sin `html`: Resend no rastrea si no se activa en el dominio, y
        # sin HTML no hay nada que reescribir.
        "text": f["Cuerpo"],
    }
    if args.at:
        # Resend lo guarda y lo manda a esa hora; hasta entonces se puede cancelar
        # desde su panel (Emails › el correo › Cancel).
        payload["scheduled_at"] = args.at
    cuerpo = _resend(payload, f"outreach-{f['ID']}-{huella}")

    f["Mandado (fecha)"] = args.at[:16].replace("T", " ") if args.at else date.today().isoformat()
    f["messageId"] = cuerpo.get("id", "")
    escribir(cols, filas)
    accion = f"programado para {args.at}" if args.at else "mandado"
    print(f"{accion} a {f['Email']} · messageId {f['messageId']}")
    return 0


def _decodificar(valor: str | None) -> str:
    if not valor:
        return ""
    partes = email.header.decode_header(valor)
    return "".join(
        (t.decode(c or "utf-8", "replace") if isinstance(t, bytes) else t) for t, c in partes
    )


def _texto_plano(msg: email.message.Message) -> str:
    for parte in msg.walk():
        if parte.get_content_type() == "text/plain" and not parte.get_filename():
            carga = parte.get_payload(decode=True) or b""
            return carga.decode(parte.get_content_charset() or "utf-8", "replace")
    return ""


def _extracto(msg: email.message.Message) -> str:
    lineas = [ln for ln in _texto_plano(msg).splitlines() if ln.strip() and not ln.startswith(">")]
    return " ".join(lineas)[:400]


def _abrir_buzon() -> imaplib.IMAP4_SSL:
    imap = imaplib.IMAP4_SSL("imap.gmail.com", ssl_context=TLS)
    imap.login(credencial("GMAIL_USER"), credencial("GMAIL_APP_PASSWORD"))
    # La carpeta «Todos» cambia de nombre con el idioma de Gmail («[Gmail]/All Mail»,
    # «[Gmail]/Todos»…): se busca por su atributo \All, no por el nombre.
    _, carpetas = imap.list()
    todos = next(
        (c.decode().rsplit(' "/" ', 1)[-1] for c in carpetas or [] if b"\\All" in c),
        None,
    )
    if not todos:
        sys.exit("no encuentro la carpeta de todos los mensajes (atributo \\All)")
    # readonly=True manda EXAMINE: nada cambia de estado en el buzón.
    typ, _ = imap.select(todos, readonly=True)
    if typ != "OK":
        sys.exit(f"no se pudo abrir {todos}")
    return imap


def cmd_replies(args) -> int:
    _, filas = leer()
    por_dominio: dict[str, dict] = {}
    for f in filas:
        if "@" in f["Email"]:
            por_dominio[f["Email"].split("@", 1)[1].lower()] = f

    imap = _abrir_buzon()
    try:
        consulta = (f"to:hola@entreinteriores.com -from:hola@entreinteriores.com "
                    f"newer_than:{args.dias}d")
        typ, data = imap.search(None, "X-GM-RAW", f'"{consulta}"')
        ids = data[0].split() if typ == "OK" and data and data[0] else []
        print(f"{len(ids)} correos a hola@ en los últimos {args.dias} días\n")
        for num in ids[-args.max:]:
            # BODY.PEEK no marca como leído.
            typ, partes = imap.fetch(num, "(BODY.PEEK[])")
            if typ != "OK" or not partes or not isinstance(partes[0], tuple):
                continue
            msg = email.message_from_bytes(partes[0][1])
            remitente = email.utils.parseaddr(msg.get("From", ""))[1].lower()
            dominio = remitente.split("@", 1)[-1]
            f = por_dominio.get(dominio)
            print(f"— {msg.get('Date', '')}")
            print(f"  De: {_decodificar(msg.get('From'))}")
            print(f"  Asunto: {_decodificar(msg.get('Subject'))}")
            print(f"  Fila: {f['ID'] + ' · ' + f['Medio'] if f else '(no casa con ningún medio)'}")
            if args.completo:
                cita = [ln for ln in _texto_plano(msg).splitlines() if not ln.startswith(">")]
                print("\n".join("  " + ln for ln in cita) + "\n")
            else:
                print(f"  {_extracto(msg)}\n")
    finally:
        with contextlib.suppress(Exception):
            imap.logout()
    return 0


# Con un buzón genérico el dominio no identifica al medio: hay que casar la dirección.
_DOMINIOS_PUBLICOS = {"gmail.com", "hotmail.com", "outlook.com", "live.com", "yahoo.es",
                      "yahoo.com", "icloud.com", "me.com", "protonmail.com"}


def _ultimo_recibido(imap: imaplib.IMAP4_SSL, f: dict) -> email.message.Message | None:
    destino = f["Email"].lower()
    dominio = destino.split("@", 1)[1]
    remitentes = [destino] + ([] if dominio in _DOMINIOS_PUBLICOS else [dominio])
    for de in remitentes:
        consulta = f"to:hola@entreinteriores.com from:{de} newer_than:90d"
        typ, data = imap.search(None, "X-GM-RAW", f'"{consulta}"')
        ids = data[0].split() if typ == "OK" and data and data[0] else []
        if ids:
            typ, partes = imap.fetch(ids[-1], "(BODY.PEEK[])")
            if typ == "OK" and partes and isinstance(partes[0], tuple):
                return email.message_from_bytes(partes[0][1])
    return None


def cmd_reply(args) -> int:
    cols, filas = leer()
    f = fila(filas, args.id)
    if "@" not in f["Email"]:
        sys.exit(f"sin email válido: «{f['Email']}»")
    texto = Path(args.texto).read_text(encoding="utf-8").strip() + "\n"
    adjuntos = [Path(a) for a in args.adjunto or []]
    for a in adjuntos:
        if not a.is_file():
            sys.exit(f"no existe el adjunto {a}")

    imap = _abrir_buzon()
    try:
        original = _ultimo_recibido(imap, f)
    finally:
        with contextlib.suppress(Exception):
            imap.logout()
    if original is None:
        sys.exit(f"no hay ningún correo de {f['Medio']} al que contestar")

    # Se rehace la dirección: Resend rechaza un «<a@b>» sin nombre delante (422).
    nombre_para, email_para = email.utils.parseaddr(
        _decodificar(original.get("Reply-To") or original.get("From", ""))
    )
    if "@" not in email_para:
        sys.exit(f"no se entiende la dirección del remitente: «{original.get('From')}»")
    para = email.utils.formataddr((nombre_para, email_para)) if nombre_para else email_para
    # Un asunto largo llega plegado en varias líneas: se deja en una.
    asunto = " ".join(_decodificar(original.get("Subject")).split())
    # Un «Re:» sin nada detrás (quien contestó borró el asunto) no dice de qué va el hilo:
    # se recupera el asunto con el que se abrió.
    if asunto.lower().rstrip(": ") in ("", "re", "rv", "fw", "fwd"):
        asunto = " ".join(f["Asunto"].split())
    if not asunto.lower().startswith("re:"):
        asunto = f"Re: {asunto}"
    message_id = (original.get("Message-ID") or "").strip()
    # En un hilo largo, `References` llega plegado en varias líneas (RFC 5322), y
    # Resend devuelve 422 si la cabecera lleva saltos: se aplana el espacio en blanco.
    referencias = " ".join(f"{original.get('References') or ''} {message_id}".split())

    print(f"De:      {REMITENTE['name']} <{REMITENTE['email']}>")
    print(f"Para:    {_decodificar(para)}")
    print(f"Asunto:  {asunto}")
    print(f"Hilo:    {message_id or '(sin Message-ID: irá suelto)'}")
    for a in adjuntos:
        print(f"Adjunto: {a.name} ({a.stat().st_size / 1024:.0f} KB)")
    print("-" * 72)
    print(texto, end="")
    print("-" * 72)
    if not args.yes:
        print("vista previa: para mandarlo, repite con --yes")
        return 0

    remitente = email.utils.formataddr((REMITENTE["name"], REMITENTE["email"]))
    payload = {
        "from": remitente,
        "to": [para],
        "bcc": [REMITENTE["email"]],
        "reply_to": remitente,
        "subject": asunto,
        "text": texto,
    }
    if message_id:
        payload["headers"] = {"In-Reply-To": message_id, "References": referencias}
    if adjuntos:
        payload["attachments"] = [
            {"filename": a.name, "content": base64.b64encode(a.read_bytes()).decode("ascii")}
            for a in adjuntos
        ]
    huella = hashlib.sha256(
        f"{para}|{asunto}|{texto}|{[a.name for a in adjuntos]}".encode()
    ).hexdigest()[:16]
    if args.at:
        # Como en `send`: Resend lo guarda y lo manda a esa hora; hasta entonces se cancela en su panel.
        payload["scheduled_at"] = args.at
    cuerpo = _resend(payload, f"reply-{f['ID']}-{huella}")

    nota = f"contestado {date.today().isoformat()}"
    f["Respuesta"] = f"{f['Respuesta']} · {nota}" if f.get("Respuesta") else nota
    escribir(cols, filas)
    print(f"contestado a {para} · messageId {cuerpo.get('id', '')}")
    return 0


def _original_enviado(imap: imaplib.IMAP4_SSL, f: dict) -> email.message.Message | None:
    """La copia en BCC del primer correo: es la que lleva el Message-ID que vio el medio."""
    consulta = f"from:hola@entreinteriores.com to:{f['Email'].lower()} newer_than:90d"
    typ, data = imap.search(None, "X-GM-RAW", f'"{consulta}"')
    ids = data[0].split() if typ == "OK" and data and data[0] else []
    asunto = " ".join(f["Asunto"].split())
    for num in ids:
        typ, partes = imap.fetch(num, "(BODY.PEEK[])")
        if typ != "OK" or not partes or not isinstance(partes[0], tuple):
            continue
        msg = email.message_from_bytes(partes[0][1])
        # Un «Re:» nuestro posterior también casa con la búsqueda: solo vale el original.
        if " ".join(_decodificar(msg.get("Subject")).split()) == asunto:
            return msg
    return None


def _comprobar_insistible(f: dict) -> str | None:
    if not f["Mandado (fecha)"]:
        return "no se ha mandado el primer correo"
    if f.get("Respuesta"):
        return f"ya respondió: {f['Respuesta'][:80]}"
    if f.get("Seguimiento (fecha)"):
        return f"ya se insistió el {f['Seguimiento (fecha)']}"
    if "@" not in f["Email"]:
        return f"sin email válido: «{f['Email']}»"
    enviado = datetime.strptime(f["Mandado (fecha)"][:10], "%Y-%m-%d").date()
    if date.today() - enviado < timedelta(days=DIAS_INSISTENCIA):
        return f"solo han pasado {(date.today() - enviado).days} días"
    return None


def cmd_followup(args) -> int:
    cols, filas = leer()
    f = fila(filas, args.id)
    motivo = _comprobar_insistible(f)
    if motivo:
        sys.exit(f"no se insiste: {motivo}")
    texto = Path(args.texto).read_text(encoding="utf-8").strip() + "\n"

    imap = _abrir_buzon()
    try:
        original = _original_enviado(imap, f)
    finally:
        with contextlib.suppress(Exception):
            imap.logout()
    if original is None:
        # Sin hilo, el seguimiento llegaría suelto y sin contexto: mejor no mandarlo.
        sys.exit(f"no encuentro en el Gmail la copia del correo original a {f['Email']}")

    message_id = (original.get("Message-ID") or "").strip()
    if not message_id:
        sys.exit("el correo original no tiene Message-ID: el seguimiento iría suelto")
    asunto = f"Re: {' '.join(f['Asunto'].split())}"
    nombre = f["Persona"] if f["Persona"] and not f["Persona"].startswith("Redacción") else None
    para = email.utils.formataddr((nombre, f["Email"])) if nombre else f["Email"]

    print(f"De:      {REMITENTE['name']} <{REMITENTE['email']}>")
    print(f"Para:    {para}")
    print(f"Asunto:  {asunto}")
    print(f"Hilo:    {message_id} ({original.get('Date', '')})")
    print("-" * 72)
    print(texto, end="")
    print("-" * 72)
    if not args.yes:
        print(f"vista previa: para mandarlo, followup {f['ID']} --texto {args.texto} --yes")
        return 0

    remitente = email.utils.formataddr((REMITENTE["name"], REMITENTE["email"]))
    payload = {
        "from": remitente,
        "to": [para],
        "bcc": [REMITENTE["email"]],
        "reply_to": remitente,
        "subject": asunto,
        "text": texto,
        "headers": {"In-Reply-To": message_id, "References": message_id},
    }
    huella = hashlib.sha256(f"{para}|{asunto}|{texto}".encode()).hexdigest()[:16]
    cuerpo = _resend(payload, f"followup-{f['ID']}-{huella}")

    f["Seguimiento (fecha)"] = date.today().isoformat()
    escribir(cols, filas)
    print(f"seguimiento mandado a {para} · messageId {cuerpo.get('id', '')}")
    return 0


def cmd_followups(_args) -> int:
    _, filas = leer()
    hoy = date.today()
    hay = False
    for f in filas:
        if not f["Mandado (fecha)"] or f.get("Respuesta") or f.get("Seguimiento (fecha)"):
            continue
        enviado = datetime.strptime(f["Mandado (fecha)"][:10], "%Y-%m-%d").date()
        if hoy - enviado < timedelta(days=DIAS_INSISTENCIA):
            continue
        hay = True
        print(f"{f['ID']:>3}  {f['Medio']} <{f['Email']}> · mandado el {f['Mandado (fecha)']} "
              f"({(hoy - enviado).days} días, sin respuesta)")
    if not hay:
        print(f"nada que insistir (umbral: {DIAS_INSISTENCIA} días sin respuesta)")
    return 0


def main() -> int:
    global CSV_PATH, DIAS_INSISTENCIA
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    # Cada campaña lleva su propio registro: la del homenaje (diciembre de 2026)
    # va en `outreach_homenaje.csv` y no se mezcla con la del estudio (octubre).
    ap.add_argument("--csv", help=f"registro de la campaña (por defecto {CSV_PATH.name})")
    ap.add_argument("--dias", type=int, default=DIAS_INSISTENCIA,
                    help="días sin respuesta antes de poder insistir")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").set_defaults(fn=cmd_list)
    p = sub.add_parser("preview")
    p.add_argument("id")
    p.set_defaults(fn=cmd_preview)
    s = sub.add_parser("send")
    s.add_argument("id")
    s.add_argument("--yes", action="store_true")
    s.add_argument("--at", help="programarlo en Resend, ISO 8601 con zona: 2026-10-08T06:00:00+02:00")
    s.set_defaults(fn=cmd_send)
    r = sub.add_parser("replies")
    r.add_argument("--dias", type=int, default=60)
    r.add_argument("--max", type=int, default=30)
    r.add_argument("--completo", action="store_true", help="el texto entero, no el extracto")
    r.set_defaults(fn=cmd_replies)
    c = sub.add_parser("reply")
    c.add_argument("id")
    c.add_argument("--texto", required=True, help="fichero con el cuerpo, en texto plano")
    c.add_argument("--adjunto", action="append", help="repetible")
    c.add_argument("--at", help="programarlo en Resend, ISO 8601 con zona: 2026-12-01T09:00:00+01:00")
    c.add_argument("--yes", action="store_true")
    c.set_defaults(fn=cmd_reply)
    sub.add_parser("followups").set_defaults(fn=cmd_followups)
    u = sub.add_parser("followup")
    u.add_argument("id")
    u.add_argument("--texto", required=True, help="fichero con el cuerpo, en texto plano")
    u.add_argument("--yes", action="store_true")
    u.set_defaults(fn=cmd_followup)
    args = ap.parse_args()
    if args.csv:
        CSV_PATH = Path(args.csv).resolve()
    DIAS_INSISTENCIA = args.dias
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
