"""Endpoints públicos sin auth para la capa SEO indexable.

Diseño legal:
  - Lista de artistas / álbumes / canciones (metadata): libre.
  - Letras: solo `snippet` (≤ 4 líneas centrales) + link a Genius (cita LPI 32).
  - NO se exponen interpretaciones fan (CC-BY-NC incompatible con ads).
  - El contenido SEO (markdown editorial) vive en `seo_content` (creado en F.5)
    y solo se sirve cuando `published=true`. Mientras la tabla no exista, los
    endpoints devuelven `seo_body=None` sin romper.

Se mantiene aparte del router auth-only de `catalog.py`. NO duplica código común
(reusa los modelos SQLAlchemy y la sesión).
"""
from __future__ import annotations

import re
from datetime import datetime

from fastapi import APIRouter, HTTPException, Response, Depends
from pydantic import BaseModel
from sqlalchemy import or_, text
from sqlalchemy.orm import Session

from app.db.models import (
    Album,
    AlbumTrack,
    Artist,
    Concept,
    Line,
    Place,
    SeoContent,
    Song,
    Theme,
)
from app.db.session import get_db
from app.services import url_resolver
from app.services.seo_templates import resolve_all

router = APIRouter(prefix="/public", tags=["public"])

# Cache HTTP largo para CDN/Cloudflare cuando se despliegue.
_CACHE_HEADER = "public, max-age=3600, stale-while-revalidate=86400"

# Snippet: máximo de líneas a exponer públicamente. Cita LPI 32.
MAX_SNIPPET_LINES = 4


# --------------------------------------------------------------------------- #
# Schemas
# --------------------------------------------------------------------------- #
class PublicResolvedEntity(BaseModel):
    """Entidad mencionada (Person, MusicGroup, MusicAlbum, MusicComposition,
    Place, etc.) ya resuelta contra el corpus local o Wikidata. Se sirve en
    los detail endpoints para que el frontend pueda renderizar schema.org
    `mentions` y bloques de enlazado contextual."""
    type: str
    name: str
    canonical_id: str | None = None
    url: str | None = None
    same_as: list[str] = []
    from_corpus: bool = False


class PublicArtistOut(BaseModel):
    slug: str
    name: str
    active_years: str | None = None


class PublicAlbumOut(BaseModel):
    slug: str
    title: str
    year: int
    kind: str
    cover_url: str | None = None
    # True cuando lo que hay es la CONTRAPORTADA. El frontend lo necesita para
    # no rotular como «Portada de X» algo que no lo es.
    cover_is_back: bool = False


class PublicTrackOut(BaseModel):
    slug: str
    title: str
    track_number: int | None
    youtube_id: str | None = None
    duration_sec: int | None = None
    youtube_duration_sec: int | None = None
    # Los tres campos siguientes solo vienen en discos que NO son de estudio
    # (directos, recopilatorios, singles). Su tracklist es referencial: el corte
    # apunta a la canción original, que vive en otro disco, así que hace falta
    # la ruta completa — el slug suelto no basta porque `songs.slug` solo es
    # único dentro de su álbum.
    path: str | None = None
    from_album: str | None = None
    from_year: int | None = None
    is_rerecording: bool | None = None


class PublicArtistMember(BaseModel):
    """Miembro del grupo (resuelto via BandMembership) para mostrar en la
    página de artist como sección "Miembros" e interconectar SEO."""
    slug: str
    full_name: str
    stage_name: str | None = None
    role: str
    era: str | None = None
    is_founder: bool = False
    image_url: str | None = None
    # Sin ficha publicada se nombra pero no se enlaza (person_visibility): Ángel
    # Lorenzo fue el primer batería y no tiene ficha (criterio de David, 11-11-2026).
    has_page: bool = True


class PublicRelatedVideo(BaseModel):
    """Vídeo relacionado (colaboración, entrevista, oficial) anclado a una
    entidad. Distinto del vídeo canónico de canción (Song.youtube_id)."""
    youtube_id: str
    title: str
    kind: str  # collaboration | interview | official | live
    upload_date: str | None = None  # ISO-8601


class PublicArtistDetailOut(PublicArtistOut):
    # Relaciones verificadas de `entity_relations` (fase 1); la web las fusiona y las pinta.
    jsonld_verificadas: dict | None = None
    albums: list[PublicAlbumOut]
    members: list[PublicArtistMember] = []
    image_url: str | None = None
    image_attribution: str | None = None
    seo_body: str | None = None
    # Vídeos embebidos EN el cuerpo con metadatos reales (título, fecha), para su
    # VideoObject. Solo los que tienen ficha en `related_videos`.
    seo_body_videos: list[PublicRelatedVideo] = []
    seo_meta_title: str | None = None
    seo_meta_description: str | None = None
    seo_h1: str | None = None
    # Entidades mentioned en el seo_content (resueltas contra corpus o
    # Wikidata) — para emitir schema.org mentions y enlaces internos
    # contextuales en la UI.
    entities: list["PublicResolvedEntity"] = []
    related_videos: list[PublicRelatedVideo] = []


class PublicAlbumDetailOut(PublicAlbumOut):
    # Relaciones verificadas de `entity_relations` (fase 1); la web las fusiona y las pinta.
    jsonld_verificadas: dict | None = None
    artist: PublicArtistOut
    tracks: list[PublicTrackOut]
    release_date: str | None = None
    # Ruta real de esta ficha, derivada de la BD. El frontend la compara con la
    # URL que sirvió la página y redirige si no casan: es lo que impide que
    # /artista-que-sea/disco-que-sea/canción devuelva 200 con datos mezclados.
    canonical_path: str = ""
    seo_body: str | None = None
    # Vídeos embebidos EN el cuerpo con metadatos reales (título, fecha), para su
    # VideoObject. Solo los que tienen ficha en `related_videos`.
    seo_body_videos: list[PublicRelatedVideo] = []
    seo_meta_title: str | None = None
    seo_meta_description: str | None = None
    seo_h1: str | None = None
    entities: list["PublicResolvedEntity"] = []


class PublicTaxonomyPill(BaseModel):
    """Item compacto de taxonomía para listar en chips dentro de la canción."""
    kind: str  # 'theme' | 'place' | 'concept'
    slug: str
    name: str


class PublicLineupMember(BaseModel):
    """Miembro de la formación de la época de un álbum (best-effort por `era`)."""
    slug: str
    name: str
    role: str
    has_page: bool = True


class PublicRelatedSong(BaseModel):
    """Canción que comparte taxonomías (temas+conceptos+lugares) con la actual."""
    title: str
    url_path: str       # ruta canónica completa, ej. /extremoduro/agila/asco
    album_title: str
    year: int
    shared: int         # nº de taxonomías solapadas


class PublicSongCredit(BaseModel):
    """Crédito de autoría de la canción (letra/música/poema original adaptado).
    Nace del vuelco editorial: p.ej. «Ama, ama y ensancha el alma» es un poema de
    Manolo Chinato musicado por Robe."""
    role: str           # letra | musica | adaptacion | poema_original | arreglos | colaboracion | coros | voces
    role_label: str     # etiqueta legible ("Poema original", "Música"...)
    name: str
    person_slug: str | None = None   # si el autor tiene ficha en el site


class PublicSongDetailOut(BaseModel):
    # Relaciones verificadas de `entity_relations` (fase 1); la web las fusiona y las pinta.
    jsonld_verificadas: dict | None = None
    slug: str
    title: str
    track_number: int | None
    artist: PublicArtistOut
    album: PublicAlbumOut
    # Ver `PublicAlbumDetailOut.canonical_path`.
    canonical_path: str = ""
    # Cover propia de la canción (single/EP/clip con artwork distinto del álbum).
    # Si NULL, el frontend cae a `album.cover_url`.
    cover_url: str | None = None
    snippet: list[str]                # máx. MAX_SNIPPET_LINES
    snippet_attribution: str          # texto de cita
    genius_url: str | None
    youtube_id: str | None = None
    youtube_title: str | None = None
    youtube_published_at: str | None = None   # ISO-8601 (uploadDate)
    youtube_duration_sec: int | None = None
    seo_body: str | None = None
    # Vídeos embebidos EN el cuerpo con metadatos reales (título, fecha), para su
    # VideoObject. Solo los que tienen ficha en `related_videos`.
    seo_body_videos: list[PublicRelatedVideo] = []
    seo_meta_title: str | None = None
    seo_meta_description: str | None = None
    seo_h1: str | None = None
    themes: list[PublicTaxonomyPill] = []
    places: list[PublicTaxonomyPill] = []
    concepts: list[PublicTaxonomyPill] = []
    entities: list["PublicResolvedEntity"] = []
    # Créditos de autoría (letra/música/poema original). Vacío si no consta.
    credits: list[PublicSongCredit] = []
    # Formación de la época (best-effort por `era` de BandMembership).
    lineup: list[PublicLineupMember] = []
    # Canciones que comparten taxonomías con esta (cross-album).
    related_songs: list[PublicRelatedSong] = []


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _try_get_seo(db: Session, entity_type: str, entity_id: int) -> dict | None:
    """Lee `seo_content` publicado y resuelve title/description/h1 aplicando
    plantillas si no hay override. Devuelve None si no hay fila publicada (la
    página pública responde 404)."""
    try:
        row = (
            db.query(SeoContent)
            .filter(
                SeoContent.entity_type == entity_type,
                SeoContent.entity_id == entity_id,
                SeoContent.published.is_(True),
            )
            .first()
        )
    except Exception:
        # Tabla no existe todavía (pre-F.5) o esquema desfasado. Silencioso.
        db.rollback()
        return None
    if not row:
        return None
    resolved = resolve_all(db, row)
    return {
        "body_md": row.body_md,
        "meta_title": resolved["title"] or None,
        "meta_description": resolved["description"] or None,
        "h1": resolved["h1"] or None,
        "entities": row.entities or [],
    }


_YT_EN_CUERPO = re.compile(
    r"(?:youtube\.com/watch\?v=|youtu\.be/|youtube(?:-nocookie)?\.com/embed/)([\w-]{11})"
)


def fecha_de_subida(v) -> str | None:
    """`uploadDate` de un vídeo relacionado: con hora y zona si la conocemos
    (`published_at`, de la YouTube Data API); si no, la fecha sola. El front no emite
    un `VideoObject` con la fecha sola: Google la da por inválida (GSC, 20-11-2026)."""
    if getattr(v, "published_at", None):
        return v.published_at.isoformat()
    return v.upload_date.isoformat() if v.upload_date else None


def _body_videos(db: Session, body_md: str | None) -> list[PublicRelatedVideo]:
    """Los vídeos del cuerpo que tienen metadatos REALES guardados.

    Un `VideoObject` sin título ni fecha de subida no vale (Google lo marca
    inválido) y rellenarlos a ojo sería inventar. Por eso solo salen los que
    `related_videos` conoce: los que añade una fusión se registran al aplicarla con
    lo que devolvió la API de YouTube.
    """
    ids = list(dict.fromkeys(_YT_EN_CUERPO.findall(body_md or "")))
    if not ids:
        return []
    try:
        from app.db.models import RelatedVideo

        filas = db.query(RelatedVideo).filter(RelatedVideo.youtube_id.in_(ids)).all()
    except Exception:  # noqa: BLE001
        db.rollback()
        return []
    return [
        PublicRelatedVideo(youtube_id=v.youtube_id, title=v.title, kind=v.kind,
                           upload_date=fecha_de_subida(v))
        for v in filas
    ]


def _snippet_lines(db: Session, song_id: int) -> list[str]:
    """Devuelve las líneas centrales del corpus de la canción (máx. MAX_SNIPPET_LINES).

    Estrategia: tomar las líneas del centro, no del principio (más representativas
    del tema sin spoilear el inicio canónico). Si la canción tiene menos de
    MAX_SNIPPET_LINES, devolverlas todas.
    """
    lines = (
        db.query(Line.text)
        .filter(Line.song_id == song_id)
        .order_by(Line.line_index)
        .all()
    )
    if not lines:
        return []
    texts = [r[0] for r in lines]
    n = len(texts)
    if n <= MAX_SNIPPET_LINES:
        return texts
    start = (n - MAX_SNIPPET_LINES) // 2
    return texts[start:start + MAX_SNIPPET_LINES]


def _set_cache(response: Response) -> None:
    response.headers["Cache-Control"] = _CACHE_HEADER


def _era_covers_year(era: str | None, year: int) -> bool:
    """Best-effort: ¿la `era` de una membership cubre el `year` del álbum?

    Acepta "YYYY" (un único año) o "YYYY-YYYY" (rango). Si el 2º año falta o
    es abierto ("2014-", "1989–presente"), cubre hasta el año actual. Si no se
    puede parsear un primer año de 4 dígitos, devuelve False (no inventamos).
    """
    if not era:
        return False
    import re
    years = re.findall(r"\d{4}", era)
    if not years:
        return False
    start = int(years[0])
    if len(years) >= 2:
        end = int(years[1])
    else:
        # ¿rango abierto? p.ej. "2014-", "1989 - presente". Si hay un guion
        # tras el año, el rango sigue abierto hasta hoy. Si no, es un año suelto.
        tail = era.split(years[0], 1)[1]
        if "-" in tail or "–" in tail:
            end = datetime.now().year
        else:
            end = start
    return start <= year <= end


def _lineup_for_album(db: Session, artist_id: int, year: int) -> list["PublicLineupMember"]:
    """Miembros del artista cuya `era` cubre el `year` del álbum. Best-effort:
    filas con `era` no parseable se omiten (no se inventa formación)."""
    from app.db.models import BandMembership as _BM, Person as _P  # lazy
    from app.services.person_visibility import ids_publicadas  # lazy
    publicadas = ids_publicadas(db)
    rows = (
        db.query(_BM, _P)
        .join(_P, _BM.person_id == _P.id)
        .filter(_BM.artist_id == artist_id)
        .order_by(_BM.position, _BM.era)
        .all()
    )
    out: list[PublicLineupMember] = []
    seen: set[str] = set()
    for m, p in rows:
        if not _era_covers_year(m.era, year):
            continue
        if p.slug in seen:
            continue
        seen.add(p.slug)
        out.append(
            PublicLineupMember(
                slug=p.slug,
                name=p.stage_name or p.full_name,
                role=m.role,
                has_page=p.id in publicadas,
            )
        )
    return out


