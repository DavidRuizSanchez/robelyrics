"""Guardia determinista de CITAS DE LETRA (anti-alucinación de versos).

Motivo (incidente 2026-07): se publicó un post que atribuía a "So payaso" el
verso «Si te vas, te voy a colgar de las piernas…» y a "Salir" «…quisiera que el
alma me saliera de su escondite» — versos que NO existen en ninguna canción del
corpus. El `fact_check` de la casa descarta por diseño las citas entre comillas
(no las verifica), así que un verso inventado pasa todos los gates.

Este módulo cierra ese agujero: extrae cada cita entrecomillada presentada como
LETRA de una canción y comprueba, de forma DETERMINISTA (sin LLM), que exista de
verdad en la letra real (`songs.lyrics_clean` / `lines.text`).

Filosofía anti-FALSOS-POSITIVOS (crítica): un verso REAL no puede bloquearse por
una coma, un acento, un apócope castizo ("descolorío'"), un singular/plural o un
signo de puntuación. Por eso el match es tolerante (normalización agresiva +
fuzzy por ventana) y los umbrales son por tramos, NO binarios:

  - coincidencia alta  → OK (pasa).
  - coincidencia media → a REVISIÓN humana (nunca auto-bloqueo).
  - coincidencia nula  → BLOQUEO por fabricación (inequívocamente inventado).

El bloqueo duro se reserva a lo que no tiene solapamiento real con la letra. Las
canciones sin letra en el corpus (Pedrá, Por la boca vive el pez — Genius roto)
no admiten cita literal: se bloquean salvo que el verso esté curado a mano en
`data/external_verses.yaml`.
"""
from __future__ import annotations

import difflib
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from app.services.link_policy import ANCHOR

logger = logging.getLogger(__name__)

# Umbrales del matcher fuzzy (calibrados con letras reales del corpus).
_OK_RATIO = 0.86        # >= → el verso existe en la canción
_REVIEW_RATIO = 0.66    # [review, ok) → zona gris → revisión humana
# < _REVIEW_RATIO → no está en esa letra

_MIN_QUOTE_WORDS = 3    # citas más cortas (títulos, énfasis) no se tratan como verso
_ATTRIB_WINDOW = 420    # chars antes de la cita donde buscar la canción atribuida

# Indica que lo entrecomillado es una LETRA aunque no haya título justo al lado.
_LYRIC_HINT = re.compile(
    r"\b(canta|cantaba|verso|versos|letra|estribillo|reza la (?:letra|cancion)|"
    r"dice (?:la|el) (?:cancion|tema|estribillo)|en la cancion|"
    r"(?:cancion|tema|estribillo|letra) (?:dice|decia|cuenta|reza))\b",
    re.IGNORECASE,
)

_QUOTES = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "«": '"', "»": '"'})

Status = Literal["ok", "fabricated", "misattributed", "no_lyrics", "review"]


# --------------------------------------------------------------------------- #
# Normalización tolerante (núcleo puro, testeable sin BD)
# --------------------------------------------------------------------------- #
def _strip_accents(s: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", s or "")
        if unicodedata.category(c) != "Mn"
    )


def normalize(s: str) -> str:
    """Minúsculas, sin acentos, sin puntuación NI apóstrofos (los apócopes
    castizos "pa'"/"na'"/"descolorío'" quedan como "pa"/"na"/"descolorio"),
    espacios colapsados. Ambos lados de la comparación se normalizan igual, así
    que comas, saltos de verso, mayúsculas y tildes dejan de importar."""
    s = _strip_accents((s or "").translate(_QUOTES)).lower()
    s = re.sub(r"[^a-z0-9ñ ]+", " ", s)   # puntuación y apóstrofos → espacio
    return re.sub(r"\s+", " ", s).strip()


