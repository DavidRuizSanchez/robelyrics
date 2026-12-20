"""Las historias de un disco: qué hay que CONTAR antes de escribir.

Criterio de David (18-11-2026), tras leer tres borradores de discos: «parece una
concatenación de canciones y versos, sin ningún toque fan ni explicación ni anécdota.
Debe ser una mezcla entre exactitud técnica y comentarios sobre cosas curiosas del
disco». El motor de fichas planifica desde una lista de cosas que cubrir (fecha, sello,
canciones, sonido) y escribe sección a sección: sale una ficha, por mucho «escribe como
un fan» que se le pida.

Aquí se hace al revés: primero el inventario de historias, cada una con un ANCLA que no
es la letra (una declaración, la grabación, el vídeo, las listas, un directo, la
portada…), su tramo LITERAL de la fuente y quién lo dice. Luego se escribe una sección
por historia. Tres reglas que salen de lo medido el 18-11:

- **El tramo se comprueba por texto**: si no está literal en su fuente, la historia no
  existe (el redactor no puede apoyarse en una paráfrasis del inventario).
- **Quién habla**: en una entrevista transcrita, «después de doce años casi todos
  juntos» era la pregunta del locutor, no Robe (`habla_el_protagonista`).
- **Ni una historia por canción**: la crítica de Mondo Sonoro y las diez letras van
  canción a canción, y meterlas como candidatas reproducía el repaso. Una canción entra
  dentro de una historia, no como historia.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import asdict, dataclass, field

logger = logging.getLogger(__name__)

ANCLAS = ("declaracion", "testimonio", "grabacion", "video", "listas", "directo",
          "portada_titulo", "contexto", "dato")
PROPIOS = ("robe_interview", "entorno_interview")
MAX_HISTORIAS = 7
_ETIQUETA_ROBE = re.compile(r"^\s*Robe\s*:\s*")


@dataclass
class Historia:
    gancho: str                 # qué se cuenta, en una línea
    ancla: str                  # una de ANCLAS: nunca «la letra»
    fuente: str                 # «P3 · título» o «hechos duros»
    tramo: str                  # LITERAL de la fuente
    quien: str                  # robe | entorno | tercero | hechos
    afirmable: bool             # propio, hecho duro o corroborado
    canciones: list[str] = field(default_factory=list)
    motivo: str = ""            # por qué no es afirmable, si no lo es
    contexto: str = ""          # el pasaje entero, para escribir y verificar
    citable: bool = False       # se puede entrecomillar (entrevista ESCRITA de Robe)

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("contexto", None)
        return d


_HOSTS_HABLADOS = re.compile(r"youtube\.com|youtu\.be|ivoox|spotify|podcast|cadenaser|rtve",
                             re.I)


def es_transcrita(p: dict) -> bool:
    """¿El pasaje es una entrevista HABLADA (vídeo, radio) transcrita a máquina?
    Criterio de David (18-11-2026): se afirma lo que cuenta, pero no se entrecomilla.
    En el corpus casi todas las entrevistas de Robe son vídeos de YouTube, con kind
    `robe_interview`: mirar solo el kind `youtube_transcript` las dejaba citables."""
    from app.services.corpus_for_queries import es_entrevista_transcrita

    return (es_entrevista_transcrita(p.get("kind"), p.get("title"))
            or bool(_HOSTS_HABLADOS.search(p.get("url") or "")))


def _plano(s: str) -> str:
    s = re.sub(r"[«»\"“”‘’']", "", s or "")
    s = re.sub(r"(?:\.\s*){2,}|…", ". ", s)   # «tristes...» y «tristes.» son lo mismo
    return re.sub(r"\s+", " ", s).strip().lower()


def _plano_cita(s: str) -> str:
    """Como `_plano`, y « / » es un salto de verso: «Te llevaré a mi hogar / Para que veas
    el mar» está literal en una letra que lo trae en dos líneas."""
    return _plano(re.sub(r"\s*/\s*", " ", s or ""))


def tramo_literal(tramo: str, fuente: str) -> bool:
    """¿El tramo está, palabra por palabra, en su fuente? (sin contar comillas ni
    espacios). Mínimo 25 caracteres: un tramo corto casa con cualquier cosa."""
    t = _plano(tramo)
    return len(t) >= 25 and t in _plano(fuente)


def consultas_del_disco(titulo: str, canciones: list[str]) -> list[str]:
    """Consultas que buscan HISTORIAS, no cobertura."""
    base = [
        f"Robe cuenta cómo nació el disco {titulo}",
        f"Robe habla del disco {titulo} en una entrevista",
        f"anécdotas de la grabación de {titulo}",
        f"rueda de prensa de presentación de {titulo}",
        f"portada y título del disco {titulo}",
        f"videoclip de {titulo}",
        f"gira y conciertos de {titulo}",
        f"los músicos de la banda de Robe en {titulo}",
    ]
    return base + [f"Robe explica la canción {c}" for c in canciones[:12]]


_SYS_EDITOR = (
    "Eres el editor de un blog de fans de Robe y Extremoduro. Te dan PASAJES del corpus "
    "(cada uno con su id, tipo y autor) y los DATOS DUROS de un disco. Eliges las "
    "HISTORIAS que merecen contarse en un post sobre ese disco: lo curioso, la anécdota, "
    "lo que contó Robe, cómo se grabó, el vídeo, cómo le fue en listas, los directos.\n"
    "REGLAS:\n"
    "- Cada historia tiene un ANCLA que NO es la letra de una canción: declaracion (Robe "
    "lo dice), testimonio (alguien de su entorno), grabacion, video, listas, directo, "
    "portada_titulo, contexto o dato.\n"
    "- NADA de una historia por canción. Una canción solo entra DENTRO de una historia "
    "que tenga otro ancla (en «canciones» la nombras).\n"
    "- «tramo»: copia LITERAL, sin cambiar una palabra, el trozo del pasaje (o de los "
    "datos duros) que sostiene la historia; entre 25 y 300 caracteres.\n"
    "- «quien»: robe, entorno, tercero (crítico, analista, fan, locutor) o hechos (datos "
    "duros). En una entrevista transcrita, una PREGUNTA es del entrevistador: quien = "
    "tercero.\n"
    "- Los DATOS DUROS también dan historias (fuente «hechos duros»): cómo se grabó y "
    "quién lo produjo, el sencillo que lo adelantó, la canción más larga, cómo le fue en "
    "listas. La fecha de salida y el sello NO son una historia: van en la entradilla.\n"
    "- El «gancho» cuenta lo CURIOSO, no el dato seco.\n"
    "- Cada dato en UNA sola historia. Entre 3 y 7 historias; si no hay material para 3, "
    "devuelve las que haya.\n"
    'Devuelve JSON {"historias": [{"gancho": "...", "ancla": "...", "fuente": "P3", '
    '"tramo": "...", "quien": "...", "canciones": ["..."]}]}'
)


def _pasajes(db, consultas: list[str]) -> list[dict]:
    from app.services.corpus_for_queries import material_para_consultas

    return material_para_consultas(db, consultas, k=6, max_pasajes=30)


VENTANA_ROBE = 700


def pasajes_de_robe(db, titulo: str, *, max_por_fuente: int = 3, maximo: int = 12
                    ) -> list[dict]:
    """Lo que Robe (o su entorno) dijo nombrando el disco, buscado por TEXTO.

    La búsqueda por parecido no lo encontraba: el 18-11-2026, para «Se nos lleva el
    aire», no salió la entrevista de RockFM donde Robe cuenta que para la gira «hicimos
    dos canciones». Una entrevista larga habla de muchas cosas y su trozo no se parece
    a ninguna consulta; que nombre el disco, sí se puede buscar."""
    from sqlalchemy import text

    if not titulo or db is None:
        return []
    # «Destrozares, canciones para el final de los tiempos» casi nunca se dice entero.
    corto = titulo.split(",")[0].strip()
    titulo = corto if len(corto) >= 6 else titulo
    filas = db.execute(text(
        "select id, kind, author, title, url, content_clean from interpretation_sources "
        "where kind = any(:kinds) and content_clean ilike :t limit 40"),
        {"kinds": list(PROPIOS), "t": f"%{titulo}%"}).all()
    out = []
    for sid, kind, autor, tit, url, contenido in filas:
        low, n = (contenido or "").lower(), 0
        ultimo_fin = -1
        for m in re.finditer(re.escape(titulo.lower()), low):
            ini = max(0, m.start() - VENTANA_ROBE)
            if ini < ultimo_fin:
                continue  # solapa con la ventana anterior
            fin = m.end() + VENTANA_ROBE
            out.append({"fragmento": contenido[ini:fin], "kind": kind, "author": autor,
                        "title": tit, "url": url, "source_id": sid})
            ultimo_fin, n = fin, n + 1
            if n >= max_por_fuente:
                break
    return out[:maximo]


def corroborado_en_otra_fuente(db, tramo: str, *, autor: str | None) -> str | None:
    """Título de una fuente del corpus, de OTRO autor, que DICE lo mismo; o None.

    Primero localiza (los nombres y cifras del tramo, juntos) y después juzga si ese
    trozo lo afirma (`classify_with_evidence`). Medido el 18-11-2026: contando solo
    nombres juntos, «la formación lleva doce años junta» se dio por corroborado con una
    entrevista de Radio 3 que nombra a la banda y no dice nada de doce años."""
    from sqlalchemy import text

    from app.services.corpus_for_queries import claves_de, patron_palabra, sql_contiene, tramos_con
    from app.services.web_verify import classify_with_evidence

    claves = claves_de(tramo)
    patrones = [x for x in (patron_palabra(c) for c in claves) if x]
    if db is None or len(claves) < 2 or len(patrones) < 2:
        return None
    cond = " and ".join(sql_contiene(i) for i in range(len(patrones)))
    params = {f"c{i}": p for i, p in enumerate(patrones)}
    params["autor"] = autor or ""
    filas = db.execute(text(
        "select title, content_clean from interpretation_sources where kind <> "
        f"'youtube_comment' and coalesce(author, title) <> :autor and {cond} limit 8"),
        params).all()
    for titulo, contenido in filas:
        trozos = tramos_con(contenido or "", tramo)
        if trozos and classify_with_evidence(tramo, trozos) == "supported":
            return titulo
    return None


def inventario(db, album, *, hechos_duros: str, usar_web: bool = True,
               web: list[dict] | None = None) -> list[Historia]:
    """Las historias afirmables (y las que no, con su motivo) de un disco."""
    from sqlalchemy import select

    from app.db.models import Song

    canciones = [t for (t,) in db.execute(
        select(Song.title).where(Song.album_id == album.id)
        .order_by(Song.track_number.nulls_last())).all()]
    # Lo que Robe dijo de una canción del disco también es del disco («El poder del
    # arte», «podría haber hecho una cosa más»); solo títulos largos, que no casan solos.
    de_canciones = [x for c in canciones if len(c) >= 10
                    for x in pasajes_de_robe(db, c, max_por_fuente=1, maximo=2)][:8]
    pasajes = pasajes_de_robe(db, album.title) + de_canciones + _pasajes(
        db, consultas_del_disco(album.title, canciones))
    grabacion = historia_de_grabacion(hechos_duros)
    out = _inventario_obra(db, _SYS_EDITOR, f"DISCO: «{album.title}»", pasajes + (web or []),
                           hechos_duros, usar_web=usar_web)
    if grabacion and not any(h.ancla == "grabacion" and h.afirmable for h in out):
        # Es lo primero que pide el juez a un aniversario, y el editor a veces no la
        # elegía teniendo los datos (#425, 19-11-2026: rechazada por eso con 38).
        out.append(grabacion)
    return out


def _inventario_obra(db, sistema: str, cabecera: str, pasajes: list[dict], hechos_duros: str,
                     *, usar_web: bool) -> list[Historia]:
    """El editor elige historias entre los pasajes y cada una se valida (tramo literal,
    quién habla, corroboración)."""
    from app.services.news_research import _json

    bloques, por_id = [], {}
    for i, p in enumerate(pasajes, 1):
        pid = f"P{i}"
        por_id[pid] = p
        bloques.append(f"[{pid} · {p.get('kind')} · {p.get('author') or '?'} · "
                       f"{(p.get('title') or '')[:80]}]\n{(p.get('fragmento') or '')[:1500]}")
    data = _json(sistema,
                 f"{cabecera}\n\nDATOS DUROS:\n{hechos_duros}\n\nPASAJES:\n\n"
                 + "\n\n----\n\n".join(bloques),
                 max_tokens=2500, temperature=0.2)
    out: list[Historia] = []
    for h in (data or {}).get("historias") or []:
        historia = _validar(db, h, por_id, hechos_duros, usar_web=usar_web)
        if historia:
            out.append(historia)
    return out[:MAX_HISTORIAS]


# --------------------------------------------------------------------------- #
# Material de la web (David, 04-12-2026: «el material se busca online»)
# --------------------------------------------------------------------------- #
# La web entra como un pasaje más, de un TERCERO: solo es historia si se corrobora en
# el corpus (otro autor) o en otra página (`_misma_evidencia`). Nunca se nombra.
WEB_VENTANA = 700
WEB_TROZOS_POR_PAGINA = 2


def consultas_web_del_disco(titulo: str, artista: str) -> list[str]:
    return [f"{artista} {titulo} grabación del disco",
            f"{artista} {titulo} historia del disco anécdotas",
            f"{artista} {titulo} disco entrevista Robe"]


def consultas_web_de_cancion(titulo: str, artista: str) -> list[str]:
    return [f"{artista} «{titulo}» canción historia",
            f"{artista} «{titulo}» significado de la canción",
            f"{artista} «{titulo}» grabación guitarra directo"]


def trozos_web(pasajes: list[dict], titulo: str) -> list[dict]:
    """Los trozos de la web que NOMBRAN la obra. Una página entera no cabe en el editor
    (cada pasaje se corta a 1.500 caracteres) y lo que no la nombra no habla de ella."""
    clave = _plano(titulo.split(",")[0])
    out = []
    for p in pasajes:
        texto = p.get("fragmento") or ""
        plano = _plano(texto)
        if not clave or clave not in plano:
            continue
        if len(texto) <= 1500:
            out.append(p)
            continue
        low, ultimo_fin, n = texto.lower(), -1, 0
        for m in re.finditer(re.escape(titulo.split(",")[0].strip().lower()), low):
            ini = max(0, m.start() - WEB_VENTANA)
            if ini < ultimo_fin:
                continue
            fin = m.end() + WEB_VENTANA
            out.append({**p, "fragmento": texto[ini:fin]})
            ultimo_fin, n = fin, n + 1
            if n >= WEB_TROZOS_POR_PAGINA:
                break
    return out


def material_web(consultas: list[str], titulo: str) -> list[dict]:
    """Pasajes de la web para la obra, o [] si la búsqueda falla (sin red no hay web,
    pero sí post con lo de casa)."""
    try:
        from app.services.draft_generator import _material_web
        return trozos_web(_material_web(consultas), titulo)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[historias] la búsqueda web falló: %s", exc)
        return []


def _misma_evidencia(res: dict, p: dict) -> bool:
    """¿La web «corrobora» con el mismo texto que lo afirmaba? Eso no es corroborar."""
    ev = _plano(res.get("evidence") or "")[:80]
    return bool(ev) and ev in _plano(p.get("fragmento") or "")


_CIFRA = re.compile(r"\bn[uú]mero (?:uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|"
                    r"\d+)\b|\bn\.º ?\d+|\b\d{2,}\b", re.I)


def cifras_repetidas(texto: str, resto: str, album) -> list[str]:
    """Cifras de la entradilla que ya da alguna sección (sin contar el día y el año de
    salida, que la entradilla tiene que dar)."""
    salida = getattr(album, "release_date", None)
    propias = {str(salida.day), str(salida.year)} if salida else set()
    propias |= set(getattr(album, "fechas_propias", ()) or ())
    rep = _cifras(texto) & _cifras(resto)
    return [f"repite «{x}», que ya va en una sección" for x in sorted(rep - propias)]


def _fechas_de(d) -> tuple[str, ...]:
    return (str(d.day), str(d.year)) if d else ()


_NUM_PALABRA_CIFRA = {"uno": "1", "dos": "2", "tres": "3", "cuatro": "4", "cinco": "5",
                      "seis": "6", "siete": "7", "ocho": "8", "nueve": "9", "diez": "10"}


def _cifras(texto: str) -> set[str]:
    """Las cifras de un texto, con «número uno», «n.º 1» y «número 1» como la misma."""
    out = set()
    for m in _CIFRA.finditer(texto or ""):
        x = m.group(0).lower()
        n = re.match(r"(?:n[uú]mero|n\.º) ?(\w+)", x)
        out.add("n.º " + _NUM_PALABRA_CIFRA.get(n.group(1), n.group(1)) if n else x)
    return out


def cifras_ajenas(texto: str, contexto: str, pieza) -> list[str]:
    """Cifras de una sección que no son de SU historia (ni fechas propias de la pieza).
    En la efeméride, «murió el 10 de diciembre de 2025, a los 63 años» acababa en tres
    secciones (19-11-2026): cada una solo cuenta lo suyo."""
    suyas = _cifras(contexto)
    # Solo el día y el año de salida de un disco: las demás fechas propias de la pieza
    # (la muerte en la efeméride) son de la entradilla, no de cada sección.
    propias = set(_fechas_de(getattr(pieza, "release_date", None)))
    ajenas = _cifras(texto) - suyas - propias
    return [f"«{x}» no es de esta historia: quítalo" for x in sorted(ajenas)]


def gancho_fiel(h: Historia) -> Historia:
    """El gancho es una paráfrasis del editor y la sección se comprueba contra el tramo:
    si el gancho dice más que el tramo, el redactor acaba matizando («pero no explicó
    que…», asesor 19-11-2026). Si el tramo no lo sostiene, el gancho pasa a ser el tramo."""
    if not h.afirmable:
        return h
    try:
        from app.services.web_verify import classify_with_evidence
        ok = classify_with_evidence(h.gancho, [h.tramo]) == "supported"
    except Exception:  # noqa: BLE001 — sin juez, el gancho prudente
        ok = False
    if not ok:
        h.gancho = f"Cuenta lo que dice este tramo, sin añadir nada: «{h.tramo[:220]}»"
    return h


_PRIORIDAD_ANCLA = {"declaracion": 0, "grabacion": 1, "testimonio": 2, "portada_titulo": 3,
                    "video": 4, "directo": 5, "listas": 6, "contexto": 7, "dato": 8}
RONDAS = 3
VERSION_INVENTARIO = 3   # 3: biografía autorizada, datos duros y reintento web (11-12-2026)


def _dir_inventario():
    import os
    import tempfile
    from pathlib import Path
    return Path(os.environ.get("HISTORIAS_DIR") or Path(tempfile.gettempdir()) / "historias")


def _artista_de_album(db, album) -> str:
    from app.db.models import Artist
    art = db.get(Artist, album.artist_id) if getattr(album, "artist_id", None) else None
    return art.name if art else ""


def inventario_congelado(db, album, *, hechos_duros: str, rondas: int = RONDAS,
                         refrescar: bool = False, usar_web: bool = True) -> list[Historia]:
    """El inventario del disco, UNO y estable: la unión de varias pasadas del editor,
    validada y guardada. Sortear inventario y redacción a la vez impedía ver si el
    redactor mejoraba (asesor, 19-11-2026). Se rehace con `refrescar` o si cambian los
    datos duros."""
    consultas = (consultas_web_del_disco(album.title, _artista_de_album(db, album))
                 if usar_web else [])
    return _congelar(str(getattr(album, "slug", album.id)), hechos_duros, rondas, refrescar,
                     lambda web: inventario(db, album, hechos_duros=hechos_duros, web=web),
                     consultas, album.title)


def _congelar(clave: str, hechos_duros: str, rondas: int, refrescar: bool, construir,
              consultas_web: list[str], titulo: str) -> list[Historia]:
    import hashlib
    import json

    ruta = _dir_inventario() / f"{clave}.json"
    firma = hashlib.sha1((hechos_duros or "").encode()).hexdigest()[:12]
    if ruta.exists() and not refrescar:
        try:
            guardado = json.loads(ruta.read_text())
            if guardado.get("version") == VERSION_INVENTARIO and guardado.get("firma") == firma:
                return [Historia(**d) for d in guardado["historias"]]
        except Exception:  # noqa: BLE001 — caché rota: se rehace
            pass
    # La web se busca UNA vez y la comparten las pasadas: cada búsqueda cuesta.
    web = material_web(consultas_web, titulo) if consultas_web else []
    union: list[Historia] = []
    for _ in range(max(1, rondas)):
        for h in construir(web):
            t = _plano(h.tramo)
            if any(t in _plano(x.tramo) or _plano(x.tramo) in t for x in union):
                continue
            # Dos citas de la MISMA fuente con el mismo ancla son la misma historia: la
            # gira en dos partes de «Bienvenidos al temporal» salía en dos secciones.
            if h.quien != "hechos" and any(x.fuente == h.fuente and x.ancla == h.ancla
                                           for x in union):
                continue
            # Un dato duro sin cifra ni nombre propio no es una historia («los temas ya
            # existían; el disco aporta versiones distintas»): repetirlo era relleno.
            if h.quien == "hechos" and not re.search(r"\d|\s[A-ZÁÉÍÓÚÑ«]", h.tramo[1:]):
                continue
            union.append(h)
    buenas = sorted((gancho_fiel(h) for h in union if h.afirmable),
                    key=lambda h: _PRIORIDAD_ANCLA.get(h.ancla, 9))
    # Una historia por ancla de dato duro (listas, grabación): repetirlas es repetir datos.
    vistas, elegidas = set(), []
    for h in buenas:
        k = h.ancla if h.quien == "hechos" else id(h)
        if k in vistas:
            continue
        vistas.add(k)
        elegidas.append(h)
    elegidas = elegidas[:MAX_HISTORIAS]
    fuera = [h for h in union if not h.afirmable]
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(json.dumps({"version": VERSION_INVENTARIO, "firma": firma,
                                    "historias": [asdict(h) for h in elegidas + fuera]},
                                   ensure_ascii=False, indent=1))
    except OSError as exc:
        logger.warning("[historias] no se pudo guardar el inventario: %s", exc)
    return elegidas + fuera


def historia_de_grabacion(hechos_duros: str) -> Historia | None:
    """La historia de cómo y dónde se grabó, si los datos duros la traen."""
    lineas = [x.strip() for x in (hechos_duros or "").splitlines()
              if re.match(r"\s*Grabaci[oó]n", x)]
    if not lineas:
        return None
    tramo = max(lineas, key=len)
    return Historia("Cómo y dónde se grabó el disco, y con quién", "grabacion",
                    "hechos duros", tramo[:300], "hechos", True, contexto=hechos_duros)


# La biografía autorizada se afirma como lo propio (`corpus_for_queries.OBRAS_AUTORIZADAS`).
# La biografía autorizada se afirma como lo propio (`corpus_for_queries.OBRAS_AUTORIZADAS`).
def es_obra_autorizada(p: dict) -> bool:
    from app.services.corpus_for_queries import es_obra_autorizada as _autorizada

    return _autorizada(p.get("kind"), p.get("title"))


def _clasificar_en_la_web(tramo: str) -> dict:
    """`classify_fact` ya reintenta cuando la búsqueda FALLA (40101 de DataForSEO)."""
    from app.services.web_verify import classify_fact

    return classify_fact(tramo) or {}


def _validar(db, h: dict, por_id: dict, hechos_duros: str, *, usar_web: bool
             ) -> Historia | None:
    ancla = (h.get("ancla") or "").strip()
    tramo = (h.get("tramo") or "").strip()
    fuente_id = (h.get("fuente") or "").split("·")[0].strip()
    if ancla not in ANCLAS or not tramo:
        return None
    if fuente_id.lower().startswith("hechos") or fuente_id.lower().startswith("datos"):
        if not tramo_literal(tramo, hechos_duros):
            return None
        return Historia(h.get("gancho", ""), ancla, "hechos duros", tramo, "hechos", True,
                        list(h.get("canciones") or []), contexto=hechos_duros)
    p = por_id.get(fuente_id)
    if not p or not tramo_literal(tramo, p.get("fragmento") or ""):
        logger.info("[historias] fuera: el tramo no está literal en %s", fuente_id)
        return None
    fuente = f"{fuente_id} · {(p.get('title') or '')[:70]}"
    quien = (h.get("quien") or "tercero").strip()
    kind = p.get("kind")
    historia = Historia(h.get("gancho", ""), ancla, fuente, tramo, quien, False,
                        list(h.get("canciones") or []),
                        contexto=_rotulo(p) + "\n" + (p.get("fragmento") or "")[:2500])
    if kind in PROPIOS:
        if kind == "robe_interview" and _ETIQUETA_ROBE.match(tramo):
            # Entrevista escrita: «Robe: …» es la etiqueta de quien responde. Medido el
            # 18-11-2026: el juez de quién habla lo leía como «nombra al sujeto».
            historia.tramo = _ETIQUETA_ROBE.sub("", tramo, count=1)
        elif kind == "robe_interview":
            from app.services.instagram.clip_picker import habla_el_protagonista
            es_robe, motivo = habla_el_protagonista(tramo)
            if not es_robe:
                historia.quien, historia.motivo = "tercero", motivo
                return historia
        historia.quien = "robe" if kind == "robe_interview" else "entorno"
        historia.afirmable = True
        historia.citable = kind == "robe_interview" and not es_transcrita(p)
        return historia
    if es_obra_autorizada(p):
        historia.afirmable = True
        historia.motivo = "biografía autorizada (fondo: no se nombra ni se cita)"
        return historia
    # Un tercero: solo se afirma si se corrobora por otra vía. Primero, dos fuentes del
    # corpus de autores distintos (criterio de David, 18-11-2026); después, los datos
    # duros (MusicBrainz, la BD: «Standby» se grabó en La Casa de Iñaki lo dicen los dos)
    # y por último la web.
    otra = corroborado_en_otra_fuente(db, tramo, autor=p.get("author") or p.get("title"))
    if otra:
        historia.afirmable = True
        historia.motivo = f"lo dice también: {otra[:70]}"
        return historia
    if hechos_duros and _lo_dicen_los_hechos(tramo, hechos_duros):
        historia.afirmable = True
        historia.motivo = "lo confirman los datos duros"
        return historia
    if usar_web:
        res = _clasificar_en_la_web(tramo)
        if res.get("verdict") == "supported" and not _misma_evidencia(res, p):
            historia.afirmable = True
            historia.motivo = "corroborado en la web"
        else:
            historia.motivo = ("sin comprobar: la búsqueda falló" if res.get("sin_red")
                               else "un tercero, sin corroborar")
    else:
        historia.motivo = "un tercero, sin corroborar"
    return historia


def _lo_dicen_los_hechos(tramo: str, hechos_duros: str) -> bool:
    """¿Los datos duros AFIRMAN el tramo? Solo se pregunta si comparten al menos dos
    nombres o cifras: sin eso no pueden decir lo mismo y la llamada sobra."""
    from app.services.corpus_for_queries import claves_de
    from app.services.web_verify import classify_with_evidence

    claves = claves_de(tramo)
    bajo = hechos_duros.lower()
    if sum(1 for c in claves if c.lower() in bajo) < 2:
        return False
    # Las líneas que traen alguna clave, con la cabecera (de qué canción o disco son):
    # los datos de la grabación van al final y un recorte por longitud los dejaba fuera.
    lineas = hechos_duros.splitlines()
    utiles = [ln for ln in lineas[1:] if any(c.lower() in ln.lower() for c in claves)]
    evidencia = "\n".join(lineas[:1] + utiles)
    try:
        return classify_with_evidence(tramo, evidencia) == "supported"
    except Exception as exc:  # noqa: BLE001 — sin juez, no se corrobora
        logger.warning("[historias] corroborar con los hechos: %s", exc)
        return False


def medio_de(p: dict) -> str:
    """El medio de una entrevista escrita, del título del corpus: «Entrevista a Robe
    (Diario de Noticias de Navarra, 2016)» → «Diario de Noticias de Navarra»."""
    m = re.search(r"\(([^()]+?)(?:,\s*\d{4})?\)\s*$", (p.get("title") or "").strip())
    return m.group(1).strip() if m else ""


def _rotulo(p: dict) -> str:
    """Cómo se presenta el pasaje al redactor. SIN el título de la fuente: con él delante
    escribía «en la entrevista transcrita», el nombre del programa o el de quien
    entrevistaba (asesor, 19-11-2026). Solo una entrevista escrita lleva su medio."""
    kind = p.get("kind")
    if kind == "robe_interview":
        if es_transcrita(p):
            return ("[LO QUE CONTÓ ROBE] (cuéntalo en tu voz y SIN comillas; no nombres el "
                    "programa, el medio ni a quien pregunta)")
        medio = medio_de(p)
        return ("[LO QUE DIJO ROBE] (se puede citar entre comillas"
                + (f"; si lo atribuyes, el medio es {medio}" if medio else "") + ")")
    if kind == "entorno_interview":
        return "[TESTIMONIO DEL ENTORNO] (se afirma en nuestra voz; no se cita ni se nombra)"
    return "[DATO CORROBORADO] (se afirma en nuestra voz; nunca se nombra de dónde sale)"


# --------------------------------------------------------------------------- #
# El redactor: una entradilla y una sección por historia
# --------------------------------------------------------------------------- #
MIN_HISTORIAS = 3

_REGLAS_VOZ = (
    "VOZ: un fan que se lo sabe todo y lo cuenta bien: el dato exacto junto a lo curioso, "
    "y por qué importa. Nombra a Robe como «Robe». Comillas «». Nada de loas vacías "
    "(«icónico», «legado imborrable», «la esencia»). NUNCA hables del proceso («el "
    "material», «las fuentes», «no consta», «no se especifica»): lo que no sabes, no lo "
    "menciones. NO nombres medios, blogs, críticos ni analistas: solo Robe se cita, con "
    "su medio, y solo si su bloque dice que se puede citar. Sin vivencias inventadas "
    "(no digas que estuviste ni que lo escuchaste). No escribas «hoy» ni «este mes». "
    "Nada de enumerar el tracklist."
)


def _letras(db, titulos: list[str], album_id: int) -> str:
    from sqlalchemy import select

    from app.db.models import Song

    if not titulos or album_id is None:
        return ""
    bloques = []
    for t, letra in db.execute(select(Song.title, Song.lyrics_clean)
                               .where(Song.album_id == album_id)).all():
        if any(_plano(t) == _plano(x) for x in titulos) and (letra or "").strip():
            bloques.append(f"[LETRA · «{t}»] (verso citable LITERAL, nombrando la canción)\n"
                           + letra.strip()[:1400])
    return "\n\n".join(bloques)


def trayectoria(db, album) -> str:
    """El disco de estudio de antes y el de después en la obra de Robe (sus dos etapas)
    y su muerte: lo que el cierre puede afirmar. Sale de la BD, nunca de memoria."""
    from app.services import robe_facts

    estudio = [x for x in robe_facts.discography(db) if x.kind == "studio" and x.year]
    titulos = [_plano(x.title) for x in estudio]
    if _plano(album.title) not in titulos:
        return robe_facts.DEATH_SENTENCE + "."
    i = titulos.index(_plano(album.title))
    etapa = lambda x: "Robe" if x.artist_slug == "robe" else "Extremoduro"  # noqa: E731
    este, lineas = f"«{album.title}»", []
    if i > 0:
        a = estudio[i - 1]
        lineas.append(f"El disco de estudio de Robe ANTERIOR a {este} fue «{a.title}» "
                      f"({a.year}, {etapa(a)}).")
    if i + 1 < len(estudio):
        d = estudio[i + 1]
        lineas.append(f"El disco de estudio de Robe SIGUIENTE a {este} fue «{d.title}» "
                      f"({d.year}, {etapa(d)}).")
    else:
        lineas.append(f"{este} es el ÚLTIMO disco de estudio de Robe.")
    lineas.append(robe_facts.DEATH_SENTENCE + ".")
    return "\n".join(lineas)


_CITA = re.compile(r"«([^«»]{20,})»")
_TITULO = re.compile(r"«([^«»]+)»")
_QUIEN_LO_DICE = re.compile(
    r"\b(?:Robe|dij[oe]|dec[ií]a|cont[oó]|contaba|explic[oó]|explicaba|añadi[oó]|respondi[oó]"
    r"|record[oó]|asegur[oó]|reconoci[oó]|resumi[oó]|canta|cantaba|verso|estribillo)\b", re.I)


def cierre_falso(texto: str, titulo: str, es_ultimo: bool) -> bool:
    """¿El cierre llama «último» a otro disco, o a este sin serlo? El 19-11-2026
    escribió «"Mayéutica" (2021) fue el último disco de estudio de Robe» a partir de
    «el anterior fue Mayéutica» + «este es el último»."""
    sin_enlaces = re.sub(r"\]\([^)]*\)", "]", texto or "")
    # Por cláusulas: «Llegó después de «Mayéutica» y es el último…» es correcto.
    for frase in re.split(r"(?<=[.!?])\s+|\n+|[,;:]\s*|\s+[ye]\s+", sin_enlaces):
        if not re.search(r"\b[uú]ltim[oa]\b", frase, re.I):
            continue
        otros = [t for t in _TITULO.findall(frase)
                 if _plano(t.strip("[]")) != _plano(titulo)]
        if otros or not es_ultimo:
            return True
    return False


def _es_nombre_propio(c: str) -> bool:
    """«Primeras Flores Amarillas»: todas las palabras con chicha en mayúscula y sin
    puntuación de frase. Una cita es una frase; un nombre, no."""
    palabras = [w for w in re.findall(r"[\wáéíóúñü]+", c, re.I) if len(w) > 3]
    return (bool(palabras) and len(c) <= 60 and not re.search(r"[.,;:?!]", c)
            and all(w[0].isupper() for w in palabras))


def citas_que_fallan(texto: str, fuente: str, titulos: list[str], *,
                     no_citable: str = "", versos: str = "") -> list[str]:
    """Lo que la sección pone entre comillas sin estar LITERAL en su fuente, y los
    párrafos con las comillas descuadradas. Medido el 19-11-2026: el verificador recortó
    el arranque de una cita de Robe y su final («…que yo tenía guardadas de antes.»)
    quedó como si lo dijera el narrador."""
    fallos = []
    # El subtítulo también es título: «canciones para el final de los tiempos».
    tit = {_plano(t) for t in titulos} | {_plano(x) for t in titulos for x in t.split(",")}
    for m in _CITA.finditer(texto or ""):
        c = m.group(1)
        if _plano(c) in tit:
            continue
        inicio = (texto or "").rfind("\n", 0, m.start()) + 1
        if _es_nombre_propio(c):
            continue   # «Primeras Flores Amarillas» es el nombre de un festival, no una cita
        if versos and _plano_cita(c) in _plano(versos):
            # Un verso LITERAL de la canción de la que va el post: está claro de quién es
            # (04-12-2026: la lectura de la letra caía entera por no decir «canta»).
            continue
        if not _QUIEN_LO_DICE.search(texto[inicio:m.start()]):
            fallos.append(f"«{c[:60]}» va sin decir antes quién lo dice")
            continue
        if no_citable and _plano(c) in _plano(no_citable):
            fallos.append(f"«{c[:60]}» no se puede entrecomillar (entrevista hablada "
                          "transcrita o palabras de un tercero): cuenta lo que dijo SIN "
                          "comillas")
        elif _plano_cita(c) not in _plano(fuente):
            fallos.append(f"la cita «{c[:80]}» no está literal en el pasaje")
    for parrafo in (texto or "").split("\n"):
        if parrafo.count("«") != parrafo.count("»"):
            fallos.append(f"comillas descuadradas en: {parrafo[:90]}")
    return fallos


_SYS_FIEL = (
    "Comparas una SECCIÓN de un post con el PASAJE en el que se apoya. Señala SOLO lo que "
    "la sección atribuye a alguien (lo que dijo, pensaba o hizo) o da como hecho y que el "
    "pasaje NO dice, o dice al revés. Una explicación o una opinión del autor del post no "
    "es un fallo; cambiar el sentido de lo que alguien dijo, sí. "
    'Devuelve JSON {"fallos": [{"frase": "<la frase de la SECCIÓN que falla, copiada '
    'LITERAL>", "motivo": "…"}]} (lista vacía si es fiel).'
)


def fidelidad(texto: str, fuente: str) -> list[tuple[str, str]] | None:
    """Lo que la sección dice y el pasaje no, como (frase literal, motivo). None si no se
    pudo comprobar: sin revisor no se da por buena."""
    from app.services.news_research import _json

    try:
        data = _json(_SYS_FIEL, f'PASAJE:\n"""{fuente[:6000]}"""\n\nSECCIÓN:\n"""{texto}"""',
                     max_tokens=500, temperature=0)
    except Exception as exc:  # noqa: BLE001
        logger.info("[historias] no se pudo comprobar la fidelidad: %s", exc)
        return None
    if not isinstance(data, dict) or "fallos" not in data:
        return None
    pares: list[tuple[str, str]] = []
    for x in data.get("fallos") or []:
        if isinstance(x, dict):
            pares.append((str(x.get("frase") or "").strip(), str(x.get("motivo") or "").strip()))
        else:
            pares.append(("", str(x)))
    return pares


def _motivo_fiel(frase: str, motivo: str) -> str:
    return f"{motivo} («{frase}»)" if frase else motivo


def fallos_de_fidelidad(texto: str, fuente: str) -> list[str]:
    pares = fidelidad(texto, fuente)
    if pares is None:
        return ["no se pudo comprobar la fidelidad"]
    return [_motivo_fiel(f, m) for f, m in pares]


_CORTE_FRASE = re.compile(r"(?<=[.!?…])\s+|(?<=[.!?…][»”\"])\s+")


def _norm_frase(texto: str) -> str:
    return re.sub(r"\s+", " ", texto).strip().strip("«»\"“”'").strip().lower()


def quitar_frases(texto: str, frases: list[str]) -> str | None:
    """El texto sin las frases que la revisión de fidelidad señaló, o None si no se puede
    hacer limpio: alguna no se encuentra literal o se iría más de la mitad del texto.

    Es el último recurso de `_seccion`. Medido el 08-12-2026 con la #618: el revisor tumbó
    el cuerpo entero de la noticia tres veces de tres por una frase de contexto sobre Robe
    («falleció a los 63 años», «la banda que lideraba»), y con él se perdían la fecha, el
    lugar y la hora comprobados. Mejor una frase menos que una noticia menos."""
    objetivos = [_norm_frase(f) for f in frases]
    if not objetivos or not all(objetivos):
        return None
    encontrados: set[str] = set()
    total = quitadas = 0
    parrafos: list[str] = []
    for parrafo in texto.split("\n\n"):
        if parrafo.lstrip().startswith("#"):
            parrafos.append(parrafo)
            continue
        quedan = []
        for frase in _CORTE_FRASE.split(parrafo.strip()):
            if not frase.strip():
                continue
            total += 1
            n = _norm_frase(frase)
            casan = [o for o in objetivos if o in n or (len(n) > 20 and n in o)]
            if casan:
                encontrados.update(casan)
                quitadas += 1
                continue
            quedan.append(frase.strip())
        if quedan:
            parrafos.append(" ".join(quedan))
    if encontrados != set(objetivos) or not total or quitadas * 2 > total:
        return None
    return "\n\n".join(parrafos).strip() or None


_PROCESO = re.compile(
    r"\bd?el material\b|\bseg[uú]n (?:el|la|los|las) (?:art[ií]culo|informaci[oó]n|noticia|"
    r"datos|fuentes?)\b|\b(?:la informaci[oó]n|el art[ií]culo|la noticia) (?:fecha|señala|"
    r"indica|dice|recoge|apunta|sit[uú]a|cuenta|a[ñn]ade|menciona)\b"
    r"|\bla (?:conversaci[oó]n|entrevista|fuente) no (?:identifica|permite|"
    r"recoge|dice|precisa|aclara)|\bno permite (?:asegurar|afirmar|saber)|\bqueda limitad[ao] a "
    r"lo que|\bentrevista transcrita\b|\bla (?:entrevista|transcripci[oó]n) (?:recoge|permite|"
    r"menciona|cita|incluye)\b"
    # Lo que alguien NO dijo: eco de la revisión de fidelidad («pero no explicó que el
    # aire se lleve las cosas», 19-11-2026). Lo que no sabes, no lo menciones.
    r"|\bno (?:explic[oó]|afirm[oó]|precis[oó]|aclar[oó]|dijo|detall[oó]|concret[oó]|"
    r"especific[oó]) (?:que|qu[eé]|cu[aá]l|cu[aá]les|por qu[eé]|c[oó]mo)"
    r"|\bno (?:viene|va|aparece) acompañad[oa]|\bno present[oó] (?:el|la|los|las) ",
    re.I)


def fallos_de_letra(db, texto: str) -> list[str]:
    """La guarda de versos sobre la sección: una cita de Robe que parece un verso
    (porque la canción va al lado y quién habla va detrás) se reescribe AQUÍ, antes de
    que la pare el gate entero (19-11-2026, dos de cuatro borradores)."""
    if db is None:
        return []
    from app.services.lyric_guard import check_lyrics

    rep = check_lyrics(db, texto)
    return [f"«{v.quote[:60]}» se lee como verso de «{v.attributed_song}» y no lo es: si es "
            "una declaración, di ANTES quién la dice y dónde; si es un verso, cópialo literal"
            for v in rep.blocking + rep.to_review]


def limpiar_seccion(db, texto: str) -> tuple[str, list[str]]:
    """Las mismas limpiezas que el cuerpo sufre DESPUÉS (post-proceso del borrador), aquí,
    antes de comprobar: así lo que se comprueba es lo que se publica. Devuelve el texto y
    las frases que habrían quitado (con ellas, la sección se reescribe entera; quitarlas a
    secas dejaba frases cojas como «También vinculó esa imagen…»)."""
    from app.services import source_guard
    from app.services.text_sanitizer import strip_ai_tells

    t = strip_ai_tells(texto) or texto
    quitadas: list[str] = []
    t, q = source_guard.limpiar(t, source_guard.nombres_de_fuentes(db) if db is not None
                                else None)
    quitadas += q
    t, q = source_guard.quitar_confesiones(t)
    quitadas += q
    if db is not None:
        from app.services.fact_check import corregir_anios_de_disco
        t, _ = corregir_anios_de_disco(db, t)
    return t.strip(), quitadas


def _seccion(client, prompt: str, fuente: str, titulos: list[str], *, max_tokens: int,
             intentos: int = 2, db=None, no_citable: str = "",
             extra_check=None, versos: str = "") -> tuple[str, list[str]]:
    """Escribe, verifica, limpia y revisa (citas literales, proceso, versos y fidelidad);
    con los fallos delante se reescribe una vez, pidiendo QUITAR lo que falla. Si no queda
    limpia, no entra: mejor una sección menos."""
    from scripts.seo.generate_deep import _chat, _verify_section

    fallos: list[str] = []
    infiel: tuple[str, list[tuple[str, str]], dict] | None = None
    for _ in range(intentos):
        infiel = None
        extra = ("\nLA VERSIÓN ANTERIOR TENÍA ESTOS FALLOS. Escríbela de nuevo QUITANDO esas "
                 "afirmaciones o frases (no las corrijas, no las matices y no digas lo que no "
                 "se dijo):\n- " + "\n- ".join(fallos)) if fallos else ""
        try:
            data = _chat(client, prompt + extra, max_tokens=max_tokens, temp=0.6)
        except Exception as exc:  # noqa: BLE001 — un 500 de OpenAI es un intento fallido
            logger.warning("[historias] el modelo falló (%s): se reintenta", exc)
            fallos = ["fallo técnico del modelo"]
            continue
        sec = (data.get("body_md") or "").strip()
        if not sec:
            fallos = ["vacía"]
            continue
        try:
            sec = _verify_section(client, sec, fuente).strip()
        except Exception as exc:  # noqa: BLE001
            logger.warning("[historias] el verificador falló (%s): se reintenta", exc)
            fallos = ["fallo técnico del verificador"]
            continue
        if not sec:
            fallos = ["el verificador no dejó nada"]
            continue
        sec, quitadas = limpiar_seccion(db, sec)
        fallos = ([f"nombra una fuente o habla del proceso: «{q}»" for q in quitadas]
                  + citas_que_fallan(sec, fuente, titulos, no_citable=no_citable,
                                     versos=versos)
                  + [f"habla del proceso: «{m.group(0)}»" for m in _PROCESO.finditer(sec)]
                  + fallos_de_letra(db, sec)
                  + (extra_check(sec) if extra_check else []))
        if fallos:
            continue
        pares = fidelidad(sec, fuente)
        if pares is None:
            fallos = ["no se pudo comprobar la fidelidad"]
            continue
        if not pares:
            return sec, [str(d) for d in (data.get("datos") or [])][:8]
        fallos = [f"no lo dice el pasaje: {_motivo_fiel(f, m)}" for f, m in pares]
        infiel = (sec, pares, data)
    if infiel is not None:
        # Solo falla la fidelidad, y en frases concretas: se quitan y se vuelve a comprobar
        # lo que queda. Quitar no añade nada, así que las demás guardas siguen valiendo.
        sec, pares, data = infiel
        recortada = quitar_frases(sec, [f for f, _ in pares])
        if recortada and fidelidad(recortada, fuente) == []:
            logger.info("[historias] sección sin %d frase(s) infiel(es): %s", len(pares),
                        " || ".join(_motivo_fiel(f, m) for f, m in pares)[:1500])
            return recortada, [str(d) for d in (data.get("datos") or [])][:8]
    logger.info("[historias] sección fuera: %s", " || ".join(fallos)[:1500])
    return "", []


@dataclass
class Pieza:
    """Lo que cambia entre un post de disco y otro post por historias (la efeméride del
    primer aniversario, 19-11-2026). El resto del redactor —secciones, comprobaciones,
    limpieza— es el mismo."""
    objeto: str                 # «el disco «X» de Robe»
    titulo: str                 # para la lista de títulos y el cierre
    entradilla_pide: str        # qué da la entradilla además del gancho
    aviso_seccion: str          # lo que las secciones no repiten
    cierre_pide: str
    cierre_datos: str           # lo único que el cierre puede afirmar
    album_id: int | None = None
    release_date: object = None
    es_ultimo: bool | None = None   # None: no se comprueba «último disco»
    fechas_propias: tuple[str, ...] = ()   # cifras que la entradilla SÍ da (día y año…)
    otros_titulos: tuple[str, ...] = ()    # títulos que no son del catálogo («El mapa de Robe»)
    palabras_dato: str = "40-120"          # largo de una sección de dato duro
    entradilla_fija: str = ""              # primera frase ya verificada (la efeméride)
    min_historias: int = 3                 # sin estas, no hay post
    letra: str = ""                        # canción: su letra, con sección de lectura propia


def pieza_de_disco(db, album) -> Pieza:
    tray = trayectoria(db, album)
    return Pieza(
        objeto=f"el disco «{album.title}» de Robe", titulo=album.title,
        entradilla_pide=("da la fecha de salida, el sello y quién lo produjo (si está en los "
                         "DATOS DUROS)"),
        aviso_seccion="La fecha de salida, el sello y la producción van en la entradilla: NO "
                      "los repitas aquí.",
        cierre_pide=("dos a cuatro frases que lo sitúen en su obra (el disco de antes y el de "
                     "después) y, si encaja, que Robe murió: solo el dato, sin comentarlo"),
        cierre_datos=tray, album_id=album.id,
        release_date=getattr(album, "release_date", None), es_ultimo="ÚLTIMO" in tray,
        fechas_propias=_fechas_de(getattr(album, "release_date", None)))


def escribir(db, client, album, historias: list[Historia], *, hechos_duros: str,
             encargo: str = "") -> str | None:
    """El cuerpo del post de un disco, o None si no hay historias afirmables bastantes."""
    return escribir_pieza(db, client, pieza_de_disco(db, album), historias,
                          hechos_duros=hechos_duros, encargo=encargo)


def escribir_pieza(db, client, pieza: Pieza, historias: list[Historia], *,
                   hechos_duros: str, encargo: str = "") -> str | None:
    """El cuerpo del post, o None si no hay historias afirmables bastantes."""
    from sqlalchemy import select

    from app.db.models import Song

    buenas = [h for h in historias if h.afirmable]
    # En una canción la lectura de la letra es una sección más (y la que más pesa).
    necesarias = pieza.min_historias - (1 if pieza.letra else 0)
    if len(buenas) < necesarias:
        logger.info("[historias] «%s»: %d historia(s) afirmable(s), no da para un post",
                    pieza.titulo, len(buenas))
        return None
    # Todo el catálogo: «Lo que aletea en nuestras cabezas» entre comillas es un título,
    # no una cita (tumbaba los cierres de «Destrozares», 19-11-2026).
    from app.services import robe_facts
    titulos = ([pieza.titulo, *pieza.otros_titulos] + [x.title for x in robe_facts.discography(db)]
               + [t for (t,) in db.execute(select(Song.title)).all()])
    indice = "\n".join(f"{i}. {h.gancho}" for i, h in enumerate(buenas, 1))
    usados: list[str] = []
    partes: list[str] = []
    hechas = 0
    bloque_letra = (f"[LETRA · «{pieza.titulo}»] (verso citable LITERAL, nombrando la "
                    f"canción)\n{pieza.letra.strip()[:3000]}") if pieza.letra else ""
    # Una canción ya no pasa por aquí: tiene su propio redactor (`escribir_cancion`).
    for h in buenas:
        letras = _letras(db, h.canciones, pieza.album_id) or bloque_letra
        otras = "; ".join(x.gancho for x in buenas if x is not h)
        fuente = f"{hechos_duros}\n\n{h.contexto}\n\n{letras}"
        sec, datos = _seccion(client, (
            f"Escribe UNA sección de un post sobre {pieza.objeto}. Cuenta "
            f"esta historia: {h.gancho}\n"
            f"Se apoya en: «{h.tramo}».\n"
            f"Las otras secciones cuentan (no las invadas): {otras}\n"
            + f"{pieza.aviso_seccion}\n"
            + (f"DATOS YA DICHOS en otras secciones (NO los repitas): "
               f"{'; '.join(usados)}\n" if usados else "")
            + "INSTRUCCIONES:\n- Empieza con «## » y un encabezado natural, como lo escribiría "
            "una persona (sin dos puntos ni «Sujeto: tema»).\n"
            + (f"- {pieza.palabras_dato} palabras: es un dato, cuéntalo una vez y con su "
               "porqué, sin repetirlo con otras palabras." if h.quien == "hechos"
               else "- 80-220 palabras.")
            + " Abre con lo curioso, no con el dato. Cuéntalo como se lo "
            "contarías a otro fan: con sus detalles concretos y por qué importa. Si la "
            "historia da para poco, que la sección sea corta: NUNCA repitas ni resumas al "
            "final lo que ya has dicho, ni cuentes una cita y luego la parafrasees.\n"
            "- Lo que dijo alguien se cuenta con SU sentido, sin darle la vuelta. "
            + ("Si lo citas, quién lo dice y dónde va DELANTE («Robe contó a RockFM: «…»») y "
               "la cita va ENTERA entre «» y copiada LITERAL del pasaje.\n" if h.citable else
               "Es una entrevista hablada transcrita: cuéntalo en tu voz, SIN comillas y sin "
               "nombrar el programa.\n")
            + "- Los DATOS DUROS son para no equivocarte: usa solo los que sean de ESTA "
            "historia y no estén ya dichos.\n"
            "- Los nombres de giras y de programas van en cursiva y sin comillas "
            "(*Ahora es cuando*); las comillas «» son para canciones, discos y citas.\n"
            "- Si la historia trae canciones, explica qué quieren decir; como mucho un verso "
            "LITERAL de su [LETRA], nunca uno inventado.\n"
            f"- {_REGLAS_VOZ}\n"
            f"PASAJE:\n\"\"\"{h.contexto}\"\"\"\n\n{letras}\n\nDATOS DUROS:\n{hechos_duros}\n"
            'Devuelve JSON {"body_md": "...", "datos": ["cada dato concreto que has usado"]}'),
            fuente, titulos, max_tokens=1500, db=db,
            no_citable="" if h.citable or h.quien == "hechos" else h.contexto,
            extra_check=lambda t, h=h: cifras_ajenas(t, h.contexto, pieza),
            versos=pieza.letra)
        if sec:
            partes.append(sec)
            usados += datos
            hechas += 1
    if hechas < pieza.min_historias:
        logger.info("[historias] «%s»: solo %d sección(es) limpias", pieza.titulo, hechas)
        return None
    # La entradilla, la ÚLTIMA: sabiendo qué cuentan ya las secciones. Escrita la primera,
    # repetía el n.º 1 y las 132 semanas que luego tenían su sección (19-11-2026).
    resto = "\n\n".join(partes)
    entradilla, _ = _seccion(client, (
        f"Escribe la ENTRADILLA de un post sobre {pieza.objeto}. "
        f"{encargo}\nDos o tres frases, sin encabezado: engancha con lo más curioso de "
        f"lo que se va a contar y {pieza.entradilla_pide}. NO repitas ningún dato de las secciones (ni listas, ni semanas, ni "
        "grabación, ni sencillos). No resumas el post ni digas lo que el post NO cuenta.\n"
        f"{_REGLAS_VOZ}\nLAS SECCIONES YA CUENTAN ESTO (no lo repitas):\n{'; '.join(usados)}\n"
        f"Lo que se va a contar:\n{indice}\n\nDATOS DUROS:\n{hechos_duros}\n"
        'Devuelve JSON {"body_md": "..."}'),
        hechos_duros, titulos, max_tokens=500, db=db,
        extra_check=lambda t: cifras_repetidas(t, resto, pieza))
    if pieza.entradilla_fija:
        # La primera frase va fija y verificada; el modelo solo añade el enganche, y si
        # no sale limpio, la entradilla es la frase fija sola. En la efeméride el modelo
        # mezclaba «el primer aniversario» con la fecha de la muerte (19-11-2026).
        enganche, _ = _seccion(client, (
            f"Este post sobre {pieza.objeto} empieza con esta frase: «{pieza.entradilla_fija}» "
            "Escribe UNA sola frase que vaya detrás y enganche con lo que se va a contar, sin "
            "repetir esa frase ni ningún dato de las secciones. Sin encabezado.\n"
            f"{_REGLAS_VOZ}\nLo que se va a contar:\n{indice}\n"
            'Devuelve JSON {"body_md": "..."}'),
            f"{pieza.entradilla_fija}\n{hechos_duros}", titulos, max_tokens=200, db=db,
            extra_check=lambda t: cifras_repetidas(t, resto, pieza))
        entradilla = f"{pieza.entradilla_fija} {enganche}".strip()
    lineas_e = entradilla.strip().split("\n")
    if lineas_e and lineas_e[0].lstrip().startswith("#"):
        # Un encabezado aquí («## «Destrozares…»») es ruido: fuera, o fuera las almohadillas.
        resto_e = "\n".join(lineas_e[1:]).strip()
        entradilla = resto_e or re.sub(r"^\s*#+\s*", "", lineas_e[0])
    entradilla = entradilla.strip()
    if entradilla:
        partes.insert(0, entradilla)
    tray = pieza.cierre_datos
    cierre, _ = _seccion(client, (
        f"Escribe el CIERRE de un post sobre {pieza.objeto}: empieza con «## » y un "
        f"encabezado natural, y luego {pieza.cierre_pide}. {encargo}\n{_REGLAS_VOZ}\n"
        f"DATOS (solo estos):\n{tray}\n"
        f"DATOS YA DICHOS (no los repitas): {'; '.join(usados)}\n"
        'Devuelve JSON {"body_md": "..."}'), tray, titulos, max_tokens=400)
    if cierre and pieza.es_ultimo is not None and cierre_falso(cierre, pieza.titulo,
                                                                pieza.es_ultimo):
        logger.info("[historias] cierre fuera (confunde el último disco): %s",
                    cierre.replace("\n", " ⏎ ")[:400])
        cierre = ""
    if cierre:
        partes.append(cierre)
    return _red_final(db, partes)


def _red_final(db, partes: list[str]) -> str | None:
    # Última red, parte a parte: si alguna limpieza quitaría algo, la parte entera fuera
    # (quitar la frase dejaría otra coja). Con la limpieza ya dentro de cada sección,
    # aquí no debería caer nada.
    finales = []
    for parte in (p for p in partes if p):
        limpia, quitadas = limpiar_seccion(db, parte)
        if quitadas:
            logger.info("[historias] parte fuera en la red final: %s", " || ".join(quitadas))
            continue
        finales.append(limpia)
    cuerpo = "\n\n".join(finales)
    # Última red: un párrafo con las comillas descuadradas pone palabras de alguien en
    # boca del narrador. Fuera entero.
    cuerpo = "\n".join(p for p in cuerpo.split("\n") if p.count("«") == p.count("»"))
    cuerpo = re.sub(r"\n{3,}", "\n\n", cuerpo).strip()
    return cuerpo if len(cuerpo) >= 300 else None


# --------------------------------------------------------------------------- #
# Canciones por historias (04-12-2026)
# --------------------------------------------------------------------------- #
# Los análisis de canción estaban en pausa desde el 01-12: el juez pedía versos, música y
# origen, y el redactor de fichas respondía «la letra no aclara…» (So payaso, 38 en
# seco). Aquí se escribe como un disco: primero las historias de la canción (lo que
# contó Robe, cómo nació, la grabación, el directo, la música si la web la corrobora),
# y una sección de LECTURA de la letra con sus versos literales.
_SYS_EDITOR_CANCION = (
    "Eres el editor de un blog de fans de Robe y Extremoduro. Te dan PASAJES (cada uno "
    "con su id, tipo y autor) y los DATOS DUROS de una CANCIÓN. Eliges las HISTORIAS que "
    "merecen contarse en un análisis de esa canción: cómo nació, lo que contó Robe de "
    "ella, quién la tocó y cómo se grabó, cómo suena (instrumentos, ritmo, arreglos), el "
    "videoclip, los directos, de dónde sale el título.\n"
    "REGLAS:\n"
    "- Cada historia tiene un ANCLA que NO es la letra (la letra tiene su propia "
    "sección): declaracion (Robe lo dice), testimonio (alguien de su entorno), grabacion, "
    "video, listas, directo, portada_titulo, contexto o dato. Lo que cuenta cómo SUENA "
    "la canción es «grabacion».\n"
    "- Solo pasajes que hablan de ESTA canción. Un pasaje sobre el disco entero solo vale "
    "si dice algo de ella.\n"
    "- «tramo»: copia LITERAL, sin cambiar una palabra, el trozo del pasaje (o de los "
    "datos duros) que sostiene la historia; entre 25 y 300 caracteres.\n"
    "- «quien»: robe, entorno, tercero (crítico, analista, fan, web, locutor) o hechos "
    "(datos duros). En una entrevista transcrita, una PREGUNTA es del entrevistador: "
    "quien = tercero.\n"
    "- Una interpretación de la letra hecha por un tercero NO es una historia.\n"
    "- El «gancho» cuenta lo CURIOSO, no el dato seco.\n"
    "- Cada dato en UNA sola historia. Entre 1 y 5 historias; si no hay material, "
    "devuelve la lista vacía: es lo correcto.\n"
    'Devuelve JSON {"historias": [{"gancho": "...", "ancla": "...", "fuente": "P3", '
    '"tramo": "...", "quien": "...", "canciones": ["..."]}]}'
)


def consultas_de_cancion(titulo: str, disco: str) -> list[str]:
    return [f"Robe cuenta cómo nació la canción {titulo}",
            f"Robe habla de la canción {titulo} en una entrevista",
            f"cómo se grabó {titulo} en el disco {disco}",
            f"{titulo} en directo en los conciertos",
            f"videoclip de {titulo}",
            f"cómo suena {titulo}: guitarras, ritmo y arreglos"]


def inventario_cancion(db, song, album, *, hechos_duros: str, usar_web: bool = True,
                       web: list[dict] | None = None) -> list[Historia]:
    pasajes = (pasajes_de_robe(db, song.title, max_por_fuente=2, maximo=8)
               if len(song.title) >= 8 else [])
    pasajes += _pasajes(db, consultas_de_cancion(song.title, album.title if album else ""))
    cabecera = (f"CANCIÓN: «{song.title}»"
                + (f", del disco «{album.title}» ({album.year})" if album else ""))
    return _inventario_obra(db, _SYS_EDITOR_CANCION, cabecera, pasajes + (web or []),
                            hechos_duros, usar_web=usar_web)


def inventario_cancion_congelado(db, song, album, *, hechos_duros: str, rondas: int = RONDAS,
                                 refrescar: bool = False, usar_web: bool = True
                                 ) -> list[Historia]:
    artista = _artista_de_album(db, album) if album else ""
    consultas = consultas_web_de_cancion(song.title, artista) if usar_web else []
    return _congelar(f"cancion-{song.id}", hechos_duros, rondas, refrescar,
                     lambda web: inventario_cancion(db, song, album, hechos_duros=hechos_duros,
                                                    usar_web=usar_web, web=web),
                     consultas, song.title)


# Versión 2 (18-12-2026). La primera escribía la canción como un disco —historias y una
# sección de letra— y sacó 0 de 7 el 16-12, frente a 4 de 8 del redactor de fichas: la
# letra se quedaba en 150-300 palabras, la música sin desarrollar y un tercero coló un
# dato sin confirmar (unos coros de «Standby»: el redactor leía el pasaje entero, no el
# tramo corroborado). Lo que pasa el juez tiene otra forma, medida en los borradores que
# pasaron: la letra en una o dos secciones, cómo está hecha la canción y su sitio en el
# disco. Las anécdotas no hacen falta. Lo que tumba es el rigor: «la frase se repite
# cuatro veces», «abre el disco» siendo la pista 2.
#
# - La LETRA es la columna y es obligatoria: sin ella no hay análisis.
# - CÓMO ESTÁ HECHA se escribe SOLO con los datos de casa (`song_facts`: quién toca,
#   dónde y cuándo se grabó, la estructura y el sonido medido) y con lo que contaron Robe
#   o su entorno de la grabación. Sin dos datos musicales, no hay sección.
# - Las HISTORIAS (dos como mucho) son un añadido: de un tercero solo se cuenta el TRAMO
#   corroborado, nunca el resto de su pasaje.
# - Las correcciones del juez (`encargo`) llegan a todas las secciones: con la versión 1
#   solo llegaban a la entradilla y al cierre, y la reescritura no podía arreglar nada.
# - `fallos_de_cancion` comprueba por texto cuántas veces suena un verso y en qué pista
#   va la canción.
MIN_HISTORIAS_CANCION = 1   # la lectura de la letra; lo demás suma
MAX_HISTORIAS_CANCION = 2
MIN_DATOS_MUSICALES = 2
_CAMPOS_MUSICALES = ("musicos", "musicos_disco", "grabacion", "estructura", "sonido")


def pieza_de_cancion(db, song, album) -> Pieza:
    artista = _artista_de_album(db, album) if album else ""
    tray = trayectoria(db, album) if album else ""
    return Pieza(
        objeto=f"la canción «{song.title}» de {artista}".strip(), titulo=song.title,
        entradilla_pide=(f"di que está en el disco «{album.title}» ({album.year})"
                         if album else "di de qué disco es"),
        aviso_seccion=("El disco y su año van en la entradilla y la lectura de la letra "
                       "tiene su propia sección: NO repitas ni lo uno ni lo otro."),
        cierre_pide=("dos o tres frases que sitúen la canción en su disco (qué pista es, "
                     "entre cuáles va) y el disco en la obra de Robe (el de antes y el de "
                     "después) y, si encaja, que Robe murió: solo el dato, sin comentarlo"),
        cierre_datos=tray, album_id=album.id if album else None,
        release_date=getattr(album, "release_date", None),
        es_ultimo=("ÚLTIMO" in tray) if album else None,
        fechas_propias=_fechas_de(getattr(album, "release_date", None)),
        otros_titulos=((album.title,) if album else ()),
        min_historias=MIN_HISTORIAS_CANCION, letra=song.lyrics_clean or "")


@dataclass
class Posicion:
    pista: int | None
    total: int | None
    texto: str          # la frase afirmable, o ""
    otros: tuple[str, ...] = ()   # los demás títulos del disco


def posicion_en_disco(db, song, album) -> Posicion:
    """Qué pista es y entre cuáles va, de la BD. Solo para discos con sus canciones."""
    from sqlalchemy import select

    from app.db.models import Song

    pista = getattr(song, "track_number", None)
    if album is None or not pista:
        return Posicion(None, None, "")
    filas = db.execute(select(Song.title, Song.track_number)
                       .where(Song.album_id == album.id, Song.track_number.isnot(None))
                       ).all()
    por_pista = {n: t for t, n in filas}
    total = max(por_pista) if por_pista else None
    if not total or pista > total:
        return Posicion(pista, None, "")
    frase = f"«{song.title}» es la pista {pista} de {total} de «{album.title}» ({album.year})"
    if pista == 1:
        frase += ": abre el disco"
    elif pista == total:
        frase += ": cierra el disco"
    vecinas = []
    if por_pista.get(pista - 1):
        vecinas.append(f"antes va «{por_pista[pista - 1]}»")
    if por_pista.get(pista + 1):
        vecinas.append(f"después va «{por_pista[pista + 1]}»")
    if vecinas:
        frase += "; " + " y ".join(vecinas)
    otros = tuple(t for n, t in por_pista.items() if n != pista)
    return Posicion(pista, total, frase + ".", otros)


_NUMERO = {"una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7,
           "ocho": 8, "nueve": 9, "diez": 10}
_ORDINAL = {"primera": 1, "segunda": 2, "tercera": 3, "cuarta": 4, "quinta": 5, "sexta": 6,
            "séptima": 7, "septima": 7, "octava": 8, "novena": 9, "décima": 10, "decima": 10,
            "undécima": 11, "undecima": 11, "duodécima": 12, "duodecima": 12}
_VECES = re.compile(r"\b(una|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|\d+)\s+veces\b",
                    re.I)
_ABRE = re.compile(r"\b(abre|inaugura|arranca)\s+(el|ese|aquel)\s+disco\b"
                   r"|\b(primera|primer)\s+(canción|pista|tema|corte)\s+del\s+disco\b", re.I)
_CIERRA = re.compile(r"\b(cierra|clausura|remata)\s+(el|ese|aquel)\s+disco\b"
                     r"|\búltim[ao]\s+(canción|pista|tema|corte)\s+del\s+disco\b", re.I)
_PISTA_N = re.compile(r"\bpista\s+(?:n\.?º\s*)?(\d+)\b"
                      r"|\b(" + "|".join(_ORDINAL) + r")\s+(?:pista|canción|corte)\b", re.I)
_CITA = re.compile(r"«([^»]{4,})»")


def _frases(texto: str) -> list[str]:
    return [f for f in re.split(r"(?<=[.!?])\s+|\n+", texto) if f.strip()]


def _prefijos(texto: str, minimo: int = 6) -> set[str]:
    return {w[:5] for w in _plano(texto).split() if len(w) >= minimo}


def _veces_por_estructura(frase: str, n: int, letra: str) -> bool:
    """¿Cuadra un «N veces» SIN cita al lado con la letra? Dos casos, los dos de Posado
    (18-12-2026), que la guarda quitaba siendo ciertos: «aparece dos veces, en la segunda
    y la cuarta estrofa» (N estrofas nombradas, e idénticas) y «la voz repite cuatro veces
    que se posará en los nenúfares» (un verso que suena exactamente N veces y comparte
    con la frase una palabra larga)."""
    estrofas = [_plano(e) for e in re.split(r"\n\s*\n", letra or "") if e.strip()]
    if "estrofa" in frase.lower():
        nombradas = sorted({_ORDINAL[o.lower()] for o in
                            re.findall(r"\b(" + "|".join(_ORDINAL) + r")\b", frase, re.I)})
        if (len(nombradas) == n and n >= 2 and nombradas[-1] <= len(estrofas)
                and len({estrofas[i - 1] for i in nombradas}) == 1):
            return True
    lineas = [_plano(x) for x in (letra or "").splitlines() if x.strip()]
    palabras = _prefijos(frase)
    return any(lineas.count(verso) == n and palabras & _prefijos(verso)
               for verso in set(lineas))


def frases_que_fallan_en_cancion(texto: str, letra: str, pos: Posicion
                                 ) -> list[tuple[str, str]]:
    """(frase, motivo) de lo que se puede comprobar por texto y el juez tumbaba por rigor:
    cuántas veces suena un verso (contado en la letra) y qué pista es la canción (contado
    en la BD). Una frase que nombra otra canción del disco no se mira por su posición: «va
    tras «El hombre pájaro», que abre el disco» es cierto."""
    fallos: list[tuple[str, str]] = []
    lineas = [_plano(x) for x in (letra or "").splitlines() if x.strip()]
    otros = {_plano(t) for t in pos.otros}
    for frase in _frases(texto):
        citas_frase = _CITA.findall(frase)
        motivo = ""
        for m in _VECES.finditer(frase):
            n = m.group(1).lower()
            n = int(n) if n.isdigit() else _NUMERO[n]
            # Cada verso de cada cita: en «Pegando brincos… / Y en los nenúfares me
            # aposaré», el que suena cuatro veces es el segundo (Posado, 18-12-2026).
            citas = [v for c in citas_frase for v in c.split(" / ") if v.strip()]
            cuentas = [sum(1 for x in lineas if _plano(c) and _plano(c) in x) for c in citas]
            # Por estructura solo sin cita: con cita, cuenta el verso citado.
            if not any(c == n for c in cuentas) and not (
                    not citas_frase and _veces_por_estructura(frase, n, letra)):
                motivo = (f"«{m.group(0)}» no cuadra con la letra: quítalo o di solo qué "
                          "estrofa vuelve, con sus números de ESTRUCTURA")
                break
        if not motivo and pos.pista and not any(_plano(c) in otros for c in citas_frase):
            if _ABRE.search(frase) and pos.pista != 1:
                motivo = f"la canción NO abre el disco: es la pista {pos.pista}"
            elif _CIERRA.search(frase) and pos.pista != pos.total:
                motivo = (f"la canción NO cierra el disco: es la pista {pos.pista}"
                          + (f" de {pos.total}" if pos.total else ""))
            else:
                for m in _PISTA_N.finditer(frase):
                    n = int(m.group(1)) if m.group(1) else _ORDINAL[m.group(2).lower()]
                    if n != pos.pista and "estrofa" not in frase[max(0, m.start() - 20):
                                                                 m.start()]:
                        motivo = f"«{m.group(0)}»: la canción es la pista {pos.pista}"
                        break
        if motivo:
            fallos.append((frase.strip(), motivo))
    return fallos


def fallos_de_cancion(texto: str, letra: str, pos: Posicion) -> list[str]:
    return [m for _, m in frases_que_fallan_en_cancion(texto, letra, pos)]


def limpiar_cancion(texto: str, letra: str, pos: Posicion) -> tuple[str, list[str]]:
    """El cuerpo sin las frases que fallan esas comprobaciones (para el redactor de fichas,
    que no reescribe por secciones). Si no se pueden quitar limpias, el texto se queda
    como está y el juez decide."""
    malas = frases_que_fallan_en_cancion(texto, letra, pos)
    if not malas:
        return texto, []
    limpio = quitar_frases(texto, [f for f, _ in malas])
    return (limpio, [f"{f} → {m}" for f, m in malas]) if limpio else (texto, [])


# Versos de la letra en TODO el texto (David, 19-12-2026: «no podemos utilizar los versos
# de manera tan recurrente»). Las piezas medidas el 18-12 citaban de 12 a 31, y la regla de
# la voz solo prohibía «más de 4 líneas seguidas»: nada contaba el total.
MAX_VERSOS_TEXTO = 4
_CITA_CUALQUIERA = re.compile(r"«([^«»]+)»")
_ENLACE_MD = re.compile(r"\[([^\]]*)\]\([^)]*\)")


def versos_citados(texto: str, letra: str, titulos: list[str] | None = None) -> list[str]:
    """Los versos DISTINTOS de `letra` que el texto cita entre «». Un verso es una línea de
    la letra: una cita de varias líneas (« / ») cuenta una por línea, y un estribillo que
    se repite en la letra cuenta una vez. Un trozo de una palabra solo cuenta si es la
    línea entera («mar» frente a «mal» no recita nada), y un título no es un verso."""
    lineas = [_clave_verso(x) for x in (letra or "").splitlines() if x.strip()]
    lineas = [x for x in lineas if x]
    if not lineas:
        return []
    planos_titulos = {_clave_verso(t) for t in (titulos or []) if t}
    vistos: list[str] = []
    for cita in _CITA_CUALQUIERA.findall(_ENLACE_MD.sub(r"\1", texto or "")):
        for trozo in re.split(r"\s*/\s*", cita):
            clave = _clave_verso(trozo)
            if not clave or clave in planos_titulos:
                continue
            casa = next((ln for ln in lineas if clave == ln), None)
            if casa is None and len(clave.split()) >= 2:
                casa = next((ln for ln in lineas if clave in ln or ln in clave), None)
            if casa is not None and casa not in vistos:
                vistos.append(casa)
    return vistos


def exceso_de_versos(texto: str, letra: str, titulos: list[str] | None = None) -> str | None:
    """El motivo para el redactor si el texto pasa de `MAX_VERSOS_TEXTO` versos."""
    n = len(versos_citados(texto, letra, titulos))
    if n <= MAX_VERSOS_TEXTO:
        return None
    return (f"cita {n} versos de la letra y el máximo en todo el texto son "
            f"{MAX_VERSOS_TEXTO}: deja entre comillas solo los {MAX_VERSOS_TEXTO} que más "
            "dicen y cuenta el resto con tus palabras, sin comillas y sin calcar la letra")


def recortar_versos(texto: str, letra: str,
                    titulos: list[str] | None = None) -> tuple[str, list[str]] | None:
    """El texto con `MAX_VERSOS_TEXTO` versos como mucho: se quedan los primeros que cita
    y se quitan las frases que traen uno más. Devuelve el texto y las frases quitadas, o
    None si no se puede hacer limpio (se iría más de la mitad, o un verso vive en un
    encabezado o en una cita partida y el recuento no baja).

    Pedírselo al redactor no bastaba (medido el 19-12-2026): con «deja solo 4» delante en
    cuatro reescrituras seguidas, 5 de 16 textos seguían citando de 5 a 8, con las tres
    notas del juez en 76 o más. Un párrafo que no pierde nada queda tal cual, y un
    encabezado que se queda sin nada debajo se va con su sección."""
    if len(versos_citados(texto, letra, titulos)) <= MAX_VERSOS_TEXTO:
        return texto, []
    quedan_versos: list[str] = []
    quitadas: list[str] = []
    total = 0
    bloques: list[tuple[str, str | None]] = []   # (tipo, texto); None = párrafo vaciado
    for parrafo in texto.split("\n\n"):
        if parrafo.lstrip().startswith("#"):
            bloques.append(("titulo", parrafo))
            continue
        quedan: list[str] = []
        tocado = False
        for frase in _CORTE_FRASE.split(parrafo.strip()):
            if not frase.strip():
                continue
            total += 1
            nuevos = [v for v in versos_citados(frase, letra, titulos) if v not in quedan_versos]
            if len(quedan_versos) + len(nuevos) > MAX_VERSOS_TEXTO:
                quitadas.append(frase.strip())
                tocado = True
                continue
            quedan_versos.extend(nuevos)
            quedan.append(frase.strip())
        if not tocado:
            bloques.append(("parrafo", parrafo))
        else:
            bloques.append(("parrafo", " ".join(quedan) if quedan else None))
    if not quitadas or len(quitadas) * 2 > total:
        return None
    salida: list[str] = []
    for i, (tipo, contenido) in enumerate(bloques):
        if tipo == "titulo":
            # La sección de este encabezado: hasta el siguiente encabezado.
            seccion = []
            for t, c in bloques[i + 1:]:
                if t == "titulo":
                    break
                seccion.append(c)
            if seccion and all(c is None for c in seccion):
                continue
        if contenido is not None:
            salida.append(contenido)
    limpio = "\n\n".join(salida).strip()
    if not limpio or len(versos_citados(limpio, letra, titulos)) > MAX_VERSOS_TEXTO:
        return None
    return limpio, quitadas


MAX_CITAS_LECTURA = 6


def fallos_de_lectura(texto: str, titulos: list[str]) -> list[str]:
    """La lectura de la letra cita pocos versos y cada uno una vez. En la segunda muestra
    (18-12-2026) encadenaba unos 20 en pares solapados y el juez la daba por paráfrasis."""
    planos_titulos = {_plano(t) for t in titulos}
    citas = [c for c in _CITA.findall(texto) if _plano(c) not in planos_titulos]
    fallos: list[str] = []
    if len(citas) > MAX_CITAS_LECTURA:
        fallos.append(f"citas {len(citas)} veces la letra: deja como mucho "
                      f"{MAX_CITAS_LECTURA} citas, las que más dicen, y lee en vez de recitar")
    vistos: dict[str, str] = {}
    for c in citas:
        trozos = [x for x in (_plano(t) for t in c.split(" / ")) if x]
        if len(trozos) > 2:
            fallos.append(f"«{c[:60]}…» cita más de dos versos seguidos: corta")
        for t in trozos:
            if t in vistos:
                fallos.append(f"el verso «{t[:50]}» sale en dos citas: cada verso, una vez")
                return fallos
            vistos[t] = c
    return fallos


MIN_PARTES_LECTURA, MAX_PARTES_LECTURA = 3, 5


def _clave_verso(s: str) -> str:
    """Un verso sin puntuación: el modelo se come las comas y los «¿?» al citar."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", _plano(s))).strip()


