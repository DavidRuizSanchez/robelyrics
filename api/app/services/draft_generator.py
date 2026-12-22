"""Generación del borrador editorial de una propuesta.

Antes esta lógica vivía dentro de `scripts/blog/materialize_proposals.py` y solo
corría al publicar. Ahora se invoca **al aprobar** una propuesta: genera el
cuerpo (RAG), elige la foto, sanea y enlaza, y deja todo guardado en la propia
`ContentProposal` (body_md, excerpt, meta, hero, entities). Así "aprobadas"
contiene borradores ya revisables, y `materialize_proposals` solo copia el
borrador al `Post` y lo publica el día programado.

Idempotente por estado: si la propuesta ya tiene `body_md`, `generate_body`
no se vuelve a llamar (las noticias ya traen cuerpo del scraper); el
post-procesado (hero + saneado + enlazado) se aplica una vez al construir el
borrador.
"""
from __future__ import annotations

import logging
import os
from contextvars import ContextVar
from datetime import UTC, date, datetime

from sqlalchemy import select

from app.db.models import (
    Album,
    Artist,
    Band,
    Concept,
    ContentProposal,
    Person,
    Place,
    SeoContent,
    Song,
    Theme,
)
from app.services.content_generator import (
    generate_album_anniversary,
    generate_anniversary,
    generate_evergreen_topic,
    generate_seo_article,
    generate_song_spotlight,
)
from scripts.blog.context_builder import (
    album_context,
    artist_context,
    song_context,
    taxonomy_context,
)

logger = logging.getLogger(__name__)

ROBE = "Robe Iniesta"


# Redactor de discos por historias (`historias_disco`). Apagado hasta que David lo valide:
# `BLOG_DISCO_HISTORIAS=1` o, en las pruebas en seco, `POR_HISTORIAS.set(True)`.
POR_HISTORIAS: ContextVar[bool] = ContextVar(
    "POR_HISTORIAS", default=os.environ.get("BLOG_DISCO_HISTORIAS") == "1")


# Análisis de canción por historias (04-12-2026). Apagado hasta que David lo valide:
# `BLOG_CANCION_HISTORIAS=1` o, en las pruebas en seco, `CANCION_POR_HISTORIAS.set(True)`.
CANCION_POR_HISTORIAS: ContextVar[bool] = ContextVar(
    "CANCION_POR_HISTORIAS", default=os.environ.get("BLOG_CANCION_HISTORIAS") == "1")


def _cancion_por_historias(db, song, dossier, framing: str) -> dict | None:
    from openai import OpenAI

    from app.services import historias_disco
    from app.services.news_research import _news_meta

    album = db.get(Album, song.album_id) if song.album_id else None
    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
    historias = historias_disco.inventario_cancion_congelado(
        db, song, album, hechos_duros=dossier.hard_facts)
    TRAZA.clear()
    TRAZA.extend({"historia": h.to_dict()} for h in historias)
    encargo = ""
    correcciones = _CORRECCIONES.get()
    if correcciones:
        encargo = correcciones[:800]
    cuerpo = historias_disco.escribir_cancion(db, client, song, album, historias,
                                              hechos_duros=dossier.hard_facts, encargo=encargo)
    if not cuerpo:
        return None
    meta = _news_meta(dossier.subject, cuerpo)
    return {"title": (meta.get("title") or dossier.subject)[:240],
            "excerpt": meta.get("excerpt") or "", "body_md": cuerpo,
            "meta_title": meta.get("meta_title") or "",
            "meta_description": meta.get("meta_description") or "", "entities": []}


def _tema_por_historias(db, p: ContentProposal) -> dict | None:
    """Un post de TEMA (`ideas_temas`): el mismo inventario que midió la puerta, y sin
    historias bastantes no hay post (no se cae a ningún generador clásico)."""
    from openai import OpenAI

    from app.services import historias_disco, ideas_temas
    from app.services.news_research import _news_meta

    tema = ideas_temas.Tema.de_ficha(p.title, p.angle or "", p.tema or {})
    hechos = ideas_temas.hechos_de_tema(tema)
    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
    historias = historias_disco.inventario_tema_congelado(db, tema, hechos_duros=hechos)
    TRAZA.clear()
    TRAZA.extend({"historia": h.to_dict()} for h in historias)
    correcciones = _CORRECCIONES.get()
    cuerpo = historias_disco.escribir_pieza(
        db, client, historias_disco.pieza_de_tema(tema, hechos), historias,
        hechos_duros=hechos, encargo=(correcciones or "")[:800])
    if not cuerpo:
        return None
    meta = _news_meta(tema.titulo, cuerpo)
    return {"title": tema.titulo, "excerpt": meta.get("excerpt") or "", "body_md": cuerpo,
            "meta_title": meta.get("meta_title") or "",
            "meta_description": meta.get("meta_description") or "", "entities": []}


def _por_historias(db, album, dossier, framing: str) -> dict | None:
    from openai import OpenAI

    from app.services import historias_disco
    from app.services.news_research import _news_meta

    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
    historias = historias_disco.inventario_congelado(db, album, hechos_duros=dossier.hard_facts)
    TRAZA.clear()
    TRAZA.extend({"historia": h.to_dict()} for h in historias)
    encargo = framing.split(" Escribe como un fan")[0][:400]
    correcciones = _CORRECCIONES.get()
    if correcciones:
        # La nota del editor (o los motivos del juez) también le llegan a este redactor.
        encargo = f"{encargo} {correcciones[:800]}"
    cuerpo = historias_disco.escribir(db, client, album, historias,
                                      hechos_duros=dossier.hard_facts, encargo=encargo)
    if not cuerpo:
        return None
    meta = _news_meta(dossier.subject, cuerpo)
    return {"title": (meta.get("title") or dossier.subject)[:240],
            "excerpt": meta.get("excerpt") or "", "body_md": cuerpo,
            "meta_title": meta.get("meta_title") or "",
            "meta_description": meta.get("meta_description") or "", "entities": []}


def _deep_body(
    db, *, entity_type: str, entity, framing: str, coverage: str = "",
    extra_material: str = "", tier: str = "standard", serp_guidance: str = "",
    tipo_pieza: str | None = None,
) -> dict | None:
    """Genera un cuerpo con el MOTOR PROFUNDO (mismo que las páginas de entidad y
    las noticias): dossier RAG del corpus + outline adaptativo + sección a sección
    con anti-redundancia (`prior`) + verificación factual + pulido. Devuelve el
    dict editorial o None si no hay material para algo digno (lo decide el rigor
    aguas abajo). Sustituye al one-shot genérico que producía relleno.

    `extra_material`: material adicional REAL (p.ej. investigación web dirigida) que
    se suma al dossier del corpus. La verificación por sección sigue actuando: solo
    sobrevive lo que el material (corpus + extra) respalde (anti-invención)."""
    try:
        from openai import OpenAI

        from app.services import source_guard
        from app.services.deep_research import gather_entity_dossier
        from app.services.news_research import _news_meta
        from app.services.text_sanitizer import strip_ai_tells
        from scripts.seo.generate_deep import (
            _coverage_hint,
            _material_afirmable,
            _outline,
            _polish,
            _verify_section,
            _write_section,
        )

        dossier = gather_entity_dossier(db, entity_type, entity)
        if (entity_type == "album" and tipo_pieza in ("album-anniversary", "album-historia")
                and POR_HISTORIAS.get()):
            hecho = _por_historias(db, entity, dossier, framing)
            if hecho is not None:
                return hecho
            # Sin historias bastantes no hay post de disco: no se cae al motor de fichas,
            # que es justo lo que David rechazó (18-11-2026).
            return None
        if (entity_type == "song" and tipo_pieza == "song-analysis"
                and CANCION_POR_HISTORIAS.get()):
            # Igual que un disco: sin historias bastantes no hay análisis, y no se cae al
            # motor de fichas, que es el que escribía «la letra no aclara…».
            return _cancion_por_historias(db, entity, dossier, framing)
        material = dossier.material or ""
        if extra_material.strip():
            material = f"{material}\n\nINVESTIGACIÓN WEB (material real adicional):\n{extra_material}"
        subject = dossier.subject
        cov = coverage or _coverage_hint(entity_type)
        client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
        # Lo que el listón pide y los hechos duros no traen se BUSCA en el corpus por
        # consulta antes de escribir (la grabación, el sonido): pedirlo sin material
        # le enseña al redactor a esquivar o a inventar. Lo encontrado entra como
        # material; lo afirmable, también para el verificador.
        busqueda, busqueda_afirmable = (_buscar_lo_que_falta(db, client, tipo_pieza, dossier,
                                                             subject)
                                        if tipo_pieza else ("", {}))
        con_material = set(busqueda_afirmable)
        if busqueda:
            material = f"{material}\n\n{busqueda}"
        fichas = _fichas_propias(db, entity_type, entity) if tipo_pieza else ""
        letras = _letras_del_disco(db, entity_type, entity) if tipo_pieza else ""
        if letras:
            fichas = f"{fichas}\n\n----\n\n{letras}" if fichas else letras
        if fichas:
            material = f"{fichas}\n\n----\n\n{material}"
        # El encargo sale del MISMO listón que leen el foco y el juez, y solo pide lo
        # que los hechos duros o la búsqueda traen (`piece_checklist`).
        from app.services.piece_checklist import liston
        lst = liston(tipo_pieza, dossier.hard_facts, con_material) if tipo_pieza else None
        if lst and lst.encargo():
            framing = f"{framing} {lst.encargo()}"
        correcciones = _CORRECCIONES.get()
        if correcciones:
            framing = (f"{framing} El editor jefe rechazó la versión anterior por esto; "
                       "corrígelo SIN inventar (lo que no esté en los DATOS DUROS ni en el "
                       f"material, no lo menciones): {correcciones}")
        hard = f"{framing}\nDATOS DUROS (úsalos, son verídicos):\n{dossier.hard_facts}"
        if serp_guidance.strip():
            hard += f"\n\n{serp_guidance.strip()}"

        outline = _outline(client, subject, "", hard, material, cov, tier=tier)
        if not outline:
            return None
        headings = [s["heading"] for s in outline]
        TRAZA.clear()
        # Lo que se puede AFIRMAR: hechos duros + lo propio + lo ajeno corroborado, igual
        # que las fichas (`generate_deep`). El escritor sigue viendo todo el material
        # para saber de qué hablar. Con el material entero, el aniversario de
        # «Destrozares» salía apoyado en «Mondo Sonoro destacó…» (La voz es nuestra).
        if lst is not None:
            # Piezas con listón (aniversario de disco). Medido el 18-11-2026 sobre una
            # canción, una evergreen y una efeméride: aplicado a todo, empeoraba la canción
            # (34 → 18, «la letra no aclara…»), así que el resto sigue verificando como
            # antes, pero con los hechos duros DELANTE (sin ellos se comía la fecha).
            afirmable = _material_afirmable(client, dossier, [subject, *headings[:4]], db=db)
            if busqueda_afirmable:
                afirmable += "\n\n" + "\n\n".join(busqueda_afirmable.values())
            if fichas:
                afirmable = f"{afirmable}\n\n----\n\n{fichas}"
        else:
            afirmable = f"{dossier.hard_facts}\n\n{material}"
        if extra_material.strip() and lst is not None:
            afirmable += f"\n\nINVESTIGACIÓN WEB (material real adicional):\n{extra_material}"
        parts: list[str] = []
        prior = ""
        for s in outline:
            sec = _write_section(client, subject, s, headings, hard, material, "",
                                 prior=prior, coverage=cov, tier=tier)
            # Los hechos duros DELANTE: el verificador quita lo que no esté en su
            # material, y sin ellos se llevaba la fecha de publicación que el propio
            # encargo daba (aniversario de «Destrozares», 18-11-2026). Delante porque
            # corta a 90.000 caracteres y ese dossier pasaba de 95.000.
            antes = sec
            sec = _verify_section(client, sec, afirmable)
            TRAZA.append({"heading": s.get("heading"), "antes": antes, "despues": sec})
            if sec.strip():
                parts.append(sec.strip())
                prior = "\n\n".join(parts)
        body = "\n\n".join(parts)
        if len(body.strip()) < 300:
            return None
        body = _polish(client, subject, body) or body
        body = strip_ai_tells(body) or body
        # Las mismas limpiezas deterministas que las fichas: frases que nombran a un
        # medio o analista, eco del encargo («el material disponible no especifica») y
        # confesiones de no saber. `_polish` reescribe sin verificar: van después.
        _quitadas: list[str] = []
        if lst is not None:
            body, _quitadas = source_guard.limpiar(body, source_guard.nombres_de_fuentes(db))
        body, _confesiones = source_guard.quitar_confesiones(body)
        if _quitadas or _confesiones:
            logger.info("[draft] limpieza: %d frase(s) de fuentes/metatexto, %d confesión(es)",
                        len(_quitadas), len(_confesiones))
        if tipo_pieza == "song-analysis" and entity_type == "song":
            # Cuántas veces suena un verso y qué pista es: lo que el juez tumbaba por rigor
            # («cuatro veces seguidas», «abre el disco» siendo la pista 2, 18-12-2026). Se
            # quita la frase; `_polish` reescribe sin verificar, así que va después.
            from app.services import historias_disco
            pos = historias_disco.posicion_en_disco(
                db, entity, db.get(Album, entity.album_id) if entity.album_id else None)
            body, _fuera = historias_disco.limpiar_cancion(body, entity.lyrics_clean or "",
                                                           pos)
            if _fuera:
                logger.info("[draft] guardas de canción: fuera %s", " || ".join(_fuera)[:800])
        if len(body.strip()) < 300:
            return None
        meta = _news_meta(subject, body)
        return {
            "title": (meta.get("title") or subject)[:240],
            "excerpt": meta.get("excerpt") or "",
            "body_md": body,
            "meta_title": meta.get("meta_title") or "",
            "meta_description": meta.get("meta_description") or "",
            "entities": [],
        }
    except Exception as exc:  # noqa: BLE001 — degradar al generador clásico
        logger.warning("[draft] motor profundo falló (%s): %s", entity_type, exc)
        return None