def best_ratio(quote_norm: str, lyrics_norm: str) -> float:
    """Mejor solapamiento del verso citado dentro de una letra (ambos ya
    normalizados). 1.0 si la cita es subcadena literal de la letra (tolerante a
    puntuación/acentos por la normalización); si no, fuzzy por ventana deslizante
    de tokens para absorber apócopes, plurales y fragmentos parciales."""
    if not quote_norm or not lyrics_norm:
        return 0.0
    if quote_norm in lyrics_norm:
        return 1.0
    q_tokens = quote_norm.split()
    l_tokens = lyrics_norm.split()
    if not q_tokens or not l_tokens:
        return 0.0
    n = len(q_tokens)
    best = 0.0
    matcher = difflib.SequenceMatcher(None, quote_norm, "")
    matcher.set_seq1(quote_norm)
    # Ventanas de tamaño n-1..n+1 para tolerar una palabra de más/menos (elisión).
    # Contra una línea más corta que la cita, las tres ventanas son la línea
    # entera: se mide una vez (mismo resultado, un tercio del trabajo).
    vistas: set[str] = set()
    for win in (n, n + 1, max(1, n - 1)):
        upper = len(l_tokens) - win + 1
        if upper < 1:
            upper = 1
        for i in range(0, upper):
            cand = " ".join(l_tokens[i:i + win])
            if cand in vistas:
                continue
            vistas.add(cand)
            matcher.set_seq2(cand)
            # quick_ratio es una cota superior barata: si ni así llega, no calcula ratio.
            if matcher.quick_ratio() <= best:
                continue
            r = matcher.ratio()
            if r > best:
                best = r
                if best >= 0.999:
                    return best
    return best


# --------------------------------------------------------------------------- #
# Tipos de resultado
# --------------------------------------------------------------------------- #
@dataclass
class LyricVerdict:
    quote: str                      # cita tal como aparece en el texto
    status: Status
    attributed_song: str | None = None   # canción a la que el texto se lo atribuye
    matched_song: str | None = None       # canción cuya letra SÍ contiene el verso
    matched_album: str | None = None
    matched_year: int | None = None
    ratio: float = 0.0
    reason: str = ""

    @property
    def is_blocking(self) -> bool:
        return self.status in ("fabricated", "no_lyrics")

    @property
    def needs_review(self) -> bool:
        return self.status in ("misattributed", "review")


@dataclass
class LyricGuardReport:
    verdicts: list[LyricVerdict] = field(default_factory=list)

    @property
    def blocking(self) -> list[LyricVerdict]:
        """Versos inequívocamente inventados o citas de canciones sin letra
        verificable. NO se publican JAMÁS (ni con force_publish)."""
        return [v for v in self.verdicts if v.is_blocking]

    @property
    def to_review(self) -> list[LyricVerdict]:
        """Zona gris / posible misatribución: a revisión humana, no auto-publica."""
        return [v for v in self.verdicts if v.needs_review]

    @property
    def is_clean(self) -> bool:
        return not self.blocking and not self.to_review

    def summary(self) -> str:
        return (f"{len(self.verdicts)} citas de letra · "
                f"{len(self.blocking)} bloqueantes · {len(self.to_review)} a revisar")


# --------------------------------------------------------------------------- #
# Extracción de citas y de la canción atribuida
# --------------------------------------------------------------------------- #
def _unwrap_md_links(s: str) -> str:
    """`[texto](url)` → `texto`. Un enlace markdown con el TÍTULO de una canción
    como ancla no es un verso citado; sin desenvolverlo, la URL contamina la
    comparación y produce falsos positivos."""
    return re.sub(r"\[(" + ANCHOR + r")\]\([^)]*\)", r"\1", s or "")


def _mask_link_urls(s: str) -> str:
    """Sustituye la URL de cada enlace markdown `](url)` por espacios de la MISMA
    longitud (preserva posiciones). Así los slugs de las URLs (p.ej.
    `/extremoduro/yo-minoria-absoluta/menamoro`) no se detectan como menciones de
    canción y no falsean la atribución del verso a la 'canción más cercana'."""
    return re.sub(r"\]\(([^)\n]*)\)", lambda m: "](" + " " * len(m.group(1)) + ")", s or "")


