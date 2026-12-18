"""Genera propuestas editoriales en el banco `content_proposals`.

Dos fuentes:
  1. ACTUALIDAD: aniversarios de discos próximos + efemérides de Robe.
  2. SEO-DRIVEN: keyword research long-tail anclado al corpus
     (`app.services.keyword_research`) → ideas de artículo transversales con
     keyword objetivo, volumen, flag long-tail y señal (corpus/dataforseo/gsc).

El research deduplica contra las KW ya publicadas y las ya propuestas (memoria
semanal), así que el banco deja de repetir los mismos temas cada lunes.

Uso:
    python -m scripts.blog.generate_proposals
    python -m scripts.blog.generate_proposals --dry-run
    python -m scripts.blog.generate_proposals --no-research   (solo efemérides)
"""
from __future__ import annotations

import argparse
import logging
import re
import unicodedata
from datetime import date

from openai import OpenAI
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.config import get_settings
from app.db.models import Album, Artist, ContentProposal, SeoContent, Song
from app.db.session import SessionLocal
from app.services import keyword_research
from app.services.content_dedup import (
    content_key_for,
    is_duplicate,
    published_title_corpus,
    title_collision,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
from app.services import robe_facts

logger = logging.getLogger(__name__)

ROBE_BIRTH = (robe_facts.BIRTH_DATE.month, robe_facts.BIRTH_DATE.day)
ROBE_DEATH = (robe_facts.DEATH_DATE.month, robe_facts.DEATH_DATE.day)


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s)
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").lower()
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _slug_int(text: str) -> int:
    """Hash determinista y estable de un texto → int para la UNIQUE de
    (kind, source_type, source_id). Evita duplicar la misma idea."""
    h = 0
    for ch in _norm(text):
        h = (h * 31 + ord(ch)) % 2_000_000_000
    return h or 1


def _days_until(today: date, month: int, day: int) -> int:
    this_year = date(today.year, month, day)
    target = this_year if this_year >= today else date(today.year + 1, month, day)
    return (target - today).days


def _pick_spotlight_song(db, today: date, excluir: frozenset[int] = frozenset()):
    """Elige 1 canción para "canción de la semana" con la misma rotación
    determinista que publish_song_spotlight, pero saltando las que ya tienen
    propuesta viva o post reciente (dedup por content_key, 365 días).
    Devuelve (song, content_key) o None."""
    rows = (
        db.query(Song)
        .join(
            SeoContent,
            (SeoContent.entity_type == "song") & (SeoContent.entity_id == Song.id),
        )
        .filter(SeoContent.published.is_(True))
        .order_by(Song.id)
        .all()
    )
    # Solo versiones originales (ver `app/services/versiones.py`).
    from app.services.versiones import es_original
    rows = [s for s in rows if es_original(s, s.album)]
    if not rows:
        return None
    week = today.isocalendar().week
    idx = ((today.year * 53 + week) * 31) % len(rows)
    medidas = 0
    for offset in range(len(rows)):
        cand = rows[(idx + offset) % len(rows)]
        if cand.id in excluir:
            continue
        ck = content_key_for("spotlight", song_id=cand.id)
        if is_duplicate(db, ck):
            continue
        # Sin material sobre la música no hay análisis que pase el juez, y el listón no se
        # toca (David, 01-12-2026): se mide antes de proponer, como un «Cómo se hizo».
        # Medir cuesta (Google + LLM), así que se prueban pocas por semana; si ninguna
        # tiene material, esa semana no hay canción de la semana.
        # Antes, lo que no cuesta nada: sin el sonido medido y tres datos de la grabación,
        # no se propone (método 3, 18-12-2026).
        from app.services.song_facts import datos_de_cancion, elegible_para_analisis
        try:
            datos = datos_de_cancion(db, cand)
        except Exception as exc:  # noqa: BLE001 — sin datos, no es elegible
            print(f"  spotlight «{cand.title}»: datos de la grabación fallaron: {exc}")
            datos = []
        if not elegible_para_analisis(datos):
            continue
        if medidas >= SPOTLIGHT_MEDIDAS_MAX:
            break
        medidas += 1
        from app.services.draft_generator import MIN_MATERIAL_MUSICAL, material_musical

        n, detalle = material_musical(db, cand)
        if n >= MIN_MATERIAL_MUSICAL:
            return cand, ck
        print(f"  spotlight «{cand.title}» descartada: {n} dato(s) musical(es) afirmable(s) "
              f"(mínimo {MIN_MATERIAL_MUSICAL}) · {detalle}")
    return None


SPOTLIGHT_MEDIDAS_MAX = 4
# Dos por semana desde el 11-12-2026: el banco se quedaba vacío y el calendario con
# huecos. Solo se programa lo que pasa el juez, así que proponer de más no publica de más.
SPOTLIGHTS_POR_SEMANA = 2
# En pausa del 01-12 al 11-12-2026: «So payaso», con 3 datos musicales corroborados,
# sacó 38. Volvieron con material propio (grabación de MusicBrainz y Wikipedia, la
# estructura de la letra sincronizada, la biografía autorizada): medido en seco, 78 y
# 58. La pausa vive en `publishing.EN_PAUSA` (una sola lista para proponer y programar).
from app.services.publishing import en_pausa  # noqa: E402

