"""Datos de edición de un disco (sello, producción, grabación, primer sencillo) con fuente.

Plan del blog (18-11-2026). El aniversario de «Destrozares» se descartó por no dar el
sello ni el contexto de grabación, y esos datos no estaban en ningún sitio de la casa:
el disco solo tenía su `sameAs` a MusicBrainz. Los dos sitios donde sí están:

- **MusicBrainz** (T1): el sello de cada edición (`label-info`). Ojo: de las dos
  ediciones de «Destrozares» solo una lo trae, así que se recorren todas.
- **La ficha de Wikipedia en español** (`Ficha de álbum`): discográfica, productor,
  grabación, primer sencillo. Una sola fuente secundaria: cada dato se da por bueno
  solo si lo corrobora MusicBrainz, la BD o un texto del corpus que hable del disco
  (el productor de «Destrozares», José Luis Crespo, lo nombra la banda en la rueda de
  prensa de presentación).

- **Las biografías que se afirman** (16-12-2026, `datos_de_biografia`): productor,
  estudio, fechas de grabación, técnico y músicos invitados cuando Wikipedia no los
  da. El modelo localiza y cada dato lleva su cita literal del libro, comprobada.

Lo que no se corrobora no se devuelve: no llega al redactor. Se guarda en
`data/album_facts/<slug>.json` con la fecha de extracción, para no volver a pedirlo y
para poder rastrear de dónde salió cada dato.
"""
from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

logger = logging.getLogger(__name__)

UA = {"User-Agent": "EntreInteriores/1.0 (https://entreinteriores.com)"}
PAUSA_MB = 1.2


@dataclass
class Dato:
    campo: str          # sello | productor | grabacion | estudio | sencillo | listas | seccion
    valor: str
    fuentes: list[dict] = field(default_factory=list)  # {kind, tier, url, cita}

    def linea(self) -> str:
        if self.campo == "listas":
            return f"Listas: {self.valor}."
        if self.campo == "seccion":
            return self.valor   # «Grabación y producción: …», ya con su rótulo
        if self.campo == "productor":
            # En la rueda de prensa de «Destrozares» la producción se cuenta como cosa de
            # varios, con José Luis Crespo entre ellos: «participó» es lo que sostienen
            # las dos fuentes; «lo produjo X» solo lo dice una.
            return f"Producción: participó {self.valor}."
        nombre = {"sello": "Sello", "grabacion": "Grabación",
                  "estudio": "Grabación", "sencillo": "Primer sencillo"}[self.campo]
        return f"{nombre}: {self.valor}."


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", (s or "").lower())
    return " ".join("".join(c for c in s if not unicodedata.combining(c)).split())


def _dir_cache() -> Path:
    """`data/` va montado en solo lectura en los contenedores: la caché vive en /tmp.
    Es solo caché; la procedencia de cada dato viaja en el propio dato."""
    import os
    import tempfile

    return Path(os.environ.get("ALBUM_FACTS_DIR") or Path(tempfile.gettempdir()) / "album_facts")


# --------------------------------------------------------------------------- #
# Fuentes
# --------------------------------------------------------------------------- #
def _mb_get(http, url: str, params: dict):
    """GET a MusicBrainz con reintento: con varias consultas seguidas responde 503 por
    su límite de peticiones, y un 503 dejaba el disco sin sello (18-11-2026)."""
    r = None
    for intento in range(4):
        r = http.get(url, params=params)
        if r.status_code != 503:
            return r
        time.sleep(PAUSA_MB * (intento + 2))
    return r


def sellos_musicbrainz(http, release_group: str) -> list[str]:
    """Sello(s) de la PRIMERA edición del release-group.

    Se recorren todas las ediciones (de las dos de «Destrozares» solo una trae
    `label-info`), pero se queda el sello de las de fecha más temprana: «Agila» salía
    con DRO y con Warner Music Spain, que es de una reedición posterior."""
    r = _mb_get(http, f"https://musicbrainz.org/ws/2/release-group/{release_group}",
                {"inc": "releases", "fmt": "json"})
    if r.status_code != 200:
        return []
    por_fecha: list[tuple[str, str]] = []
    for rel in r.json().get("releases") or []:
        time.sleep(PAUSA_MB)
        d = _mb_get(http, f"https://musicbrainz.org/ws/2/release/{rel['id']}",
                    {"inc": "labels", "fmt": "json"})
        if d.status_code != 200:
            continue
        fecha = (rel.get("date") or "9999")[:10]
        for li in d.json().get("label-info") or []:
            nombre = ((li.get("label") or {}).get("name") or "").strip()
            if nombre and nombre != "[no label]":
                por_fecha.append((fecha, nombre))
    if not por_fecha:
        return []
    primera = min(f for f, _ in por_fecha)
    return list(dict.fromkeys(n for f, n in por_fecha if f == primera))