def extract_quotes(body_md: str) -> list[tuple[str, int]]:
    """Devuelve [(texto_cita, posición_inicio)] de todo lo entrecomillado con
    comillas dobles/guillemets y de los blockquotes markdown. Ignora comillas
    simples (colisionan con apóstrofos). Desenvuelve enlaces markdown del texto
    citado para no confundir un título enlazado con un verso."""
    body = (body_md or "").translate(_QUOTES)
    out: list[tuple[str, int]] = []
    for m in re.finditer(r'"([^"\n]{3,300})"', body):
        out.append((_unwrap_md_links(m.group(1)).strip(), m.start()))
    # Blockquotes: líneas que empiezan por '>' (se citan versos así a menudo).
    for m in re.finditer(r'(?m)^>\s?(.+)$', body):
        out.append((_unwrap_md_links(m.group(1)).strip(), m.start()))
    return out


def _title_occurrences(body_norm: str, titles_norm: list[str]) -> list[tuple[int, str]]:
    """Posiciones (en el body NORMALIZADO) de cada título de canción mencionado.
    Se buscan del más largo al más corto para no casar un título dentro de otro."""
    occ: list[tuple[int, str]] = []
    for t in sorted(titles_norm, key=len, reverse=True):
        if len(t) < 3:
            continue
        for m in re.finditer(r'(?<![a-z0-9ñ])' + re.escape(t) + r'(?![a-z0-9ñ])', body_norm):
            occ.append((m.start(), t))
    return occ


_ALBUM_WORD = re.compile(r"(?:^|\s)(?:disco|album|lp|ep|elepe)\s$")
_CITA_PREVIA = re.compile(r"«[^«»\n]*»|\"[^\"\n]*\"|“[^”\n]*”")
_FIN_DE_FRASE = re.compile(r"[.!?…](?=\s)|\n")


def _es_declaracion(antes: str) -> bool:
    """¿La frase que abre la cita la presenta como algo que alguien DIJO?"""
    frase = _CITA_PREVIA.sub(" X ", antes or "")
    cortes = list(_FIN_DE_FRASE.finditer(frase))
    if cortes:
        frase = frase[cortes[-1].end():]
    return bool(_DECLARACION.search(frase)) and not _LYRIC_HINT.search(normalize(frase))


# Lo entrecomillado es lo que alguien DIJO (verbo de habla justo antes de abrir la
# cita): «Robe explicó que «el violín es otro instrumento más»». Medido el 18-11-2026
# en el aniversario de «Destrozares»: dos declaraciones de Robe salían como versos
# «inventados» de la canción homónima, mencionada unas líneas antes.
_DECLARACION = re.compile(
    # Solo pasados de persona: «dice», «cuenta» o «explica» valen también para una
    # canción («la canción dice: …») y abrirían un hueco a un verso inventado.
    r"\b(?:dijo|explicó|contó|declaró|respondió|afirmó|"
    r"comentó|reconoció|aseguró|añadió|señaló|confesó|resumió|vinculó|apuntó|"
    r"recordó|insistió|admitió|comparó|matizó|precisó|sostuvo|opinó|aclaró|"
    r"relató|detalló|bromeó|zanjó|defendió|explicaba|remitió)\b",
    re.IGNORECASE,
)
_MD_LINK = re.compile(r"\[(" + ANCHOR + r")\]\(([^)\n]*)\)")


def _album_mention_spans(body_md: str, body_norm: str, orig_to_norm: dict[int, int],
                         albums_norm: list[str]) -> list[tuple[int, int]]:
    """Tramos (en el body NORMALIZADO) donde lo que se nombra es un DISCO.

    «Destrozares» es canción y disco a la vez: sin esto, el título del disco
    («Destrozares, Canciones para el Final de los Tiempos»), «el disco
    Destrozares» o un enlace a `/robe/destrozares` contaban como atribución a la
    CANCIÓN, y un verso bien citado de «Donde se rompen las olas» salía como
    misatribuido (post #51, 09-10-2026). Aquí van dos señales del propio texto;
    la tercera («disco/álbum» justo delante) la mira `_is_album_mention`:

    - el título COMPLETO del disco cuando NO es también título de canción (si
      lo es, «Agila» a secas sigue siendo ambiguo y no se descarta);
    - el ancla de un enlace de DOS segmentos (`/artista/disco`): una canción
      tiene tres. Mismo criterio que `sensitive_topics._discos_enlazados`.
    """
    spans: list[tuple[int, int]] = []
    for a in sorted(set(albums_norm), key=len, reverse=True):
        if len(a) < 3:
            continue
        for m in re.finditer(r'(?<![a-z0-9ñ])' + re.escape(a) + r'(?![a-z0-9ñ])', body_norm):
            spans.append((m.start(), m.end()))
    for m in _MD_LINK.finditer(body_md or ""):
        ruta = [x for x in m.group(2).split("?")[0].split("#")[0].split("/") if x]
        if ruta and ruta[0].startswith("http"):   # absoluta: fuera esquema y dominio
            ruta = ruta[2:]
        if len(ruta) != 2:
            continue
        ini = next((orig_to_norm[i] for i in range(m.start(1), m.end(1)) if i in orig_to_norm), None)
        fin = next((orig_to_norm[i] for i in range(m.end(1) - 1, m.start(1) - 1, -1)
                    if i in orig_to_norm), None)
        if ini is not None and fin is not None:
            spans.append((ini, fin + 1))
    return spans


