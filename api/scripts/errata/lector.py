"""Erratas que manda un lector con su email: leer, cerrar y contestar.

Corre en el HOST, no en docker, igual que `scripts/pr/outreach.py`, de donde saca las
credenciales y el envío por Resend. Lo usa la skill `errata-lector` (.claude/skills/):

    python3 -I api/scripts/errata/lector.py pendientes
    python3 -I api/scripts/errata/lector.py ver 56
    python3 -I api/scripts/errata/lector.py cerrar 56 --estado rejected --nota "…"        # vista previa
    python3 -I api/scripts/errata/lector.py cerrar 56 --estado rejected --nota "…" --yes
    python3 -I api/scripts/errata/lector.py avisar-david 56 --texto aviso.txt [--yes]
    python3 -I api/scripts/errata/lector.py agradecer 56 --texto gracias.txt [--yes]
    python3 -I api/scripts/errata/lector.py borrador 56 --texto borrador.txt [--yes]

Reglas que el script hace cumplir:
  · Todo lo que escribe o manda exige `--yes`; sin él solo enseña lo que haría.
  · `agradecer` (el correo de «ya está corregido») solo sale si la errata está `applied`:
    no se le dice a nadie que algo está corregido antes de corregirlo.
  · `borrador` no envía nada: lo deja en los Borradores de Gmail para que David lo revise.
    Si ya había uno para ese lector con el mismo asunto, lo sustituye.
  · El aviso a David dice en el asunto si la errata se corrigió o no, según su estado.
  · Solo texto plano y sin seguimiento, como el outreach (Resend, nunca Brevo).
  · Ningún email ni nombre de lector se escribe en el repo, que es público: viven en la BD.

La BD de prod se lee y se escribe por `ssh robelyrics` + `docker exec robelyrics-api`.
"""
from __future__ import annotations

import argparse
import contextlib
import email.message
import email.utils
import hashlib
import imaplib
import json
import shlex
import subprocess
import sys
import time
from pathlib import Path

# `python3 -I` no mete la carpeta del script en sys.path: se añade la de `pr/` a mano.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pr"))
from outreach import REMITENTE, TLS, _resend, credencial  # noqa: E402

SSH_HOST = "robelyrics"
CONTENEDOR = "robelyrics-api"
SITE = "https://entreinteriores.com"
ASUNTO_LECTOR = "Tu aviso en Entre Interiores"
CARPETA_BORRADORES = "[Gmail]/Borradores"
ESTADOS_ABIERTOS = ("pending", "needs_human")


# --------------------------------------------------------------------------- #
# Prod
# --------------------------------------------------------------------------- #
_CODIGO_PROD = r'''
import json, sys
from datetime import datetime, timezone
from sqlalchemy import select
from app.db.session import SessionLocal
from app.db.models import ErrataReport

args = json.loads(sys.argv[1])

def a_dict(r):
    return {
        "id": r.id, "status": r.status, "target_type": r.target_type,
        "target_id": r.target_id, "field": r.field,
        "reported_wrong": r.reported_wrong, "suggested_right": r.suggested_right,
        "note": r.note, "contact_name": r.contact_name, "contact_email": r.contact_email,
        "resolution_note": r.resolution_note,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "resolved_at": r.resolved_at.isoformat() if r.resolved_at else None,
    }

db = SessionLocal()
try:
    if args["op"] == "pendientes":
        q = select(ErrataReport).order_by(ErrataReport.created_at)
        if not args.get("todas"):
            q = q.where(ErrataReport.status.in_(args["abiertos"]))
        out = [a_dict(r) for r in db.scalars(q)]
    elif args["op"] == "ver":
        r = db.get(ErrataReport, args["id"])
        out = a_dict(r) if r else None
    elif args["op"] == "cerrar":
        # Misma lógica que POST /errata/admin/{id}/resolve.
        r = db.get(ErrataReport, args["id"])
        if r is None:
            out = None
        else:
            r.status = args["estado"]
            r.resolution_note = args["nota"]
            r.resolved_at = datetime.now(timezone.utc)
            db.commit()
            out = a_dict(r)
    print("__JSON__" + json.dumps(out, ensure_ascii=False))
finally:
    db.close()
'''