def _limpiar_wiki(v: str) -> str:
    v = re.sub(r"<ref[^>]*/>", "", v)
    v = re.sub(r"<ref[^>]*>.*?</ref>", "", v, flags=re.S)
    v = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", v)
    v = re.sub(r"\{\{[^}]*\}\}", "", v)
    v = re.sub(r"<[^>]+>", "", v)
    return " ".join(v.replace("'''", "").replace("''", "").split()).strip(" ,;")


def ficha_wikipedia(texto: str) -> dict[str, str]:
    """Campos de la `Ficha de álbum` (wikitexto) que interesan, ya limpios."""
    out: dict[str, str] = {}
    # [ \t]* y no \s*: con \s* un campo VACÍO («|calificación =») se tragaba el salto de
    # línea y se quedaba con la línea siguiente (el posicionamiento).
    for m in re.finditer(r"^\|[ \t]*([^=|\n]+?)[ \t]*=[ \t]*(.*)$", texto or "", re.M):
        clave, valor = _norm(m.group(1)), _limpiar_wiki(m.group(2))
        if valor:
            out.setdefault(clave, valor)
    sencillo = re.search(r"\|\s*single 1\s*=\s*(.+)", texto or "")
    if sencillo:
        out["sencillo"] = _limpiar_wiki(sencillo.group(1))
    return out


def pagina_wikipedia(http, titulo_disco: str, artista: str) -> tuple[str, str] | None:
    """(título, wikitexto) de la ficha del disco en eswiki, si su ficha dice que es de
    ese artista y se llama como el disco. Sin eso, nada: un homónimo no vale."""
    r = http.get("https://es.wikipedia.org/w/api.php", params={
        "action": "query", "list": "search", "srsearch": f"{titulo_disco} {artista} álbum",
        "srlimit": 5, "format": "json"})
    if r.status_code != 200:
        return None
    for hit in (r.json().get("query") or {}).get("search") or []:
        t = hit["title"]
        p = http.get("https://es.wikipedia.org/w/api.php", params={
            "action": "query", "prop": "revisions", "rvprop": "content", "rvslots": "main",
            "format": "json", "titles": t, "redirects": 1})
        pages = (p.json().get("query") or {}).get("pages") or {}
        for page in pages.values():
            txt = ((page.get("revisions") or [{}])[0].get("slots") or {}).get("main", {}).get("*", "")
            ficha = ficha_wikipedia(txt.split("\n'''")[0])
            nombre, de = _norm(ficha.get("nombre", "")), _norm(ficha.get("artista", ""))
            base = _norm(titulo_disco).split(",")[0]
            if "ficha de album" in _norm(txt[:200]) and nombre.startswith(base) \
                    and _norm(artista) in de:
                return page.get("title", t), txt
    return None


# Apartados del artículo con datos de edición. Criterio de David (19-11-2026): lo que
# cuentan de grabación, producción y promoción vale como dato del disco (con fecha o
# nombre propio, nunca sus valoraciones), sin nombrar la fuente. Sin esto, los dos
# aniversarios caían en el juez por «falta el contexto de grabación», que estaba ahí.
_SECCIONES_DE_EDICION = re.compile(r"grabaci|producci|composici|promoci|lanzamiento|edici",
                                   re.I)
MAX_SECCION = 1200
# 4 (16-12-2026): productor, estudio, grabación, técnico y músicos de las biografías
# cuando Wikipedia no los da. Subirla rehace cada disco una vez, al pedirlo.
VERSION_CACHE = 4