_CREDIT_ROLE_LABEL = {
    "letra": "Letra",
    "musica": "Música",
    "adaptacion": "Adaptación",
    "poema_original": "Poema original",
    "arreglos": "Arreglos",
    "colaboracion": "Colaboración",
    # Intérpretes de la grabación, no autores: van detrás de la autoría.
    "coros": "Coros",
    "voces": "Voces",
}
# Orden de presentación (lo autoral primero).
_CREDIT_ROLE_ORDER = ["poema_original", "letra", "adaptacion", "musica", "arreglos", "colaboracion",
                      "coros", "voces"]


def _credits_for_song(db: Session, song_id: int) -> list["PublicSongCredit"]:
    """Créditos de autoría de la canción, ordenados (autoría primero). Vacío si no
    consta (jamás se inventa: solo lo que hay en song_credits)."""
    from app.db.models import Person as _P, SongCredit as _SC  # lazy
    rows = (
        db.query(_SC, _P)
        .outerjoin(_P, _SC.person_id == _P.id)
        .filter(_SC.song_id == song_id)
        .all()
    )
    def _key(pair):
        sc = pair[0]
        return _CREDIT_ROLE_ORDER.index(sc.credit_role) if sc.credit_role in _CREDIT_ROLE_ORDER else 99
    # Resolución por nombre cuando el FK person_id es nulo (el crédito puede haberse
    # creado antes de sembrar a la persona, o con un slug distinto al de la ficha).
    from app.services.person_visibility import ids_publicadas, persona_publicada  # lazy
    publicadas = ids_publicadas(db)
    # Un crédito enlaza a la ficha solo si la ficha se ve (person_visibility).
    rows = [(sc, p if p is not None and p.id in publicadas else None) for sc, p in rows]
    by_name: dict[str, str] = {}
    if any(p is None for _, p in rows):
        for pp in db.query(_P).filter(persona_publicada()).all():
            for nm in (pp.stage_name, pp.full_name):
                if nm:
                    by_name[nm.strip().lower()] = pp.slug
    out: list[PublicSongCredit] = []
    for sc, p in sorted(rows, key=_key):
        slug = p.slug if p else by_name.get((sc.credited_name or "").strip().lower())
        out.append(PublicSongCredit(
            role=sc.credit_role,
            role_label=_CREDIT_ROLE_LABEL.get(sc.credit_role, sc.credit_role.capitalize()),
            name=sc.credited_name,
            person_slug=slug,
        ))
    return out


def _related_songs_by_embedding(
    db: Session, song_id: int, limit: int = 6
) -> list["PublicRelatedSong"]:
    """Canciones semánticamente parecidas vía embeddings (Qdrant lyrics_full_v1).

    Recupera el vector de la canción y busca las más cercanas (coseno). Solo
    devuelve canciones con seo_content 'song' publicado. Defensivo: ante
    cualquier fallo de Qdrant devuelve [] (el endpoint cae al método por temas).
    """
    try:
        from app.services.qdrant_client import get_qdrant
        from scripts.embed_full_lyrics import COLLECTION, stable_id

        qc = get_qdrant()
        got = qc.retrieve(
            collection_name=COLLECTION, ids=[stable_id(song_id)], with_vectors=True
        )
        if not got or not getattr(got[0], "vector", None):
            return []
        resp = qc.query_points(
            collection_name=COLLECTION, query=got[0].vector, limit=limit + 6
        )
        cand_ids: list[int] = []
        for p in resp.points:
            pl = p.payload or {}
            sid = pl.get("song_id")
            if sid and sid != song_id and sid not in cand_ids:
                cand_ids.append(int(sid))
        if not cand_ids:
            return []
        rows = db.execute(
            text(
                """
                SELECT s.id, s.title, s.slug AS song_slug, al.slug AS album_slug,
                       al.title AS album_title, al.year AS year, ar.slug AS artist_slug
                FROM songs s
                JOIN albums al ON al.id = s.album_id
                JOIN artists ar ON ar.id = al.artist_id
                JOIN seo_content sc ON sc.entity_type = 'song'
                     AND sc.entity_id = s.id AND sc.published IS TRUE
                WHERE s.id = ANY(:ids)
                """
            ),
            {"ids": cand_ids},
        ).fetchall()
        by_id = {r.id: r for r in rows}
        out: list[PublicRelatedSong] = []
        for sid in cand_ids:  # preserva el orden de similitud del embedding
            r = by_id.get(sid)
            if not r:
                continue
            out.append(PublicRelatedSong(
                title=r.title,
                url_path=f"/{r.artist_slug}/{r.album_slug}/{r.song_slug}",
                album_title=r.album_title,
                year=r.year,
                shared=0,
            ))
            if len(out) >= limit:
                break
        return out
    except Exception:  # noqa: BLE001 — defensivo, cae al método por temas
        return []


def _related_songs(db: Session, song_id: int, limit: int = 6) -> list["PublicRelatedSong"]:
    """Otras canciones que comparten temas+conceptos+lugares con `song_id`.

    Solo canciones con seo_content de tipo 'song' publicado. Ordenadas por nº de
    taxonomías solapadas (desc) y luego por año (desc). Excluye la propia.
    """
    sql = text(
        """
        WITH cur AS (
            SELECT theme_id   AS tax FROM song_themes   WHERE song_id = :sid
            UNION ALL
            SELECT concept_id       FROM song_concepts  WHERE song_id = :sid
            UNION ALL
            SELECT place_id         FROM song_places    WHERE song_id = :sid
        ),
        others AS (
            SELECT song_id, theme_id   AS tax FROM song_themes
            UNION ALL
            SELECT song_id, concept_id       FROM song_concepts
            UNION ALL
            SELECT song_id, place_id         FROM song_places
        )
        SELECT s.title,
               s.slug      AS song_slug,
               al.slug     AS album_slug,
               al.title    AS album_title,
               al.year     AS year,
               ar.slug     AS artist_slug,
               COUNT(*)    AS shared
        FROM others o
        JOIN cur     ON cur.tax = o.tax
        JOIN songs   s  ON s.id = o.song_id
        JOIN albums  al ON al.id = s.album_id
        JOIN artists ar ON ar.id = al.artist_id
        JOIN seo_content sc
             ON sc.entity_type = 'song'
            AND sc.entity_id = s.id
            AND sc.published IS TRUE
        WHERE o.song_id <> :sid
        GROUP BY s.title, s.slug, al.slug, al.title, al.year, ar.slug
        ORDER BY shared DESC, al.year DESC
        LIMIT :lim
        """
    )
    try:
        rows = db.execute(sql, {"sid": song_id, "lim": limit}).mappings().all()
    except Exception:
        db.rollback()
        return []
    return [
        PublicRelatedSong(
            title=r["title"],
            url_path=f"/{r['artist_slug']}/{r['album_slug']}/{r['song_slug']}",
            album_title=r["album_title"],
            year=r["year"],
            shared=int(r["shared"]),
        )
        for r in rows
    ]


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #
@router.get("/artists", response_model=list[PublicArtistOut])
def list_public_artists(
    response: Response,
    db: Session = Depends(get_db),
) -> list[PublicArtistOut]:
    _set_cache(response)
    rows = db.query(Artist).order_by(Artist.slug).all()
    return [
        PublicArtistOut(slug=a.slug, name=a.name, active_years=a.active_years)
        for a in rows
    ]


def _span_eras(eras: list[str]) -> str | None:
    """Combina varias eras de membresía en un único rango legible.

    ["1988-1990", "1990-1993"] -> "1988-1993"; ["1987"] -> "1987".
    Si no hay años parseables, une los textos con " · ".
    """
    if not eras:
        return None
    import re as _re
    years: list[int] = []
    for e in eras:
        years.extend(int(y) for y in _re.findall(r"\d{4}", e or ""))
    if not years:
        return " · ".join(eras)
    lo, hi = min(years), max(years)
    return str(lo) if lo == hi else f"{lo}-{hi}"


@router.get("/artists/{slug}", response_model=PublicArtistDetailOut)
def public_artist_detail(
    slug: str,
    response: Response,
    db: Session = Depends(get_db),
) -> PublicArtistDetailOut:
    _set_cache(response)
    artist = db.query(Artist).filter(Artist.slug == slug).first()
    if not artist:
        raise HTTPException(status_code=404, detail="artist not found")
    albums = (
        db.query(Album)
        .filter(Album.artist_id == artist.id)
        .order_by(Album.year, Album.id)
        .all()
    )
    # Carga miembros del grupo via BandMembership. Lazy import para no
    # complicar el bloque de imports del módulo.
    from app.db.models import BandMembership as _BM, Person as _P
    from sqlalchemy import case as _case
    # Robe es el protagonista del sitio: va siempre primero en la lista de
    # miembros (tanto en su proyecto en solitario como en Extremoduro), y
    # luego el resto por position/era.
    # Quien no tiene ficha publicada sale en la formación, pero sin enlace
    # (person_visibility): la formación incompleta es un dato falso.
    from app.services.person_visibility import ids_publicadas  # lazy
    publicadas = ids_publicadas(db)
    members_raw = (
        db.query(_BM, _P)
        .join(_P, _BM.person_id == _P.id)
        .filter(_BM.artist_id == artist.id)
        .order_by(
            _case((_P.slug == "robe-iniesta", 0), else_=1),
            _BM.position,
            _BM.era,
        )
        .all()
    )
    # Una persona puede tener varias membresías en el mismo artista (p.ej. Salo:
    # bajista 1988-1990 y luego guitarrista 1990-1993). Colapsamos en una sola
    # tarjeta combinando roles y abarcando el rango de eras, para no duplicarla.
    _merged: dict[str, dict] = {}
    _member_order: list[str] = []
    for m, p in members_raw:
        if p.slug not in _merged:
            _merged[p.slug] = {
                "slug": p.slug, "full_name": p.full_name,
                "stage_name": p.stage_name, "roles": [], "eras": [],
                "is_founder": False,
                "has_page": p.id in publicadas,
                # Sin ficha no hay foto revisada que enseñar.
                "image_url": p.image_url if p.id in publicadas else None,
            }
            _member_order.append(p.slug)
        d = _merged[p.slug]
        if m.role and m.role not in d["roles"]:
            d["roles"].append(m.role)
        if m.era and m.era not in d["eras"]:
            d["eras"].append(m.era)
        d["is_founder"] = d["is_founder"] or bool(m.is_founder)
    members_out = [
        PublicArtistMember(
            slug=d["slug"], full_name=d["full_name"], stage_name=d["stage_name"],
            role=" · ".join(d["roles"]) if d["roles"] else None,
            era=_span_eras(d["eras"]),
            is_founder=d["is_founder"], image_url=d["image_url"],
            has_page=d["has_page"],
        )
        for d in (_merged[s] for s in _member_order)
    ]
    seo = _try_get_seo(db, "artist", artist.id)
    from app.services.entity_resolver import resolve_entities  # lazy
    resolved_ents = resolve_entities(db, (seo or {}).get("entities", []))
    return PublicArtistDetailOut(
        jsonld_verificadas=_relaciones_tabla(db, "artist", artist.id),
        slug=artist.slug,
        name=artist.name,
        active_years=artist.active_years,
        image_url=artist.image_url,
        image_attribution=artist.image_attribution,
        albums=[
            PublicAlbumOut(
                slug=a.slug, title=a.title, year=a.year, kind=a.kind,
                cover_url=a.cover_url,
            )
            for a in albums
        ],
        members=members_out,
        seo_body=seo["body_md"] if seo else None,
        seo_body_videos=_body_videos(db, seo["body_md"] if seo else None),
        seo_meta_title=seo["meta_title"] if seo else None,
        seo_meta_description=seo["meta_description"] if seo else None,
        seo_h1=seo["h1"] if seo else None,
        entities=[PublicResolvedEntity(**e) for e in resolved_ents],
        related_videos=_related_videos_for(db, "artist", artist.slug),
    )


def _resolver_o_404(res, tipo: str):
    """Traduce una `Resolution` en 404, con la canónica dentro cuando la hay.

    El frontend lee `redirect_to` del detalle y responde con un redirect
    permanente, así que la resolución tolerante vive solo aquí y no hay dos
    criterios (uno en la API y otro en la página) que puedan divergir.
    """
    if res.status == "ok":
        return
    detalle: dict = {"error": f"{tipo} not found", "reason": res.reason}
    if res.status == "redirect" and res.canonical_path:
        detalle["redirect_to"] = res.canonical_path
    raise HTTPException(status_code=404, detail=detalle)


@router.get("/albums/{artist_slug}/{album_slug}", response_model=PublicAlbumDetailOut)
def public_album_detail_scoped(
    artist_slug: str,
    album_slug: str,
    response: Response,
    db: Session = Depends(get_db),
) -> PublicAlbumDetailOut:
    """Ficha de un disco resuelta por artista + disco.

    `albums.slug` solo es único DENTRO del artista (`uq_albums_artist_slug`), así
    que pedirlo suelto obliga a un `.first()` que puede devolver el disco de otro.
    """
    _set_cache(response)
    res = url_resolver.resolve_album_db(db, artist_slug, album_slug)
    _resolver_o_404(res, "album")
    return _album_payload(db, db.get(Album, res.entity_id))


@router.get("/albums/{slug}", response_model=PublicAlbumDetailOut, deprecated=True)
def public_album_detail(
    slug: str,
    response: Response,
    db: Session = Depends(get_db),
) -> PublicAlbumDetailOut:
    """OBSOLETO: usa `/albums/{artist_slug}/{album_slug}`.

    Se mantiene mientras queden clientes viejos, pero ya no puede devolver una
    fila al azar: si el slug está repetido en dos artistas, responde 409 en vez
    de elegir uno.
    """
    _set_cache(response)
    candidatos = db.query(Album).filter(Album.slug == slug).order_by(Album.id).all()
    if not candidatos:
        raise HTTPException(status_code=404, detail="album not found")
    if len(candidatos) > 1:
        raise HTTPException(
            status_code=409,
            detail=f"«{slug}» es el slug de {len(candidatos)} discos; "
                   "hace falta el artista para saber cuál",
        )
    return _album_payload(db, candidatos[0])


