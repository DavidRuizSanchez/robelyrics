"""Los datos del evento que trae la propia página de la noticia, y que el cuerpo no lleva.

El 07-12-2026 el juez tumbó «Descubriendo a Extremoduro» (#618) por no decir «cuándo y
dónde»: la noticia solo reproducía la promo. Su página fuente era una ficha de agenda de
kulturklik.euskadi.eus que sí lo decía todo —Bilbao, 13 de febrero de 2027, 12:30, Teatro
Campos Elíseos (Bertendona, 5), 14 / 20 €— en su JSON-LD `schema.org/Event` y en un
bloque «Fecha / Horario / Lugar / Precio». `trafilatura`, con `favor_precision`, se queda
con los dos párrafos de la descripción y tira lo demás.

Esto no es material de fuera: es la MISMA página, así que va con el artículo, sin más
corroboración. Dos fuentes dentro de la página:

- El JSON-LD de eventos. Hay webs que lo escriben con las IRIs enteras
  («https://schema.org/startDate», kulturklik) y otras compactas: se normaliza.
- Las etiquetas visibles de agenda («Fecha», «Horario», «Lugar», «Precio»…). Solo el
  bloque que está más cerca del cuerpo del artículo: las barras laterales traen otros
  eventos con sus fechas. Si el JSON-LD da un día y las etiquetas otro, se queda el
  JSON-LD y las etiquetas se descartan enteras.

Las líneas que salen son literales de la página (o del JSON-LD, con la fecha escrita en
español), para que todo lo que compara contra el artículo las encuentre.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date

logger = logging.getLogger(__name__)

CABECERA = "DATOS DEL EVENTO EN LA PROPIA PÁGINA DE LA NOTICIA:"
MAX_EVENTOS = 6

_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
          "septiembre", "octubre", "noviembre", "diciembre")
_TIPOS_EVENTO = re.compile(r"(Event|Festival|Concert|Performance|Screening|Exhibition)$")

# Etiquetas de ficha de agenda → nombre con el que se escriben aquí.
_ETIQUETAS = {
    "fecha": "Fecha", "fechas": "Fecha", "día": "Fecha", "dia": "Fecha",
    "cuándo": "Fecha", "cuando": "Fecha",
    "horario": "Hora", "hora": "Hora", "horas": "Hora", "apertura de puertas": "Puertas",
    "lugar": "Lugar", "dónde": "Lugar", "donde": "Lugar", "recinto": "Lugar", "sala": "Lugar",
    "espacio": "Lugar", "dirección": "Dirección", "direccion": "Dirección",
    "localidad": "Localidad", "municipio": "Localidad", "ciudad": "Localidad",
    "precio": "Precio", "precios": "Precio", "entradas": "Entradas",
    "organiza": "Organiza", "organizador": "Organiza", "organización": "Organiza",
}
_MAX_VALOR = 90


def _sin_schema(clave: str) -> str:
    return re.sub(r"^https?://schema\.org/", "", clave)


def _normalizar(o):
    """Quita el prefijo de schema.org de claves y tipos, y aplana los `@value`."""
    if isinstance(o, list):
        return [_normalizar(x) for x in o]
    if isinstance(o, dict):
        if set(o) <= {"@value", "@type", "@language"} and "@value" in o:
            return o["@value"]
        out = {}
        for k, v in o.items():
            k2 = _sin_schema(k)
            out[k2] = ([_sin_schema(t) for t in v] if k2 == "@type" and isinstance(v, list)
                       else _sin_schema(v) if k2 == "@type" and isinstance(v, str)
                       else _normalizar(v))
        return out
    return o


def _nodos(o):
    if isinstance(o, list):
        for x in o:
            yield from _nodos(x)
    elif isinstance(o, dict):
        yield o
        for k, v in o.items():
            if k in ("@graph", "subEvent", "event", "itemListElement", "item"):
                yield from _nodos(v)


def _es_evento(n: dict) -> bool:
    tipos = n.get("@type") or []
    tipos = [tipos] if isinstance(tipos, str) else tipos
    return any(_TIPOS_EVENTO.search(str(t)) for t in tipos)


def _texto(v) -> str:
    if isinstance(v, list):
        v = v[0] if v else ""
    if isinstance(v, dict):
        v = v.get("name") or ""
    return re.sub(r"\s+", " ", str(v or "")).strip()


def _nombres(v) -> list[str]:
    vs = v if isinstance(v, list) else [v]
    return [n for n in (_texto(x) for x in vs) if n]


def fecha_en_espanol(valor: str) -> str:
    """«2027-02-13» → «13 de febrero de 2027»; con hora distinta de 00:00, «…, 12:30»."""
    valor = (valor or "").strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?", valor)
    if not m:
        return ""
    anio, mes, dia = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        date(anio, mes, dia)
    except ValueError:
        return ""
    out = f"{dia} de {_MESES[mes - 1]} de {anio}"
    if m.group(4) and (m.group(4), m.group(5)) != ("00", "00"):
        out += f", {m.group(4)}:{m.group(5)}"
    return out


def eventos_jsonld(html: str) -> list[dict]:
    """Los eventos de los `application/ld+json` de la página, ya en limpio."""
    out = []
    for bloque in re.findall(
            r"<script[^>]+application/ld\+json[^>]*>(.*?)</script>", html or "", re.S | re.I):
        try:
            datos = _normalizar(json.loads(bloque.strip()))
        except (ValueError, TypeError):
            continue
        for n in _nodos(datos):
            if not _es_evento(n):
                continue
            lugar = n.get("location") or {}
            lugar = lugar[0] if isinstance(lugar, list) and lugar else lugar
            lugar = lugar if isinstance(lugar, dict) else {"name": _texto(lugar)}
            direccion = lugar.get("address") or {}
            direccion = direccion if isinstance(direccion, dict) else {
                "streetAddress": _texto(direccion)}
            oferta = n.get("offers") or {}
            oferta = oferta[0] if isinstance(oferta, list) and oferta else oferta
            oferta = oferta if isinstance(oferta, dict) else {}
            ev = {
                "nombre": _texto(n.get("name")),
                "inicio": _texto(n.get("startDate")),
                "fin": _texto(n.get("endDate")),
                "recinto": _texto(lugar.get("name")),
                "direccion": _texto(direccion.get("streetAddress")),
                "localidad": _texto(direccion.get("addressLocality")),
                "precio": _texto(oferta.get("price") or oferta.get("lowPrice")),
                "moneda": _texto(oferta.get("priceCurrency")),
                "organiza": _nombres(n.get("organizer")),
                "actuan": _nombres(n.get("performer")),
            }
            if ev["nombre"] or ev["inicio"]:
                out.append(ev)
    vistos, unicos = set(), []
    for ev in out:
        clave = (ev["nombre"].lower(), ev["inicio"][:16], ev["recinto"].lower())
        if clave not in vistos:
            vistos.add(clave)
            unicos.append(ev)
    return unicos


# La calle y el número no entran desde la ficha (08-12-2026): la de Kulturklik decía
# «Bertendona, 5» y la web del Teatro Campos Elíseos, «C/ Bertendona 3 bis». Con dos
# fuentes que no coinciden no se afirma; recinto y ciudad bastan para la noticia. Si la
# dirección importa, entra por `noticia_ampliada`, que exige la web oficial o dos fuentes.
_CALLE = re.compile(r"^(?:c/|c\.|calle|avda\.?|avenida|av\.|paseo|pº|ronda|carretera|ctra\.?|"
                    r"camino|travesía|plazuela|kalea|rúa|rua)\b", re.I)


def sin_calle(lugar: str) -> str:
    """«Teatro Campos Elíseos, Bertendona, 5, Bilbao» → «Teatro Campos Elíseos, Bilbao».

    Quita las partes con cifras (número, código postal), la que va justo antes de un
    número (el nombre de la calle) y las que empiezan como una calle. El recinto, que va
    primero, se queda siempre."""
    partes = [re.sub(r"^\d{5}\s+(?=\D)", "", x.strip()) for x in (lugar or "").split(",")
              if x.strip()]
    fuera = set()
    for i, parte in enumerate(partes):
        if re.search(r"\d", parte):
            fuera.add(i)
            if i > 1 and not re.search(r"\d", partes[i - 1]):
                fuera.add(i - 1)
        elif _CALLE.match(parte):
            fuera.add(i)
    fuera.discard(0)
    return ", ".join(x for i, x in enumerate(partes) if i not in fuera)


def _lineas_de_evento(ev: dict) -> list[str]:
    lineas = []
    if ev["nombre"]:
        lineas.append(f"Evento: {ev['nombre']}")
    inicio, fin = fecha_en_espanol(ev["inicio"]), fecha_en_espanol(ev["fin"])
    if inicio:
        lineas.append(f"Fecha: {inicio}" + (f" (hasta el {fin})" if fin and
                                            fin.split(',')[0] != inicio.split(',')[0] else ""))
    lugar = ", ".join(x for x in (ev["recinto"], ev["localidad"]) if x)
    if lugar:
        lineas.append(f"Lugar: {lugar}")
    if ev["precio"] and ev["precio"] not in ("0", "0.0", "0.00"):
        lineas.append(f"Precio: {ev['precio']} {ev['moneda']}".strip())
    if ev["organiza"]:
        lineas.append("Organiza: " + ", ".join(ev["organiza"]))
    if ev["actuan"]:
        lineas.append("Actúan: " + ", ".join(ev["actuan"]))
    return lineas


def _plano(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", (s or "").lower())
    return re.sub(r"\s+", " ", "".join(c for c in s if not unicodedata.combining(c))).strip()


def _del_articulo(ev: dict, referencia: str) -> bool:
    """¿Va este evento de lo que cuenta la noticia? Su nombre comparte palabras largas
    con el titular o el cuerpo. Con un solo evento en la página no hace falta."""
    palabras = {w for w in re.findall(r"[a-z0-9ñ]{5,}", _plano(ev["nombre"]))}
    ref = _plano(referencia)
    return bool(palabras) and sum(w in ref for w in palabras) / len(palabras) >= 0.5


def texto_visible(html: str) -> str:
    from bs4 import BeautifulSoup

    sopa = BeautifulSoup(html or "", "html.parser")
    for t in sopa(["script", "style", "noscript", "svg"]):
        t.decompose()
    return sopa.get_text("\n", strip=True)


def campos_etiquetados(texto: str, cuerpo: str) -> list[tuple[str, str]]:
    """El bloque «Fecha / Horario / Lugar / Precio» de la ficha, el más cercano al cuerpo.

    Una etiqueta es una línea que es solo eso («Fecha», «Lugar:») seguida de 1-3 líneas
    cortas de valor. Bloques: etiquetas a menos de 6 líneas unas de otras."""
    lineas = [x.strip() for x in (texto or "").split("\n") if x.strip()]
    marcas = []
    for i, x in enumerate(lineas):
        clave = _plano(x).rstrip(":").strip()
        if clave in _ETIQUETAS:
            marcas.append(i)
    if not marcas:
        return []
    bloques, actual = [], [marcas[0]]
    for i in marcas[1:]:
        if i - actual[-1] <= 6:
            actual.append(i)
        else:
            bloques.append(actual)
            actual = [i]
    bloques.append(actual)
    bloques = [b for b in bloques if len(b) >= 2]
    if not bloques:
        return []
    # El cuerpo del artículo: dónde empieza en el texto visible.
    inicio = cuerpo.strip().split("\n")[0][:60] if cuerpo else ""
    pos_cuerpo = next((i for i, x in enumerate(lineas) if inicio and inicio[:40] in x), 0)
    bloque = min(bloques, key=lambda b: abs(b[0] - pos_cuerpo))
    campos = []
    for j, i in enumerate(bloque):
        etiqueta = _ETIQUETAS[_plano(lineas[i]).rstrip(":").strip()]
        fin = bloque[j + 1] if j + 1 < len(bloque) else min(i + 4, len(lineas))
        valores = [v for v in lineas[i + 1:fin][:3] if len(v) <= _MAX_VALOR
                   and _plano(v).rstrip(":") not in _ETIQUETAS]
        # Un botón («Comprar», «Ver agenda») no es un valor.
        valores = [v for v in valores if _plano(v) not in ("comprar", "ver agenda", "web",
                                                            "mas informacion", "ver mapa")]
        if valores and etiqueta != "Entradas":
            campos.append((etiqueta, ", ".join(valores)))
    return campos


def _palabras(s: str) -> set[str]:
    return set(re.findall(r"[a-z0-9ñ]+", _plano(s)))


def _dia_y_mes(s: str) -> set[tuple[int, int]]:
    p = _plano(s)
    out = set()
    for d, m in re.findall(r"\b(\d{1,2}) de (" + "|".join(_MESES) + r")\b", p):
        out.add((int(d), _MESES.index(m) + 1))
    for _a, m, d in re.findall(r"\b(\d{4})-(\d{2})-(\d{2})\b", p):
        out.add((int(d), int(m)))
    return out


def ficha(html: str, *, cuerpo: str = "", titular: str = "") -> str:
    """Las líneas de la ficha del evento, con su cabecera, o "" si la página no trae nada."""
    if not html:
        return ""
    try:
        eventos = eventos_jsonld(html)
    except Exception as exc:  # noqa: BLE001
        logger.info("[ficha] JSON-LD ilegible: %s", exc)
        eventos = []
    referencia = f"{titular}\n{cuerpo}"
    if len(eventos) > 1:
        eventos = [e for e in eventos if _del_articulo(e, referencia)]
    eventos = eventos[:MAX_EVENTOS]
    grupos: list[list[str]] = [_lineas_de_evento(ev) for ev in eventos]
    try:
        campos = campos_etiquetados(texto_visible(html), cuerpo)
    except Exception as exc:  # noqa: BLE001
        logger.info("[ficha] etiquetas ilegibles: %s", exc)
        campos = []
    if campos and eventos:
        dias_ld = {dm for e in eventos for dm in _dia_y_mes(e["inicio"])}
        dias_etq = {dm for et, v in campos if et == "Fecha" for dm in _dia_y_mes(v)}
        if dias_ld and dias_etq and not (dias_ld & dias_etq):
            logger.info("[ficha] las etiquetas dan otra fecha que el JSON-LD: fuera")
            campos = []
    # Lo que el JSON-LD ya dice no se repite; las etiquetas suman hora y precio. Si una
    # etiqueta dice lo mismo con más detalle, sustituye a la suya (la calle nunca:
    # `sin_calle`). Con
    # varios eventos en el JSON-LD, las etiquetas van aparte: no se sabe de cuál son.
    if campos:
        if len(grupos) != 1:
            grupos.append([])
        lineas = grupos[-1]
        for etiqueta, valor in campos:
            if etiqueta == "Dirección":
                continue
            if etiqueta == "Lugar":
                valor = sin_calle(valor)
                if not valor:
                    continue
            palabras = _palabras(valor)
            previa = next((i for i, x in enumerate(lineas)
                           if x.startswith(f"{etiqueta}: ")), None)
            if previa is not None:
                antes = lineas[previa].split(": ", 1)[1]
                if etiqueta == "Fecha" and _dia_y_mes(antes) & _dia_y_mes(valor):
                    continue
                if _palabras(antes) <= palabras:
                    lineas[previa] = f"{etiqueta}: {valor}"
                    continue
                if palabras <= _palabras(antes):
                    continue
            lineas.append(f"{etiqueta}: {valor}")
    grupos = [g for g in grupos if g]
    if not grupos:
        return ""
    # Un evento, una línea: así es UN tramo que el redactor puede contar entero. Con una
    # línea por dato, «Hora: 12:30» no llegaba a los 25 caracteres de un tramo y la hora
    # y el lugar se quedaban fuera de la noticia (#618 en seco, 08-12-2026).
    return CABECERA + "\n" + "\n".join("- " + "; ".join(g) for g in grupos)


_REDES = ("facebook.", "instagram.", "twitter.", "x.com", "tiktok.", "youtube.", "youtu.be",
          "whatsapp.", "t.me", "linkedin.", "pinterest.", "threads.", "mailto:", "flickr.")


def enlaces_salientes(html: str, base_url: str = "", *, maximo: int = 20) -> list[dict]:
    """Los enlaces de la página que salen a OTRO sitio ({texto, url}), sin redes ni
    parámetros de campaña. Una ficha de agenda enlaza la web oficial y la de entradas
    («Web», «Comprar»): son las primeras páginas que hay que leer para ampliar la noticia,
    y no dependen de Google (`noticia_ampliada`)."""
    from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

    from bs4 import BeautifulSoup

    propio = (urlparse(base_url).hostname or "").removeprefix("www.")
    out, vistos = [], set()
    for a in BeautifulSoup(html or "", "html.parser").select("a[href]"):
        url = urljoin(base_url, a["href"].strip())
        u = urlparse(url)
        host = (u.hostname or "").lower().removeprefix("www.")
        if u.scheme not in ("http", "https") or not host:
            continue
        if propio and (host == propio or host.endswith("." + propio)
                       or propio.endswith("." + host)):
            continue
        if any(r in url.lower() for r in _REDES):
            continue
        query = urlencode([(k, v) for k, v in parse_qsl(u.query)
                           if not k.lower().startswith(("utm_", "fbclid", "gclid", "_ga"))])
        url = urlunparse(u._replace(query=query, fragment=""))
        if url in vistos:
            continue
        vistos.add(url)
        out.append({"texto": a.get_text(" ", strip=True)[:60], "url": url})
        if len(out) >= maximo:
            break
    return out