def _is_album_mention(pos: int, title: str, body_norm: str,
                      spans: list[tuple[int, int]]) -> bool:
    end = pos + len(title)
    if any(a <= pos and end <= b for a, b in spans):
        return True
    return bool(_ALBUM_WORD.search(body_norm[max(0, pos - 12):pos]))


def _norm_positions(body: str) -> tuple[str, list[int]]:
    """Body normalizado + mapa de posición-normalizada → posición-original, para
    poder relacionar la posición de una cita (original) con las menciones de
    título (normalizado)."""
    body = _strip_accents((body or "").translate(_QUOTES)).lower()
    out_chars: list[str] = []
    out_map: list[int] = []
    prev_space = False
    for i, ch in enumerate(body):
        c = ch if re.match(r"[a-z0-9ñ ]", ch) else " "
        if c == " ":
            if prev_space:
                continue
            prev_space = True
        else:
            prev_space = False
        out_chars.append(c)
        out_map.append(i)
    return "".join(out_chars).strip(), out_map


# --------------------------------------------------------------------------- #
# Verificación contra el corpus (DB-facing)
# --------------------------------------------------------------------------- #
@dataclass
class _SongLyrics:
    title: str
    album: str
    year: int
    lyrics_norm: str
    has_lyrics: bool
    tokens: frozenset = field(default_factory=frozenset)  # set de palabras (pre-filtro)
    # La letra sin lo que va entre paréntesis (vocalizaciones y coros). "" si no
    # cambia nada. Ver `sin_parentesis`.
    sin_coros: str = ""

    def __post_init__(self) -> None:
        if not self.tokens and self.lyrics_norm:
            self.tokens = frozenset(self.lyrics_norm.split())

    def ratio(self, quote_norm: str) -> float:
        """El mejor parecido de la cita con la letra, tal cual o sin sus paréntesis."""
        r = best_ratio(quote_norm, self.lyrics_norm)
        if r < 0.999 and self.sin_coros:
            r = max(r, best_ratio(quote_norm, self.sin_coros))
        return r


_PARENTESIS = re.compile(r"\([^()]*\)")


def sin_parentesis(lyrics: str) -> str:
    """La letra normalizada sin lo que va entre paréntesis, o "" si no tiene.

    En las letras, el paréntesis es una voz aparte: vocalizaciones («(Eh-eh-eh-eh,
    eh-ah)») o coros. Quien cita la voz principal se lo salta, y con el paréntesis en
    medio la cita no casaba: «Salgo desde nada / Y veo que algo me crece» es literal de
    «Poema sobrecogido» (líneas 28-29) y la guarda lo daba por parcial y lo mandaba a
    revisión (#505, medición del 16-12-2026). Es una versión MÁS, no la única: la cita
    que copia el coro sigue casando con la letra entera, y las palabras que quedan
    van en el orden en que se cantan."""
    if "(" not in (lyrics or ""):
        return ""
    return normalize(_PARENTESIS.sub(" ", lyrics))


def _overlap(q_tokens: set[str], song_tokens: frozenset) -> float:
    """Fracción de palabras DISTINTAS del verso presentes en la canción. Pre-filtro
    SEGURO: si el verso está de verdad en la letra, todas sus palabras están → 1.0
    (nunca poda un match real). Solo descarta canciones que no pueden contenerlo."""
    if not q_tokens:
        return 0.0
    return len(q_tokens & song_tokens) / len(q_tokens)