def validar_plan(partes: list, letra: str) -> tuple[list[dict], list[str]]:
    """El plan de la lectura, comprobado contra la letra: cada cita son uno o dos versos
    LITERALES (líneas enteras de la letra), ningún verso se repite y cada parte trae su
    idea. Devuelve (partes limpias, fallos)."""
    lineas = {_clave_verso(x): x.strip() for x in (letra or "").splitlines() if x.strip()}
    limpias: list[dict] = []
    fallos: list[str] = []
    vistos: set[str] = set()
    for p in partes or []:
        if not isinstance(p, dict):
            continue
        cita = str(p.get("cita") or "").strip().strip("«»\"")
        idea = str(p.get("idea") or "").strip()
        versos = [v.strip() for v in re.split(r"\s*/\s*|\n", cita) if v.strip()]
        if not versos or not idea:
            fallos.append("cada parte necesita su cita y su idea")
            continue
        if len(versos) > 2:
            fallos.append(f"«{cita[:50]}…»: como mucho dos versos por cita")
            continue
        planos = [_clave_verso(v) for v in versos]
        if any(v not in lineas for v in planos):
            fallos.append(f"«{cita[:60]}» no es una línea literal de la letra")
            continue
        if any(v in vistos for v in planos):
            fallos.append(f"«{cita[:60]}» repite un verso de otra parte")
            continue
        vistos.update(planos)
        limpias.append({"parte": str(p.get("parte") or "").strip(),
                        "cita": " / ".join(lineas[v] for v in planos), "idea": idea})
    if len(limpias) < MIN_PARTES_LECTURA:
        fallos.append(f"hacen falta al menos {MIN_PARTES_LECTURA} partes válidas")
    return limpias[:MAX_PARTES_LECTURA], fallos