# Cómo se escribe un post de un disco. Criterio de David (18-11-2026) tras leer «Se nos
# lleva el aire»: «parece una concatenación de canciones y versos, sin ningún toque fan ni
# explicación ni anécdota. Debe ser una mezcla entre exactitud técnica y comentarios sobre
# cosas curiosas del disco». El encargo anterior pedía un verso por canción comentada y el
# redactor tenía delante las diez letras: recorría el disco entero.
ESTILO_DISCO = (
    "Escribe como un fan que se lo sabe todo: mezcla la exactitud técnica (fecha, estudio, "
    "músicos, listas) con lo curioso, la anécdota y lo que no sabe todo el mundo, y explica "
    "por qué importa. Puedes comentar varias canciones, pero de forma dinámica: cada una "
    "aporta algo distinto al lector (una anécdota, un dato de grabación, lo que contó Robe, "
    "el sentido de un verso explicado), NUNCA un repaso uniforme canción-verso, "
    "canción-verso. No enumeres el tracklist en prosa (la ficha del disco ya lo tiene y la "
    "enlazamos). Cada sección cuenta algo distinto y no repite datos. "
    "Sin vivencias inventadas: no digas que estuviste ni que lo escuchaste."
)


# Motivos del editor jefe en la versión anterior; `_deep_body` los añade al encargo
# cuando `juzgar_borrador` pide una reescritura. ContextVar para no cambiar la firma de
# todos los generadores por kind.
_CORRECCIONES: ContextVar[str] = ContextVar("_CORRECCIONES", default="")
MAX_REESCRITURAS = 2
# Un análisis de canción se reescribe más y apunta más alto que el piso (18-12-2026). La
# varianza que manda es la del borrador: las 8 canciones de prueba pasaron alguna vez y
# ninguna las dos tandas; el bucle paraba con un 72 que en los tres juicios de después
# daba 68. El listón no se toca: se apunta por encima para que un juicio peor no lo tumbe.
MAX_REESCRITURAS_POR_TIPO = {"song-analysis": 4}
OBJETIVO_POR_TIPO = {"song-analysis": 78}
# La decisión de un análisis de canción es la de la medición (18-12-2026): tres juicios
# sobre el texto QUE SE GUARDA, sin volver a tensarlo, y cuenta el peor. El bucle puntúa
# el borrador en crudo y se guarda su versión tensada, que saca unos 20 puntos más
# (Entre interiores: 58 en el bucle, 82/82/82 al final): con la nota del bucle salían
# 6 y 3 de 8, no 7 y 7. Y una sola tirada guardaba «pasa 74» con «Milindris toca otro
# instrumento», que solo cazó un juicio de tres.
CONFIRMACIONES_POR_TIPO = {"song-analysis": 3}
# Veces que se quitan las frases que el fact-check no confirma y se vuelve a juzgar.
MAX_LIMPIEZAS_HECHOS = 2
# Una pieza con listón que tras verificar se queda en menos de esto no tiene material
# afirmable de sobra: reescribirla con los mismos datos da lo mismo (18-11-2026,
# «Bienvenidos al temporal»: 1.598 caracteres y dos reescrituras a ciegas). Se busca
# MÁS material una vez, con consultas amplias, y si sigue corta se retiene diciendo por
# qué. El aniversario de «Destrozares» que pasó tenía 4.054.
MIN_CUERPO_CON_LISTON = 2500
_BUSQUEDA_AMPLIA: ContextVar[bool] = ContextVar("_BUSQUEDA_AMPLIA", default=False)
# Consultas de la búsqueda amplia, para todo lo que el listón pide (también lo que los
# hechos duros ya cubren: el contexto de un dato también es material).
CONSULTAS_AMPLIAS = (
    "historia del disco {t}", "Robe habla de {t} en una entrevista",
    "grabación y conciertos de {t}", "canciones de {t} y su significado",
    "músicos y formación de {t}", "{t} en directo y gira",
)
CONSULTAS_AMPLIAS_CANCION = (
    "historia de la canción {t}", "Robe habla de {t}", "significado de la letra de {t}",
    "{t} en directo", "quién compuso y quién toca en {t}",
)
# Un análisis de canción es más corto que un post de disco: las retenidas del
# 01-12-2026 rondaban 2.250-3.500 caracteres y el juez les pedía unas 250 palabras de
# sustancia, no el largo de un disco.
MIN_CUERPO_POR_TIPO = {"song-analysis": 1800}

# Lo que el juez tumbaba en los análisis de canción cuando ya tenían material (medido el
# 11-12-2026 sobre 8 canciones, tres juicios cada una): la formación y la grabación
# repetidas en dos secciones, la estructura soltada como lista, lecturas que se
# escudaban en «no tiene un sentido preciso», comparaciones sin el rasgo que comparten y
# el orden de OTRAS pistas del disco (falso en «Viajando por el interior»). El listón no
# cambia: esto es cómo usar el material que ya hay.
ENCARGO_ANALISIS_CANCION = (
    " CÓMO USAR EL MATERIAL: (1) Cada dato UNA sola vez en todo el texto: quién toca, "
    "dónde y cuándo se grabó y quién produjo van juntos en un único párrafo, dentro de la "
    "sección sobre cómo está hecha la canción. (2) La estructura (estrofas, la que se "
    "repite, cuándo entra la voz, los tramos sin verso nuevo) no se enumera: úsala para "
    "la lectura, p. ej. qué estrofa vuelve y qué peso le da volver, o qué queda entre dos "
    "bloques. De un tramo sin verso no digas qué suena ni quién lo toca: no lo sabes. "
    "Cómo suena sale SOLO de «Cómo suena la grabación»: llévalo al verso donde ocurre (la "
    "subida cuando arranca tal verso, la introducción baja antes de que entre la voz, el "
    "final que se apaga) y di qué le hace eso a lo que cuenta la letra en ese punto, sin "
    "cifras de decibelios. La tonalidad y el tempo, si vienen, tal cual y en el párrafo "
    "de cómo está hecha la canción, junto a quién toca: nunca abren el texto ni una "
    "sección. Nunca un instrumento que el material no nombre. "
    "(3) Como mucho CUATRO versos entre comillas en todo el texto: los que más dicen. "
    "Lo demás de la letra, contado con tus palabras y sin calcarla. "
    "Comprométete con una lectura: di qué construyen los versos que citas. Interpretar "
    "está permitido si sale de los versos citados; NO escribas «no tiene un sentido "
    "preciso», «no hay un sentido único», «sugiere un límite o un paso» ni cautelas por el "
    "estilo. (4) No compares con otras canciones salvo que digas el rasgo concreto que "
    "comparten, con un verso de cada una. (5) No digas qué canción va antes o después en "
    "el disco salvo que lo traiga el material tal cual. (6) Sin repetir la misma idea en "
    "dos secciones: cada sección aporta algo nuevo. (7) El disco, el año y el lugar de la "
    "pista se dicen UNA vez; el cierre no los repite. (8) No escribas lo que la letra o el "
    "material no dicen («no permite afirmar», «no bastan para atribuir»): si algo no se "
    "sabe, no se menciona."
)
# Lo que es central para la web (un disco, la efeméride de Robe) y no se tira por una
# tirada del juez en la frontera: va a la lectura de David.
PIEZAS_CENTRALES = frozenset({"album-anniversary", "anniversary"})
UMBRAL_PARA_TU_LECTURA = 55