def _album_payload(db: Session, album: Album) -> PublicAlbumDetailOut:
    """Arma la ficha a partir del disco YA resuelto.

    Recibe el objeto, no un slug: así ninguna ruta puede colar un slug suelto.
    """
    songs = (
        db.query(Song)
        .filter(Song.album_id == album.id)
        .order_by(Song.track_number.nulls_last(), Song.id)
        .all()
    )
    artist = album.artist

    # Discos que no son de estudio: el tracklist es referencial y cada corte
    # enlaza a la grabación original en su disco. No hay filas `Song` propias
    # porque duplicarlas pondría dos páginas casi idénticas compitiendo.
    tracks_ref: list[PublicTrackOut] = []
    if not songs and album.kind not in ("studio", "ep"):
        filas = (
            db.query(AlbumTrack, Song, Album, Artist)
            .outerjoin(Song, AlbumTrack.song_id == Song.id)
            .outerjoin(Album, Song.album_id == Album.id)
            .outerjoin(Artist, Album.artist_id == Artist.id)
            .filter(AlbumTrack.album_id == album.id)
            .order_by(AlbumTrack.disc, AlbumTrack.position)
            .all()
        )
        for tr, song, alb, art in filas:
            tracks_ref.append(PublicTrackOut(
                slug=song.slug if song else "",
                title=tr.title_as_released,
                track_number=tr.position,
                youtube_id=song.youtube_id if song else None,
                duration_sec=tr.duration_sec or (song.duration_sec if song else None),
                youtube_duration_sec=song.youtube_duration_sec if song else None,
                # Un corte sin enlazar se muestra igual, pero sin link: nunca se
                # adivina a qué canción apunta.
                path=(f"/{art.slug}/{alb.slug}/{song.slug}"
                      if song and alb and art else None),
                from_album=alb.title if alb else None,
                from_year=alb.year if alb else None,
                is_rerecording=tr.is_rerecording,
            ))
    seo = _try_get_seo(db, "album", album.id)
    from app.services.entity_resolver import resolve_entities  # lazy
    resolved_ents = resolve_entities(db, (seo or {}).get("entities", []))
    return PublicAlbumDetailOut(
        jsonld_verificadas=_relaciones_tabla(db, "album", album.id),
        slug=album.slug,
        title=album.title,
        year=album.year,
        kind=album.kind,
        cover_url=album.cover_url,
        cover_is_back=bool(album.cover_is_back),
        artist=PublicArtistOut(
            slug=artist.slug, name=artist.name, active_years=artist.active_years,
        ),
        canonical_path=f"/{artist.slug}/{album.slug}",
        release_date=album.release_date.isoformat() if album.release_date else None,
        tracks=tracks_ref or [
            PublicTrackOut(
                slug=s.slug,
                title=s.title,
                track_number=s.track_number,
                youtube_id=s.youtube_id,
                duration_sec=s.duration_sec,
                youtube_duration_sec=s.youtube_duration_sec,
            )
            for s in songs
        ],
        seo_body=seo["body_md"] if seo else None,
        seo_body_videos=_body_videos(db, seo["body_md"] if seo else None),
        seo_meta_title=seo["meta_title"] if seo else None,
        seo_meta_description=seo["meta_description"] if seo else None,
        seo_h1=seo["h1"] if seo else None,
        entities=[PublicResolvedEntity(**e) for e in resolved_ents],
    )


@router.get(
    "/songs/{artist_slug}/{album_slug}/{song_slug}",
    response_model=PublicSongDetailOut,
)
def public_song_detail_scoped(
    artist_slug: str,
    album_slug: str,
    song_slug: str,
    response: Response,
    db: Session = Depends(get_db),
) -> PublicSongDetailOut:
    """Ficha de una canción resuelta por artista + disco + canción.

    Es el arreglo del fallo que servía la ficha de «Ama, ama, ama y ensancha el
    alma (en directo)» bajo la URL de Pedrá con un 200: resolver solo por el
    slug de canción y sacar el disco del segmento de la URL permitía que
    cualquier combinación colase. `songs.slug` es único DENTRO del álbum
    (`uq_songs_album_slug`), nunca globalmente.
    """
    _set_cache(response)
    res = url_resolver.resolve_song_db(db, artist_slug, album_slug, song_slug)
    _resolver_o_404(res, "song")
    return _song_payload(db, db.get(Song, res.entity_id))


@router.get("/songs/{slug}", response_model=PublicSongDetailOut, deprecated=True)
def public_song_detail(
    slug: str,
    response: Response,
    db: Session = Depends(get_db),
) -> PublicSongDetailOut:
    """OBSOLETO: usa `/songs/{artist_slug}/{album_slug}/{song_slug}`.

    Sin el disco no se puede desambiguar, así que un slug repetido responde 409
    en vez de devolver la primera fila por id.
    """
    _set_cache(response)
    candidatos = db.query(Song).filter(Song.slug == slug).order_by(Song.id).all()
    if not candidatos:
        raise HTTPException(status_code=404, detail="song not found")
    if len(candidatos) > 1:
        raise HTTPException(
            status_code=409,
            detail=f"«{slug}» es el slug de {len(candidatos)} canciones; "
                   "hace falta el disco para saber cuál",
        )
    return _song_payload(db, candidatos[0])


def _song_payload(db: Session, song: Song) -> PublicSongDetailOut:
    """Arma la ficha a partir de la canción YA resuelta. Ver `_album_payload`."""
    album = song.album
    artist = album.artist
    snippet = _snippet_lines(db, song.id)
    seo = _try_get_seo(db, "song", song.id)
    from app.services.entity_resolver import resolve_entities  # lazy
    resolved_ents = resolve_entities(db, (seo or {}).get("entities", []))
    return PublicSongDetailOut(
        jsonld_verificadas=_relaciones_tabla(db, "song", song.id),
        slug=song.slug,
        title=song.title,
        track_number=song.track_number,
        artist=PublicArtistOut(
            slug=artist.slug, name=artist.name, active_years=artist.active_years,
        ),
        album=PublicAlbumOut(
            slug=album.slug, title=album.title, year=album.year, kind=album.kind,
            cover_url=album.cover_url,
        ),
        canonical_path=f"/{artist.slug}/{album.slug}/{song.slug}",
        cover_url=song.cover_url,
        snippet=snippet,
        snippet_attribution=(
            f"Fragmento citado de «{song.title}». © sus autores · "
            "Letra completa en Genius"
        ),
        genius_url=song.genius_url,
        youtube_id=song.youtube_id,
        youtube_title=song.youtube_title,
        youtube_published_at=(
            song.youtube_published_at.isoformat()
            if song.youtube_published_at else None
        ),
        youtube_duration_sec=song.youtube_duration_sec,
        seo_body=seo["body_md"] if seo else None,
        seo_body_videos=_body_videos(db, seo["body_md"] if seo else None),
        seo_meta_title=seo["meta_title"] if seo else None,
        seo_meta_description=seo["meta_description"] if seo else None,
        seo_h1=seo["h1"] if seo else None,
        themes=[
            PublicTaxonomyPill(kind="theme", slug=t.slug, name=t.name)
            for t in song.themes
        ],
        places=[
            PublicTaxonomyPill(kind="place", slug=p.slug, name=p.name)
            for p in song.places
        ],
        concepts=[
            PublicTaxonomyPill(kind="concept", slug=c.slug, name=c.name)
            for c in song.concepts
        ],
        entities=[PublicResolvedEntity(**e) for e in resolved_ents],
        credits=_credits_for_song(db, song.id),
        lineup=_lineup_for_album(db, artist.id, album.year),
        related_songs=(
            _related_songs_by_embedding(db, song.id) or _related_songs(db, song.id)
        ),
    )


class PublicSearchHit(BaseModel):
    # 'artist' | 'album' | 'song' | 'person' | 'band' | 'theme' | 'place' | 'concept'
    kind: str
    slug: str
    title: str
    subtitle: str | None = None  # ej. "Extremoduro · 1996" para una canción
    url_path: str  # ruta canónica completa
    lyric_match: str | None = None  # verso citado si el match fue en letra


class PublicSearchOut(BaseModel):
    query: str
    results: list[PublicSearchHit]


class PublicSitemapEntry(BaseModel):
    url_path: str            # ej. "/extremoduro/agila/asco"
    last_modified: datetime  # generated_at o reviewed_at
    entity_type: str


@router.get("/sitemap-entries", response_model=list[PublicSitemapEntry])
def public_sitemap_entries(
    response: Response,
    db: Session = Depends(get_db),
) -> list[PublicSitemapEntry]:
    """Lista de entidades con seo_content publicado, para construir sitemap.xml.
    Devuelve la URL canónica relativa y la última fecha de revisión.

    OJO con `sc.slug`: es una copia denormalizada del slug de la entidad y se
    desincroniza en cuanto alguien renombra. La ruta se arma con el slug de la
    ENTIDAD (`ar3.slug`, `al_a.slug`, `s.slug`, `pe.slug`, `bd.slug`) porque
    usar el de `seo_content` hacía que el sitemap emitiera URLs cruzadas —
    canción de un disco colgando del slug de otro— que además devolvían 200.
    """
    _set_cache(response)
    from sqlalchemy import text
    try:
        rows = db.execute(text(
            """
            SELECT sc.entity_type,
                   sc.slug,
                   COALESCE(sc.reviewed_at, sc.generated_at) AS last_mod,
                   CASE
                     WHEN sc.entity_type='artist' THEN '/' || ar3.slug
                     WHEN sc.entity_type='album'  THEN '/' || ar.slug || '/' || al_a.slug
                     WHEN sc.entity_type='song'   THEN '/' || ar2.slug || '/' || al.slug || '/' || s.slug
                     WHEN sc.entity_type='person' THEN '/personas/' || pe.slug
                     WHEN sc.entity_type='band'   THEN
                       CASE WHEN bd.kind = 'label'
                            THEN '/sellos/' || bd.slug
                            ELSE '/grupos/' || bd.slug END
                   END AS url_path
            FROM seo_content sc
            LEFT JOIN artists ar3 ON sc.entity_type='artist' AND ar3.id = sc.entity_id
            LEFT JOIN albums al_a ON sc.entity_type='album' AND al_a.id = sc.entity_id
            LEFT JOIN artists ar  ON al_a.artist_id = ar.id
            LEFT JOIN songs s     ON sc.entity_type='song' AND s.id = sc.entity_id
            LEFT JOIN albums al   ON s.album_id = al.id
            LEFT JOIN artists ar2 ON al.artist_id = ar2.id
            LEFT JOIN persons pe  ON sc.entity_type='person' AND pe.id = sc.entity_id
            LEFT JOIN bands bd    ON sc.entity_type='band' AND bd.id = sc.entity_id
            WHERE sc.published = true
            ORDER BY sc.entity_type, sc.slug
            """
        )).all()
    except Exception:
        db.rollback()
        return []
    return [
        PublicSitemapEntry(
            url_path=r.url_path,
            last_modified=r.last_mod,
            entity_type=r.entity_type,
        )
        for r in rows if r.url_path
    ]


@router.get("/search", response_model=PublicSearchOut)
def public_search(
    q: str,
    response: Response,
    db: Session = Depends(get_db),
) -> PublicSearchOut:
    """Búsqueda pública SOLO por metadata (títulos de canción/álbum/artista).

    Deliberadamente NO busca en `lines.text` ni en `lyrics_clean`. Eso queda
    para el buscador semántico de la capa privada.
    """
    _set_cache(response)
    q = (q or "").strip()
    if len(q) < 2:
        return PublicSearchOut(query=q, results=[])
    pattern = f"%{q}%"

    out: list[PublicSearchHit] = []

    # Artistas
    artists = (
        db.query(Artist)
        .filter(Artist.name.ilike(pattern))
        .order_by(Artist.slug)
        .limit(5)
        .all()
    )
    for a in artists:
        out.append(PublicSearchHit(
            kind="artist", slug=a.slug, title=a.name,
            subtitle=a.active_years,
            url_path=f"/{a.slug}",
        ))

    # Álbumes
    albums = (
        db.query(Album, Artist)
        .join(Artist, Album.artist_id == Artist.id)
        .filter(Album.title.ilike(pattern))
        .order_by(Album.year)
        .limit(10)
        .all()
    )
    for album, artist in albums:
        out.append(PublicSearchHit(
            kind="album", slug=album.slug, title=album.title,
            subtitle=f"{artist.name} · {album.year}",
            url_path=f"/{artist.slug}/{album.slug}",
        ))

    # Canciones por título
    songs = (
        db.query(Song, Album, Artist)
        .join(Album, Song.album_id == Album.id)
        .join(Artist, Album.artist_id == Artist.id)
        .filter(Song.title.ilike(pattern))
        .order_by(Album.year, Song.track_number)
        .limit(20)
        .all()
    )
    seen_song_ids: set[int] = set()
    for song, album, artist in songs:
        seen_song_ids.add(song.id)
        out.append(PublicSearchHit(
            kind="song", slug=song.slug, title=song.title,
            subtitle=f"{artist.name} · {album.title} ({album.year})",
            url_path=f"/{artist.slug}/{album.slug}/{song.slug}",
        ))

    # Canciones por letra (lines.text). Devolvemos el primer verso que matchea
    # como `lyric_match` para que el usuario vea por qué aparece. Solo
    # canciones con seo_content publicado (las que tienen página pública).
    # Limitamos a 20 para no saturar.
    lyric_rows = db.execute(text(
        """
        SELECT DISTINCT ON (s.id)
            s.id, s.slug, s.title,
            al.slug AS album_slug, al.title AS album_title, al.year,
            ar.slug AS artist_slug, ar.name AS artist_name,
            l.text AS line_text
        FROM songs s
        JOIN albums al ON al.id = s.album_id
        JOIN artists ar ON ar.id = al.artist_id
        JOIN lines l ON l.song_id = s.id
        JOIN seo_content sc ON sc.entity_type = 'song' AND sc.entity_id = s.id
            AND sc.published = TRUE
        WHERE l.text ILIKE :pattern
        ORDER BY s.id, l.line_index
        LIMIT 20
        """
    ), {"pattern": pattern}).all()
    for r in lyric_rows:
        if r.id in seen_song_ids:
            continue  # ya estaba por match de título
        seen_song_ids.add(r.id)
        # Cita corta del verso (máx 100 chars).
        verse = (r.line_text or "").strip()
        if len(verse) > 100:
            verse = verse[:97].rstrip() + "…"
        out.append(PublicSearchHit(
            kind="song", slug=r.slug, title=r.title,
            subtitle=f"{r.artist_name} · {r.album_title} ({r.year})",
            url_path=f"/{r.artist_slug}/{r.album_slug}/{r.slug}",
            lyric_match=verse,
        ))

    # Knowledge graph + taxonomías. Matching insensible a acentos vía la
    # extensión `unaccent` (ya instalada en initial_schema). Usamos SQL crudo
    # con `unaccent(col) ILIKE unaccent(:pattern)` para que "nuñez" matchee
    # "Núñez" y "leon" matchee "León".
    from app.db.models import Band as _Band  # lazy

    # Personas (full_name o stage_name) → /personas/{slug}
    person_rows = db.execute(text(
        """
        SELECT slug, full_name, stage_name
        FROM persons
        WHERE (unaccent(full_name) ILIKE unaccent(:pattern)
           OR unaccent(COALESCE(stage_name, '')) ILIKE unaccent(:pattern))
          -- sin ficha publicada no existe para el público (person_visibility)
          AND EXISTS (SELECT 1 FROM seo_content sc WHERE sc.entity_type = 'person'
                      AND sc.entity_id = persons.id AND sc.published)
        ORDER BY full_name
        LIMIT 8
        """
    ), {"pattern": pattern}).all()
    for r in person_rows:
        out.append(PublicSearchHit(
            kind="person", slug=r.slug, title=r.full_name,
            subtitle=r.stage_name,
            url_path=f"/personas/{r.slug}",
        ))

    # Grupos / sellos afines (bands.name) → /grupos/{slug}
    band_rows = db.execute(text(
        """
        SELECT slug, name, kind
        FROM bands
        WHERE unaccent(name) ILIKE unaccent(:pattern)
        ORDER BY name
        LIMIT 8
        """
    ), {"pattern": pattern}).all()
    for r in band_rows:
        is_label = r.kind == "label"
        out.append(PublicSearchHit(
            kind="band", slug=r.slug, title=r.name,
            subtitle="Sello discográfico" if is_label else "Grupo",
            url_path=f"/sellos/{r.slug}" if is_label else f"/grupos/{r.slug}",
        ))

    # Taxonomías: themes / places / concepts → /temas | /lugares | /conceptos
    _taxonomies = [
        ("themes", "theme", "/temas", "Tema"),
        ("places", "place", "/lugares", "Lugar"),
        ("concepts", "concept", "/conceptos", "Concepto"),
    ]
    for table, kind, prefix, label in _taxonomies:
        tax_rows = db.execute(text(
            f"""
            SELECT slug, name
            FROM {table}
            WHERE unaccent(name) ILIKE unaccent(:pattern)
            ORDER BY name
            LIMIT 6
            """
        ), {"pattern": pattern}).all()
        for r in tax_rows:
            out.append(PublicSearchHit(
                kind=kind, slug=r.slug, title=r.name,
                subtitle=label,
                url_path=f"{prefix}/{r.slug}",
            ))

    return PublicSearchOut(query=q, results=out[:30])