def plan_de_lectura(client, pieza: Pieza, bloque_letra: str, encargo: str,
                    intentos: int = 3) -> list[dict]:
    """Qué partes tiene la lectura, con qué cita y qué idea. Tercera muestra (18-12-2026):
    pedirle «como mucho 6 citas» al redactor no bastaba (citaba 7-9 y repetía), así que
    las citas se eligen aquí y el código las comprueba antes de escribir."""
    from scripts.seo.generate_deep import _chat

    fallos: list[str] = []
    for _ in range(intentos):
        extra = ("\nEL PLAN ANTERIOR TENÍA ESTOS FALLOS:\n- " + "\n- ".join(fallos)
                 if fallos else "")
        try:
            data = _chat(client, (
                f"Planifica la LECTURA DE LA LETRA de {pieza.objeto}.\n{_encargo(encargo)}"
                f"Divide la canción en entre {MIN_PARTES_LECTURA} y {MAX_PARTES_LECTURA} "
                "PARTES, en orden (cómo arranca, dónde gira, cómo acaba). Para cada parte:\n"
                "- «cita»: UNO o DOS versos seguidos, copiados LITERALES de la [LETRA] (líneas "
                "enteras, separadas por « / »), los que más dicen de esa parte. Ningún verso en "
                "dos partes.\n"
                "- «idea»: en una o dos frases, qué significa esa cita y cómo cambia respecto a "
                "la parte anterior. Una lectura propia y concreta, sostenida por la cita: nada "
                "de «metáfora poderosa» ni de lo que la letra no dice.\n"
                f"{bloque_letra}\n"
                'Devuelve JSON {"partes": [{"parte": "...", "cita": "...", "idea": "..."}]}'
                + extra), max_tokens=1500, temp=0.4)
        except Exception as exc:  # noqa: BLE001 — un fallo del modelo es un intento
            fallos = [f"fallo técnico: {exc}"]
            continue
        partes, fallos = validar_plan(data.get("partes") or [], pieza.letra)
        if len(partes) >= MIN_PARTES_LECTURA:
            return partes
    logger.info("[historias] «%s»: sin plan de lectura: %s", pieza.titulo,
                " || ".join(fallos)[:800])
    return []