# --------------------------------------------------------------------------- #
# Completado de versos: expande un verso citado a la LÍNEA COMPLETA de la letra
# real, para que las citas nunca queden a medias (ni en el blog ni en Instagram).
# --------------------------------------------------------------------------- #
_COMPLETE_MIN_RATIO = 0.6   # parecido mínimo verso↔línea para considerarlo el mismo


def _load_song_lines(db) -> list[dict]:
    """Por canción: líneas (original + normalizada) y el set de palabras (pre-filtro)."""
    from sqlalchemy import select

    from app.db.models import Line, Song

    rows = db.execute(
        select(Song.id, Song.title, Line.text, Line.line_index)
        .join(Line, Line.song_id == Song.id)
        .order_by(Song.id, Line.line_index)
    ).all()
    by_song: dict[int, dict] = {}
    for sid, title, text, _idx in rows:
        s = by_song.setdefault(sid, {"title": title, "lines": []})
        s["lines"].append((text or "", normalize(text or "")))
    out: list[dict] = []
    for s in by_song.values():
        toks: set[str] = set()
        for _o, n in s["lines"]:
            toks.update(n.split())
        out.append({"title": s["title"], "lines": s["lines"], "tokens": frozenset(toks)})
    return out


def _best_complete_line(quote_norm: str, quote_tokens: set[str], song: dict) -> str | None:
    """Línea (o par de líneas consecutivas) de la canción que CONTIENE todas las
    palabras del verso citado y mejor casa con él. Devuelve el texto ORIGINAL
    completo, o None si ninguna línea lo contiene con parecido suficiente."""
    lines = song["lines"]
    best_txt, best_score = None, 0.0
    for i in range(len(lines)):
        for span in (1, 2):  # el verso puede abarcar 2 líneas
            if i + span > len(lines):
                continue
            group = lines[i:i + span]
            gnorm = " ".join(n for _o, n in group if n).strip()
            if not gnorm:
                continue
            gtok = set(gnorm.split())
            if not quote_tokens.issubset(gtok):  # todas las palabras del verso deben estar
                continue
            r = best_ratio(quote_norm, gnorm)
            if r > best_score:
                best_score = r
                best_txt = " / ".join(o.strip() for o, n in group if o.strip())
    return best_txt if best_txt and best_score >= _COMPLETE_MIN_RATIO else None


def complete_verses(db, body_md: str) -> str:
    """Expande cada verso citado (entre comillas) a la LÍNEA COMPLETA de la letra
    real cuando el citado sea un fragmento de ella. Determinista y conservador:
    solo toca la cita si UNA sola línea del corpus la completa sin ambigüedad."""
    if not body_md:
        return body_md
    songs = _load_song_lines(db)
    matches = list(re.finditer(r'["“«]([^"”»\n]{6,240})["”»]', body_md))
    if not matches:
        return body_md
    # Un TÍTULO entre comillas no es un verso citado. Sin esto, «Hoy al mundo renuncio»
    # se «completaba» a «Y no ver más que anuncios de mierda / Pero hoy al mundo
    # renuncio»: el tracklist del aniversario de «Destrozares» salió en versos y el juez
    # lo rechazó por eso (18-11-2026). Afectaba a todo post que nombrara canciones.
    titulos = {normalize(s["title"]) for s in songs if s.get("title")}
    try:
        from sqlalchemy import select as _select

        from app.db.models import Album as _Album
        titulos |= {normalize(t) for t in db.execute(_select(_Album.title)).scalars() if t}
    except Exception:  # noqa: BLE001
        pass
    body = body_md
    for m in reversed(matches):  # de atrás→delante para no invalidar posiciones
        inner = m.group(1).strip()
        qn = normalize(_unwrap_md_links(inner))
        qtok = set(qn.split())
        if len(qtok) < 3:
            continue
        if qn in titulos:
            continue
        completions = set()
        for s in songs:
            if not qtok.issubset(s["tokens"]):  # pre-filtro: todas las palabras en la canción
                continue
            c = _best_complete_line(qn, qtok, s)
            if c:
                completions.add(c)
        if len(completions) != 1:  # ninguno o ambiguo → no tocar (seguridad)
            continue
        full = completions.pop()
        if normalize(full) == qn:  # el verso ya está completo
            continue
        if len(full) > max(140, len(inner) * 3):  # evitar sobre-expansión
            continue
        body = body[:m.start(1)] + full + body[m.end(1):]
    return body