def secciones_de_edicion(wikitexto: str) -> list[tuple[str, str]]:
    """[(título, texto limpio)] de los apartados de grabación, producción, composición
    y promoción del artículo. Las citas en bloque y las tablas se quitan: no son datos."""
    out = []
    partes = re.split(r"^==\s*([^=\n]+?)\s*==\s*$", wikitexto or "", flags=re.M)
    for titulo, cuerpo in zip(partes[1::2], partes[2::2]):
        if not _SECCIONES_DE_EDICION.search(titulo):
            continue
        cuerpo = re.split(r"^===", cuerpo, flags=re.M)[0]          # sin subapartados
        cuerpo = re.sub(r"\{\|.*?\|\}", "", cuerpo, flags=re.S)       # tablas
        cuerpo = re.sub(r"\{\{(?:cita|cquote|quote)[^}]*\}\}", "", cuerpo, flags=re.I | re.S)
        cuerpo = re.sub(r"<blockquote>.*?</blockquote>", "", cuerpo, flags=re.S)
        texto = " ".join(_limpiar_wiki(linea) for linea in cuerpo.splitlines()
                         if linea.strip() and not linea.lstrip().startswith(("[[Archivo",
                                                                            "[[File", "*")))
        texto = re.sub(r"\s+", " ", texto).strip()
        if len(texto) >= 40:
            out.append((titulo.strip(), texto[:MAX_SECCION]))
    return out


_FRASE_DE_EDICION = re.compile(r"grab|produc|estudio|escenario|dirigid|mezcl|masteri", re.I)


def frases_de_edicion_en_entradilla(wikitexto: str) -> str:
    """Las frases de la entradilla del artículo (antes del primer apartado) que hablan de
    grabación, producción o estudios. La ficha y las plantillas se quitan antes."""
    cabeza = re.split(r"^==", wikitexto or "", maxsplit=1, flags=re.M)[0]
    # Fuera la ficha y cualquier plantilla de varias líneas.
    while True:
        nuevo = re.sub(r"\{\{[^{}]*\}\}", "", cabeza, flags=re.S)
        if nuevo == cabeza:
            break
        cabeza = nuevo
    texto = " ".join(_limpiar_wiki(x) for x in cabeza.splitlines() if x.strip())
    frases = re.split(r"(?<=[.!?])\s+", texto)
    # «segundo álbum de estudio» no es un dato de grabación.
    sin_tipo = [re.sub(r"\b(?:álbum|disco|trabajo)s? de estudio\b", "", f, flags=re.I)
                for f in frases]
    return " ".join(f for f, limpia in zip(frases, sin_tipo)
                    if _FRASE_DE_EDICION.search(limpia))[:MAX_SECCION].strip()


# --------------------------------------------------------------------------- #
# Corroboración
# --------------------------------------------------------------------------- #
def corroborado_en_corpus(db, titulo_disco: str, valor: str,
                          contexto: str | None = None) -> dict | None:
    """Un texto del corpus que nombra el disco Y el valor (y, si se pide, el valor
    cerca de `contexto`, p. ej. «sencillo»). Devuelve la fuente."""
    from sqlalchemy import text

    base = (titulo_disco or "").split(",")[0].strip()
    if len(base) < 4 or len(valor) < 4:
        return None
    v = r"\m" + re.escape(valor) + r"\M"
    if contexto:
        v = rf"({v}.{{0,120}}({contexto})|({contexto}).{{0,120}}{v})"
    fila = db.execute(text(
        "select id, kind, title from interpretation_sources "
        "where content_clean ~* :d and content_clean ~* :v limit 1"),
        {"d": r"\m" + re.escape(base) + r"\M", "v": v},
    ).first()
    if not fila:
        return None
    return {"kind": "corpus", "tier": "T2", "url": f"interpretation_sources:{fila.id}",
            "cita": fila.title}


def _ref_urls(wikitexto: str, campo: str) -> list[str]:
    """Las URLs de las referencias de un campo de la ficha (antes de limpiarlo)."""
    m = re.search(rf"^\|\s*{re.escape(campo)}\s*=(.*?)(?=^\|)", wikitexto or "", re.M | re.S)
    return re.findall(r"url\s*=\s*(https?://[^\s|}]+)", m.group(1)) if m else []