def prod(op: str, **kw) -> object:
    payload = json.dumps({"op": op, "abiertos": list(ESTADOS_ABIERTOS), **kw})
    # El código va por stdin y los argumentos como JSON en argv: lo único que pasa por el
    # shell remoto es ese JSON, entrecomillado con shlex.
    remoto = f"docker exec -i {CONTENEDOR} python - {shlex.quote(payload)}"
    res = subprocess.run(
        ["ssh", SSH_HOST, remoto], input=_CODIGO_PROD, capture_output=True, text=True, timeout=120
    )
    if res.returncode != 0:
        sys.exit(f"falló la consulta a prod:\n{res.stderr.strip()[-2000:]}")
    for linea in res.stdout.splitlines():
        if linea.startswith("__JSON__"):
            return json.loads(linea[len("__JSON__"):])
    sys.exit(f"prod no devolvió JSON:\n{res.stdout[-2000:]}")


def errata(ident: int) -> dict:
    r = prod("ver", id=ident)
    if not r:
        sys.exit(f"no existe la errata {ident}")
    return r


def pagina(r: dict) -> str:
    campo = r.get("field") or ""
    return SITE + campo[len("page:"):] if campo.startswith("page:") else campo or "—"


def describir(r: dict) -> str:
    quien = " · ".join(x for x in (r.get("contact_name"), r.get("contact_email")) if x)
    lineas = [
        f"#{r['id']} [{r['status']}] {r['target_type']} · {pagina(r)}",
        f"  de:        {quien or 'anónimo'}  ({(r.get('created_at') or '')[:16]})",
    ]
    for etiqueta, clave in (("mal", "reported_wrong"), ("bien", "suggested_right"), ("nota", "note")):
        if r.get(clave):
            lineas.append(f"  {etiqueta + ':':<10} {r[clave]}")
    if r.get("resolution_note"):
        lineas.append(f"  cierre:    {r['resolution_note']}")
    return "\n".join(lineas)


# --------------------------------------------------------------------------- #
# Comandos
# --------------------------------------------------------------------------- #
def cmd_pendientes(args) -> int:
    filas = prod("pendientes", todas=args.todas) or []
    if not filas:
        print("no hay erratas abiertas")
    for r in filas:
        print(describir(r) + "\n")
    return 0


def cmd_ver(args) -> int:
    print(describir(errata(args.id)))
    return 0


def cmd_cerrar(args) -> int:
    r = errata(args.id)
    print(describir(r))
    print(f"\n→ pasaría a «{args.estado}» con la nota: {args.nota}")
    if not args.yes:
        print("vista previa: para cerrarla, repite con --yes")
        return 0
    r = prod("cerrar", id=args.id, estado=args.estado, nota=args.nota)
    print(f"cerrada: #{r['id']} {r['status']} ({r['resolved_at']})")
    return 0


def _texto(ruta: str) -> str:
    texto = Path(ruta).read_text(encoding="utf-8").strip()
    if not texto:
        sys.exit(f"{ruta} está vacío")
    return texto + "\n"


def _enviar(para: str, asunto: str, texto: str, idempotencia: str, *, bcc: bool, yes: bool) -> int:
    print(f"De:      {REMITENTE['name']} <{REMITENTE['email']}>")
    print(f"Para:    {para}")
    print(f"Asunto:  {asunto}")
    print("-" * 72)
    print(texto, end="")
    print("-" * 72)
    if not yes:
        print("vista previa: para mandarlo, repite con --yes")
        return 0
    remitente = email.utils.formataddr((REMITENTE["name"], REMITENTE["email"]))
    payload = {"from": remitente, "to": [para], "reply_to": remitente,
               "subject": asunto, "text": texto}
    if bcc:
        # Copia en hola@: así el hilo queda en el Gmail de David y puede seguir la conversación.
        payload["bcc"] = [REMITENTE["email"]]
    huella = hashlib.sha256(f"{para}|{asunto}|{texto}".encode()).hexdigest()[:16]
    cuerpo = _resend(payload, f"{idempotencia}-{huella}")
    print(f"enviado · id de Resend {cuerpo.get('id', '')}")
    return 0


def _para_lector(r: dict) -> str:
    correo = (r.get("contact_email") or "").strip()
    if "@" not in correo:
        sys.exit(f"la errata #{r['id']} no trae email: solo se avisa a David")
    nombre = (r.get("contact_name") or "").strip()
    return email.utils.formataddr((nombre, correo)) if nombre else correo


def cmd_avisar_david(args) -> int:
    r = errata(args.id)
    if r["status"] in ESTADOS_ABIERTOS:
        sys.exit(f"la errata #{r['id']} sigue «{r['status']}»: ciérrala antes de avisar")
    estado = "corregida" if r["status"] == "applied" else "sin verificar, no se ha tocado"
    asunto = f"[Errata #{r['id']}] {estado} · {pagina(r).replace(SITE, '') or '—'}"
    texto = _texto(args.texto)
    return _enviar(credencial("GMAIL_USER"), asunto, texto, f"errata-{r['id']}-david",
                   bcc=False, yes=args.yes)