def _load_songs(db) -> list[_SongLyrics]:
    from sqlalchemy import select

    from app.db.models import Album, Song

    rows = db.execute(
        select(Song.title, Album.title, Album.year, Song.lyrics_clean)
        .join(Album, Song.album_id == Album.id)
    ).all()
    out: list[_SongLyrics] = []
    for title, album, year, lyrics in rows:
        ln = normalize(lyrics or "")
        out.append(_SongLyrics(
            title=title or "", album=album or "", year=int(year or 0),
            lyrics_norm=ln, has_lyrics=bool(ln), sin_coros=sin_parentesis(lyrics or ""),
        ))
    return out


_EXTERNAL_VERSES: list[str] | None = None


def _external_verses() -> list[str]:
    """Versos externos verificados a mano (colaboraciones fuera del corpus)."""
    global _EXTERNAL_VERSES
    if _EXTERNAL_VERSES is not None:
        return _EXTERNAL_VERSES
    verses: list[str] = []
    try:
        import yaml
        p = Path(__file__).resolve().parents[2] / "data" / "external_verses.yaml"
        if p.exists():
            data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            for item in (data.get("versos") or []):
                text = item.get("verso") if isinstance(item, dict) else str(item)
                if text:
                    verses.append(normalize(text))
    except Exception as exc:  # nunca romper el gate por el YAML
        logger.warning("no se pudo leer external_verses.yaml: %s", exc)
    _EXTERNAL_VERSES = verses
    return verses


def _in_external(quote_norm: str) -> bool:
    return any(best_ratio(quote_norm, v) >= _OK_RATIO or quote_norm in v
              for v in _external_verses())


_ABRE_TITULO = "«\"“[*_"


def _nombra_la_obra(body_md: str, pos: int | None) -> bool:
    """¿La mención en `pos` (posición en el texto ORIGINAL) nombra una obra y no es
    una frase corriente? Un título se escribe con mayúscula o entre comillas, cursiva o
    enlace. «la carrera arranca con…» en minúscula no es la canción «La carrera», y
    atribuía a ella un verso de «Correcaminos» (#490, 11-12-2026: retenida con 72-78)."""
    if pos is None or pos >= len(body_md):
        return True
    if body_md[pos].isupper():
        return True
    previo = body_md[:pos].rstrip()
    return bool(previo) and previo[-1] in _ABRE_TITULO