# --------------------------------------------------------------------------- #
# Taxonomías (Fase 2): themes / places / concepts
# --------------------------------------------------------------------------- #
class PublicTaxonomyListItem(BaseModel):
    slug: str
    name: str
    description: str | None = None
    song_count: int


class PublicTaxonomySongRef(BaseModel):
    title: str
    url_path: str
    artist_name: str
    album_title: str
    year: int | None = None


class PublicTaxonomyDetailOut(BaseModel):
    # Relaciones verificadas de `entity_relations` (fase 1); la web las fusiona y las pinta.
    jsonld_verificadas: dict | None = None
    slug: str
    name: str
    description: str | None = None
    kind: str  # 'theme' | 'place' | 'concept'
    extra: dict | None = None  # places: {geo_lat, geo_lng}
    songs: list[PublicTaxonomySongRef]
    image_url: str | None = None
    image_attribution: str | None = None
    seo_body: str | None = None
    # Vídeos embebidos EN el cuerpo con metadatos reales (título, fecha), para su
    # VideoObject. Solo los que tienen ficha en `related_videos`.
    seo_body_videos: list[PublicRelatedVideo] = []
    seo_meta_title: str | None = None
    seo_meta_description: str | None = None
    entities: list[PublicResolvedEntity] = []


# El criterio de «esto es un directo» vive en `url_resolver`: lo usan también el
# resolvedor de URLs y el barrido, y tenerlo duplicado era garantía de que un día
# divergieran.
_is_live_version = url_resolver.is_live_version
_base_slug = url_resolver.base_slug


def _dedupe_studio_vs_live(songs):
    """Si en la lista hay versión estudio + versión en directo de la misma
    canción, mantenemos solo la de estudio. Si solo existe la versión en
    directo, esa entra. Las canciones únicas no se ven afectadas.

    `songs` es iterable de objetos Song (no de SongRefs). Devuelve lista.
    """
    songs = list(songs)
    studio_bases: set[str] = {
        s.slug for s in songs if not _is_live_version(s.slug, s.title)
    }
    out = []
    for s in songs:
        if _is_live_version(s.slug, s.title) and _base_slug(s.slug) in studio_bases:
            continue
        out.append(s)
    return out


def _published_songs(db: Session, songs) -> list:
    """Filtra canciones cuyo seo_content esté publicado. Devuelve lista."""
    out = []
    for s in songs:
        pub = db.query(SeoContent).filter(
            SeoContent.entity_type == "song",
            SeoContent.entity_id == s.id,
            SeoContent.published.is_(True),
        ).first()
        if pub:
            out.append(s)
    return out


# Umbral de canciones para exponer un hub. Themes/concepts requieren al menos
# 2 (evita thin content para temas abstractos repetibles). Places admiten 1
# porque un lugar geográfico nombrado en una sola canción ya tiene entidad y
# es contenido SEO valioso (ej. El Piornal en *Viajando por el interior*).
_MIN_SONGS_BY_KIND = {"theme": 2, "concept": 2, "place": 1}


def _list_taxonomy(
    db: Session, model, kind: str = "theme"
) -> list[PublicTaxonomyListItem]:
    """Lista todas las entradas con count de canciones publicadas (dedup
    estudio vs directo). Aplica umbral mínimo según `kind`."""
    rows = (
        db.query(model)
        .order_by(model.name)
        .all()
    )
    threshold = _MIN_SONGS_BY_KIND.get(kind, 2)
    result: list[PublicTaxonomyListItem] = []
    for r in rows:
        published = _published_songs(db, r.songs)
        deduped = _dedupe_studio_vs_live(published)
        count = len(deduped)
        if count < threshold:
            # Lugares relevantes con artículo propio se muestran aunque no
            # aparezcan en canciones: su valor es biográfico, no de cancionero
            # (ej. Bilbao, Barakaldo, Muxika). Themes/concepts siguen exigiendo
            # canciones (son símbolos del cancionero).
            if not (kind == "place" and _try_get_seo(db, kind, r.id)):
                continue
        result.append(PublicTaxonomyListItem(
            slug=r.slug, name=r.name, description=r.description, song_count=count,
        ))
    return result


def _detail_taxonomy(
    db: Session, model, slug: str, kind: str
) -> PublicTaxonomyDetailOut:
    row = db.query(model).filter(model.slug == slug).first()
    if not row:
        raise HTTPException(status_code=404, detail=f"{kind} not found")

    published = _published_songs(db, row.songs)
    deduped = _dedupe_studio_vs_live(published)

    songs: list[PublicTaxonomySongRef] = []
    for s in deduped:
        al = s.album
        ar = al.artist
        songs.append(PublicTaxonomySongRef(
            title=s.title,
            url_path=f"/{ar.slug}/{al.slug}/{s.slug}",
            artist_name=ar.name,
            album_title=al.title,
            year=al.year,
        ))

    threshold = _MIN_SONGS_BY_KIND.get(kind, 2)
    # seo_content editorial de la taxonomía (entity_type == kind)
    seo = _try_get_seo(db, kind, row.id)
    if len(songs) < threshold and not (kind == "place" and seo):
        # Coherente con _list_taxonomy. Los lugares con artículo propio se
        # muestran aunque no aparezcan en canciones (valor biográfico).
        raise HTTPException(status_code=404, detail=f"{kind} sin suficientes canciones publicadas")

    extra = None
    if kind == "place" and (row.geo_lat or row.geo_lng):
        extra = {"geo_lat": float(row.geo_lat) if row.geo_lat else None,
                 "geo_lng": float(row.geo_lng) if row.geo_lng else None,
                 "kind": row.kind}

    from app.services.entity_resolver import resolve_entities  # lazy
    resolved_ents = resolve_entities(db, (seo or {}).get("entities", []))

    return PublicTaxonomyDetailOut(
        # Temas y conceptos también: un tema puede tener relaciones verificadas
        # (`about`, `isPartOf`…) igual que un lugar (plan de relaciones, 18-11-2026).
        jsonld_verificadas=_relaciones_tabla(db, kind, row.id),
        slug=row.slug,
        name=row.name,
        description=row.description,
        kind=kind,
        extra=extra,
        songs=songs,
        image_url=row.image_url,
        image_attribution=row.image_attribution,
        seo_body=seo["body_md"] if seo else None,
        seo_body_videos=_body_videos(db, seo["body_md"] if seo else None),
        seo_meta_title=seo["meta_title"] if seo else None,
        seo_meta_description=seo["meta_description"] if seo else None,
        entities=[PublicResolvedEntity(**e) for e in resolved_ents],
    )


@router.get("/themes", response_model=list[PublicTaxonomyListItem])
def public_themes_list(response: Response, db: Session = Depends(get_db)):
    _set_cache(response)
    return _list_taxonomy(db, Theme, kind="theme")


@router.get("/themes/{slug}", response_model=PublicTaxonomyDetailOut)
def public_theme_detail(slug: str, response: Response, db: Session = Depends(get_db)):
    _set_cache(response)
    return _detail_taxonomy(db, Theme, slug, "theme")


@router.get("/places", response_model=list[PublicTaxonomyListItem])
def public_places_list(response: Response, db: Session = Depends(get_db)):
    _set_cache(response)
    return _list_taxonomy(db, Place, kind="place")


@router.get("/places/{slug}", response_model=PublicTaxonomyDetailOut)
def public_place_detail(slug: str, response: Response, db: Session = Depends(get_db)):
    _set_cache(response)
    return _detail_taxonomy(db, Place, slug, "place")


@router.get("/concepts", response_model=list[PublicTaxonomyListItem])
def public_concepts_list(response: Response, db: Session = Depends(get_db)):
    _set_cache(response)
    return _list_taxonomy(db, Concept, kind="concept")


@router.get("/concepts/{slug}", response_model=PublicTaxonomyDetailOut)
def public_concept_detail(slug: str, response: Response, db: Session = Depends(get_db)):
    _set_cache(response)
    return _detail_taxonomy(db, Concept, slug, "concept")


# --------------------------------------------------------------------------- #
# Blog (Fase 3): /blog y /blog/{slug}
# --------------------------------------------------------------------------- #
from app.db.models import BandMembership, Person, Post  # noqa: E402


# --------------------------------------------------------------------------- #
# Personas (knowledge graph)
# --------------------------------------------------------------------------- #
def _related_videos_for(
    db: Session, entity_type: str, slug: str
) -> list[PublicRelatedVideo]:
    """Vídeos relacionados anclados a (entity_type, slug). Defensivo: si la
    tabla aún no existe (pre-migración) o falla la consulta, devuelve []."""
    try:
        from app.db.models import RelatedVideo, RelatedVideoEntity  # lazy
        rows = (
            db.query(RelatedVideo)
            .join(RelatedVideoEntity, RelatedVideoEntity.video_id == RelatedVideo.id)
            .filter(
                RelatedVideoEntity.entity_type == entity_type,
                RelatedVideoEntity.entity_slug == slug,
            )
            .order_by(RelatedVideo.upload_date.desc().nullslast(), RelatedVideo.id)
            .all()
        )
    except Exception:
        db.rollback()
        return []
    return [
        PublicRelatedVideo(
            youtube_id=v.youtube_id,
            title=v.title,
            kind=v.kind,
            upload_date=fecha_de_subida(v),
        )
        for v in rows
    ]


class PublicPersonMembership(BaseModel):
    artist_slug: str
    artist_name: str
    role: str
    era: str | None = None
    is_founder: bool = False
    is_current: bool = False


class PublicPersonListItem(BaseModel):
    slug: str
    full_name: str
    stage_name: str | None = None
    birth_date: str | None = None
    death_date: str | None = None
    image_url: str | None = None
    # Para que todas las tarjetas del hub digan lo mismo (petición de David,
    # 10-11-2026): su papel, cuando el nombre real no aporta nada, y el año de
    # nacimiento si solo consta el año (data/person_jsonld.yaml).
    papel: str | None = None
    birth_year: str | None = None


class PublicWikidataRef(BaseModel):
    """Referencia a una entidad Wikidata (banda, obra, ocupación). Permite
    enlazar el knowledge graph con entidades externas sin sumarlas a
    nuestro corpus de Artists.

    `internal_url`: si tenemos página propia de esa entidad (Artist/Band/Person),
    la ruta interna; el frontend enlaza ahí en vez de a Wikipedia."""
    name: str
    wikidata_id: str
    wikidata_url: str
    wikipedia_url: str | None = None
    internal_url: str | None = None


def _internal_url_for(db: Session, wikidata_id: str | None, name: str | None) -> str | None:
    """Ruta interna si existe página propia para esa entidad (por wikidata_id o
    nombre). Permite enlazar dentro del sitio en vez de a Wikipedia."""
    from app.db.models import Band as _B
    norm = (name or "").strip().lower()
    # 1) Artist del corpus (Extremoduro/Robe)
    arts = db.query(Artist).all()
    for a in arts:
        if norm and a.name.strip().lower() == norm:
            return f"/{a.slug}"
    # 2) Band (por wikidata_id o nombre)
    bq = db.query(_B)
    band = None
    if wikidata_id:
        band = bq.filter(_B.wikidata_id == wikidata_id).first()
    if not band and norm:
        band = next((b for b in bq.all() if b.name.strip().lower() == norm), None)
    if band:
        return f"/grupos/{band.slug}"
    # 3) Person (por wikidata_id o nombre/stage_name), solo si tiene ficha publicada
    from app.services.person_visibility import persona_publicada  # lazy
    pq = db.query(Person).filter(persona_publicada())
    per = None
    if wikidata_id:
        per = pq.filter(Person.wikidata_id == wikidata_id).first()
    if not per and norm:
        per = next(
            (p for p in pq.all()
             if p.full_name.strip().lower() == norm
             or (p.stage_name or "").strip().lower() == norm),
            None,
        )
    if per:
        return f"/personas/{per.slug}"
    return None


