"""Validación factual del contenido generado (blog + SEO + auditoría).

Motivo: el LLM alucina hechos concretos (atribuyó "La vereda de la puerta de
atrás" al disco Agila de 1996 cuando es de "Yo, Minoría Absoluta" de 2002;
inventó un libro de Robe que no existe). Este módulo es la red de seguridad
TRANSVERSAL: extrae las afirmaciones factuales de alto riesgo de un texto, las
resuelve en CASCADA contra fuentes de verdad y corrige lo que esté mal.

Cascada de verdad (corta en cuanto un nivel confirma/refuta):
  1. BD (determinista, sin LLM): discografía (Song→Album→year/Artist) y libros
     (Book). Es la verdad canónica del catálogo. Aquí se caza el bug de "La
     vereda…": canción→álbum no coincide → refuted + valor correcto.
  2. Corpus: fan-content destilado + fuentes + digests de libros. Confirma;
     rara vez refuta.
  3. Web: `web_verify.verify_fact` (Wikipedia + Google + juez, ya cacheado).

Consumidores:
  - Blog (`scripts.blog.materialize_proposals`): gate pre-publicación.
  - SEO (`scripts.seo.common.call_llm`): puente opcional con `db`.
  - Auditoría retroactiva (`scripts.audit.fact_audit`): corrige lo ya publicado.

Filosofía heredada del proyecto: ante la duda, NO se confirma; mejor un dato
omitido que uno inventado. La corrección preserva voz, opinión, encabezados,
enlaces markdown y versos citados — solo toca el hecho no respaldado.
"""
from __future__ import annotations

import difflib
import json
import logging
import os
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Literal

from openai import OpenAI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.services.openai_chat import openai_chat_kwargs

logger = logging.getLogger(__name__)

ClaimType = Literal[
    "song_album",   # "X" pertenece al disco "Y"   (canónico en BD)
    "song_year",    # "X" es de 19XX/20XX          (canónico en BD)
    "album_year",   # disco "Y" salió en 20XX       (canónico en BD)
    "work_exists",  # existencia de una obra (libro/disco/canción/película)
    "person_fact",  # persona, formación, colaboración, premio
    "date_event",   # fecha de un evento (concierto, gira, fallecimiento)
    "other",        # cualquier otro hecho concreto verificable
]
Status = Literal["confirmed", "refuted", "unverifiable"]
Risk = Literal["high", "medium"]


# --------------------------------------------------------------------------- #
# Tipos
# --------------------------------------------------------------------------- #
@dataclass
class Claim:
    text: str                      # afirmación autocontenida tal como la entiende el LLM
    type: ClaimType
    quote: str = ""                # substring LITERAL del body que la ancla
    subject: str = ""              # entidad principal (canción/disco/persona/obra)
    object: str = ""               # valor afirmado (álbum/año/…)
    risk: Risk = "high"


@dataclass
class Verdict:
    claim: Claim
    status: Status
    correct_value: str | None = None   # valor canónico cuando refuted y hay reemplazo
    correct_year: str | None = None    # año canónico asociado (para song_album: año del álbum real)
    evidence: str = ""
    source: str = ""                   # "db" | "corpus" | "wikipedia" | "google" | ""


@dataclass
class FactCheckReport:
    verdicts: list[Verdict] = field(default_factory=list)
    # La extracción de afirmaciones falló (JSON cortado, red): NO es «no hay nada que
    # comprobar». Quien publica decide si eso para la pieza (18-11-2026: «Mayéutica» pasó
    # con una errata de nombre porque la extracción falló dos veces y salió vacía).
    extraccion_fallida: bool = False

    @property
    def is_clean(self) -> bool:
        """Limpio = nada que auto-corregir y nada que mandar a revisión."""
        return not self.autofixes and not self.to_review

    @property
    def autofixes(self) -> list[Verdict]:
        """SOLO contradicciones canónicas de BD (canción↔álbum↔año): verdad dura,
        determinista, cero falsos positivos. Es lo único que se auto-corrige
        in-place. La verificación web NUNCA auto-borra (genera falsos positivos
        sobre noticias); solo señala para revisión."""
        return [v for v in self.verdicts if v.status == "refuted" and v.source == "db"]

    @property
    def to_review(self) -> list[Verdict]:
        """Candidatos a revisión HUMANA detectados por la web (refutados o no
        verificables de alto riesgo). NO se tocan automáticamente."""
        return [v for v in self.verdicts if v.source == "web" and (
            v.status == "refuted"
            or (v.status == "unverifiable" and v.claim.risk == "high")
        )]

    @property
    def sin_comprobar(self) -> list[Verdict]:
        """Datos concretos (riesgo alto) que no se pudieron comprobar porque la búsqueda
        web falló. No mandan a revisión el día de publicar (una caída de DataForSEO no
        puede parar la cola entera), pero al PREPARAR un borrador sí paran: el 18-11-2026,
        con el buscador caído toda la tarde, pasó «grabado en El Cielo, Madrid», un estudio
        que no está en ninguna fuente (Wikipedia dice Estudio Uno y Tresnueces)."""
        return [v for v in self.verdicts if v.source == "sin_red" and v.claim.risk == "high"]

    @property
    def corrections(self) -> list[Verdict]:
        """Todo lo que rompe la limpieza (auto-corregible + a revisar)."""
        return self.autofixes + self.to_review

    def summary(self) -> str:
        n = len(self.verdicts)
        return (f"{n} afirmaciones · {len(self.autofixes)} a corregir · "
                f"{len(self.to_review)} a revisar")


# --------------------------------------------------------------------------- #
# Normalización (local, sin dependencias de otros módulos para evitar ciclos)
# --------------------------------------------------------------------------- #
def _strip_accents(s: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", s or "")
        if unicodedata.category(c) != "Mn"
    )


_QUOTES = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "«": '"', "»": '"'})


