"""Una línea del log de acceso de Caddy (formato JSON) → `Peticion`.

Lo que hay que saber de esas líneas, medido el 02-12-2026 sobre 107.890 peticiones:

  - Casi todo llega por Cloudflare: `remote_ip` es Cloudflare y la IP del visitante
    va en `Cf-Connecting-Ip`, su país en `Cf-Ipcountry`. Pero hay peticiones DIRECTAS
    al servidor, y en esas cualquiera puede escribir un `Cf-Connecting-Ip` falso:
    las cabeceras `Cf-*` solo se creen si `remote_ip` es de Cloudflare.
  - Las cabeceras vienen como listas (`{"User-Agent": ["…"]}`).
  - Caddy ya redacta `Cookie` y `Authorization`; aquí ni se leen.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit

# Rangos publicados por Cloudflare (https://www.cloudflare.com/ips-v4 e ips-v6),
# comprobados el 02-12-2026. Si cambian, una petición legítima se trataría como
# directa: se pierde su país, nada más.
CLOUDFLARE = tuple(ipaddress.ip_network(n) for n in (
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22",
    "141.101.64.0/18", "108.162.192.0/18", "190.93.240.0/20", "188.114.96.0/20",
    "197.234.240.0/22", "198.41.128.0/17", "162.158.0.0/15", "104.16.0.0/13",
    "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22",
    "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32", "2405:b500::/32",
    "2405:8100::/32", "2a06:98c0::/29", "2c0f:f248::/32",
))

MAX_PATH = 1000
MAX_QUERY = 500
MAX_UA = 1000
MAX_REFERER = 500


def es_cloudflare(ip: str | None) -> bool:
    try:
        direccion = ipaddress.ip_address(ip or "")
    except ValueError:
        return False
    return any(direccion in red for red in CLOUDFLARE)


@dataclass(frozen=True)
class Peticion:
    ts: datetime
    method: str
    host: str
    path: str
    query: str
    status: int
    bytes: int
    duration_ms: int
    ua: str
    ip: str | None
    remote_ip: str | None
    via_cloudflare: bool
    country: str | None
    referer: str | None
    referer_host: str | None
    # Señales de navegador real (las manda Chromium/Safari/Firefox y casi ningún bot).
    sec_ch_ua: bool
    sec_fetch: bool
    accept_language: bool
    rsc: bool
    signature_agent: str | None
    cf_ray: str | None
    next_cache: str | None
    line_hash: str


def _cab(headers: dict, nombre: str) -> str | None:
    valor = headers.get(nombre)
    if isinstance(valor, list):
        return str(valor[0]) if valor else None
    return str(valor) if valor is not None else None


def _primera_ip(valor: str | None) -> str | None:
    if not valor:
        return None
    ip = valor.split(",")[0].strip()
    try:
        return str(ipaddress.ip_address(ip))
    except ValueError:
        return None


_URL_EN_FIRMA = re.compile(r"https?://([^\"'\s,;/]+)")


def _dominio_firma(valor: str | None) -> str | None:
    """`g="https://agent.bot.goog"`, `"https://ahrefs.com"` o
    `sig2="https://iframely.com/.well-known/…"` → el dominio."""
    if not valor:
        return None
    m = _URL_EN_FIRMA.search(valor)
    return m.group(1).lower()[:255] if m else valor.strip().strip('"')[:255] or None


def _host(url: str | None) -> str | None:
    if not url:
        return None
    try:
        return (urlsplit(url).hostname or "").lower()[:255] or None
    except ValueError:
        return None


def parsear(linea: str) -> Peticion | None:
    """`None` si la línea no es una petición de acceso (o no se puede leer)."""
    try:
        r = json.loads(linea)
    except (json.JSONDecodeError, TypeError):
        return None
    req = r.get("request")
    if not isinstance(req, dict) or "ts" not in r:
        return None
    headers = req.get("headers") or {}
    remote_ip = req.get("remote_ip")
    via_cf = es_cloudflare(remote_ip)
    ip = _primera_ip(_cab(headers, "Cf-Connecting-Ip")) if via_cf else None
    ip = ip or _primera_ip(remote_ip)
    pais = (_cab(headers, "Cf-Ipcountry") or "").upper()[:2] if via_cf else ""
    uri = str(req.get("uri") or "/")
    partes = urlsplit(uri)
    referer = _cab(headers, "Referer")
    resp = r.get("resp_headers") or {}
    linea_limpia = linea.strip()
    return Peticion(
        ts=datetime.fromtimestamp(float(r["ts"]), UTC),
        method=str(req.get("method") or "")[:8],
        host=str(req.get("host") or "")[:255],
        path=(partes.path or "/")[:MAX_PATH],
        query=partes.query[:MAX_QUERY],
        status=int(r.get("status") or 0),
        bytes=int(r.get("size") or 0),
        duration_ms=int(round(float(r.get("duration") or 0) * 1000)),
        ua=(_cab(headers, "User-Agent") or "")[:MAX_UA],
        ip=ip,
        remote_ip=_primera_ip(remote_ip),
        via_cloudflare=via_cf,
        country=pais if pais and pais not in ("XX", "T1") else None,
        referer=referer[:MAX_REFERER] if referer else None,
        referer_host=_host(referer),
        sec_ch_ua="Sec-Ch-Ua" in headers,
        sec_fetch="Sec-Fetch-Mode" in headers,
        accept_language="Accept-Language" in headers,
        rsc=_cab(headers, "Rsc") == "1" or "_rsc=" in partes.query,
        signature_agent=_dominio_firma(_cab(headers, "Signature-Agent")),
        cf_ray=(_cab(headers, "Cf-Ray") or "")[:32] or None,
        next_cache=(_cab(resp, "X-Nextjs-Cache") or "")[:8] or None,
        line_hash=hashlib.sha1(linea_limpia.encode("utf-8", "replace")).hexdigest(),
    )
