"""La voz es nuestra: el texto publicado no nombra a editores externos.

Criterio de David (19-10-2026), al tumbar el primer borrador de una fusión: «se
hace mención a editores externos como Juancares, El País, blogs de manera
explícita; esto nunca debe ser así: debemos crear contenido propio basado en
nuestro corpus». El borrador decía, literal:

  - «El blog javitojavierito recoge que Extremoduro definió su estilo…»
  - «Mikel López Iturriaga, en El País, describió…»
  - «El análisis de Juancares en YouTube describe una canción…»

No era el modelo: se lo ordenaba el motor. `corpus_for_queries` etiquetaba cada
pasaje con «cítalo como «…»». La voz del sitio ya decía lo contrario («SIN
nombrarlas en el texto», «NUNCA menciones el medio»).

Lo que SÍ se nombra:
  - **Robe, y el medio donde lo dijo** («Robe contó a RockFM que…»). Es la voz del
    protagonista, no un editor externo (decisión de David, 19-10-2026).
    Los miembros y amigos del corpus (`corpus_voices.yaml`, la formación de
    `persons.yaml`) son fuente propia que NO se cita (David, 23-10-2026): «Uoho
    contó a RockFM que…» cae, aunque luego la frase nombre a Robe.
  - **setlist.fm y MusicBrainz**, cuyos términos exigen la atribución.

Determinista, sin red y sin LLM. Dos usos: `fuentes_nombradas` para bloquear o
avisar, y `limpiar` para quitar las frases culpables cuando se puede.
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from pathlib import Path

# Medios de prensa, radio y tele. Son los ÚNICOS que pueden aparecer, y solo
# cuando la frase pone palabras en boca de Robe («Robe contó a RockFM…»).
_MEDIOS = (
    "rockfm", "rock fm", "cadena ser", "rne", "radio nacional", "rtve", "movistar",
    "los40", "cadena 100", "europa fm", "efe eme", "mondo sonoro", "mondosonoro",
    "rockdelux", "jenesaispop", "muzikalia", "binaural", "mariskal rock", "rockzone",
    "indie hoy", "dirty rock", "science of noise", "20minutos", "el confidencial",
    "eldiario", "la razón", "el español", "infolibre", "la vanguardia", "diario hoy",
    "hoy.es", "fuego y chinchetas", "la gran travesía", "el periódico extremadura",
    # Entrevista de 2016 a Robe (Fernando F. Garayoa): es prensa, y su nombre llegaba
    # como autor del corpus, así que «Robe contó a Diario de Noticias…» se quitaba.
    "diario de noticias de navarra", "noticias de navarra",
)
# Medios cuyo nombre es también una frase corriente («todo el mundo», «el público
# cantaba»): solo cuentan escritos tal cual, con su mayúscula.
_MEDIOS_MAYUS = ("El País", "El Mundo", "Público", "ABC", "El Periódico")
# Analistas, blogs, canales y plataformas de fans: nunca, ni hablando de Robe.
_ANALISTAS = (
    "genius", "reddit", "wikipedia", "juancares", "juancaraes", "tesónica", "tesonica",
    "la ley de extremoduro", "laleydeextremoduro", "javitojavierito", "noche de rock",
    "mediavida", "foro azkena",
    # La biografía autorizada se AFIRMA pero no se nombra (11-12-2026).
    "de profundis", "menéndez flores", "menendez flores",
    # *Talento innato* (Jesús Casañas), contexto verificado desde el 12-12-2026. El título
    # es una frase corriente («su talento innato»): solo cuenta como obra (`_FORMULAS`).
    "casañas", "casanas",
)

# Fórmulas de atribución aunque el nombre no esté en ninguna lista.
_FORMULAS = re.compile(
    r"[«“\"*_]Talento innato\b|\b[Ll]ibro (?:«|“|\"|\*)?Talento innato|"
    r"\bseg[uú]n (?:el|la|un|una|los|las|su) (?:blog|an[aá]lisis|canal|v[ií]deo|art[ií]culo"
    r"|cr[ií]tica|rese[ñn]a|anotaci[oó]n|web|medio|peri[oó]dico|revista|foro|fan|usuario)"
    r"|\b(?:el|un|una|este|ese) (?:blog|canal|foro|youtuber|bloguero|comentarista)\b"
    r"|\banotaci[oó]n de genius\b|\ben (?:youtube|reddit|genius|wikipedia|un foro)\b"
    r"|\b(?:el|un) an[aá]lisis de [A-ZÁÉÍÓÚÑ]"
    r"|\b(?:la|una|su) biograf[ií]a (?:autorizada|oficial)\b"
    r"|\bcomo (?:recoge|se[ñn]ala|apunta|explica|sostiene) (?:el|la|un|una) "
    r"(?:blog|an[aá]lisis|canal|art[ií]culo|cr[ií]tica)",
    re.I,
)

# Robe hablando: su palabra se cita, y con el medio.
_ROBE_HABLA = re.compile(
    r"\bRobe\b[^.!?]{0,60}\b(?:dijo|cont[oó]|explic[oó]|declar[oó]|confes[oó]|asegur[oó]"
    r"|reconoci[oó]|coment[oó]|afirm[oó]|record[oó]|habl[oó]|respond[ií]a|respondi[oó]"
    r"|dec[ií]a|contaba|explicaba|confesaba|advirti[oó]|señal[oó]|sostuvo|insisti[oó]"
    r"|apunt[oó]|matiz[oó]|aseguraba|admiti[oó]|rechaz[oó]|neg[oó]|cuestion[oó])\b",
    re.I,
)
_EXENTAS = ("setlist.fm", "musicbrainz")
_ALIAS_ROBE = ("robe", "robe iniesta", "roberto iniesta")

# Frases que hablan del PROCESO y no del tema: eco de las instrucciones. Medidas
# en los borradores reales del 19-10-2026: «Estos nombres responden a las
# búsquedas…», «El fragmento disponible no identifica el título…», «El material no
# confirma por qué…».
_METATEXTO = re.compile(
    # «Búsqueda» solo en su sentido SEO: «responden a las búsquedas «…»», «la búsqueda
    # «…»». Suelta es una palabra normal: «una búsqueda de felicidad» (análisis de
    # «Viajando por el interior», 04-12-2026) tumbaba la lectura de la letra.
    r"\b(?:las|estas|esas|dichas|tales) b[uú]squedas\b|\bb[uú]squedas?\s*[«\"]"
    r"|\bb[uú]squedas? (?:de|en) google\b"
    r"|\bpalabras? clave\b|\bkeywords?\b|\bSEO\b"
    r"|\bregistro de (?:miembros|integrantes)\b|\bformaci[oó]n registrada\b"
    r"|\bperiodos? (?:confirmados|registrados)\b|\ben el registro\b"
    r"|\bel fragmento\b|\bel material (?:disponible|no|consultado)\b"
    r"|\bel an[aá]lisis disponible\b|\bel texto disponible\b"
    r"|\blas fuentes (?:consultadas|disponibles)\b|\bno corresponde adjudic"
    r"|\ben el texto\b|\bformaci[oó]n citada\b|\bseg[uú]n el material\b"
    # Nuestras fichas son material propio: se afirma en nuestra voz, no «según la ficha».
    r"|\b(?:la|seg[uú]n la|en la|nuestra) ficha\b(?! t[eé]cnica)",
    re.I,
)
# Una frase con TODA su puntuación final («…», «?!»): con `[.!?]?` los puntos
# suspensivos se perdían al volver a juntar las frases y «Y tristes... pienso» salía
# «Y tristes. pienso» dentro de una cita de Robe (19-11-2026). Trocear y juntar tiene
# que devolver la línea tal cual.
_FRASE = re.compile(r"[^.!?…\n]+(?:[.!?…]+|$)|[.!?…]+")


def _plano(s: str) -> str:
    s = unicodedata.normalize("NFD", (s or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def _limpia_nombre(n: str) -> str:
    n = re.sub(r"^google news ·.*$", "", n, flags=re.I)
    n = re.sub(r"\s+[—–-]\s+.*$", "", n)          # «El País — Cultura» → «El País»
    n = re.sub(r"\s*\(.*?\)\s*", " ", n)           # «… (juancaraes)» → «…»
    return n.strip().strip("@").strip()


@lru_cache(maxsize=1)
def _nombres_yaml() -> tuple[str, ...]:
    out: list[str] = []
    for base in (Path("/app/data"), Path(__file__).resolve().parents[3] / "data"):
        # Solo el registro del corpus de fans. Las noticias (`news_sources.yaml`)
        # son prensa, que ya cubre `_MEDIOS`, y algunos de sus nombres son títulos
        # de canción («Maneras de Vivir»).
        for fichero in ("sources.yaml",):
            p = base / fichero
            if not p.exists():
                continue
            for m in re.finditer(r"^\s*(?:-\s*)?(?:name|handle):\s*\"?([^\"\n]+)\"?",
                                 p.read_text(encoding="utf-8"), re.M):
                n = _limpia_nombre(m.group(1))
                if len(n) < 4 or len(n) > 40 or n.lower().startswith("r/"):
                    continue
                # «La historia de Extremoduro» o «Extremoduro en Plasencia» son el
                # nombre de una fuente y también una frase que el texto puede decir
                # con todo derecho. Esas se quedan fuera; las que importan de verdad
                # (La Ley de Extremoduro…) están en `_ANALISTAS`.
                if " " in n and re.search(r"extremoduro|robe", _plano(n)):
                    continue
                out.append(n)
        if out:
            break
    return tuple(out)


@lru_cache(maxsize=1)
def _voces_no_robe() -> tuple[str, ...]:
    """Miembros y amigos cuya palabra no se cita. Sale de los YAML y no de la BD
    para que valga igual en Instagram, donde la guarda corre sin sesión."""
    import yaml

    out: list[str] = []
    for base in (Path("/app/data"), Path(__file__).resolve().parents[3] / "data"):
        personas, voces = base / "persons.yaml", base / "corpus_voices.yaml"
        if not personas.exists():
            continue
        for p in (yaml.safe_load(personas.read_text(encoding="utf-8")) or {}).get("persons") or []:
            if p.get("memberships") and p.get("slug") != "robe-iniesta":
                out += [n for n in (p.get("stage_name"), p.get("full_name")) if n]
        if voces.exists():
            for v in (yaml.safe_load(voces.read_text(encoding="utf-8")) or {}).get("voces") or []:
                out += [v.get("nombre"), *(v.get("alias") or []), *(v.get("alias_ambiguos") or [])]
        break
    return tuple(sorted({n for n in out if n and len(n) >= 4}, key=len, reverse=True))


def _sin_tildes(s: str) -> str:
    s = unicodedata.normalize("NFD", s or "")
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def _primer_hablante(frase: str) -> str | None:
    """La primera voz que nombra la frase, que es quien habla: «Uoho, compañero de
    Robe, contó…» es Uoho. Devuelve None si la primera es Robe o no hay ninguna.

    Un nombre de una palabra solo cuenta con su mayúscula, como los medios con
    nombre de frase: «el capi del equipo», «salo» o «william» en minúscula no son
    Capi, Salo ni William, y si van delante de Robe tumban una frase buena."""
    plano, conserva = _plano(frase), _sin_tildes(frase)
    posiciones = []
    for nombre in (*_ALIAS_ROBE, *_voces_no_robe()):
        if " " in nombre or nombre in _ALIAS_ROBE:
            m = re.search(r"(?<![\w])" + re.escape(_plano(nombre)) + r"(?![\w])", plano)
        else:
            m = next((x for x in re.finditer(r"(?<![\w])" + re.escape(_sin_tildes(nombre))
                                             + r"(?![\w])", conserva, re.I)
                      if x.group(0)[0].isupper()), None)
        if m:
            posiciones.append((m.start(), nombre))
    if not posiciones:
        return None
    _, primero = min(posiciones, key=lambda x: (x[0], -len(x[1])))
    return None if primero in _ALIAS_ROBE else primero


def nombres_de_fuentes(db=None) -> list[str]:
    """Todo nombre de analista, blog o canal que no puede aparecer en el texto.

    Los medios de prensa van aparte (`_MEDIOS`): esos sí pueden salir cuando habla
    Robe.
    """
    medios = {_plano(m) for m in _MEDIOS}
    nombres = list(_ANALISTAS) + [n for n in _nombres_yaml() if _plano(n) not in medios]
    if db is not None:
        try:
            from app.db.models import InterpretationSource, Person

            # La gente del universo no es un editor externo: Manolo Chinato puede
            # ser autor de una entrevista del corpus y, a la vez, quien firma el
            # poema de una canción (y eso hay que decirlo, ver AUTORÍA en la voz).
            gente = {_plano(n) for p in db.query(Person).all()
                     for n in (p.stage_name, p.full_name) if n}
            for (autor,) in db.query(InterpretationSource.author).distinct().all():
                if (autor and len(autor.strip()) >= 4 and _plano(autor) not in gente
                        and _plano(autor) not in medios):
                    nombres.append(autor.strip())
        except Exception:  # noqa: BLE001
            pass
    vistos, out = set(), []
    for n in nombres:
        k = _plano(n)
        # «Robe» puede ser autor de una entrevista: no es un editor externo.
        if k and k not in vistos and k not in ("robe", "roberto iniesta"):
            vistos.add(k)
            out.append(n)
    return out


def _busca(nombre: str, plano: str) -> bool:
    return bool(re.search(r"(?<![\w])" + re.escape(_plano(nombre)) + r"(?![\w])", plano))


def _culpa(frase: str, nombres: list[str]) -> str | None:
    """Qué hace que esta frase nombre a un editor externo, o None."""
    plano = _plano(frase)
    if any(e in plano for e in _EXENTAS):
        return None
    # Analistas, blogs y canales: nunca, aunque la frase cite a Robe («Juancares
    # explica que Robe dijo…» sigue siendo nombrar a Juancares).
    m = _FORMULAS.search(frase)
    if m:
        return m.group(0)
    for n in nombres:
        if _busca(n, plano):
            return n
    # Prensa: solo si la frase NO es Robe hablando.
    medio = next((m for m in _MEDIOS if _busca(m, plano)), None) or next(
        (m for m in _MEDIOS_MAYUS
         if re.search(r"(?<![\w])" + re.escape(m) + r"(?![\w])", frase)), None)
    if not medio:
        return None
    otro = _primer_hablante(frase)
    if otro:
        return f"{otro} en {medio} (solo se cita a Robe)"
    return None if _ROBE_HABLA.search(frase) else medio


def fuentes_nombradas(texto: str, nombres: list[str] | None = None) -> list[tuple[str, str]]:
    """[(frase, lo que la delata)] de cada frase que nombra a un editor externo."""
    nombres = nombres if nombres is not None else nombres_de_fuentes()
    out = []
    for linea in (texto or "").split("\n"):
        if linea.lstrip().startswith("#"):
            continue
        # Un enlace no es mención: el texto del enlace sí lo es, la URL no.
        sin_urls = re.sub(r"\]\(x*\)", "]", _enmascarar(linea))
        for frase in _FRASE.findall(sin_urls):
            culpa = _culpa(frase, nombres)
            if culpa:
                out.append((frase.strip(), culpa))
    return out


def metatexto(texto: str) -> list[str]:
    return [f.strip() for linea in (texto or "").split("\n")
            if not linea.lstrip().startswith("#")
            for f in _FRASE.findall(linea) if _METATEXTO.search(f)]


def _enmascarar(linea: str) -> str:
    """La misma línea con las URLs de los enlaces tapadas por caracteres del mismo
    largo: así el troceo por frases no corta en el punto de «entreinteriores.com» y
    las posiciones siguen valiendo sobre el original."""
    linea = re.sub(r"\]\(([^)]*)\)", lambda m: "](" + "x" * len(m.group(1)) + ")", linea)
    return re.sub(r"https?://\S+", lambda m: "x" * len(m.group(0)), linea)


def _unidades(linea: str) -> list[tuple[int, int]]:
    """Las frases de la línea, sin partir nunca una cita: si una frase abre «…» y la
    cierra otra, van juntas. Medido el 19-11-2026: al quitar «Robe contó a X: «Pero no
    solo cambia eso.», el resto de la cita quedaba suelto, en boca del narrador."""
    out: list[tuple[int, int]] = []
    abierta = 0
    for m in _FRASE.finditer(linea):
        trozo = m.group(0)
        if abierta > 0 and out:
            out[-1] = (out[-1][0], m.end())
        else:
            out.append((m.start(), m.end()))
        abierta = max(0, abierta + trozo.count("«") - trozo.count("»"))
    return out


def limpiar(texto: str, nombres: list[str] | None = None) -> tuple[str, list[str]]:
    """Quita las frases que nombran fuentes o hablan del proceso.

    Devuelve (texto, frases quitadas). Los headings no se tocan, y se quita SOLO la
    frase culpable: la primera versión, cuando un párrafo llevaba un enlace, lo
    evaluaba entero y una frase mala se llevaba por delante las buenas.
    """
    nombres = nombres if nombres is not None else nombres_de_fuentes()
    quitadas: list[str] = []
    lineas = []
    for linea in (texto or "").split("\n"):
        if linea.lstrip().startswith("#") or not linea.strip():
            lineas.append(linea)
            continue
        mascara = _enmascarar(linea)
        buenas = []
        for ini, fin in _unidades(mascara):
            original = linea[ini:fin]
            evaluable = re.sub(r"\]\(x*\)", "]", mascara[ini:fin])
            if _METATEXTO.search(evaluable) or _culpa(evaluable, nombres):
                quitadas.append(original.strip())
            else:
                buenas.append(original)
        lineas.append("".join(buenas).strip())
    limpio = re.sub(r"\n{3,}", "\n\n", "\n".join(lineas)).strip()
    return limpio, quitadas


# Frases con las que un texto admite no saber. Vivían solo en `augment_deep`
# (06-2026: «Miembros de Los Niños de los Ojos Rojos» decía dentro «no se detalla
# los nombres»). El 10-11-2026 aparecieron en las fichas nuevas de `generate_deep` y
# en un borrador del blog: «No hay información sobre otras bandas…», «El material no
# detalla el programa…». Una frase que confiesa no saber no informa a nadie.
CONFESIONES = (
    "no se detalla", "no se especifica", "no hay confirmación", "no hay constancia",
    "no se conocen", "se desconoce", "no está documentado", "no se menciona",
    "no se dispone", "no hay información", "no se ha confirmado", "sin confirmación",
    "no se precisa", "no consta", "no se sabe", "no hay datos",
    "no detalla", "no precisa", "no documenta", "no aporta", "no concreta",
    "no establecen ninguna relación", "no establece ninguna relación",
    "resultados de búsqueda", "no está confirmado",
    # Aniversario de «Destrozares» (18-11-2026): «las fuentes no ofrecen análisis…».
    "las fuentes no ",
    # Reescrituras del 18-11-2026 (#417 y otras): hablar del material es hablar del
    # proceso, no del tema.
    "el material confirma", "el material no ", "el material disponible", "el material sitúa",
    "el material indica", "no dejó una explicación documentada",
    "no una interpretación confirmada por robe",
    # Análisis de canción (01-12-2026, #505, #576, #595): el juez los tumbó por «enumerar
    # lo que la letra no aclara» y «cautela repetida». Es narrar lo que falta.
    "la letra no aclara", "la letra no explica", "la letra no identifica",
    "la letra no dice", "la canción no aclara", "la canción no explica",
    # Las variantes que siguieron colándose (medición del 16-12-2026, 8 análisis; el juez
    # las cita como «cautelas repetidas que restan desarrollo»). Literales de los textos.
    "no bastan para atribuir", "no bastan para afirmar", "no basta para atribuir",
    "no basta para afirmar", "no permite afirmar", "no permiten afirmar",
    "no permite atribuir", "no permiten atribuir", "no es un sentido confirmado",
    "sin ofrecer una explicación", "no especifican quién", "no especifica quién",
    "no aclara el origen", "pero no explica qué",
    # Noticias (02-12-2026, #567): «La noticia no explica la elección de esos títulos ni
    # informa de que el Ayuntamiento haya aprobado la propuesta». Contar lo que la fuente
    # no dice es lo mismo con otro sujeto.
    "la noticia no ", "el artículo no ", "la información no ", "la nota no ",
)
_CITA = re.compile(r"«[^»]*»|\"[^\"]*\"")


def confiesa(frase: str) -> str | None:
    """La fórmula de confesión de la frase, sin contar lo que va entre comillas
    (un verso o una cita literal pueden decir «no se sabe» sin ser metatexto)."""
    fuera = _CITA.sub(" ", (frase or "")).lower()
    return next((c for c in CONFESIONES if c in fuera), None)


def quitar_confesiones(texto: str) -> tuple[str, list[str]]:
    """Quita las frases que confiesan no saber y las secciones que se quedan vacías.

    Determinista y frase a frase, como `limpiar`: un párrafo con una frase mala no
    se lleva las buenas. Un heading cuya sección queda sin texto se quita con ella:
    una sección que promete y se desdice es peor que no tenerla.
    """
    quitadas: list[str] = []
    lineas: list[str] = []
    for linea in (texto or "").split("\n"):
        if linea.lstrip().startswith("#") or not linea.strip():
            lineas.append(linea)
            continue
        mascara = _enmascarar(linea)
        buenas = []
        for ini, fin in _unidades(mascara):
            original = linea[ini:fin]
            if confiesa(original):
                quitadas.append(original.strip())
            else:
                buenas.append(original)
        lineas.append("".join(buenas).strip())
    # Secciones vacías: heading seguido solo de líneas en blanco hasta el siguiente.
    salida: list[str] = []
    i = 0
    while i < len(lineas):
        linea = lineas[i]
        if re.match(r"^#{2,4}\s", linea):
            j = i + 1
            while j < len(lineas) and not lineas[j].strip():
                j += 1
            if j >= len(lineas) or re.match(r"^#{1,4}\s", lineas[j]):
                if quitadas:  # solo se quita lo que vació esta limpieza
                    quitadas.append(linea.strip())
                    i = j
                    continue
        salida.append(linea)
        i += 1
    limpio = re.sub(r"\n{3,}", "\n\n", "\n".join(salida)).strip()
    return limpio, quitadas


def quitar_metatexto(texto: str) -> tuple[str, list[str]]:
    """Solo el metatexto (sin tocar menciones). Para el texto que no es corpus."""
    return limpiar(texto, nombres=[]) if _METATEXTO.search(texto or "") else (
        (texto or "").strip(), [])