def _lista_comprobada(wikitexto: str, posicionamiento: str, http=None) -> Dato | None:
    """El puesto de la ficha, solo si la página de spanishcharts que cita lo confirma."""
    puesto = re.search(r"N\.?\s*º\s*(\d+)", posicionamiento or "")
    urls = [u for u in _ref_urls(wikitexto, "posicionamiento") if "spanishcharts" in u]
    if not puesto or not urls:
        return None
    try:
        import httpx

        cliente = http or httpx.Client(timeout=20, headers=UA, follow_redirects=True)
        r = cliente.get(urls[0])
        texto = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r.text)) if r.status_code == 200 else ""
    except Exception as exc:  # noqa: BLE001
        logger.warning("[album_facts] lista: %s", exc)
        return None
    pico = re.search(r"Peak position (\d+)", texto)
    if not pico or pico.group(1) != puesto.group(1):
        return None
    semanas = re.search(r"Weeks on chart (\d+)", texto)
    entrada = re.search(r"Entry \d+ (\d{2}/\d{2}/\d{4})", texto)
    valor = f"n.º {pico.group(1)} en la lista oficial de álbumes de España"
    if semanas:
        valor += f", {semanas.group(1)} semanas en lista"
    if entrada:
        valor += f" (entró el {entrada.group(1).replace('/', '-')})"
    return Dato("listas", valor, [
        {"kind": "wikipedia", "tier": "T2", "url": None, "cita": f"posicionamiento = N.º {puesto.group(1)}"},
        {"kind": "listas", "tier": "T1", "url": str(r.url), "cita": f"Peak position {pico.group(1)}"}])


def datos_corroborados(db, album, *, release_group: str | None, sellos_mb: list[str],
                       wiki: tuple[str, str] | None) -> list[Dato]:
    datos: list[Dato] = []
    ficha = ficha_wikipedia(wiki[1].split("\n'''")[0]) if wiki else {}
    wiki_url = (f"https://es.wikipedia.org/wiki/{wiki[0].replace(' ', '_')}" if wiki else None)
    mb_url = f"https://musicbrainz.org/release-group/{release_group}" if release_group else None

    # Sello: MusicBrainz es T1 por sí solo; Wikipedia, solo si coincide o lo corrobora el corpus.
    sello_wiki = ficha.get("discografica")
    for s in sellos_mb:
        fuentes = [{"kind": "musicbrainz", "tier": "T1", "url": mb_url, "cita": "label-info"}]
        if sello_wiki and _norm(sello_wiki) == _norm(s):
            fuentes.append({"kind": "wikipedia", "tier": "T2", "url": wiki_url,
                            "cita": f"discográfica = {sello_wiki}"})
        datos.append(Dato("sello", s, fuentes))
    if sello_wiki and not datos:
        c = corroborado_en_corpus(db, album.title, sello_wiki,
                                  contexto=r"sello|discogr[aá]fica|edit")
        if c:
            datos.append(Dato("sello", sello_wiki, [
                {"kind": "wikipedia", "tier": "T2", "url": wiki_url,
                 "cita": f"discográfica = {sello_wiki}"}, c]))

    # Productor y estudio: solo con el corpus detrás (una sola fuente secundaria no basta).
    for clave_wiki, campo in (("productor", "productor"), ("estudio", "estudio")):
        valor = ficha.get(clave_wiki)
        if not valor:
            continue
        nombres = [v.strip() for v in re.split(r",| y ", valor) if v.strip()]
        buenos = []
        fuentes = [{"kind": "wikipedia", "tier": "T2", "url": wiki_url,
                    "cita": f"{clave_wiki} = {valor}"}]
        for n in nombres:
            # Que el nombre salga cerca del disco no lo hace productor: tiene que ir
            # junto a «produc…» (o «estudio» para el estudio).
            c = corroborado_en_corpus(db, album.title, n,
                                      contexto=r"produc" if campo == "productor" else r"estudio|grab")
            if c:
                buenos.append(n)
                fuentes.append(c)
        if buenos:
            datos.append(Dato(campo, ", ".join(buenos), fuentes))

    # Recepción: el puesto en la lista oficial que da la ficha, comprobado en la fuente que
    # ella misma cita (el archivo de listas de spanishcharts.com, que reproduce la lista
    # de Promusicae). «Destrozares»: n.º 5, 48 semanas (18-11-2026).
    lista = _lista_comprobada(wiki[1] if wiki else "", ficha.get("posicionamiento", ""))
    if lista:
        datos.append(lista)

    # Primer sencillo: que la canción esté en el disco no prueba que fuera el sencillo
    # (asesor, 18-11-2026). Hace falta un texto del corpus que nombre la canción como
    # sencillo o adelanto del disco.
    # La grabación también puede estar en la ficha («grabación = 12 de junio de 2017 -
    # 11 de noviembre de 2017») o en la entradilla del artículo: «Bienvenidos al temporal»
    # no tiene apartado de grabación y sus escenarios solo salen ahí (19-11-2026).
    if ficha.get("grabacion"):
        datos.append(Dato("grabacion", ficha["grabacion"], [
            {"kind": "wikipedia", "tier": "T2", "url": wiki_url,
             "cita": f"grabación = {ficha['grabacion']}"}]))
    entradilla = frases_de_edicion_en_entradilla(wiki[1] if wiki else "")
    if entradilla:
        datos.append(Dato("seccion", f"Grabación y edición: {entradilla}", [
            {"kind": "wikipedia", "tier": "T2", "url": wiki_url, "cita": "entradilla"}]))
    for titulo, texto in secciones_de_edicion(wiki[1] if wiki else ""):
        datos.append(Dato("seccion", f"{titulo}: {texto}", [
            {"kind": "wikipedia", "tier": "T2", "url": wiki_url, "cita": f"== {titulo} =="}]))

    sencillo = ficha.get("sencillo")
    if sencillo:
        from sqlalchemy import select

        from app.db.models import Song

        titulos = {_norm(t) for t in db.execute(
            select(Song.title).where(Song.album_id == album.id)).scalars()}
        c = (corroborado_en_corpus(db, album.title, sencillo, contexto=r"sencillo|single|adelanto")
             if _norm(sencillo) in titulos else None)
        if c:
            datos.append(Dato("sencillo", sencillo, [
                {"kind": "wikipedia", "tier": "T2", "url": wiki_url, "cita": "single 1"}, c]))
    return datos