def check_lyrics(db, body_md: str) -> LyricGuardReport:
    """Verifica todas las citas de letra del cuerpo contra el corpus real.

    Determinista, sin LLM. Solo mira citas presentadas como VERSO de una canción
    (título de canción cercano o palabra-indicador tipo 'canta/verso/estribillo').
    Las citas de entrevistas/declaraciones (sin canción cercana) no son asunto de
    este guardia.

    No hay excepción por «la canción de la que va el post»: se probó el
    09-10-2026 y dejaba pasar «En "So payaso" canta: <verso de otra>» si el
    verso era de la canción del título. Una atribución explícita y falsa sigue
    siendo falsa aunque el post vaya de la canción correcta."""
    songs = _load_songs(db)
    by_title = {normalize(s.title): s for s in songs}
    titles_norm = list(by_title.keys())
    with_lyrics = [s for s in songs if s.has_lyrics]
    # Títulos (canción + álbum) para descartar citas que son NOMBRES de obra, no
    # versos ("Destrozares, Canciones para el Final de los Tiempos" es un disco).
    title_set = set(titles_norm) | {normalize(s.album) for s in songs if s.album}
    # Todos los discos, también los que no tienen filas `Song` propias (directos y
    # recopilatorios viven en `album_tracks`): «Bienvenidos al temporal» es un disco
    # y además un verso de «Puta humanidad», y citado como disco salía «misatribuido».
    try:
        from sqlalchemy import select as _select

        from app.db.models import Album as _Album
        title_set |= {normalize(t) for t in db.execute(_select(_Album.title)).scalars() if t}
    except Exception:  # noqa: BLE001 — sin la tabla, se sigue con lo de las canciones
        pass
    title_tok = {t: frozenset(t.split()) for t in title_set}

    # Para localizar menciones de canción usamos el body con las URLs de los
    # enlaces enmascaradas (mismo largo → posiciones intactas), de modo que un slug
    # dentro de una URL no cuente como mención y no falsee la atribución.
    body_norm, norm_map = _norm_positions(_mask_link_urls(body_md))
    # posición-original → índice en el body normalizado (para localizar menciones)
    orig_to_norm: dict[int, int] = {}
    for ni, oi in enumerate(norm_map):
        orig_to_norm.setdefault(oi, ni)
    album_spans = _album_mention_spans(
        body_md, body_norm, orig_to_norm,
        [a for a in {normalize(s.album) for s in songs if s.album} if a not in by_title])
    title_occ = [(p, t) for (p, t) in _title_occurrences(body_norm, titles_norm)
                 if not _is_album_mention(p, t, body_norm, album_spans)
                 and _nombra_la_obra(body_md, norm_map[p] if p < len(norm_map) else None)]

    report = LyricGuardReport()
    for quote, start in extract_quotes(body_md):
        # ¿Es lo que alguien DIJO? Se mira la FRASE en la que va la cita (desde el último
        # punto o salto de línea, con las citas anteriores neutralizadas): si trae un
        # verbo de habla y ninguna pista de letra («canta», «la canción dice»), es una
        # declaración. Un punto o un título en otra frase cortan (asesor, 18-11-2026);
        # una ventana fija de caracteres no bastaba («afirmó que…» a 90 caracteres,
        # «remitió… para explicar «Destrozares»: «…»»).
        es_declaracion = _es_declaracion(body_md[max(0, start - 240):start])
        q_norm = normalize(quote)
        q_words = q_norm.split()
        if len(q_words) < _MIN_QUOTE_WORDS:
            continue
        q_tokens = set(q_words)
        # ¿la cita es en realidad el TÍTULO de una obra (canción o disco)? Se está
        # citando el nombre, no un verso → no aplica. Exacto primero, luego fuzzy
        # solo sobre títulos con solapamiento de palabras (rápido).
        if q_norm in title_set or any(
            best_ratio(q_norm, t) >= 0.9
            for t, tk in title_tok.items() if _overlap(q_tokens, tk) >= 0.6
        ):
            continue

        # Canción atribuida: la mención de título más cercana ANTES de la cita.
        start_norm = orig_to_norm.get(start)
        if start_norm is None:
            # buscar la posición normalizada más próxima
            cand = [orig_to_norm[o] for o in orig_to_norm if o <= start]
            start_norm = max(cand) if cand else 0
        before = [(p, t) for (p, t) in title_occ if p <= start_norm]
        attributed = None
        if before:
            p, t = max(before, key=lambda x: x[0])
            # solo si está razonablemente cerca (misma frase/párrafo)
            approx_chars = start_norm - p
            if approx_chars <= _ATTRIB_WINDOW:
                attributed = t

        pre_context = body_md[max(0, start - _ATTRIB_WINDOW):start]
        is_lyricish = attributed is not None or bool(_LYRIC_HINT.search(pre_context))
        if not is_lyricish:
            continue  # cita no ligada a canción → no es asunto del guardia de letra
        # Una DECLARACIÓN («Robe explicó que «…»») no es un verso, aunque haya una
        # canción nombrada cerca. Solo se deja pasar si de verdad no es letra: si la
        # frase ES un verso de alguna canción, sigue el camino de siempre (una letra
        # presentada como declaración también hay que mirarla). Un parecido a medias no
        # basta: «lo que vemos alrededor» se parecía a un verso de «Destrozares».
        if es_declaracion and not any(
                _overlap(q_tokens, s.tokens) >= 0.5
                and s.ratio(q_norm) >= _OK_RATIO
                for s in with_lyrics):
            continue

        attr_song = by_title.get(attributed) if attributed else None

        # Canción atribuida SIN letra en el corpus → cita literal no verificable.
        #
        # OJO, falso positivo latente (medido el 24-09-2026, NO arreglado): este
        # `continue` se salta el barrido global de abajo, así que un verso que SÍ
        # está en el corpus —en la versión de estudio— se declara inverificable si
        # el texto lo atribuye a una fila sin letra. Hoy no puede pasar: las 153
        # canciones tienen letra. Pero el alta automática de discos crea canciones
        # vacías a propósito (`catalog_ingest`), así que llegará el día. El arreglo,
        # cuando haya un caso real que lo respalde: no cortar aquí, dejar que corra
        # el barrido y emitir `no_lyrics` solo si tampoco ahí aparece el verso —
        # eso verifica MÁS, no menos. No se toca a ciegas porque es una guarda dura.
        if attr_song is not None and not attr_song.has_lyrics:
            if _in_external(q_norm):
                report.verdicts.append(LyricVerdict(
                    quote=quote, status="ok", attributed_song=attr_song.title,
                    reason="verso externo verificado a mano"))
            else:
                report.verdicts.append(LyricVerdict(
                    quote=quote, status="no_lyrics", attributed_song=attr_song.title,
                    reason=(f"«{attr_song.title}» no tiene letra en el corpus; no se "
                            f"puede verificar la cita. Parafrasea en vez de entrecomillar.")))
            continue

        # Match contra la canción atribuida (si la tiene con letra).
        r_attr = 0.0
        if attr_song and _overlap(q_tokens, attr_song.tokens) >= 0.5:
            r_attr = attr_song.ratio(q_norm)
        if r_attr >= _OK_RATIO:
            report.verdicts.append(LyricVerdict(
                quote=quote, status="ok", attributed_song=attr_song.title,
                matched_song=attr_song.title, ratio=r_attr))
            continue

        # Barrido de todo el corpus: ¿de qué canción es realmente el verso?
        # Pre-filtro por solapamiento de palabras (SEGURO: si el verso está en una
        # canción, todas sus palabras están → no se poda) para no hacer el fuzzy
        # caro sobre las 144 canciones en cada cita.
        best_song: _SongLyrics | None = None
        best_r = 0.0
        for s in with_lyrics:
            if _overlap(q_tokens, s.tokens) < 0.5:
                continue
            r = s.ratio(q_norm)
            if r > best_r:
                best_r, best_song = r, s
                if best_r >= 0.999:
                    break

        if best_r >= _OK_RATIO:
            best_norm = normalize(best_song.title) if best_song else ""
            # ¿La canción CORRECTA está referenciada (nombrada o ENLAZADA) junto al
            # verso? El enlace interno la ancla aunque la 'mención más cercana' en
            # prosa apunte a otra: entonces NO es misatribución, está bien citada.
            near = normalize(body_md[max(0, start - 450):start + len(quote) + 450])
            referenced = bool(best_norm) and best_norm in near
            if attributed and best_song and best_norm != attributed \
                    and r_attr < _REVIEW_RATIO and not referenced:
                report.verdicts.append(LyricVerdict(
                    quote=quote, status="misattributed",
                    attributed_song=attr_song.title if attr_song else attributed,
                    matched_song=best_song.title, matched_album=best_song.album,
                    matched_year=best_song.year, ratio=best_r,
                    reason=(f"el verso es de «{best_song.title}» "
                            f"({best_song.album}, {best_song.year}), no de la canción citada")))
            else:
                report.verdicts.append(LyricVerdict(
                    quote=quote, status="ok",
                    attributed_song=attr_song.title if attr_song else None,
                    matched_song=best_song.title if best_song else None, ratio=best_r))
            continue

        if max(r_attr, best_r) >= _REVIEW_RATIO:
            report.verdicts.append(LyricVerdict(
                quote=quote, status="review",
                attributed_song=attr_song.title if attr_song else attributed,
                matched_song=best_song.title if best_song else None,
                ratio=max(r_attr, best_r),
                reason="coincidencia parcial con la letra; revisar a mano"))
            continue

        # Nada: ni la canción atribuida ni ninguna del corpus contiene el verso.
        report.verdicts.append(LyricVerdict(
            quote=quote, status="fabricated",
            attributed_song=attr_song.title if attr_song else attributed,
            ratio=max(r_attr, best_r),
            reason="el verso no aparece en la letra atribuida ni en ninguna canción del corpus"))

    return report
