"""Modelos SQLAlchemy de RobeLyrics.

Cobertura:
  - Catálogo: Artist, Album, Song, Line, Chunk
  - Auth:     User
  - Fase 0:   InterpretationSource, SongInterpretation

FTS:
  - Line.text_tsv y Song.lyrics_clean_tsv son columnas tsvector mantenidas
    por triggers definidos en la migración inicial. No se escriben desde la
    aplicación.
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    ARRAY,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.types import JSON as _SA_JSON

# JSONB donde lo hay, JSON donde no: los tests corren sobre SQLite y JSONB
# no viaja (misma lección que las tablas del blog).
_JSON = _SA_JSON().with_variant(JSONB, "postgresql")
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.services.openai_chat import model_for


# --------------------------------------------------------------------------- #
# Catálogo
# --------------------------------------------------------------------------- #
class Artist(Base):
    __tablename__ = "artists"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)  # extremoduro | robe
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    active_years: Mapped[str | None] = mapped_column(String(32))  # ej. "1989-2014"
    # Imagen ilustrativa (foto CC real para concretas; arte IA para abstractas).
    image_url: Mapped[str | None] = mapped_column(String(1024))
    image_attribution: Mapped[str | None] = mapped_column(Text)
    image_license: Mapped[str | None] = mapped_column(String(64))
    image_source_url: Mapped[str | None] = mapped_column(String(1024))

    albums: Mapped[list["Album"]] = relationship(
        back_populates="artist", cascade="all, delete-orphan"
    )


class Album(Base):
    __tablename__ = "albums"
    __table_args__ = (
        UniqueConstraint("artist_id", "slug", name="uq_albums_artist_slug"),
        Index("ix_albums_artist_year", "artist_id", "year"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    artist_id: Mapped[int] = mapped_column(
        ForeignKey("artists.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    slug: Mapped[str] = mapped_column(String(256), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="studio")
    track_count: Mapped[int | None] = mapped_column(Integer)
    cover_url: Mapped[str | None] = mapped_column(String(512))
    # Fecha exacta de lanzamiento. NULL hasta que el script de bootstrap la
    # rellena vía Wikidata/Wikipedia. Necesaria para aniversarios automáticos
    # en el día exacto del lanzamiento.
    release_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    release_date_source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Procedencia de la portada. Sin esto no se puede responder «¿de dónde salió
    # y con qué licencia?», que es lo que pide docs/legal-audit.md §3.5 — y lo
    # que habría cazado la portada de «Rock transgresivo» colada como la de
    # «Tú en tu casa…». `cover_license` NULL = no consultada, nunca supuesta.
    cover_mbid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cover_license: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cover_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # La imagen que se muestra es la CONTRAPORTADA, no la portada. Existe para
    # «Tú en tu casa, nosotros en la hoguera»: su portada original no circula
    # —lo que Cover Art Archive da como tal es la de «Rock transgresivo»— y lo
    # único auténtico que hay del disco es la trasera, donde se lee el tracklist
    # y «© 1990 AVISPA · Diseño de portada: Rafael Gallego». Enseñarla está bien;
    # llamarla portada, no: ese fue exactamente el fallo que dejó el disco sin
    # imagen. El frontend usa esto para escribir el `alt` que toca.
    cover_is_back: Mapped[bool] = mapped_column(Boolean, default=False,
                                                server_default="false")

    artist: Mapped[Artist] = relationship(back_populates="albums")
    songs: Mapped[list["Song"]] = relationship(
        back_populates="album", cascade="all, delete-orphan"
    )
    tracks: Mapped[list["AlbumTrack"]] = relationship(
        back_populates="album", cascade="all, delete-orphan",
        order_by="AlbumTrack.disc, AlbumTrack.position",
    )


class AlbumTrack(Base):
    """Tracklist REFERENCIAL de un disco que no es de estudio.

    Existe porque la relación canción↔disco es N:M y `songs.album_id` solo
    modela 1:N. Sin esto, un directo o un recopilatorio obligaba a duplicar la
    fila `Song` — y eso pone en Google dos páginas casi idénticas compitiendo
    entre sí. Un recopilatorio como «Grandes éxitos y fracasos» tiene aquí sus
    15 cortes apuntando a la canción original, y no crea ni una página nueva.

    Los discos de estudio NO usan esta tabla: siguen con `songs.album_id`.

    `song_id` puede ser NULL a propósito: si un corte no casa con ninguna
    canción del catálogo se guarda igual con su título tal cual salió en el
    disco y se deja sin enlazar. Nunca se adivina a qué canción apunta.
    """

    __tablename__ = "album_tracks"
    __table_args__ = (
        UniqueConstraint("album_id", "disc", "position", name="uq_album_tracks_pos"),
        Index("ix_album_tracks_song", "song_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    album_id: Mapped[int] = mapped_column(
        ForeignKey("albums.id", ondelete="CASCADE"), nullable=False
    )
    disc: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    # El título TAL COMO aparece en este disco, que no siempre es el del
    # original («Pepe Botika (¿Dónde están mis amigos?)»).
    title_as_released: Mapped[str] = mapped_column(String(256), nullable=False)
    song_id: Mapped[int | None] = mapped_column(
        ForeignKey("songs.id", ondelete="SET NULL"), nullable=True
    )
    # Cómo se resolvió el enlace: exact | alias | manual | None si no casó.
    match_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    duration_sec: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # MBID de la grabación: distingue una regrabación de la toma original.
    recording_mbid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_rerecording: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    album: Mapped[Album] = relationship(back_populates="tracks")
    song: Mapped["Song | None"] = relationship()


class Song(Base):
    __tablename__ = "songs"
    __table_args__ = (
        UniqueConstraint("album_id", "slug", name="uq_songs_album_slug"),
        Index("ix_songs_genius_id", "genius_id", unique=True),
        Index(
            "ix_songs_lyrics_clean_tsv",
            "lyrics_clean_tsv",
            postgresql_using="gin",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    album_id: Mapped[int] = mapped_column(
        ForeignKey("albums.id", ondelete="CASCADE"), nullable=False
    )
    track_number: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    slug: Mapped[str] = mapped_column(String(256), nullable=False)
    lyrics_raw: Mapped[str | None] = mapped_column(Text)
    lyrics_clean: Mapped[str | None] = mapped_column(Text)
    lyrics_clean_tsv: Mapped[str | None] = mapped_column(TSVECTOR)
    # Proveniencia de la letra. La fuente de verdad ya NO es solo Genius: el
    # Motor de Consenso de Verificación (services/consensus.py) contrasta la letra
    # contra varias fuentes y, si hay consenso, la corrige. `lyrics_source` indica
    # de dónde salió la versión vigente; `lyrics_confidence` es la confianza del
    # consenso (0-1). Ver data/lyric_overrides.yaml (verdad curada que manda sobre
    # Genius en la re-ingesta).
    lyrics_source: Mapped[str] = mapped_column(
        String(16), nullable=False, default="genius", server_default="genius"
    )  # genius | lrclib | consensus | override | manual
    lyrics_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lyrics_confidence: Mapped[float | None] = mapped_column(Float)
    # Primera aparición canónica de estudio. La relación canción→álbum es 1→N que
    # la BD no modela (una canción puede estar en el debut y en recopilatorios);
    # estos campos fijan la verdad canónica (disco+año) que decide catalog_consensus,
    # para que fact_check no la tome del recopilatorio que asignó Genius.
    original_album_slug: Mapped[str | None] = mapped_column(String(256))
    original_year: Mapped[int | None] = mapped_column(Integer)
    duration_sec: Mapped[int | None] = mapped_column(Integer)
    genius_id: Mapped[int | None] = mapped_column(Integer)
    genius_url: Mapped[str | None] = mapped_column(String(512))
    youtube_id: Mapped[str | None] = mapped_column(String(32))
    youtube_match_quality: Mapped[str | None] = mapped_column(String(16))  # official|topic|search|manual
    # Metadatos del vídeo (para el VideoObject de schema.org). Los rellena
    # `match_youtube --enrich` vía YouTube Data API (videos.list).
    youtube_title: Mapped[str | None] = mapped_column(String(300))
    youtube_published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    youtube_duration_sec: Mapped[int | None] = mapped_column(Integer)
    # Carátula propia para singles/EPs/clips con artwork distinto del álbum.
    # Si NULL, el frontend cae a album.cover_url. Ejemplos: "Yacuzi" tiene
    # arte de videoclip, "Jesucristo García" portada propia del 1989, etc.
    cover_url: Mapped[str | None] = mapped_column(String(512), nullable=True)

    album: Mapped[Album] = relationship(back_populates="songs")
    lines: Mapped[list["Line"]] = relationship(
        back_populates="song",
        cascade="all, delete-orphan",
        order_by="Line.line_index",
    )
    chunks: Mapped[list["Chunk"]] = relationship(
        back_populates="song", cascade="all, delete-orphan"
    )
    interpretation: Mapped["SongInterpretation | None"] = relationship(
        back_populates="song", uselist=False, cascade="all, delete-orphan"
    )
    themes: Mapped[list["Theme"]] = relationship(
        secondary="song_themes", back_populates="songs"
    )
    places: Mapped[list["Place"]] = relationship(
        secondary="song_places", back_populates="songs"
    )
    concepts: Mapped[list["Concept"]] = relationship(
        secondary="song_concepts", back_populates="songs"
    )


class Line(Base):
    __tablename__ = "lines"
    __table_args__ = (
        UniqueConstraint("song_id", "line_index", name="uq_lines_song_index"),
        Index(
            "ix_lines_text_tsv",
            "text_tsv",
            postgresql_using="gin",
        ),
        Index(
            "ix_lines_text_trgm",
            "text",
            postgresql_using="gin",
            postgresql_ops={"text": "gin_trgm_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    song_id: Mapped[int] = mapped_column(
        ForeignKey("songs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    line_index: Mapped[int] = mapped_column(Integer, nullable=False)
    stanza_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    text_tsv: Mapped[str | None] = mapped_column(TSVECTOR)
    start_seconds: Mapped[int | None] = mapped_column(Integer)  # timestamp dentro del audio (lrclib)

    song: Mapped[Song] = relationship(back_populates="lines")


class Chunk(Base):
    __tablename__ = "chunks"
    __table_args__ = (
        UniqueConstraint("song_id", "start_line_index", name="uq_chunks_song_start"),
        CheckConstraint(
            "end_line_index >= start_line_index",
            name="ck_chunks_index_order",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    song_id: Mapped[int] = mapped_column(
        ForeignKey("songs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    start_line_index: Mapped[int] = mapped_column(Integer, nullable=False)
    end_line_index: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)

    song: Mapped[Song] = relationship(back_populates="chunks")


class SongCredit(Base):
    """Autoría de una canción: quién firma la letra, la música, la adaptación o el
    poema original. Nace del feedback de fans: atribuíamos a Robe textos que son
    poemas de otros musicados por él (p.ej. "Ama, ama y ensancha el alma" es un
    poema de Manolo Chinato). Sin esta tabla la autoría se asumía 100% por herencia
    Song→Album→Artist y era irrepresentable un crédito compartido.

    La puebla `scripts/verify/authorship_consensus.py` (consenso multi-fuente:
    Wikipedia/Wikidata, anotaciones de Genius verificadas, blogs, "respuestas del
    Robe", datos curados) o el seed desde `data/song_credits.yaml`. `person_id` es
    opcional: para autores sin ficha de persona se usa `credited_name`.
    """

    __tablename__ = "song_credits"
    __table_args__ = (
        UniqueConstraint(
            "song_id", "credit_role", "credited_name",
            name="uq_song_credits_song_role_name",
        ),
        Index("ix_song_credits_song", "song_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    song_id: Mapped[int] = mapped_column(
        ForeignKey("songs.id", ondelete="CASCADE"), nullable=False
    )
    person_id: Mapped[int | None] = mapped_column(
        ForeignKey("persons.id", ondelete="SET NULL"), nullable=True
    )
    # letra | musica | adaptacion | poema_original | arreglos | colaboracion
    credit_role: Mapped[str] = mapped_column(String(24), nullable=False)
    credited_name: Mapped[str] = mapped_column(String(200), nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    note: Mapped[str | None] = mapped_column(Text)
    # Proveniencia del crédito (para trazabilidad/auditoría del consenso).
    source: Mapped[str | None] = mapped_column(String(24))  # consensus | override | manual
    confidence: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    song: Mapped[Song] = relationship()
    person: Mapped[Person | None] = relationship()


# --------------------------------------------------------------------------- #
# Auth
# --------------------------------------------------------------------------- #
class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(256), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    is_admin: Mapped[bool] = mapped_column(default=False, nullable=False)
    email_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Timestamp para invalidar todos los JWT cuyo `iat` sea anterior. Lo
    # actualizamos al hacer reset de contraseña → cierre de sesión global.
    tokens_invalid_before: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class EmailVerification(Base):
    """Token de verificación de email enviado al registrarse o cambiar email."""

    __tablename__ = "email_verifications"
    __table_args__ = (
        Index("ix_email_verifications_user", "user_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PasswordReset(Base):
    """Token de password reset enviado al pulsar 'olvidé mi contraseña'.
    TTL corto (30 min) y single-use por seguridad. Re-issue invalida los
    tokens previos del mismo user (ver routers/auth.py)."""

    __tablename__ = "password_resets"
    __table_args__ = (
        Index("ix_password_resets_user", "user_id"),
        Index("ix_password_resets_expires", "expires_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    request_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class RevokedToken(Base):
    """JWTs revocados (logout, force-logout). El claim `jti` del token se
    busca aquí en cada request autenticado: si está, 401.

    Una entrada por token revocado. `expires_at` permite limpiar entradas
    cuyo TTL ya pasó (cron periódico opcional, no urgente con TTL ≤7d).
    """

    __tablename__ = "revoked_tokens"
    __table_args__ = (
        Index("ix_revoked_tokens_expires", "expires_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    jti: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    revoked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class TermsAcceptance(Base):
    """Histórico de aceptaciones de términos por user. Una fila por (user, version)."""

    __tablename__ = "terms_acceptances"
    __table_args__ = (
        UniqueConstraint("user_id", "version", name="uq_terms_acceptances_user_version"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    accepted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(512), nullable=True)


# --------------------------------------------------------------------------- #
# Fase 0 — Knowledge Base
# --------------------------------------------------------------------------- #
class InterpretationSource(Base):
    """Pieza de fan-content recuperada (post Reddit, video YT, hilo de foro, etc.)."""

    __tablename__ = "interpretation_sources"
    __table_args__ = (
        UniqueConstraint("kind", "url", name="uq_interp_sources_kind_url"),
        Index("ix_interp_sources_kind", "kind"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    # kind ∈ {reddit, youtube_transcript, youtube_comment, forum, blog, genius_annotation, book, thesis}
    url: Mapped[str] = mapped_column(String(1024), nullable=False)
    title: Mapped[str | None] = mapped_column(String(512))
    author: Mapped[str | None] = mapped_column(String(256))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    content_raw: Mapped[str | None] = mapped_column(Text)
    content_clean: Mapped[str | None] = mapped_column(Text)
    referenced_song_ids: Mapped[list[int] | None] = mapped_column(ARRAY(Integer))
    quality_score: Mapped[float | None] = mapped_column()
    # Si es True, esta fuente NO se usa para destilar interpretaciones fan
    # (rama privada con citation obligatoria). Solo el generador de contenido SEO
    # de la capa pública la consume. Útil para prensa comercial (Mondo Sonoro,
    # Efe Eme, Rockdelux, El País, etc.) cuyo tono mezcla redacción y cita y
    # rompe la regla de citation pura del destilador.
    for_seo_only: Mapped[bool] = mapped_column(default=False, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SourceSegment(Base):
    """Un tramo con TIEMPO de una transcripción. Es lo que permite cortar vídeo.

    Whisper devuelve los segmentos con `start`/`end` desde siempre —
    `transcribe_with_whisper.transcribe_audio` ya los pide con `verbose_json`—,
    pero al guardar la fuente se aplanaban a texto corrido
    (`" ".join(s["text"])`) y los tiempos se tiraban. Sin tiempos no se puede
    elegir un tramo, y por eso elegir el fragmento de un clip seguía siendo un
    trabajo manual: teclear `desde` y `hasta` a mano viendo el vídeo.

    El otro camino estaba cerrado: existe `lines.start_seconds` (el segundo
    exacto de cada verso), pero cuelga de `songs.youtube_id`, que apunta a
    canales «- Topic» y VEVO, justo los que `video_clips.CANALES_VETADOS` veta.

    Los tiempos son SIEMPRE absolutos respecto al vídeo original. Cuando el
    audio se trocea para pasar el límite de 25 MB de Whisper, el offset del
    trozo se suma antes de guardar: si no, los tiempos del segundo trozo
    mentirían en veinte minutos.
    """

    __tablename__ = "source_segments"
    __table_args__ = (
        UniqueConstraint("source_id", "idx", name="uq_source_segments_source_idx"),
        CheckConstraint("end_s >= start_s", name="ck_source_segments_tramo"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(
        ForeignKey("interpretation_sources.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    idx: Mapped[int] = mapped_column(Integer, nullable=False)
    start_s: Mapped[float] = mapped_column(Float, nullable=False)
    end_s: Mapped[float] = mapped_column(Float, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    # Whisper devuelve estas dos en cada segmento y se tiraban al guardar. En un
    # concierto son la diferencia entre un solo de guitarra y un silencio:
    # `no_speech_prob` alto = no hay voz, o sea instrumental. Medido sobre tres
    # conciertos reales: 47 de 137 segmentos pasan de 0,6 y son justo la música.
    # Los subtítulos de YouTube no las traen, así que quedan a NULL.
    no_speech_prob: Mapped[float | None] = mapped_column(Float)
    avg_logprob: Mapped[float | None] = mapped_column(Float)


class WhisperGasto(Base):
    """Lo que se paga a Whisper FUERA de la cola de ingesta.

    `corpus_ritmo` deduce el gasto de `youtube_ingest_queue` (lo `done` con
    `via='whisper'`), pero los conciertos (`transcribir_concierto`) y los tiempos
    recuperados con `backfill_segments --whisper` se transcriben en la Mac y no
    pasan por la cola. En diciembre de 2026 el correo del corpus decía 0,00 $
    mientras se transcribían 43 conciertos, y el tope de 15 $ tampoco los veía.

    Se apunta donde se gasta (la BD local) y viaja a prod con
    `backfill_segments --export/--import`, junto a los tramos de su fuente.
    `(origen, url, ocurrido_at)` es única para que reimportar no lo cuente dos
    veces; una re-transcripción es otra fila, porque se paga otra vez.
    """

    __tablename__ = "whisper_gastos"
    __table_args__ = (
        UniqueConstraint("origen", "url", "ocurrido_at", name="uq_whisper_gastos_evento"),
        CheckConstraint("minutos >= 0", name="ck_whisper_gastos_minutos"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ocurrido_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                  index=True)
    # Minutos de AUDIO enviados a Whisper, que es lo que se factura.
    minutos: Mapped[float] = mapped_column(Float, nullable=False)
    origen: Mapped[str] = mapped_column(String(40), nullable=False)   # concierto | backfill
    kind: Mapped[str | None] = mapped_column(String(40))
    url: Mapped[str] = mapped_column(Text, nullable=False)


class SongAudioFacts(Base):
    """Lo que se MIDE del audio de estudio de una canción, y las referencias de fuera.

    Los análisis de canción caían por «no describe cómo suena» (medición del
    16-12-2026, las 8 canciones). La letra sincronizada ya daba los tiempos; lo que
    faltaba es el sonido. Se mide en la Mac (YouTube bloquea al servidor) con
    `scripts.audio.medir_canciones` y llega aquí con `scripts.audio.importar_medidas`.

    Se guarda la medida EN BRUTO (curva de intensidad cada `hop_s`, croma medio,
    tempo) y las referencias tal cual (songbpm; de cada web de acordes, el recuento y
    una huella para reconocer las copias). Qué se afirma lo decide
    `services.song_audio` al leerlo: así una regla se ajusta sin volver a medir.

    `estado`: medido | bloqueado (YouTube pidió iniciar sesión; se reintenta) |
    sin_audio | error.
    """

    __tablename__ = "song_audio_facts"

    id: Mapped[int] = mapped_column(primary_key=True)
    song_id: Mapped[int] = mapped_column(
        ForeignKey("songs.id", ondelete="CASCADE"), nullable=False, unique=True)
    youtube_id: Mapped[str | None] = mapped_column(String(32))
    estado: Mapped[str] = mapped_column(String(16), nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    medido_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duracion_audio: Mapped[int | None] = mapped_column(Integer)
    medida: Mapped[dict | None] = mapped_column(JSONB)
    referencias: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(),
        nullable=False)


class NewsletterIgSemana(Base):
    """La sección del boletín «esta semana en nuestro Instagram» (idea de David, 17-12-2026).

    Lo reseñable de la semana en @entreinterioresrobe, contado con transparencia y en
    tono de humor: una corrección de Los Robe, un comentario que se aclaró… Las
    semanas sin nada que contar no hay fila y la sección no sale.

    Lo escribe Claude y lo aprueba David: se guarda como `borrador`, a David le llega
    un correo con la vista previa y dos botones, y solo lo `aprobado` entra en el
    boletín. Vive en la BD y no en el repo, que es público: el texto habla de
    conversaciones con personas reales.
    """

    __tablename__ = "newsletter_ig_semana"

    id: Mapped[int] = mapped_column(primary_key=True)
    titulo: Mapped[str] = mapped_column(String(200), nullable=False)
    cuerpo_md: Mapped[str] = mapped_column(Text, nullable=False)
    # borrador | aprobado | descartado
    estado: Mapped[str] = mapped_column(String(16), nullable=False, default="borrador")
    aprobado_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(),
        nullable=False)


class VideoAsset(Base):
    """Un vídeo del que SÍ se puede sacar un clip, con su canal ya comprobado.

    Hasta ahora el veto de canal (`video_clips.canal_vetado`) solo se aplicaba
    DESPUÉS de descargar, sobre el `uploader` que devuelve yt-dlp: es el único
    momento en que se conocía el canal real. Para un preselector automático eso
    no vale — quemaría descargas e intentos en vídeos que nunca se van a poder
    publicar —, así que aquí se resuelve antes, con la Data API de YouTube, y se
    guarda el veredicto.

    `kind` es lo que decidió David el 22-09-2026 sobre de dónde salen los clips:
    entrevistas a Robe y directos grabados por fans. Los análisis de fans
    (Juancares, @tesonica) quedan fuera aunque sean los que están transcritos.
    """

    __tablename__ = "video_assets"
    __table_args__ = (
        UniqueConstraint("youtube_id", name="uq_video_assets_youtube_id"),
        CheckConstraint("kind IN ('interview','live_fan','live_song')",
                        name="ck_video_assets_kind"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    youtube_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    url: Mapped[str] = mapped_column(String(500), nullable=False)
    title: Mapped[str | None] = mapped_column(String(500))
    # La descripción de YouTube se descargaba en `fetch_youtube.list_videos` y no
    # la guardaba nadie. Es justo donde un canal de archivo escribe «Extremoduro
    # — La Cubierta, Leganés, 22/06/2002»: sin ella no hay de dónde sacar cuándo
    # y dónde fue el concierto sin inventárselo.
    description: Mapped[str | None] = mapped_column(Text)
    channel_title: Mapped[str | None] = mapped_column(String(200))
    channel_url: Mapped[str | None] = mapped_column(String(500))
    duration_s: Mapped[int | None] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="interview")
    # `live_song`: directo de UNA canción (09-10-2026). El título del vídeo la
    # nombra y aquí queda cuál es, para cortar su estribillo y no otro.
    song_id: Mapped[int | None] = mapped_column(ForeignKey("songs.id", ondelete="SET NULL"))
    # --- Cuándo y dónde fue, si se ha podido saber SIN inventarlo ---
    # La fecha solo se guarda si aparece literalmente en el título o en la
    # descripción (`news_research.validated_event_date`), y el lugar solo si casa
    # con una sala o una ciudad que el proyecto ya conoce. Vacío es un resultado
    # legítimo y frecuente: entonces el post habla del momento y no los menciona.
    event_date: Mapped[date | None] = mapped_column(Date)
    event_place: Mapped[str | None] = mapped_column(String(200))
    event_source: Mapped[str | None] = mapped_column(String(16))  # titulo|descripcion|curado
    # La transcripción de la que salen los tramos, si la hay.
    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("interpretation_sources.id", ondelete="SET NULL")
    )
    vetado: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    motivo_veto: Mapped[str | None] = mapped_column(String(200))
    # ¿Es el audio de un concierto con una foto quieta encima? NULL = aún no se
    # ha mirado; solo se sabe al descargar un tramo, porque ni el título ni la
    # descripción lo dicen (de 45 conciertos catalogados, solo 2 lo declaran).
    # No veta: un vídeo así sigue pudiendo proponerse, pero puntúa por debajo y
    # el correo lo enseña marcado, que es lo que pidió David.
    imagen_fija: Mapped[bool | None] = mapped_column(Boolean)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SeoContent(Base):
    """Contenido SEO editorial generado para una entidad pública (artist/album/song).

    `body_md` es el artículo en Markdown (~1500-3000 palabras dependiendo de la
    entidad). `published=False` significa que la página pública correspondiente
    devuelve 404 — permite generar masivamente con LLM y publicar solo lo
    revisado.
    """

    __tablename__ = "seo_content"
    __table_args__ = (
        UniqueConstraint("entity_type", "entity_id", name="uq_seo_content_entity"),
        Index("ix_seo_content_published", "published"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # artist|album|song|person|band|theme|place|concept, y `page` para las páginas
    # índice que antes vivían en código (/personas): `content_placement.PAGINAS`.
    entity_type: Mapped[str] = mapped_column(String(16), nullable=False)
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False)
    slug: Mapped[str] = mapped_column(String(256), nullable=False)
    body_md: Mapped[str] = mapped_column(Text, nullable=False)
    meta_title: Mapped[str | None] = mapped_column(String(256))
    meta_description: Mapped[str | None] = mapped_column(String(512))
    h1: Mapped[str | None] = mapped_column(String(256))
    schema_jsonld: Mapped[dict | None] = mapped_column(JSONB)
    # Entidades mencionadas (personas, lugares, bandas, discos). El frontend
    # las renderiza como schema.org `mentions` con @id local cuando hay match
    # en el corpus, o @id Wikidata si no.
    entities: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # KW objetivo de la página + secundarias (research por entidad) y el outline
    # (estructura de headings) que generó el motor profundo. `sources_count` = nº
    # de fuentes del corpus que alimentaron la página (cobertura, para el panel).
    target_keyword: Mapped[str | None] = mapped_column(String(160), nullable=True)
    secondary_keywords: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    outline: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    sources_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Callable: el modelo se lee del entorno al insertar, no al importar.
    generated_by: Mapped[str] = mapped_column(
        String(32), nullable=False, default=lambda: model_for("chat")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published: Mapped[bool] = mapped_column(default=False, nullable=False)


class SeoTemplate(Base):
    """Plantilla parametrizable para los campos SEO (title, description, h1) por
    tipo de entidad y kind opcional.

    Ejemplo:
      entity_type='album', kind='studio', field='title',
      template='{{title}} ({{year}}) — {{artist}} | Entre Interiores'

    Resolución: si SeoContent.<field> es NULL, se aplica la plantilla más
    específica que coincida (entity_type, kind exacto). Si no existe, fallback
    a (entity_type, kind=NULL). Variables disponibles según entity_type.
    """

    __tablename__ = "seo_templates"
    __table_args__ = (
        CheckConstraint(
            "entity_type IN ('artist', 'album', 'song', 'person', "
            "'theme', 'place', 'concept')",
            name="ck_seo_templates_entity_type",
        ),
        CheckConstraint(
            "field IN ('title', 'description', 'h1')",
            name="ck_seo_templates_field",
        ),
        Index(
            "uq_seo_templates_entity_kind_field",
            "entity_type",
            text("COALESCE(kind, '')"),
            "field",
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(16), nullable=False)
    kind: Mapped[str | None] = mapped_column(String(32))
    field: Mapped[str] = mapped_column(String(16), nullable=False)
    template: Mapped[str] = mapped_column(Text, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SongInterpretation(Base):
    """Destilado fan por canción. Una fila por canción (max).

    Estructura del JSONB `payload` (validada por Pydantic en la app):
      {
        "themes": [str, ...],
        "key_metaphors": [{"phrase": str, "meaning": str, "source_ids": [int, ...]}],
        "references": [{"type": "biographical|intertextual|cultural", "description": str}],
        "fan_consensus": str
      }
    """

    __tablename__ = "song_interpretations"

    id: Mapped[int] = mapped_column(primary_key=True)
    song_id: Mapped[int] = mapped_column(
        ForeignKey("songs.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    confidence: Mapped[str] = mapped_column(String(16), nullable=False)  # high|medium|low
    source_ids: Mapped[list[int]] = mapped_column(ARRAY(Integer), nullable=False)
    distilled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "confidence IN ('high', 'medium', 'low')",
            name="ck_song_interpretations_confidence",
        ),
    )

    song: Mapped[Song] = relationship(back_populates="interpretation")


# --- Fase 2: taxonomías SEO (temas, lugares, conceptos) ---------------------
#
# Estas tres taxonomías alimentan hubs públicos `/temas/{slug}`,
# `/lugares/{slug}` y `/conceptos/{slug}` que recogen canciones por motivo
# compartido. La relación N:M con Song permite enlazado horizontal entre
# canciones de discos/épocas distintas que tocan el mismo tema.


class Theme(Base):
    __tablename__ = "themes"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    songs: Mapped[list[Song]] = relationship(
        secondary="song_themes", back_populates="themes"
    )
    # Imagen ilustrativa (arte IA con la estética del proyecto para abstractos).
    image_url: Mapped[str | None] = mapped_column(String(1024))
    image_attribution: Mapped[str | None] = mapped_column(Text)
    image_license: Mapped[str | None] = mapped_column(String(64))
    image_source_url: Mapped[str | None] = mapped_column(String(1024))


class SongTheme(Base):
    __tablename__ = "song_themes"

    song_id: Mapped[int] = mapped_column(
        ForeignKey("songs.id", ondelete="CASCADE"), primary_key=True
    )
    theme_id: Mapped[int] = mapped_column(
        ForeignKey("themes.id", ondelete="CASCADE"), primary_key=True
    )
    weight: Mapped[float] = mapped_column(Numeric(4, 2), nullable=False, default=1.0)


class Place(Base):
    __tablename__ = "places"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str | None] = mapped_column(String(40))
    description: Mapped[str | None] = mapped_column(Text)
    geo_lat: Mapped[float | None] = mapped_column(Numeric(9, 6))
    geo_lng: Mapped[float | None] = mapped_column(Numeric(9, 6))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    songs: Mapped[list[Song]] = relationship(
        secondary="song_places", back_populates="places"
    )
    # Imagen ilustrativa (foto CC real del lugar vía Wikidata/Wikimedia).
    image_url: Mapped[str | None] = mapped_column(String(1024))
    image_attribution: Mapped[str | None] = mapped_column(Text)
    image_license: Mapped[str | None] = mapped_column(String(64))
    image_source_url: Mapped[str | None] = mapped_column(String(1024))


class SongPlace(Base):
    __tablename__ = "song_places"

    song_id: Mapped[int] = mapped_column(
        ForeignKey("songs.id", ondelete="CASCADE"), primary_key=True
    )
    place_id: Mapped[int] = mapped_column(
        ForeignKey("places.id", ondelete="CASCADE"), primary_key=True
    )
    context: Mapped[str | None] = mapped_column(Text)


class Concept(Base):
    __tablename__ = "concepts"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    songs: Mapped[list[Song]] = relationship(
        secondary="song_concepts", back_populates="concepts"
    )
    # Imagen ilustrativa (arte IA con la estética del proyecto para abstractos).
    image_url: Mapped[str | None] = mapped_column(String(1024))
    image_attribution: Mapped[str | None] = mapped_column(Text)
    image_license: Mapped[str | None] = mapped_column(String(64))
    image_source_url: Mapped[str | None] = mapped_column(String(1024))


class SongConcept(Base):
    __tablename__ = "song_concepts"

    song_id: Mapped[int] = mapped_column(
        ForeignKey("songs.id", ondelete="CASCADE"), primary_key=True
    )
    concept_id: Mapped[int] = mapped_column(
        ForeignKey("concepts.id", ondelete="CASCADE"), primary_key=True
    )


class Band(Base):
    """Grupo / sello afín al universo Robe-Extremoduro (bandas amigas como
    Fito & Fitipaldis, Marea, Platero y Tú, The Flying Rebollos, o el sello
    El Dromedario Records). Espejo de `Person` pero para grupos: NO está en el
    corpus de canciones (eso es solo Extremoduro/Robe), es ampliación del
    knowledge graph. Su seo_content lleva entity_type='band'.
    """

    __tablename__ = "bands"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="band")  # band|label
    founded_year: Mapped[int | None] = mapped_column(Integer)
    dissolved_year: Mapped[int | None] = mapped_column(Integer)
    bio_short: Mapped[str | None] = mapped_column(Text)
    bio_long: Mapped[str | None] = mapped_column(Text)          # artículo Wikipedia completo (contexto generación)
    wikipedia_url: Mapped[str | None] = mapped_column(String(500))
    wikidata_id: Mapped[str | None] = mapped_column(String(20), index=True)
    image_url: Mapped[str | None] = mapped_column(String(1024))
    image_attribution: Mapped[str | None] = mapped_column(Text)
    image_license: Mapped[str | None] = mapped_column(String(64))
    image_source_url: Mapped[str | None] = mapped_column(String(1024))
    members: Mapped[list | None] = mapped_column(JSONB)          # [{name, role}]
    related_note: Mapped[str | None] = mapped_column(Text)       # vínculo con Robe/Extremoduro
    relation_type: Mapped[str | None] = mapped_column(String(16))  # 'family' | 'friend' | None
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class RelatedVideo(Base):
    """Vídeo de YouTube relacionado (colaboración, entrevista, vídeo oficial)
    anclado a una o más entidades del universo Robe vía RelatedVideoEntity.

    NO es el vídeo canónico de una canción (eso es Song.youtube_id): aquí
    caben entrevistas, colaboraciones de Robe con otros artistas, vídeos
    oficiales de terceros que le involucran, etc. Sembrado desde
    data/related_videos.yaml (idempotente por youtube_id).
    """

    __tablename__ = "related_videos"

    id: Mapped[int] = mapped_column(primary_key=True)
    youtube_id: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # collaboration|interview|official|live
    upload_date: Mapped[date | None] = mapped_column(Date)
    # La subida con hora y zona (`snippet.publishedAt`), que es lo que pide Google en
    # `VideoObject.uploadDate`. Ver `scripts.seo.backfill_video_dates`.
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    entities: Mapped[list[RelatedVideoEntity]] = relationship(
        back_populates="video", cascade="all, delete-orphan"
    )


class RelatedVideoEntity(Base):
    """Ancla un RelatedVideo a una entidad por (entity_type, entity_slug). Sin
    FK a las tablas de entidad para poder anclar a cualquier tipo (person,
    artist, band, song) sin acoplar el esquema."""

    __tablename__ = "related_video_entities"
    __table_args__ = (
        UniqueConstraint(
            "video_id",
            "entity_type",
            "entity_slug",
            name="uq_related_video_entity",
        ),
        Index(
            "ix_related_video_entities_type_slug",
            "entity_type",
            "entity_slug",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(
        ForeignKey("related_videos.id", ondelete="CASCADE"), nullable=False, index=True
    )
    entity_type: Mapped[str] = mapped_column(String(16), nullable=False)  # person|artist|band|song
    entity_slug: Mapped[str] = mapped_column(String(160), nullable=False)

    video: Mapped[RelatedVideo] = relationship(back_populates="entities")


class Book(Base):
    """Libro del universo Extremoduro/Robe (sección /libros): biografías
    (De Profundis, Talento innato), ensayos (Poesía básica), monográficos
    (Cuaderno Efe Eme) y la única novela de Robe (El viaje íntimo de la
    locura). NO está en el corpus de canciones: es ampliación del knowledge
    graph + futura vía de afiliación. Metadatos bibliográficos VERIFICABLES,
    sembrados desde data/books.yaml (curados a mano, nunca inventados ni
    generados por LLM). `buy_links` queda preparado para los enlaces de
    compra/afiliado, que de momento NO se renderizan.
    """

    __tablename__ = "books"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    subtitle: Mapped[str | None] = mapped_column(String(300))
    authors: Mapped[list | None] = mapped_column(JSONB)          # ["Javier Menéndez Flores"]
    year: Mapped[int | None] = mapped_column(Integer)
    publisher: Mapped[str | None] = mapped_column(String(200))
    isbn: Mapped[str | None] = mapped_column(String(20))
    pages: Mapped[int | None] = mapped_column(Integer)
    language: Mapped[str] = mapped_column(String(8), nullable=False, default="es")
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="biografia")
    # biografia|ensayo|novela|monografico|poesia
    availability: Mapped[str] = mapped_column(String(16), nullable=False, default="new")
    # new|secondhand|out_of_print
    cover_url: Mapped[str | None] = mapped_column(String(1024))
    cover_attribution: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)            # sinopsis corta (listado + meta)
    body_md: Mapped[str | None] = mapped_column(Text)            # ficha larga (markdown, H2)
    buy_links: Mapped[list | None] = mapped_column(JSONB)        # [{store,url,label}] — afiliados (futuro)
    about: Mapped[list | None] = mapped_column(JSONB)            # ["extremoduro","robe"] → @graph
    meta_title: Mapped[str | None] = mapped_column(String(300))
    meta_description: Mapped[str | None] = mapped_column(String(400))
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ConsultQuestion(Base):
    """Registro de cada pregunta hecha al consultorio "Pregúntale al viento".

    Sirve para moderación (detectar abuso/ofensas), medir coste/uso y curar
    nuevas citas a partir de lo que la gente pregunta. Una fila por pregunta.
    """

    __tablename__ = "consult_questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str | None] = mapped_column(String(16))  # pragmatic | philosophical
    grounded: Mapped[bool | None] = mapped_column(Boolean)
    flagged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    answer_preview: Mapped[str | None] = mapped_column(Text)
    citations: Mapped[list | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FeatureQuery(Base):
    """Registro de uso de las features de búsqueda/descubrimiento (F2.4).

    Complementa a ConsultQuestion (consultorio): captura qué buscan los usuarios en
    el buscador semántico, en "completar" y en las listas por mood, para conocer el
    uso real y qué huecos de contenido revelan las consultas. El RATIO de uso agregado
    vive en GA4 (eventos); aquí guardamos el TEXTO (que no debe ir a analytics por PII).
    """

    __tablename__ = "feature_queries"
    __table_args__ = (Index("ix_feature_queries_feature_created", "feature", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    feature: Mapped[str] = mapped_column(String(24), nullable=False)  # search | complete | mood
    query: Mapped[str] = mapped_column(Text, nullable=False)
    n_results: Mapped[int | None] = mapped_column(Integer)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


# --- Fase 3: blog/noticias --------------------------------------------------


class Post(Base):
    """Entrada de blog/noticias en la web pública.

    `kind`:
      - 'editorial':         artículo manual del admin (long-form).
      - 'news':              noticia raspada de fuente externa whitelisted.
      - 'anniversary':       efeméride Robe (nacimiento/muerte). Excepción al
                             cap semanal: siempre se publica el día exacto.
      - 'album-anniversary': aniversario de lanzamiento de un disco. Misma
                             excepción al cap que `anniversary`.
      - 'spotlight':         análisis editorial de una canción del catálogo,
                             generado por rotación semanal.
      - 'evergreen':         pieza sobre una taxonomía (tema/lugar/concepto),
                             relleno cuando el resto no llega al mínimo.

    `status`:
      draft → pending_review → approved → scheduled → published (o rejected).
      `scheduled` significa "esperando hueco" cuando el cap de `WEEKLY_CAP`/sem ya está
      ocupado; el cron `flush_scheduled_due` lo promueve a `published` cuando
      llega su `scheduled_for`.
    Solo las publicadas se muestran en /blog y entran al sitemap.
    """

    __tablename__ = "posts"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    excerpt: Mapped[str | None] = mapped_column(Text)
    body_md: Mapped[str] = mapped_column(Text, nullable=False)
    hero_image_url: Mapped[str | None] = mapped_column(String(1000))
    # ALT descriptivo de la imagen hero (accesibilidad + SEO). Describe la FOTO
    # real (p.ej. "Robe en directo en Villaviciosa, 2007"), no el título del post.
    hero_image_alt: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Atribución y licencia de la imagen (Wikimedia Commons). Renderizadas en
    # el footer del post para cumplir con la licencia (CC-BY/CC-BY-SA exigen
    # author + licencia + enlace a la fuente).
    hero_image_attribution: Mapped[str | None] = mapped_column(Text, nullable=True)
    hero_image_license: Mapped[str | None] = mapped_column(String(64), nullable=True)
    hero_image_source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # URLs largas (Google News genera URLs de >500 chars).
    source_url: Mapped[str | None] = mapped_column(String(1000))
    source_name: Mapped[str | None] = mapped_column(String(200))
    meta_title: Mapped[str | None] = mapped_column(String(256))
    meta_description: Mapped[str | None] = mapped_column(String(512))
    # Keyword objetivo a la que apunta el artículo (anti-canibalización: no dos
    # posts a la misma KW). `target_keyword_slug` es la versión normalizada para
    # el índice/dedup. Lo setea `materialize_proposals` desde la propuesta.
    target_keyword: Mapped[str | None] = mapped_column(String(160), nullable=True)
    target_keyword_slug: Mapped[str | None] = mapped_column(
        String(160), nullable=True, index=True
    )
    # Huella estable del tema (anti-duplicados transversal). Copiada desde la
    # propuesta al materializar; ver `ContentProposal.content_key`.
    content_key: Mapped[str | None] = mapped_column(String(160), index=True)
    anniversary_year: Mapped[int | None] = mapped_column(Integer)
    # Fecha real del evento de la noticia (copiada de la propuesta al
    # materializar); permite detectar contenido caducado. Ver ContentProposal.
    event_date: Mapped[date | None] = mapped_column(Date)
    # Override del admin: publicar "sí o sí" aunque no pase el gate de calidad
    # (rigor/longitud/foco). Se mantiene el fact-check canónico. Copiado de la
    # propuesta al materializar.
    force_publish: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Cuando status='scheduled', momento en que el scheduler lo publicará.
    scheduled_for: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    approved_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    # Un gate retuvo la pieza al intentar publicarla, y por qué. Sirve para que el
    # correo de revisión NO ofrezca un botón «aprobar» que no puede funcionar: ese
    # botón llama al tronco de publicación, que vuelve a encontrarse el mismo gate.
    # Se limpia en cuanto cambia `body_md` (PUT del panel): el motivo de ayer no
    # describe el texto de hoy. No hace falta un `notified_at` al lado: el digest
    # de las 09:15 ya firma por IDs de la cola (`notify_review._signature`) y no
    # reenvía lo mismo dos veces.
    review_blocked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    review_blocked_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Qué gate la retuvo (`rigor`, `lyrics`, `completeness`…). Si el MISMO gate
    # la vuelve a frenar sin que haya cambiado el cuerpo, se retira
    # (`publishing.propose_for_review`): el correo no la manda en bucle.
    review_blocked_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Marca de cuándo se incluyó este post en un envío de newsletter (legacy,
    # mantenido por compatibilidad con el dispatcher diario). Para el flujo
    # newsletter-on-publish (cap 2/sem) usamos `newsletter_dispatched_at`.
    newsletter_sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Idempotencia del envío de email al publicar el post. NOT NULL → ya
    # mandado, no se vuelve a enviar aunque rearranque el cron.
    newsletter_dispatched_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Entidades mencionadas (Person, MusicGroup, Place, etc.) para enriquecer
    # schema.org `mentions`. Mismo formato que SeoContent.entities.
    entities: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # Vídeo embebido del post (YouTube), con metadatos REALES para el
    # VideoObject (JSON-LD): {youtube_id, title, upload_date (ISO), channel}.
    video: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Lista de vídeos (posts premium/flagship llevan varios: oficial + directo +
    # entrevista). Cada uno {youtube_id, title, upload_date, channel}. `video`
    # (arriba) se mantiene por compatibilidad = primer elemento de `videos`.
    videos: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    # Engagement (WS B): score 0-100 de interés para un fan real y tier derivado
    # (standard|premium|flagship) que modula extensión, profundidad y multimedia.
    engagement_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quality_tier: Mapped[str | None] = mapped_column(String(16), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "kind IN ('editorial', 'news', 'anniversary', 'spotlight', "
            "'evergreen', 'album-anniversary')",
            name="ck_posts_kind",
        ),
        CheckConstraint(
            "status IN ('draft', 'pending_review', 'approved', 'scheduled', "
            "'published', 'rejected')",
            name="ck_posts_status",
        ),
    )


# --- Fase 3: newsletter -----------------------------------------------------


class Subscriber(Base):
    """Suscriptor de la newsletter de Entre Interiores.

    Doble opt-in: una fila se crea en 'pending' tras el form de suscripción y
    pasa a 'confirmed' solo después de visitar el link de confirmación que
    envía el email. La fila se conserva tras unsubscribe (compliance RGPD y
    para que reintentar suscribirse no requiera nueva doble confirmación).
    """

    __tablename__ = "subscribers"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(256), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    confirm_token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    unsubscribe_token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    subscribed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    unsubscribed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source: Mapped[str | None] = mapped_column(String(40))  # footer|blog|...

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'confirmed', 'unsubscribed', 'bounced')",
            name="ck_subscribers_status",
        ),
    )


# --- Fase 4: knowledge graph (personas + band memberships) ------------------


class Person(Base):
    """Persona del universo editorial (miembro de banda, colaborador, líder
    de grupo amigo, etc.). Independiente de `Artist` porque una persona puede
    pertenecer a varias bandas con roles distintos en eras distintas.

    `wikidata_id` (Q-ID, ej. 'Q3500822') permite enriquecer datos y emitir
    `sameAs` en JSON-LD para que Google una entidades cross-source.
    """

    __tablename__ = "persons"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(256), nullable=False)
    stage_name: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    birth_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    death_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    birth_place: Mapped[str | None] = mapped_column(String(200), nullable=True)
    bio_short: Mapped[str | None] = mapped_column(Text, nullable=True)
    bio_long: Mapped[str | None] = mapped_column(Text, nullable=True)  # artículo Wikipedia completo (contexto generación)
    instruments: Mapped[list] = mapped_column(  # Wikidata P1303 [{name, wikidata_id, ...}]
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    wikipedia_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    wikidata_id: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    image_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    image_attribution: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_license: Mapped[str | None] = mapped_column(String(64), nullable=True)
    image_source_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # Enriquecimiento desde Wikidata. Estructura común para los 3:
    #   [{"name": str, "wikidata_id": str, "wikidata_url": str,
    #     "wikipedia_url": str | None}]
    other_bands: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    notable_works: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    occupations: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    memberships: Mapped[list["BandMembership"]] = relationship(
        back_populates="person", cascade="all, delete-orphan"
    )


class BandMembership(Base):
    """Relación N:M Person↔Artist con `role` (vocalista, guitarrista, etc.) y
    `era` (string libre tipo "1987-2014" o "Etapa Pedrá") para distinguir
    pertenencias múltiples a una misma banda en momentos distintos.
    """

    __tablename__ = "band_memberships"
    __table_args__ = (
        UniqueConstraint(
            "person_id",
            "artist_id",
            "role",
            "era",
            name="uq_band_memberships_person_artist_role_era",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    person_id: Mapped[int] = mapped_column(
        ForeignKey("persons.id", ondelete="CASCADE"), nullable=False, index=True
    )
    artist_id: Mapped[int] = mapped_column(
        ForeignKey("artists.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(64), nullable=False)
    era: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_founder: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    person: Mapped[Person] = relationship(back_populates="memberships")
    artist: Mapped[Artist] = relationship()


# --- Observabilidad scraper -------------------------------------------------


class NewsSourceRun(Base):
    """Run del scraper de noticias. Una fila por fuente y por ejecución, para
    poder diagnosticar fuentes que dejen de funcionar (parser cambia, RSS se
    cae, etc.).
    """

    __tablename__ = "news_source_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_name: Mapped[str] = mapped_column(String(200), nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    items_found: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_inserted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_scheduled: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_published: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


# --- Banco de propuestas editoriales ----------------------------------------


class ContentProposal(Base):
    """Idea editorial en el banco de propuestas.

    El cron `generate_proposals` crea propuestas ligeras (sin body) de todo
    el catálogo; el scraper crea propuestas `kind='news'` con body ya hecho.
    El admin las valida (aprobar/rechazar) y las programa desde la pestaña
    /biblioteca/admin/blog, máximo `WEEKLY_CAP` por semana. Al llegar la fecha, el
    materializador genera el body si falta y crea el `Post`.

    `status`: proposed → approved → scheduled → used (o discarded), y `merged`
    cuando la idea no se escribe como post sino que AMPLÍA una página que ya
    existe (`merge_target` + `merge_opportunity_id`, ver `content_placement`).
    """

    __tablename__ = "content_proposals"
    __table_args__ = (
        CheckConstraint(
            "status IN ('proposed', 'approved', 'scheduled', 'used', "
            "'discarded', 'merged')",
            name="ck_content_proposals_status",
        ),
        CheckConstraint(
            "kind IN ('news', 'spotlight', 'evergreen', 'anniversary', "
            "'album-anniversary')",
            name="ck_content_proposals_kind",
        ),
        UniqueConstraint(
            "kind", "source_type", "source_id",
            name="uq_content_proposals_kind_source",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    source_type: Mapped[str | None] = mapped_column(String(16))  # song|theme|place|concept|album
    source_id: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    angle: Mapped[str | None] = mapped_column(Text)
    body_md: Mapped[str | None] = mapped_column(Text)
    excerpt: Mapped[str | None] = mapped_column(Text)
    meta_title: Mapped[str | None] = mapped_column(String(256))
    meta_description: Mapped[str | None] = mapped_column(String(512))
    hero_image_url: Mapped[str | None] = mapped_column(String(1000))
    hero_image_alt: Mapped[str | None] = mapped_column(Text)
    hero_image_attribution: Mapped[str | None] = mapped_column(Text)
    hero_image_license: Mapped[str | None] = mapped_column(String(64))
    hero_image_source_url: Mapped[str | None] = mapped_column(String(1000))
    # URLs largas (Google News genera URLs de >500 chars).
    source_url: Mapped[str | None] = mapped_column(String(1000))
    source_name: Mapped[str | None] = mapped_column(String(200))
    entities: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # Keywords objetivo con volumen de búsqueda (DataForSEO). Estructura:
    # [{"keyword": str, "volume": int, "cpc": float|None, "competition": float|None}]
    keywords: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # Keyword principal de la propuesta (la de mayor prioridad de `keywords`),
    # su volumen, si es long-tail y de qué señal viene (corpus|dataforseo|gsc).
    target_keyword: Mapped[str | None] = mapped_column(String(160), nullable=True)
    target_keyword_slug: Mapped[str | None] = mapped_column(
        String(160), nullable=True, index=True
    )
    search_volume: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_longtail: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    signal_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="proposed"
    )
    # Huella estable del tema para deduplicar entre tipos y semanas (mismo
    # patrón que `InstagramQueueItem.content_key`). P.ej. "spotlight:song_123",
    # "evergreen:<kw-slug>", "anniversary:<album-slug>_2008",
    # "news:<evento-normalizado>". La rellena el productor de la propuesta.
    content_key: Mapped[str | None] = mapped_column(String(160), index=True)
    # Fecha SUGERIDA para programar (la de la efeméride: aniversario de disco,
    # cumpleaños/muerte de Robe). Solo es una sugerencia que el panel pre-rellena;
    # `scheduled_for` sigue siendo la fecha real elegida por el admin.
    recommended_date: Mapped[date | None] = mapped_column(Date)
    # Fecha REAL del evento del que trata la noticia (concierto, festival,
    # homenaje…), SOLO si aparece explícita en la fuente (nunca inventada). Si
    # es futura, gobierna la antelación de publicación; si llega pasada, dispara
    # la caducidad (crónica o cancelación). NULL = pieza atemporal.
    event_date: Mapped[date | None] = mapped_column(Date)
    # Vídeo embebido (YouTube) con metadatos REALES para el VideoObject (JSON-LD):
    # {youtube_id, title, upload_date, channel}. Lo provee research_and_write; se
    # copia a Post.video al materializar.
    video: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Lista de vídeos (premium/flagship). Se copia a Post.videos al materializar.
    videos: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    # Engagement (WS B): score 0-100 y tier (standard|premium|flagship).
    engagement_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quality_tier: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Override del admin: publicar "sí o sí" saltando el gate de calidad
    # (rigor/longitud/foco); el fact-check canónico se mantiene.
    force_publish: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    scheduled_for: Mapped[date | None] = mapped_column(Date)
    post_id: Mapped[int | None] = mapped_column(
        ForeignKey("posts.id", ondelete="SET NULL")
    )
    # ¿Post nuevo o ampliar una página que ya existe? Lo calcula
    # `content_placement.analyze` con la evidencia de cada candidato (GSC, entidad,
    # similitud). Estructura en `content_placement.Placement.to_dict`.
    placement: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Ficha de una idea de TEMA (`ideas_temas.Tema`: términos, consultas, web, cluster…).
    # El borrador lee lo mismo con lo que la puerta midió su material (04-12-2026).
    tema: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Lo comprobado FUERA del artículo de una noticia (`noticia_ampliada`, 08-12-2026):
    # consultas, hechos afirmados con su tramo literal y su URL, y descartes con su motivo.
    ampliacion: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Destino elegido al fusionar («ficha:<seo_content_id>» | «post:<id>») y la
    # oportunidad que lleva el borrador del antes/después.
    merge_target: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # Sin FK a propósito: los tests del blog montan `content_proposals` sola en
    # SQLite (`to_metadata`) y una FK a `seo_opportunities` no resolvería.
    merge_opportunity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Juicio de la cascada en seco (`blog_gates`) al preparar el borrador, días antes
    # de publicar. `review_verdict`: pasa | retenida. `review_reasons`: {bloquea,
    # motivos, faltan_datos}. Migración `blogjuez2026_01`.
    review_verdict: Mapped[str | None] = mapped_column(String(16), nullable=True)
    review_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    review_reasons: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0"))
    # Quién descarta y por qué (antes solo iba en un correo: 419 descartes sin motivo).
    discard_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    discarded_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    discarded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


# --- Noticias agregadas + cola de Instagram ----------------------------------


class NewsItem(Base):
    """Noticia agregada del universo Robe / Extremoduro.

    El agregador (`scripts/news/aggregate.py`) descarga las fuentes de
    `data/news_sources.yaml` y guarda aquí titular + enlace + extracto breve
    + atribución. Es el almacén ÚNICO del que beben los dos consumidores:

      - blog:      filtra `policy` que incluya 'blog' → reescribe → propuestas.
      - instagram: usa todas → selecciona temas → publica enlazando al medio.

    `policy` se denormaliza de la fuente para poder filtrar sin joins.
    Las noticias con más de 7 días se purgan en cada ciclo del agregador.

    CUERPO DEL ARTÍCULO (`body_*`, desde el 22-09-2026): antes NO se guardaba,
    por respeto de derechos tipo agregador. Se guarda ahora porque sin él el
    modelo escribía a ciegas: medido sobre la cola de Instagram, 177 de 212
    noticias (83,5%) no tenían ni extracto —los feeds de Google News repiten el
    titular y el agregador lo vacía—, y con un titular por todo material se
    publicó una identidad equivocada y una afinidad que nadie había dicho.
    Sigue sin ser un archivo: esta tabla se purga a los 7 días, así que es caché
    de trabajo. Y el cuerpo NO se copia al snapshot de `instagram_queue`, que es
    lo que sobrevive: de un artículo ajeno ahí queda titular, enlace y extracto.
    """

    __tablename__ = "news_items"
    __table_args__ = (
        CheckConstraint(
            "policy IN ('blog+ig', 'ig-only')",
            name="ck_news_items_policy",
        ),
        Index("ix_news_items_fetched_at", "fetched_at"),
        Index("ix_news_items_published_at", "published_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    url: Mapped[str] = mapped_column(String(700), nullable=False, unique=True)
    source_key: Mapped[str] = mapped_column(String(64), nullable=False)
    source_name: Mapped[str] = mapped_column(String(200), nullable=False)
    # Medio real cuando el feed es un agregador (el <source> de Google News).
    source_medium: Mapped[str | None] = mapped_column(String(200))
    summary: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(40))
    policy: Mapped[str] = mapped_column(String(16), nullable=False)
    relevance_score: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # True cuando el consumidor del blog ya generó una propuesta a partir de ella.
    consumed_blog: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    # --- Material real del artículo (ver docstring) ------------------------- #
    # URL del medio de verdad. `url` suele ser un enlace de Google News, que NO
    # redirige: hay que traducirlo (`services/google_news_url`). Guardarlo evita
    # re-resolverlo y hace que el «fuente ↗» del panel lleve al artículo.
    body_url: Mapped[str | None] = mapped_column(String(700))
    body_text: Mapped[str | None] = mapped_column(Text)
    body_chars: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    # pending | ok | blocked | paywall_or_short | unresolved | unreachable
    # Los cuatro del medio son definitivos salvo `unreachable`, que se reintenta.
    body_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="pending", server_default=text("'pending'")
    )
    body_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InstagramQueueItem(Base):
    """Post encolado para publicar en Instagram (@entreinterioresrobe).

    Cada fila es un tema del día (noticia agregada, artículo del blog o
    efeméride) ya preparado con su caption e imagen. El cron diario encola
    `POSTS_PER_DAY` items; el admin puede encolar/quitar a mano desde
    /biblioteca/admin/instagram. El cron de publicación coge el siguiente
    `pending` y lo sube vía la Graph API de Meta.

    `status`: proposed → pending → prepared → published (o failed / discarded).
    Los items `proposed` (evergreen sin noticia) esperan aprobación del admin en
    el panel antes de pasar a `pending` y entrar en la cola de publicación.

    `content_type`: news | blog | quote | ephemeris | anecdote | robe_quote.
    """

    __tablename__ = "instagram_queue"
    __table_args__ = (
        CheckConstraint(
            "status IN ('proposed', 'pending', 'prepared', 'published', "
            "'failed', 'discarded')",
            name="ck_instagram_queue_status",
        ),
        # Declarado aquí además de en la migración: sin esto el CHECK solo existía
        # en Postgres, y los tests (SQLite) daban por buenos formatos inventados.
        CheckConstraint(
            "media_type IN ('IMAGE', 'CAROUSEL', 'REELS', 'CLIP', 'PRODUCT')",
            name="ck_instagram_queue_media_type",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    news_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("news_items.id", ondelete="SET NULL")
    )
    blog_post_id: Mapped[int | None] = mapped_column(
        ForeignKey("posts.id", ondelete="SET NULL")
    )
    day: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    slot: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Orden manual de publicación (menor = antes). Lo reordena el admin
    # arrastrando en el planner; `slot`/`day`/`created_at` quedan de desempate.
    position: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, index=True
    )
    # Tipo de contenido: news | blog | quote | ephemeris | anecdote | robe_quote |
    # clip | product. Distingue la actualidad (news/blog) del evergreen anclado al
    # corpus, y ambos de los que traen su propio tema (`clip` es un vídeo concreto,
    # `product` una consulta concreta a la web).
    content_type: Mapped[str] = mapped_column(
        String(24), nullable=False, default="news"
    )
    # Huella estable del contenido para deduplicar entre semanas (no repetir el
    # mismo verso/efeméride/cita/anécdota). P.ej. "quote:line_1234",
    # "ephemeris:album_la-ley-innata_2008", "robe_quote:<hash>".
    content_key: Mapped[str | None] = mapped_column(String(160), index=True)
    # Fecha fija de publicación para contenido con efeméride (aniversario de
    # disco, cumpleaños): si está, el item SOLO se publica ese día exacto y NO
    # entra en el goteo normal. NULL = evergreen normal (cuentagotas).
    publish_on: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    # Programación EXACTA hecha a mano desde el panel (fecha + hora). Convive con
    # `publish_on`, que es de día suelto y lo pone el generador de efemérides:
    # aquí el admin decide el momento. Si está, el item no entra en el goteo.
    publish_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    # Snapshot del tema (sobrevive aunque se borre la noticia / el post).
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    category: Mapped[str | None] = mapped_column(String(40))
    summary: Mapped[str | None] = mapped_column(Text)
    # Lo que se apunta SOBRE el post y no es el post: por qué se eligió un clip,
    # el corte, la transcripción del tramo, avisos de la ingesta. Lo ven el
    # correo de aprobación y el panel, y NUNCA un redactor ni un caption. Antes
    # vivía en `summary` y cuatro caminos de respaldo lo publicaban: el #487 y el
    # #374 salieron con «Tramo 45-57s… Motivos:… Corte: pausa» en el caption.
    notas_internas: Mapped[str | None] = mapped_column(Text)
    # De dónde salió la imagen que se publica, de verdad (no la que se intentó):
    # portada · ficha · foto:<fuente> · hero_blog · ia · video · producto ·
    # reel_propio. Antes no se guardaba y solo se podía reconstruir a mano: el
    # 09-11-2026 la reconstrucción dio 12 de 51 posts con IA en un mes.
    image_origin: Mapped[str | None] = mapped_column(String(32))
    source_name: Mapped[str | None] = mapped_column(String(200))
    source_url: Mapped[str | None] = mapped_column(String(700))
    caption: Mapped[str | None] = mapped_column(Text)
    # Formato del post. Los cinco son lo mismo desde la cola: formas que puede
    # tomar una publicación.
    #   IMAGE    · una foto
    #   CAROUSEL · 2-10 diapositivas
    #   REELS    · vídeo propio (verso animado, sin audio)
    #   CLIP     · fragmento de vídeo de otro canal, con su sonido
    #   PRODUCT  · pieza que enseña una funcionalidad de la web
    media_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="IMAGE"
    )
    # True si el formato lo eligió una PERSONA en el panel. El repartidor
    # automático de formatos no toca los bloqueados.
    media_locked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    # Espejo de la diapositiva 0. Se conservan aunque el post sea un carrusel:
    # así el camino de foto única sigue intacto y la previsualización del panel
    # no depende de la tabla hija.
    image_url: Mapped[str | None] = mapped_column(String(700))
    image_path: Mapped[str | None] = mapped_column(String(500))
    # Con qué se pintó la portada (titular, categoría, verso): lo que hace falta
    # para regenerar SOLO la imagen desde el panel sin reescribir el texto
    # (`portada_manual`). Lo rellena `prepare`.
    portada: Mapped[dict | None] = mapped_column(_JSON, nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending"
    )
    ig_media_id: Mapped[str | None] = mapped_column(String(64))
    # Pasó las guardas, pero algo pide que lo mire una persona (la foto no se
    # pudo comprobar con visión, se silenció una entidad…). Vive aquí y no en
    # `instagram_post_evidence` porque hay que filtrar y ordenar por él en SQL,
    # y porque el aprobado en bloque tiene que poder negarse.
    needs_human: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    error: Mapped[str | None] = mapped_column(Text)
    # Intentos de publicación gastados. Un `failed` NO era el final de nada por
    # decisión, sino porque `due_pinned`/`next_pending` filtran por
    # pending/prepared: un fallo transitorio (Cloudinary, un timeout de Meta)
    # mataba el post para siempre sin reintento posible. Con esto vuelve a la
    # cola hasta `MAX_PUBLISH_ATTEMPTS`, y solo los fallos que son culpa del item
    # gastan intento (una caída global de la conexión, no).
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Cuándo se intentó por última vez, y con qué código falló ("25/2207050").
    # Juntas hacen dos cosas: espaciar los reintentos (`RETRY_COOLDOWN_H`, sin
    # ellas el cron quemaba los 3 intentos en 45 minutos) y permitir deducir de
    # la propia cola si Meta nos está bloqueando ahora mismo, sin un flag que
    # alguien tenga que acordarse de apagar (`publisher.publicacion_bloqueada`).
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(24))
    # «Rehacer material» desde el panel corre en SEGUNDO PLANO (16-12-2026).
    # `prepare` tarda varios minutos y Cloudflare corta a los 100 s: el panel
    # recibía un 524 y nunca veía el resultado. `rehacer_desde` es la reserva (el
    # trabajo en curso, que caduca a los `publisher.CADUCA_REHACER_MIN` por si un
    # reinicio lo mata); mientras dura, el goteo no lo publica y el panel no deja
    # tocarlo. `rehacer_error` dice por qué no salió (el material de antes sigue)
    # y `rehacer_aviso` lo que salió distinto de lo pedido (la imagen elegida a
    # mano ya no se podía bajar).
    rehacer_desde: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rehacer_error: Mapped[str | None] = mapped_column(Text)
    rehacer_aviso: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    media: Mapped[list["InstagramQueueMedia"]] = relationship(
        back_populates="item",
        cascade="all, delete-orphan",
        order_by="InstagramQueueMedia.position",
        lazy="selectin",
    )


class InstagramQueueMedia(Base):
    """Una pieza de media (imagen o vídeo) de un post de Instagram.

    Un post de foto única tiene exactamente una fila (posición 0); un carrusel,
    entre 2 y 10. Se modela como tabla hija y no como JSONB porque el panel
    reordena y regenera diapositivas sueltas mientras el cron puede estar
    leyendo: con un array habría que reescribirlo entero en cada cambio.
    """

    __tablename__ = "instagram_queue_media"
    __table_args__ = (
        CheckConstraint("kind IN ('image','video')", name="ck_iqm_kind"),
        # En Postgres esta restricción se crea DEFERRABLE INITIALLY DEFERRED (ver
        # la migración igmedia2026_01): reordenar N diapositivas colisiona a
        # mitad del bucle si se comprueba fila a fila. Aquí no se declara porque
        # SQLite —que es lo que usan los tests— no entiende DEFERRABLE.
        UniqueConstraint(
            "item_id", "position", name="uq_instagram_queue_media_item_pos"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(
        ForeignKey("instagram_queue.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False, default="image")
    # Layout que la generó: cover | verse | fact | list | timeline | closing.
    role: Mapped[str | None] = mapped_column(String(16))
    local_path: Mapped[str | None] = mapped_column(String(500))
    url: Mapped[str | None] = mapped_column(String(700))
    # Permite limpiar en Cloudinary lo que quede huérfano de un carrusel fallido.
    cloudinary_public_id: Mapped[str | None] = mapped_column(String(200))
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    duration_s: Mapped[float | None] = mapped_column(Float)
    cover_url: Mapped[str | None] = mapped_column(String(700))
    ig_container_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    item: Mapped["InstagramQueueItem"] = relationship(back_populates="media")


class InstagramPostEvidence(Base):
    """Por qué este post dice lo que dice: de dónde salió cada cosa.

    Nace del item 348 (17-09-2026). El panel enseñaba «imagen ✓» —un booleano—
    sobre una foto de Pep Guardiola en una noticia sobre la presidenta de la
    Junta de Extremadura, y el caption a su lado. Con eso delante, cazar el fallo
    exigía reconocer la cara y luego abrir la noticia original a mano. La query
    que buscó la foto no se guardaba en ninguna parte: solo quedaba en una línea
    del log del cron, que rota.

    Tabla aparte y no columnas en `instagram_queue` porque la cola es CALIENTE
    —el publicador la escribe cada quince minutos— y esto es un registro frío de
    auditoría, casi todo JSON.

    Los JSON usan una variante: JSONB en Postgres, JSON en SQLite, porque los
    tests corren sobre SQLite y JSONB no viaja.
    """

    __tablename__ = "instagram_post_evidence"

    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(
        ForeignKey("instagram_queue.id", ondelete="CASCADE"),
        nullable=False, unique=True, index=True,
    )

    # --- El material del que se escribió ---
    material_url: Mapped[str | None] = mapped_column(String(700))
    material_status: Mapped[str | None] = mapped_column(String(24))
    material_chars: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # --- Quién es quién ---
    # [{surface, kind, status, label, description, qid, context, reason,
    #   candidates: [...]}]
    entities: Mapped[list | None] = mapped_column(_JSON)
    subject_label: Mapped[str | None] = mapped_column(String(200))
    subject_qid: Mapped[str | None] = mapped_column(String(32))
    subject_description: Mapped[str | None] = mapped_column(String(300))

    # --- La foto ---
    photo_source: Mapped[str | None] = mapped_column(String(32))
    photo_verdict: Mapped[str | None] = mapped_column(String(40))
    photo_reason: Mapped[str | None] = mapped_column(Text)
    photo_query: Mapped[str | None] = mapped_column(String(300))
    photo_page_url: Mapped[str | None] = mapped_column(String(700))
    photo_site: Mapped[str | None] = mapped_column(String(200))
    photo_evidence: Mapped[list | None] = mapped_column(_JSON)

    # --- El texto ---
    claims: Mapped[list | None] = mapped_column(_JSON)   # [{claim, verdict, evidence}]
    avisos: Mapped[list | None] = mapped_column(_JSON)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class VideoClip(Base):
    """Un fragmento de vídeo de YouTube usado en una publicación de Instagram.

    La decisión editorial es publicar clips de canales ajenos sin pedir permiso
    previo y atender las reclamaciones si llegan. Esta tabla es lo que hace eso
    sostenible: guarda DE DÓNDE salió cada clip (vídeo, canal, tramo exacto),
    quién lo aprobó y en qué publicación acabó, de modo que ante un aviso se
    puede responder en minutos y retirarlo con un botón.

    Mismo ciclo que `YoutubeIngestQueue`, y por la misma razón: la IP del
    servidor está bloqueada por YouTube, así que la descarga la hace un daemon
    en la Mac y empuja el resultado por HTTP.

    Estados: requested → downloading → ready → published → retired | failed.
    """

    __tablename__ = "video_clips"
    __table_args__ = (
        CheckConstraint(
            "status IN ('requested','downloading','ready','published',"
            "'retired','failed')",
            name="ck_video_clips_status",
        ),
        CheckConstraint("end_s > start_s", name="ck_video_clips_tramo"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # --- Procedencia: lo que se enseña si alguien reclama ---
    video_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    url: Mapped[str] = mapped_column(String(500), nullable=False)
    video_title: Mapped[str | None] = mapped_column(String(500))
    channel_title: Mapped[str | None] = mapped_column(String(200))
    channel_url: Mapped[str | None] = mapped_column(String(500))
    # --- Tramo utilizado ---
    start_s: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    end_s: Mapped[float] = mapped_column(Float, nullable=False)
    subtitle: Mapped[str | None] = mapped_column(Text)
    # Lo que se QUEMA en el vídeo, que no es lo mismo que el título del post:
    # aquí caben ~32 caracteres por línea y lo que sobra se recorta sin avisar.
    # Sin esto, el rótulo era el titular entero y salía cortado por los dos
    # lados. Vacío = se usa `subtitle`, como el alta manual del panel.
    overlay: Mapped[str | None] = mapped_column(Text)
    # Clip de UNA canción: cuál es y si el tramo está por localizar. Con
    # `buscar_estribillo`, `start_s/end_s` son provisionales y el daemon los
    # fija al encontrar el estribillo en el audio; si no lo oye, no hay clip.
    song_id: Mapped[int | None] = mapped_column(ForeignKey("songs.id", ondelete="SET NULL"))
    buscar_estribillo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false")
    # --- Ciclo de vida ---
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="requested", index=True
    )
    local_path: Mapped[str | None] = mapped_column(String(500))
    url_cdn: Mapped[str | None] = mapped_column(String(700))
    cloudinary_public_id: Mapped[str | None] = mapped_column(String(200))
    duration_s: Mapped[float | None] = mapped_column(Float)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    # --- Trazabilidad ---
    requested_by: Mapped[str | None] = mapped_column(String(200))
    queue_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("instagram_queue.id", ondelete="SET NULL")
    )
    ig_media_id: Mapped[str | None] = mapped_column(String(64))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retired_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    @property
    def atribucion(self) -> str:
        """Texto de crédito que va SIEMPRE con el clip, en la pieza y el caption."""
        canal = (self.channel_title or "").strip()
        return f"🎬 Vídeo: {canal}" if canal else "🎬 Vídeo de YouTube"



# --- Listas de reproducción (zona privada) ---------------------------------


class Playlist(Base):
    """Lista de reproducción manual de un usuario. Las listas por estado de
    ánimo se generan al vuelo (embeddings) y NO se persisten aquí."""

    __tablename__ = "playlists"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    items: Mapped[list["PlaylistItem"]] = relationship(
        back_populates="playlist",
        cascade="all, delete-orphan",
        order_by="PlaylistItem.position",
    )


class PlaylistItem(Base):
    __tablename__ = "playlist_items"
    __table_args__ = (
        UniqueConstraint("playlist_id", "song_id", name="uq_playlist_song"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    playlist_id: Mapped[int] = mapped_column(
        ForeignKey("playlists.id", ondelete="CASCADE"), index=True, nullable=False
    )
    song_id: Mapped[int] = mapped_column(
        ForeignKey("songs.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    playlist: Mapped[Playlist] = relationship(back_populates="items")
    song: Mapped[Song] = relationship()


class EntityEdge(Base):
    """Grafo de conocimiento unificado: una arista entre dos entidades del
    corpus (artist/album/song/person/band/theme/place/concept).

    Derivado e IDEMPOTENTE: lo repuebla `scripts/graph/build_graph.py` a partir
    de las tablas relacionales (FK, SongTheme/Place/Concept, BandMembership) y
    los JSONB (Person.other_bands, SeoContent/Post.entities). Consultable en
    ambos sentidos (índices en src y dst). `edge_type` ∈ {song_of_album,
    album_of_artist, song_theme, song_place, song_concept, member_of,
    other_band, video_of, mentions, lyrics_by, music_by, adapted_from,
    vocals_by}. `vocals_by` (coros/voces de la grabación) también sale de `SongCredit`.

    Los tres últimos (autoría) los genera `build_graph.py` desde `SongCredit`:
    conectan una canción con la persona que firma su letra/música o el poema
    original adaptado (p.ej. song → person Manolo Chinato vía adapted_from).
    """

    __tablename__ = "entity_edges"
    __table_args__ = (
        UniqueConstraint(
            "src_type", "src_id", "edge_type", "dst_type", "dst_id",
            name="uq_entity_edges",
        ),
        Index("ix_entity_edges_src", "src_type", "src_id"),
        Index("ix_entity_edges_dst", "dst_type", "dst_id"),
        Index("ix_entity_edges_type", "edge_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    src_type: Mapped[str] = mapped_column(String(16), nullable=False)
    src_id: Mapped[int] = mapped_column(Integer, nullable=False)
    src_slug: Mapped[str] = mapped_column(String(180), nullable=False)
    edge_type: Mapped[str] = mapped_column(String(32), nullable=False)
    dst_type: Mapped[str] = mapped_column(String(16), nullable=False)
    dst_id: Mapped[int] = mapped_column(Integer, nullable=False)
    dst_slug: Mapped[str] = mapped_column(String(180), nullable=False)
    weight: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    meta: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class EntityRelation(Base):
    """Una relación entre entidades que sale en el JSON-LD, CON SU FUENTE.

    Plan de datos estructurados, fase 1 (13-11-2026). A diferencia de
    `entity_edges` (derivado, se reconstruye cada noche), esto es la fuente de verdad
    de lo que no tiene otra autoridad: `band_memberships` manda en la formación de
    Extremoduro y Robe, `song_credits` en los créditos y `album_tracks` en las pistas,
    y eso NO se carga aquí (lo rechaza `relations.validar`).

    Cada hecho se guarda UNA vez y en un sentido; la inversa (`member` ↔ `memberOf`)
    se deriva al servir. Solo se emite lo `verificada`. Las identidades acreditadas
    (Wikidata, MusicBrainz…) son filas `sameAs` con `object_literal` = la URL.

    `clave` es derivada y no nula: Postgres trata los NULL como distintos, así que una
    restricción única sobre columnas que pueden ser NULL no evitaría duplicados.
    """

    __tablename__ = "entity_relations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('verificada', 'pendiente', 'rechazada')",
            name="ck_entity_relations_status",
        ),
        CheckConstraint(
            "(object_id IS NOT NULL) <> (object_literal IS NOT NULL)",
            name="ck_entity_relations_objeto",
        ),
        Index("ix_entity_relations_subject", "subject_type", "subject_id"),
        Index("ix_entity_relations_object", "object_type", "object_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    clave: Mapped[str] = mapped_column(String(600), unique=True, nullable=False)
    subject_type: Mapped[str] = mapped_column(String(16), nullable=False)
    subject_id: Mapped[int] = mapped_column(Integer, nullable=False)
    predicate: Mapped[str] = mapped_column(String(64), nullable=False)
    object_type: Mapped[str | None] = mapped_column(String(16))
    object_id: Mapped[int | None] = mapped_column(Integer)
    # Nodo externo sin página propia ({"@type": "MusicGroup", "name": "Ciclonautas"})
    # o, en `sameAs`, la URL de la identidad.
    # none_as_null: sin él SQLAlchemy guarda None como el JSON `null`, que NO es NULL, y
    # la restricción «id o literal» rechazaría toda relación con objeto por id.
    object_literal: Mapped[dict | str | None] = mapped_column(JSONB(none_as_null=True))
    role_name: Mapped[str | None] = mapped_column(String(120))
    start_date: Mapped[str | None] = mapped_column(String(10))   # «1993», «1993-05» o fecha
    end_date: Mapped[str | None] = mapped_column(String(10))
    # [{"kind": "musicbrainz|wikidata|creditos_disco|prensa|…", "tier": "T1|T2|T3",
    #   "url": str, "evidencia": str}] — al menos una.
    fuentes: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pendiente")
    verified_by: Mapped[str | None] = mapped_column(String(64))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class EntityProposal(Base):
    """Una entidad sin página que sale de las relaciones verificadas, para decidir si se
    crea (plan de relaciones, 18-11-2026). No se crea nada sola: `propuesta` →
    `aprobada` (se le hará ficha) → `publicada`, o `descartada`."""

    __tablename__ = "entity_proposals"
    __table_args__ = (
        CheckConstraint("estado IN ('propuesta', 'aprobada', 'publicada', 'descartada')",
                        name="ck_entity_proposals_estado"),
        Index("ix_entity_proposals_estado", "estado"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # `qid:Q…` si tiene Q-ID; si no, `tipo:nombre normalizado` (una ciudad de un concierto).
    clave: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    tipo: Mapped[str] = mapped_column(String(40), nullable=False)
    nombre: Mapped[str] = mapped_column(String(300), nullable=False)
    qid: Mapped[str | None] = mapped_column(String(20))
    # [{"desde": "person:joaquin-sabina", "predicado": "alumniOf", "fuente": url}, …]
    relaciones: Mapped[list] = mapped_column(_JSON, default=list, nullable=False)
    # Fuentes del corpus que la nombran (con qué escribir su ficha sin inventar).
    material: Mapped[int | None] = mapped_column(Integer)
    demanda: Mapped[dict | None] = mapped_column(_JSON)
    estado: Mapped[str] = mapped_column(String(12), default="propuesta",
                                        server_default="propuesta", nullable=False)
    nota: Mapped[str | None] = mapped_column(Text)
    decidida_por: Mapped[str | None] = mapped_column(String(64))
    decidida_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


# --- Verificación multi-fuente (MCV) y erratas de fans ---------------------


class VerificationRecord(Base):
    """Traza persistente de una verificación del Motor de Consenso (MCV).

    Antes la única caché de verificación era un JSON efímero en /tmp y el veredicto
    no se guardaba. Aquí se persiste cada claim verificado (letra/autoría/catálogo)
    con su veredicto, la confianza del consenso y las fuentes que votaron, para:
    (1) no re-consultar fuentes externas en cada barrido, (2) dar proveniencia
    auditable a toda auto-corrección, (3) permitir revertir.

    `claim_kind` ∈ {lyric_line, song_authorship, song_album, song_year, album_year}.
    `verdict` ∈ {confirmed, corrected, conflict, not_found}. `sources` es una lista
    de dicts {name, tier, url, quote} — las fuentes que respaldan/contradicen.
    """

    __tablename__ = "verification_records"
    __table_args__ = (
        UniqueConstraint("claim_kind", "claim_key", name="uq_verification_claim"),
        Index("ix_verification_kind", "claim_kind"),
        Index("ix_verification_verdict", "verdict"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    claim_kind: Mapped[str] = mapped_column(String(24), nullable=False)
    # Clave estable del claim (p.ej. "song:123:line:14" o "song:123:authorship").
    claim_key: Mapped[str] = mapped_column(String(256), nullable=False)
    song_id: Mapped[int | None] = mapped_column(
        ForeignKey("songs.id", ondelete="CASCADE"), nullable=True, index=True
    )
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)
    verdict: Mapped[str] = mapped_column(String(16), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    sources: Mapped[list | None] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # True si el veredicto se APLICÓ (auto-corrección); False si solo se registró
    # o quedó pendiente de humano. `auto_applied` permite el feed de auditoría.
    auto_applied: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reverted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Momento en que la corrección se aplicó DE VERDAD (o cambió de valor). Distinto
    # de `checked_at`, que se re-sella en cada barrido nocturno aunque no cambie nada:
    # sin esta columna el digest diario repetía eternamente las mismas correcciones
    # como si fueran de las últimas 24h.
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    song: Mapped[Song | None] = relationship()


class ErrataReport(Base):
    """Errata reportada por un fan de confianza (o encolada por el barrido).

    Filosofía: una errata NO va directa al humano. Al llegar dispara el MCV sobre
    ese claim; si el consenso confirma la corrección se auto-resuelve y solo queda
    en el feed de auditoría. Solo el residuo ambiguo (fuentes en conflicto, sin
    cobertura, alto riesgo) queda `needs_human` en la cola admin.

    `target_type` ∈ {song_lyrics, authorship, catalog, interpretation}.
    `status`: pending → (auto_resolved | needs_human) → (applied | rejected).
    """

    __tablename__ = "errata_reports"
    __table_args__ = (
        Index("ix_errata_status", "status"),
        Index("ix_errata_target", "target_type", "target_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    target_type: Mapped[str] = mapped_column(String(24), nullable=False)
    target_id: Mapped[int | None] = mapped_column(Integer)  # song_id / post_id según target
    field: Mapped[str | None] = mapped_column(String(120))
    reported_wrong: Mapped[str | None] = mapped_column(Text)
    suggested_right: Mapped[str | None] = mapped_column(Text)
    reporter: Mapped[str | None] = mapped_column(String(120))
    # A quién contestar (formulario público, 08-12-2026). Se guardan hasta que la
    # persona pida borrarlos, como el email de la newsletter (David, 08-12-2026).
    contact_email: Mapped[str | None] = mapped_column(String(254))
    contact_name: Mapped[str | None] = mapped_column(String(120))
    note: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default="pending"
    )
    # Enlace al veredicto del MCV que la resolvió (si lo hubo).
    verification_id: Mapped[int | None] = mapped_column(
        ForeignKey("verification_records.id", ondelete="SET NULL"), nullable=True
    )
    resolution_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Última vez que esta errata salió en el digest al admin. Evita repetir cada
    # mañana lo mismo: se re-avisa solo pasado `DIGEST_REMINDER_DAYS`.
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class NotificationDigest(Base):
    """Huella del último digest enviado al admin, por tipo.

    El digest diario sonaba aunque no hubiera nada nuevo que hacer. Guardamos la
    FIRMA de lo pendiente (qué erratas, qué posts, qué auto-correcciones) y solo
    se envía si la firma cambió: si no ha pasado nada desde ayer, no hay correo.
    """

    __tablename__ = "notification_digests"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    signature: Mapped[str] = mapped_column(String(64), nullable=False)
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


# --- Cola de ingesta de YouTube (Juancares + entrevistas de Robe) ----------


class YouTubeIngestQueue(Base):
    """Vídeos de YouTube pendientes de transcribir e ingerir al corpus.

    Arquitectura "1 click → autónomo" (ver project_robelyrics_youtube_juancares):
    el cron del server DETECTA uploads nuevos de @juancaraes y siembra las
    entrevistas de Robe de data/robe_interviews.yaml (no se puede descargar desde
    la IP del datacenter: antibot de YouTube). Manda al admin un email con un CTA
    firmado; al hacer click, el batch pasa a `approved`. Un daemon launchd en la
    Mac (IP residencial) hace polling de los `approved`, descarga/transcribe con
    yt-dlp+Whisper y empuja la transcripción a prod por HTTP, marcando `done`.

    `status`: detected → approved → processing → done (o failed).

    `target` agrupa el destino (UX del email + colección Qdrant):
      - `corpus`     → fan-content de Juancares → interpretations_v1 (embed_interpretations).
      - `robe_voice` → entrevistas/contexto → robe_voice_v1 (embed_robe_voice).

    `kind`/`author` viajan EXPLÍCITOS por fila (no se derivan del target) para no
    mislabelar a terceros como Robe: `author_is_robe = kind != 'about_robe'` en
    embed_robe_voice. Mapeo: youtube_transcript (Juancares) · robe_interview (habla
    Robe) · about_robe (homenaje/análisis de terceros, jamás citado como Robe).
    """

    __tablename__ = "youtube_ingest_queue"
    __table_args__ = (
        CheckConstraint(
            "status IN ('detected', 'approved', 'processing', 'done', 'failed', 'retired', "
            "'abandoned')",
            name="ck_youtube_ingest_status",
        ),
        CheckConstraint(
            "target IN ('corpus', 'robe_voice')",
            name="ck_youtube_ingest_target",
        ),
        CheckConstraint(
            "kind IN ('youtube_transcript', 'robe_interview', 'about_robe', "
            "'entorno_interview', 'media_report')",
            name="ck_youtube_ingest_kind",
        ),
        UniqueConstraint("video_id", "target", name="uq_youtube_ingest_video_target"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    url: Mapped[str] = mapped_column(String(500), nullable=False)
    title: Mapped[str | None] = mapped_column(String(500))
    # Canal/fuente de origen ("juancaraes", o el handle de la entrevista).
    channel: Mapped[str | None] = mapped_column(String(120))
    target: Mapped[str] = mapped_column(
        String(16), nullable=False, default="corpus"
    )
    # kind final del InterpretationSource (decide author_is_robe en robe_voice_v1).
    kind: Mapped[str] = mapped_column(
        String(24), nullable=False, default="youtube_transcript"
    )
    # Autor/fuente del material (canal, entrevistador). Para youtube_transcript
    # de Juancares = "Juancares". NO se usa para flag de voz (eso es por kind).
    author: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="detected", index=True
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(),
        nullable=False,
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Por qué se encoló (`corpus_trust`, migración corpus2026_01). NULL en lo
    # anterior, que entraba por canal vigilado o por el inventario de entrevistas.
    channel_id: Mapped[str | None] = mapped_column(String(64))
    nivel: Mapped[str | None] = mapped_column(String(16))          # A | B | C
    voces: Mapped[list[str] | None] = mapped_column(ARRAY(String(120)))
    motivos: Mapped[list | None] = mapped_column(JSONB)
    descubierto_por: Mapped[str | None] = mapped_column(String(16))  # canal | busqueda | inventario
    duration_s: Mapped[float | None] = mapped_column(Float)
    # Cómo se transcribió (corpus2026_02): `subtitulos` (gratis) o `whisper`. De
    # aquí, con `duration_s`, sale el gasto del mes (`corpus_ritmo`).
    via: Mapped[str | None] = mapped_column(String(16))


class UrlIngestJob(Base):
    """Alta manual de una noticia desde una URL, ejecutada en SEGUNDO PLANO.

    El motor tarda de 2 a 4 minutos (planifica, investiga, escribe sección a
    sección verificando cada una y, si el gate de rigor la rechaza, reintenta con
    investigación reforzada). Cloudflare corta cualquier petición a los 100 s: por
    HTTP síncrono el admin recibía un `524` y NUNCA llegaba a ver el resultado —
    ni la propuesta creada ni las razones del rechazo—, aunque el servidor hubiera
    terminado bien. Medido en prod: 264,8 s de punta a punta.

    Ahora la petición solo encola. El trabajo lo ejecuta el servidor, así que
    sobrevive a cerrar la pestaña, y el estado vive en BD (no en memoria) porque
    uvicorn corre con varios workers y el polling puede caer en otro distinto.

    `status`: running → done | rejected | failed
      - `done`     → `proposal_id` apunta a la propuesta creada.
      - `rejected` → el editor jefe la tumbó; `score` y `reasons` explican por qué.
      - `failed`   → se rompió algo; `error` lo cuenta.
    """

    __tablename__ = "url_ingest_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'done', 'rejected', 'failed')",
            name="ck_url_ingest_jobs_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # La petición, tal cual, para poder reintentarla sin volver a pegar el texto.
    url: Mapped[str] = mapped_column(String(1000), nullable=False, index=True)
    topic: Mapped[str | None] = mapped_column(String(240))
    body_text: Mapped[str | None] = mapped_column(Text)
    rewrite: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    force: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="running", index=True
    )
    proposal_id: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str | None] = mapped_column(String(240))
    rewritten: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    warning: Mapped[str | None] = mapped_column(Text)
    # Veredicto del gate cuando rechaza (para pintarlo en el panel).
    score: Mapped[int | None] = mapped_column(Integer)
    reasons: Mapped[list | None] = mapped_column(JSONB)
    boosted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# --- Circuito de aprobación SEO (oportunidades de GSC) ----------------------


class SeoOpportunity(Base):
    """Una URL publicada que, según GSC, podría rendir más — y qué falta EXACTAMENTE.

    Aprobación en DOS FASES (decisión de David, sep-2026), porque el correo de los
    lunes era solo un informe con un CTA de texto («ejecuta gsc_optimize --apply»)
    y nada se llegaba a aplicar nunca:

        detected → approved → drafted → applied
                       ↘ discarded        ↘ discarded
                       ↘ noop (no había material que añadir)

    El primer clic del correo APRUEBA el diagnóstico y el motor prepara un borrador
    SIN PUBLICAR; el segundo correo enseña el antes/después y solo entonces se aplica.

    `action` sale de medir la cobertura REAL de la página, no de la posición:

      - `meta`  → el cuerpo ya responde a la consulta pero el title/description no la
                  prometen. Se reescribe SOLO la metadata (`propose_meta`).
      - `body`  → la página no cubre la consulta. Se amplía con `augment_entity`
                  (contrato de no-pérdida + gate anti-paja), nunca regenerando de cero.

    Lo que está cubierto en cuerpo Y en metadata NO entra en la cola: ahí no falta
    contenido, falta posición, y fabricar una acción sería inventarse trabajo. Medido
    el 21-09-2026 sobre 12 semanas: 266 consultas y 12.176 impresiones en ese caso.

    Los campos `before_*` se sellan al preparar el borrador (no al detectar): son el
    antes que se enseña en el correo y el que permite deshacer si algo sale torcido.
    """

    __tablename__ = "seo_opportunities"
    __table_args__ = (
        CheckConstraint(
            "status IN ('detected', 'approved', 'drafted', 'applied', "
            "'discarded', 'noop', 'failed')",
            name="ck_seo_opportunities_status",
        ),
        CheckConstraint("action IN ('meta', 'body', 'merge')",
                        name="ck_seo_opportunities_action"),
        Index(
            "uq_seo_opportunities_abierta",
            "path",
            "action",
            unique=True,
            postgresql_where=text(
                "status IN ('detected', 'approved', 'drafted', 'failed')"
            ),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    path: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="detected", index=True
    )

    # `entity_type='post'` + `entity_id=<post.id>` cuando lo que se amplía es un
    # post del blog (solo en `merge`); en el resto es la entidad de la ficha.
    entity_type: Mapped[str] = mapped_column(String(24), nullable=False)
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False)
    seo_content_id: Mapped[int | None] = mapped_column(Integer)
    # `merge`: la propuesta del blog que se funde con esta página.
    proposal_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Las consultas que sostienen la oportunidad, con su dato GSC íntegro (query,
    # impressions, clicks, position, ctr). Es la evidencia: sin ella no hay fila.
    # JSON y no JSONB a propósito: los tests corren en SQLite y JSONB no viaja.
    queries: Mapped[list | None] = mapped_column(JSON)
    impressions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Ventana GSC de la que salió («2026-06-26..2026-09-18»), para poder fechar
    # cualquier cifra del correo contra el volcado que la generó.
    period: Mapped[str | None] = mapped_column(String(32))
    # Lo que la página NO cubre, en palabras, tal como se le pasa a augment_entity.
    gap_hint: Mapped[str | None] = mapped_column(Text)

    before_title: Mapped[str | None] = mapped_column(Text)
    before_description: Mapped[str | None] = mapped_column(Text)
    before_body: Mapped[str | None] = mapped_column(Text)
    draft_title: Mapped[str | None] = mapped_column(Text)
    draft_description: Mapped[str | None] = mapped_column(Text)
    draft_body: Mapped[str | None] = mapped_column(Text)
    # Por qué el motor hizo lo que hizo (headings añadidos, veredicto del rigor,
    # motivo del no-op). Viaja al correo del antes/después.
    draft_notes: Mapped[dict | None] = mapped_column(JSON)

    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(),
        nullable=False,
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    drafted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Cuándo se avisó por correo de cada fase, para no repetir el mismo aviso.
    notified_detected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notified_drafted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ContentRevision(Base):
    """Copia íntegra de una página JUSTO antes de que un borrador la pise.

    `seo_opportunities.before_body` no sirve de backup: se re-sella cada vez que la
    fila se prepara, así que tras dos preparaciones ya lleva dentro lo añadido y
    «revertir» no cambiaba nada (medido el 21-09-2026). Esto se escribe UNA vez, en
    el momento de aplicar, y no lo toca nada más.
    """

    __tablename__ = "content_revisions"

    id: Mapped[int] = mapped_column(primary_key=True)
    target_kind: Mapped[str] = mapped_column(String(16), nullable=False)  # seo_content|post
    target_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    body_md: Mapped[str] = mapped_column(Text, nullable=False)
    meta_title: Mapped[str | None] = mapped_column(Text)
    meta_description: Mapped[str | None] = mapped_column(Text)
    h1: Mapped[str | None] = mapped_column(Text)
    # Qué la pisó y cuándo se deshizo (si se deshizo).
    opportunity_id: Mapped[int | None] = mapped_column(Integer, index=True)
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    reverted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# --------------------------------------------------------------------------- #
# Monitor de cambios del sitio (`app/services/page_monitor.py`, 26-10-2026)
# --------------------------------------------------------------------------- #
class PageMonitorRun(Base):
    """Una pasada del monitor: cuántas URLs, cuántas cambiaron y cuántas fallaron.

    `global_event`: cambió más de la cuenta de golpe (un deploy de la plantilla, una
    caída). Va en UN correo resumen, no en uno por URL.
    """

    __tablename__ = "page_monitor_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    urls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    changed_urls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    errors: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    baseline: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    global_event: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PageSnapshot(Base):
    """La última foto de cada URL: lo que se compara en la pasada siguiente."""

    __tablename__ = "page_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    path: Mapped[str] = mapped_column(String(500), nullable=False, unique=True)
    status: Mapped[int] = mapped_column(Integer, nullable=False)
    final_url: Mapped[str] = mapped_column(Text, nullable=False)
    cadena: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    campos: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    in_sitemap: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PageChange(Base):
    """Un campo que cambió en una URL entre dos pasadas.

    `causa` sale de lo que el propio sistema hizo en ese intervalo (una fusión
    aplicada, un post publicado, una ficha regenerada). Sin causa es INESPERADO, y
    eso es lo que va primero en el correo y en el panel.
    """

    __tablename__ = "page_changes"
    __table_args__ = (Index("ix_page_changes_seen_detected", "seen_at", "detected_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("page_monitor_runs.id", ondelete="CASCADE"), nullable=False,
        index=True,
    )
    path: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    campo: Mapped[str] = mapped_column(String(32), nullable=False)
    severidad: Mapped[str] = mapped_column(String(16), nullable=False)
    antes: Mapped[str | None] = mapped_column(Text)
    despues: Mapped[str | None] = mapped_column(Text)
    detalle: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    causa: Mapped[str | None] = mapped_column(Text)
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# --------------------------------------------------------------------------- #
# Logs de acceso de Caddy (`app/services/accesos/`, 02-12-2026)
#
# Tamaño controlado por diseño (petición de David): el detalle por petición
# (`access_log`, con la IP) vive 30 días, que es lo que permite la política de
# privacidad, y lo que queda para siempre son los resúmenes diarios sin IP.
# --------------------------------------------------------------------------- #
class UserAgent(Base):
    """Diccionario de user-agents: cada uno se guarda una vez y se sabe cuándo
    apareció por primera vez (así se detecta un agente nuevo)."""

    __tablename__ = "user_agents"

    id: Mapped[int] = mapped_column(primary_key=True)
    ua_hash: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    ua: Mapped[str] = mapped_column(Text, nullable=False)
    agent_class: Mapped[str] = mapped_column(String(24), nullable=False)
    agent_name: Mapped[str] = mapped_column(String(64), nullable=False)
    operador: Mapped[str | None] = mapped_column(String(64))
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AccessLog(Base):
    """Una petición. 30 días y se borra (`resumenes.purgar`)."""

    __tablename__ = "access_log"
    __table_args__ = (
        Index("ix_access_log_class_ts", "agent_class", "ts"),
        Index("ix_access_log_path", "path"),
        Index("ix_access_log_ip", "ip"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"),
                                    primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    method: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    path: Mapped[str] = mapped_column(String(1000), nullable=False)
    query: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ua_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("user_agents.id", ondelete="SET NULL")
    )
    ip: Mapped[str | None] = mapped_column(String(64))
    country: Mapped[str | None] = mapped_column(String(2))
    via_cloudflare: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    referer: Mapped[str | None] = mapped_column(String(500))
    referer_host: Mapped[str | None] = mapped_column(String(255))
    ai_referral: Mapped[str | None] = mapped_column(String(32))
    resource_type: Mapped[str] = mapped_column(String(16), nullable=False)
    page_type: Mapped[str | None] = mapped_column(String(16))
    agent_class: Mapped[str] = mapped_column(String(24), nullable=False)
    agent_name: Mapped[str] = mapped_column(String(64), nullable=False)
    verification: Mapped[str | None] = mapped_column(String(16))
    signature_agent: Mapped[str | None] = mapped_column(String(255))
    next_cache: Mapped[str | None] = mapped_column(String(8))
    cf_ray: Mapped[str | None] = mapped_column(String(32))
    line_hash: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)


class AccessDaily(Base):
    """Resumen diario para siempre, sin IP: lo que pintan las tendencias."""

    __tablename__ = "access_daily"
    __table_args__ = (
        UniqueConstraint("day", "agent_class", "agent_name", "verification", "resource_type",
                         "status_class", "country", "ai_referral", name="uq_access_daily"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    agent_class: Mapped[str] = mapped_column(String(24), nullable=False)
    agent_name: Mapped[str] = mapped_column(String(64), nullable=False)
    verification: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    resource_type: Mapped[str] = mapped_column(String(16), nullable=False)
    status_class: Mapped[str] = mapped_column(String(3), nullable=False)
    country: Mapped[str] = mapped_column(String(2), nullable=False, default="")
    ai_referral: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    hits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    bytes: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"),
                                       nullable=False, default=0)
    ips: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    paths: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_ms_sum: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"),
                                                 nullable=False, default=0)


class AccessPageDaily(Base):
    """Por página y día, solo lo que sirve para posicionar: páginas HTML, robots.txt,
    sitemaps y llms.txt, pedidos por buscadores, IA, agentes y personas."""

    __tablename__ = "access_page_daily"
    __table_args__ = (
        UniqueConstraint("day", "path", "agent_class", "agent_name", name="uq_access_page_daily"),
        Index("ix_access_page_daily_path", "path"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    path: Mapped[str] = mapped_column(String(1000), nullable=False)
    page_type: Mapped[str | None] = mapped_column(String(16))
    agent_class: Mapped[str] = mapped_column(String(24), nullable=False)
    agent_name: Mapped[str] = mapped_column(String(64), nullable=False)
    hits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    hits_2xx: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    hits_3xx: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    hits_4xx: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    hits_5xx: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    verificados: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BotIpRange(Base):
    """Rangos de IP que publica cada operador (`data/agentes.yaml` → `fuentes_ip`)."""

    __tablename__ = "bot_ip_ranges"
    __table_args__ = (Index("ix_bot_ip_ranges_fuente", "fuente"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    fuente: Mapped[str] = mapped_column(String(32), nullable=False)
    cidr: Mapped[str] = mapped_column(String(64), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class GscPageDaily(Base):
    """Search Console por página y día, para cruzarlo con el rastreo (02-12-2026).

    `day` es el día de GSC (hora del Pacífico), no el UTC de los logs. Lo baja la Mac,
    que es donde vive el token (`scripts/accesos/gsc_diario.py`)."""

    __tablename__ = "gsc_page_daily"
    __table_args__ = (UniqueConstraint("day", "path", name="uq_gsc_page_daily"),
                      Index("ix_gsc_page_daily_path", "path"))

    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    path: Mapped[str] = mapped_column(String(1000), nullable=False)
    clicks: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    impressions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    position: Mapped[float] = mapped_column(Float, nullable=False, default=0)


class Ga4PageDaily(Base):
    """GA4 por página de entrada, día y fuente (02-12-2026). Lo baja la Mac, donde vive el
    token (`scripts/accesos/ga4_diario.py`). `asistente` se calcula al cargar con
    `recursos.referencia_ia`, el mismo criterio que los logs. GA4 solo ve a quien acepta
    las cookies."""

    __tablename__ = "ga4_page_daily"
    __table_args__ = (UniqueConstraint("day", "path", "source", "medium",
                                       name="uq_ga4_page_daily"),
                      Index("ix_ga4_page_daily_path", "path"))

    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    path: Mapped[str] = mapped_column(String(1000), nullable=False)
    source: Mapped[str] = mapped_column(String(255), nullable=False)
    medium: Mapped[str] = mapped_column(String(64), nullable=False)
    asistente: Mapped[str | None] = mapped_column(String(32))
    sessions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    engaged_sessions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class CrawlPage(Base):
    """Último rastreo propio de cada URL (`app/services/accesos/rastreo.py`, 02-12-2026).
    Se sustituye entera en cada pasada."""

    __tablename__ = "crawl_pages"

    id: Mapped[int] = mapped_column(primary_key=True)
    path: Mapped[str] = mapped_column(String(1000), nullable=False, unique=True)
    depth: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    redirect_to: Mapped[str | None] = mapped_column(String(1000))
    noindex: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    in_sitemap: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    inlinks: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    inlinks_main: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ejemplo_origen: Mapped[str | None] = mapped_column(String(1000))
    crawled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LogIngestRun(Base):
    """Una pasada de ingesta: cuánto se leyó, cuánto entró y por qué se descartó el resto."""

    __tablename__ = "log_ingest_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fuente: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    leidas: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    insertadas: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    repetidas: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    antiguas: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    invalidas: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


# --------------------------------------------------------------------------- #
# Política de nombre (REGLA DURA): la forma "Robe Iniesta" NUNCA debe persistir
# en contenido (a él no le gustaba). Listeners a nivel ORM → cualquier escritura
# (scripts, cron, API, manual) sobre estas tablas la convierte en "Robe". No
# toca "Roberto Iniesta" ni los slugs (ver text_sanitizer.enforce_name_policy).
# --------------------------------------------------------------------------- #
from sqlalchemy import event as _event  # noqa: E402
from app.services.text_sanitizer import enforce_name_policy as _fix_name  # noqa: E402
from app.services.text_sanitizer import quitar_rayas as _sin_rayas  # noqa: E402


def _make_name_policy_listener(fields: tuple[str, ...], *, rayas: tuple[str, ...] = (),
                               rayas_titulo: tuple[str, ...] = ()):
    """Política de nombre en `fields`. Además, sin raya larga (David, 12-11-2026)
    en `rayas` (texto) y `rayas_titulo` (títulos de vídeo: « - »)."""
    def _limpia(f: str, s: str) -> str:
        s = _fix_name(s) if f in fields else s
        if f in rayas or f in rayas_titulo:
            s = _sin_rayas(s, titulo=f in rayas_titulo)
        return s

    def _listener(mapper, connection, target):  # noqa: ANN001
        import json as _json
        for f in dict.fromkeys(fields + rayas + rayas_titulo):
            v = getattr(target, f, None)
            if isinstance(v, str) and v:
                clean = _limpia(f, v)
                if clean != v:
                    setattr(target, f, clean)
            elif isinstance(v, (dict, list)) and v:
                # Campos JSONB (p.ej. schema_jsonld): era el hueco por donde se
                # colaba "Robe Iniesta". Se sanea el JSON serializado.
                raw = _json.dumps(v, ensure_ascii=False)
                clean = _limpia(f, raw)
                if clean != raw:
                    setattr(target, f, _json.loads(clean))
    return _listener


# Cubre el contenido generado (incl. schema_jsonld) Y los campos de nombre de las
# entidades (Person/Artist/Album/Band), que antes quedaban fuera. Ojo: para
# persons.full_name lo correcto es "Roberto Iniesta"; la política solo actúa si
# aparece literalmente "Robe Iniesta" (previene la violación, no toca "Roberto").
# Los nombres (full_name, stage_name, títulos de disco, grupos) solo pasan por la
# política de nombre: la raya se quita del TEXTO que se publica.
_SEO = ("body_md", "meta_title", "meta_description", "h1", "schema_jsonld", "entities")
_POST = ("body_md", "title", "excerpt", "meta_title", "meta_description")
for _model, _fields, _rayas, _rayas_titulo in (
    (SeoContent, _SEO, _SEO, ()),
    (Post, _POST, _POST, ()),
    (InstagramQueueItem, ("caption",), ("caption",), ()),
    (Person, ("full_name", "stage_name", "bio_short", "bio_long"), ("bio_short", "bio_long"), ()),
    (Artist, ("name",), (), ()),
    (Album, ("title",), (), ()),
    (Band, ("name",), (), ()),
    (RelatedVideo, (), (), ("title",)),
    (Song, (), (), ("youtube_title",)),
):
    _lst = _make_name_policy_listener(_fields, rayas=_rayas, rayas_titulo=_rayas_titulo)
    _event.listen(_model, "before_insert", _lst)
    _event.listen(_model, "before_update", _lst)


# El título de un post (su H1 y sus tarjetas) con mayúsculas españolas y «»
# (12-11-2026): los posts se crean desde ocho sitios y salían en Title Case de
# molde. Solo cuando el título es nuevo o cambia: lo publicado no se reescribe solo.
def _titulo_post_listener(mapper, connection, target):  # noqa: ANN001
    from sqlalchemy import inspect as _inspect

    from app.services.seo_style import titulo_post_a_la_espanola

    estado = _inspect(target)
    if estado.persistent and not estado.attrs.title.history.has_changes():
        return
    if target.title and target.body_md:
        target.title = titulo_post_a_la_espanola(target.title, target.body_md)


_event.listen(Post, "before_insert", _titulo_post_listener)
_event.listen(Post, "before_update", _titulo_post_listener)