# --------------------------------------------------------------------------- #
# Biografías: lo que Wikipedia no da (16-12-2026)
# --------------------------------------------------------------------------- #
# «Cómo se hizo Material defectuoso» (#657) caía en el juez 35/0/0 con un texto
# correcto: la ficha de Wikipedia no trae productor ni estudio, los hechos no llevaban
# «Producción:» ni «Grabación:», el listón le decía al juez «no consta quién participó
# en la producción» y él desconfiaba de todo lo demás. Las dos biografías que se
# afirman (`corpus_for_queries.OBRAS_AUTORIZADAS`) lo cuentan con todo detalle. Con
# esas líneas en los hechos, el mismo texto sacó 42/78/76.
#
# El modelo solo LOCALIZA: cada dato tiene que venir con su cita literal del pasaje, y
# se descarta si la cita no está en el libro o si el valor no está en la cita. «El
# guitarrista se encargó de producirlo» no da un productor: no hay nombre.
VENTANA_BIOGRAFIA = 1500
MAX_MATERIAL_BIOGRAFIA = 24_000
MIN_CITA = 20
CAMPOS_BIOGRAFIA = {
    "productor": "quién lo produjo (nombre propio de la persona o personas)",
    "estudio": "en qué estudio o lugar se GRABÓ (no dónde se mezcló, reamplificó o masterizó)",
    "grabacion": "cuándo se grabó, se mezcló o se masterizó (fechas o periodo)",
    "tecnico": "el técnico de sonido o de grabación (nombre propio)",
    "musicos": "los músicos invitados o colaboradores: solo sus nombres, separados por comas",
}
_ROTULO_SECCION = {"tecnico": "Técnico de sonido", "musicos": "Músicos invitados"}
# Campos que son una persona: sin un nombre propio en el valor no hay dato.
_CAMPOS_PERSONA = ("productor", "tecnico")
_NO_NOMBRES = {"el", "la", "los", "las", "un", "una", "su", "sus", "este", "ese"}


_PALABRA = re.compile(r"[^\W\d_][\w'’]*")
_FECHA = re.compile(r"\d|\b(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|"
                    r"setiembre|octubre|noviembre|diciembre|primavera|verano|oto[ñn]o|"
                    r"invierno)\b", re.I)


def _es_nombre(w: str) -> bool:
    return bool(w) and w[0].isupper() and w.lower() not in _NO_NOMBRES


def _tiene_nombre_propio(valor: str) -> bool:
    return any(_es_nombre(w) for w in _PALABRA.findall(valor or ""))