FICHA_MAX_CHARS = 2500
# Cada sección antes y después del verificador, para diagnosticar qué se quita (la
# prueba de fuego del aniversario de «Destrozares» lo necesitó). Se vacía en cada cuerpo.
TRAZA: list[dict] = []


def _fichas_propias(db, entity_type: str, entity) -> str:
    """Las fichas YA PUBLICADAS de la entidad (y, si es un disco, las de sus canciones)
    como material propio. Medido el 18-11-2026: la ficha de «Destrozares» (6.300
    caracteres) y las de sus 10 canciones no llegaban al redactor del post de su
    aniversario. Criterio de David: se usan sin copiarlas, y el post enlaza a ellas."""
    from app.db.models import SeoContent

    pares: list[tuple[str, int, str]] = []
    if entity_type == "album":
        pares.append(("album", entity.id, entity.title))
        for sid, titulo in db.execute(
                select(Song.id, Song.title).where(Song.album_id == entity.id)
                .order_by(Song.track_number.nulls_last())).all():
            pares.append(("song", sid, titulo))
    elif entity_type == "song":
        pares.append(("song", entity.id, entity.title))
        if getattr(entity, "album_id", None):
            al = db.get(Album, entity.album_id)
            if al:
                pares.append(("album", al.id, al.title))
    bloques = []
    for tipo, ident, titulo in pares:
        f = db.execute(select(SeoContent).where(
            SeoContent.entity_type == tipo, SeoContent.entity_id == ident,
            SeoContent.published.is_(True))).scalar_one_or_none()
        if f and (f.body_md or "").strip():
            bloques.append(
                f"[FICHA PUBLICADA DE ENTRE INTERIORES · {titulo}] (material propio y "
                "verificado: afirma sus datos en nuestra voz, sin decir «la ficha»; "
                "PROHIBIDO copiar sus frases o su estructura: el post cuenta otra historia)\n"
                + f.body_md.strip()[:FICHA_MAX_CHARS])
    return "\n\n----\n\n".join(bloques)


LETRA_MAX_CHARS = 1400
LETRA_CANCION_MAX_CHARS = 5000


def _letras_del_disco(db, entity_type: str, entity) -> str:
    """Las letras REALES de las canciones del disco, como material propio. El dossier de
    un disco solo traía un resumen corto por canción, sin versos: el juez pedía «versos
    que sostengan la lectura» y el redactor no tenía ninguno (18-11-2026). Cada verso que
    se cite lo sigue comprobando `lyric_guard` contra la letra."""
    if entity_type == "song":
        # El análisis de UNA canción: su letra entera. Sin ella, «Posado en un nenúfar»
        # salió sin un solo verso citado (01-12-2026) y el juez lo tumbó por eso.
        letra = (getattr(entity, "lyrics_clean", None) or "").strip()
        if not letra:
            return ""
        return (f"[LETRA · «{entity.title}»] (verso citable LITERAL, nombrando la canción)\n"
                + letra[:LETRA_CANCION_MAX_CHARS])
    if entity_type != "album":
        return ""
    bloques = []
    for titulo, letra in db.execute(
            select(Song.title, Song.lyrics_clean).where(Song.album_id == entity.id)
            .order_by(Song.track_number.nulls_last())).all():
        if (letra or "").strip():
            bloques.append(f"[LETRA · «{titulo}»] (verso citable LITERAL, nombrando la canción)\n"
                           + letra.strip()[:LETRA_MAX_CHARS])
    return "\n\n----\n\n".join(bloques)


def _buscar_lo_que_falta(db, client, tipo_pieza: str, dossier, subject: str
                         ) -> tuple[str, dict[str, str]]:
    """Material del corpus para cada punto del listón que los hechos duros no cubren.

    Devuelve (bloque para el redactor, {clave_punto: parte afirmable}). Un punto solo
    cuenta como cubierto si sale algo AFIRMABLE: palabras de Robe, testimonio del
    entorno o un dato de terceros corroborado (`corroborar`). El fondo sin corroborar
    orienta al redactor, pero no hace exigible el punto."""
    from app.services.corpus_for_queries import (
        bloque_material,
        corroborar,
        es_entrevista_transcrita,
        es_obra_autorizada,
        material_para_consultas,
        parte_afirmable,
    )
    from app.services.piece_checklist import Punto, pendientes

    base = (subject or "").split(",")[0].strip()
    artista = _artista_de(dossier.hard_facts)
    bloques, afirmable = [], {}
    puntos = list(pendientes(tipo_pieza, dossier.hard_facts))
    amplia = _BUSQUEDA_AMPLIA.get()
    if amplia:
        # Un punto «contexto» que no exige nada: su material solo engorda lo afirmable.
        amplias = CONSULTAS_AMPLIAS_CANCION if tipo_pieza == "song-analysis" else CONSULTAS_AMPLIAS
        puntos.append(Punto("contexto", "contexto", (), amplias))
    for punto in puntos:
        consultas = [c.format(t=base, a=artista) for c in punto.consultas]
        try:
            pasajes = material_para_consultas(db, consultas, k=8 if amplia else 4,
                                              max_pasajes=10 if amplia else 5)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[draft] búsqueda de «%s» falló: %s", punto.clave, exc)
            pasajes = []
        if punto.web:
            # Lo que el corpus no trae se busca online (David, 01-12-2026: el análisis
            # musical de una canción). Entra como FONDO, nunca se nombra, y solo se
            # afirma lo que `corroborar` confirma, como cualquier dato de terceros.
            web = _material_web([c.format(t=base, a=artista) for c in punto.web])
            if web:
                pasajes = pasajes + web
        if not pasajes:
            continue
        # Las biografías (De profundis, Talento innato) se afirman sin corroborar, y la novela
        # es ficción: no se corrobora porque nada de ella se afirma (12-12-2026).
        propios = [x for x in pasajes if x.get("kind") in ("robe_interview", "entorno_interview")
                   or es_obra_autorizada(x.get("kind"), x.get("title"))]
        transcritas = [x for x in pasajes
                       if es_entrevista_transcrita(x.get("kind"), x.get("title"))]
        fondo = "\n\n".join(x["fragmento"] for x in pasajes
                             if x not in propios and x not in transcritas
                             and x.get("kind") != "robe_prose")
        verificados, _ = corroborar(client, fondo, dossier.hard_facts, consultas, db=db)
        bloque = bloque_material([x for x in pasajes if x not in transcritas], verificados)
        if transcritas:
            bloque += ("\n\n====\n\nENTREVISTAS A ROBE TRANSCRITAS (afirma lo que cuenta; "
                       "PROHIBIDO entrecomillar: la transcripción trae erratas):\n\n"
                       + "\n\n----\n\n".join(x["fragmento"] for x in transcritas))
        if not bloque.strip():
            continue
        bloques.append(f"[MATERIAL BUSCADO PARA: {punto.encargo}]\n{bloque}")
        solo = parte_afirmable(bloque)
        propios = propios + transcritas
        if propios or verificados:
            afirmable[punto.clave] = solo
        logger.info("[draft] «%s»: %d pasaje(s), %d propio(s), %d dato(s) corroborado(s)",
                    punto.clave, len(pasajes), len(propios), len(verificados))
    return "\n\n".join(bloques), afirmable


def _artista_de(hechos_duros: str) -> str:
    """El artista de la primera línea de los hechos duros de una canción («… es una
    canción de Extremoduro, del disco …»). Vacío si no consta."""
    import re

    m = re.search(r"es una canción de ([^,.\n]+)", hechos_duros or "")
    return m.group(1).strip() if m else ""


# Sitios que no aportan material sobre la música: letras (el verso lo tenemos nosotros
# y `lyric_guard` lo comprueba), vídeo y tiendas.
_WEB_SIN_MATERIAL = ("letras.", "lyrics", "genius.com", "musixmatch", "youtube.", "youtu.be",
                     "spotify.", "apple.com", "amazon.", "deezer.", "tiktok.", "instagram.",
                     "facebook.", "entreinteriores.com")
WEB_PAGINAS_MAX = 3


def _material_web(consultas: list[str]) -> list[dict]:
    """Pasajes de la web para `consultas`, con la forma de `material_para_consultas`
    (`kind="web"`): los fragmentos de Google y el cuerpo de las primeras páginas.

    No se nombra la fuente en ningún sitio (la voz es nuestra), y como `kind` no es
    propio, todo va al fondo: lo afirmable sale de `corroborar`."""
    from app.services import serp_goto
    from app.services.article_extract import fetch_article
    from app.services.news_research import web_research

    vistos, hits = set(), []
    for q in consultas:
        for h in web_research(q, n=6):
            url = h.get("url") or ""
            donde = f"{h.get('dominio') or ''} {url}"
            if not url or url in vistos or any(x in donde for x in _WEB_SIN_MATERIAL):
                continue
            vistos.add(url)
            hits.append(h)
    pasajes = [{"kind": "web", "title": h["title"], "url": h["url"],
                "fragmento": f"{h['title']}: {h['snippet']}"}
               for h in hits if h.get("snippet")]
    for h in hits[:WEB_PAGINAS_MAX]:
        # Google envuelve las URLs en `goto` (08-12-2026): sin resolverla, la descarga
        # acababa en Google y no había página que leer.
        real = serp_goto.url_de(h)
        if not real:
            continue
        h = {**h, "url": real}
        art = fetch_article(h["url"], max_chars=6000, resolve_google=False)
        if art.ok and art.text:
            pasajes.append({"kind": "web", "title": h["title"], "url": h["url"],
                            "fragmento": art.text})
    logger.info("[draft] web: %d resultado(s), %d pasaje(s) para %s", len(hits), len(pasajes),
                consultas[:1])
    return pasajes


