"""Logs de acceso: parseo, clasificación, verificación y tipos (02-12-2026).

Los casos salen de lo medido en los 107.890 registros del 16-11 al 01-12-2026.
"""
from __future__ import annotations

import json

from app.services.accesos.clasificador import clasificar
from app.services.accesos.ingesta import fila
from app.services.accesos.parseo import parsear
from app.services.accesos.recursos import referencia_ia, tipo_pagina, tipo_recurso
from app.services.accesos.verificacion import Rangos, SinDns, extraer_prefijos, verificar

CF = "172.70.1.10"        # Cloudflare (172.64.0.0/13)
GOOGLEBOT_IP = "66.249.66.1"
CHROME = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
          "Chrome/158.0.0.0 Safari/537.36")
CABECERAS_NAVEGADOR = {"Sec-Ch-Ua": ['"Chromium";v="158"'], "Sec-Fetch-Mode": ["navigate"],
                       "Accept-Language": ["es-ES,es;q=0.9"]}


def _linea(uri="/", ua=CHROME, remote=CF, ip="88.1.2.3", status=200, extra=None, ts=1795000000.5):
    headers = {"User-Agent": [ua], "Cf-Connecting-Ip": [ip], "Cf-Ipcountry": ["ES"],
               "Cf-Ray": ["abc123-MAD"]}
    headers.update(extra or {})
    return json.dumps({"level": "info", "ts": ts, "logger": "http.log.access.log0",
                       "msg": "handled request",
                       "request": {"remote_ip": remote, "method": "GET", "host": "entreinteriores.com",
                                   "uri": uri, "headers": headers},
                       "status": status, "size": 1234, "duration": 0.0241,
                       "resp_headers": {"X-Nextjs-Cache": ["HIT"]}})


def _p(**kw):
    return parsear(_linea(**kw))


# --------------------------------------------------------------------------- parseo
def test_las_cabeceras_de_cloudflare_solo_valen_si_llega_por_cloudflare():
    p = _p()
    assert p.via_cloudflare and p.ip == "88.1.2.3" and p.country == "ES"
    # Petición directa al servidor: cualquiera puede escribir un Cf-Connecting-Ip.
    d = _p(remote="203.0.113.9", ip="66.249.66.1")
    assert not d.via_cloudflare and d.ip == "203.0.113.9" and d.country is None


def test_parseo_basico_y_linea_rota():
    p = _p(uri="/robe/destrozares/la-cancion-mas-triste?utm_source=chatgpt.com")
    assert p.path == "/robe/destrozares/la-cancion-mas-triste"
    assert p.query == "utm_source=chatgpt.com"
    assert p.duration_ms == 24 and p.bytes == 1234 and p.next_cache == "HIT"
    assert parsear("no es json") is None
    assert parsear(json.dumps({"msg": "otra cosa"})) is None


def test_dominio_de_la_firma_web_bot_auth():
    for valor, dominio in (('g="https://agent.bot.goog"', "agent.bot.goog"),
                           ('"https://ahrefs.com"', "ahrefs.com"),
                           ('sig2="https://iframely.com/.well-known/http-message-signatures-directory"',
                            "iframely.com")):
        assert _p(extra={"Signature-Agent": [valor]}).signature_agent == dominio


# --------------------------------------------------------------------------- clase
def test_navegador_de_verdad_frente_a_disfrazado():
    assert clasificar(_p(extra=CABECERAS_NAVEGADOR)).clase == "persona_probable"
    # Mismo UA sin las cabeceras de navegador: así llegan los escáneres.
    assert clasificar(_p()).clase == "navegador_sospechoso"
    recortado = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    assert clasificar(_p(ua=recortado)).clase == "navegador_sospechoso"


def test_la_app_de_gemini_es_una_persona_que_llega_desde_un_asistente():
    ua = ("Mozilla/5.0 (iPhone; CPU iPhone OS 27_2_1 like Mac OS X) AppleWebKit/605.1.15 "
          "(KHTML, like Gecko) Mobile/15E148 GoogleWv/1.0 (WKWebView) GeminiiOS/1.2")
    p = _p(ua=ua, extra={"Sec-Fetch-Mode": ["navigate"], "Accept-Language": ["es-ES"]})
    assert clasificar(p).clase == "persona_probable"
    assert referencia_ia(p.referer_host, p.query, p.ua) == "gemini"


def test_trafico_propio_se_aparta():
    assert clasificar(_p(ua="EntreInteriores-Monitor/1.0 (+https://entreinteriores.com)")).clase == "propio"
    assert clasificar(_p(uri="/api/ingest/clips/pending", ua="python-httpx/0.28.1")).clase == "propio"
    assert clasificar(_p(uri="/biblioteca/admin", extra=CABECERAS_NAVEGADOR)).clase == "propio"


def test_una_ruta_de_escaner_delata_aunque_el_ua_sea_de_navegador():
    for ruta in ("/.env", "/.git/config", "/wp-login.php", "/wp-content/x.php", "/.aws/credentials",
                 "/old/.git/HEAD", "/pnpm-lock.yaml", "/inputs.php", "/composer.lock",
                 "/_next/static/chunks/main.js.map", "/backup/site.zip"):
        assert clasificar(_p(uri=ruta, extra=CABECERAS_NAVEGADOR)).clase == "escaner", ruta
    # Lo que sí sirve la web no es de escáner.
    for ruta in ("/robe", "/sitemap.xml", "/robots.txt", "/llms.txt", "/_next/static/chunks/a.js"):
        assert clasificar(_p(uri=ruta, extra=CABECERAS_NAVEGADOR)).clase == "persona_probable", ruta
    # .well-known no es una ruta de escáner (la pide el proxy de precarga de Chrome).
    assert clasificar(_p(uri="/.well-known/traffic-advice",
                         ua="Chrome Privacy Preserving Prefetch Proxy")).clase == "servicio"