def _ref_with_internal(db: Session, ref: dict) -> PublicWikidataRef:
    return PublicWikidataRef(
        name=ref.get("name"),
        wikidata_id=ref.get("wikidata_id"),
        wikidata_url=ref.get("wikidata_url"),
        wikipedia_url=ref.get("wikipedia_url"),
        internal_url=_internal_url_for(db, ref.get("wikidata_id"), ref.get("name")),
    )


class PublicPersonDetailOut(PublicPersonListItem):
    birth_place: str | None = None
    bio_short: str | None = None
    wikipedia_url: str | None = None
    wikidata_id: str | None = None
    image_attribution: str | None = None
    image_license: str | None = None
    image_source_url: str | None = None
    instruments: list[str] = []
    memberships: list[PublicPersonMembership] = []
    other_bands: list[PublicWikidataRef] = []
    notable_works: list[PublicWikidataRef] = []
    occupations: list[PublicWikidataRef] = []
    seo_body: str | None = None
    # Vídeos embebidos EN el cuerpo con metadatos reales (título, fecha), para su
    # VideoObject. Solo los que tienen ficha en `related_videos`.
    seo_body_videos: list[PublicRelatedVideo] = []
    seo_meta_title: str | None = None
    seo_meta_description: str | None = None
    schema_jsonld: dict | None = None
    entities: list["PublicResolvedEntity"] = []
    related_videos: list[PublicRelatedVideo] = []
    # Relaciones curadas (data/person_jsonld.yaml), ya resueltas a @id. El frontend
    # las fusiona en el nodo Person.
    jsonld_relaciones: dict | None = None
    # Relaciones verificadas de `entity_relations`, ya resueltas a @id. Van aparte de
    # las curadas porque se fusionan sin duplicar (`web/lib/relaciones-jsonld.ts`).
    jsonld_verificadas: dict | None = None


@router.get("/persons", response_model=list[PublicPersonListItem])
def public_persons_list(
    response: Response,
    db: Session = Depends(get_db),
) -> list[PublicPersonListItem]:
    _set_cache(response)
    from app.services.person_visibility import persona_publicada  # lazy
    persons = (
        db.query(Person)
        .filter(persona_publicada())
        .order_by(Person.full_name)
        .all()
    )
    papeles = _papeles(db, persons)
    from app.services.person_jsonld import _cargar as _curadas  # lazy
    curadas = _curadas()
    out = []
    for p in persons:
        anyo = str((curadas.get(p.slug) or {}).get("birthDate") or "")
        out.append(PublicPersonListItem(
            slug=p.slug,
            full_name=p.full_name,
            stage_name=p.stage_name,
            birth_date=p.birth_date.isoformat() if p.birth_date else None,
            death_date=p.death_date.isoformat() if p.death_date else None,
            image_url=p.image_url,
            papel=papeles.get(p.id),
            birth_year=anyo if len(anyo) == 4 and anyo.isdigit() else None,
        ))
    return out


def _papeles(db: Session, persons: list) -> dict[int, str]:
    """El papel de cada persona en una frase corta, para la tarjeta del hub.

    Primero su membresía principal en el corpus («Batería de Extremoduro»); si no
    tiene, su oficio (Wikidata o data/person_jsonld.yaml). Si no consta nada, nada:
    no se inventa.
    """
    from app.services.person_jsonld import _cargar as _curadas  # lazy

    out: dict[int, str] = {}
    filas = (db.query(BandMembership, Artist)
             .join(Artist, BandMembership.artist_id == Artist.id)
             .order_by(BandMembership.position, BandMembership.era).all())
    for m, a in filas:
        if m.person_id not in out and m.role:
            out[m.person_id] = f"{m.role[:1].upper()}{m.role[1:]} de {a.name}"
    curadas = _curadas()
    for p in persons:
        if p.id in out:
            continue
        oficios = [o.get("name") for o in (p.occupations or []) if o.get("name")]
        oficios += [o.get("name") for o in (curadas.get(p.slug) or {}).get("hasOccupation") or []
                    if isinstance(o, dict) and o.get("name")]
        if oficios:
            out[p.id] = f"{oficios[0][:1].upper()}{oficios[0][1:]}"
    return out


def _relaciones_curadas(db: Session, slug: str) -> dict | None:
    """Las relaciones de data/person_jsonld.yaml. Un yaml roto no tumba la ficha."""
    from app.services.person_jsonld import relaciones  # lazy

    try:
        return relaciones(db, slug)
    except Exception:  # noqa: BLE001
        logger.warning("person_jsonld: no se pudieron resolver las relaciones de %s", slug,
                       exc_info=True)
        return None


def _relaciones_tabla(db: Session, tipo: str, ident: int) -> dict | None:
    """Las relaciones verificadas de `entity_relations` (fase 1 del plan de datos
    estructurados). Con la tabla vacía devuelve None y la ficha sale idéntica."""
    from app.services.relations import jsonld_de  # lazy

    try:
        return jsonld_de(db, tipo, ident)
    except Exception:  # noqa: BLE001
        logger.warning("relations: no se pudieron leer las de %s:%s", tipo, ident,
                       exc_info=True)
        return None


@router.get("/persons/{slug}", response_model=PublicPersonDetailOut)
def public_person_detail(
    slug: str,
    response: Response,
    db: Session = Depends(get_db),
) -> PublicPersonDetailOut:
    _set_cache(response)
    from app.services.person_visibility import persona_publicada  # lazy
    # Sin ficha publicada, la persona no existe para el público: 404, no una
    # página con solo los datos de Wikidata (person_visibility).
    person = db.query(Person).filter(Person.slug == slug, persona_publicada()).first()
    if not person:
        raise HTTPException(status_code=404, detail="person not found")

    memberships_raw = (
        db.query(BandMembership, Artist)
        .join(Artist, BandMembership.artist_id == Artist.id)
        .filter(BandMembership.person_id == person.id)
        .order_by(BandMembership.position, BandMembership.era)
        .all()
    )
    memberships = [
        PublicPersonMembership(
            artist_slug=a.slug,
            artist_name=a.name,
            role=m.role,
            era=m.era,
            is_founder=m.is_founder,
            is_current=m.is_current,
        )
        for m, a in memberships_raw
    ]

    # SEO content si está publicado
    seo = (
        db.query(SeoContent)
        .filter(
            SeoContent.entity_type == "person",
            SeoContent.entity_id == person.id,
            SeoContent.published.is_(True),
        )
        .first()
    )

    from app.services.entity_resolver import resolve_entities  # lazy
    resolved_ents = resolve_entities(db, (seo.entities if seo else []) or [])

    return PublicPersonDetailOut(
        slug=person.slug,
        full_name=person.full_name,
        stage_name=person.stage_name,
        birth_date=person.birth_date.isoformat() if person.birth_date else None,
        death_date=person.death_date.isoformat() if person.death_date else None,
        birth_place=person.birth_place,
        bio_short=person.bio_short,
        wikipedia_url=person.wikipedia_url,
        wikidata_id=person.wikidata_id,
        image_url=person.image_url,
        image_attribution=person.image_attribution,
        image_license=person.image_license,
        image_source_url=person.image_source_url,
        instruments=[
            i["name"]
            for i in (person.instruments or [])
            if isinstance(i, dict) and i.get("name")
        ],
        memberships=memberships,
        other_bands=[
            _ref_with_internal(db, b) for b in (person.other_bands or [])
        ],
        notable_works=[
            _ref_with_internal(db, w) for w in (person.notable_works or [])
        ],
        occupations=[
            PublicWikidataRef(**o) for o in (person.occupations or [])
        ],
        jsonld_relaciones=_relaciones_curadas(db, person.slug),
        jsonld_verificadas=_relaciones_tabla(db, "person", person.id),
        seo_body=seo.body_md if seo else None,
        seo_body_videos=_body_videos(db, seo.body_md if seo else None),
        seo_meta_title=seo.meta_title if seo else None,
        seo_meta_description=seo.meta_description if seo else None,
        schema_jsonld=seo.schema_jsonld if seo else None,
        entities=[PublicResolvedEntity(**e) for e in resolved_ents],
        related_videos=_related_videos_for(db, "person", person.slug),
    )


# --------------------------------------------------------------------------- #
# Grupos / sellos (sección /grupos) — espejo de Personas para el universo afín
# --------------------------------------------------------------------------- #
class PublicBandListItem(BaseModel):
    slug: str
    name: str
    kind: str = "band"
    founded_year: int | None = None
    dissolved_year: int | None = None
    image_url: str | None = None


class PublicBandDetailOut(PublicBandListItem):
    bio_short: str | None = None
    related_note: str | None = None
    wikipedia_url: str | None = None
    wikidata_id: str | None = None
    image_attribution: str | None = None
    image_license: str | None = None
    image_source_url: str | None = None
    members: list[str] = []
    # Ruta de la ficha de cada miembro de `members` (por su nombre tal cual sale ahí),
    # solo si la relación de pertenencia está verificada y la persona tiene ficha.
    members_rutas: dict[str, str] = {}
    seo_body: str | None = None
    # Vídeos embebidos EN el cuerpo con metadatos reales (título, fecha), para su
    # VideoObject. Solo los que tienen ficha en `related_videos`.
    seo_body_videos: list[PublicRelatedVideo] = []
    seo_meta_title: str | None = None
    seo_meta_description: str | None = None
    schema_jsonld: dict | None = None
    entities: list["PublicResolvedEntity"] = []
    related_videos: list[PublicRelatedVideo] = []
    # Relaciones verificadas de `entity_relations`, ya resueltas a @id; el frontend
    # las fusiona en el nodo del grupo o del sello.
    jsonld_verificadas: dict | None = None


def _band_members(raw) -> list[str]:
    """Normaliza el JSONB `members` (puede ser lista de strings o de dicts)
    a una lista de nombres legibles."""
    out: list[str] = []
    for m in raw or []:
        if isinstance(m, str):
            out.append(m)
        elif isinstance(m, dict):
            name = m.get("name") or m.get("nombre")
            if name:
                role = m.get("role") or m.get("rol")
                out.append(f"{name} · {role}" if role else name)
    return out


def _rutas_de_miembros(db: Session, band, miembros: list[str]) -> dict[str, str]:
    """Enlaza la formación por IDENTIDAD, no por nombre suelto: solo se buscan las
    personas con una relación `member`/`memberOf` VERIFICADA con este grupo, y dentro de
    ellas el nombre de la formación tiene que ser su nombre artístico o su nombre
    completo (o el principio de este: «Rosendo Mercado» es Rosendo Mercado Ruiz)."""
    from app.db.models import EntityRelation, Person  # lazy
    from app.services.entity_resolver import _normalize  # lazy
    from app.services.person_visibility import ids_publicadas  # lazy

    if not miembros:
        return {}
    ids: set[int] = set()
    for r in db.query(EntityRelation).filter(EntityRelation.status == "verificada",
                                             EntityRelation.predicate.in_(("member", "memberOf"))):
        if r.subject_type == "band" and r.subject_id == band.id and r.object_type == "person":
            ids.add(r.object_id)
        elif r.object_type == "band" and r.object_id == band.id and r.subject_type == "person":
            ids.add(r.subject_id)
    ids &= ids_publicadas(db)
    if not ids:
        return {}
    personas = db.query(Person).filter(Person.id.in_(ids)).all()
    out: dict[str, str] = {}
    for m in miembros:
        nombre = _normalize(m.split(" · ")[0])
        for p in personas:
            completo = _normalize(p.full_name or "")
            if nombre and (nombre == _normalize(p.stage_name or "") or nombre == completo
                           or completo.startswith(nombre + " ")):
                out[m] = f"/personas/{p.slug}"
                break
    return out


@router.get("/bands", response_model=list[PublicBandListItem])
def public_bands_list(
    response: Response,
    db: Session = Depends(get_db),
) -> list[PublicBandListItem]:
    _set_cache(response)
    from app.db.models import Band  # lazy
    from app.services.person_visibility import banda_publicada  # lazy
    bands = db.query(Band).filter(banda_publicada()).order_by(Band.name).all()
    return [
        PublicBandListItem(
            slug=b.slug,
            name=b.name,
            kind=b.kind or "band",
            founded_year=b.founded_year,
            dissolved_year=b.dissolved_year,
            image_url=b.image_url,
        )
        for b in bands
    ]


@router.get("/bands/{slug}", response_model=PublicBandDetailOut)
def public_band_detail(
    slug: str,
    response: Response,
    db: Session = Depends(get_db),
) -> PublicBandDetailOut:
    _set_cache(response)
    from app.db.models import Band  # lazy
    band = db.query(Band).filter(Band.slug == slug).first()
    if not band:
        raise HTTPException(status_code=404, detail="band not found")

    seo = (
        db.query(SeoContent)
        .filter(
            SeoContent.entity_type == "band",
            SeoContent.entity_id == band.id,
            SeoContent.published.is_(True),
        )
        .first()
    )
    # Sin ficha publicada no existe (misma regla que las personas, 18-11-2026).
    if seo is None:
        raise HTTPException(status_code=404, detail="band not found")

    from app.services.entity_resolver import resolve_entities  # lazy
    resolved_ents = resolve_entities(db, (seo.entities if seo else []) or [])

    return PublicBandDetailOut(
        slug=band.slug,
        name=band.name,
        kind=band.kind or "band",
        founded_year=band.founded_year,
        dissolved_year=band.dissolved_year,
        bio_short=band.bio_short,
        related_note=band.related_note,
        wikipedia_url=band.wikipedia_url,
        wikidata_id=band.wikidata_id,
        image_url=band.image_url,
        image_attribution=band.image_attribution,
        image_license=band.image_license,
        image_source_url=band.image_source_url,
        members=_band_members(band.members),
        members_rutas=_rutas_de_miembros(db, band, _band_members(band.members)),
        seo_body=seo.body_md if seo else None,
        seo_body_videos=_body_videos(db, seo.body_md if seo else None),
        seo_meta_title=seo.meta_title if seo else None,
        seo_meta_description=seo.meta_description if seo else None,
        schema_jsonld=seo.schema_jsonld if seo else None,
        entities=[PublicResolvedEntity(**e) for e in resolved_ents],
        related_videos=_related_videos_for(db, "band", band.slug),
        jsonld_verificadas=_relaciones_tabla(
            db, "label" if band.kind == "label" else "band", band.id),
    )


