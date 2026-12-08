"""¿Es quien dice ser? Verificación de un bot por su IP.

  - **verificado**: la IP está en los rangos que publica el operador, o su DNS
    inverso acaba en el dominio del operador y el DNS directo de ese nombre vuelve
    a la misma IP (sin la vuelta, cualquiera pondría su DNS inverso a «googlebot.com»).
  - **no_coincide**: dice ser un bot que se puede verificar y su IP no casa con nada de
    lo que publica el operador. Posible suplantación, pero no se afirma: las listas
    no siempre están completas (69.59.197.165 decía ser GoogleOther, no estaba en
    ninguna lista y era cache.google.com).
  - **firmado**: no hay forma de comprobar la IP, pero trae la cabecera
    Signature-Agent del dominio que le toca. En v1 no se comprueba la firma
    criptográfica (RFC 9421): solo que el dominio declarado es el esperado.
  - **no_verificable**: el operador no publica nada con qué comprobarlo (Meta,
    Bytespider…), o los rangos aún no se han descargado. Ante la duda, nunca «no_coincide».
  - None: no es un bot.

Los rangos se descargan una vez al día (`descargar_rangos`) y viven en la tabla
`bot_ip_ranges`; aquí se reciben ya cargados en `Rangos`.
"""
from __future__ import annotations

import ipaddress
import re
import socket
from collections.abc import Iterable
from dataclasses import dataclass, field

from app.services.accesos.clasificador import Clasificacion

_PREFIJO = re.compile(r'"(?:ipv4Prefix|ipv6Prefix|ip_prefix)"\s*:\s*"([^"]+)"')


def extraer_prefijos(texto: str) -> list[str]:
    """Prefijos CIDR de una lista publicada. Vale para el JSON estándar de Google y
    OpenAI y para las páginas HTML de Amazon (IPs sin máscara → /32 o /128)."""
    out = []
    for valor in _PREFIJO.findall(texto or ""):
        try:
            out.append(str(ipaddress.ip_network(valor.strip(), strict=False)))
        except ValueError:
            continue
    return out


@dataclass
class Rangos:
    """{fuente: [redes]}. Una fuente sin redes cuenta como «no descargada»."""
    por_fuente: dict[str, list] = field(default_factory=dict)

    @classmethod
    def desde(cls, filas: Iterable[tuple[str, str]]) -> Rangos:
        r: dict[str, list] = {}
        for fuente, cidr in filas:
            try:
                r.setdefault(fuente, []).append(ipaddress.ip_network(cidr, strict=False))
            except ValueError:
                continue
        return cls(r)

    def cargada(self, fuente: str) -> bool:
        return bool(self.por_fuente.get(fuente))

    def contiene(self, fuente: str, ip: str) -> bool:
        try:
            d = ipaddress.ip_address(ip)
        except ValueError:
            return False
        return any(d in red for red in self.por_fuente.get(fuente, ()) if red.version == d.version)


class DnsInverso:
    """DNS inverso con confirmación directa, con caché por IP (una pasada de ingesta
    ve la misma IP de Googlebot cientos de veces)."""

    consulta = True

    def __init__(self, timeout: float = 2.0):
        self._cache: dict[str, str | None] = {}
        self.timeout = timeout

    def nombre_confirmado(self, ip: str) -> str | None:
        if ip in self._cache:
            return self._cache[ip]
        nombre = None
        anterior = socket.getdefaulttimeout()
        socket.setdefaulttimeout(self.timeout)
        try:
            host = socket.gethostbyaddr(ip)[0].rstrip(".").lower()
            direcciones = {a[4][0] for a in socket.getaddrinfo(host, None)}
            if ip in direcciones:
                nombre = host
        except (OSError, UnicodeError):
            nombre = None
        finally:
            socket.setdefaulttimeout(anterior)
        self._cache[ip] = nombre
        return nombre


def _sufijo_ok(host: str, sufijos: Iterable[str]) -> bool:
    return any(host == s or host.endswith("." + s) for s in sufijos)


class SinDns(DnsInverso):
    """Para ingerir deprisa (`--sin-dns`). No pregunta, así que tampoco puede decir que
    la IP no cuadre: un bot que solo se verifica por DNS queda «no_verificable». Antes
    respondía «sin nombre» y PetalBot y Baiduspider salían como «no_coincide» (1.395
    peticiones en local frente a 86 en prod, 02-12-2026)."""

    consulta = False

    def nombre_confirmado(self, ip: str) -> str | None:
        return None


def verificar(c: Clasificacion, ip: str | None, firma: str | None, rangos: Rangos,
              dns: DnsInverso | None = None) -> str | None:
    if not c.es_bot:
        return None
    if c.clase in ("escaner", "script", "otro_bot") and not c.verificar and not c.rdns:
        return None if c.clase != "otro_bot" or not firma else "firmado"
    if not ip:
        return "no_verificable"
    comprobable = False
    for fuente in c.verificar:
        if rangos.cargada(fuente):
            comprobable = True
            if rangos.contiene(fuente, ip):
                return "verificado"
    if c.rdns and dns is not None and dns.consulta:
        comprobable = True
        host = dns.nombre_confirmado(ip)
        if host and _sufijo_ok(host, c.rdns):
            return "verificado"
    if comprobable:
        return "no_coincide"
    if c.firma_esperada and firma == c.firma_esperada:
        return "firmado"
    return "no_verificable"
