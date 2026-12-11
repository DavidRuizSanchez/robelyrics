"""Datos de la GRABACIÓN de una canción (quién toca qué, dónde y cuándo se grabó), con fuente.

Medido el 11-12-2026: los análisis de canción caían todos en el juez por «no analiza la
música: ni instrumentos, ni quién toca, ni cómo se grabó», y los datos duros de una
canción eran una línea (disco y año). El listón no se toca (David, 01-12-2026): el
material se busca. Estaba en dos sitios fiables:

- **MusicBrainz** (T1), por PISTA: los músicos con su instrumento, la producción, los
  arreglos y dónde y cuándo se grabó y se mezcló, y la duración. Cubre 84 de las 105
  canciones de Extremoduro; los discos de Robe en solitario no traen nada.
- **Wikipedia en español**, el apartado «Personal» del DISCO: quién toca en el disco
  (no en una pista concreta). Fuente secundaria: cada músico se da por bueno solo si
  es una persona de nuestra BD o el corpus lo nombra junto al disco.

Lo que no casa no se devuelve: nunca se adivina quién toca. La línea dice siempre si el
dato es de la pista o del disco, porque «en el disco toca X» no es «en esta canción».
La caché vive en /tmp (`data/` es de solo lectura en los contenedores) con la fecha de
extracción y la fuente de cada dato.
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

VERSION_CACHE = 1
MAX_EDICIONES = 6

# Instrumentos de MusicBrainz (inglés) → como se dicen aquí. Lo que no está en la lista
# se deja como lo escribe MusicBrainz antes que traducirlo a ojo.
INSTRUMENTOS = {
    "guitar": "guitarra", "electric guitar": "guitarra eléctrica",
    "acoustic guitar": "guitarra acústica", "spanish acoustic guitar": "guitarra española",
    "classical guitar": "guitarra clásica", "slide guitar": "guitarra slide",
    "bass guitar": "bajo", "electric bass guitar": "bajo eléctrico", "bass": "bajo",
    "double bass": "contrabajo", "drums (drum set)": "batería", "drums": "batería",
    "drum set": "batería", "percussion": "percusión", "piano": "piano",
    "keyboard": "teclados", "keyboards": "teclados", "synthesizer": "sintetizador",
    "organ": "órgano", "hammond organ": "órgano Hammond", "violin": "violín",
    "viola": "viola", "cello": "violonchelo", "saxophone": "saxofón",
    "tenor saxophone": "saxo tenor", "alto saxophone": "saxo alto", "trumpet": "trompeta",
    "trombone": "trombón", "flute": "flauta", "clarinet": "clarinete",
    "harmonica": "armónica", "accordion": "acordeón", "mandolin": "mandolina",
    "banjo": "banjo", "cajón": "cajón", "tambourine": "pandereta",
    "strings": "cuerdas", "string section": "sección de cuerdas", "horn": "trompa",
    "bouzouki": "buzuki", "lute": "laúd", "bandurria": "bandurria", "sitar": "sitar",
    "glockenspiel": "glockenspiel", "vibraphone": "vibráfono", "programming": "programación",
}
VOCES = {"lead vocals": "voz", "background vocals": "coros", "choir vocals": "coro",
         "spoken vocals": "voz recitada", "guest": "voz invitada"}
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre")


@dataclass
class DatoCancion:
    campo: str            # musicos | grabacion | duracion | musicos_disco
    valor: str
    fuentes: list[dict] = field(default_factory=list)

    def linea(self) -> str:
        rotulo = {"musicos": "Músicos de la grabación de la canción",
                  "grabacion": "Grabación de la canción",
                  "duracion": "Duración de la canción",
                  "musicos_disco": ("Músicos del disco (tocan en el disco; la fuente no "
                                    "dice quién toca en esta canción en concreto)")}[self.campo]
        return f"{rotulo}: {self.valor}."


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", (s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"\(.*?\)|\[.*?\]", " ", s)
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", s).split())


def _dir_cache() -> Path:
    import os
    import tempfile

    return Path(os.environ.get("SONG_FACTS_DIR") or Path(tempfile.gettempdir()) / "song_facts")


def _fecha(f: str | None) -> str:
    """«2001-10» → «octubre de 2001»; «2001» → «2001»; un día no se inventa."""
    if not f:
        return ""
    m = re.match(r"(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?$", f)
    if not m:
        return ""
    anio, mes, dia = m.groups()
    if mes and dia:
        return f"{int(dia)} de {MESES[int(mes) - 1]} de {anio}"
    if mes:
        return f"{MESES[int(mes) - 1]} de {anio}"
    return anio


def _periodo(rel: dict) -> str:
    ini, fin = _fecha(rel.get("begin")), _fecha(rel.get("end"))
    if ini and fin and ini != fin:
        return f"entre {ini} y {fin}"
    return ini or fin


def _instrumento(rel: dict) -> str:
    if rel.get("type") == "vocal":
        attrs = [VOCES.get(a.lower(), a) for a in rel.get("attributes") or []]
        return " y ".join(dict.fromkeys(attrs)) if attrs else "voz"
    attrs = [a for a in rel.get("attributes") or [] if a.lower() not in ("additional", "guest", "solo")]
    return " y ".join(dict.fromkeys(INSTRUMENTOS.get(a.lower(), a) for a in attrs)) or "instrumento"


def _y(cosas: list[str]) -> str:
    cosas = [c for c in cosas if c]
    if len(cosas) <= 1:
        return "".join(cosas)
    return ", ".join(cosas[:-1]) + " y " + cosas[-1]


def nombre_de_casa(nombres: dict[str, str], nombre_mb: str) -> str:
    """El nombre con que lo escribe nuestra ficha (Wikipedia manda en la grafía); si no
    hay ficha, el de MusicBrainz tal cual."""
    n = _norm(nombre_mb)
    if n in nombres:
        return nombres[n]
    tokens = set(n.split())
    for clave, visible in nombres.items():
        # «Iñaki Antón» dentro de «Iñaki Antón Gil»: todas las palabras, y al menos dos.
        if len(tokens) >= 2 and tokens <= set(clave.split()):
            return visible
    return nombre_mb


def datos_de_pista(recording: dict, nombres: dict[str, str]) -> list[DatoCancion]:
    """Lo que MusicBrainz dice de UNA grabación (sus `relations`)."""
    rels = recording.get("relations") or []
    url = f"https://musicbrainz.org/recording/{recording.get('id')}"
    fuente = [{"kind": "musicbrainz", "tier": "T1", "url": url}]
    out: list[DatoCancion] = []

    por_persona: dict[str, list[str]] = {}
    for r in rels:
        if r.get("type") in ("instrument", "vocal") and r.get("artist"):
            quien = nombre_de_casa(nombres, r["artist"].get("name", ""))
            por_persona.setdefault(quien, []).append(_instrumento(r))
    if por_persona:
        out.append(DatoCancion("musicos", _y([f"{q} ({' y '.join(dict.fromkeys(i))})"
                                               for q, i in por_persona.items()]), fuente))

    partes = []
    for tipo, verbo in (("recorded at", "grabada en"), ("mixed at", "mezclada en")):
        sitios = [r["place"].get("name", "") + (f" ({_periodo(r)})" if _periodo(r) else "")
                  for r in rels if r.get("type") == tipo and r.get("place")]
        if sitios:
            partes.append(f"{verbo} {_y(list(dict.fromkeys(sitios)))}")
    for tipo, rotulo in (("producer", "producción de"), ("arranger", "arreglos de"),
                         ("engineer", "ingeniería de sonido de"), ("mix", "mezcla de")):
        quienes = [nombre_de_casa(nombres, r["artist"].get("name", "")) for r in rels
                   if r.get("type") == tipo and r.get("artist")]
        if quienes:
            partes.append(f"{rotulo} {_y(list(dict.fromkeys(quienes)))}")
    if partes:
        out.append(DatoCancion("grabacion", "; ".join(partes), fuente))

    ms = recording.get("length")
    if isinstance(ms, int) and ms > 20_000:
        seg = round(ms / 1000)
        out.append(DatoCancion("duracion", f"{seg // 60}:{seg % 60:02d}", fuente))
    return out


_PERSONAL = re.compile(r"^==+\s*(Personal|Músicos|Créditos|Formación)\s*==+\s*$", re.I | re.M)


# Lo que no es un músico: el apartado mezcla técnicos y diseño, y a veces va al revés
# («Ingeniero de sonido: J. J. Serrano»). Solo se quiere quién toca.
_NO_MUSICO = re.compile(r"ingenier|t[ée]cnic|produc|mezcl|masteriz|grabaci|dise[ñn]o|"
                        r"fotograf|portada|ilustraci|manag|direcci|asistente|edici|"
                        r"agradec|arte\b|sonido", re.I)


def _parece_persona(nombre: str) -> bool:
    palabras = [w for w in re.split(r"\s+", nombre.strip()) if w]
    return (1 <= len(palabras) <= 5 and not _NO_MUSICO.search(nombre)
            and all(w[0].isupper() or w.lower() in ("de", "del", "la", "y") for w in palabras))


def personal_wikipedia(wikitexto: str) -> list[tuple[str, str]]:
    """[(nombre, papel)] del apartado «Personal» del artículo del disco."""
    from app.services.album_facts import _limpiar_wiki

    m = _PERSONAL.search(wikitexto or "")
    if not m:
        return []
    resto = wikitexto[m.end():]
    fin = re.search(r"^==", resto, re.M)
    bloque = resto[:fin.start()] if fin else resto
    out = []
    for linea in bloque.splitlines():
        if not linea.startswith("*"):
            continue
        limpia = _limpiar_wiki(linea.lstrip("* "))
        if ":" not in limpia:
            continue
        nombre, papel = (x.strip(" .") for x in limpia.split(":", 1))
        if nombre and papel and len(nombre) < 60 and _parece_persona(nombre) \
                and not _NO_MUSICO.search(papel):
            out.append((nombre, papel[:120]))
    return out


def _nombres_de_casa(db) -> dict[str, str]:
    from app.db.models import Person

    out: dict[str, str] = {}
    for p in db.query(Person).all():
        visible = p.stage_name or p.full_name
        for n in (p.full_name, p.stage_name):
            if n:
                out.setdefault(_norm(n), visible)
    return out


def musicos_del_disco(db, album, wikitexto: str, nombres: dict[str, str]) -> DatoCancion | None:
    """El personal del disco según Wikipedia, solo con los músicos que corroboramos."""
    from app.services.album_facts import corroborado_en_corpus

    buenos, fuentes = [], []
    for nombre, papel in personal_wikipedia(wikitexto):
        n = _norm(nombre)
        if n in nombres or any(len(set(n.split())) >= 2 and set(n.split()) <= set(k.split())
                               for k in nombres):
            buenos.append(f"{nombre_de_casa(nombres, nombre)} ({papel.lower()})")
            continue
        corpus = corroborado_en_corpus(db, album.title, nombre)
        if corpus:
            buenos.append(f"{nombre} ({papel.lower()})")
            fuentes.append(corpus)
    if not buenos:
        return None
    return DatoCancion("musicos_disco", _y(buenos),
                       [{"kind": "wikipedia", "tier": "T2", "url": "es.wikipedia.org"}] + fuentes)


def _mejor_edicion(http, release_group: str) -> dict | None:
    """La edición del release-group con más créditos por pista (no todas los traen)."""
    from app.services.album_facts import PAUSA_MB, _mb_get

    r = _mb_get(http, f"https://musicbrainz.org/ws/2/release-group/{release_group}",
                {"inc": "releases", "fmt": "json"})
    if r is None or r.status_code != 200:
        return None
    mejor, n_mejor = None, -1
    for rel in (r.json().get("releases") or [])[:MAX_EDICIONES]:
        time.sleep(PAUSA_MB)
        d = _mb_get(http, f"https://musicbrainz.org/ws/2/release/{rel['id']}",
                    {"inc": "recordings+recording-level-rels+artist-rels+place-rels",
                     "fmt": "json"})
        if d is None or d.status_code != 200:
            continue
        js = d.json()
        n = sum(len(t["recording"].get("relations") or [])
                for m in js.get("media") or [] for t in m.get("tracks") or [])
        if n > n_mejor:
            mejor, n_mejor = js, n
    return mejor


def datos_del_disco_por_pista(db, album, *, refrescar: bool = False) -> dict:
    """{titulo_normalizado: [DatoCancion…], "__disco__": [DatoCancion…]} de un disco.
    Nunca lanza: sin red, diccionario vacío (no se inventa nada)."""
    ruta = _dir_cache() / f"{album.slug}.json"
    if ruta.exists() and not refrescar:
        try:
            guardado = json.loads(ruta.read_text())
            if guardado.get("version") == VERSION_CACHE:
                return {k: [DatoCancion(**d) for d in v] for k, v in guardado["pistas"].items()}
        except Exception:  # noqa: BLE001 — caché rota: se rehace
            pass
    try:
        import httpx

        from app.db.models import Artist
        from app.services.album_facts import UA, _release_group, pagina_wikipedia

        nombres = _nombres_de_casa(db)
        rg = _release_group(db, album)
        artista = db.get(Artist, album.artist_id)
        pistas: dict[str, list[DatoCancion]] = {}
        with httpx.Client(timeout=40, headers=UA, follow_redirects=True) as http:
            edicion = _mejor_edicion(http, rg) if rg else None
            for m in (edicion or {}).get("media") or []:
                for t in m.get("tracks") or []:
                    datos = datos_de_pista(t["recording"], nombres)
                    if datos:
                        pistas.setdefault(_norm(t["recording"].get("title") or t.get("title")),
                                          datos)
            wiki = pagina_wikipedia(http, album.title, artista.name if artista else "")
        disco = musicos_del_disco(db, album, wiki[1], nombres) if wiki else None
        if disco:
            pistas["__disco__"] = [disco]
    except Exception as exc:  # noqa: BLE001 — sin red, sin datos
        logger.warning("[song_facts] %s: %s", album.slug, exc)
        return {}
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(json.dumps({
            "album": album.slug, "version": VERSION_CACHE,
            "extraido": datetime.now(UTC).isoformat(timespec="seconds"),
            "pistas": {k: [asdict(d) for d in v] for k, v in pistas.items()}},
            ensure_ascii=False, indent=1))
    except OSError as exc:
        logger.warning("[song_facts] no se pudo guardar la caché: %s", exc)
    return pistas


def datos_de_cancion(db, song, *, refrescar: bool = False) -> list[DatoCancion]:
    """Los datos de la grabación de una canción de estudio. Si la pista no tiene músicos
    en MusicBrainz, van los del disco, dichos como del disco."""
    album = getattr(song, "album", None)
    if album is None or album.kind not in ("studio", "ep"):
        return []
    pistas = datos_del_disco_por_pista(db, album, refrescar=refrescar)
    propios = list(pistas.get(_norm(song.title)) or [])
    if not any(d.campo == "musicos" for d in propios):
        propios += pistas.get("__disco__") or []
    return propios