def citas_fuera_del_plan(texto: str, plan: list[dict], titulos: list[str]) -> list[str]:
    """Un verso citado en la lectura que no está en su plan."""
    permitidos = {_clave_verso(v) for p in plan for v in p["cita"].split(" / ")}
    planos_titulos = {_plano(t) for t in titulos}
    fuera = []
    for c in _CITA.findall(texto):
        if _plano(c) in planos_titulos:
            continue
        if any(_clave_verso(v) not in permitidos for v in c.split(" / ") if v.strip()):
            fuera.append(f"«{c[:60]}» no está entre las citas del plan: quítala")
    return fuera


def datos_musicales(db, song) -> list:
    """Las líneas de `song_facts` que cuentan cómo está hecha la canción."""
    try:
        from app.services.song_facts import datos_de_cancion
        return [d for d in datos_de_cancion(db, song) if d.campo in _CAMPOS_MUSICALES]
    except Exception as exc:  # noqa: BLE001 — sin datos, sin sección de música
        logger.warning("[historias] datos musicales de «%s»: %s", song.title, exc)
        return []


def _historias_de_cancion(historias: list[Historia]) -> tuple[list[Historia], list[Historia]]:
    """(de la grabación, contadas por Robe o su entorno) y (las demás, como mucho dos).
    Lo que viene de los datos duros ya lo cuenta la sección de cómo está hecha."""
    grabacion, otras = [], []
    for h in historias:
        if not h.afirmable or h.quien == "hechos":
            continue
        if h.ancla == "grabacion":
            if h.quien in ("robe", "entorno"):
                grabacion.append(h)
            # La grabación contada por un tercero, fuera: era la vía de los coros de
            # «Standby» que nadie había confirmado.
            continue
        otras.append(h)
    return grabacion, otras[:MAX_HISTORIAS_CANCION]