# --- Libros (/libros) -------------------------------------------------------


class PublicBookListItem(BaseModel):
    slug: str
    title: str
    subtitle: str | None = None
    authors: list[str] = []
    year: int | None = None
    kind: str = "biografia"
    availability: str = "new"
    cover_url: str | None = None
    summary: str | None = None


class PublicBookDetailOut(PublicBookListItem):
    publisher: str | None = None
    isbn: str | None = None
    pages: int | None = None
    language: str = "es"
    cover_attribution: str | None = None
    body_md: str | None = None
    buy_links: list[dict] = []
    about: list[str] = []
    meta_title: str | None = None
    meta_description: str | None = None
    jsonld_verificadas: dict | None = None


@router.get("/books", response_model=list[PublicBookListItem])
def public_books_list(
    response: Response,
    db: Session = Depends(get_db),
) -> list[PublicBookListItem]:
    _set_cache(response)
    from app.db.models import Book  # lazy

    books = db.query(Book).order_by(Book.sort_order, Book.year).all()
    return [
        PublicBookListItem(
            slug=b.slug,
            title=b.title,
            subtitle=b.subtitle,
            authors=list(b.authors or []),
            year=b.year,
            kind=b.kind or "biografia",
            availability=b.availability or "new",
            cover_url=b.cover_url,
            summary=b.summary,
        )
        for b in books
    ]


@router.get("/books/{slug}", response_model=PublicBookDetailOut)
def public_book_detail(
    slug: str,
    response: Response,
    db: Session = Depends(get_db),
) -> PublicBookDetailOut:
    _set_cache(response)
    from app.db.models import Book  # lazy

    book = db.query(Book).filter(Book.slug == slug).first()
    if not book:
        raise HTTPException(status_code=404, detail="book not found")
    return PublicBookDetailOut(
        slug=book.slug,
        title=book.title,
        subtitle=book.subtitle,
        authors=list(book.authors or []),
        year=book.year,
        kind=book.kind or "biografia",
        availability=book.availability or "new",
        cover_url=book.cover_url,
        summary=book.summary,
        publisher=book.publisher,
        isbn=book.isbn,
        pages=book.pages,
        language=book.language or "es",
        cover_attribution=book.cover_attribution,
        body_md=book.body_md,
        buy_links=list(book.buy_links or []),
        about=list(book.about or []),
        meta_title=book.meta_title,
        meta_description=book.meta_description,
        jsonld_verificadas=_relaciones_tabla(db, "book", book.id),
    )


class PublicPostListItem(BaseModel):
    slug: str
    kind: str
    title: str
    excerpt: str | None = None
    hero_image_url: str | None = None
    published_at: datetime


class PublicPostVideo(BaseModel):
    youtube_id: str
    title: str | None = None
    upload_date: str | None = None  # ISO-8601
    channel: str | None = None


class PublicPostDetail(PublicPostListItem):
    body_md: str
    meta_title: str | None = None
    meta_description: str | None = None
    source_url: str | None = None
    source_name: str | None = None
    anniversary_year: int | None = None
    hero_image_alt: str | None = None
    hero_image_attribution: str | None = None
    # Licencia CC de la cabecera, si consta: {license_name, license_url, creators,
    # copyright_notice, acquire_license_page}. Ver `image_license`.
    hero_image_rights: dict | None = None
    hero_image_source_url: str | None = None
    entities: list[PublicResolvedEntity] = []
    video: PublicPostVideo | None = None
    videos: list[PublicPostVideo] = []


@router.get("/posts", response_model=list[PublicPostListItem])
def public_posts_list(
    response: Response,
    db: Session = Depends(get_db),
    limit: int = 30,
) -> list[PublicPostListItem]:
    _set_cache(response)
    rows = (
        db.query(Post)
        .filter(Post.status == "published")
        .order_by(Post.published_at.desc())
        .limit(min(limit, 100))
        .all()
    )
    return [
        PublicPostListItem(
            slug=p.slug,
            kind=p.kind,
            title=p.title,
            excerpt=p.excerpt,
            hero_image_url=p.hero_image_url,
            published_at=p.published_at,
        )
        for p in rows
    ]


class PublicPostSitemapItem(BaseModel):
    slug: str
    published_at: datetime | None = None


@router.get("/posts/sitemap", response_model=list[PublicPostSitemapItem])
def public_posts_sitemap(response: Response, db: Session = Depends(get_db)):
    """TODOS los posts publicados, para el sitemap. `/posts` lleva límite (30 por
    defecto) y el sitemap lo usaba: cada post nuevo sacaba del sitemap al más antiguo
    (18-11-2026: 45 publicados, 30 en el sitemap)."""
    _set_cache(response)
    rows = (
        db.query(Post.slug, Post.published_at)
        .filter(Post.status == "published")
        .order_by(Post.published_at.desc())
        .all()
    )
    return [PublicPostSitemapItem(slug=s, published_at=p) for s, p in rows]


@router.get("/posts/mentioning", response_model=list[PublicPostListItem])
def public_posts_mentioning(
    slug: str,
    response: Response,
    limit: int = 6,
    db: Session = Depends(get_db),
) -> list[PublicPostListItem]:
    """Devuelve posts publicados que tengan en `entities` al menos una
    referencia cuyo `slug_hint` coincida con el parámetro `slug`.
    Sirve para mostrar bloques "Mencionado en" en páginas de
    persona/artist/album/song.
    """
    _set_cache(response)
    if not slug or len(slug) > 120:
        return []
    # Postgres JSONB: WHERE entities @> '[{"slug_hint": "X"}]'
    rows = (
        db.query(Post)
        .filter(Post.status == "published")
        .filter(Post.entities.contains([{"slug_hint": slug}]))
        .order_by(Post.published_at.desc())
        .limit(min(limit, 20))
        .all()
    )
    return [
        PublicPostListItem(
            slug=p.slug,
            kind=p.kind,
            title=p.title,
            excerpt=p.excerpt,
            hero_image_url=p.hero_image_url,
            published_at=p.published_at,
        )
        for p in rows
    ]


_related_posts_cache: dict | None = None


def _load_related_posts() -> dict:
    """Carga (cacheado) el mapa de posts relevantes por página (lo escribe
    scripts/seo/related_posts.py). {} si no existe."""
    global _related_posts_cache
    if _related_posts_cache is None:
        import json
        try:
            with open("/app/data/related_posts.json", encoding="utf-8") as f:
                _related_posts_cache = json.load(f)
        except Exception:  # noqa: BLE001
            _related_posts_cache = {}
    return _related_posts_cache


@router.get("/posts/related", response_model=list[PublicPostListItem])
def public_posts_related(
    entity_type: str,
    slug: str,
    response: Response,
    db: Session = Depends(get_db),
) -> list[PublicPostListItem]:
    """Posts del blog más relevantes (precalculados, híbrido entidades +
    semántica) para una página SEO. Módulo "En el diario", máximo 3."""
    _set_cache(response)
    post_slugs = _load_related_posts().get(f"{entity_type}:{slug}", [])
    if not post_slugs:
        return []
    rows = (
        db.query(Post)
        .filter(Post.status == "published", Post.slug.in_(post_slugs))
        .all()
    )
    by_slug = {p.slug: p for p in rows}
    ordered = [by_slug[s] for s in post_slugs if s in by_slug]
    return [
        PublicPostListItem(
            slug=p.slug, kind=p.kind, title=p.title, excerpt=p.excerpt,
            hero_image_url=p.hero_image_url, published_at=p.published_at,
        )
        for p in ordered
    ]


@router.get("/posts/{slug}", response_model=PublicPostDetail)
def public_post_detail(
    slug: str,
    response: Response,
    db: Session = Depends(get_db),
) -> PublicPostDetail:
    _set_cache(response)
    p = (
        db.query(Post)
        .filter(Post.slug == slug, Post.status == "published")
        .first()
    )
    if not p:
        raise HTTPException(status_code=404, detail="post not found")
    from app.services.entity_resolver import resolve_entities  # lazy
    from app.services.image_license import derechos_de_imagen
    resolved = resolve_entities(db, p.entities)
    return PublicPostDetail(
        slug=p.slug,
        kind=p.kind,
        title=p.title,
        excerpt=p.excerpt,
        hero_image_url=p.hero_image_url,
        published_at=p.published_at,
        body_md=p.body_md,
        meta_title=p.meta_title,
        meta_description=p.meta_description,
        source_url=p.source_url,
        source_name=p.source_name,
        anniversary_year=p.anniversary_year,
        hero_image_alt=p.hero_image_alt,
        hero_image_attribution=p.hero_image_attribution,
        hero_image_rights=derechos_de_imagen(
            p.hero_image_attribution, p.hero_image_license, p.hero_image_source_url),
        hero_image_source_url=p.hero_image_source_url,
        entities=[PublicResolvedEntity(**e) for e in resolved],
        video=PublicPostVideo(**p.video) if p.video else None,
        videos=[PublicPostVideo(**v) for v in (p.videos or []) if v.get("youtube_id")],
    )


# --------------------------------------------------------------------------- #
# Newsletter (Fase 3): suscripción doble opt-in
# --------------------------------------------------------------------------- #
import logging  # noqa: E402
import re  # noqa: E402
import secrets  # noqa: E402
from datetime import timezone  # noqa: E402

from app.db.models import Subscriber  # noqa: E402
from app.services.email import (  # noqa: E402
    EmailError,
    render_newsletter_confirm_email,
    send_email,
)
from app.services.newsletter import dispatch_to_subscriber  # noqa: E402

logger = logging.getLogger(__name__)


def _site_url() -> str:
    import os
    return os.environ.get("SITE_URL", "https://entreinteriores.com").rstrip("/")


class NewsletterSubscribeIn(BaseModel):
    email: str
    source: str | None = None


class NewsletterSubscribeOut(BaseModel):
    status: str  # 'pending_confirmation' | 'already_subscribed' | 'invalid_email'
    message: str


class NewsletterStatusOut(BaseModel):
    status: str
    message: str


_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


@router.post("/newsletter/subscribe", response_model=NewsletterSubscribeOut)
def newsletter_subscribe(
    body: NewsletterSubscribeIn,
    db: Session = Depends(get_db),
) -> NewsletterSubscribeOut:
    """Form de suscripción → crea pending + email de confirmación.

    Idempotente: si el email ya está confirmed, devolvemos status
    'already_subscribed' sin re-enviar. Si está pending o unsubscribed,
    regeneramos el confirm_token y reenviamos confirmación.
    """
    email = (body.email or "").strip().lower()
    if not email or not _EMAIL_RE.match(email) or len(email) > 256:
        return NewsletterSubscribeOut(
            status="invalid_email", message="Email no válido.",
        )

    row = db.query(Subscriber).filter(Subscriber.email == email).first()
    confirm_token = secrets.token_urlsafe(32)
    prev_status = row.status if row else None

    if row:
        if row.status == "confirmed":
            return NewsletterSubscribeOut(
                status="already_subscribed",
                message="Ya estás suscrito · gracias.",
            )
        # pending / unsubscribed / bounced → regeneramos token y reenviamos.
        row.confirm_token = confirm_token
        row.status = "pending"
        row.subscribed_at = datetime.now(timezone.utc)
        row.unsubscribed_at = None
        row.source = body.source or row.source
    else:
        row = Subscriber(
            email=email,
            status="pending",
            confirm_token=confirm_token,
            unsubscribe_token=secrets.token_urlsafe(32),
            source=body.source,
        )
        db.add(row)
    db.commit()

    confirm_url = f"{_site_url()}/newsletter/confirmar?token={confirm_token}"
    html, text = render_newsletter_confirm_email(confirm_url)
    try:
        send_email(
            to=email,
            subject="Confirma tu suscripción · Entre Interiores",
            html=html,
            text=text,
        )
    except EmailError as e:
        # No bloqueamos al usuario: la fila queda pending, podrá reintentar.
        logger.warning("Newsletter subscribe email failed for %s: %s", email, e)

    # Aviso al admin de cada alta nueva o reactivación (lo pidió el user). No
    # avisa en re-submits de un pending ya existente (evita spam). No bloquea.
    if prev_status in (None, "unsubscribed", "bounced"):
        try:
            import html as _html_esc

            from app.config import get_settings
            from app.services.correo_marco import marco
            _settings = get_settings()
            if _settings.admin_email:
                send_email(
                    to=_settings.admin_email,
                    subject="🔔 Nueva suscripción · Entre Interiores",
                    html=marco(
                        f"<p style='margin:0 0 8px'><strong style='color:#ede4d3'>"
                        f"{_html_esc.escape(email)}</strong></p>"
                        f"<p style='margin:0'>Origen: "
                        f"{_html_esc.escape(body.source or '—')}<br>"
                        "Estado: pendiente de confirmar</p>",
                        titular="Nueva suscripción al diario",
                        etiqueta_superior="entre interiores · admin",
                        preheader=f"{email} se ha apuntado (pendiente de confirmar)",
                    ),
                    text=(
                        f"Nueva suscripción: {email} "
                        f"(origen: {body.source or '—'}, pendiente de confirmar)"
                    ),
                )
        except Exception as e:  # noqa: BLE001 — el aviso nunca debe romper el alta
            logger.warning("Admin notify (subscribe) failed for %s: %s", email, e)

    return NewsletterSubscribeOut(
        status="pending_confirmation",
        message="Te hemos enviado un email para confirmar.",
    )


@router.get("/newsletter/confirm", response_model=NewsletterStatusOut)
def newsletter_confirm(
    token: str,
    db: Session = Depends(get_db),
) -> NewsletterStatusOut:
    row = db.query(Subscriber).filter(Subscriber.confirm_token == token).first()
    if not row:
        return NewsletterStatusOut(status="invalid_token", message="Enlace no válido o caducado.")
    if row.status == "confirmed":
        return NewsletterStatusOut(status="already_confirmed", message="Tu suscripción ya estaba activa.")
    row.status = "confirmed"
    row.confirmed_at = datetime.now(timezone.utc)
    db.commit()

    # Disparo inmediato: si hay entradas publicadas pendientes para este
    # subscriber, le mandamos el digest ahora — no tiene que esperar al cron.
    # Cualquier fallo de envío se loguea pero no rompe la confirmación.
    try:
        sent = dispatch_to_subscriber(db, row)
        db.commit()
        if sent:
            return NewsletterStatusOut(
                status="confirmed",
                message=(
                    "¡Listo! Te acabamos de mandar el contenido más reciente "
                    "al email. Te llegarán las próximas entradas en cuanto se "
                    "publiquen."
                ),
            )
    except Exception as e:
        logger.warning("Confirm dispatch failed for %s: %s", row.email, e)

    return NewsletterStatusOut(
        status="confirmed",
        message="¡Listo! Te llegarán las nuevas entradas del diario.",
    )