def _nombre_suelto(nombre: str, cita: str) -> bool:
    """El nombre está en la cita palabra a palabra (con sus mayúsculas) y no es un
    trozo de otro nombre. «el guitarrista se encargó de producirlo» en una frase sobre
    «La Casa de Iñaki» no da «Iñaki» como productor (medido con Material defectuoso):
    un nombre pegado a otra mayúscula, o detrás de «de» con una mayúscula delante, es
    parte de otro nombre; también delante de «de» + mayúscula («Casa» de «Casa de
    Iñaki»). Pegado es separado solo por espacios: «Madrid. Sergio Marcos»
    o «colaboraciones: María» no pegan."""
    n = _PALABRA.findall(nombre or "")
    c = list(_PALABRA.finditer(cita or ""))
    if not n or not any(_es_nombre(w) for w in n):
        return False

    def pegada(i: int, j: int) -> bool:   # c[i] y c[j] (i < j) sin puntuación en medio
        return not (cita[c[i].end():c[j].start()].strip())

    k = len(n)
    for i in range(len(c) - k + 1):
        if [m.group() for m in c[i:i + k]] != n:
            continue
        if i and pegada(i - 1, i):
            antes = c[i - 1].group()
            if _es_nombre(antes):
                continue
            if (antes.lower() in ("de", "del") and i > 1 and pegada(i - 2, i - 1)
                    and _es_nombre(c[i - 2].group())):
                continue
        j = i + k
        if j < len(c) and pegada(j - 1, j):
            despues = c[j].group()
            if _es_nombre(despues):
                continue
            if (despues.lower() in ("de", "del") and j + 1 < len(c) and pegada(j, j + 1)
                    and _es_nombre(c[j + 1].group())):
                continue
        return True
    return False


def _nombres(valor) -> list[str]:
    """Una lista de nombres, venga como lista o como «A, B y C»."""
    partes = valor if isinstance(valor, list) else re.split(
        r"\s*(?:,|;|\by\b|\be\b)\s*", str(valor or ""))
    # «María «Cebolleta». Martín»: el punto tras unas comillas es del OCR del libro.
    limpios = (re.sub(r"([»”\"])\.(?=\s)", r"\1", " ".join(str(x).split())) for x in partes)
    return [x.strip(" .") for x in limpios if x.strip(" .")]


