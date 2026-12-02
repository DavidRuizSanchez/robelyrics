"""¿Quién hace cada petición? Dos ejes: lo que DICE ser y si se ha podido VERIFICAR.

Eje 1, la clase. Se decide en este orden:

  1. **propio**: nuestro monitor, lo que sale del propio servidor y el panel
     (`/biblioteca`). Medido el 02-12-2026: el monitor solo es el 10 % de todo; si
     no se aparta, infla cualquier gráfica.
  2. **escaner**: rutas que solo pide un escáner (`.env`, `.git`, `wp-login.php`…),
     sea cual sea su user-agent. 13.175 de los 14.303 404 del periodo venían de
     user-agents de navegador: así se disfrazan.
  3. **el registro** (`data/agentes.yaml`): el primero que casa, en orden.
  4. **la firma** (Web Bot Auth): si el user-agent no dice nada pero la cabecera
     Signature-Agent nombra a un agente conocido (Google-Agent, ChatGPT Agent).
  5. **otro_bot**: se declara bot (`bot`, `crawler`, `spider`…) y no está registrado.
  6. **navegador**: persona_probable si manda las cabeceras que manda un navegador
     real; si no, navegador_sospechoso. Medido: los Chrome de verdad (157-158)
     mandan `Sec-Ch-Ua`, `Sec-Fetch-*` y `Accept-Language` en el 99 % de las
     peticiones y casi no dan 404; los disfrazados (Chrome 131, un user-agent
     recortado a «…AppleWebKit/537.36») no mandan ninguna y dan 404 del 70 al 96 %.
     Ojo: un agente que conduce un navegador real no se distingue de una persona,
     así que las cifras de agentes son un SUELO.

Eje 2, la verificación: `verificacion.verificar` (rangos publicados o DNS inverso).
"""
from __future__ import annotations

import ipaddress
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from app.services.accesos.parseo import Peticion

CLASES_BOT = frozenset({"buscador", "ia_entrenamiento", "ia_busqueda", "ia_usuario", "agente",
                        "herramienta_seo", "preview", "servicio", "escaner", "script",
                        "otro_bot"})
CLASES_IA = frozenset({"ia_entrenamiento", "ia_busqueda", "ia_usuario", "agente"})

UA_PROPIO = re.compile(r"EntreInteriores-Monitor", re.I)
# IPs públicas propias (el servidor de prod: 9.300 peticiones del 16-11 al 01-12). Van en
# el .env (ACCESOS_IPS_PROPIAS) y no aquí: el repo es público y la IP de origen no se
# publica, porque permitiría saltarse Cloudflare.
IPS_PROPIAS = frozenset(
    ip.strip() for ip in os.environ.get("ACCESOS_IPS_PROPIAS", "").split(",") if ip.strip()
)
_SE_DECLARA_BOT = re.compile(r"bot\b|bot/|crawl|spider|slurp|fetch|scrap|archiver|"
                             r"preview|monitor|checker|scanner|indexer|http-client", re.I)
_NAVEGADOR = re.compile(r"^Mozilla/5\.0 \(")
_CHROMIUM = re.compile(r"Chrome/\d|CriOS/\d|Edg/\d|OPR/\d")
_WEBKIT_APPLE = re.compile(r"\((iPhone|iPad|Macintosh);.*AppleWebKit/60\d")
_FIREFOX_SAFARI = re.compile(r"Firefox/\d|FxiOS/\d|Version/[\d.]+ (Mobile/\S+ )?Safari/|GSA/\d")


@dataclass(frozen=True)
class Agente:
    nombre: str
    patron: re.Pattern
    clase: str
    operador: str | None
    verificar: tuple[str, ...]
    rdns: tuple[str, ...]
    firma: str | None


@dataclass(frozen=True)
class Clasificacion:
    clase: str
    nombre: str
    operador: str | None = None
    verificar: tuple[str, ...] = ()
    rdns: tuple[str, ...] = ()
    firma_esperada: str | None = None

    @property
    def es_bot(self) -> bool:
        return self.clase in CLASES_BOT


def _ruta_registro() -> Path:
    from app.services.jsonld_audit import ruta_data

    return ruta_data("agentes.yaml")


@lru_cache(maxsize=1)
def registro() -> dict:
    return yaml.safe_load(_ruta_registro().read_text(encoding="utf-8")) or {}