MIN_MATERIAL_MUSICAL = 2


def material_musical(db, song) -> tuple[int, str]:
    """Cuánto material AFIRMABLE hay sobre la música de una canción: (n, detalle).

    Medido el 01-12-2026 con tres análisis retenidos: la web trae 5-24 pasajes por
    canción, pero `corroborar` confirma 0-1 dato musical, y el juez (cuyo listón no se
    toca) no aprueba un análisis sin música. Cuentan solo dos cosas, y que NOMBREN la
    canción: lo que dijo Robe o su entorno, y los datos de la web corroborados. Un
    vecino semántico de una entrevista no responde a «cómo suena esto»."""
    from openai import OpenAI

    from app.services.catalog_ideas import PROPIOS, nombra
    from app.services.corpus_for_queries import (
        corroborar,
        es_entrevista_transcrita,
        material_para_consultas,
    )
    from app.services.piece_checklist import LISTAS

    album = db.get(Album, song.album_id) if getattr(song, "album_id", None) else None
    artista = ""
    if album is not None:
        art = db.get(Artist, album.artist_id)
        artista = art.name if art else ""
    musica = next(p for p in LISTAS["song-analysis"] if p.clave == "musica")
    consultas = [c.format(t=song.title, a=artista) for c in musica.consultas]
    try:
        pasajes = material_para_consultas(db, consultas, k=4, max_pasajes=8)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[draft] material musical de «%s»: corpus falló: %s", song.title, exc)
        pasajes = []
    propios = [x for x in pasajes
               if (x.get("kind") in PROPIOS or es_entrevista_transcrita(x.get("kind"), x.get("title")))
               and nombra(x.get("fragmento") or "", song.title)]
    web = _material_web([c.format(t=song.title, a=artista) for c in musica.web])
    hechos = (f"«{song.title}» es una canción de {artista}"
              + (f", del disco «{album.title}» ({album.year})." if album else "."))
    verificados: list[str] = []
    fondo = "\n\n".join(x["fragmento"] for x in web if nombra(x["fragmento"], song.title))
    if fondo:
        client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
        verificados, _ = corroborar(client, fondo, hechos, consultas, db=db)
    # Los datos de la grabación y la estructura (MusicBrainz, Wikipedia, letra
    # sincronizada) también son material musical afirmable (11-12-2026).
    try:
        from app.services.song_facts import datos_de_cancion
        grabacion = [d for d in datos_de_cancion(db, song)
                     if d.campo in ("musicos", "grabacion", "estructura")]
    except Exception as exc:  # noqa: BLE001
        logger.warning("[draft] datos de la grabación de «%s»: %s", song.title, exc)
        grabacion = []
    detalle = (f"{len(propios)} de Robe o su entorno, {len(verificados)} corroborado(s) de "
               f"{len(web)} pasaje(s) web, {len(grabacion)} de la grabación o la estructura")
    logger.info("[draft] material musical de «%s»: %s", song.title, detalle)
    return len(propios) + len(verificados) + len(grabacion), detalle


def _primary_keyword(p: ContentProposal) -> str:
    """Keyword principal de la propuesta (la de más volumen), o el target/título."""
    kws = getattr(p, "keywords", None) or []
    if kws:
        try:
            top = max(kws, key=lambda k: (k.get("volume") or 0))
            if top.get("keyword"):
                return top["keyword"]
        except Exception:  # noqa: BLE001
            pass
    return (p.target_keyword or p.title or "").strip()


def _deep_seo_evergreen(
    db, p: ContentProposal, *, tier: str = "standard", serp: str = "",
) -> dict | None:
    """Intenta anclar un evergreen 'seo' a su entidad central y generarlo con el
    motor profundo. Devuelve el dict editorial o None si no hay ancla fiable (→ el
    caller cae al one-shot). El titular/ángulo se pasan como `framing` para no
    perder la intención de búsqueda; el dossier de la entidad aporta la sustancia."""
    try:
        from app.services.blog_anchor import resolve_central_entity
    except Exception as exc:  # noqa: BLE001
        logger.warning("draft: resolver de ancla no disponible: %s", exc)
        return None

    anchor = resolve_central_entity(
        db, primary_keyword=_primary_keyword(p), title=p.title, angle=p.angle
    )
    if not anchor:
        return None

    angle = (p.angle or "").strip()
    framing = (
        f"{p.title}. Pieza a fondo anclada al corpus sobre «{anchor.name}»"
        + (f" — ángulo: {angle}" if angle else "")
        + ". Responde de verdad a lo que busca quien teclea «"
        + _primary_keyword(p)
        + "»: hechos, datos y (si aplica) versos REALES del material [LETRA] "
        "(copiados LITERAL; nunca inventes un verso ni lo atribuyas a una canción "
        "sin tener su letra). Concreto y con sustancia, nada genérico ni de relleno."
    )
    deep = _deep_body(
        db, entity_type=anchor.entity_type, entity=anchor.entity,
        framing=framing, tier=tier, serp_guidance=serp,
    )
    if deep:
        logger.info("draft: evergreen 'seo' #%s anclado a %s/%s (motor profundo)",
                    p.id, anchor.entity_type, anchor.name)
    return deep


def _entidad_catalogo(db, tipo: str, ident: int):
    from app.db.models import Person, Place
    return db.get({"album": Album, "song": Song, "person": Person, "place": Place}[tipo], ident)


def _deep_catalogo(db, p: ContentProposal, cat: tuple[str, str], *, tier: str, serp: str):
    """Idea de catálogo: se escribe CON su entidad (no se adivina por keyword) y con el
    listón de su ángulo. Es una historia para fans: no repite la ficha, la enlaza."""
    tipo, angulo = cat
    entidad = _entidad_catalogo(db, tipo, p.source_id)
    if entidad is None:
        return None
    framing = (
        f"{p.title}. Cuenta {(p.angle or '').split('. Material:')[0].lower()}. Es una historia "
        "para quien ya conoce la obra: no repitas lo que dice la ficha de la entidad, cuenta "
        "otra cosa y apóyate en hechos concretos, versos LITERALES de [LETRA] si citas una "
        "canción y lo que contó Robe (con el medio si es una entrevista escrita). La voz es "
        "nuestra: no nombres medios, blogs ni analistas. Nunca hables del proceso («el "
        "material», «las fuentes»). Nada de loas vacías."
    )
    if tipo == "album":
        framing = f"{framing} {ESTILO_DISCO}"
    return _deep_body(db, entity_type=tipo, entity=entidad, framing=framing, tier=tier,
                      serp_guidance=serp,
                      tipo_pieza="album-historia" if (tipo, angulo) == ("album", "historia") else None)


def tipo_pieza_de(p: ContentProposal) -> str:
    """El tipo de pieza para el listón y el juez."""
    from app.services.catalog_ideas import entidad_de
    if entidad_de(p.source_type) == ("album", "historia"):
        return "album-historia"
    if getattr(p, "source_type", None) == "tema":
        return "tema"
    if p.kind == "spotlight" and getattr(p, "source_type", None) == "song":
        return "song-analysis"
    return p.kind


