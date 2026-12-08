"""Una noticia se completa con lo que dicen otras fuentes, y solo con lo comprobado.

Criterio de David (08-12-2026), tras el rechazo de «Descubriendo a Extremoduro» (#618)
por no decir cuándo ni dónde: «tenemos que ser capaces de extraer fechas, lugares y todo
lo que sea relevante, metiéndonos en la página oficial, pero si no también en otras
fuentes. Esto aplica a todas las noticias».

Dos capas, por este orden:

1. **La propia página de la noticia** (`ficha_evento`, vía `fetch_article`): su ficha de
   evento, que trafilatura tiraba. Es el mismo artículo: no necesita corroboración.
2. **Fuera** (este módulo): se busca lo que la noticia nombra (el espectáculo, el libro,
   el acto) y se leen las páginas que hablan DE ESO. Un dato entra solo si:
   - su tramo está LITERAL en la página de la que sale, y
   - viene de la web oficial (el dominio es el del organizador, el de lo que se anuncia
     o el del recinto), o lo dicen DOS dominios distintos que coinciden.
   Lo que contradice la ficha de la noticia (mismo sitio, otro día) no entra, ni las
   fechas ya pasadas. Todo lo descartado se guarda con su motivo.

Lo afirmado va DELANTE del artículo, como texto suyo, y desde ahí lo ven el redactor y
todas las guardas de verdad del día D (`source_grounding`, el juez, `fact_check`) sin
cambiar sus reglas: para ellas es material de la noticia. Por eso el listón está aquí.

La identidad se comprueba por TEXTO, no se le pide al modelo: una página que no nombra
literalmente lo que la noticia anuncia no aporta nada, aunque sea del mismo grupo. Es la
lección de Guardiola: lo que no se identifica no se afirma.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime

logger = logging.getLogger(__name__)

CABECERA = ("DATOS COMPROBADOS EN OTRAS FUENTES (la web oficial, o dos fuentes "
            "independientes que coinciden):")
MAX_CONSULTAS = 3
RESULTADOS_POR_CONSULTA = 8
MAX_PAGINAS = 6
MAX_HECHOS = 8
MAX_TRAMO = 260
MIN_OBJETO = 6

# Dónde no hay una página que leer (vídeo, redes, letras) o somos nosotros.
_SIN_MATERIAL = ("youtube.", "youtu.be", "facebook.", "instagram.", "tiktok.", "twitter.",
                 "x.com", "threads.", "spotify.", "music.apple", "genius.", "letras.",
                 "musixmatch", "lyrics", "entreinteriores.com", "pinterest.", "reddit.")
# Un nombre así no distingue nada: toda la web va de ello.
_GENERICOS = {"extremoduro", "robe", "robe iniesta", "roberto iniesta", "concierto",
              "homenaje", "tributo", "libro", "disco", "espectaculo", "gira"}

_SYS_PLAN = (
    "Eres documentalista de un blog de fans de Robe y Extremoduro. Te doy una noticia. "
    "Di qué es lo que ANUNCIA o de lo que trata (un espectáculo, un concierto, un libro, "
    "un disco, una exposición, un acto) para buscarlo en la web y completar la noticia.\n"
    "- `objeto`: su NOMBRE PROPIO, copiado LITERAL de la noticia (p. ej. «Descubriendo a "
    "Extremoduro», «Sinfónico Extremo»). Nunca «Extremoduro» o «Robe» a secas, ni una "
    "descripción. Si la noticia no nombra nada concreto, vacío.\n"
    "- `organizador`: quien lo organiza, produce o edita, LITERAL de la noticia, o vacío.\n"
    "- `consultas`: hasta 3 búsquedas de Google para encontrar su web oficial y sus fechas, "
    "lugares y detalles. Cada una incluye el objeto.\n"
    'Devuelve JSON {"objeto": "...", "organizador": "...", "consultas": ["..."]}')

_SYS_HECHOS = (
    "Eres documentalista. Te doy una NOTICIA y una PÁGINA web sobre «{objeto}». Extrae de "
    "la PÁGINA los datos CONCRETOS sobre «{objeto}» que completan la noticia o la amplían "
    "con algo que a un fan le sirve: fechas y lugares de las funciones o actos, hora, "
    "precio, quién participa u organiza, duración, edad recomendada, formato, cifras.\n"
    "- Solo de «{objeto}». Nada de otros eventos de la página.\n"
    "- Nada que la NOTICIA ya diga. Nada de promoción ni opiniones («una experiencia "
    "única», «no te lo puedes perder»).\n"
    "- `tramo`: el texto de la página donde se lee el dato, copiado LITERAL y seguido "
    f"(entre 25 y {MAX_TRAMO} caracteres). Sin arreglarlo ni resumirlo.\n"
    "- `tipo`: fecha | lugar | precio | participantes | otro.\n"
    "- `fecha`: AAAA-MM-DD solo si el tramo da el día, el mes y el año; si no, vacío.\n"
    "- `ciudad` y `recinto`: si el tramo los da; si no, vacío.\n"
    'Devuelve JSON {{"hechos": [{{"tipo": "", "tramo": "", "fecha": "", "ciudad": "", '
    '"recinto": ""}}]}}')


def _plano(s: str) -> str:
    s = unicodedata.normalize("NFKD", (s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[«»\"“”‘’']", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _plano(s))


def dominio_registrable(dominio: str) -> str:
    """«entradas.teatrocampos.com» → «teatrocampos.com». Para contar fuentes INDEPENDIENTES:
    dos subdominios del mismo sitio son una sola fuente."""
    partes = (dominio or "").lower().removeprefix("www.").split(".")
    if len(partes) >= 3 and partes[-2] in ("com", "org", "gob", "net", "co", "edu"):
        return ".".join(partes[-3:])
    return ".".join(partes[-2:])


def es_oficial(dominio: str, nombres: list[str]) -> bool:
    """¿El dominio es el de lo anunciado, el organizador o el recinto? «rockenfamilia.es»
    para «Rock en familia»; «teatrocampos.com» para «Teatro Campos Elíseos»."""
    etiqueta = _slug(dominio_registrable(dominio).rsplit(".", 1)[0])
    if len(etiqueta) < MIN_OBJETO:
        return False
    for n in nombres:
        s = _slug(n)
        if len(s) >= MIN_OBJETO and (s in etiqueta or etiqueta in s):
            return True
    return False


@dataclass
class Hecho:
    tipo: str
    tramo: str
    url: str
    dominio: str
    fecha: str = ""
    ciudad: str = ""
    recinto: str = ""
    por: str = ""                     # «oficial» | «dos_fuentes»
    tambien: list[str] = field(default_factory=list)


@dataclass
class Ampliacion:
    consultado: str
    objeto: str = ""
    organizador: str = ""
    consultas: list[str] = field(default_factory=list)
    hechos: list[Hecho] = field(default_factory=list)
    descartados: list[dict] = field(default_factory=list)
    paginas: list[dict] = field(default_factory=list)
    motivo: str = ""                  # por qué no hay ampliación, si no la hay
    fallo: bool = False               # la búsqueda no se pudo hacer (se reintenta)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> Ampliacion | None:
        if not isinstance(d, dict):
            return None
        # Tolera filas guardadas con otra forma: lo que no se reconoce se ignora.
        campos_hecho = Hecho.__dataclass_fields__
        hechos = [Hecho(**{k: v for k, v in h.items() if k in campos_hecho})
                  for h in d.get("hechos") or []
                  if isinstance(h, dict) and h.get("tramo") and h.get("url")]
        return cls(**{**{k: v for k, v in d.items() if k in cls.__dataclass_fields__},
                      "consultado": str(d.get("consultado") or ""), "hechos": hechos})


def bloque(ampliacion: dict | Ampliacion | None) -> str:
    """El texto que va delante del artículo: solo lo afirmado, con su tramo literal."""
    a = ampliacion if isinstance(ampliacion, Ampliacion) else Ampliacion.from_dict(ampliacion)
    if not a or not a.hechos:
        return ""
    return CABECERA + "\n" + "\n".join(f"- {h.tramo}" for h in a.hechos)


# --------------------------------------------------------------------------- #
# 1. Qué se busca
# --------------------------------------------------------------------------- #

def objeto_valido(objeto: str, titular: str, articulo: str) -> bool:
    p = _plano(objeto)
    return (len(p) >= MIN_OBJETO and p not in _GENERICOS
            and p in _plano(f"{titular}\n{articulo}"))


def plan(titular: str, articulo: str) -> dict:
    from app.services.news_research import _json

    data = _json(_SYS_PLAN, f"TITULAR: {titular}\n\nNOTICIA:\n{articulo[:5000]}",
                 max_tokens=300, temperature=0.0) or {}
    objeto = (data.get("objeto") or "").strip(" «»\"'")
    organizador = (data.get("organizador") or "").strip(" «»\"'")
    if not objeto_valido(objeto, titular, articulo):
        return {"objeto": "", "organizador": "", "consultas": [],
                "motivo": f"la noticia no nombra nada concreto que buscar ({objeto!r})"}
    if organizador and _plano(organizador) not in _plano(f"{titular}\n{articulo}"):
        organizador = ""
    consultas = []
    for q in (data.get("consultas") or [])[:MAX_CONSULTAS]:
        q = str(q).strip()
        if q and _plano(objeto) not in _plano(q):
            q = f"{objeto} {q}"
        if q and q not in consultas:
            consultas.append(q)
    return {"objeto": objeto, "organizador": organizador,
            "consultas": consultas or [f"{objeto} {organizador}".strip()]}


# --------------------------------------------------------------------------- #
# 2. Qué páginas hablan de ello
# --------------------------------------------------------------------------- #

def _bajar(url: str, objeto: str) -> str:
    """Ficha + texto de una página, o "" si no se puede. Sin disfrazar nada: si la web
    no quiere, no se fuerza (mismo criterio que `article_extract`)."""
    import httpx

    from app.services.article_extract import BOT_BLOCKED, USER_AGENT
    from app.services.ficha_evento import ficha

    try:
        with httpx.Client(timeout=15.0, follow_redirects=True,
                          headers={"User-Agent": USER_AGENT}) as c:
            r = c.get(url)
        if r.status_code in BOT_BLOCKED or r.status_code >= 400:
            return ""
        html = r.text
    except Exception as exc:  # noqa: BLE001
        logger.info("[ampliada] no se pudo bajar %s: %s", url[:80], exc)
        return ""
    try:
        import trafilatura
        texto = trafilatura.extract(html, include_comments=False, include_tables=True,
                                    favor_recall=True, url=url) or ""
    except Exception:  # noqa: BLE001
        texto = ""
    f = ficha(html, cuerpo=texto, titular=objeto)
    return f"{f}\n\n{texto}".strip()[:12000]


def buscar_paginas(consultas: list[str], objeto: str, *, nombres_oficiales: list[str],
                   excluir: str = "", enlaces: list[dict] | None = None,
                   estado: dict | None = None) -> tuple[list[dict], list[dict]]:
    """(páginas que hablan del objeto, descartes). Cada página: url, dominio, texto.

    Primero los ENLACES de la página de la noticia (su «Web», su «Comprar»): no dependen
    de Google, que desde el 08-12-2026 envuelve los resultados y deja de redirigir en
    cuanto se le piden unos cuantos (`serp_goto`). Después, la búsqueda."""
    from app.services import serp_goto
    from app.services.news_research import web_research

    hits, vistos = [], set()
    excluido = dominio_registrable(_host(excluir)) if excluir else ""
    for e in enlaces or []:
        url = e.get("url") or ""
        if url and url not in vistos and not any(x in url.lower() for x in _SIN_MATERIAL):
            vistos.add(url)
            hits.append({"url": url, "dominio": _host(url).removeprefix("www."),
                         "title": e.get("texto") or "", "snippet": "", "enlace": True})
    for q in consultas:
        for h in web_research(q, n=RESULTADOS_POR_CONSULTA, estado=estado):
            clave = h.get("url") or h.get("title")
            if not clave or clave in vistos:
                continue
            vistos.add(clave)
            donde = f"{h.get('dominio') or ''} {h.get('url') or ''}".lower()
            if any(x in donde for x in _SIN_MATERIAL):
                continue
            if excluido and dominio_registrable(h.get("dominio") or "") == excluido:
                continue    # la página de la propia noticia ya va con su ficha
            hits.append(h)
    # Primero la web oficial, después lo que nombra el objeto en su título o fragmento.
    o = _plano(objeto)
    hits.sort(key=lambda h: (not es_oficial(h.get("dominio") or "", nombres_oficiales),
                             not h.get("enlace"),
                             o not in _plano(f"{h.get('title')} {h.get('snippet')} "
                                             f"{h.get('url')}".replace("-", " "))))
    paginas, descartes = [], []
    for h in hits:
        if len(paginas) >= MAX_PAGINAS:
            break
        url = serp_goto.url_de(h)
        oficial = es_oficial(h.get("dominio") or "", nombres_oficiales)
        if not url and oficial:
            # Google no dio la dirección (`serp_goto`), pero el dominio es el oficial: su
            # portada suele llevar la agenda. Si no nombra el objeto, no cuenta.
            url = f"https://{h['dominio']}/"
        if not url:
            descartes.append({"url": h.get("dominio") or "",
                              "motivo": "Google no dio la dirección de la página"})
            continue
        dominio = _host(url).removeprefix("www.")
        if excluido and dominio_registrable(dominio) == excluido:
            continue
        # Lo que solo se sabe al resolver la URL (una red social detrás de un `goto`).
        if any(x in url.lower() for x in _SIN_MATERIAL):
            continue
        texto = _bajar(url, objeto)
        if not texto:
            descartes.append({"url": url, "motivo": "no se pudo leer la página"})
            continue
        if o not in _plano(texto):
            descartes.append({"url": url, "motivo": f"la página no nombra «{objeto}»"})
            continue
        paginas.append({"url": url, "dominio": dominio, "texto": texto})
    return paginas, descartes


def _host(url: str) -> str:
    from urllib.parse import urlparse
    try:
        return (urlparse(url).netloc or "").lower().split(":")[0]
    except ValueError:
        return ""


# --------------------------------------------------------------------------- #
# 3. Qué datos trae cada página
# --------------------------------------------------------------------------- #

def _fecha_valida(fecha: str, tramo: str) -> str:
    """La fecha del modelo solo vale si el tramo da ese día, ese mes y ese año."""
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", (fecha or "").strip())
    if not m:
        return ""
    anio, mes, dia = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        date(anio, mes, dia)
    except ValueError:
        return ""
    from app.services.ficha_evento import _MESES
    p = _plano(tramo)
    tiene_dia = re.search(rf"(?<!\d)0?{dia}(?!\d)", p)
    tiene_mes = (_MESES[mes - 1] in p or _MESES[mes - 1][:3] + "." in p
                 or re.search(rf"(?<!\d)0?{dia}[/.-]0?{mes}(?!\d)", p))
    tiene_anio = str(anio) in p or re.search(rf"[/.-]{str(anio)[2:]}(?!\d)", p)
    return fecha if (tiene_dia and tiene_mes and tiene_anio) else ""


def hechos_de_pagina(pagina: dict, *, objeto: str, titular: str, articulo: str) -> list[Hecho]:
    from app.services.historias_disco import tramo_literal
    from app.services.news_research import _json

    data = _json(_SYS_HECHOS.format(objeto=objeto),
                 f"NOTICIA: {titular}\n{articulo[:2500]}\n\nPÁGINA ({pagina['dominio']}):\n"
                 f"{pagina['texto'][:9000]}", max_tokens=1200, temperature=0.0) or {}
    out = []
    for h in data.get("hechos") or []:
        if not isinstance(h, dict):
            continue
        tramo = re.sub(r"\s+", " ", str(h.get("tramo") or "")).strip()
        if len(tramo) > MAX_TRAMO or not tramo_literal(tramo, pagina["texto"]):
            continue
        tipo = str(h.get("tipo") or "otro").strip().lower()
        out.append(Hecho(tipo if tipo in ("fecha", "lugar", "precio", "participantes")
                         else "otro", tramo, pagina["url"], pagina["dominio"],
                         fecha=_fecha_valida(str(h.get("fecha") or ""), tramo),
                         ciudad=str(h.get("ciudad") or "").strip(),
                         recinto=str(h.get("recinto") or "").strip()))
    return out


# --------------------------------------------------------------------------- #
# 4. Qué se puede afirmar
# --------------------------------------------------------------------------- #

def huella(h: Hecho, objeto: str = "") -> frozenset[str]:
    """Lo que identifica un dato para casarlo con el de otra fuente: cifras y nombres
    propios del tramo (sin las palabras del objeto, que están en todos)."""
    fuera = set(re.findall(r"[a-z0-9ñ]+", _plano(objeto)))
    cifras = set(re.findall(r"\d+(?:[.,:]\d+)?", h.tramo))
    propios = {_plano(w) for w in re.findall(r"\b[A-ZÁÉÍÓÚÑ][\wáéíóúñü]{3,}", h.tramo)}
    return frozenset((cifras | propios) - fuera)


def _mismo_dato(a: Hecho, b: Hecho, objeto: str) -> bool:
    if a.fecha and b.fecha:
        if a.fecha != b.fecha:
            return False
        sa, sb = _slug(a.ciudad or a.recinto), _slug(b.ciudad or b.recinto)
        return not sa or not sb or sa in sb or sb in sa
    if a.tipo != b.tipo:
        return False
    ha, hb = huella(a, objeto), huella(b, objeto)
    if len(ha) < 2 or len(hb) < 2:
        return False
    return len(ha & hb) / len(ha | hb) >= 0.6


def _dias_de_la_ficha(articulo: str) -> dict[str, set[str]]:
    """{slug de ciudad o recinto: {fechas ISO}} de la ficha de la propia noticia."""
    from app.services.ficha_evento import _MESES
    from app.services.ficha_evento import CABECERA as CAB_FICHA

    if CAB_FICHA not in articulo:
        return {}
    ficha = articulo.split(CAB_FICHA, 1)[1].split("\n\n", 1)[0]
    fechas, lugares = set(), []
    for d, m, a in re.findall(r"(\d{1,2}) de (\w+) de (\d{4})", _plano(ficha)):
        if m in _MESES:
            fechas.add(f"{a}-{_MESES.index(m) + 1:02d}-{int(d):02d}")
    for lugar in re.findall(r"Lugar: ([^;\n]+)", ficha):
        lugares += [_slug(x) for x in lugar.split(",") if len(_slug(x)) >= 4]
    return {lugar: fechas for lugar in lugares} if fechas else {}


def afirmables(candidatos: list[Hecho], *, objeto: str, nombres_oficiales: list[str],
               articulo: str, hoy: date) -> tuple[list[Hecho], list[dict]]:
    """(afirmados, descartados) con el listón: oficial o dos dominios que coinciden."""
    ficha = _dias_de_la_ficha(articulo)
    plano_articulo = _plano(articulo)
    afirmados: list[Hecho] = []
    descartados: list[dict] = []

    def descartar(h: Hecho, motivo: str) -> None:
        descartados.append({"tramo": h.tramo, "url": h.url, "motivo": motivo})

    for h in candidatos:
        if _plano(h.tramo) in plano_articulo:
            continue    # ya lo dice la noticia
        if h.fecha and h.fecha < hoy.isoformat():
            descartar(h, "fecha pasada")
            continue
        sitio = _slug(h.ciudad or h.recinto)
        if h.fecha and sitio and any((sitio in s or s in sitio) and h.fecha not in dias
                                     for s, dias in ficha.items()):
            descartar(h, "contradice la fecha de la ficha de la noticia")
            continue
        if any(_mismo_dato(h, a, objeto) for a in afirmados):
            otro = next(a for a in afirmados if _mismo_dato(h, a, objeto))
            if h.url not in otro.tambien and h.url != otro.url:
                otro.tambien.append(h.url)
            continue
        if es_oficial(h.dominio, nombres_oficiales):
            afirmados.append(Hecho(**{**asdict(h), "por": "oficial"}))
            continue
        otros = [o for o in candidatos if o is not h and _mismo_dato(h, o, objeto)
                 and dominio_registrable(o.dominio) != dominio_registrable(h.dominio)]
        if otros:
            afirmados.append(Hecho(**{**asdict(h), "por": "dos_fuentes",
                                      "tambien": list(dict.fromkeys(o.url for o in otros))}))
            continue
        descartar(h, "una sola fuente y no es la oficial")
    # Las que solo coincidían con algo ya afirmado no se cuentan como descartes.
    afirmados_tramos = {a.tramo for a in afirmados}
    descartados = [d for d in descartados if d["tramo"] not in afirmados_tramos]
    afirmados.sort(key=lambda h: (not h.fecha, h.fecha, h.tipo))
    return afirmados[:MAX_HECHOS], descartados


# --------------------------------------------------------------------------- #
# El camino entero
# --------------------------------------------------------------------------- #

def ampliar(titular: str, articulo: str, *, url_noticia: str = "",
            enlaces: list[dict] | None = None, hoy: date | None = None) -> Ampliacion:
    hoy = hoy or date.today()
    a = Ampliacion(consultado=datetime.now(UTC).isoformat(timespec="seconds"))
    if not (articulo or "").strip():
        a.motivo = "sin artículo"
        return a
    p = plan(titular, articulo)
    a.objeto, a.organizador, a.consultas = p["objeto"], p["organizador"], p["consultas"]
    if not a.objeto:
        a.motivo = p.get("motivo") or "nada concreto que buscar"
        return a
    estado: dict = {}
    recintos = re.findall(r"Lugar: ([^,;\n]+)", articulo)
    nombres = [a.objeto, a.organizador, *recintos]
    paginas, descartes = buscar_paginas(a.consultas, a.objeto, nombres_oficiales=nombres,
                                        excluir=url_noticia, enlaces=enlaces, estado=estado)
    a.paginas = [{"url": x["url"], "dominio": x["dominio"]} for x in paginas] + descartes
    if not paginas:
        a.fallo = bool(estado.get("fallo"))
        a.motivo = ("la búsqueda falló" if a.fallo
                    else "ninguna página de fuera habla de ello")
        return a
    candidatos: list[Hecho] = []
    for pg in paginas:
        candidatos += hechos_de_pagina(pg, objeto=a.objeto, titular=titular,
                                       articulo=articulo)
    a.hechos, a.descartados = afirmables(candidatos, objeto=a.objeto, articulo=articulo,
                                         hoy=hoy, nombres_oficiales=nombres)
    if not a.hechos:
        a.motivo = "nada comprobado en la web oficial ni en dos fuentes"
    logger.info("[ampliada] «%s»: %d página(s), %d candidato(s), %d afirmado(s)",
                a.objeto, len(paginas), len(candidatos), len(a.hechos))
    return a