def cmd_agradecer(args) -> int:
    r = errata(args.id)
    if r["status"] != "applied":
        sys.exit(
            f"la errata #{r['id']} está «{r['status']}»: el «ya está corregido» solo sale de una "
            "errata aplicada. Si no se pudo verificar, usa `borrador`."
        )
    return _enviar(_para_lector(r), ASUNTO_LECTOR, _texto(args.texto),
                   f"errata-{r['id']}-gracias", bcc=True, yes=args.yes)


def _abrir_borradores() -> imaplib.IMAP4_SSL:
    imap = imaplib.IMAP4_SSL("imap.gmail.com", ssl_context=TLS)
    imap.login(credencial("GMAIL_USER"), credencial("GMAIL_APP_PASSWORD"))
    typ, _ = imap.select(f'"{CARPETA_BORRADORES}"')
    if typ != "OK":
        sys.exit(f"no se pudo abrir {CARPETA_BORRADORES}")
    return imap


def cmd_borrador(args) -> int:
    r = errata(args.id)
    if r["status"] == "applied" and not args.parcial:
        sys.exit(
            f"la errata #{r['id']} está aplicada: al lector se le contesta con `agradecer`. "
            "Si solo se corrigió una parte, repite con --parcial."
        )
    para = _para_lector(r)
    texto = _texto(args.texto)
    msg = email.message.EmailMessage()
    msg["From"] = email.utils.formataddr((REMITENTE["name"], REMITENTE["email"]))
    msg["To"] = para
    msg["Subject"] = ASUNTO_LECTOR
    msg["Date"] = email.utils.formatdate(localtime=True)
    msg["Message-ID"] = email.utils.make_msgid(domain="entreinteriores.com")
    msg.set_content(texto)

    print(f"Borrador en Gmail ({CARPETA_BORRADORES}), sin enviar")
    print(f"De:      {msg['From']}")
    print(f"Para:    {para}")
    print(f"Asunto:  {ASUNTO_LECTOR}")
    print("-" * 72)
    print(texto, end="")
    print("-" * 72)
    if not args.yes:
        print("vista previa: para dejarlo en Borradores, repite con --yes")
        return 0

    correo = r["contact_email"].strip()
    imap = _abrir_borradores()
    try:
        typ, data = imap.search(None, "X-GM-RAW", f'"to:{correo} subject:({ASUNTO_LECTOR})"')
        viejos = data[0].split() if typ == "OK" and data and data[0] else []
        for num in viejos:
            imap.store(num, "+FLAGS", "\\Deleted")
        if viejos:
            imap.expunge()
            print(f"sustituidos {len(viejos)} borrador(es) anteriores para ese lector")
        typ, resp = imap.append(
            f'"{CARPETA_BORRADORES}"', "(\\Draft)",
            imaplib.Time2Internaldate(time.time()), msg.as_bytes(),
        )
        if typ != "OK":
            sys.exit(f"Gmail no aceptó el borrador: {resp}")
    finally:
        with contextlib.suppress(Exception):
            imap.logout()
    print("borrador guardado en Gmail")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("pendientes", help="erratas abiertas con su contacto")
    p.add_argument("--todas", action="store_true", help="también las cerradas")
    p.set_defaults(fn=cmd_pendientes)

    p = sub.add_parser("ver", help="una errata entera")
    p.add_argument("id", type=int)
    p.set_defaults(fn=cmd_ver)

    p = sub.add_parser("cerrar", help="applied (tras corregir) o rejected (sin verificar)")
    p.add_argument("id", type=int)
    p.add_argument("--estado", required=True, choices=("applied", "rejected"))
    p.add_argument("--nota", required=True)
    p.add_argument("--yes", action="store_true")
    p.set_defaults(fn=cmd_cerrar)

    p = sub.add_parser("avisar-david", help="correo a David con la evidencia")
    p.add_argument("id", type=int)
    p.add_argument("--texto", required=True)
    p.add_argument("--yes", action="store_true")
    p.set_defaults(fn=cmd_avisar_david)

    p = sub.add_parser("agradecer", help="correo al lector: gracias, ya está corregido")
    p.add_argument("id", type=int)
    p.add_argument("--texto", required=True)
    p.add_argument("--yes", action="store_true")
    p.set_defaults(fn=cmd_agradecer)

    p = sub.add_parser("borrador", help="borrador en Gmail para el lector (no se envía)")
    p.add_argument("id", type=int)
    p.add_argument("--texto", required=True)
    p.add_argument("--parcial", action="store_true", help="aplicada solo en parte")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(fn=cmd_borrador)

    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