def _contexto_de(h: Historia) -> str:
    """De un tercero, solo lo corroborado: su tramo. El resto del pasaje no se ha
    comprobado."""
    return h.contexto if h.quien in ("robe", "entorno") else f"«{h.tramo}»"


def _encargo(encargo: str) -> str:
    return (f"CORRECCIONES DEL EDITOR para esta versión (cúmplelas): {encargo}\n"
            if encargo.strip() else "")


def escribir_cancion(db, client, song, album, historias: list[Historia], *,
                     hechos_duros: str, encargo: str = "") -> str | None:
    """El cuerpo del análisis de una canción, o None si no da para un post."""
    if not (song.lyrics_clean or "").strip():
        return None
    from sqlalchemy import select

    from app.db.models import Song
    from app.services import robe_facts

    pieza = pieza_de_cancion(db, song, album)
    pos = posicion_en_disco(db, song, album)
    titulos = ([pieza.titulo, *pieza.otros_titulos]
               + [x.title for x in robe_facts.discography(db)]
               + [t for (t,) in db.execute(select(Song.title)).all()])
    musica = datos_musicales(db, song)
    lineas_musica = "\n".join(d.linea() for d in musica)
    bloque_letra = (f"[LETRA · «{pieza.titulo}»] (verso citable LITERAL, nombrando la "
                    f"canción)\n{pieza.letra.strip()[:3500]}")

    def comprobar(texto: str) -> list[str]:
        return fallos_de_cancion(texto, pieza.letra, pos)

    usados: list[str] = []
    partes: list[str] = []

    # 1. La letra: la columna. Sin ella no hay análisis. Sin la estructura ni el sonido
    # delante: en la segunda muestra (18-12) los contaba aquí y otra vez en «cómo está
    # hecha», y el juez lo tumbaba por repetir. Tampoco verso a verso: encadenaba unos 20
    # versos en pares solapados («A / B», «B / C») y el juez lo leía como paráfrasis.
    plan = plan_de_lectura(client, pieza, bloque_letra, encargo)
    if not plan:
        return None
    guion = "\n".join(f"{i}. ({p['parte']}) cita «{p['cita']}» — {p['idea']}"
                       for i, p in enumerate(plan, 1))
    letra_md, datos = _seccion(client, (
        f"Escribe la LECTURA DE LA LETRA de {pieza.objeto}: el corazón de un análisis de "
        "canción. Dos secciones, cada una con «## » y un encabezado natural (como lo "
        "escribiría una persona: sin dos puntos ni «Sujeto: tema»).\n"
        f"{_encargo(encargo)}"
        "INSTRUCCIONES:\n"
        "- 250-400 palabras entre las dos.\n"
        "- Sigue ESTE PLAN, en su orden: cada parte con SU cita, entre «» y presentada como "
        "verso («canta», «el verso», «el estribillo»), y su idea desarrollada en tu voz.\n"
        "- NO cites ningún otro verso ni repitas una cita. Lo que no está en el plan, no lo "
        "cites ni lo resumas.\n"
        "- Cada interpretación va pegada a su cita. La lectura nace de los versos, no de "
        "tópicos («metáfora poderosa», «símbolo de»).\n"
        "- NUNCA digas lo que la letra no dice, no aclara o no explica, ni que admite varias "
        "lecturas.\n"
        "- Nada de fuera de la letra: ni fechas, ni personas, ni cómo se compuso, ni cómo "
        "suena, ni qué estrofa se repite, ni qué pista es. No cuentes cuántas veces suena "
        "un verso.\n"
        f"- {_REGLAS_VOZ}\n"
        f"PLAN:\n{guion}\n\n{bloque_letra}\n\n"
        'Devuelve JSON {"body_md": "...", "datos": ["cada verso o idea que has usado"]}'),
        bloque_letra, titulos, max_tokens=2500, db=db, versos=pieza.letra, intentos=3,
        extra_check=lambda t: (comprobar(t) + fallos_de_lectura(t, titulos)
                               + citas_fuera_del_plan(t, plan, titulos)))
    if not letra_md:
        logger.info("[historias] «%s»: la lectura de la letra no salió limpia", song.title)
        return None
    partes.append(letra_md)
    usados += datos

    # 2. Cómo está hecha: solo datos de casa y lo que contaron Robe o su entorno.
    de_grabacion, otras = _historias_de_cancion(historias)
    if len(musica) >= MIN_DATOS_MUSICALES:
        relatos = "\n\n".join(f"[{h.fuente}] {h.contexto}" for h in de_grabacion)
        musica_md, datos = _seccion(client, (
            f"Escribe UNA sección de un post sobre {pieza.objeto}: CÓMO ESTÁ HECHA la "
            "canción. Empieza con «## » y un encabezado natural.\n"
            f"{_encargo(encargo)}"
            "INSTRUCCIONES:\n- 90-200 palabras.\n"
            "- Quién toca y con qué, dónde y cuándo se grabó y quién la produjo, JUNTOS en "
            "un párrafo. Si los músicos son «del disco», dilo así en una sola frase: no "
            "digas quién toca en esta canción.\n"
            "- La tonalidad y el tempo, si vienen, tal cual y junto a quién toca.\n"
            "- Cómo suena sale SOLO de «Cómo suena la grabación»: llévalo al verso donde "
            "ocurre y di qué le hace a lo que cuenta la letra en ese punto, sin cifras de "
            "decibelios.\n"
            "- La estructura (qué estrofa vuelve, tramos sin verso nuevo) va AQUÍ y una sola "
            "vez: di qué peso le da a la canción, no la enumeres. Si citas el comienzo de una "
            "estrofa que vuelve, usa los números de estrofa de los DATOS y no cuentes cuántas "
            "veces suena un verso.\n"
            "- De un tramo sin verso nuevo no digas qué suena ni quién lo toca: no lo "
            "sabes. Nunca un instrumento que los DATOS no nombren.\n"
            + ("- Lo que contaron Robe o su entorno de la grabación (RELATOS) va aquí, con "
               "su sentido, en tu voz.\n" if relatos else "")
            + "- No digas qué pista es ni entre cuáles va: eso va al final.\n"
            + (f"- DATOS YA DICHOS en la lectura de la letra (NO los repitas): "
               f"{'; '.join(usados)}\n" if usados else "")
            + f"- {_REGLAS_VOZ}\n"
            f"DATOS:\n{lineas_musica}\n"
            + (f"\nRELATOS:\n{relatos}\n" if relatos else "")
            + 'Devuelve JSON {"body_md": "...", "datos": ["cada dato concreto que has '
            'usado"]}'),
            f"{lineas_musica}\n\n{relatos}\n\n{bloque_letra}", titulos, max_tokens=1500,
            db=db, versos=pieza.letra, extra_check=comprobar)
        if musica_md:
            partes.append(musica_md)
            usados += datos

    # 3. Las historias que suman (origen, lo que contó Robe, directo, vídeo).
    for h in otras:
        contexto = _contexto_de(h)
        resto = "; ".join(x.gancho for x in otras if x is not h)
        sec, datos = _seccion(client, (
            f"Escribe UNA sección de un post sobre {pieza.objeto}. Cuenta esta historia: "
            f"{h.gancho}\nSe apoya en: «{h.tramo}».\n"
            + (f"Otra sección cuenta (no la invadas): {resto}\n" if resto else "")
            + f"{_encargo(encargo)}"
            + (f"DATOS YA DICHOS (NO los repitas): {'; '.join(usados)}\n" if usados else "")
            + "INSTRUCCIONES:\n- Empieza con «## » y un encabezado natural.\n"
            "- 60-180 palabras. Abre con lo curioso, no con el dato. Si da para poco, que "
            "sea corta: NUNCA repitas ni resumas al final lo que ya has dicho.\n"
            "- Lo que dijo alguien se cuenta con SU sentido, sin darle la vuelta. "
            + ("Si lo citas, quién lo dice y dónde va DELANTE y la cita va ENTERA entre «» "
               "y copiada LITERAL del pasaje.\n" if h.citable else
               "Cuéntalo en tu voz, SIN comillas y sin nombrar el medio ni a quien lo "
               "escribió.\n")
            + "- Cuenta SOLO lo que dice el PASAJE; nada de cómo suena ni de qué pista es.\n"
            f"- {_REGLAS_VOZ}\n"
            f"PASAJE:\n\"\"\"{contexto}\"\"\"\n\n{bloque_letra}\n"
            'Devuelve JSON {"body_md": "...", "datos": ["cada dato concreto que has usado"]}'),
            f"{contexto}\n\n{bloque_letra}", titulos, max_tokens=1200, db=db,
            no_citable="" if h.citable else contexto, versos=pieza.letra,
            extra_check=lambda t, c=contexto: comprobar(t) + cifras_ajenas(t, c, pieza))
        if sec:
            partes.append(sec)
            usados += datos

    # 4. Su sitio en el disco y en la obra.
    cierre_datos = "\n".join(x for x in (pos.texto, pieza.cierre_datos) if x)
    if cierre_datos:
        cierre, _ = _seccion(client, (
            f"Escribe el CIERRE de un post sobre {pieza.objeto}: empieza con «## » y un "
            f"encabezado natural, y luego {pieza.cierre_pide}.\n{_encargo(encargo)}"
            f"{_REGLAS_VOZ}\nDATOS (solo estos):\n{cierre_datos}\n"
            f"DATOS YA DICHOS (no los repitas): {'; '.join(usados)}\n"
            'Devuelve JSON {"body_md": "..."}'), cierre_datos, titulos, max_tokens=500,
            extra_check=comprobar)
        if cierre and pieza.es_ultimo is not None and cierre_falso(cierre, pieza.titulo,
                                                                    pieza.es_ultimo):
            logger.info("[historias] cierre fuera (confunde el último disco): %s",
                        cierre.replace("\n", " ⏎ ")[:400])
            cierre = ""
        if cierre:
            partes.append(cierre)

    # 5. La entradilla, la última: sabiendo qué cuentan ya las secciones. Sin la pista,
    # que es del cierre: salía en los dos sitios (18-12-2026).
    disco_y_anio = (f"«{song.title}» es una canción del disco «{album.title}» ({album.year})."
                    if album else f"«{song.title}» es una canción de {pieza.objeto}.")
    resto_texto = "\n\n".join(partes)
    entradilla, _ = _seccion(client, (
        f"Escribe la ENTRADILLA de un análisis de {pieza.objeto}. {_encargo(encargo)}"
        "Dos o tres frases, sin encabezado: engancha con lo más curioso de lo que cuenta la "
        f"canción y {pieza.entradilla_pide}. NO repitas ningún dato ni verso de las "
        "secciones. No resumas el post ni digas lo que el post NO cuenta.\n"
        f"{_REGLAS_VOZ}\nLAS SECCIONES YA CUENTAN ESTO (no lo repitas):\n{'; '.join(usados)}\n"
        f"DATOS DUROS:\n{disco_y_anio}\n"
        "- No digas qué pista es ni entre cuáles va: eso va en el cierre.\n"
        'Devuelve JSON {"body_md": "..."}'),
        f"{disco_y_anio}\n{hechos_duros}", titulos, max_tokens=500, db=db,
        extra_check=lambda t: comprobar(t) + cifras_repetidas(t, resto_texto, pieza))
    entradilla = re.sub(r"^\s*#+\s*[^\n]*\n?", "", entradilla.strip()).strip()
    if entradilla:
        partes.insert(0, entradilla)
    return _red_final(db, partes)