def _plano_cita(s: str) -> str:
    """Para comparar una cita con el libro: sin tildes, sin mayúsculas y sin
    puntuación, que el modelo cambia comillas, rayas y saltos de línea."""
    s = unicodedata.normalize("NFKD", (s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w]+", " ", s).split())


def tramos_de_biografia(filas: list[tuple], titulo: str) -> list[tuple[int, str]]:
    """[(id de la fuente, tramo)] de las biografías que hablan del disco.

    `filas`: (id, título de la sección, texto). Una sección cuyo encabezado nombra el
    disco entra entera (el capítulo de De profundis dedicado a él: los créditos quedan
    lejos de la última mención del título). En el resto, una ventana alrededor de cada
    mención escrita con su mayúscula, como en el enlazador: «material defectuoso» en
    minúscula no es el disco."""
    titulo = (titulo or "").split(",")[0].strip()
    if len(titulo) < 4:
        return []
    patron = re.compile(r"(?<![\w])" + re.escape(titulo) + r"(?![\w])")
    enteras, ventanas = [], []
    for sid, cabecera, texto in filas:
        texto = texto or ""
        if re.search(re.escape(titulo), (cabecera or "").split(" · ", 1)[-1], re.I):
            enteras.append((sid, texto))
            continue
        rangos: list[list[int]] = []
        for m in patron.finditer(texto):
            a, b = max(0, m.start() - VENTANA_BIOGRAFIA), m.end() + VENTANA_BIOGRAFIA
            if rangos and a <= rangos[-1][1]:
                rangos[-1][1] = b
            else:
                rangos.append([a, b])
        ventanas.extend((sid, texto[a:b]) for a, b in rangos)
    out, total = [], 0
    for sid, tramo in enteras + ventanas:
        if total >= MAX_MATERIAL_BIOGRAFIA:
            break
        tramo = tramo[:MAX_MATERIAL_BIOGRAFIA - total]
        out.append((sid, tramo))
        total += len(tramo)
    return out


def validar_extraccion(extraccion: dict, tramos: list[tuple[int, str]]) -> list[Dato]:
    """Los datos de la extracción que se sostienen en el libro, como `Dato`.

    Un dato entra si su cita está, literal salvo puntuación, en un tramo, y además:
    - productor, técnico y músicos: cada nombre está suelto en la cita
      (`_nombre_suelto`); los que no, se tiran uno a uno;
    - estudio: lleva nombre propio y sus palabras están en la cita;
    - grabación: lleva una fecha (cifra, mes o estación) y sus palabras están en la cita.
    Los músicos salen solo con su nombre: el libro llega por OCR («cotos femeninos») y
    copiar el párrafo entero llevaría la errata al texto."""
    planos = [(sid, _plano_cita(t)) for sid, t in tramos]
    datos: list[Dato] = []
    for campo in CAMPOS_BIOGRAFIA:
        item = (extraccion or {}).get(campo)
        if not isinstance(item, dict):
            continue
        cita = " ".join(str(item.get("cita") or "").split())
        cita_p = _plano_cita(cita)
        if len(cita_p) < MIN_CITA:
            continue
        sid = next((s for s, p in planos if cita_p in p), None)
        if sid is None:
            logger.info("[album_facts] %s: la cita no está en el libro: %r", campo, cita[:120])
            continue
        if campo in _CAMPOS_PERSONA or campo == "musicos":
            nombres = [x for x in _nombres(item.get("valor")) if _nombre_suelto(x, cita)]
            if not nombres:
                logger.info("[album_facts] %s sin nombre suelto en su cita: %r",
                            campo, item.get("valor"))
                continue
            valor = (nombres[0] if len(nombres) == 1
                     else ", ".join(nombres[:-1]) + " y " + nombres[-1])
        else:
            valor = " ".join(str(item.get("valor") or "").split()).strip(" .")
            palabras = [w for w in _plano_cita(valor).split() if len(w) >= 4]
            if not palabras or any(not re.search(rf"\b{re.escape(w)}\b", cita_p)
                                   for w in palabras):
                logger.info("[album_facts] %s: el valor %r no está en su cita", campo, valor)
                continue
            if campo == "estudio" and not _tiene_nombre_propio(valor):
                logger.info("[album_facts] estudio sin nombre propio: %r", valor)
                continue
            if campo == "grabacion" and not _FECHA.search(valor):
                logger.info("[album_facts] grabación sin fecha: %r", valor)
                continue
        fuente = [{"kind": "biografia", "tier": "T2", "url": f"interpretation_sources:{sid}",
                   "cita": cita[:400]}]
        if campo in _ROTULO_SECCION:
            datos.append(Dato("seccion", f"{_ROTULO_SECCION[campo]}: {valor}.", fuente))
        else:
            datos.append(Dato(campo, valor, fuente))
    return datos


def _filas_de_biografias(db) -> list[tuple]:
    from sqlalchemy import or_, select

    from app.db.models import InterpretationSource
    from app.services.corpus_for_queries import OBRAS_AUTORIZADAS

    filtros = [(InterpretationSource.kind == k) & InterpretationSource.title.startswith(t)
               for k, t in OBRAS_AUTORIZADAS]
    return [tuple(f) for f in db.execute(
        select(InterpretationSource.id, InterpretationSource.title,
               InterpretationSource.content_clean)
        .where(or_(*filtros)).order_by(InterpretationSource.id)).all()]


_SYS_BIOGRAFIA = """Eres un documentalista. Te doy pasajes de dos biografías de \
Extremoduro y Robe. Localiza en ellos los datos de grabación del disco que te indico.

Para cada campo devuelve {"valor": "...", "cita": "..."} o null:
- "cita": el fragmento de UN pasaje que lo dice, COPIADO CARÁCTER A CARÁCTER (máximo \
300 caracteres). Si no puedes copiarlo literal, devuelve null.
- "valor": el dato, con las mismas palabras de la cita. En "productor", "tecnico" y \
"musicos", solo los nombres propios tal como están escritos, separados por comas.

Reglas:
- Solo cuenta lo que el pasaje dice de ESE disco. Si habla de otro disco, de una \
canción suelta o de una gira, no sirve.
- No deduzcas: «el guitarrista se encargó de producirlo» no da un nombre. Usa el \
nombre que aparezca escrito en la cita.
- Si no consta, null. Prefiero null a un dato dudoso.

Responde solo con JSON: {"productor": ..., "estudio": ..., "grabacion": ..., \
"tecnico": ..., "musicos": ...}"""


def _extraer_con_llm(album, artista: str, tramos: list[tuple[int, str]], client=None) -> dict:
    """Llama al modelo. Lanza si falla (quien llama decide no guardar la caché)."""
    from app.services.openai_chat import openai_chat_kwargs

    if client is None:
        import os

        from openai import OpenAI

        client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
    campos = "\n".join(f"- {k}: {v}" for k, v in CAMPOS_BIOGRAFIA.items())
    pasajes = "\n\n".join(f"[PASAJE {i + 1}]\n{t}" for i, (_s, t) in enumerate(tramos))
    resp = client.chat.completions.create(
        messages=[
            {"role": "system", "content": _SYS_BIOGRAFIA},
            {"role": "user", "content": f"DISCO: «{album.title}» ({artista}, {album.year}).\n"
                                        f"CAMPOS:\n{campos}\n\nPASAJES:\n{pasajes}"},
        ],
        response_format={"type": "json_object"},
        **openai_chat_kwargs("chat", temperature=0.0, max_completion_tokens=3000),
    )
    return json.loads(resp.choices[0].message.content or "{}")


def datos_de_biografia(db, album, ya: list[Dato], *, client=None) -> tuple[list[Dato], bool]:
    """Lo que las biografías dicen de la grabación del disco y no traen ya `ya`.

    Devuelve (datos, completo). `completo` es False si el modelo falló: entonces no se
    guarda la caché, para que la próxima vez se vuelva a intentar."""
    from app.db.models import Artist

    try:
        tramos = tramos_de_biografia(_filas_de_biografias(db), album.title)
        if not tramos:
            return [], True
        artista = db.get(Artist, album.artist_id)
        extraccion = _extraer_con_llm(album, artista.name if artista else "", tramos, client)
    except Exception as exc:  # noqa: BLE001 — sin modelo o sin BD, sin datos (no se inventan)
        logger.warning("[album_facts] biografías de %s: %s", album.slug, exc)
        return [], False
    hay = {d.campo for d in ya}
    # Productor y estudio de Wikipedia + corpus mandan: el libro solo cubre el hueco.
    # La grabación cuenta como hueco si no hay ni fechas ni estudio.
    tapados = {"productor"} & hay
    if hay & {"estudio", "grabacion"}:
        tapados |= {"estudio", "grabacion"}
    return [d for d in validar_extraccion(extraccion, tramos) if d.campo not in tapados], True


# --------------------------------------------------------------------------- #
# Entrada: con caché en data/album_facts/<slug>.json
# --------------------------------------------------------------------------- #
def _release_group(db, album) -> str | None:
    from app.db.models import EntityRelation

    for r in db.query(EntityRelation).filter(
            EntityRelation.subject_type == "album", EntityRelation.subject_id == album.id,
            EntityRelation.predicate == "sameAs", EntityRelation.status == "verificada"):
        lit = r.object_literal if isinstance(r.object_literal, str) else json.dumps(r.object_literal)
        m = re.search(r"musicbrainz\.org/release-group/([0-9a-f-]{36})", lit or "")
        if m:
            return m.group(1)
    return None


def datos_del_disco(db, album, *, refrescar: bool = False) -> list[Dato]:
    """Los datos corroborados del disco. Nunca lanza: ante un fallo, lista vacía."""
    ruta = _dir_cache() / f"{album.slug}.json"
    if ruta.exists() and not refrescar:
        try:
            guardado = json.loads(ruta.read_text())
            if guardado.get("version") == VERSION_CACHE:
                return [Dato(**d) for d in guardado["datos"]]
        except Exception:  # noqa: BLE001 — caché rota: se rehace
            pass
    try:
        import httpx

        from app.db.models import Artist

        artista = db.get(Artist, album.artist_id)
        rg = _release_group(db, album)
        with httpx.Client(timeout=30, headers=UA, follow_redirects=True) as http:
            sellos = sellos_musicbrainz(http, rg) if rg else []
            wiki = pagina_wikipedia(http, album.title, artista.name if artista else "")
        datos = datos_corroborados(db, album, release_group=rg, sellos_mb=sellos, wiki=wiki)
    except Exception as exc:  # noqa: BLE001 — sin red, sin datos (no se inventan)
        logger.warning("[album_facts] %s: %s", album.slug, exc)
        return []
    bio, completo = datos_de_biografia(db, album, datos)
    datos.extend(bio)
    if not completo:
        return datos
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(json.dumps({
            "album": album.slug, "version": VERSION_CACHE,
            "extraido": datetime.now(UTC).isoformat(timespec="seconds"),
            "datos": [asdict(d) for d in datos]}, ensure_ascii=False, indent=1))
    except OSError as exc:
        logger.warning("[album_facts] no se pudo guardar la caché: %s", exc)
    return datos