def _norm(s: str) -> str:
    """Minúsculas sin acentos, comillas normalizadas, artículo inicial fuera y
    espacios colapsados. Para casar títulos de forma robusta."""
    s = _strip_accents((s or "").translate(_QUOTES)).lower()
    s = s.strip().strip('"').strip("'").strip()
    s = re.sub(r'^(el|la|los|las)\s+', "", s)
    s = re.sub(r"[^a-z0-9ñ ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _title_matches(a: str, b: str) -> bool:
    """¿Dos títulos designan la misma obra? Tolera nombre corto vs largo con
    subtítulo: «Destrozares» ≡ «Destrozares, Canciones para el Final de los
    Tiempos» (uno es prefijo de palabras del otro). Evita refutar por usar el
    nombre coloquial de un disco."""
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    wa, wb = na.split(), nb.split()
    shorter, longer = (wa, wb) if len(wa) <= len(wb) else (wb, wa)
    return len(shorter) >= 1 and longer[:len(shorter)] == shorter


# Contexto de un año que NO es el de lanzamiento original (grabación, composición,
# reedición, remasterización, gira…): no debe usarse para refutar el año del disco
# ("grabado en 2019, lanzado en 2021"; "la reedición de Rock Transgresivo en 1994").
# Una canción puede publicarse ANTES que su disco (sencillo, adelanto): la BD solo sabe
# el año del disco y no puede refutar esa fecha. Medido el 11-12-2026: el día D iba a
# cambiar «"Ininteligible" se publicó el 27 de mayo de 2022» (cierto, y en los hechos
# de la propia pieza) por «…de 2023», el año de *Se nos lleva el aire*.
_ADELANTO_RE = re.compile(
    r"sencillo|single|adelanto|avance|anticip|primer tema|primera canci|"
    r"(?:vio|ver|vieron) la luz|\b\d{1,2} de (?:enero|febrero|marzo|abril|mayo|junio|julio|"
    r"agosto|septiembre|setiembre|octubre|noviembre|diciembre)\b",
    re.I,
)

_RECORDING_RE = re.compile(
    r"grab|compu|escrib|sesion|maquet|ensay|produc|mezcl|gest|"
    r"reedi|reedit|remaster|remasteriz|relanz|reissue|gira|directo|en vivo|aniversari",
    re.I,
)


# --------------------------------------------------------------------------- #
# Índice de catálogo (verdad dura de BD) — cacheable entre items en auditoría
# --------------------------------------------------------------------------- #
@dataclass
class _SongRef:
    album_title: str
    album_year: int
    artist: str
    kind: str  # studio|live|compilation|ep
    # Primera aparición canónica (la fija catalog_consensus en Song). Cuando está,
    # manda sobre el álbum/año de esta fila (evita que un recopilatorio enmascare
    # la verdad: caso "Amor castúo" atribuida a un disco en directo).
    original_album_slug: str | None = None
    original_year: int | None = None


@dataclass
class CatalogIndex:
    songs: dict[str, list[_SongRef]]   # norm(title) -> refs (puede haber versiones)
    albums: dict[str, int]             # norm(title) -> year
    album_titles: set[str]             # norm(title) presentes
    album_kind: dict[str, str]         # norm(title) -> kind (studio|live|compilation|ep)
    album_url: dict[str, str]          # norm(title) -> "/{artist_slug}/{album_slug}"
    album_display: dict[str, str]      # norm(title) -> título original (con signos)
    book_titles: set[str]              # norm(title) presentes

    def url_for_album(self, title: str) -> str | None:
        u = self.album_url.get(_norm(title))
        if u:
            return u
        for an, url in self.album_url.items():
            if _title_matches(title, an):
                return url
        return None

    def is_live_album(self, title: str) -> bool:
        """¿El álbum es en directo/recopilatorio? Una canción puede aparecer en
        él además de en su disco de estudio (relación 1→N que la BD no modela)."""
        kind = self.album_kind.get(_norm(title))
        if kind in ("live", "compilation"):
            return True
        for an, k in self.album_kind.items():
            if k in ("live", "compilation") and _title_matches(title, an):
                return True
        return False

    def _fuzzy_song_key(self, n: str) -> str | None:
        """Clave de canción más parecida al título normalizado `n` (difflib).
        Tolera variantes triviales del título que rompen el lookup exacto, p.ej.
        «Ama, ama y ensancha el alma» (2 «ama») vs la del catálogo «Ama, Ama, Ama
        y Ensancha el Alma» (3 «ama»). Umbral alto (0.9) para no confundir canciones
        distintas de título parecido."""
        if not n:
            return None
        best, bestr = None, 0.0
        for k in self.songs:
            r = difflib.SequenceMatcher(None, n, k).ratio()
            if r > bestr:
                best, bestr = k, r
        return best if bestr >= 0.9 else None

    def refs_for_song(self, title: str) -> list[_SongRef]:
        """Referencias de una canción: lookup exacto y, si falla, fuzzy tolerante."""
        refs = self.songs.get(_norm(title))
        if refs:
            return refs
        key = self._fuzzy_song_key(_norm(title))
        return self.songs.get(key, []) if key else []

    def album_for_song(self, title: str, artist: str | None = None) -> _SongRef | None:
        """Mejor referencia para una canción: prioriza la primera aparición canónica
        (Song.original_*), luego el álbum de estudio más antiguo. Si se pasa `artist`,
        NO mezcla proyectos (Robe solista vs Extremoduro) cuando hay homónimas."""
        refs = self.refs_for_song(title)
        if artist:
            an = _norm(artist)
            same = [r for r in refs if _norm(r.artist) == an]
            refs = same or refs
        if not refs:
            return None
        # 1) primera aparición canónica fijada por catalog_consensus
        canonical = [r for r in refs if r.original_year]
        if canonical:
            return sorted(canonical, key=lambda r: r.original_year)[0]
        # 2) álbum de estudio más antiguo
        studio = [r for r in refs if r.kind == "studio"]
        pool = studio or refs
        return sorted(pool, key=lambda r: r.album_year)[0]


def _base_song_title(title: str) -> str:
    """«Emparedado (Rock Transgresivo)» → «Emparedado».

    Quita SOLO un sufijo final entre paréntesis, que es como el catálogo
    distingue la misma canción en distintos discos. Los títulos cuyo paréntesis
    forma parte del nombre («Coda Flamenca (Otra Realidad)») también se indexan
    por su base, lo cual es inofensivo: se añade una entrada más al índice, y
    ambas siguen resolviendo al mismo disco.
    """
    t = (title or "").strip()
    if not t.endswith(")") or "(" not in t:
        return t
    base = t.rpartition("(")[0].strip()
    return base or t


def build_catalog_index(db: Session) -> CatalogIndex:
    """Construye el índice canción/álbum/libro desde BD. Una sola pasada."""
    from app.db.models import Album, Artist, Book, Song

    songs: dict[str, list[_SongRef]] = {}
    rows = db.execute(
        select(
            Song.title, Album.title, Album.year, Album.kind, Artist.name,
            Song.original_album_slug, Song.original_year,
        )
        .join(Album, Song.album_id == Album.id)
        .join(Artist, Album.artist_id == Artist.id)
    ).all()
    for song_title, album_title, year, kind, artist, orig_slug, orig_year in rows:
        ref = _SongRef(
            album_title or "", int(year or 0), artist or "", kind or "studio",
            original_album_slug=orig_slug, original_year=orig_year,
        )
        songs.setdefault(_norm(song_title), []).append(ref)
        # Una misma canción vive en varios discos y el catálogo las distingue con
        # un sufijo entre paréntesis: «Emparedado (Rock Transgresivo)»,
        # «Deltoya (En Directo)». Sin indexar TAMBIÉN por el título base, buscar
        # «Emparedado» solo encontraba una de sus apariciones, y afirmar que está
        # en el disco de la otra se refutaba como si fuese falso — corrigiendo un
        # texto correcto. Afecta a 32 de las 152 filas de canción (los dos discos
        # gemelos de 1990/1994 y las versiones en directo del «Iros todos…»).
        base = _norm(_base_song_title(song_title))
        if base and base != _norm(song_title):
            songs.setdefault(base, []).append(ref)

    albums: dict[str, int] = {}
    album_titles: set[str] = set()
    album_kind: dict[str, str] = {}
    album_url: dict[str, str] = {}
    album_display: dict[str, str] = {}
    for title, year, kind, aslug, artslug in db.execute(
        select(Album.title, Album.year, Album.kind, Album.slug, Artist.slug)
        .join(Artist, Album.artist_id == Artist.id)
    ).all():
        n = _norm(title)
        albums[n] = int(year or 0)
        album_titles.add(n)
        album_kind[n] = kind or "studio"
        album_display[n] = title or ""
        if aslug and artslug:
            album_url[n] = f"/{artslug}/{aslug}"

    book_titles = {_norm(t) for (t,) in db.execute(select(Book.title)).all()}

    return CatalogIndex(
        songs=songs, albums=albums, album_titles=album_titles,
        album_kind=album_kind, album_url=album_url, album_display=album_display,
        book_titles=book_titles,
    )


# --------------------------------------------------------------------------- #
# 1. Extracción de afirmaciones (LLM, structured output)
# --------------------------------------------------------------------------- #
_EXTRACT_SYS = (
    "Eres un extractor de AFIRMACIONES FACTUALES VERIFICABLES de un texto sobre "
    "Extremoduro y Robe (Roberto Iniesta). Te doy un ARTÍCULO en markdown y "
    "devuelves SOLO los hechos concretos y comprobables que afirma, NO la "
    "opinión ni la interpretación.\n\n"
    "INCLUYE solo hechos como: a qué disco pertenece una canción (song_album), "
    "el año de una canción (song_year) o de un disco (album_year), la existencia "
    "de una obra concreta —libro, disco, película, canción— (work_exists), datos "
    "de personas/formaciones/colaboraciones/premios (person_fact), fechas de "
    "eventos (date_event), u otros hechos concretos (other).\n\n"
    "IMPORTANTE sobre años: song_year/album_year se refieren SIEMPRE al año de "
    "LANZAMIENTO o publicación ('salió en', 'se publicó en', 'de 1996'). Un año "
    "de GRABACIÓN, composición, escritura o sesiones ('grabado en 2019') NO es "
    "song_year/album_year: si aparece, clasifícalo como 'other' o no lo incluyas. "
    "Usa el TÍTULO de la obra tal como aparece en el texto (no lo expandas).\n\n"
    "NO incluyas (deja fuera): opiniones, lecturas interpretativas, sensaciones, "
    "metáforas, valoraciones estéticas, frases poéticas, ni VERSOS o letras "
    "citados entre comillas o en blockquote. Si una frase no es un hecho que se "
    "pueda comprobar en una enciclopedia, NO la incluyas.\n\n"
    "Para cada afirmación devuelve: text (el hecho redactado de forma "
    "autocontenida), type (uno de los tipos), quote (un substring EXACTO y "
    "literal del artículo, copiado tal cual, que contiene el hecho — "
    "imprescindible, sin parafrasear), subject (la entidad principal: título de "
    "la canción/obra, nombre de la persona…), object (el valor afirmado: nombre "
    "del disco, año…), risk ('high' si es un dato muy concreto y comprometido "
    "—título de disco, año, existencia de una obra—, 'medium' si es secundario).\n"
    "Devuelve SOLO JSON: {\"claims\": [ {…}, … ]}. Si no hay hechos comprobables, "
    "{\"claims\": []}."
)


def _client() -> OpenAI:
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY no está configurado")
    return OpenAI(api_key=api_key)


class ExtraccionFallida(RuntimeError):
    """La extracción de afirmaciones no salió (tras reintentar)."""


def extract_claims(body_md: str, *, max_claims: int = 12, client: OpenAI | None = None,
                   cancion: str = "") -> list[Claim]:
    """Extrae hasta `max_claims` afirmaciones factuales del texto. Degrada a [].

    `cancion`: la canción de la que va la pieza (análisis de canción). Sin ella el
    extractor resolvía «la canción» por el título de la sección: «La canción ocupa la
    pista 11 de Agila», bajo «## En Agila», salía como «Agila ocupa la pista 11 de
    Agila» y se frenaba un dato correcto (#490, medición del 16-12-2026)."""
    if not body_md or not body_md.strip():
        return []
    contexto = (f"La pieza es un análisis de la canción «{cancion}». Cuando el texto dice "
                "«la canción», «el tema» o «la pista» sin nombrarla, es «" + cancion
                + "»: usa ese título como subject.\n\n") if cancion else ""
    data = None
    for intento in range(2):
        try:
            cli = client or _client()
            resp = cli.chat.completions.create(
                messages=[
                    {"role": "system", "content": _EXTRACT_SYS},
                    {"role": "user",
                     "content": f"{contexto}ARTÍCULO:\n\"\"\"{body_md[:12000]}\"\"\""},
                ],
                response_format={"type": "json_object"},
                # 2.000 se quedaba corto: el JSON salía cortado («Unterminated string») y
                # la pieza pasaba sin comprobar nada.
                **openai_chat_kwargs("chat", temperature=0.1, max_completion_tokens=4000),
            )
            data = json.loads(resp.choices[0].message.content or "{}")
            break
        except Exception as exc:  # noqa: BLE001
            logger.warning("[fact_check] extracción falló (intento %d): %s", intento + 1, exc)
    if data is None:
        raise ExtraccionFallida("no se pudieron extraer las afirmaciones")

    out: list[Claim] = []
    for raw in (data.get("claims") or [])[:max_claims]:
        if not isinstance(raw, dict):
            continue
        ctype = raw.get("type") or "other"
        if ctype not in (
            "song_album", "song_year", "album_year", "work_exists",
            "person_fact", "date_event", "other",
        ):
            ctype = "other"
        def _s(key: str) -> str:
            val = raw.get(key)
            return str(val).strip() if val is not None else ""
        text = _s("text")
        if not text:
            continue
        out.append(Claim(
            text=text,
            type=ctype,  # type: ignore[arg-type]
            quote=_s("quote"),
            subject=_s("subject"),
            object=_s("object"),
            risk="medium" if raw.get("risk") == "medium" else "high",
        ))
    return out


# --------------------------------------------------------------------------- #
# 2. Resolución en cascada
# --------------------------------------------------------------------------- #
_YEAR_RE = re.compile(r"\b((?:18|19|20)\d{2})\b")


def _year_in(text: str) -> int | None:
    m = _YEAR_RE.search(text or "")
    return int(m.group(1)) if m else None


def _year_near_title(quote: str, title: str, year: int, window: int = 30) -> bool:
    """¿El año está PEGADO al título en la frase? Distingue una atribución de año
    de lanzamiento ("Pedrá (1995)") de un año de evento lejano ("En 1993 se
    unió… que culminaría en Pedrá"). Conservador: si no puede comprobarlo, False."""
    if not quote:
        return False
    q = _strip_accents(quote).lower()
    ys = str(year)
    yi = q.find(ys)
    if yi < 0:
        return False
    t = _strip_accents(title).lower().strip().strip('"').strip("'")
    ti = q.find(t)
    if ti < 0:
        frag = t[:15]
        ti = q.find(frag) if len(frag) >= 6 else -1
    if ti < 0:
        return False
    tlen = min(len(t), 15) if q.find(t) < 0 else len(t)
    dist = (yi - (ti + tlen)) if yi >= ti else (ti - (yi + len(ys)))
    return dist <= window


def _resolve_db(index: CatalogIndex, claim: Claim) -> Verdict | None:
    """Nivel 1 — verdad canónica de BD. Devuelve None si BD no aplica/no decide."""
    if claim.type == "song_album":
        ref = index.album_for_song(claim.subject)
        if ref is None:
            return None  # canción no está en el catálogo → niveles siguientes
        refs = index.refs_for_song(claim.subject)
        if any(_title_matches(claim.object, r.album_title) for r in refs):
            return Verdict(claim, "confirmed", evidence=f"{claim.subject} ∈ {ref.album_title}", source="db")
        # GUARD anti-falso-positivo: solo es una atribución de álbum ERRÓNEA si el
        # `object` afirmado es REALMENTE un álbum del catálogo. Si no lo es (el
        # texto mencionaba la banda "Extremoduro"/"Robe", un año, o un verso), el
        # extractor se confundió: no hay error de álbum que corregir.
        object_is_album = any(_title_matches(claim.object, a) for a in index.album_titles)
        if not object_is_album:
            return None
        # GUARD discos EN DIRECTO/recopilatorios: una canción aparece legítimamente
        # en un disco en vivo además de en su álbum de estudio (la BD solo modela
        # el de estudio). Si el álbum afirmado es live/compilation, NO es un error.
        if index.is_live_album(claim.object):
            return None
        return Verdict(
            claim, "refuted", correct_value=ref.album_title,
            correct_year=str(ref.album_year) if ref.album_year else None,
            evidence=f'"{claim.subject}" pertenece a «{ref.album_title}» ({ref.album_year}), no a «{claim.object}»',
            source="db",
        )

    if claim.type == "song_year":
        refs = index.refs_for_song(claim.subject)
        if not refs:
            return None
        claimed = _year_in(claim.object) or _year_in(claim.text)
        if claimed is None:
            return None
        real_years = {r.album_year for r in refs if r.album_year}
        if claimed in real_years:
            return Verdict(claim, "confirmed", evidence=f"{claim.subject}: {claimed}", source="db")
        if _RECORDING_RE.search(claim.quote or claim.text):
            return None  # año de grabación/composición, no de lanzamiento → no refutar
        if _ADELANTO_RE.search(f"{claim.quote or ''} {claim.text}"):
            return None  # sencillo o fecha exacta: lo decide el material o la web
        ref = index.album_for_song(claim.subject)
        correct = str(ref.album_year) if ref and ref.album_year else None
        return Verdict(
            claim, "refuted", correct_value=correct,
            evidence=f'"{claim.subject}" es de {correct or "otro año"}, no de {claimed}',
            source="db",
        )

    if claim.type == "album_year":
        year = _album_year_lookup(index, claim.subject)
        if year is None:
            return None
        claimed = _year_in(claim.object) or _year_in(claim.text)
        if claimed is None:
            return None
        if claimed == year:
            return Verdict(claim, "confirmed", evidence=f"{claim.subject}: {year}", source="db")
        if _RECORDING_RE.search(claim.quote or claim.text):
            return None  # "grabado en X / lanzado en Y": el año de grabación no refuta
        # GUARD año-de-evento: si el año afirmado está LEJOS del título en la frase
        # (p.ej. "En 1993 Selu se unió… que culminaría en Pedrá"), probablemente es
        # el año de un evento, no del lanzamiento → no refutar.
        if not _year_near_title(claim.quote, claim.subject, claimed):
            return None
        return Verdict(
            claim, "refuted", correct_value=str(year),
            evidence=f'«{claim.subject}» es de {year}, no de {claimed}', source="db",
        )

    if claim.type == "work_exists":
        n = _norm(claim.subject)
        if not n:
            return None
        known = list(index.book_titles) + list(index.album_titles) + list(index.songs.keys())
        if any(_title_matches(claim.subject, t) for t in known):
            return Verdict(claim, "confirmed", evidence=f"«{claim.subject}» existe en el catálogo", source="db")
        return None  # no está en BD: no se puede afirmar inexistencia desde aquí → web

    return None


def _album_year_lookup(index: CatalogIndex, title: str) -> int | None:
    """Año de un álbum por título, con tolerancia a nombre corto/largo."""
    n = _norm(title)
    if n in index.albums:
        return index.albums[n]
    for an, yr in index.albums.items():
        if _title_matches(title, an):
            return yr
    return None


def _resolve_web(claim: Claim) -> Verdict:
    """Nivel 3 — Wikipedia/Google con juez de 3 estados (cacheado).

    Distingue 'contradicho' (evidencia de falsedad → refutar) de 'no encontrado'
    (ausencia de información → no tocar, salvo el caso especial de obras). Así no
    se borran datos reales de noticias locales que la web no indexa.
    """
    try:
        from app.services.web_verify import classify_fact
        res = classify_fact(claim.text)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[fact_check] classify_fact falló: %s", exc)
        return Verdict(claim, "unverifiable", evidence="verificación web no disponible")

    # La búsqueda NO se pudo hacer (DataForSEO caído, 40101 el 18-11-2026): no hay
    # evidencia ni a favor ni en contra. Se trata como la web desactivada: ni refuta una
    # obra (lo haría con `work_exists`) ni manda a revisión; queda sin comprobar.
    if res.get("sin_red"):
        return Verdict(claim, "unverifiable", evidence="sin comprobar: la búsqueda web falló",
                       source="sin_red")
    verdict = res.get("verdict")
    ev = res.get("evidence", "")
    if verdict == "supported":
        return Verdict(claim, "confirmed", evidence=ev, source="wikipedia")
    if verdict == "contradicted":
        return Verdict(claim, "refuted", evidence=ev or "la evidencia externa lo contradice", source="web")
    # not_found: caso especial — una OBRA (libro/disco) atribuida a un artista
    # tan conocido sería googleable; su ausencia total es señal fuerte de
    # invención, así que se refuta. Para hechos de persona/evento/otros, la
    # ausencia NO basta para borrar: queda como no verificable (a revisar).
    if claim.type == "work_exists":
        return Verdict(claim, "refuted", evidence=ev or "sin rastro de esta obra en fuentes externas", source="web")
    return Verdict(claim, "unverifiable", evidence=ev or "sin respaldo claro", source="web")


def resolve_claim(
    db: Session, claim: Claim, *, index: CatalogIndex | None = None, use_web: bool = True
) -> Verdict:
    """Resuelve un claim en cascada: BD (verdad dura) → web (asistida).

    `use_web`: si False, los claims no cubiertos por BD quedan como
    'unverifiable/skipped' (sin gastar llamadas ni señalar revisión). La
    auditoría masiva usa False por defecto (auto-corrige solo lo canónico, gratis
    e instantáneo); con --web añade la capa de revisión externa.
    """
    idx = index or build_catalog_index(db)
    db_verdict = _resolve_db(idx, claim)
    if db_verdict is not None:
        return db_verdict
    if not use_web:
        return Verdict(claim, "unverifiable", evidence="no verificado (web desactivada)", source="skipped")
    return _resolve_web(claim)


# --------------------------------------------------------------------------- #
# 2b. Extractor DETERMINISTA de atribuciones canción→álbum (sin LLM)
# --------------------------------------------------------------------------- #
# Frase que atribuye una canción a un disco ("«X», del álbum «Y»"). Sobre texto
# ya normalizado (sin acentos, minúsculas).
_ATTRIB_ALBUM_RE = re.compile(
    r"\b(?:del|en el|de su|dentro del|incluid[ao]s? en el|"
    r"perteneciente al|que forma parte del)\s+"
    r"(?:album|disco|lp|elepe|trabajo|placa|disco de estudio)\b"
)


def _norm_view(body: str) -> tuple[str, list[int]]:
    """Body normalizado (minúsculas, sin acentos, puntuación→espacio, espacios
    colapsados) + mapa índice-normalizado → índice-original, para recuperar el
    substring original de cualquier coincidencia."""
    src = _strip_accents((body or "").translate(_QUOTES)).lower()
    chars: list[str] = []
    imap: list[int] = []
    prev_space = False
    for i, ch in enumerate(src):
        c = ch if re.match(r"[a-z0-9ñ ]", ch) else " "
        if c == " ":
            if prev_space:
                continue
            prev_space = True
        else:
            prev_space = False
        chars.append(c)
        imap.append(i)
    return "".join(chars), imap


def _catalog_occ(norm: str, keys: list[str]) -> list[tuple[int, int, str]]:
    """Ocurrencias (inicio, fin, clave) de títulos del catálogo en el texto
    normalizado, del más largo al más corto para no casar uno dentro de otro."""
    occ: list[tuple[int, int, str]] = []
    for t in sorted(set(keys), key=len, reverse=True):
        if len(t) < 3:
            continue
        for m in re.finditer(r"(?<![a-z0-9ñ])" + re.escape(t) + r"(?![a-z0-9ñ])", norm):
            occ.append((m.start(), m.end(), t))
    return occ


def extract_catalog_claims(body_md: str, index: CatalogIndex) -> list[Claim]:
    """Extractor DETERMINISTA de atribuciones canción→álbum explícitas, para no
    depender de que el LLM pesque el error (caso real: «Ama, ama y ensancha el
    alma», del álbum «¿Dónde están mis amigos?» — es de «Deltoya»).

    Alta precisión: se ancla en la frase de atribución ('del álbum …'), coge el
    álbum del catálogo que la sigue y la canción ENTRECOMILLADA que la precede,
    resuelve la canción de forma fuzzy y emite un claim solo si el álbum afirmado
    NO es el real (ni un directo/recopilatorio donde también aparece)."""
    norm, imap = _norm_view(body_md)
    albums_occ = _catalog_occ(norm, list(index.album_titles))
    claims: list[Claim] = []
    seen: set[tuple[str, str]] = set()
    for m in _ATTRIB_ALBUM_RE.finditer(norm):
        alb = next(((a0, a1, ak) for (a0, a1, ak) in albums_occ
                    if m.end() <= a0 <= m.end() + 40), None)
        if not alb:
            continue
        a0, a1, akey = alb
        # Canción: entrecomillado más cercano ANTES de la frase de atribución.
        back = body_md[max(0, imap[m.start()] - 130):imap[m.start()]].translate(_QUOTES)
        qs = re.findall(r'"([^"\n]{3,80})"', back)
        if not qs:
            continue
        song_txt = qs[-1].strip()
        skey = index._fuzzy_song_key(_norm(song_txt))
        if not skey:
            continue
        refs = index.songs.get(skey) or []
        if any(_title_matches(akey, r.album_title) for r in refs):
            continue  # atribución correcta
        if index.is_live_album(akey):
            continue  # directo/recopilatorio: no es error
        # Título canónico (con signos ¿?/¡!) para que el reemplazo case entero y
        # no deje restos ("¿Deltoya?"); si no está, el substring recuperado.
        alb_orig = index.album_display.get(akey) or body_md[imap[a0]:imap[a1 - 1] + 1]
        key = (skey, akey)
        if key in seen:
            continue
        seen.add(key)
        claims.append(Claim(
            text=f'"{song_txt}" pertenece al álbum "{alb_orig}"',
            type="song_album", quote=song_txt, subject=song_txt,
            object=alb_orig, risk="high",
        ))
    return claims


# --------------------------------------------------------------------------- #
# 3. check_body / correct_body
# --------------------------------------------------------------------------- #
def check_body(
    db: Session,
    body_md: str,
    *,
    material: str = "",
    max_claims: int = 12,
    index: CatalogIndex | None = None,
    client: OpenAI | None = None,
    use_web: bool = True,
    cancion: str = "",
    letra: str = "",
) -> FactCheckReport:
    """Extrae las afirmaciones del texto y las resuelve en cascada.

    Combina DOS extractores: el LLM (amplio) y uno DETERMINISTA de atribuciones
    canción→álbum (`extract_catalog_claims`), para que un error de disco no
    dependa de que el LLM lo pesque. Se deduplica por (tipo, canción, álbum)."""
    idx = index or build_catalog_index(db)
    fallida = False
    try:
        claims = extract_claims(body_md, max_claims=max_claims, client=client,
                                cancion=cancion)
    except ExtraccionFallida:
        claims, fallida = [], True
    det = extract_catalog_claims(body_md, idx)
    seen = {(c.type, _norm(c.subject), _norm(c.object)) for c in claims}
    for c in det:
        key = (c.type, _norm(c.subject), _norm(c.object))
        if key not in seen:
            claims.append(c)
            seen.add(key)
    if not claims:
        return FactCheckReport(verdicts=[], extraccion_fallida=fallida)
    verdicts = [_resolver_con_material(db, c, idx, material, use_web, cancion=cancion,
                                       letra=letra) for c in claims]
    return FactCheckReport(verdicts=verdicts, extraccion_fallida=fallida)


def _plegar_letra(s: str) -> str:
    s = unicodedata.normalize("NFKD", (s or "").lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[^\w]+", " ", s).strip()


def tramo_de_letra(afirmacion: str, letra: str, cancion: str) -> str:
    """Las líneas de la letra de la canción de la pieza que contienen algo que la
    afirmación cita entre comillas, rotuladas con la canción.

    La letra ya va en el material, pero sin decir de qué canción es, y `tramos_con`
    busca los nombres JUNTOS: «La canción infantil «El patio de mi casa» aparece en «El
    día de la bestia»» no casaba nunca en la letra (no lleva su propio título) y el juez
    leía otro tramo, tomaba el título por la película y la dejaba sin confirmar. Estaba
    en la letra cuatro veces (#678, 22-12-2026)."""
    if not (letra and cancion):
        return ""
    lineas = [x for x in letra.splitlines() if x.strip()]
    plegadas = [_plegar_letra(x) for x in lineas]
    elegidas: list[int] = []
    for cita in re.findall(r"[«\"“]([^«»\"“”]{6,200})[»\"”]", afirmacion or ""):
        c = _plegar_letra(cita)
        if len(c.split()) < 2 or c == _plegar_letra(cancion):
            continue
        for i, linea in enumerate(plegadas):
            if c in linea and i not in elegidas:
                elegidas.append(i)
    if not elegidas:
        return ""
    return f"Letra de la canción «{cancion}» (estos versos son de ella):\n" + "\n".join(
        lineas[i] for i in sorted(elegidas)[:8])


_ORDINALES = {"primer": 1, "primero": 1, "primera": 1, "segundo": 2, "segunda": 2, "tercer": 3,
              "tercero": 3, "tercera": 3, "cuarto": 4, "cuarta": 4, "quinto": 5, "quinta": 5,
              "sexto": 6, "sexta": 6, "séptimo": 7, "séptima": 7, "octavo": 8, "octava": 8,
              "noveno": 9, "novena": 9, "décimo": 10, "décima": 10}


_CARDINALES = {"seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "once": 11, "doce": 12,
               "trece": 13, "catorce": 14, "quince": 15, "dieciséis": 16, "diecisiete": 17,
               "dieciocho": 18, "diecinueve": 19, "veinte": 20}


def posicion_confirmada(material: str, texto: str) -> bool:
    """«X» abre / cierra / ocupa el N.º lugar del disco, o «el disco tiene N canciones»,
    contra el tracklist de los hechos duros («Tracklist (10 cortes): 1. Hoy al mundo
    renuncio; 2. …»)."""
    m = re.search(r"Tracklist \((\d+) cortes\)[^:]*:\s*(.+?)\.\s*$", material or "", re.M)
    if not m:
        return False
    total = int(m.group(1))
    # «contiene / reúne / tiene diez canciones (cortes, temas)»
    # La frase ENTERA tiene que ser «X contiene/reúne/tiene/incluye N canciones»: «las
    # diez canciones se grabaron en Berriz» no se confirma por llevar el 10 (asesor).
    cuenta = re.fullmatch(
        r"\s*(?:el (?:disco|álbum)|[«\"“][^«»\"”]+[»\"”]|[\w ,]{0,60}?)\s*"
        r"(?:contiene|reúne|tiene|incluye|consta de|suma)\s+(\d{1,2}|" + "|".join(_CARDINALES)
        + r")\s+(?:canciones|cortes|temas|pistas)\s*\.?\s*", (texto or "").lower())
    if cuenta:
        n = cuenta.group(1)
        return (int(n) if n.isdigit() else _CARDINALES[n]) == total
    titulo = re.search(r"[«\"“]([^«»\"”]+)[»\"”]", texto or "")
    if not titulo:
        return False
    pistas = {_norm(t.split(". ", 1)[1].split(" [")[0]): int(t.split(". ", 1)[0])
              for t in m.group(2).split("; ") if ". " in t and t.split(". ", 1)[0].isdigit()}
    pos = pistas.get(_norm(titulo.group(1)))
    if pos is None:
        return False
    t = (texto or "").lower()
    if re.search(r"\babre\b|\bprimer[oa]? (?:corte|tema|lugar|canci)", t):
        return pos == 1
    if re.search(r"\bcierra\b|\búltim[oa]\b", t):
        return pos == total
    if "penúltim" in t:
        return pos == total - 1
    for palabra, n in _ORDINALES.items():
        if re.search(rf"\b{palabra}\b", t):
            return pos == n
    num = re.search(r"\b(\d{1,2})\.?º?\s*(?:corte|tema|lugar)", t)
    return bool(num) and pos == int(num.group(1))


_NUM_PALABRA = {
    "uno": 1, "primer": 1, "primero": 1, "primera": 1, "dos": 2, "segundo": 2, "tres": 3,
    "tercero": 3, "tercer": 3, "cuatro": 4, "cuarto": 4, "cinco": 5, "quinto": 5, "seis": 6,
    "sexto": 6, "siete": 7, "séptimo": 7, "ocho": 8, "octavo": 8, "nueve": 9, "noveno": 9,
    "diez": 10, "décimo": 10,
}
_LISTAS_MATERIAL = re.compile(
    r"Listas: n\.º (\d+) en la lista oficial de álbumes de España, (\d+) semanas en lista"
    r"(?: \(entró el (\d{2})-(\d{2})-(\d{4})\))?")
_CABECERA_DISCO = re.compile(r"^«([^»]+)» \((?:Robe|Extremoduro), \d{4}\)", re.M)


def listas_confirmadas(material: str, texto: str) -> bool:
    """¿La afirmación sobre la lista oficial cuadra con la línea «Listas:» del disco?

    Medido el 19-11-2026: «"Se nos lleva el aire" alcanzó el número uno de la lista
    oficial» se iba a la web, porque la línea de listas no lleva el nombre del disco y
    el localizador de tramos no la encontraba; la web traía «Mayéutica» n.º 1 y quedaba
    «sin confirmar». Determinista: el puesto y las semanas que diga el texto tienen que
    ser los del material, y no puede nombrar otro disco."""
    m = _LISTAS_MATERIAL.search(material or "")
    if not m or not re.search(r"\blista", texto or "", re.I):
        return False
    puesto, semanas = int(m.group(1)), int(m.group(2))
    cab = _CABECERA_DISCO.search(material)
    titulos = re.findall(r"«\[?([^»\]]+)", texto)
    if cab and any(_norm_title(t) != _norm_title(cab.group(1)) for t in titulos):
        return False
    low = (texto or "").lower()
    dichos_puesto = [int(x) for x in re.findall(r"(?:n\.?\s?º|número|puesto)\s*(\d+)", low)]
    dichos_puesto += [n for w, n in _NUM_PALABRA.items()
                      if re.search(rf"\b(?:número|n\.º) {w}\b|\b{w} puesto\b|\bel {w}\b(?= de la lista)",
                                   low)]
    dichas_semanas = [int(x) for x in re.findall(r"(\d+)\s+semanas", low)]
    if not dichos_puesto and not dichas_semanas and not re.search(r"\bentr[óo]\b", low):
        return False
    if any(x != puesto for x in dichos_puesto) or any(x != semanas for x in dichas_semanas):
        return False
    if re.search(r"\bentr[óo]\b", low):
        # La fecha de entrada tiene que ser la del material. Sin año («entró el 27 de
        # noviembre») vale el día y el mes; cualquier otra fecha no se mira aquí.
        if not m.group(3):
            return False
        meses = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
                 "septiembre", "octubre", "noviembre", "diciembre"]
        d, mes, a = int(m.group(3)), int(m.group(4)), int(m.group(5))
        dichas = re.findall(r"\b(\d{1,2}) de (" + "|".join(meses) + r")(?: de (\d{4}))?", low)
        if not any(int(x) == d and meses.index(y) + 1 == mes and (not z or int(z) == a)
                   for x, y, z in dichas):
            return False
    return True


def _norm_title(t: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", (t or "").lower())
    return " ".join("".join(c for c in t if not unicodedata.combining(c)).split()).strip(" .,")
def orden_en_discografia_confirmado(material: str, texto: str) -> bool:
    """«X fue el cuarto (o el último) álbum de estudio de Robe», contra la línea
    «Discografía: A (2015, studio); …; X (2023, studio) ← ESTE DISCO» de los hechos duros.

    El 18-11-2026 «Se nos lleva el aire fue el cuarto álbum de estudio en solitario de
    Robe» retuvo la pieza: la web no lo confirmaba, y nuestra discografía lo dice."""
    m = re.search(r"Discograf[ií]a:\s*(.+)", material or "")
    titulo = re.search(r"[«\"“]([^«»\"”]+)[»\"”]", texto or "")
    t = (texto or "").lower()
    if not m or not titulo or not re.search(r"\b(álbum|disco)\b", t):
        return False
    entradas = []
    for trozo in m.group(1).split(";"):
        e = re.match(r"\s*(.+?)\s*\((\d{4}),\s*(\w+)\)", trozo)
        if e:
            entradas.append((_norm(e.group(1)), e.group(3)))
    solo_estudio = "de estudio" in t
    lista = [n for n, k in entradas if k == "studio" or not solo_estudio]
    nombre = _norm(titulo.group(1))
    if nombre not in lista:
        return False
    pos = lista.index(nombre) + 1
    if re.search(r"\búltim[oa]\b", t):
        return pos == len(lista)
    for palabra, n in _ORDINALES.items():
        if re.search(rf"\b{palabra}\b", t):
            return pos == n
    return False


def _resolver_con_material(db, claim: Claim, idx, material: str, use_web: bool, *,
                           cancion: str = "", letra: str = "") -> Verdict:
    """BD primero; después, el MATERIAL PROPIO de la pieza (hechos duros, fichas, letras);
    solo lo que ninguno respalda va a la web. Medido el 18-11-2026: «Hoy al mundo
    renuncio abre Destrozares» o la formación del disco iban a Google, salían «sin
    verificar» y la pieza se paraba, teniéndolo en su propio tracklist y su ficha."""
    from app.services.corpus_for_queries import tramos_con

    idx_verdict = _resolve_db(idx, claim)
    if idx_verdict is not None:
        return idx_verdict
    en_letra = tramo_de_letra(claim.text, letra, cancion)
    if en_letra:
        from app.services.web_verify import classify_with_evidence
        if classify_with_evidence(claim.text, en_letra) == "supported":
            return Verdict(claim, "confirmed", evidence=en_letra[:300], source="material")
    if material:
        if posicion_confirmada(material, claim.text):
            return Verdict(claim, "confirmed", evidence="posición en el tracklist", source="material")
        if listas_confirmadas(material, claim.text):
            return Verdict(claim, "confirmed", evidence="lista oficial (datos del disco)",
                           source="material")
        if orden_en_discografia_confirmado(material, claim.text):
            return Verdict(claim, "confirmed", evidence="orden en la discografía", source="material")
        tramos = tramos_con(material, claim.text)
        if tramos:
            # Los nombres juntos solo localizan el tramo; el juez decide si lo DICE
            # (asesor, 18-11-2026: la coincidencia confirmaba afirmaciones falsas).
            from app.services.web_verify import classify_with_evidence
            veredicto = classify_with_evidence(claim.text, tramos)
            if veredicto == "supported":
                return Verdict(claim, "confirmed", evidence=tramos[:300], source="material")
            if veredicto == "contradicted":
                return Verdict(claim, "refuted", evidence=tramos[:300], source="web")
    return resolve_claim(db, claim, index=idx, use_web=use_web)


def _enforce_album_year(body_md: str, album_title: str, year: str) -> str:
    """Corrige un año equivocado pegado al título de un álbum (tras reescribir la
    atribución de una canción). Tolera un enlace markdown `](url)` entre el título
    y el año ("[Album](url) de 1996"). Solo toca un año contiguo; no reescribe."""
    # Tolera, entre el título y el año: cierre de enlace markdown `](url)` y/o
    # marcas de cursiva/negrita `*`/`_` ("*[Album](url)* de 1996").
    pat = re.compile(
        re.escape(album_title)
        + r"((?:\]\([^)]*\))?[*_]{0,2})(\s+de\s+|\s*\(\s*)((?:18|19|20)\d{2})"
    )

    def _sub(m: re.Match) -> str:
        if m.group(3) == year:
            return m.group(0)
        return album_title + (m.group(1) or "") + m.group(2) + year

    return pat.sub(_sub, body_md)


def _anchor_positions(body: str, anchor: str) -> list[int]:
    if not anchor:
        return [0]
    pos = [m.start() for m in re.finditer(re.escape(anchor), body, re.IGNORECASE)]
    return pos or [0]


def _replace_album_near(
    body: str, song: str, wrong_album: str, right_album: str,
    right_url: str | None, right_year: str | None, window: int = 240,
) -> tuple[str, bool]:
    """Reemplaza QUIRÚRGICAMENTE la mención al álbum equivocado por el correcto, en
    la ocurrencia más cercana al nombre de la canción. Maneja enlace markdown
    `[álbum](url)`, cursiva `*álbum*` y texto plano. No reescribe nada más.
    Devuelve (body, aplicado)."""
    if not wrong_album:
        return body, False
    occ = [(m.start(), m.end()) for m in re.finditer(re.escape(wrong_album), body, re.IGNORECASE)]
    if not occ:
        return body, False
    # SALVAGUARDA de ambigüedad: si el álbum afirmado aparece varias veces Y la
    # canción también, no se puede saber con certeza qué ocurrencia corregir sin
    # romper una mención legítima (caso el-abismo: "La ley innata" sale 3 veces,
    # unas erróneas y otras válidas). Mejor a revisión humana que romper.
    n_song = len(re.findall(re.escape(song), body, re.IGNORECASE)) if song else 1
    if len(occ) >= 2 and n_song >= 2:
        return body, False
    anchors = _anchor_positions(body, song)
    occ.sort(key=lambda o: min(abs(o[0] - a) for a in anchors))
    s, e = occ[0]
    if min(abs(s - a) for a in anchors) > window:
        return body, False  # demasiado lejos de la canción → no fiable, a revisión
    # ¿está dentro de un enlace [texto](url)?
    for m in re.finditer(r"\[([^\]]*)\]\(([^)]*)\)", body):
        if m.start() <= s and e <= m.end():
            new_link = f"[{right_album}]({right_url})" if right_url else f"[{right_album}]({m.group(2)})"
            body = body[:m.start()] + new_link + body[m.end():]
            if right_year:
                body = _enforce_album_year(body, right_album, right_year)
            return body, True
    # texto plano o cursiva (los asteriscos quedan fuera de s..e)
    body = body[:s] + right_album + body[e:]
    if right_year:
        body = _enforce_album_year(body, right_album, right_year)
    return body, True


def _replace_year_near(
    body: str, anchor: str, old_year: str, new_year: str, window: int = 140,
) -> tuple[str, bool]:
    """Reemplaza el año erróneo por el correcto en la ocurrencia más cercana al
    título. Devuelve (body, aplicado)."""
    anchors = _anchor_positions(body, anchor)
    occ = [m.start() for m in re.finditer(r"\b" + re.escape(old_year) + r"\b", body)]
    if not occ:
        return body, False
    occ.sort(key=lambda p: min(abs(p - a) for a in anchors))
    p = occ[0]
    if anchors != [0] and min(abs(p - a) for a in anchors) > window:
        return body, False
    return body[:p] + new_year + body[p + len(old_year):], True


def correct_body(
    db: Session,
    body_md: str,
    report: FactCheckReport,
    *,
    index: CatalogIndex | None = None,
    material: str = "",      # aceptado por compatibilidad; el corrector no reescribe
    client: OpenAI | None = None,
) -> tuple[str, list[Verdict]]:
    """Corrección QUIRÚRGICA y 100% determinista: cambia SOLO el dato erróneo
    (texto y URL de enlaces markdown incluidos), acotado al contexto de la
    canción/título, y NUNCA reescribe la frase. Lo que no pueda corregir así de
    limpio NO se toca: se devuelve en `skipped` para revisión humana.

    Devuelve (body_corregido, skipped)."""
    idx = index or build_catalog_index(db)
    skipped: list[Verdict] = []
    for v in report.autofixes:
        c = v.claim
        applied = False
        if c.type == "song_album" and v.correct_value:
            url = idx.url_for_album(v.correct_value)
            body_md, applied = _replace_album_near(
                body_md, c.subject, c.object, v.correct_value, url, v.correct_year
            )
        elif c.type in ("song_year", "album_year") and v.correct_value:
            old = _year_in(c.object) or _year_in(c.text)
            if old is not None:
                body_md, applied = _replace_year_near(
                    body_md, c.subject, str(old), str(v.correct_value)
                )
        if not applied:
            skipped.append(v)
    return body_md, skipped


def check_and_correct(
    db: Session,
    body_md: str,
    *,
    material: str = "",
    index: CatalogIndex | None = None,
    client: OpenAI | None = None,
    use_web: bool = True,
) -> tuple[str, FactCheckReport]:
    """Conveniencia: verifica y auto-corrige lo canónico. Devuelve (body, report).

    Solo aplica los `autofixes` (BD). Los `to_review` (web) quedan en el report
    para que el caller decida (gate → revisión humana)."""
    report = check_body(db, body_md, material=material, index=index, client=client, use_web=use_web)
    if not report.autofixes:
        return body_md, report
    fixed, _skipped = correct_body(db, body_md, report, index=index, material=material, client=client)
    return fixed, report


# --------------------------------------------------------------------------- #
# «Disco» (AAAA): el par título-año tiene que cuadrar con el catálogo
# --------------------------------------------------------------------------- #
def pares_disco_anio_falsos(db: Session, texto: str) -> list[str]:
    """Pares «Disco» (AAAA) cuyo año no es el del disco, como motivo legible."""
    return [f"«{t}» ({dicho}): el disco es de {real}" for t, dicho, real in _anios_falsos(db, texto)]


def _anios_falsos(db: Session, texto: str) -> list[tuple[str, int, int]]:
    """(título, año dicho, año real) de cada «Disco» (AAAA) mal. Determinista, sin LLM.

    El 09-10-2026 salió en Instagram «formó parte del álbum 'Iros todos a tomar
    por culo' (1992)»: el directo es de 1997 (1992 es «Deltoya», el disco de
    estudio de la canción). `album_year` no lo cazó porque se salta cualquier
    frase con «directo» —está pensado para fechas de grabación—, y aquí lo que
    se afirma es el año DEL DISCO, que no tiene ambigüedad.

    Si el título es también el de una canción y el año cuadra con ella
    («Deltoya» es disco y canción), no se marca.
    """
    import unicodedata

    from app.db.models import Album, Song
    from app.services.versiones import version_original

    def _plano(s: str) -> str:
        s = unicodedata.normalize("NFD", s or "")
        return "".join(c for c in s if unicodedata.category(c) != "Mn").lower()

    plano = _plano(texto)
    if "(" not in plano:
        return []
    discos = db.execute(select(Album.title, Album.year)).all()
    canciones: dict[str, set[int]] = {}
    for song in db.execute(select(Song)).scalars().all():
        orig = version_original(db, song)
        al = orig.album
        if al and al.year:
            canciones.setdefault(_plano(song.title), set()).add(int(al.year))
    falsos: list[tuple[str, int, int]] = []
    for titulo, anio in discos:
        if not titulo or not anio:
            continue
        patron = (re.escape(_plano(titulo))
                  + r"\s*[»\"'*_”’\)]*\s*,?\s*\(\s*((?:19|20)\d\d)\s*\)")
        for m in re.finditer(patron, plano):
            dicho = int(m.group(1))
            if dicho == int(anio) or dicho in canciones.get(_plano(titulo), set()):
                continue
            falsos.append((titulo, dicho, int(anio)))
    return falsos


def corregir_anios_de_disco(db: Session, texto: str) -> tuple[str, list[str]]:
    """Pone el año del catálogo en cada «Disco» (AAAA) que lo trae mal.

    Es un dato duro sin ambigüedad (el año va pegado al título) y es lo que el filtro de
    años bloquea el día de publicar: corregirlo al preparar evita retener la pieza por
    algo que la BD sabe. El 18-11-2026 la efeméride #417 quedó retenida por «Colino entró
    para «Yo, minoría absoluta» (2001)»: se grabó en 2001, pero el disco es de 2002."""
    falsos = _anios_falsos(db, texto)
    for titulo, dicho, real in falsos:
        patron = (r"(" + re.escape(titulo) + r"[^()\n]{0,40}?\(\s*)" + str(dicho) + r"(\s*\))")
        texto = re.sub(patron, lambda m: f"{m.group(1)}{real}{m.group(2)}", texto,
                       flags=re.IGNORECASE)
    return texto, [f"«{t}» ({d}) → {r}" for t, d, r in falsos]
