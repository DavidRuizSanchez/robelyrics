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

VERSION_CACHE = 3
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
                                    "dice quién toca en esta canción en concreto)"),
                  "estructura": ("Estructura de la canción (de los tiempos de su letra "
                                 "sincronizada)"),
                  "sonido": "Cómo suena la grabación (medido sobre su audio de estudio)",
                  }[self.campo]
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

    # La duración NO se da (11-12-2026): cada fuente la redondea a su manera (3:09 o
    # 3:10, 2:22 o 2:23) y el fact-check tumbaba el texto por un segundo. No dice nada
    # de cómo es la canción.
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


# La estructura sale de la letra sincronizada (`lines.start_seconds`, de LRCLIB): 134
# de las 153 canciones la tienen (11-12-2026). Es el único dato de «cómo está hecha»
# la canción que no hay que inventar: cuándo entra la voz, qué estrofa se repite y
# dónde pasa mucho tiempo sin letra nueva. QUÉ suena en esos huecos no lo dice: un
# hueco no es «un solo de guitarra».
MIN_HUECO_S = 12      # segundos de más sobre el ritmo habitual entre versos
MIN_ENTRADA_S = 8     # una voz que entra antes no es una intro que contar
MIN_CIERRE_S = 15
MIN_RACHA = 3         # un verso cantado tantas veces seguidas se cuenta
_VECES_TXT = {3: "tres", 4: "cuatro", 5: "cinco", 6: "seis"}
_ANOTACION = re.compile(r"^\s*[\[*(].*[\]*)]\s*$")


def _mmss(seg: int) -> str:
    return f"{seg // 60}:{seg % 60:02d}"