SPOTLIGHTS_EN_PAUSA = en_pausa("spotlight")


def _insert(db, rows: list[dict]) -> int:
    if not rows:
        return 0
    # El multi-row INSERT exige que TODAS las filas tengan el mismo conjunto de
    # columnas (unas traen recommended_date, otras no). Normaliza rellenando con
    # None las claves que falten en cada fila.
    all_keys: set[str] = set().union(*(r.keys() for r in rows))
    rows = [{k: r.get(k) for k in all_keys} for r in rows]
    stmt = (
        pg_insert(ContentProposal)
        .values(rows)
        .on_conflict_do_nothing(constraint="uq_content_proposals_kind_source")
        .returning(ContentProposal.id)
    )
    return len(db.execute(stmt).fetchall())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--no-research", action="store_true",
        help="salta DataForSEO + LLM, solo genera efemérides",
    )
    parser.add_argument("--anniversary-window", type=int, default=90)
    parser.add_argument("--sin-temas", action="store_true",
                        help="no descubre ni mide temas nuevos (ideas_temas)")
    args = parser.parse_args()

    today = date.today()
    settings = get_settings()
    client = OpenAI(api_key=settings.openai_api_key) if settings.openai_api_key else None

    with SessionLocal() as db:
        actualidad: list[dict] = []
        seo_rows: list[dict] = []

        # --- Aniversarios de discos próximos ---
        for album, artist in (
            db.query(Album, Artist).join(Artist, Album.artist_id == Artist.id)
            .filter(Album.release_date.isnot(None)).all()
        ):
            rd = album.release_date
            if _days_until(today, rd.month, rd.day) > args.anniversary_window:
                continue
            anniv = date(
                today.year if date(today.year, rd.month, rd.day) >= today
                else today.year + 1, rd.month, rd.day,
            )
            years = anniv.year - rd.year
            actualidad.append({
                "kind": "album-anniversary",
                "source_type": "album",
                "source_id": album.id,
                "title": f"{years}º aniversario de {album.title}",
                "angle": (
                    f"El {anniv.isoformat()} se cumplen {years} años del "
                    f"lanzamiento de {album.title} ({artist.name}, {rd.year})."
                ),
                "content_key": content_key_for(
                    "album-anniversary", entity_slug=album.slug, year=anniv.year
                ),
                "recommended_date": anniv,
            })

        # --- Efemérides de Robe ---
        for label, (m, d), src in (
            ("cumpleaños", ROBE_BIRTH, "robe-birth"),
            ("aniversario de la muerte", ROBE_DEATH, "robe-death"),
        ):
            if _days_until(today, m, d) <= args.anniversary_window:
                ev = date(today.year, m, d)
                ev_year = today.year if ev >= today else today.year + 1
                ev = date(ev_year, m, d)  # fecha del PRÓXIMO aniversario
                actualidad.append({
                    "kind": "anniversary",
                    "source_type": src,
                    "source_id": 0,
                    "title": f"Robe Iniesta · {label}",
                    "angle": (
                        f"Se acerca el {label} de Robe Iniesta ({d:02d}/{m:02d}). "
                        "Homenaje editorial actualizado."
                    ),
                    "content_key": content_key_for(
                        "anniversary", entity_slug=src, year=ev_year
                    ),
                    "recommended_date": ev,
                })

        # --- Spotlight: análisis de canción (SPOTLIGHTS_POR_SEMANA, rotación) ---
        elegidas: list = []
        if SPOTLIGHTS_EN_PAUSA:
            print("  spotlight: en pausa (publishing.EN_PAUSA)")
        else:
            for _ in range(SPOTLIGHTS_POR_SEMANA):
                spot = _pick_spotlight_song(db, today,
                                            frozenset(s.id for s, _ck in elegidas))
                if not spot:
                    break
                elegidas.append(spot)
        for song, spot_ck in elegidas:
            actualidad.append({
                "kind": "spotlight",
                "source_type": "song",
                "source_id": song.id,
                "title": f"Canción de la semana: {song.title}",
                "angle": (
                    f"Análisis editorial de «{song.title}»: qué cuenta la letra, "
                    "cómo suena y por qué se queda contigo."
                ),
                "content_key": spot_ck,
            })

        # --- Ideas del CATÁLOGO: 1-2 por semana con material comprobado (plan del blog,
        #     18-11-2026). Disco, canción, persona o lugar con ficha × ángulo de historia.
        try:
            from app.services.catalog_ideas import filas_para_el_banco
            catalogo = filas_para_el_banco(db)
            actualidad.extend(catalogo)
            logger.info("Catálogo: %d idea(s): %s", len(catalogo),
                        "; ".join(r["title"] for r in catalogo))
        except Exception:  # noqa: BLE001 — sin catálogo, el banco sigue con lo demás
            db.rollback()   # un error de BD aquí no puede tumbar el resto del lunes
            logger.exception("ideas de catálogo fallaron")

        # --- TEMAS que el blog no cuenta (04-12-2026): descubiertos con DataForSEO y el
        #     corpus, sin suelo de volumen, y solo si su material da para un post.
        #     Se guardan solos (lo que no pasa, descartado con la fuente que falta).
        if not args.no_research and not args.sin_temas:
            try:
                from app.services import ideas_temas
                res = ideas_temas.proponer(db, dry_run=args.dry_run)
                for t in res["informe"]:
                    print(f"  tema: {t.titulo} · {t.descarte or f'{t.historias} historias'}"
                          + (f" · {t.falta}" if t.falta else ""))
                if not args.dry_run:
                    db.commit()
            except Exception:  # noqa: BLE001 — sin temas, el banco sigue con lo demás
                db.rollback()
                logger.exception("ideas de temas fallaron")

        # --- Propuestas SEO-driven (keyword research long-tail del corpus) ---
        if not args.no_research and client is not None:
            seo_rows = keyword_research.build_proposal_rows(
                client, db, slug_int=_slug_int
            )
        elif not args.no_research:
            logger.warning("OPENAI_API_KEY no configurada, salto research SEO")

        logger.info(
            "Candidatas: %d actualidad, %d SEO-driven", len(actualidad), len(seo_rows)
        )

        if args.dry_run:
            print("--- ACTUALIDAD ---")
            for r in actualidad:
                print(f"  [{r['kind']}] {r['title']}")
            print("--- SEO-DRIVEN (long-tail anclado al corpus) ---")
            for r in seo_rows:
                lt = "LT" if r.get("is_longtail") else "  "
                print(f"  [{lt}] {r['title']}  · KW: {r.get('target_keyword')} "
                      f"({r.get('search_volume')}/mes, {r.get('signal_source')})")
            return

        # Corpus de títulos ya publicados (blog + páginas SEO) para anti-canibalización.
        title_corpus = published_title_corpus(db)

        # Red anti-duplicados transversal: descarta lo que ya está vivo en el
        # banco o publicado recientemente con la misma huella de contenido, y —para
        # evergreen— lo que canibaliza el TÍTULO de una página ya publicada.
        def _fresh(rows: list[dict]) -> list[dict]:
            out = []
            for r in rows:
                if is_duplicate(db, r.get("content_key")):
                    logger.info("dedup: salto %s (%s)", r["title"], r.get("content_key"))
                    continue
                if r.get("kind") == "evergreen":
                    clash = title_collision(r.get("title") or "", title_corpus)
                    if clash:
                        logger.info("canibalización: salto «%s» (choca con «%s»)",
                                    r["title"], clash)
                        continue
                out.append(r)
            return out

        fresh_act = _fresh(actualidad)
        fresh_seo = _fresh(seo_rows)

        # --- Cuota de FOCO SEO (solo sobre lo NO-actualidad) -------------------
        # No-actualidad = piezas evergreen (SEO-driven) + spotlight. Objetivo:
        # ≥70% de esas piezas apuntan a una keyword validada. Las evergreen ya
        # llevan target_keyword real (build_proposal_rows filtra las que no); el
        # spotlight cuenta como no-SEO. Si el ratio baja del objetivo, avisamos
        # (semana pobre en KW): el research no puede fabricar demanda que no existe.
        n_spotlight = sum(1 for r in fresh_act if r.get("kind") == "spotlight")
        n_seo_valid = sum(1 for r in fresh_seo if r.get("target_keyword"))
        non_actualidad = n_seo_valid + n_spotlight
        if non_actualidad:
            ratio = n_seo_valid / non_actualidad
            msg = ("Foco SEO (no-actualidad): %d/%d = %.0f%% con keyword validada "
                   "(objetivo ≥70%%)")
            if ratio < 0.70:
                logger.warning(msg + " · SEMANA POBRE EN KW: revisa el research/panel",
                               n_seo_valid, non_actualidad, 100 * ratio)
            else:
                logger.info(msg, n_seo_valid, non_actualidad, 100 * ratio)

        n_act = _insert(db, fresh_act)
        n_seo = _insert(db, fresh_seo)
        db.commit()

        # ¿Post nuevo o ampliar algo que ya existe? Se calcula al entrar, para que
        # el correo de las 09:40 y el panel lo traigan ya puesto.
        if n_seo:
            from app.services import content_placement

            hechas = content_placement.analyze_pending(db, client=client)
            logger.info("Encaje calculado para %d propuestas (%d proponen ampliar)",
                        len(hechas), sum(1 for _, p in hechas if p.decision == "ampliar"))
        logger.info(
            "Propuestas NUEVAS: %d actualidad + %d SEO-driven = %d",
            n_act, n_seo, n_act + n_seo,
        )


if __name__ == "__main__":
    main()