def test_bots_del_registro():
    casos = {
        "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)": ("buscador", "Googlebot"),
        "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; ChatGPT-User/1.0; +https://openai.com/bot": ("ia_usuario", "ChatGPT-User"),
        "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; GPTBot/1.4; +https://openai.com/gptbot)": ("ia_entrenamiento", "GPTBot"),
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36; compatible; OAI-SearchBot/1.4; +https://openai.com/searchbot": ("ia_busqueda", "OAI-SearchBot"),
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko; compatible; Google-Agent; +https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent) Chrome/158.0.0.0 Safari/537.36": ("agente", "Google-Agent"),
        "Instagram 455.0.0.35.67 (iPhone14,8; iOS 27_0_1; es_ES; es-ES; scale=3.00; 1284x2778; 1109782713) AppleWebKit/420+": ("preview", "Instagram"),
        "curl/8.6.0": ("script", "curl"),
    }
    for ua, (clase, nombre) in casos.items():
        c = clasificar(_p(ua=ua))
        assert (c.clase, c.nombre) == (clase, nombre), ua


def test_una_firma_conocida_identifica_al_agente_sin_ua_propio():
    c = clasificar(_p(extra={"Signature-Agent": ['"https://chatgpt.com"'], **CABECERAS_NAVEGADOR}))
    assert (c.clase, c.nombre) == ("agente", "ChatGPT Agent")


# --------------------------------------------------------------------------- verificación
def test_verificacion_por_rangos():
    rangos = Rangos.desde([("google_comun", "66.249.64.0/19")])
    ua = "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"
    c = clasificar(_p(ua=ua))
    assert verificar(c, GOOGLEBOT_IP, None, rangos) == "verificado"
    assert verificar(c, "45.1.2.3", None, rangos) == "no_coincide"
    # Sin los rangos descargados no se acusa a nadie.
    assert verificar(c, "45.1.2.3", None, Rangos()) == "no_verificable"
    # Una persona no se verifica.
    assert verificar(clasificar(_p(extra=CABECERAS_NAVEGADOR)), "88.1.2.3", None, rangos) is None


def test_verificacion_por_firma_cuando_no_hay_rangos():
    c = clasificar(_p(ua="Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; ShapBot/0.1.0"))
    assert verificar(c, "1.2.3.4", "shapbot.parallel.ai", Rangos()) == "firmado"
    assert verificar(c, "1.2.3.4", None, Rangos()) == "no_verificable"


def test_prefijos_del_json_estandar_y_del_html_de_amazon():
    estandar = '{"creationTime":"x","prefixes":[{"ipv4Prefix":"66.249.64.0/27"},{"ipv6Prefix":"2001:4860:4801:10::/64"}]}'
    assert extraer_prefijos(estandar) == ["66.249.64.0/27", "2001:4860:4801:10::/64"]
    # Amazon: JSON dentro de una página HTML, IPs sin máscara y otra clave.
    html = '<html><pre>{"prefixes":[{"ipv4Prefix":"52.70.240.171"},{"ip_prefix":"3.224.220.101/32"}]}</pre>'
    assert extraer_prefijos(html) == ["52.70.240.171/32", "3.224.220.101/32"]


# --------------------------------------------------------------------------- recursos
def test_tipo_de_recurso_y_de_pagina():
    assert tipo_recurso("/robots.txt") == "robots"
    assert tipo_recurso("/llms.txt") == "llms"
    assert tipo_recurso("/_next/static/chunks/a.js") == "next_static"
    assert tipo_recurso("/robe", rsc=True) == "rsc"
    assert tipo_recurso("/robe") == "pagina"
    assert tipo_pagina("/") == "portada"
    assert tipo_pagina("/robe") == "artist"
    assert tipo_pagina("/extremoduro/agila") == "album"
    assert tipo_pagina("/extremoduro/agila/so-payaso") == "song"
    assert tipo_pagina("/personas/robe-iniesta") == "person"
    assert tipo_pagina("/blog/algo") == "post"
    assert tipo_pagina("/estudios/mapa-de-robe") == "estudio"
    assert tipo_pagina("/discografia/robe") == "discografia"


def test_referencias_de_asistentes():
    assert referencia_ia("chatgpt.com", "", CHROME) == "chatgpt"
    assert referencia_ia(None, "utm_source=chatgpt.com", CHROME) == "chatgpt"
    assert referencia_ia("www.perplexity.ai", "", CHROME) == "perplexity"
    assert referencia_ia("www.google.com", "", CHROME) is None


def test_fila_de_una_persona_desde_chatgpt():
    p = _p(uri="/robe?utm_source=chatgpt.com", extra=CABECERAS_NAVEGADOR)
    f = fila(p, Rangos())
    assert f["agent_class"] == "persona_probable" and f["ai_referral"] == "chatgpt"
    assert f["resource_type"] == "pagina" and f["page_type"] == "artist"
    assert f["verification"] is None and len(f["line_hash"]) == 40


def test_sin_dns_no_acusa_de_suplantar():
    """Sin preguntar al DNS no se puede afirmar que la IP no cuadre (PetalBot y
    Baiduspider solo se verifican por DNS inverso)."""
    c = clasificar(_p(ua="Mozilla/5.0 (compatible; PetalBot;+https://webmaster.petalsearch.com/site/petalbot)"))
    assert c.rdns and not c.verificar
    assert verificar(c, "114.119.1.1", None, Rangos(), SinDns()) == "no_verificable"
