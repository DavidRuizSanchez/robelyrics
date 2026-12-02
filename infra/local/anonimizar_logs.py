#!/usr/bin/env python3
"""Copia anónima de un log de acceso de Caddy, para guardarla para siempre (02-12-2026).

La política de privacidad permite IPs completas solo 30 días. Pasado ese plazo, el
bruto se borra y lo que queda es esta copia, con:

  - las IPs de visitante truncadas: /24 en IPv4 y /48 en IPv6 (`Cf-Connecting-Ip`,
    `X-Forwarded-For` y `client_ip`). `remote_ip` es Cloudflare y se deja tal cual,
    salvo que no lo sea (petición directa al servidor), que también se trunca;
  - sin `Cookie` ni `Authorization` (Caddy ya los redacta, pero no se guardan).

Uso: anonimizar_logs.py ENTRADA.log.gz SALIDA.jsonl.gz
Sin dependencias: va en la Mac junto a archivar_logs.sh, fuera del repo.
"""
from __future__ import annotations

import gzip
import ipaddress
import json
import os
import sys

FUERA = {"Cookie", "Authorization", "Proxy-Authorization"}
IP_DE_VISITANTE = ("Cf-Connecting-Ip", "X-Forwarded-For", "True-Client-Ip", "X-Real-Ip")


def truncar(valor: str) -> str:
    try:
        ip = ipaddress.ip_address(valor.strip())
    except ValueError:
        return "?"
    red = ipaddress.ip_network(f"{ip}/{24 if ip.version == 4 else 48}", strict=False)
    return str(red)


def truncar_lista(valor: str) -> str:
    # X-Forwarded-For puede traer varias IPs separadas por comas.
    return ", ".join(truncar(v) for v in valor.split(",") if v.strip())


def es_cloudflare(valor: str) -> bool:
    # Rangos publicados por Cloudflare (cloudflare.com/ips), comprobados el 02-12-2026.
    try:
        ip = ipaddress.ip_address(valor)
    except ValueError:
        return False
    return any(ip in ipaddress.ip_network(n) for n in _CLOUDFLARE)


_CLOUDFLARE = (
    "173.245.48.0/20 103.21.244.0/22 103.22.200.0/22 103.31.4.0/22 141.101.64.0/18 "
    "108.162.192.0/18 190.93.240.0/20 188.114.96.0/20 197.234.240.0/22 198.41.128.0/17 "
    "162.158.0.0/15 104.16.0.0/13 104.24.0.0/14 172.64.0.0/13 131.0.72.0/22 "
    "2400:cb00::/32 2606:4700::/32 2803:f800::/32 2405:b500::/32 2405:8100::/32 "
    "2a06:98c0::/29 2c0f:f248::/32"
).split()


def anonimizar(linea: str) -> str | None:
    try:
        r = json.loads(linea)
    except json.JSONDecodeError:
        return None
    req = r.get("request") or {}
    cab = req.get("headers") or {}
    for k in list(cab):
        if k in FUERA:
            del cab[k]
        elif k in IP_DE_VISITANTE:
            cab[k] = [truncar_lista(v) for v in cab[k]]
    if req.get("client_ip"):
        req["client_ip"] = truncar(req["client_ip"])
    if req.get("remote_ip") and not es_cloudflare(req["remote_ip"]):
        req["remote_ip"] = truncar(req["remote_ip"])
    return json.dumps(r, ensure_ascii=False, separators=(",", ":"))


def main() -> int:
    entrada, salida = sys.argv[1], sys.argv[2]
    tmp = salida + ".tmp"
    total = buenas = 0
    abrir = gzip.open if entrada.endswith(".gz") else open
    with abrir(entrada, "rt", encoding="utf-8", errors="replace") as fin, \
            gzip.open(tmp, "wt", encoding="utf-8") as fout:
        for linea in fin:
            total += 1
            out = anonimizar(linea)
            if out is not None:
                fout.write(out + "\n")
                buenas += 1
    os.replace(tmp, salida)
    print(f"{os.path.basename(entrada)}: {buenas} de {total} líneas")
    return 0 if buenas else 1


if __name__ == "__main__":
    sys.exit(main())