# --------------------------------------------------------------------------- #
# Noticias por historias (19 y 20-11-2026)
# --------------------------------------------------------------------------- #
# El motor de siempre hablaba del proceso («la información disponible no identifica…»),
# montaba secciones sobre lo que no sabía y copiaba errores del artículo. Aquí la noticia
# se cuenta con las historias de SU artículo y, detrás, el contexto que solo tenemos
# nosotros (fichas, letras y lo que ya hemos publicado).
#
# La FORMA es la de las dos noticias que David aprobó escritas a mano (el sello de Correos
# y el cuadro «El rey de Extremadura»): un cuerpo de dos o tres párrafos SIN encabezados,
# con cada dato una sola vez, y una sección de contexto. La primera versión escribía una
# sección por historia, como en un disco, y medida sobre siete noticias reales (20-11)
# salían cinco apartados repitiendo el mismo hecho y un cierre con la biografía de Robe:
# el juez las tumbaba con 22-42, y con razón.
#
# Reglas (David, 19-11):
# - **Solo se entrecomilla a Robe.** Lo que dice otra persona se cuenta en nuestra voz,
#   con su nombre, y sin comillas.
# - **El título de una obra ajena no es una cita**: un cuadro o un libro van entre «» y
#   nadie «lo dice». El inventario los recoge literales del artículo.
# - **Una noticia breve lleva contexto**, del material de casa y con su tramo literal.
# - **Sin historia del artículo no hay post.** Con un artículo fino hay post breve: una
#   historia del artículo más el contexto.
# --------------------------------------------------------------------------- #
# Un TEMA por historias (04-12-2026): ni disco ni canción («Robe de joven», «los
# videoclips de Extremoduro»). Lo descubre `ideas_temas` y solo se propone si su
# inventario llega a `MIN_HISTORIAS_TEMA`. Mismo editor, mismas validaciones.
# --------------------------------------------------------------------------- #
MIN_HISTORIAS_TEMA = 3