def estructura(lineas: list[tuple[int, str, int | None]], duracion: int | None
               ) -> DatoCancion | None:
    """`lineas`: (estrofa, texto, segundo en que arranca) en orden. None si no hay
    tiempos bastantes para decir nada con fundamento."""
    versos = [(e, t.strip(), s) for e, t, s in lineas if t.strip() and not _ANOTACION.match(t)]
    if len(versos) < 4:
        return None
    partes: list[str] = []
    # Estrofas que se repiten enteras (mismo texto salvo puntuación).
    estrofas: dict[int, list[str]] = {}
    for e, t, _ in versos:
        estrofas.setdefault(e, []).append(_norm(t))
    firmas: dict[tuple[str, ...], list[int]] = {}
    for e, ls in estrofas.items():
        firmas.setdefault(tuple(ls), []).append(e)
    orden = list(estrofas)  # estrofas en orden de aparición
    partes.append(f"{len(estrofas)} estrofas")
    # Con su número y sus DOS primeros versos: dando solo el primero, el redactor le pegaba
    # delante el último de la estrofa anterior («Un pedacito del cielo / ¿Quién me
    # registra…», «Y en los nenúfares me aposaré / Sucio…», 11-12-2026).
    por_inicio: dict[str, list[list[int]]] = {}
    for firma, cuales in firmas.items():
        if len(cuales) >= 2 and len(firma) >= 2:
            inicio = " / ".join(t for e, t, _ in versos if e == cuales[0])
            por_inicio.setdefault(" / ".join(inicio.split(" / ")[:2]), []).append(cuales)

    def _num(cuales: list[int]) -> str:
        return _y([f"la {orden.index(c) + 1}.ª" for c in cuales])

    for inicio, grupos in por_inicio.items():
        if len(grupos) == 1:
            # «Son la misma, la que empieza…»: el juez lo leía como que solo se repetía el
            # arranque, y el redactor citaba de más (Menamoro, 18-12-2026).
            partes.append(f"{_num(grupos[0])} estrofa son idénticas de principio a fin "
                          f"(empiezan «{inicio}»)")
            continue
        # Dos bloques repetidos que empiezan igual y cambian después (So payaso: la 2.ª=4.ª
        # y la 6.ª=8.ª). Dichos por separado con el mismo inicio, el redactor leía dos
        # estribillos distintos o uno solo repetido cuatro veces (18-12-2026).
        todas = sorted((c for g in grupos for c in g), key=orden.index)
        iguales = [f"{_num(g[:1])} es igual que {_num(g[1:])}" if len(g) == 2
                   else f"{_num(g)} son iguales" for g in grupos]
        partes.append(f"{_num(todas)} estrofa empiezan igual, «{inicio}», pero no son "
                      f"todas idénticas: {', y '.join(iguales)}")
    # Un verso que se canta varias veces seguidas dentro de su estrofa (Posado: el último
    # de la primera, cuatro veces). Sin el dato, el juez tumbaba «cuatro veces» por no
    # poder comprobarlo y el redactor lo contaba a ojo (18-12-2026).
    for e in orden:
        racha_txt, racha = None, 0
        filas = [t for ee, t, _ in versos if ee == e] + [None]
        for t in filas:
            if t is not None and racha_txt is not None and _norm(t) == _norm(racha_txt):
                racha += 1
                continue
            if racha >= MIN_RACHA:
                partes.append(f"en la {orden.index(e) + 1}.ª estrofa, «{racha_txt}» se canta "
                              f"{_VECES_TXT.get(racha, racha)} veces seguidas")
            racha_txt, racha = t, 1
    tiempos = [(t, s) for _, t, s in versos if s is not None]
    if len(tiempos) >= 0.7 * len(versos):
        if tiempos[0][1] >= MIN_ENTRADA_S:
            partes.append(f"la voz entra en el {_mmss(tiempos[0][1])}")
        pasos = [b[1] - a[1] for a, b in zip(tiempos, tiempos[1:], strict=False)
                 if b[1] >= a[1]]
        habitual = sorted(pasos)[len(pasos) // 2] if pasos else 0
        huecos = [f"del {_mmss(a[1])} al {_mmss(b[1])}"
                  for a, b in zip(tiempos, tiempos[1:], strict=False)
                  if b[1] - a[1] - habitual >= MIN_HUECO_S]
        if huecos:
            partes.append("pasa mucho más tiempo del habitual sin un verso nuevo "
                          + _y(huecos) + " (de un arranque de verso al siguiente)")
        if duracion and duracion - tiempos[-1][1] >= MIN_CIERRE_S:
            # «Unos N s» y no la duración exacta: la de la letra sincronizada no es la
            # de las tiendas, y un segundo de diferencia lo tumba el fact-check.
            resto = int(round((duracion - tiempos[-1][1]) / 5) * 5)
            partes.append(f"tras el último verso (arranca en el {_mmss(tiempos[-1][1])}) "
                          f"quedan unos {resto} segundos de canción")
    if len(partes) < 2:
        return None
    return DatoCancion("estructura", "; ".join(partes),
                       [{"fuente": "LRCLIB", "dato": "letra sincronizada"}])


def estructura_de_cancion(db, song) -> DatoCancion | None:
    from sqlalchemy import select

    from app.db.models import Line

    filas = db.execute(select(Line.stanza_index, Line.text, Line.start_seconds)
                       .where(Line.song_id == song.id).order_by(Line.line_index)).all()
    return estructura([tuple(f) for f in filas], getattr(song, "duration_sec", None))


# Un análisis de canción solo se propone si hay de qué escribir la música (método 3,
# David, 18-12-2026). En dos tandas con el redactor viejo, las que pasaban tenían el sonido
# medido; Menamoro, Jesucristo García y Viajando no pasaron nunca: sin sonido, o con solo
# la tonalidad, no hay de dónde sacar cómo suena sin inventarlo.
# Lo medido el 18-12-2026 (7 de 8 en dos tandas) eran canciones con los cuatro datos y
# un momento de sonido ligado a la canción; con solo la tonalidad (Viajando) no hay cómo
# suena. Si se quiere bajar a tres, medir antes una muestra de tres.
MIN_DATOS_ANALISIS = 4
_CAMPOS_ANALISIS = {"musicos", "grabacion", "estructura", "sonido"}


def _tiene_momento(dato: DatoCancion) -> bool:
    """El sonido trae algo más que la ficha (tonalidad y tempo van al final y empiezan
    por «la grabación»: ver `song_audio.sonido`)."""
    return bool(dato.valor) and not dato.valor.startswith("la grabación ")


def elegible_para_analisis(datos: list[DatoCancion]) -> bool:
    campos = {("musicos" if d.campo == "musicos_disco" else d.campo) for d in datos}
    return (len(campos & _CAMPOS_ANALISIS) >= MIN_DATOS_ANALISIS
            and any(d.campo == "sonido" and _tiene_momento(d) for d in datos))


def datos_de_cancion(db, song, *, refrescar: bool = False) -> list[DatoCancion]:
    """Los datos de la grabación de una canción de estudio. Si la pista no tiene músicos
    en MusicBrainz, van los del disco, dichos como del disco. Y su estructura, de la
    letra sincronizada, en cualquier canción."""
    propios: list[DatoCancion] = []
    try:
        est = estructura_de_cancion(db, song)
    except Exception as exc:  # noqa: BLE001 — sin estructura, el resto sigue
        logger.warning("[song_facts] estructura de «%s»: %s", song.title, exc)
        est = None
    album = getattr(song, "album", None)
    if album is not None and album.kind in ("studio", "ep"):
        pistas = datos_del_disco_por_pista(db, album, refrescar=refrescar)
        propios = list(pistas.get(_norm(song.title)) or [])
        if not any(d.campo == "musicos" for d in propios):
            propios += pistas.get("__disco__") or []
    try:
        from app.services.song_audio import sonido_de_cancion
        son = sonido_de_cancion(db, song)
    except Exception as exc:  # noqa: BLE001 — sin medida de audio, el resto sigue
        logger.warning("[song_facts] sonido de «%s»: %s", song.title, exc)
        son = None
    return propios + ([est] if est else []) + ([son] if son else [])