def generate_body(db, p: ContentProposal) -> dict | None:
    """Genera el contenido editorial de una propuesta sin body, según kind.
    Devuelve dict con title/excerpt/body_md/meta_title/meta_description/entities
    o None si no se pudo. Los tipos anclados a una entidad real (canción, disco,
    Robe, taxonomía) usan el MOTOR PROFUNDO; si falla, caen al generador clásico.

    El `tier` de engagement (premium/flagship) sube la extensión/profundidad y, para
    esos temas, trae un brief de competencia SERP como guía de cobertura a superar."""
    today = date.today()
    _tier = getattr(p, "quality_tier", None) or "standard"
    _serp = ""
    if _tier in ("premium", "flagship", "cornerstone"):
        try:
            from app.services.serp_brief import build_brief
            _serp = build_brief(p.target_keyword or p.title or "")
        except Exception as exc:  # noqa: BLE001 — el brief es opcional
            logger.warning("draft: brief SERP falló: %s", exc)

    if p.source_type == "tema" and getattr(p, "tema", None):
        return _tema_por_historias(db, p)

    from app.services.catalog_ideas import entidad_de
    cat = entidad_de(p.source_type)
    if cat and p.source_id:
        return _deep_catalogo(db, p, cat, tier=_tier, serp=_serp)

    if p.kind == "spotlight" and p.source_type == "song" and p.source_id:
        song = db.get(Song, p.source_id)
        if not song:
            return None
        # Una propuesta vieja puede apuntar a una fila del directo: se escribe
        # sobre la canción original, con su disco y su año.
        from app.services.versiones import version_original
        song = version_original(db, song)
        album = db.get(Album, song.album_id)
        artist = db.get(Artist, album.artist_id) if album else None
        seo = db.execute(
            select(SeoContent).where(
                SeoContent.entity_type == "song", SeoContent.entity_id == song.id
            )
        ).scalar_one_or_none()
        deep = _deep_body(
            db, entity_type="song", entity=song,
            framing=(
                f"Análisis a fondo de la canción «{song.title}»"
                + (f" del disco «{album.title}»" if album else "")
                + ". CITA pocos versos textuales entre comillas, COMO MUCHO "
                "CUATRO en todo el texto contando cada línea (copiados LITERAL de la letra "
                "real que tienes en el material [LETRA]; nunca inventes un verso); el resto "
                "de la letra se cuenta con tus palabras. Explica su significado, la música y su contexto. Nada genérico. "
                "Nunca enumeres lo que la letra NO dice, NO aclara o NO explica: di lo que "
                "sí dice y lo que significa."
                + ENCARGO_ANALISIS_CANCION
            ),
            tier=_tier, serp_guidance=_serp, tipo_pieza="song-analysis",
        )
        if deep or CANCION_POR_HISTORIAS.get():
            # Por historias, sin material no hay análisis: el generador clásico de abajo
            # es justo el que escribía «la letra no aclara…».
            return deep
        try:
            ctx = song_context(db, song.id)
        except Exception:
            ctx = ""
        return generate_song_spotlight(
            song_title=song.title,
            album_title=album.title if album else "",
            artist_name=artist.name if artist else "",
            seo_excerpt=(seo.body_md if seo else None),
            context=ctx,
            today=today,
        )

    if p.kind == "album-anniversary" and p.source_type == "album" and p.source_id:
        album = db.get(Album, p.source_id)
        if not album:
            return None
        artist = db.get(Artist, album.artist_id)
        years = today.year - (
            album.release_date.year if album.release_date else today.year
        )
        track_titles = [
            t for (t,) in db.execute(
                select(Song.title).where(Song.album_id == album.id)
                .order_by(Song.track_number.nulls_last())
            ).all()
        ]
        rel_year = album.release_date.year if album.release_date else album.year
        deep = _deep_body(
            db, entity_type="album", entity=album,
            framing=(
                f"{max(years,1)} años del disco «{album.title}» "
                f"(publicado el {album.release_date.isoformat() if album.release_date else rel_year}). "
                f"{ESTILO_DISCO} "
                "Nombra cada canción por su TÍTULO (nunca por un verso suelto) y, si citas "
                "un verso, que sea LITERAL de su [LETRA]. La voz es "
                "nuestra: no nombres medios, blogs ni analistas (solo Robe se cita, con su "
                "medio). Nunca hables del proceso: nada de «el material», «las fuentes», "
                "«la reseña» ni «no se especifica»; lo que no sabes, no lo menciones. No "
                "escribas «hoy» ni «este mes»: la fecha de publicación del post puede "
                "moverse. Datos concretos; nada de loas vacías."
            ),
            tier=_tier, serp_guidance=_serp, tipo_pieza="album-anniversary",
        )
        if deep:
            return deep
        if POR_HISTORIAS.get():
            # Sin historias bastantes no hay post: el generador clásico escribe sin
            # material y se inventó la fecha de salida de los dos discos (19-11-2026).
            return None
        try:
            ctx = album_context(db, album.id)
        except Exception:
            ctx = ""
        return generate_album_anniversary(
            album_title=album.title,
            artist_name=artist.name if artist else "",
            years_since=max(years, 1),
            release_year=rel_year,
            track_titles=track_titles,
            context=ctx,
            today=today,
        )

    if p.kind == "anniversary":
        kind = "death" if p.source_type == "robe-death" else "birth"
        if kind == "death":
            years = today.year - 2025
        else:
            years = today.year - 1962
        robe = db.execute(
            select(Artist).where(Artist.slug == "robe")
        ).scalar_one_or_none()
        label = "su muerte (diciembre de 2025)" if kind == "death" else "su nacimiento"
        if robe:
            deep = _deep_body(
                db, entity_type="artist", entity=robe,
                framing=(
                    f"Efeméride: {max(years,1)} años de {label} de Robe. Repasa hechos "
                    "biográficos y de su obra CONCRETOS y datados (discos, canciones, "
                    "momentos), citando lo verídico. Nada de loas genéricas."
                ),
                tier=_tier, serp_guidance=_serp,
            )
            if deep:
                return deep
        try:
            ctx = artist_context(db, robe.id) if robe else ""
        except Exception:
            ctx = ""
        return generate_anniversary(
            kind, person_name=ROBE, years_since=max(years, 1),
            context=ctx, today=today,
        )

    if p.kind == "evergreen":
        if p.source_type == "seo":
            # Los evergreen keyword-driven no tienen entidad asignada, pero casi
            # siempre GIRAN en torno a una (persona, banda/proyecto, Robe, disco,
            # tema…). Si podemos anclarlos a ella con confianza, los generamos con
            # el MOTOR PROFUNDO (adiós one-shot flaco); si no, one-shot clásico.
            deep = _deep_seo_evergreen(db, p, tier=_tier, serp=_serp)
            if deep:
                return deep
            return generate_seo_article(
                title=p.title,
                angle=p.angle,
                keywords=p.keywords or [],
                today=today,
            )
        # Evergreen anclado a una PERSONA/ARTISTA/BANDA (p.ej. "frases icónicas de
        # Robe"): motor profundo sobre esa entidad, con el ángulo del título.
        ent_model = {"artist": Artist, "person": Person, "band": Band}.get(
            p.source_type or ""
        )
        if ent_model and p.source_id:
            ent = db.get(ent_model, p.source_id)
            if ent:
                name = getattr(ent, "name", "") or p.title
                deep = _deep_body(
                    db, entity_type=p.source_type, entity=ent,
                    framing=(
                        f"{p.title}. Pieza a fondo sobre {name}, anclada al corpus: "
                        "hechos y versos REALES (los versos, copiados LITERAL del "
                        "material [LETRA]; nunca inventes un verso ni lo atribuyas a una "
                        "canción sin tener su letra). Concreto y con sustancia, nada genérico."
                    ),
                    tier=_tier, serp_guidance=_serp,
                )
                if deep:
                    return deep

        model = {"theme": Theme, "place": Place, "concept": Concept}.get(
            p.source_type or ""
        )
        if model and p.source_id:
            tax = db.get(model, p.source_id)
            if tax:
                deep = _deep_body(
                    db, entity_type=p.source_type, entity=tax,
                    framing=(
                        f"Tema de fondo: «{tax.name}» en la obra de Robe/Extremoduro. "
                        "CITA versos textuales concretos donde aparece (copiados LITERAL "
                        "del material [LETRA]; nunca inventes un verso ni lo atribuyas a "
                        "una canción sin tener su letra) e ilústralo con canciones y "
                        "hechos reales. Nada de divagación genérica."
                    ),
                    tier=_tier, serp_guidance=_serp,
                )
                if deep:
                    return deep
                try:
                    song_ids = [s.id for s in tax.songs]
                    seo_tax = db.execute(
                        select(SeoContent).where(
                            SeoContent.entity_type == p.source_type,
                            SeoContent.entity_id == tax.id,
                        )
                    ).scalar_one_or_none()
                    ctx = taxonomy_context(
                        db, song_ids, seo_tax.body_md if seo_tax else None
                    )
                except Exception:
                    ctx = ""
                return generate_evergreen_topic(
                    taxonomy_kind=p.source_type,
                    taxonomy_name=tax.name,
                    taxonomy_description=tax.description,
                    song_titles=[s.title for s in tax.songs],
                    context=ctx,
                    today=today,
                )
        return None

    return None


def _post_process(db, body_md: str, entities: list, subject: str = "",
                  title: str = "") -> tuple[str, dict | None]:
    """Aplica hero ÚNICO (foto del sujeto sin repetir, o arte IA) + saneado anti-IA
    + jerarquía de headings + enlazado interno automático. Devuelve (body_md, hero|None)."""
    from app.services.blog_hero import build_unique_hero
    from app.services.entity_resolver import (
        autolink_corpus,
        build_corpus_index,
        load_link_stats,
    )
    from app.services.lyric_guard import complete_verses
    from app.services.text_sanitizer import normalize_headings, strip_ai_tells

    hero = build_unique_hero(db, entities or [], subject, alt_label=title or subject)
    # Lo que admite no saber no informa (source_guard.quitar_confesiones): el
    # 10-11-2026 un borrador traía «El material no detalla el programa…».
    from app.services import source_guard
    body_md, _confesiones = source_guard.quitar_confesiones(body_md)
    body_md, _metatexto = source_guard.quitar_metatexto(body_md)
    # «Disco» (AAAA) con el año del catálogo: lo bloquearía el filtro de años del día D.
    from app.services.fact_check import corregir_anios_de_disco
    body_md, _anios = corregir_anios_de_disco(db, body_md)
    # Versos citados SIEMPRE completos: expande cada cita a la línea real del corpus.
    body_md = complete_verses(db, body_md) or body_md
    body_md = strip_ai_tells(body_md) or body_md
    body_md = normalize_headings(body_md) or body_md
    # Embebe vídeos referenciados como enlace markdown (URL desnuda → reproductor).
    from app.services.text_sanitizer import embed_youtube_links
    body_md = embed_youtube_links(body_md) or body_md
    body_md = autolink_corpus(
        body_md, build_corpus_index(db), link_stats=load_link_stats()
    )
    return body_md, hero


def enlazar_ficha_del_disco(body_md: str, titulo: str, ruta: str) -> str:
    """Enlaza la PRIMERA mención del disco a su ficha, si el cuerpo no la enlaza ya.

    Criterio de David (18-11-2026): un post sobre algo con ficha enlaza a la ficha, para
    no canibalizarla. Sin esto, el aniversario de «Destrozares» enlazaba el título del
    disco a la canción homónima: el autoenlazador busca el título largo con sus
    mayúsculas, no lo encontraba en minúscula y ganaba la canción."""
    import re

    if not body_md or not titulo or f"]({ruta})" in body_md:
        return body_md
    corto = titulo.split(",")[0].strip()
    for nombre in dict.fromkeys((titulo, corto)):
        if len(nombre) < 3:
            continue
        # Fuera de un enlace ya hecho y de un heading.
        for m in re.finditer(r"(?<![\w\[])" + re.escape(nombre) + r"(?![\w\]])", body_md, re.I):
            linea_ini = body_md.rfind("\n", 0, m.start()) + 1
            if body_md[linea_ini:linea_ini + 1] == "#":
                continue
            antes = body_md[:m.start()]
            if antes.count("[") > antes.count("]"):
                continue
            return f"{antes}[{m.group(0)}]({ruta}){body_md[m.end():]}"
    return body_md