@router.get("/newsletter/unsubscribe", response_model=NewsletterStatusOut)
def newsletter_unsubscribe(
    token: str,
    db: Session = Depends(get_db),
) -> NewsletterStatusOut:
    row = db.query(Subscriber).filter(Subscriber.unsubscribe_token == token).first()
    if not row:
        return NewsletterStatusOut(status="invalid_token", message="Enlace no válido.")
    if row.status == "unsubscribed":
        return NewsletterStatusOut(status="already_unsubscribed", message="Ya estabas dado de baja.")
    row.status = "unsubscribed"
    row.unsubscribed_at = datetime.now(timezone.utc)
    db.commit()
    return NewsletterStatusOut(
        status="unsubscribed",
        message="Te hemos dado de baja. Sin preguntas. Si te arrepientes, vuelve cuando quieras.",
    )


# --------------------------------------------------------------------------- #
# Admin action via mail (one-click approve/reject)
# --------------------------------------------------------------------------- #
from fastapi.responses import HTMLResponse  # noqa: E402

from app.services.auth import decode_admin_action_token  # noqa: E402


def _render_admin_action_page(message: str, *, success: bool) -> str:
    color = "#ede4d3" if success else "#e85050"
    accent_border = "#a83a3a"
    return f"""\
<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8"/>
<title>{'Acción completada' if success else 'No se pudo'} · Entre Interiores</title>
<style>
body {{ margin:0; padding:48px 24px; background:#0d0b0a; color:#ede4d3;
       font-family:Georgia,serif; }}
.box {{ max-width:560px; margin:0 auto; padding:32px;
       border:1px solid rgba(237,228,211,0.1); background:rgba(237,228,211,0.02); }}
.tag {{ font-family:'Courier New',monospace; font-size:10px; letter-spacing:3px;
       text-transform:uppercase; color:{accent_border}; margin:0 0 16px; }}
.msg {{ font-size:22px; color:{color}; line-height:1.4; margin:0 0 24px; }}
a {{ display:inline-block; padding:12px 24px; border:1px solid {accent_border};
     color:{accent_border}; text-decoration:none;
     font-family:'Courier New',monospace; font-size:11px; letter-spacing:3px;
     text-transform:uppercase; }}
</style>
</head>
<body>
<div class="box">
<p class="tag">entre interiores · acción admin</p>
<p class="msg">{message}</p>
<a href="/biblioteca/admin/posts">Ir al panel</a>
</div>
</body>
</html>"""


@router.get("/admin-action", response_class=HTMLResponse)
def admin_action(token: str, db: Session = Depends(get_db)) -> HTMLResponse:
    """One-click desde el email de revisión. Token JWT firmado con
    {post_id, action} y purpose='admin_action'. Idempotente: si el post
    ya está en el estado destino, no rompe, solo informa."""
    data = decode_admin_action_token(token)
    if not data:
        return HTMLResponse(
            _render_admin_action_page(
                "Enlace inválido o caducado.", success=False
            ),
            status_code=400,
        )
    post = db.query(Post).filter(Post.id == data["post_id"]).first()
    if post is None:
        return HTMLResponse(
            _render_admin_action_page("Post no encontrado.", success=False),
            status_code=404,
        )

    if data["action"] == "approve":
        if post.status == "published":
            return HTMLResponse(
                _render_admin_action_page(
                    f"«{post.title}» ya estaba publicado.", success=True,
                )
            )
        if post.status == "rejected":
            return HTMLResponse(
                _render_admin_action_page(
                    f"«{post.title}» había sido rechazado. No lo publico.",
                    success=False,
                ),
                status_code=409,
            )
        from app.services.publishing import auto_publish_post  # lazy

        # Mismos flags que el botón del panel: quien pulsa ya ha leído la pieza y
        # decide él, así que los gates que la mandaron a revisión no se repiten
        # (la devolverían a la cola en bucle). El de citas de letra sí corre: no
        # es evadible. Y el resultado se COMPRUEBA: antes se respondía
        # "✓ Publicado" pasara lo que pasara, así que un bloqueo se leía como un
        # éxito y el post seguía sin salir.
        resultado = auto_publish_post(db, post, factcheck=False, rigor=False)
        if resultado["action"] != "published":
            # El motivo lo pone el gate que retuvo la pieza. Antes era un texto
            # fijo que culpaba al guard de citas, y el 24-09-2026 se midió en prod
            # un post al que ese guard daba por bueno (7 citas, 0 bloqueantes) y
            # que frenaba el gate de completitud: la pantalla mentía y no había
            # manera de saber qué corregir.
            motivo = resultado.get("reason") or (
                "un gate de publicación la retiene; el motivo está en el panel"
            )
            texto = (
                f"«{post.title}» se ha retirado de la cola. {motivo}"
                if resultado["action"] == "rejected" else
                f"«{post.title}» NO se ha publicado: {motivo}. "
                "Ábrela en el panel para corregirla."
            )
            return HTMLResponse(
                _render_admin_action_page(texto, success=False), status_code=409,
            )
        return HTMLResponse(
            _render_admin_action_page(
                f"✓ Publicado: «{post.title}»", success=True,
            )
        )

    # action == "reject"
    if post.status == "rejected":
        return HTMLResponse(
            _render_admin_action_page(
                f"«{post.title}» ya estaba rechazado.", success=True,
            )
        )
    if post.status == "published":
        return HTMLResponse(
            _render_admin_action_page(
                f"«{post.title}» ya está publicado. Despublica desde el panel.",
                success=False,
            ),
            status_code=409,
        )
    post.status = "rejected"
    db.commit()
    return HTMLResponse(
        _render_admin_action_page(
            f"✗ Rechazado: «{post.title}»", success=True,
        )
    )


# --------------------------------------------------------------------------- #
# YouTube ingest — one-click approve (Juancares + entrevistas de Robe)
# --------------------------------------------------------------------------- #
from datetime import datetime as _dt, timezone as _tz  # noqa: E402

from app.db.models import YouTubeIngestQueue  # noqa: E402
from app.services.auth import decode_youtube_ingest_token  # noqa: E402


def _boton_post(action: str, token: str, etiqueta: str) -> str:
    """Un formulario de un solo botón: lo que tiene efecto va por POST."""
    from html import escape

    return (f'<form method="post" action="{action}?token={escape(token)}" '
            'style="margin:0 0 16px"><button type="submit" style="padding:12px 24px;'
            'background:#a83a3a;color:#0d0b0a;border:0;font-family:\'Courier New\','
            'monospace;font-size:11px;letter-spacing:3px;text-transform:uppercase;'
            f'cursor:pointer">{etiqueta}</button></form>')


def _pagina_con_boton(texto: str, boton: str) -> str:
    pagina = _render_admin_action_page(texto, success=True)
    return pagina.replace('<a href="/biblioteca/admin/posts">Ir al panel</a>',
                          boton + '<a href="/biblioteca/admin/corpus">Ir al panel</a>')


def _filas_del_token(token: str, db: Session):
    data = decode_youtube_ingest_token(token)
    if not data:
        return None
    return (db.query(YouTubeIngestQueue)
            .filter(YouTubeIngestQueue.id.in_(data["queue_ids"])).all())


@router.get("/youtube-ingest", response_class=HTMLResponse)
def youtube_ingest_confirm(token: str, db: Session = Depends(get_db)) -> HTMLResponse:
    """El enlace del correo de detección. NO aprueba nada: abre una confirmación.

    Aprobar pone al daemon a transcribir, y desde la Fase 3 eso puede ser Whisper
    (dinero). El 25-10-2026 un lote entero quedó aprobado dos minutos después del
    correo, y los escáneres de enlaces abren las URLs solos: un GET con efecto
    aprueba sin que nadie lo decida. Aprueba el POST de esta página.
    """
    from html import escape

    rows = _filas_del_token(token, db)
    if rows is None:
        return HTMLResponse(
            _render_admin_action_page("Enlace inválido o caducado.", success=False),
            status_code=400,
        )
    pendientes = [r for r in rows if r.status == "detected"]
    if not pendientes:
        return HTMLResponse(_render_admin_action_page(
            "No quedan vídeos pendientes en ese enlace.", success=True))
    titulos = " · ".join(f"«{escape(r.title or r.video_id)}»" for r in pendientes[:5])
    resto = f" y {len(pendientes) - 5} más" if len(pendientes) > 5 else ""
    texto = (f"¿Aprobar {titulos}{resto} para el corpus? El daemon de tu Mac "
             f"{'lo' if len(pendientes) == 1 else 'los'} transcribirá y subirá solo.")
    return HTMLResponse(_pagina_con_boton(
        texto, _boton_post("youtube-ingest", token, "Sí, aprobar")))


@router.post("/youtube-ingest", response_class=HTMLResponse)
def youtube_ingest_approve(token: str, db: Session = Depends(get_db)) -> HTMLResponse:
    """Marca como `approved` lo del token para que el daemon lo recoja.
    Idempotente: lo que ya no esté en `detected` se ignora sin romper."""
    rows = _filas_del_token(token, db)
    if rows is None:
        return HTMLResponse(
            _render_admin_action_page("Enlace inválido o caducado.", success=False),
            status_code=400,
        )
    if not rows:
        return HTMLResponse(
            _render_admin_action_page(
                "No quedan vídeos pendientes en ese enlace.", success=True,
            )
        )
    approved = 0
    for r in rows:
        if r.status == "detected":
            r.status = "approved"
            r.approved_at = _dt.now(_tz.utc)
            approved += 1
    db.commit()
    already = len(rows) - approved
    msg = f"✓ Aprobados {approved} vídeo{'s' if approved != 1 else ''} para ingerir."
    if already:
        msg += f" ({already} ya estaba{'n' if already != 1 else ''} en marcha.)"
    msg += " El daemon de tu Mac los transcribirá y subirá solo."
    return HTMLResponse(_render_admin_action_page(msg, success=True))


# --------------------------------------------------------------------------- #
# Corpus — retirar desde el correo semanal (confirmación + POST)
# --------------------------------------------------------------------------- #
from html import escape as _escape  # noqa: E402

from app.services.auth import decode_corpus_retire_token  # noqa: E402


def _retire_confirm_page(titulo: str, token: str) -> str:
    """La página que abre el enlace del correo. NO borra nada: los escáneres de
    enlaces de los correos abren las URLs solos, y retirar no se deshace."""
    return _pagina_con_boton(
        f"¿Retirar «{_escape(titulo)}» del corpus? Se borra su transcripción y deja de "
        "salir en la búsqueda. No se puede deshacer.",
        _boton_post("corpus-retire", token, "Sí, retirar"))


@router.get("/corpus-retire", response_class=HTMLResponse)
def corpus_retire_confirm(token: str, db: Session = Depends(get_db)) -> HTMLResponse:
    data = decode_corpus_retire_token(token)
    if not data:
        return HTMLResponse(_render_admin_action_page("Enlace inválido o caducado.",
                                                      success=False), status_code=400)
    r = db.get(YouTubeIngestQueue, data["queue_id"])
    if r is None or r.status != "done":
        estado = "ya no existe" if r is None else f"está en «{r.status}»"
        return HTMLResponse(_render_admin_action_page(
            f"Nada que retirar: ese vídeo {estado}.", success=True))
    return HTMLResponse(_retire_confirm_page(r.title or r.video_id, token))


@router.post("/corpus-retire", response_class=HTMLResponse)
def corpus_retire(token: str, db: Session = Depends(get_db)) -> HTMLResponse:
    """Idempotente: lo ya retirado no se vuelve a tocar (el token vale una vez)."""
    from app.services.corpus_queue import AccionNoValida, decidir

    data = decode_corpus_retire_token(token)
    if not data:
        return HTMLResponse(_render_admin_action_page("Enlace inválido o caducado.",
                                                      success=False), status_code=400)
    try:
        fila = decidir(db, data["queue_id"], "retirar")
    except LookupError:
        return HTMLResponse(_render_admin_action_page("Ese vídeo ya no existe.",
                                                      success=True))
    except AccionNoValida:
        return HTMLResponse(_render_admin_action_page("Ya estaba retirado.", success=True))
    citan = fila["retirada"]["consensos_que_la_citan"]
    extra = (f" {len(citan)} consenso(s) de canción la citaban (canciones "
             f"{', '.join(map(str, citan))}): se rehacen en la destilación del domingo."
             if citan else "")
    return HTMLResponse(_render_admin_action_page(
        f"✓ Retirado «{_escape(fila['title'] or fila['video_id'])}».{extra}", success=True))


# --------------------------------------------------------------------------- #
# Clips de vídeo propuestos — un clic por clip, con el clip ya montado
# --------------------------------------------------------------------------- #
from sqlalchemy import func as _func  # noqa: E402
from sqlalchemy import select as _select  # noqa: E402

from app.db.models import InstagramQueueItem as _QueueItem  # noqa: E402
from app.db.models import VideoClip as _VideoClip  # noqa: E402
from app.services.auth import decode_clip_action_token  # noqa: E402