_SYS_EDITOR_TEMA = (
    "Eres el editor de un blog de fans de Robe y Extremoduro. Te dan PASAJES (cada uno con "
    "su id, tipo y autor) y DATOS DUROS sobre un TEMA. Eliges las HISTORIAS que merecen "
    "contarse en un post sobre ese tema: lo curioso, la anécdota, lo que contó Robe o su "
    "entorno, hechos con fecha y lugar.\n"
    "REGLAS:\n"
    "- Cada historia tiene un ANCLA: declaracion (Robe lo dice), testimonio (alguien de su "
    "entorno), grabacion, video, listas, directo, portada_titulo, contexto o dato.\n"
    "- Solo pasajes que hablan de ESTE tema.\n"
    "- «tramo»: copia LITERAL, sin cambiar una palabra, el trozo del pasaje (o de los datos "
    "duros) que sostiene la historia; entre 25 y 300 caracteres.\n"
    "- «quien»: robe, entorno, tercero (crítico, analista, fan, web, locutor) o hechos "
    "(datos duros). En una entrevista transcrita, una PREGUNTA es del entrevistador: quien "
    "= tercero.\n"
    # Sin esta línea el editor ignoraba los datos del mapa del homenaje (verificados) y
    # elegía lo que contaba un tercero: 0 historias de «Robe de joven» (04-12-2026).
    "- Los DATOS DUROS también dan historias (fuente «hechos duros», quien = hechos): "
    "están verificados. Úsalos.\n"
    "- El «gancho» cuenta lo CURIOSO, no el dato seco.\n"
    "- Cada dato en UNA sola historia. Entre 1 y 7 historias; si no hay material, devuelve "
    "la lista vacía: es lo correcto.\n"
    'Devuelve JSON {"historias": [{"gancho": "...", "ancla": "...", "fuente": "P3", '
    '"tramo": "...", "quien": "...", "canciones": ["..."]}]}'
)


def inventario_tema(db, tema, *, hechos_duros: str, usar_web: bool = True,
                    web: list[dict] | None = None) -> list[Historia]:
    """`tema` es un `ideas_temas.Tema` (titulo, terminos, consultas)."""
    pasajes = [p for t in tema.terminos[:2] if len(t) >= 6
               for p in pasajes_de_robe(db, t, max_por_fuente=2, maximo=6)]
    pasajes += _pasajes(db, list(tema.consultas))
    return _inventario_obra(db, _SYS_EDITOR_TEMA, f"TEMA: «{tema.titulo}»",
                            pasajes + (web or []), hechos_duros, usar_web=usar_web)


def inventario_tema_congelado(db, tema, *, hechos_duros: str, rondas: int = RONDAS,
                              refrescar: bool = False, usar_web: bool = True
                              ) -> list[Historia]:
    clave_web = tema.terminos[0] if tema.terminos else tema.titulo
    return _congelar(f"tema-{tema.slug}", hechos_duros, rondas, refrescar,
                     lambda web: inventario_tema(db, tema, hechos_duros=hechos_duros,
                                                 usar_web=usar_web, web=web),
                     list(tema.web) if usar_web else [], clave_web)


def pieza_de_tema(tema, hechos_duros: str) -> Pieza:
    return Pieza(
        objeto=f"el tema «{tema.titulo}»", titulo=tema.titulo,
        entradilla_pide="presenta el tema con el dato más concreto que tengas",
        aviso_seccion="", cierre_pide=("dos frases que lo sitúen en la trayectoria de Robe y "
                                       "Extremoduro"),
        cierre_datos=hechos_duros, album_id=None, min_historias=MIN_HISTORIAS_TEMA)


ENCABEZADO_RECONOCIMIENTOS = "Otros reconocimientos a Robe"
PASADAS_INVENTARIO = 2
MAX_HISTORIAS_NOTICIA = 9
FUENTE_NOTICIA = "artículo de la noticia"
FUENTE_CASA = "material de casa"
# David (20-11-2026), con la primera muestra delante: «me vale, pero es demasiado corta,
# hay que añadir más contexto». Hasta cuatro hechos de casa en la sección de contexto.
MAX_CONTEXTO = 4

_SYS_EDITOR_NOTICIA = (
    "Eres el editor de un blog de fans de Robe y Extremoduro. Te dan el ARTÍCULO de una "
    "noticia. Eliges las HISTORIAS que la cuentan: el hecho principal y los detalles que "
    "aportan algo (quién, qué, cuándo, dónde, cifras, lo que dijo alguien).\n"
    "REGLAS:\n"
    "- «tramo»: copia LITERAL del artículo, sin cambiar una palabra, entre 25 y 300 "
    "caracteres, que sostiene la historia.\n"
    "- «ancla»: UNA de estas palabras, tal cual: dato, declaracion (alguien lo dice en el "
    "artículo) o contexto.\n"
    "- «quien»: robe si habla Robe; tercero si habla otra persona; hechos si es un dato.\n"
    "- El «gancho» dice SOLO lo que dice su tramo, sin añadir nada.\n"
    "- Nada que no esté en el artículo. Cada dato en UNA historia: dos historias no "
    "pueden contar lo mismo. La primera es el hecho principal, con su cuándo y su dónde "
    "si el artículo los da. Entre 2 y 8 historias: todo lo que un fan querría saber "
    "(fechas, sitios, cifras, quién participa, cómo conseguirlo); si el artículo da para "
    "poco, menos.\n"
    "- NO elijas como historia la biografía de Robe o de Extremoduro que el artículo "
    "recuerda de pasada (dónde nació, cuándo murió, qué grupo fundó): el lector la sabe.\n"
    "- «titulos»: los NOMBRES de obras, premios, festivales, exposiciones o programas que "
    "el artículo nombra (un cuadro, un libro, un documental, un certamen), copiados "
    "LITERALES y sin comillas. No metas frases ni declaraciones.\n"
    "- «homenaje»: true si la noticia ES un homenaje, un premio, una distinción o un "
    "reconocimiento a Robe o a su obra (un sello, una medalla, un festival en su nombre, "
    "una obra dedicada a él); false en cualquier otro caso.\n"
    'Devuelve JSON {"historias": [{"gancho": "...", "ancla": "...", "tramo": "...", '
    '"quien": "..."}], "titulos": ["..."], "homenaje": false}'
)

_SYS_EDITOR_CONTEXTO = (
    "Eres el editor de un blog de fans de Robe y Extremoduro. Te dan una NOTICIA y el "
    "MATERIAL DE CASA (la lista de reconocimientos a Robe, nuestras fichas, letras y lo "
    "que ya hemos publicado). Eliges entre DOS y CUATRO historias del material que le den "
    "CONTEXTO a la noticia para un fan: la canción, el disco, el lugar o la persona de la "
    "que va, u otros hechos del mismo asunto.\n"
    "- Si la noticia es un homenaje, un premio o un reconocimiento a Robe, elige los OTROS "
    "reconocimientos de la lista: sitúan este entre los demás.\n"
    "REGLAS:\n"
    "- Solo si tiene que ver DIRECTAMENTE con lo que cuenta la noticia. Si nada del "
    "material viene a cuento, devuelve la lista vacía: es lo correcto.\n"
    "- NO vale el contexto genérico sobre Robe o Extremoduro (dónde nació, dónde y cuándo "
    "fundó el grupo, qué estilo hacía): el lector lo sabe y no sitúa ESTA noticia.\n"
    "- «tramo»: copia LITERAL del material, entre 25 y 300 caracteres.\n"
    "- El «gancho» dice SOLO lo que dice su tramo.\n"
    "- No repitas lo que ya cuenta la noticia.\n"
    'Devuelve JSON {"historias": [{"gancho": "...", "tramo": "..."}]}'
)


def _repetida(tramo: str, ya: list[Historia]) -> bool:
    return any(_plano(tramo) in _plano(x.tramo) or _plano(x.tramo) in _plano(tramo) for x in ya)


def titulos_literales(candidatos: list, articulo: str) -> tuple[str, ...]:
    """Los títulos de obras ajenas que el artículo nombra de verdad. Cortos y literales:
    una declaración colada aquí dejaría de comprobarse como cita."""
    out = []
    for t in candidatos or []:
        t = str(t).strip().strip("«»\"“”'")
        # No vale `tramo_literal` (pide 25 caracteres): un título corto que case de más
        # solo exime a ese texto de la comprobación de citas, que empieza en 20.
        if (3 <= len(t) <= 90 and not re.search(r"[.;!?]\s", t)
                and _plano(t) in _plano(articulo)):
            out.append(t)
    return tuple(dict.fromkeys(out))


_ROBE = re.compile(r"\b(?:robe|roberto iniesta|iniesta)\b")
_VERBO_DE_DECIR = (r"(?:recuerda|record[oó]|dijo|dice|explica|explic[oó]|afirma|afirm[oó]|"
                   r"cuenta|cont[oó]|señala|señal[oó]|añade|añadi[oó]|asegura|asegur[oó]|"
                   r"reconoce|reconoci[oó]|comenta|coment[oó]|apunta|apunt[oó]|escribe|"
                   r"escribi[oó]|pregunta|pregunt[oó]|responde|respondi[oó])")
_NOMBRE = r"[A-ZÁÉÍÓÚÑ][\wáéíóúñü]+"
# Quién habla: «Uoho recuerda», «afirmó León», «dijo el consejero». Sobre el texto con
# sus mayúsculas: en minúsculas, cualquier palabra delante de «dijo» parecía un nombre.
_QUIEN_HABLA = re.compile(rf"\b({_NOMBRE}) {_VERBO_DE_DECIR}\b"
                          rf"|\b{_VERBO_DE_DECIR} (?:(?:el|la) )?({_NOMBRE}|[a-záéíóúñü]{{5,}})\b")


def habla_robe(tramo: str, articulo: str, *, ventana: int = 700) -> bool:
    """¿El artículo nombra a Robe en el tramo o poco antes? Es lo mínimo para dar por suya
    una declaración; sin eso, se cuenta sin comillas como la de cualquier otro. La
    ventana es ancha a propósito: con 220 caracteres se quedaban fuera las dos frases de
    la carta al alcalde de Plasencia, que el artículo cita una detrás de otra."""
    plano, t = _plano(articulo), _plano(tramo)
    i = plano.find(t)
    if i < 0:
        return False
    # Si lo último que el artículo dice antes es que habla OTRO («Uoho recuerda:»), la
    # frase es suya, aunque nombre a Robe unas líneas más arriba.
    limpio = tramo.strip().strip("«»\"“”'")
    crudo = (articulo or "").find(limpio)
    if crudo >= 0:
        # Hasta donde empieza la cita: el tramo puede traer dentro su «Robe dijo:».
        abre = re.search(r"[«\"“]", limpio)
        hasta = crudo + (abre.start() if abre else 0)
        ultimo = None
        for ultimo in _QUIEN_HABLA.finditer(articulo[max(0, crudo - 200): hasta]):
            pass
        if ultimo is not None:
            quien = (ultimo.group(1) or ultimo.group(2) or "").lower()
            if not _ROBE.fullmatch(quien) and quien != "roberto":
                return False
    return bool(_ROBE.search(plano[max(0, i - ventana): i + len(t)]))


def inventario_de_noticia(titular: str, articulo: str
                          ) -> tuple[list[Historia], tuple[str, ...], bool]:
    """(historias, títulos de obras ajenas, ¿es un homenaje a Robe?) de una noticia, todo
    del artículo: el tramo tiene que estar literal en él."""
    from app.services.news_research import _json

    # Dos pasadas y la unión: de una a otra el editor sacaba cuatro o siete historias del
    # mismo artículo, y con cuatro la noticia se quedaba en 117 palabras (20-11-2026).
    pasadas = [_json(_SYS_EDITOR_NOTICIA,
                     f"TITULAR: {titular}\n\nARTÍCULO:\n{articulo[:9000]}", max_tokens=1500,
                     temperature=0.2) or {} for _ in range(PASADAS_INVENTARIO)]
    data = {"historias": [h for d in pasadas for h in d.get("historias") or []],
            "titulos": [t for d in pasadas for t in d.get("titulos") or []],
            "homenaje": any(d.get("homenaje") is True for d in pasadas)}
    out: list[Historia] = []
    for h in data["historias"][:2 * MAX_HISTORIAS_NOTICIA]:
        if len(out) >= MAX_HISTORIAS_NOTICIA:
            break
        tramo = (h.get("tramo") or "").strip()
        # El modelo a veces escribe una descripción en «ancla»: se interpreta, no se tira
        # la historia (19-11-2026: así salían 0 historias de artículos con material).
        ancla = (h.get("ancla") or "dato").strip().lower()
        if ancla not in ANCLAS:
            ancla = "declaracion" if re.search(r"declar|dice|cuenta|explica", ancla) else "dato"
        if not tramo_literal(tramo, articulo) or _repetida(tramo, out):
            continue
        quien = (h.get("quien") or "hechos").strip()
        quien = quien if quien in ("robe", "tercero") else "hechos"
        if quien == "robe" and not habla_robe(tramo, articulo):
            # En una entrevista a Uoho, el editor marcó como de Robe una frase suya y se
            # publicó entrecomillada (muestra del 20-11-2026). Sin «Robe» al lado, no.
            quien = "tercero"
        # Un artículo es texto escrito: lo que dice Robe en él se puede entrecomillar. Lo
        # de los demás, no.
        out.append(Historia(h.get("gancho") or tramo, ancla, FUENTE_NOTICIA, tramo, quien,
                            True, citable=quien == "robe"))
    return (out, titulos_literales((data or {}).get("titulos") or [], articulo),
            (data or {}).get("homenaje") is True)


def inventario_noticia(titular: str, articulo: str) -> list[Historia]:
    return inventario_de_noticia(titular, articulo)[0]


def inventario_contexto(titular: str, articulo: str, casa: str, ya: list[Historia], *,
                        homenaje: bool = False,
                        reconocimientos: tuple[str, ...] = ()) -> list[Historia]:
    """Las historias de CONTEXTO, del material de casa y con su tramo literal.

    Si la noticia es un homenaje a Robe, el contexto son los OTROS reconocimientos de la
    lista de casa, sin preguntar a nadie: dejárselo al editor dio una Medalla de 2026 como
    contexto de una carta del año 2000 y ningún reconocimiento para el sello ni para el
    cuadro (muestra del 20-11-2026). Si no lo es, elige el editor entre las fichas y lo
    ya publicado, y la lista de reconocimientos ni la ve. Si el modelo falla o nada viene
    a cuento, ninguna: la noticia sale sin contexto, no con uno traído por los pelos.
    """
    from app.services.news_research import _json

    # «Lo que ya cuenta la noticia» son sus tramos, no el artículo entero: el del sello
    # recordaba de pasada la Medalla, y por eso la Medalla se quedaba fuera del contexto
    # aunque el cuerpo no la contara (muestra del 20-11-2026).
    contado = (f"{titular}. " + " ".join(h.tramo for h in ya)) if ya else articulo
    if homenaje and reconocimientos:
        otros = [h for h in reconocimientos
                 if not repite_la_noticia(h, contado) and not _repetida(h, ya)]
        if otros:
            return [Historia(h, "contexto", FUENTE_CASA, h, "hechos", True)
                    for h in otros[-MAX_CONTEXTO:]]
    for h in reconocimientos:
        casa = (casa or "").replace(f"- {h}", "")
    if not (casa or "").strip():
        return []
    try:
        data = _json(_SYS_EDITOR_CONTEXTO,
                     f"NOTICIA: {titular}\n{articulo[:3000]}\n\nMATERIAL DE CASA:\n{casa[:9000]}",
                     max_tokens=700, temperature=0.2)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[historias] contexto de la noticia: %s", exc)
        return []
    out: list[Historia] = []
    for h in ((data or {}).get("historias") or [])[:MAX_CONTEXTO]:
        tramo = (h.get("tramo") or "").strip()
        if not tramo_literal(tramo, casa) or _repetida(tramo, ya + out):
            continue
        # Lo que ya cuenta la noticia no es contexto.
        if tramo_literal(tramo, articulo) or repite_la_noticia(tramo, contado):
            continue
        out.append(Historia(h.get("gancho") or tramo, "contexto", FUENTE_CASA, tramo,
                            "hechos", True))
    return out