def _collect_videos(db, p: ContentProposal) -> None:
    """Consolida `p.videos` (lista). En premium/flagship añade vídeos REALES
    relacionados de la entidad (oficial/directo/entrevista) y los embebe en el
    cuerpo; cada uno emite su VideoObject en el schema. Best-effort."""
    videos: list[dict] = []
    seen: set[str] = set()
    if getattr(p, "video", None) and p.video.get("youtube_id"):
        videos.append(p.video)
        seen.add(p.video["youtube_id"])
    tier = getattr(p, "quality_tier", None) or "standard"
    if tier in ("premium", "flagship", "cornerstone"):
        try:
            from sqlalchemy import select

            from app.db.models import RelatedVideo, RelatedVideoEntity
            slugs = [e["slug_hint"] for e in (p.entities or []) if e.get("slug_hint")]
            if slugs:
                limit = {"cornerstone": 4, "flagship": 3}.get(tier, 2)
                rows = db.execute(
                    select(RelatedVideo)
                    .join(RelatedVideoEntity, RelatedVideoEntity.video_id == RelatedVideo.id)
                    .where(RelatedVideoEntity.entity_slug.in_(slugs))
                    .limit(10)
                ).scalars().all()
                added = 0
                for rv in rows:
                    if added >= limit or rv.youtube_id in seen:
                        continue
                    seen.add(rv.youtube_id)
                    added += 1
                    videos.append({
                        "youtube_id": rv.youtube_id, "title": rv.title,
                        "upload_date": (rv.published_at.isoformat() if rv.published_at
                                        else rv.upload_date.isoformat() if rv.upload_date
                                        else None),
                        "channel": None,
                    })
                    p.body_md = (p.body_md or "").rstrip() + (
                        f"\n\nhttps://www.youtube.com/watch?v={rv.youtube_id}\n"
                    )
                if added:
                    logger.info("draft: %d vídeo(s) relacionado(s) en propuesta %s (%s)",
                                added, p.id, tier)
        except Exception as exc:  # noqa: BLE001 — multimedia es opcional
            logger.warning("draft: vídeos relacionados fallaron: %s", exc)
    if videos:
        p.videos = videos
        if not getattr(p, "video", None):
            p.video = videos[0]


def generate_proposal_draft(db, p: ContentProposal, *, persist: bool = True,
                            juzgar: bool = True) -> bool:
    """Construye el borrador completo de la propuesta y lo guarda en ella
    (body_md + excerpt + meta + hero + entities). Devuelve True si quedó listo.

    Pensado para invocarse al aprobar (en background) y como red de seguridad
    desde el cron `generate_approved_drafts` y desde `materialize_proposals`.

    `persist`: si False, NO hace commit/refresh finales — para regenerar sobre una
    propuesta TRANSITORIA (no persistida) sin chocar con constraints ni dejar filas
    sueltas; el caller lee los campos en memoria (p.ej. regen_entity_post)."""
    # 0. Engagement: score + tier (modula extensión/profundidad/multimedia y activa
    #    el brief de competencia SERP en premium/flagship). Se calcula antes del
    #    cuerpo para que generate_body lo lea.
    if not p.quality_tier:
        try:
            from app.services.engagement import compute_for_proposal, content_tier
            score, tier = compute_for_proposal(db, p)
            p.engagement_score = score
            # Política: no-noticias con SUELO flagship; temáticas de alto engagement
            # → cornerstone. Las noticias mantienen su tier por actualidad.
            p.quality_tier = content_tier(p.kind, score, tier, p.source_type)
            logger.info("draft: propuesta %s → engagement %s (%s)",
                        p.id, p.engagement_score, p.quality_tier)
        except Exception as exc:  # noqa: BLE001
            logger.warning("draft: engagement falló: %s", exc)

    # 1. Cuerpo: el que ya trae (news) o generado por kind. Si una persona pidió
    #    reescribir con una nota (panel), la nota le llega al redactor como corrección.
    if not p.body_md:
        razones = getattr(p, "review_reasons", None)
        nota = razones.get("nota") if isinstance(razones, dict) else None
        token = _CORRECCIONES.set(f"Nota del editor: {nota}") if nota else None
        try:
            payload = generate_body(db, p)
        finally:
            if token is not None:
                _CORRECCIONES.reset(token)
        if payload is None:
            logger.error("draft: no se pudo generar body para propuesta %s", p.id)
            return False
        from app.services.catalog_ideas import entidad_de as _ent
        # Una idea de catálogo conserva SU título: es el ángulo que la separa de la ficha
        # (no canibalizar). El modelo lo cambiaba por uno suyo (asesor, 18-11-2026).
        if _ent(p.source_type) is None:
            p.title = (payload.get("title") or p.title)[:240]
        p.excerpt = payload.get("excerpt")
        p.body_md = payload["body_md"]
        p.meta_title = (p.title[:60] if _ent(p.source_type) else (payload.get("meta_title") or None))
        p.meta_description = (payload.get("meta_description") or None)
        p.entities = payload.get("entities") or []

    # 1a. Si ya tenía vídeo (una reescritura vacía el cuerpo), se vuelve a embeber:
    #     la versión final de «Destrozares» salía con `p.video` y sin el reproductor.
    vid_previo = getattr(p, "video", None)
    if vid_previo and vid_previo.get("youtube_id") and vid_previo["youtube_id"] not in (p.body_md or ""):
        p.body_md = (p.body_md or "").rstrip() + (
            f"\n\nhttps://www.youtube.com/watch?v={vid_previo['youtube_id']}\n")

    # 1b. Best-effort VÍDEO: si la propuesta no trae vídeo (kinds no-news), buscar
    #     uno claramente del tema y embeberlo (URL desnuda → reproductor + VideoObject).
    if not getattr(p, "video", None):
        try:
            from app.services.news_research import find_video
            subject = (p.target_keyword or p.title or "").strip()
            vid = find_video(subject, subject) if subject else None
            if vid:
                p.video = vid
                p.body_md = (p.body_md or "").rstrip() + (
                    f"\n\nhttps://www.youtube.com/watch?v={vid['youtube_id']}\n"
                )
                logger.info("draft: vídeo añadido a propuesta %s", p.id)
        except Exception as exc:  # noqa: BLE001 — el vídeo es opcional
            logger.warning("draft: búsqueda de vídeo falló: %s", exc)

    # 1c. Multimedia enriquecida: consolida la lista `videos` y, en premium/flagship,
    #     añade vídeos REALES relacionados de la entidad (oficial/directo/entrevista).
    _collect_videos(db, p)

    # 2. Post-procesado (hero ÚNICO + saneado + enlazado). El aniversario de un disco
    #    enlaza primero a la ficha del disco (no canibalizarla).
    from app.services.catalog_ideas import entidad_de as _entidad_de
    _cat = _entidad_de(p.source_type)
    if p.source_id and ((p.kind == "album-anniversary" and p.source_type == "album")
                        or (_cat is not None and _cat[0] == "album")):
        album = db.get(Album, p.source_id)
        artista = db.get(Artist, album.artist_id) if album else None
        if album and artista:
            p.body_md = enlazar_ficha_del_disco(p.body_md, album.title,
                                                f"/{artista.slug}/{album.slug}")
    subject = (p.target_keyword or p.title or "").strip()
    body_md, hero = _post_process(db, p.body_md, p.entities or [], subject, title=p.title)
    p.body_md = body_md
    if hero:
        from app.services.hero_io import apply_hero
        apply_hero(p, hero)  # los 5 campos juntos, sin desincronizar
    if p.meta_title:
        p.meta_title = p.meta_title[:60]
    if p.meta_description:
        p.meta_description = p.meta_description[:155]

    # 3. Juicio al preparar: la cascada del día de publicar, ahora y no el día D.
    if juzgar:
        try:
            juzgar_borrador(db, p)
        except Exception as exc:  # noqa: BLE001 — el juicio no tumba el borrador
            logger.warning("draft: el juicio de la propuesta %s falló: %s", p.id, exc)

    if persist:
        db.commit()
        db.refresh(p)
        logger.info("draft listo para propuesta %s (%s)", p.id, p.kind)
    return True


# --------------------------------------------------------------------------- #
# Juicio al preparar (plan del blog, 18-11-2026)
# --------------------------------------------------------------------------- #
def hechos_de_propuesta(db, p: ContentProposal) -> str:
    """Los hechos duros de la entidad de la propuesta, para el juez y el listón."""
    from app.services.catalog_ideas import entidad_de
    from app.services.deep_research import _hard_facts, entity_names

    if p.source_type == "tema" and getattr(p, "tema", None):
        from app.services import ideas_temas
        return ideas_temas.hechos_de_tema(ideas_temas.Tema.de_ficha(p.title, p.angle or "",
                                                                    p.tema))
    tipo, entidad = None, None
    cat = entidad_de(p.source_type)
    if cat and p.source_id:
        tipo, entidad = cat[0], _entidad_catalogo(db, cat[0], p.source_id)
    elif p.kind == "album-anniversary" and p.source_type == "album" and p.source_id:
        tipo, entidad = "album", db.get(Album, p.source_id)
    elif p.kind == "spotlight" and p.source_type == "song" and p.source_id:
        tipo, entidad = "song", db.get(Song, p.source_id)
    if entidad is None:
        return ""
    try:
        sujeto, _ = entity_names(db, tipo, entidad)
        return _hard_facts(db, tipo, entidad, sujeto)
    except Exception as exc:  # noqa: BLE001
        logger.warning("draft: hechos duros de la propuesta %s: %s", p.id, exc)
        return ""


# Sin el tope de 4.000 de `pasajes_autorizados`: este material solo lo lee el fact-check,
# que manda al modelo los tramos donde salen las claves de cada afirmación (`tramos_con`),
# nunca el texto entero. Con el tope, una canción que el libro cita en muchas secciones
# («Jesucristo García») se quedaba con las tres primeras, y su actuación en Plàstic o su
# grabación en M-20 salían «sin confirmar» (11-12-2026).
MAX_BIOGRAFIA_FACT_CHECK = 60_000


def _biografia(db, titulo: str, song_id: int | None = None) -> str:
    """Lo que la biografía autorizada cuenta del título: material propio que el juez
    tiene que ver (Batiz y Javi Isasi en «Menamoro», 11-12-2026)."""
    from app.services.corpus_for_queries import pasajes_autorizados

    try:
        return pasajes_autorizados(db, titulo, song_id=song_id,
                                   maximo=MAX_BIOGRAFIA_FACT_CHECK)
    except Exception as exc:  # noqa: BLE001 — sin libro, el resto sigue
        logger.warning("draft: biografía autorizada de «%s»: %s", titulo, exc)
        return ""


def material_propio_de_propuesta(db, p: ContentProposal) -> str:
    """Fichas publicadas y letras de la entidad de la propuesta (lo que el fact-check
    puede dar por bueno sin ir a la web)."""
    from app.services.catalog_ideas import entidad_de

    cat = entidad_de(p.source_type)
    es_disco = (p.kind == "album-anniversary" and p.source_type == "album") or (
        cat is not None and cat[0] == "album")
    if es_disco and p.source_id:
        al = db.get(Album, p.source_id)
        if al:
            return "\n\n".join(x for x in (_fichas_propias(db, "album", al),
                                            _letras_del_disco(db, "album", al),
                                            _biografia(db, al.title)) if x)
    es_cancion = (cat is not None and cat[0] == "song") or (
        p.kind == "spotlight" and p.source_type == "song")
    if es_cancion and p.source_id:
        so = db.get(Song, p.source_id)
        if so:
            return "\n\n".join(x for x in (_fichas_propias(db, "song", so),
                                            so.lyrics_clean or "",
                                            _biografia(db, so.title, so.id)) if x)
    if p.source_type == "tema" and getattr(p, "tema", None):
        return hechos_de_propuesta(db, p)
    return ""


