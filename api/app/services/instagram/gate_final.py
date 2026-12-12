"""Última puerta antes de Instagram: nada sale sin pasar por aquí.

Existe por tres fallos que llegaron publicados en octubre y noviembre de 2026:

- **Texto del proceso.** El #487 y el #374 salieron con «Tramo 45-57s de «…»
  Momento: … Motivos: … Corte: pausa» en el caption: eran las notas internas del
  selector de clips, que vivían en el mismo campo (`summary`) que el texto
  publicable, y cuatro caminos de respaldo las publicaban tal cual.
- **Metatexto del modelo.** «El material disponible no confirma quién tocó…»
  (#472) o «no aporta su letra ni datos que permitan analizarla sin inventar»
  (#468): el redactor escribía la FALTA de material en vez de callarla.
- **El proceso parafraseado.** «seis segmentos seguidos sin voz» (#510), «en un
  tramo sin voz del tema» (#504): el modelo recibía los `Motivos` y los contaba.
  Esto lo arregla de raíz que el redactor no los reciba (ver `notas_internas`);
  aquí queda la red por si alguien vuelve a pasárselos.

Es determinista, sin red ni LLM, y persigue SINTAGMAS, no palabras: «error»
cazaría «antiterrorista» y «Te juzgarán sólo por tus errores», y «no consta» es
una frase legítima del estudio (#408, «de las que no consta que sonaran»). Los
captions reales que lo motivaron, buenos y malos, están congelados en
`app/tests/test_gate_final.py`: si una regla nueva tumba uno bueno, la regla
está mal.

Lo que bloquea no se publica: el item queda en `needs_human` con el motivo, y
`_publicable()` lo deja fuera de la cola hasta que una persona lo mire.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher

# Etiquetas literales de las notas del selector de clips y de la ingesta.
_ETIQUETAS_PROCESO = (
    r"\btramo\s+\d+(?:[.,]\d+)?\s*-\s*\d+",       # «Tramo 45-57s»
    r"(?:^|\n|\s)motivos?\s*:",
    r"(?:^|\n|\s)corte\s*:\s*(?:pausa|puntuacion|aproximada)",
    r"(?:^|\n|\s)momento\s*:\s*\w",
    r"transcripcion del tramo",
    r"(?:^|\n|\s)aviso\s*:",
    r"(?:^|\n|\s)verificado\s*:\s*en\s+\d",
    r"\(fuente\s*:\s*\w+\)",
    r"(?:^|\n)\s*canal\s*:",
    r"verso\s*\(de nuestra letra\)",
    r"medio profesional",
)

# Vocabulario del pipeline: nadie que escriba para un fan dice esto.
_VOCABULARIO_PIPELINE = (
    r"\bsegmentos?\s+(?:seguidos|sin voz|con voz)\b",
    r"\btramo\s+(?:sin voz|con una pausa|largo|de la cancion)\b",
    r"\bwhisper\b",
    r"\bdossier\b",
    r"\bprompt\b",
    r"\bno_speech",
    r"\[\s*hipotesis\s*\]",
    r"\{\s*\"",                                   # restos de JSON
    r"/api/",
    r"\bcorpus\b",
    r"\bpipeline\b",
)

# Fórmulas de «falta de material»: si no hay dato, no se menciona.
FORMULAS_FALTA_DE_MATERIAL = (
    r"\bel material (?:disponible|que hay|con el que)",
    r"\bmaterial disponible\b",
    # «el material» + cualquier cosa, salvo los usos legítimos de la palabra.
    # Al re-preparar la cola el 09-11-2026 el modelo parafraseó tres veces
    # seguidas: «El material no concreta…» (#281), «En el material de casa…» y
    # «El material sitúa…» (#424). Perseguir verbos no acaba nunca. Medido sobre
    # los 411 captions de prod: solo casa con los cinco que hablaban de nuestras
    # fuentes; «Este material inédito» (#226) y «Material defectuoso» (un disco)
    # quedan fuera por la lista blanca.
    r"\b(?:el|del|en el|nuestro|ese|este) material\b(?!\s+(?:defectuoso|inedito|original|"
    r"de archivo|grabado|audiovisual|nuevo|en directo))",
    r"\bmaterial de casa\b",
    r"\bno le cuelgo\b",
    r"\b(?:datos|historias|creditos|cosas) que no constan\b",
    r"\bno (?:me |nos )?consta(?:n)? (?:en el material|en nuestras fuentes)\b",
    r"\bsin inventar\b",
    r"\bno permite precisar\b",
    r"\bno aporta (?:datos|su letra|informacion)\b",
    r"\bno se dispone de\b",
    r"\bno (?:hay|tenemos) datos (?:verificables|suficientes)\b",
    r"\bno (?:podemos|se puede) confirmar\b",
)

_PATRONES = (
    # «TODO» va aparte y SIN re.I: con re.I casaba con «todo el universo de Robe»
    # y tumbaba 70 captions buenos en la primera calibración (09-11-2026).
    [("marca de trabajo pendiente", re.compile(r"\b(?:TODO|FIXME|XXX)\b"))]
    + [("texto interno del proceso", re.compile(p, re.I)) for p in _ETIQUETAS_PROCESO]
    + [("vocabulario del proceso", re.compile(p, re.I)) for p in _VOCABULARIO_PIPELINE]
    + [("metatexto de falta de material", re.compile(p, re.I))
       for p in FORMULAS_FALTA_DE_MATERIAL]
)


def _plano(texto: str) -> str:
    """Sin tildes, para que «Transcripción» y «Transcripcion» casen igual."""
    s = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in s if not unicodedata.combining(c))


def _fragmento(texto: str, m: re.Match) -> str:
    ini = max(0, m.start() - 30)
    return texto[ini:m.end() + 30].replace("\n", " ").strip()


@dataclass
class VeredictoGate:
    bloqueos: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.bloqueos

    @property
    def motivo(self) -> str:
        return "; ".join(self.bloqueos)[:1900]


def problemas_de_texto(texto: str, *, donde: str = "caption") -> list[str]:
    """Lo que en este texto delata el proceso. Lista vacía = limpio."""
    plano = _plano(texto)
    hallados: list[str] = []
    vistos: set[str] = set()
    for etiqueta, patron in _PATRONES:
        m = patron.search(plano)
        if m and patron.pattern not in vistos:
            vistos.add(patron.pattern)
            hallados.append(f"{donde}: {etiqueta} («{_fragmento(plano, m)}»)")
    return hallados


# --- Coherencia de un clip de directo ------------------------------------------------

_ATRIBUCION_A_GRUPO = re.compile(
    r"\bextremoduro\s+(?:la|lo|las|los)?\s*(?:toco|tocaron|interpreto|interpretaron|"
    r"canto|cantaron)\b",
    re.I,
)
_ATRIBUCION_A_ROBE = re.compile(
    r"\brobe\s+(?:la|lo|las|los)?\s*(?:toco|interpreto|canto)\b", re.I
)


def interprete_del_video(video_title: str, channel_title: str = "") -> str | None:
    """Quién toca en el concierto, según lo que declara el propio vídeo.

    Un directo de Robe en solitario NO es de Extremoduro aunque toque canciones
    de Extremoduro: el #504 decía «Extremoduro la tocó en Vigo el 9 de noviembre
    de 2024», cinco años después de la despedida, porque el texto heredaba el
    artista de la canción original. Si el título nombra a los dos, o a ninguno,
    no se sabe, y entonces el gate no afirma nada (devuelve None).
    """
    t = _plano(video_title).lower()
    robe = bool(re.search(r"\brobe\b", t))
    extremo = "extremoduro" in t
    if robe and not extremo:
        return "Robe"
    if extremo and not robe:
        return "Extremoduro"
    # «ROBE "Concierto Completo" … #robe #extremoduro»: los hashtags no cuentan.
    sin_tags = re.sub(r"#\w+", " ", t)
    robe = bool(re.search(r"\brobe\b", sin_tags))
    extremo = "extremoduro" in sin_tags
    if robe and not extremo:
        return "Robe"
    if extremo and not robe:
        return "Extremoduro"
    return None


# Un tramo instrumental no dice quién lo toca ni con qué. Publicado: «Robe toca el solo de
# "Nana cruel"», «Ahí manda la guitarra» y el rótulo «¡Qué manos!» (20-11-2026). En esos
# conciertos hay guitarras, violín y saxo, y el vídeo de un fan no dice quién es quién.
_QUIEN_TOCA_EL_SOLO = re.compile(
    r"\btoca(?:n|ba|ban)? (?:el|un|su) solo\b|\bsolo de (?:guitarra|viol[ií]n|saxo|bajo|"
    r"bater[ií]a|teclado|piano)\b|\b(?:manda|habla|llora|canta) la guitarra\b"
    r"|\b(?:la|su|esa|una) guitarra\b|\bel viol[ií]n\b|\bel saxo\b|\bqu[eé] manos\b"
    r"|\b(?:los|sus|esos) dedos\b", re.I)
MOMENTOS_INSTRUMENTALES = ("solo", "final")


def problemas_de_clip(
    caption: str,
    *,
    interprete: str | None,
    titulos_permitidos: set[str],
    titulos_catalogo: set[str],
    instrumental: bool = False,
) -> list[str]:
    """El texto de un clip habla del clip, y de nada más.

    - Quien tocó es quien declara el vídeo.
    - Todo título del catálogo citado entre comillas es la canción del clip o su
      disco. En el #504 la pregunta de cierre citaba «Agila» y el título «La
      Carrera»: dos títulos de otra cosa en el mismo post.
    """
    plano = _plano(caption)
    hallados: list[str] = []
    if interprete == "Robe" and _ATRIBUCION_A_GRUPO.search(plano):
        hallados.append("clip: atribuye a Extremoduro un concierto de Robe")
    if interprete == "Extremoduro" and _ATRIBUCION_A_ROBE.search(plano):
        hallados.append("clip: atribuye a Robe en solitario un concierto de Extremoduro")

    if instrumental:
        m = _QUIEN_TOCA_EL_SOLO.search(plano)
        if m:
            hallados.append(f"clip: dice quién o qué instrumento toca («{m.group(0)}») y el "
                            "vídeo no lo dice")
        if "🎵" in (caption or ""):
            hallados.append("clip: lleva un verso, y en este tramo no se canta")

    permitidos = {_norm_titulo(t) for t in titulos_permitidos if t}
    catalogo = {_norm_titulo(t) for t in titulos_catalogo if t}
    for citado in re.findall(r"«([^»]{2,80})»", caption or ""):
        n = _norm_titulo(citado)
        if n in catalogo and n not in permitidos:
            hallados.append(f"clip: cita «{citado}», que no es la canción del clip ni su disco")
    return hallados


def _norm_titulo(t: str) -> str:
    s = _plano(t).lower()
    s = re.sub(r"\(.*?\)", " ", s)          # «La carrera (En Directo)» → «la carrera»
    return re.sub(r"[^a-z0-9ñ]+", " ", s).strip()


# Un título citado que se PARECE a uno del catálogo sin serlo es un título mal
# escrito. El 11-12-2026 salió en una slide del carrusel del aniversario
# «Se nos lleva el viento» por «Se nos lleva el aire», y nadie miraba los títulos
# de un post que no fuera un clip. Una slide va quemada en la imagen: publicada,
# no se corrige.
PARECIDO_TITULO = 0.8
MIN_TITULO = 6


def titulos_deformados(texto: str, titulos: set[str], versos: set[str] = frozenset(),
                       *, donde: str = "texto") -> list[str]:
    """«X» entre comillas que casi es un título del catálogo («Y»): bloqueo.

    `titulos` y `versos` ya normalizados con `_norm_titulo`. Lo que sale entero en un
    verso no se juzga: los captions citan versos entre «», y «que se me lleva el aire»
    es un verso de «El hombre pájaro», no el disco mal escrito.
    """
    hallados: list[str] = []
    for citado in re.findall(r"«([^»]{2,120})»", texto or ""):
        n = _norm_titulo(citado)
        if len(n) < MIN_TITULO or n in titulos:
            continue
        if any(n in v for v in versos):
            continue
        for t in titulos:
            if len(t) >= MIN_TITULO and SequenceMatcher(None, n, t).ratio() >= PARECIDO_TITULO:
                hallados.append(f"{donde}: cita «{citado}», que parece un título mal escrito "
                                f"(¿«{t}»?)")
                break
    return hallados


def discos_del_video(video_title: str, albumes: set[str], canciones: set[str]) -> set[str]:
    """Los discos que nombra el título del propio vídeo.

    «ROBE | Mayéutica | En Directo | Concierto Completo | Alicante 23/09/2022» es un
    concierto de la gira de ese disco: decir «Mayéutica» en el texto no es citar otra
    cosa (23-11-2026, el gate lo rechazaba). Un título que también es canción («Deltoya»,
    «Pedrá», «Agila») no cuenta: ahí no se sabe si el vídeo nombra el disco o la canción,
    y dar por buena la canción equivocada es el fallo del #504.
    """
    titulo = f" {_norm_titulo(video_title or '')} "
    de_cancion = {_norm_titulo(c) for c in canciones if c}
    hallados: set[str] = set()
    for album in albumes:
        n = _norm_titulo(album or "")
        if n and n not in de_cancion and f" {n} " in titulo:
            hallados.add(album)
    return hallados


# --- La formación: quién tocaba en cada disco ---------------------------------------
#
# El 29-09-2026 salió el #297: «"Quemando tus recuerdos" · Somos unos animales (1991).
# La canción se grabó con Miguel Ferreras al bajo». Ferreras entró en 1993; en 1991 el
# bajista era el Sucio. Antes (10-10) una slide puso a Uoho en «Deltoya» (1992), y Uoho
# entra en 1996. Nada cotejaba quién toca con las fechas de `band_memberships`.
#
# Solo se juzga a quien tiene pertenencia con ese artista: un colaborador («Rosendo a
# la guitarra en "Perro callejero"») no tiene fechas contra las que comparar.

@dataclass(frozen=True)
class Pertenencia:
    nombres: tuple[str, ...]     # formas planas y en minúscula: «miguel ferreras»
    artista: str                 # «extremoduro» | «robe»
    desde: int
    hasta: int


@dataclass(frozen=True)
class Disco:
    titulo: str                  # forma plana: «somos unos animales»
    artista: str
    anio: int
    invitados: frozenset = frozenset()   # nombres planos de quien tocó sin ser miembro


# Tocar o grabar: sitúa a alguien en un disco.
_TOCA = re.compile(
    r"\b(?:al|a la)\s+(?:bajo|bateria|guitarra|voz|teclados?|saxo|saxofon|violin|piano)\b"
    r"|\b(?:toco|tocaba|tocaban|grabo|grabaron|se grabo con|grabada con|formacion|"
    r"integraba|integraban|formaba parte)\b"
)
# El oficio: «es un bajista» describe a alguien, no lo sitúa en un disco. Solo cuenta
# si el disco está en la MISMA frase (#228: «Colino… es un bajista que…»).
_OFICIO = re.compile(
    r"\b(?:bajista|baterista|guitarrista|teclista|saxofonista|violinista)\b"
)
_ANIO = re.compile(r"\b(19[6-9]\d|20[0-4]\d)\b")


def era_a_anios(era: str | None, actual: bool = False) -> tuple[int, int] | None:
    """«1993-1994» → (1993, 1994); «1987» → (1987, 1987); sin años → None."""
    anios = [int(a) for a in _ANIO.findall(era or "")]
    if not anios:
        return None
    return min(anios), (9999 if actual and len(anios) == 1 else max(anios))


def _frases(plano: str) -> list[str]:
    return [f.strip() for f in re.split(r"(?<=[.!?])\s+|\n+", plano) if f.strip()]


def _contiene(frase: str, forma: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(forma)}(?![a-z0-9])", frase) is not None


def _cita_disco(texto: str, titulo: str) -> bool:
    """El disco citado COMO disco: «Agila», «Agila (1996)», «el disco Agila». Un título
    suelto no basta: «rock transgresivo» es también el nombre del estilo."""
    t = re.escape(titulo)
    return re.search(
        rf"[«\"“]{t}[»\"”]|(?<![a-z0-9]){t}\s*\((?:19|20)\d\d\)"
        rf"|\b(?:disco|album|elepe|lp|ep)\s+[«\"“]?{t}(?![a-z0-9])", texto) is not None


def formacion_falsa(texto: str, pertenencias: list[Pertenencia],
                    discos: list[Disco], *, donde: str = "caption") -> list[str]:
    """Frases que ponen a un músico en un disco o un año en que no estaba."""
    plano = _plano(texto).lower()
    frases = _frases(plano)
    # Contexto del texto entero: el disco de la cabecera («… · Somos unos animales (1991)»).
    en_texto = [d for d in discos if _cita_disco(plano, d.titulo)]
    contexto = en_texto[0] if len({(d.artista, d.anio) for d in en_texto}) == 1 else None
    hallados = []
    for frase in frases:
        toca, oficio = bool(_TOCA.search(frase)), bool(_OFICIO.search(frase))
        if not (toca or oficio):
            continue
        en_frase = [d for d in discos if _cita_disco(frase, d.titulo)]
        if len(en_frase) == 1:
            disco = en_frase[0]
        elif not en_frase and toca and contexto and _contiene(frase, contexto.artista):
            # El disco de la cabecera vale solo si la frase habla de ese grupo: «la
            # formación inicial incluyó a …» puede ser la de OTRO grupo (#228).
            disco = contexto
        else:
            continue   # sin disco citado no hay año fiable (un año suelto puede ser un nacimiento, #68)
        anio = disco.anio
        por_persona: dict[tuple[str, ...], list[Pertenencia]] = {}
        for p in pertenencias:
            if p.artista == disco.artista and any(_contiene(frase, n) for n in p.nombres):
                por_persona.setdefault(p.nombres, []).append(p)
        for nombres, ps in por_persona.items():
            if set(nombres) & disco.invitados:
                continue   # tocó como invitado, con fuente (data/formacion_invitados.yaml)
            if not any(p.desde <= anio <= p.hasta for p in ps):
                eras = ", ".join(f"{p.desde}-{p.hasta if p.hasta < 9999 else 'hoy'}" for p in ps)
                hallados.append(
                    f"{donde}: formación falsa: pone a «{nombres[0]}» en "
                    f"«{disco.titulo}» ({anio}), "
                    f"y estuvo en {eras} («{frase[:120]}»)")
    return hallados


def revisar(
    *,
    caption: str,
    slides: list[str] | None = None,
    rotulo: str = "",
    clip: dict | None = None,
    formacion: tuple[list[Pertenencia], list[Disco]] | None = None,
    titulos: tuple[set[str], set[str]] | None = None,
) -> VeredictoGate:
    """Veredicto sobre TODO lo que va a ver la gente.

    El primer comentario sale de la pregunta del caption (`community`), así que
    revisar el caption lo cubre. Las slides van quemadas en la imagen y el rótulo
    en el vídeo: después de publicar no se pueden corregir, por eso se miran
    aunque ya las revisara el redactor.

    `clip`: {interprete, titulos_permitidos, titulos_catalogo} cuando es un clip
    de directo.
    """
    v = VeredictoGate()
    v.bloqueos += problemas_de_texto(caption, donde="caption")
    for i, s in enumerate(slides or []):
        v.bloqueos += problemas_de_texto(s, donde=f"slide {i + 1}")
    if rotulo:
        v.bloqueos += problemas_de_texto(rotulo, donde="rótulo del vídeo")
    if formacion:
        pertenencias, discos = formacion
        v.bloqueos += formacion_falsa(caption, pertenencias, discos, donde="caption")
        for i, s in enumerate(slides or []):
            v.bloqueos += formacion_falsa(s, pertenencias, discos, donde=f"slide {i + 1}")
        if rotulo:
            v.bloqueos += formacion_falsa(rotulo, pertenencias, discos, donde="rótulo del vídeo")
    if titulos:
        catalogo, versos = titulos
        v.bloqueos += titulos_deformados(caption, catalogo, versos, donde="caption")
        for i, s in enumerate(slides or []):
            v.bloqueos += titulos_deformados(s, catalogo, versos, donde=f"slide {i + 1}")
        if rotulo:
            v.bloqueos += titulos_deformados(rotulo, catalogo, versos, donde="rótulo del vídeo")
    if clip:
        v.bloqueos += problemas_de_clip(
            caption + ("\n" + rotulo if rotulo else ""),
            interprete=clip.get("interprete"),
            titulos_permitidos=set(clip.get("titulos_permitidos") or ()),
            titulos_catalogo=set(clip.get("titulos_catalogo") or ()),
            instrumental=bool(clip.get("instrumental")),
        )
    return v