def sin_encabezados(texto: str) -> str:
    """El cuerpo sin encabezados. Una línea corta con «#» es un encabezado y sobra; una
    larga es un PÁRRAFO al que el modelo le puso almohadillas, y se queda sin ellas:
    borrarla se llevó la entradilla entera de la noticia del sello (20-11-2026) y lo
    que quedó empezaba por las medidas del papel."""
    out = []
    for linea in (texto or "").split("\n"):
        if linea.lstrip().startswith("#"):
            limpia = re.sub(r"^\s*#+\s*", "", linea)
            if len(limpia) < 90:
                continue
            linea = limpia
        out.append(linea)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def repite_la_noticia(tramo: str, articulo: str) -> bool:
    """¿Este tramo de casa cuenta lo mismo que el artículo? Nuestra noticia del cuadro
    ya hablaba del sello, y como «contexto» del sello volvía a dar su precio y su tirada.
    Se mira por las cifras y por las palabras largas que comparten."""
    plano = _plano(articulo)
    cifras = set(re.findall(r"\d[\d.,]*\d|\d", tramo))
    if len(cifras) >= 2 and sum(c in plano for c in cifras) >= 2:
        return True
    largas = {w for w in re.findall(r"[a-záéíóúñü]{6,}", _plano(tramo))}
    return len(largas) >= 4 and sum(w in plano for w in largas) / len(largas) >= 0.7


MIN_PALABRAS_CONTEXTO = 40
MAX_PASAJE = 4500


def pasajes_de(articulo: str, tramos: list[str], *, maximo: int = MAX_PASAJE) -> str:
    """Los párrafos del artículo donde están los tramos, en su orden.

    El redactor y sus comprobaciones leen 6.000 caracteres, y un artículo con la nota de
    prensa pegada pasa de 17.000: con el artículo entero, lo que estaba más abajo se daba
    por «no dicho» y tumbaba el cuerpo (muestra del 20-11-2026, tres de seis noticias).
    Si el texto viene en un solo bloque, una ventana alrededor de cada tramo.
    """
    parrafos = [x.strip() for x in re.split(r"\n\s*\n|\n", articulo or "") if x.strip()]
    planos = [_plano(t) for t in tramos if t]
    elegidos = [x for x in parrafos if any(t in _plano(x) for t in planos)]
    if not elegidos or max(len(x) for x in elegidos) > maximo:
        plano = _plano(articulo)
        elegidos = []
        for t in planos:
            i = plano.find(t)
            if i >= 0:
                elegidos.append(plano[max(0, i - 250): i + len(t) + 250])
    out, total = [], 0
    for x in dict.fromkeys(elegidos):
        if total + len(x) > maximo:
            break
        out.append(x)
        total += len(x)
    return "\n\n".join(out)


_DIA_SIN_ANIO = re.compile(
    r"\b(\d{1,2}) de (enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|"
    r"noviembre|diciembre)\b(?!\s+de\s+\d{4})", re.I)


def fechas_sin_anio(texto: str) -> list[str]:
    """Los días que el cuerpo da sin su año. «El sábado 14 de noviembre» no sitúa nada a
    quien lo lea dentro de un año, y el juez lo rechazaba tres de tres veces (20-11-2026):
    pedírselo al redactor en el encargo no bastó."""
    return [f"«{m.group(0)}» va sin año: escríbelo con su año"
            for m in _DIA_SIN_ANIO.finditer(texto or "")]


_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
          "septiembre", "octubre", "noviembre", "diciembre")
_SEMANA = ("lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo")
_FECHA = re.compile(
    r"(?:\b(lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo)\s*,?\s+(?:d[ií]a\s+)?)?"
    r"\b(\d{1,2}) de (" + "|".join(_MESES) + r")\b(?:\s+de(?:l)?\s+(\d{4}))?", re.I)


def _sin_tilde(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", t.lower())
                   if not unicodedata.combining(c))


def anios_de_fechas(articulo: str, hoy) -> dict[tuple[int, str], int]:
    """El año de cada día que nombra el artículo, cuando se puede SABER: porque lo
    escribe, o porque da el día de la semana y solo cuadra con un año entre el anterior
    y el siguiente («sábado 15 de mayo», escrito en noviembre de 2026, es de 2027).

    Lo que no se puede saber no entra, y el cuerpo lo escribe sin año. La primera versión
    daba por hecho que un día sin año era del año en curso: la noticia de Flores
    Amarillas (15 de mayo de 2027) salió fechada en 2026 (medido el 23-11-2026).
    """
    from datetime import date

    vistos: dict[tuple[int, str], set[int]] = {}
    for m in _FECHA.finditer(articulo or ""):
        semana, dia, mes, anio = m.group(1), int(m.group(2)), m.group(3).lower(), m.group(4)
        anios: set[int] = set()
        if anio:
            anios = {int(anio)}
        elif semana and hoy is not None:
            for y in (hoy.year - 1, hoy.year, hoy.year + 1):
                try:
                    d = date(y, _MESES.index(mes) + 1, dia)
                except ValueError:
                    continue
                if _SEMANA[d.weekday()] == _sin_tilde(semana):
                    anios.add(y)
        if len(anios) == 1:
            vistos.setdefault((dia, mes), set()).update(anios)
    return {k: next(iter(v)) for k, v in vistos.items() if len(v) == 1}


def nota_de_fechas(anios: dict[tuple[int, str], int]) -> str:
    """Las fechas resueltas, para quien comprueba el texto contra el artículo: sin esto
    le quita al cuerpo un año que el artículo no escribe pero sí determina."""
    if not anios:
        return ""
    return ("[Fechas del artículo con su año (el que escribe o el que fija su día de la "
            "semana): " + "; ".join(f"{d} de {m} de {y}" for (d, m), y in sorted(
                anios.items(), key=lambda kv: (kv[1], _MESES.index(kv[0][1]), kv[0][0])))
            + ".]")


def fechas_mal_fechadas(texto: str, anios: dict[tuple[int, str], int],
                        consta: str = "") -> list[str]:
    """Las fechas del cuerpo cuyo año no es el que se sabe: le falta, lleva otro, o lleva
    uno que no consta en ningún sitio (`consta`: el artículo y los datos de casa)."""
    fallos = []
    consta_plano = _sin_tilde(consta)
    for m in _FECHA.finditer(texto or ""):
        dia, mes, anio = int(m.group(2)), m.group(3).lower(), m.group(4)
        dicho = f"{dia} de {mes}"
        sabido = anios.get((dia, mes))
        if sabido and not anio:
            fallos.append(f"«{dicho}» va sin año: es «{dicho} de {sabido}»")
        elif sabido and int(anio) != sabido:
            fallos.append(f"«{dicho} de {anio}» lleva mal el año: es «{dicho} de {sabido}»")
        elif anio and not sabido and _sin_tilde(f"{dicho} de {anio}") not in consta_plano:
            fallos.append(f"el año de «{dicho} de {anio}» no consta: escribe «{dicho}» sin año")
    return fallos


def citas_ajenas(texto: str, de_robe: list[str], titulos: list[str]) -> list[str]:
    """Lo que el cuerpo de una noticia entrecomilla y no es de Robe ni un título. En una
    noticia solo se cita a Robe; lo que dice otra persona se cuenta sin comillas."""
    tit = {_plano(t) for t in titulos}
    robe = [_plano(t) for t in de_robe]
    fallos = []
    for m in _CITA.finditer(texto or ""):
        c = _plano(m.group(1))
        if c in tit or _es_nombre_propio(m.group(1)):
            continue
        if not any(c in t or t in c for t in robe):
            fallos.append(f"«{m.group(1)[:60]}» va entre comillas y no lo dice Robe: cuenta lo "
                          "que se dijo SIN comillas, con el nombre de quien lo dijo")
    return fallos


def _titulos_del_catalogo(db) -> list[str]:
    from sqlalchemy import select

    from app.db.models import Song
    from app.services import robe_facts

    if db is None:
        return []
    return ([x.title for x in robe_facts.discography(db)]
            + [t for (t,) in db.execute(select(Song.title)).all()])


def escribir_noticia(db, titular: str, articulo: str, *, casa: str = "",
                     fecha: str = "", reconocimientos: tuple[str, ...] = (),
                     hoy=None) -> str | None:
    """El cuerpo de una noticia por historias, o None si el artículo no da para ello.

    `casa`: el material nuestro que puede dar contexto (`news_research.material_de_casa`).
    `fecha`: cuándo se escribe («noviembre de 2026»). `hoy`: el día, para saber de qué año
    es un día que el artículo da con su día de la semana (`anios_de_fechas`).
    """
    import os

    from openai import OpenAI

    from app.services import robe_facts

    if not (articulo or "").strip():
        return None
    del_articulo, otros_titulos, homenaje = inventario_de_noticia(titular, articulo)
    if not del_articulo:
        logger.info("[historias] noticia «%s»: ninguna historia en el artículo", titular)
        return None
    contexto = inventario_contexto(titular, articulo, casa, del_articulo,
                                   homenaje=homenaje, reconocimientos=reconocimientos)
    if len(del_articulo) + len(contexto) < 2:
        logger.info("[historias] noticia «%s»: una historia y sin contexto, no da para un "
                    "post", titular)
        return None
    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
    titulos = [titular, *otros_titulos, *_titulos_del_catalogo(db)]
    de_casa = "\n".join(robe_facts.must_facts_lines(db))
    anios = anios_de_fechas(f"{titular}\n{articulo}", hoy)
    nota = nota_de_fechas(anios)
    from app.services.noticia_prep import CORRECCIONES_NOTICIA
    correcciones = CORRECCIONES_NOTICIA.get()

    def _cuerpo(historias: list[Historia]) -> str:
        citas_de_robe = [h.tramo for h in historias if h.citable]
        pasaje = pasajes_de(articulo, [h.tramo for h in historias])
        palabras = min(90 + 50 * len(historias), 380)
        texto, _ = _seccion(client, (
            f"Escribe el CUERPO de la noticia «{titular}» para un blog de fans de Robe y "
            "Extremoduro.\nINSTRUCCIONES:\n"
            "- SIN encabezados. Dos o tres párrafos. El primero cuenta qué ha pasado, quién, "
            "cuándo y dónde; los siguientes, los detalles.\n"
            f"- Como mucho {palabras} palabras. Cada dato UNA sola vez: no lo repitas con otras "
            "palabras ni lo resumas al final. Sin frase de cierre.\n"
            "- Cuenta SOLO lo que dicen estos TRAMOS del artículo, con sus datos exactos "
            "(nombres, cargos, cifras, fechas) y sin inflarlos:\n"
            + "\n".join(f"  · «{h.tramo}»" for h in historias) + "\n"
            + (f"- Se escribe en {fecha}.\n" if fecha else "")
            + (f"- Estas fechas llevan su AÑO aunque el artículo no lo escriba: {nota[1:-1]}\n"
               if nota else "")
            + "- A cualquier otra fecha NO le pongas un año que el artículo no escriba.\n"
            # 02-12-2026: «En el Pleno Infantil celebrado en Cáceres este viernes» (#567) y
            # «La noticia no explica la elección…». Leído días después, «este viernes» no
            # dice cuándo; y narrar lo que falta es hablar del proceso.
            + "- Nunca escribas fechas relativas («este viernes», «ayer», «la semana pasada»): "
            "pon el día exacto si el artículo permite saberlo; si no, no digas cuándo.\n"
            + "- No cuentes lo que el artículo NO dice («no explica», «no informa», «no "
            "aclara»): cuenta solo lo que sí dice.\n"
            + (f"- El editor señaló esto en la versión anterior; arréglalo SIN añadir nada que "
               f"el artículo no diga: {correcciones}\n" if correcciones else "")
            + "- No expliques quién era Robe ni recuerdes su biografía: el lector lo sabe.\n"
            "- Cuéntalo como hechos: nunca «según el artículo», «según la información» ni "
            "nada que hable de dónde sale el dato.\n"
            + ("- A Robe se le puede citar: quién lo dice va DELANTE («Robe escribió: «…»») y la "
               "cita va ENTERA entre «» y copiada LITERAL del artículo.\n" if citas_de_robe else "")
            + "- Lo que dice otra persona se cuenta en tu voz y SIN comillas, diciendo quién lo "
            "dijo (su nombre y su cargo, si el artículo los da). Los títulos de obras, premios "
            "y canciones sí van entre «».\n"
            "- Los DATOS DE CASA son para no equivocarte (si el artículo dice otra cosa de "
            "Robe, vale lo de casa): no los añadas si la noticia no habla de ello.\n"
            f"- {_REGLAS_VOZ}\n"
            f"ARTÍCULO (no nombres el medio):\n\"\"\"{pasaje}\"\"\"\n\n"
            f"DATOS DE CASA:\n{de_casa}\n"
            'Devuelve JSON {"body_md": "..."}'),
            # Los datos de casa, delante: lo que se comprueba se corta a 6.000 caracteres. Y
            # la fecha en que se escribe, o el verificador quita el año que se le pide al
            # redactor porque «el artículo no lo dice» (20-11-2026, tres intentos de tres).
            f"{de_casa}\n\n" + (f"{nota}\n\n" if nota else "") + pasaje,
            titulos, max_tokens=1100, db=db, intentos=3,
            extra_check=lambda t: (citas_ajenas(t, citas_de_robe, titulos)
                                   + fechas_mal_fechadas(t, anios, f"{articulo}\n{de_casa}")))
        return sin_encabezados(texto)

    cuerpo = _cuerpo(del_articulo)
    sin_declaraciones = [h for h in del_articulo if h.quien != "tercero"]
    if len(cuerpo) < 300 and 0 < len(sin_declaraciones) < len(del_articulo):
        # El redactor se empeña en entrecomillar lo que dijo un tercero (el consejero, en
        # la noticia del cuadro, tres intentos de tres). Antes de quedarse sin noticia,
        # se escribe sin esa declaración: lo que se pierde es una frase, no el hecho.
        logger.info("[historias] noticia «%s»: se reintenta sin las declaraciones de "
                    "terceros", titular)
        cuerpo = _cuerpo(sin_declaraciones)
    if len(cuerpo) < 300:
        logger.info("[historias] noticia «%s»: el cuerpo no salió limpio", titular)
        return None
    partes = [cuerpo]
    if contexto and all(h.tramo in reconocimientos for h in contexto):
        # Los reconocimientos de la lista de casa van TAL CUAL: son frases nuestras, con su
        # fuente, y pasarlas por el redactor las adornaba («el premio reconoció una
        # colaboración concreta») y les cambiaba el orden hasta que la comprobación contra
        # el artículo dejaba de reconocer los nombres (muestra del 20-11-2026).
        partes.append(f"## {ENCABEZADO_RECONOCIMIENTOS}\n\n"
                      + "\n\n".join(h.tramo for h in contexto))
    elif contexto:
        seccion, _ = _seccion(client, (
            f"Escribe UNA sección de CONTEXTO para la noticia «{titular}» en un blog de fans "
            "de Robe y Extremoduro.\nINSTRUCCIONES:\n"
            "- Empieza con «## » y un encabezado natural, como lo escribiría una persona "
            "(sin dos puntos ni «Sujeto: tema»).\n"
            f"- {60 + 40 * len(contexto)}-{110 + 50 * len(contexto)} palabras. Sitúa la "
            "noticia con estos hechos NUESTROS, con sus fechas y sus datos exactos, y solo "
            "con ellos:\n" + "\n".join(f"  · «{h.tramo}»" for h in contexto) + "\n"
            "- Se cuentan como hechos, sin decir de dónde salen ni que «ya lo contamos». No "
            "les pongas fecha si el tramo no la trae.\n"
            "- NO repitas lo que ya dice la noticia. Sin frase de cierre.\n"
            f"- {_REGLAS_VOZ}\n"
            f"LA NOTICIA YA DICE:\n\"\"\"{cuerpo}\"\"\"\n\n"
            f"MATERIAL DE CASA:\n\"\"\"{pasajes_de(casa, [h.tramo for h in contexto])}"
            "\"\"\"\n"
            'Devuelve JSON {"body_md": "..."}'),
            f"{de_casa}\n\n{pasajes_de(casa, [h.tramo for h in contexto])}", titulos,
            max_tokens=600, db=db)
        # Una sola frase bajo un encabezado no es contexto: es un apunte suelto.
        if seccion and len(seccion.split()) >= MIN_PALABRAS_CONTEXTO:
            partes.append(seccion)
    if len(partes) == 1 and len(del_articulo) < 2:
        logger.info("[historias] noticia «%s»: una historia y el contexto no salió limpio",
                    titular)
        return None
    texto = "\n\n".join(partes)
    texto = "\n".join(x for x in texto.split("\n") if x.count("«") == x.count("»"))
    return re.sub(r"\n{3,}", "\n\n", texto).strip()