@router.get("/clip-action", response_class=HTMLResponse)
def clip_action(token: str, db: Session = Depends(get_db)) -> HTMLResponse:
    """One-click desde el correo de clips propuestos.

    Aprobar mete la publicación en la cola normal, al final: sale por el
    cuentagotas como cualquier otro post, sin fecha fija. Rechazar la descarta y
    RETIRA el clip, que ya está subido a Cloudinary cuando llega el correo (el
    correo se manda con el vídeo montado, para poder verlo antes de decidir).

    Idempotente: pulsar dos veces no rompe nada ni publica de más.
    """
    data = decode_clip_action_token(token)
    if not data:
        return HTMLResponse(
            _render_admin_action_page("Enlace inválido o caducado.", success=False),
            status_code=400,
        )
    clip = db.get(_VideoClip, data["clip_id"])
    if clip is None:
        return HTMLResponse(
            _render_admin_action_page("Ese clip ya no existe.", success=False),
            status_code=404,
        )
    item = (
        db.get(_QueueItem, clip.queue_item_id)
        if clip.queue_item_id else None
    )
    accion = data["action"]

    if accion == "approve":
        if item is None:
            return HTMLResponse(
                _render_admin_action_page(
                    "El clip ya no tiene publicación asociada.", success=False,
                ),
                status_code=409,
            )
        if item.status != "proposed":
            return HTMLResponse(_render_admin_action_page(
                f"Ese clip ya estaba {item.status}; no se ha tocado nada.",
                success=True,
            ))
        if not (item.caption or "").strip():
            # Se aprueba un TEXTO, no una idea: sin caption escrito (o si no pasó
            # las guardas) no hay nada que aprobar. Un enlace de un correo viejo
            # no puede saltarse esto.
            return HTMLResponse(
                _render_admin_action_page(
                    "Este clip todavía no tiene un texto que se pueda publicar. "
                    "Revísalo en el panel de Instagram.", success=False,
                ),
                status_code=409,
            )
        pos = db.execute(
            _select(_func.coalesce(_func.max(_QueueItem.position), -1))
        ).scalar() or -1
        item.position = pos + 1
        item.status = "pending"
        item.needs_human = False
        db.commit()
        return HTMLResponse(_render_admin_action_page(
            f"✓ Clip aprobado: «{item.title[:80]}». Entra en la cola y sale "
            "cuando le toque, con el resto de publicaciones.",
            success=True,
        ))

    # Rechazar: fuera de la cola y el vídeo se retira de Cloudinary. Un clip que
    # no se va a publicar no tiene por qué seguir alojado.
    from app.services.instagram import video_clips as _vc

    if item is not None and item.status in ("proposed", "pending", "prepared"):
        item.status = "discarded"
    if clip.status in _vc.VIVOS:
        _vc.retire(db, clip, "descartado desde el correo de propuestas")
    db.commit()
    return HTMLResponse(_render_admin_action_page(
        "Clip descartado y retirado. No se publicará.", success=True,
    ))


# --------------------------------------------------------------------------- #
# Oportunidades SEO — aprobación en dos fases desde el correo
# --------------------------------------------------------------------------- #
from fastapi import BackgroundTasks as _BackgroundTasks  # noqa: E402

from app.db.models import SeoOpportunity  # noqa: E402
from app.services.auth import decode_seo_opportunity_token  # noqa: E402

_SEO_VIVAS = ("detected", "approved", "drafted", "failed")


@router.get("/seo-opportunity", response_class=HTMLResponse)
def seo_opportunity_action(
    token: str,
    background: _BackgroundTasks,
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """One-click desde los correos del circuito SEO.

    El token lleva DENTRO qué se puede hacer con él: `approve` autoriza a preparar
    un borrador, `apply` a publicarlo. Por eso el primer clic no puede publicar por
    accidente aunque alguien reenvíe el correo.

    Idempotente: lo que ya no esté en el estado que esa acción espera se ignora sin
    romper, que es lo que pasa cuando se pulsa dos veces o llega el correo repetido.
    """
    data = decode_seo_opportunity_token(token)
    if not data:
        return HTMLResponse(
            _render_admin_action_page("Enlace inválido o caducado.", success=False),
            status_code=400,
        )
    accion = data["action"]
    rows = (
        db.query(SeoOpportunity)
        .filter(SeoOpportunity.id.in_(data["opportunity_ids"]))
        .all()
    )
    if not rows:
        return HTMLResponse(
            _render_admin_action_page("Ese enlace ya no apunta a nada pendiente.",
                                      success=True)
        )

    ahora = _dt.now(_tz.utc)
    tocadas, ignoradas = [], 0

    if accion == "approve":
        for r in rows:
            if r.status == "detected":
                r.status = "approved"
                r.approved_at = ahora
                tocadas.append(r)
            else:
                ignoradas += 1
        db.commit()
        if tocadas:
            # El borrador tarda minutos: fuera de la petición (Cloudflare corta a
            # los 100 s). El cron de `--prepare` repesca lo que se quede a medias.
            from app.services.seo_opportunities import run_prepare

            background.add_task(run_prepare, [r.id for r in tocadas])
        msg = (f"✓ Aprobadas {len(tocadas)} oportunidad"
               f"{'es' if len(tocadas) != 1 else ''}. Preparando el borrador: "
               "te llega un segundo correo con el antes/después. "
               "Nada se ha publicado.")
    elif accion == "apply":
        from app.services.seo_opportunities import apply_draft

        motivos: list[str] = []
        for r in rows:
            if r.status != "drafted":
                ignoradas += 1
            elif apply_draft(db, r):
                tocadas.append(r)
            else:
                db.refresh(r)
                motivos.append(f"{r.path}: {r.error or 'no se pudo aplicar'}")
        msg = (f"✓ Publicada{'s' if len(tocadas) != 1 else ''} {len(tocadas)} "
               f"mejora{'s' if len(tocadas) != 1 else ''} en el sitio.")
        if motivos:
            # El motivo real, no uno fijo: una página en enfriamiento no es un
            # borrador caducado, y decir lo segundo manda a re-prepararla.
            msg += (f" {len(motivos)} no se ha aplicado y sigue en el panel: "
                    + "; ".join(motivos[:3]) + ".")
    else:  # discard
        from app.services.content_merge import release_proposal

        for r in rows:
            if r.status in _SEO_VIVAS:
                r.status = "discarded"
                # Descartar una fusión no tira la idea: vuelve al banco del blog.
                release_proposal(db, r)
                tocadas.append(r)
            else:
                ignoradas += 1
        db.commit()
        msg = (f"✓ Descartada{'s' if len(tocadas) != 1 else ''} {len(tocadas)} "
               "oportunidad" + ("es" if len(tocadas) != 1 else "") +
               ". No se volverá a proponer con el volcado actual.")

    if ignoradas:
        msg += f" ({ignoradas} ya estaba{'n' if ignoradas != 1 else ''} resuelta{'s' if ignoradas != 1 else ''}.)"
    return HTMLResponse(_render_admin_action_page(msg, success=True))


# --------------------------------------------------------------------------- #
# Propuestas del blog desde el correo: ampliar una página, post nuevo o rechazar
# --------------------------------------------------------------------------- #
from app.db.models import ContentProposal as _ContentProposal  # noqa: E402
from app.services.auth import decode_proposal_action_token  # noqa: E402


def _placement_activas(p) -> list[str]:
    from app.services.content_placement import proposal_keywords

    return proposal_keywords(p)


def _publicar_tal_cual(db: Session, p) -> tuple[str, bool]:
    """«Publicar tal cual» desde el correo: la pieza retenida sale en el primer día libre.

    Solo salta el juicio de estilo (juez y foco), que es lo que David decide al leerla.
    El artículo de una noticia, las citas de letra, las fuentes y la comprobación de
    hechos corren igual el día que sale. Idempotente: una pieza ya forzada, publicada o
    descartada no se mueve."""
    from app.services.publishing import primer_dia_libre

    if p.status in ("used", "discarded", "merged"):
        return (f"«{p.title}» ya no está en la cola ({p.status}). No se ha tocado nada.", True)
    if p.force_publish and p.status == "scheduled":
        return (f"«{p.title}» ya estaba lista para salir el {p.scheduled_for:%d-%m}. "
                "No se ha tocado nada.", True)
    if not (p.body_md or "").strip():
        return (f"«{p.title}» no tiene texto que publicar. Reescríbela desde el panel.", False)
    dia = primer_dia_libre(db)
    p.force_publish = True
    p.status = "scheduled"
    p.scheduled_for = dia
    db.commit()
    return (f"✓ «{p.title}» sale tal cual el {dia:%d-%m}. Las comprobaciones de verdad "
            "(artículo, citas, hechos) se pasan igual ese día.", True)


@router.get("/proposal-action", response_class=HTMLResponse)
def proposal_action(
    token: str,
    background: _BackgroundTasks,
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """One-click del correo de propuestas. Ningún botón publica nada.

    - `merge`: prepara el borrador que funde la idea con la página del token. El
      antes/después llega en otro correo y publicar es un segundo clic.
    - `new`: la aprueba como post nuevo (el cron de borradores la escribe).
    - `discard`: la rechaza.

    Idempotente: una propuesta ya decidida no se vuelve a mover.
    """
    data = decode_proposal_action_token(token)
    if not data:
        return HTMLResponse(
            _render_admin_action_page("Enlace inválido o caducado.", success=False),
            status_code=400,
        )
    p = db.get(_ContentProposal, data["proposal_id"])
    if p is None:
        return HTMLResponse(_render_admin_action_page(
            "Esa propuesta ya no existe.", success=True))
    if data["action"] == "force":
        msg, ok = _publicar_tal_cual(db, p)
        return HTMLResponse(_render_admin_action_page(msg, success=ok),
                            status_code=200 if ok else 409)
    if p.status != "proposed":
        return HTMLResponse(_render_admin_action_page(
            f"La propuesta #{p.id} ya estaba decidida ({p.status}). No se ha tocado nada.",
            success=True))
    if data["action"] == "merge" and data.get("keywords"):
        activas = {k.lower() for k in _placement_activas(p)}
        if not any(k.lower() in activas for k in data["keywords"]):
            return HTMLResponse(_render_admin_action_page(
                "Esas keywords ya se repartieron (o se desactivaron). No se ha tocado nada.",
                success=True))

    accion = data["action"]
    if accion == "merge":
        from app.services.content_merge import MergeError, start_merge
        from app.services.seo_opportunities import run_prepare

        try:
            opp = start_merge(db, p, data["target"], data.get("keywords") or None)
        except MergeError as exc:
            return HTMLResponse(_render_admin_action_page(
                f"No se puede fundir: {exc}.", success=False), status_code=409)
        background.add_task(run_prepare, [opp.id])
        msg = (f"✓ Preparando la ampliación de {opp.path} con "
               + ", ".join(f"«{q['query']}»" for q in opp.queries or [])
               + ". Te llega un correo con el antes/después; nada se ha publicado."
               + (" El resto de keywords siguen en la propuesta."
                  if p.status == "proposed" else ""))
    elif accion == "new":
        p.status = "approved"
        p.scheduled_for = None
        db.commit()
        msg = (f"✓ «{p.title}» aprobada como contenido nuevo. El borrador se escribe en "
               "unos minutos y pasa al calendario del panel.")
    else:
        p.status = "discarded"
        p.scheduled_for = None
        p.discarded_by = "correo"
        p.discarded_at = datetime.now(timezone.utc)
        p.discard_reason = p.discard_reason or "rechazada desde el correo de propuestas"
        db.commit()
        msg = f"✓ «{p.title}» rechazada."
    return HTMLResponse(_render_admin_action_page(msg, success=True))


# --------------------------------------------------------------------------- #
# Páginas índice con ficha propia (`seo_content.entity_type='page'`)
# --------------------------------------------------------------------------- #
class PublicIndexPage(BaseModel):
    """Lo editable de una página índice como /personas. El listado sigue saliendo
    de su propio endpoint; esto es el texto, el title y la description, que antes
    vivían en código y el motor no podía ampliar."""
    slug: str
    h1: str | None = None
    seo_body: str | None = None
    seo_meta_title: str | None = None
    seo_meta_description: str | None = None
    seo_body_videos: list[PublicRelatedVideo] = []


@router.get("/pages/{slug}", response_model=PublicIndexPage)
def get_index_page(slug: str, db: Session = Depends(get_db)) -> PublicIndexPage:
    from app.services.content_placement import PAGINAS

    pid = next((k for k, v in PAGINAS.items() if v["slug"] == slug), None)
    if pid is None:
        raise HTTPException(status_code=404, detail="page not found")
    row = (db.query(SeoContent)
           .filter(SeoContent.entity_type == "page", SeoContent.entity_id == pid,
                   SeoContent.published.is_(True)).first())
    if not row:
        raise HTTPException(status_code=404, detail="page not found")
    return PublicIndexPage(
        slug=slug, h1=row.h1, seo_body=row.body_md, seo_meta_title=row.meta_title,
        seo_meta_description=row.meta_description,
        seo_body_videos=_body_videos(db, row.body_md),
    )


# --------------------------------------------------------------------------- #
# «Esta semana en nuestro Instagram» (sección del boletín, 17-12-2026)
# --------------------------------------------------------------------------- #
from app.db.models import NewsletterIgSemana as _IgSemana  # noqa: E402
from app.services.auth import decode_ig_semana_token  # noqa: E402


@router.get("/ig-semana-action", response_class=HTMLResponse)
def ig_semana_action(token: str, db: Session = Depends(get_db)) -> HTMLResponse:
    """Aprobar o descartar la sección desde el correo de vista previa.

    Aprobar no manda nada: la sección espera al boletín del domingo. Solo se aprueba
    un `borrador`: lo descartado (por ejemplo, porque llegó otro borrador con los
    cambios) no vuelve por un enlace viejo. Idempotente.
    """
    from datetime import UTC
    from datetime import datetime as _dt

    data = decode_ig_semana_token(token)
    if not data:
        return HTMLResponse(
            _render_admin_action_page("Enlace inválido o caducado.", success=False),
            status_code=400,
        )
    fila = db.get(_IgSemana, data["semana_id"])
    if fila is None:
        return HTMLResponse(
            _render_admin_action_page("Esa sección ya no existe.", success=False),
            status_code=404,
        )
    if data["action"] == "approve":
        if fila.estado == "aprobado":
            return HTMLResponse(_render_admin_action_page(
                "Ya estaba aprobada; sale en el próximo boletín.", success=True))
        if fila.estado != "borrador":
            return HTMLResponse(
                _render_admin_action_page(
                    f"Esta versión está {fila.estado}: no se puede aprobar. Si había "
                    "otra más nueva, apruébala desde su correo.", success=False),
                status_code=409,
            )
        fila.estado = "aprobado"
        fila.aprobado_at = _dt.now(UTC)
        db.commit()
        return HTMLResponse(_render_admin_action_page(
            f"✓ Aprobada: «{fila.titulo[:80]}». Sale en el boletín del domingo.",
            success=True))

    if fila.estado == "descartado":
        return HTMLResponse(_render_admin_action_page("Ya estaba descartada.", success=True))
    fila.estado = "descartado"
    db.commit()
    return HTMLResponse(_render_admin_action_page(
        "Descartada: esta semana no sale la sección.", success=True))