def con_nota(veredicto: dict, previas) -> dict:
    """El veredicto nuevo, sin perder la nota del editor. La nota vive en
    `review_reasons["nota"]` y el primer juicio la pisaba: la #417 se reescribió el
    19-11-2026 sin su enfoque («el primer aniversario de la muerte de Robe»)."""
    previas = previas if isinstance(previas, dict) else {}
    # También la marca de la reescritura automática de `calendario_blog`: sin ella, una
    # efeméride retenida se reescribiría cada mañana sin llegar nunca a avisar.
    # Y el redactor de una noticia y sus reescrituras (`noticia_prep`), o una noticia ya
    # reescrita se volvería a reescribir, y el correo de retenidas no sabría cuántas van.
    conservar = {k: previas[k] for k in ("nota", "reescrita_auto", "redactor", "reescrituras",
                                         "avisada")
                 if previas.get(k)}
    return {**veredicto, **conservar}


def biografia_para_el_juez(db, p: ContentProposal) -> str:
    """Los pasajes de la biografía autorizada sobre la canción de un análisis, para el
    juez de rigor. Hasta el 22-12-2026 solo los veía el fact-check (`material_propio`) y
    el juez, que pone la nota, tachaba como «no consta» lo que el libro cuenta: el encargo
    de «El día de la bestia» para la película y su versión de «Agila» sin Albert Pla (#678,
    de 78 a 35 y 58 al escribirlo bien)."""
    song_id = getattr(p, "source_id", None)
    titulo = cancion_de(db, p)
    if not (titulo and song_id):
        return ""
    from app.services.corpus_for_queries import pasajes_autorizados

    try:
        return pasajes_autorizados(db, titulo, song_id=song_id)
    except Exception as exc:  # noqa: BLE001 — sin libro, el juez sigue con los hechos duros
        logger.warning("draft: biografía para el juez de «%s»: %s", titulo, exc)
        return ""


def _juzgar(db, p: ContentProposal, hard: str, *, tensar: bool | None = None):
    from app.services.blog_gates import cascada_en_seco

    if tensar is None:
        tensar = not escrita_por_historias(p)
    letra = letra_de(db, p)
    bio = biografia_para_el_juez(db, p)
    if bio and bio not in (hard or ""):
        hard = f"{hard}\n\n{bio}".strip()
    juicio = cascada_en_seco(db, kind=p.kind, subject=(p.target_keyword or p.title or "").strip(),
                             title=p.title or "", body_md=p.body_md or "", hard_facts=hard,
                             tipo_pieza=tipo_pieza_de(p),
                             material_propio=material_propio_de_propuesta(db, p),
                             tensar=tensar, cancion=cancion_de(db, p), letra=letra)
    return con_tope_de_versos(db, p, juicio, letra)


def _titulos_de_la_cancion(db, p: ContentProposal) -> list[str]:
    """La canción, su disco y las otras pistas del disco: citarlos no es recitar letra."""
    try:
        song = db.get(Song, p.source_id)
        if song is None:
            return []
        titulos = [song.title or ""]
        if song.album_id:
            album = db.get(Album, song.album_id)
            titulos.append(getattr(album, "title", "") or "")
            titulos += [t for (t,) in db.execute(
                select(Song.title).where(Song.album_id == song.album_id)).all()]
        return [t for t in titulos if t]
    except Exception:  # noqa: BLE001 — sin títulos se cuenta igual; un título es raro como verso
        return []


def con_tope_de_versos(db, p: ContentProposal, juicio, letra: str):
    """Un análisis de canción no pasa de `MAX_VERSOS_TEXTO` versos en todo el texto
    (David, 19-12-2026). Se cuenta sobre lo que se juzgó y sobre lo que se guardaría (el
    juez puede tensar), y si sobra, la pieza no pasa: el bucle de `juzgar_borrador` se la
    devuelve al redactor con el motivo, y si no lo arregla, queda retenida."""
    from dataclasses import replace

    from app.services.historias_disco import exceso_de_versos

    if not letra:
        return juicio
    titulos = _titulos_de_la_cancion(db, p)
    motivo = (exceso_de_versos(p.body_md or "", letra, titulos)
              or exceso_de_versos(juicio.cuerpo or "", letra, titulos))
    if not motivo:
        return juicio
    return replace(juicio, pasa=False, bloquea="versos", motivos=[motivo, *juicio.motivos])


def recortar_versos_de_mas(db, p: ContentProposal) -> bool:
    """Deja el análisis de canción en `MAX_VERSOS_TEXTO` versos quitando las frases que
    traen los que sobran (`historias_disco.recortar_versos`), antes de juzgarlo. Si no se
    puede limpio o la pieza se quedaría corta, no toca nada y el tope del juicio la
    devuelve al redactor como antes. Solo corre donde se puede tocar el texto."""
    from app.services.historias_disco import recortar_versos

    letra = letra_de(db, p)
    if not letra or not (p.body_md or "").strip():
        return False
    recorte = recortar_versos(p.body_md, letra, _titulos_de_la_cancion(db, p))
    if not recorte or not recorte[1]:
        return False
    previo, p.body_md = p.body_md, recorte[0]
    if _corta(p):
        p.body_md = previo
        logger.info("draft: propuesta %s: quitar los versos de más la dejaría corta", p.id)
        return False
    logger.info("draft: propuesta %s sin %d frase(s) con versos de más", p.id, len(recorte[1]))
    return True


def _confirmar(db, p: ContentProposal, hard: str, veces: int):
    """`veces` juicios sobre el texto tal cual se va a guardar (sin tensar), y el peor
    manda. Lo que un juicio no confirma se quita y ese juicio se repite; si la pieza se
    quedaría corta, no se quita y cuenta el juicio que la frenó."""
    from dataclasses import replace

    from app.services.historias_disco import quitar_frases

    juicios = []
    recortar_versos_de_mas(db, p)
    for _ in range(veces):
        j = _juzgar(db, p, hard, tensar=False)
        if not j.pasa and j.bloquea == "facts" and j.sin_confirmar:
            limpio = quitar_frases(p.body_md or "", j.sin_confirmar)
            if limpio:
                previo, p.body_md = p.body_md, limpio
                if _corta(p):
                    p.body_md = previo
                else:
                    logger.info("draft: propuesta %s sin %d frase(s) sin confirmar",
                                p.id, len(j.sin_confirmar))
                    j = _juzgar(db, p, hard, tensar=False)
        logger.info("draft: propuesta %s confirmación: %s (%s)", p.id, j.score,
                    "pasa" if j.pasa else j.bloquea)
        juicios.append(j)
        if not j.pasa:
            break
    peor = min(juicios, key=lambda j: (j.pasa, j.score or 0))
    return replace(peor, cuerpo="")


def letra_de(db, p: ContentProposal) -> str:
    """La letra de la canción de un análisis de canción, o "" en cualquier otra pieza: el
    juez la necesita para no tumbar lecturas que están en ella (18-12-2026)."""
    if tipo_pieza_de(p) != "song-analysis" or not getattr(p, "source_id", None):
        return ""
    try:
        song = db.get(Song, p.source_id)
    except Exception:  # noqa: BLE001 — sin la canción, el juez sigue como antes
        return ""
    return (song.lyrics_clean or "") if song is not None else ""


def cancion_de(db, p: ContentProposal) -> str:
    """El título de la canción de un análisis de canción, o "" en cualquier otra pieza.
    El `title` de la propuesta es el titular (««Correcaminos…»: un coyote en vespino»),
    no la canción, y el fact-check necesita saber de cuál va (#490, 16-12-2026)."""
    if tipo_pieza_de(p) != "song-analysis" or not getattr(p, "source_id", None):
        return ""
    try:
        from app.db.models import Song

        song = db.get(Song, p.source_id)
    except Exception:  # noqa: BLE001 — sin la canción, el extractor sigue como antes
        return ""
    return (song.title or "") if song is not None else ""


def _juzgar_sin_lo_no_confirmado(db, p: ContentProposal, hard: str, *, limpiar: bool = True):
    """`_juzgar`, y si lo frena una afirmación que el fact-check no confirma, quita esas
    frases y vuelve a juzgar (hasta `MAX_LIMPIEZAS_HECHOS` veces).

    Lo que frenaba los análisis medidos el 16-12-2026 eran datos laterales que nadie
    podía confirmar (un órgano Hammond en 1994, una entrevista de 1998, la fecha de la
    disolución), no la canción. Quitarlos no rebaja el listón: lo que queda es lo que sí
    se pudo comprobar, y se vuelve a juzgar entero. Es lo mismo que hacen las noticias
    (`historias_disco.quitar_frases`). No se quita nada si la frase no aparece literal,
    si se iría más de la mitad del texto o si la pieza se queda corta.
    `limpiar=False` (el backlog del cron, que solo juzga) no toca el texto."""
    from app.services.historias_disco import quitar_frases

    if limpiar:
        recortar_versos_de_mas(db, p)
    juicio = _juzgar(db, p, hard)
    for _ in range(MAX_LIMPIEZAS_HECHOS):
        if (not limpiar or juicio.pasa or juicio.bloquea != "facts"
                or not getattr(juicio, "sin_confirmar", None)):
            break
        limpio = quitar_frases(juicio.cuerpo or p.body_md or "", juicio.sin_confirmar)
        if not limpio:
            break
        previo = p.body_md
        p.body_md = limpio
        if _corta(p):
            p.body_md = previo
            break
        nuevo = _juzgar(db, p, hard)
        logger.info("draft: propuesta %s sin %d frase(s) sin confirmar: %s → %s (%s)", p.id,
                    len(juicio.sin_confirmar), juicio.score, nuevo.score,
                    "pasa" if nuevo.pasa else nuevo.bloquea)
        if nuevo.pasa or nuevo.bloquea == "facts":
            juicio = nuevo
        else:
            # Sin esas frases lo frena otro filtro (el juez, por ejemplo): se deja como
            # estaba, que el motivo de verdad sigue siendo el de los hechos.
            p.body_md = previo
            break
    return juicio