@lru_cache(maxsize=1)
def agentes() -> tuple[Agente, ...]:
    out = []
    for a in registro().get("agentes", []):
        out.append(Agente(
            nombre=a["nombre"], patron=re.compile(a["patron"], re.I), clase=a["clase"],
            operador=a.get("operador"), verificar=tuple(a.get("verificar") or ()),
            rdns=tuple(a.get("rdns") or ()), firma=a.get("firma"),
        ))
    return tuple(out)


@lru_cache(maxsize=1)
def _rutas_escaner() -> tuple[re.Pattern, re.Pattern]:
    r = registro()
    return (re.compile(r.get("rutas_escaner") or r"^$", re.I),
            re.compile(r.get("rutas_escaner_en_cualquier_sitio") or r"^$", re.I))


def es_ruta_de_escaner(path: str) -> bool:
    inicio, cualquiera = _rutas_escaner()
    return bool(inicio.search(path or "") or cualquiera.search(path or ""))


def por_user_agent(ua: str) -> Agente | None:
    for a in agentes():
        if a.patron.search(ua or ""):
            return a
    return None


def senales_de_navegador(p: Peticion) -> bool:
    """¿Manda lo que manda un navegador de verdad? Chromium manda Sec-Ch-Ua; Safari y
    Firefox no, pero sí Sec-Fetch-* y Accept-Language."""
    if not p.accept_language or not p.sec_fetch:
        return False
    if _CHROMIUM.search(p.ua) and "Safari/604" not in p.ua:   # CriOS en iOS es WebKit
        return p.sec_ch_ua
    # WebKit de Apple: Safari, y los navegadores internos de las apps (WKWebView: la app
    # de Gemini, la de Google, Instagram), que no dicen «Safari» pero sí mandan Sec-Fetch.
    return bool(_FIREFOX_SAFARI.search(p.ua) or _CHROMIUM.search(p.ua) or _WEBKIT_APPLE.search(p.ua))


def clasificar(p: Peticion) -> Clasificacion:
    ua = p.ua or ""
    # `/api/ingest/*` es la cola que consultan los demonios de la Mac (3.690 peticiones
    # de python-httpx del 16-11 al 01-12): tan nuestro como el monitor.
    if UA_PROPIO.search(ua) or (p.ip in IPS_PROPIAS) or p.path.startswith("/biblioteca") \
            or p.path.startswith("/api/ingest/") \
            or (not p.via_cloudflare and _ip_interna(p.ip)):
        return Clasificacion("propio", "propio")
    if es_ruta_de_escaner(p.path):
        a = por_user_agent(ua)
        # Un buscador legítimo puede tropezar con una ruta así (un enlace roto): se
        # respeta si está en el registro como buscador o IA; todo lo demás, escáner.
        if not a or a.clase not in ("buscador", *CLASES_IA):
            return Clasificacion("escaner", a.nombre if a and a.clase == "escaner" else "ruta de escáner")
    a = por_user_agent(ua)
    if a:
        return Clasificacion(a.clase, a.nombre, a.operador, a.verificar, a.rdns, a.firma)
    firmas = registro().get("firmas", {})
    if p.signature_agent and p.signature_agent in firmas:
        f = firmas[p.signature_agent]
        return Clasificacion(f["clase"], f["nombre"], f.get("operador"),
                             firma_esperada=p.signature_agent)
    if not ua.strip():
        return Clasificacion("script", "sin user-agent")
    if _SE_DECLARA_BOT.search(ua):
        return Clasificacion("otro_bot", _nombre_bot(ua))
    if p.signature_agent:
        return Clasificacion("otro_bot", p.signature_agent)
    if _NAVEGADOR.match(ua):
        if senales_de_navegador(p):
            return Clasificacion("persona_probable", "navegador")
        return Clasificacion("navegador_sospechoso", "navegador sin cabeceras")
    return Clasificacion("otro_bot", _nombre_bot(ua))


def _ip_interna(ip: str | None) -> bool:
    """La red de docker y localhost: peticiones que se hace el propio servidor."""
    try:
        d = ipaddress.ip_address(ip or "")
    except ValueError:
        return False
    return d.is_private or d.is_loopback


_TOKEN_BOT = re.compile(r"([A-Za-z][\w.\-]*(?:bot|crawler|spider|fetcher|indexer)[\w.\-]*)", re.I)


def _nombre_bot(ua: str) -> str:
    m = _TOKEN_BOT.search(ua)
    if m:
        return m.group(1)[:64]
    return (ua.split("/")[0].split(" ")[0] or "desconocido")[:64]