def escrita_por_historias(p: ContentProposal) -> bool:
    """¿Esta propuesta la escribe el redactor por historias? (mismo criterio que
    `_deep_body`: disco + aniversario o historia de disco + interruptor encendido)."""
    tipo = tipo_pieza_de(p)
    return bool((POR_HISTORIAS.get() and tipo in ("album-anniversary", "album-historia"))
                or (CANCION_POR_HISTORIAS.get() and tipo == "song-analysis"))


def _corta(p: ContentProposal) -> bool:
    """¿Pieza con listón que no llega al mínimo? Solo cuenta el texto, no los vídeos."""
    import re

    from app.services.piece_checklist import LISTAS

    tipo = tipo_pieza_de(p)
    if tipo not in LISTAS:
        return False
    texto = re.sub(r"(?m)^https?://\S+\s*$", "", p.body_md or "")
    return len(texto.strip()) < MIN_CUERPO_POR_TIPO.get(tipo, MIN_CUERPO_CON_LISTON)


def bajo_el_piso(p, juicio) -> bool:
    """¿Pasa el juez pero no llega a la nota mínima de su kind (`PISO_POR_KIND`)?

    Un «revise» de 58 cuenta como «pasa», así que el bucle de reescritura no se
    disparaba, y después `sale_sola` lo dejaba fuera por el piso: se quedaba en 58
    para siempre. Medido el 16-12-2026: #595 sacó 58 al prepararse y 72/72/78 en
    tres juicios posteriores; #634, #522, #490 y #505 se quedaron en 48-58 sin un
    solo intento de mejora."""
    from app.services.publishing import PISO_POR_KIND

    piso = PISO_POR_KIND.get(getattr(p, "kind", None) or "")
    return bool(piso and juicio.pasa and (juicio.score or 0) < piso)


def bajo_el_objetivo(p, juicio) -> bool:
    """¿Pasa, pero sin el margen que pide su tipo (`OBJETIVO_POR_TIPO`)? Solo mueve el
    bucle de reescritura: lo que sale solo lo sigue decidiendo `PISO_POR_KIND`."""
    objetivo = OBJETIVO_POR_TIPO.get(tipo_pieza_de(p))
    return bool(objetivo and juicio.pasa and (juicio.score or 0) < objetivo)


def repeticiones_para_el_redactor(p) -> list[str]:
    """Las repeticiones que ve el linter, dichas al redactor. Antes solo llegaban al
    juez («"calma" ×4, como señala el aviso del linter»), y el redactor volvía a
    escribirlas en cada reescritura (#576, #490, #505, 16-12-2026)."""
    try:
        from app.services.text_sanitizer import lexical_repetition_report

        sujeto = (getattr(p, "target_keyword", None) or getattr(p, "title", None) or "")
        rep = lexical_repetition_report(p.body_md or "", allowed={sujeto.lower()})
    except Exception:  # noqa: BLE001 — sin linter, se reescribe con lo del juez
        return []
    if not rep.has_problems:
        return []
    return [f"Quita estas repeticiones (usa sinónimos o di la idea una sola vez): "
            f"{rep.summary()}"]


def juzgar_borrador(db, p: ContentProposal, *, reescribir: bool = True):
    """Pasa la cascada ENTERA en seco sobre el borrador y guarda el veredicto.

    Si no pasa por rigor, foco o voz, se reescribe con los motivos delante, hasta
    `MAX_REESCRITURAS` veces, y se queda la mejor versión. Lo que sigue sin pasar queda
    `retenida` con su motivo: no se programa ni se descarta en silencio (David,
    18-11-2026: que pase, y retener es el último recurso). Las noticias van por
    `noticia_prep.preparar_noticia`: se juzgan con su artículo delante (02-12-2026; antes
    no se juzgaban hasta el día D, con una sola tirada y sin artículo)."""
    if p.kind == "news":
        from app.services.noticia_prep import preparar_noticia
        return preparar_noticia(db, p, reescribir=reescribir)
    if not (p.body_md or "").strip():
        return None
    hard = hechos_de_propuesta(db, p)
    intentos = 1
    corta = _corta(p)
    if corta and reescribir:
        # Antes de juzgar: lo que falta es material, no estilo.
        previo = {k: getattr(p, k) for k in
                  ("title", "excerpt", "body_md", "meta_title", "meta_description", "entities")}
        token = _BUSQUEDA_AMPLIA.set(True)
        try:
            p.body_md = None
            ok = generate_proposal_draft(db, p, persist=False, juzgar=False)
        finally:
            _BUSQUEDA_AMPLIA.reset(token)
        intentos += 1
        antes = len((previo["body_md"] or "").strip())
        if not ok or len((p.body_md or "").strip()) <= antes:
            for k, v in previo.items():
                setattr(p, k, v)
        logger.info("draft: propuesta %s corta (%d car.): búsqueda amplia → %d car.",
                    p.id, antes, len((p.body_md or "").strip()))
        corta = _corta(p)
    juicio = _juzgar_sin_lo_no_confirmado(db, p, hard, limpiar=reescribir)
    if corta and juicio.pasa:
        # Pasa todos los filtros pero no da para un post: no sale sola.
        from app.services.blog_gates import Juicio
        juicio = Juicio(False, "material", [
            f"se queda en {len((p.body_md or '').strip())} caracteres tras verificar: no hay "
            "material afirmable para más (lo que solo contaban terceros sin corroborar se "
            "quitó)"], juicio.score, juicio.cuerpo)
    max_reescrituras = MAX_REESCRITURAS_POR_TIPO.get(tipo_pieza_de(p), MAX_REESCRITURAS)
    while (not corta and reescribir and intentos <= max_reescrituras
           and ((not juicio.pasa and juicio.bloquea in ("rigor", "foco", "fuentes",
                                                        "completeness", "versos"))
                or bajo_el_piso(p, juicio) or bajo_el_objetivo(p, juicio))):
        # Solo los motivos de ESTILO van al redactor. Pedirle «falta el sello» sin
        # material nuevo le enseña a esquivar o a inventar (asesor, 18-11-2026): los
        # datos se buscan antes de escribir (`_buscar_lo_que_falta`), no se reclaman aquí.
        estilo = [m for m in juicio.motivos if m not in juicio.faltan_datos]
        estilo += repeticiones_para_el_redactor(p)
        if not estilo:
            break
        previo = {k: getattr(p, k) for k in
                  ("title", "excerpt", "body_md", "meta_title", "meta_description", "entities")}
        token = _CORRECCIONES.set("; ".join(estilo)[:1500])
        try:
            p.body_md = None
            ok = generate_proposal_draft(db, p, persist=False, juzgar=False)
        finally:
            _CORRECCIONES.reset(token)
        intentos += 1
        if not ok:
            for k, v in previo.items():
                setattr(p, k, v)
            break
        nuevo = _juzgar_sin_lo_no_confirmado(db, p, hard)
        logger.info("draft: propuesta %s reescrita (%d): %s → %s", p.id, intentos - 1,
                    juicio.score, nuevo.score)
        # Se queda la nueva si pasa, o si la frena el MISMO filtro con mejor nota: la
        # nota de dos filtros distintos no se compara. Si la de antes ya pasaba (solo le
        # faltaba el piso), la nueva tiene que pasar Y subir la nota.
        mejora = (nuevo.score or 0) > (juicio.score or 0)
        if juicio.pasa:
            quedarse = nuevo.pasa and mejora
        else:
            quedarse = nuevo.pasa or (nuevo.bloquea == juicio.bloquea and mejora)
        if quedarse:
            juicio = nuevo
        else:
            for k, v in previo.items():
                setattr(p, k, v)
    confirmaciones = CONFIRMACIONES_POR_TIPO.get(tipo_pieza_de(p), 0)
    if confirmaciones and reescribir and not corta:
        if juicio.cuerpo:
            p.body_md = juicio.cuerpo
        juicio = _confirmar(db, p, hard, confirmaciones)
    if juicio.cuerpo and reescribir:
        # Con el recorte del foco y el tensado del juez. Con `reescribir=False` (el backlog
        # del cron) no se toca el texto: solo se juzga (es lo que se le dijo a David).
        # TAMBIÉN si no pasa: lo que David lee en «para tu lectura» tiene que ser lo que se
        # juzgó. El 18-11-2026 la #417 se juzgó sin las secciones que el foco recortó y se
        # guardó entera, con cinco menciones a Mondo Sonoro que la voz propia habría parado.
        p.body_md = juicio.cuerpo
    # Pieza CENTRAL que solo frena el juez de rigor, y en la frontera: la decide David
    # (18-11-2026: «buscar la recepción y que decidas tú»). Su lectura es el filtro final.
    para_ti = (not juicio.pasa and juicio.bloquea == "rigor" and p.kind in PIEZAS_CENTRALES
               and (juicio.score or 0) >= UMBRAL_PARA_TU_LECTURA)
    p.review_verdict = "pasa" if juicio.pasa else ("para_tu_lectura" if para_ti else "retenida")
    p.review_score = juicio.score
    p.review_reasons = con_nota(juicio.to_dict(), getattr(p, "review_reasons", None))
    p.reviewed_at = datetime.now(UTC)
    p.review_attempts = intentos
    from app.services.publishing import fecha_atada, sale_sola
    if getattr(p, "status", None) == "scheduled" and not sale_sola(p) and not fecha_atada(p):
        # Lo que no sale solo no ocupa el calendario: se caería el día D y el blog se
        # quedaría sin post (01-12-2026). Vuelve a aprobadas, con su motivo, igual que
        # hace `_retener` el día D, pero con días de margen para tapar el hueco. Una
        # efeméride se queda: su día es su día, y la vigila `calendario_blog`.
        logger.info("draft: propuesta %s sale del calendario (era del %s): no sale sola",
                    p.id, p.scheduled_for)
        p.status, p.scheduled_for = "approved", None
    logger.info("draft: propuesta %s %s (score %s, %d intento/s)%s", p.id, p.review_verdict,
                juicio.score, intentos,
                "" if juicio.pasa else f" — {juicio.bloquea}: {'; '.join(juicio.motivos)[:200]}")
    return juicio
