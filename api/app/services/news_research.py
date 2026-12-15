"""Investigación ADAPTATIVA para posts de noticia.

El protagonista de una noticia puede ser una persona, una banda, un disco, un
evento/concierto, un lugar, un premio... Este módulo:
  1. Clasifica el TEMA principal y su tipo.
  2. Reúne información REAL ajustada a ese tipo: web (Google vía DataForSEO),
     nuestro corpus, vídeo relevante (YouTube) y foto del protagonista.
  3. Devuelve todo para que el generador escriba el post con el MÁXIMO de
     información relevante, SIN acreditar al medio fuente y SIN inventar.

Degradación elegante: cualquier paso que falle devuelve vacío/None; el post se
genera igual con lo que haya.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from contextvars import ContextVar
from typing import Any

import httpx

from app.services.registro_dfs import etiquetar, registrar
from app.services.seo_research import PROYECTO_DFS
from sqlalchemy import select

from app.services import robe_facts, seo_style
from app.services.content_generator import _call
from app.services.instagram import web_image
from app.services.openai_chat import openai_chat_kwargs

logger = logging.getLogger(__name__)

_SERP = "https://api.dataforseo.com/v3/serp/google/organic/live/advanced"
_SERP_REGULAR = "https://api.dataforseo.com/v3/serp/google/organic/live/regular"
_LOCATION_ES = 2724
_LANG_ES = "es"


def _json(
    system: str, user: str, max_tokens: int = 700, *, temperature: float = 0.3
) -> dict[str, Any]:
    """Llamada JSON ligera (clasificación/selección), sin los campos que exige
    el generador de posts. `temperature` por defecto baja (0.3) para tareas
    deterministas; súbela para tareas creativas (p.ej. titulares variados)."""
    from openai import OpenAI

    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        return {}
    try:
        resp = OpenAI(api_key=key).chat.completions.create(
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            response_format={"type": "json_object"},
            **openai_chat_kwargs(
                "fast", temperature=temperature, max_completion_tokens=max_tokens
            ),
        )
        return json.loads(resp.choices[0].message.content or "{}")
    except Exception as exc:  # noqa: BLE001
        logger.warning("[news_research] _json falló: %s", exc)
        return {}


# --------------------------------------------------------------------------- #
# 1. Clasificación del tema + plan de investigación (ADAPTATIVO)
# --------------------------------------------------------------------------- #
_PLAN_SYS = (
    "Eres un documentalista de un medio sobre Robe y Extremoduro. "
    "Identificas el TEMA PRINCIPAL de una noticia y planificas cómo investigarlo "
    "para dar el máximo de información relevante. Respondes solo JSON."
)


def plan_research(
    headline: str, excerpt: str, matched_term: str, *, today: str | None = None
) -> dict[str, Any]:
    today_line = f"Fecha de hoy: {today}\n" if today else ""
    user = f"""\
{today_line}Noticia:
Titular: {headline}
Extracto: {excerpt[:1500]}
Término que la enganchó: {matched_term}

Devuelve SOLO un JSON con:
  "is_relevant": true si la noticia trata DE VERDAD del universo Robe/Extremoduro
    (su gente, versiones, homenajes, discos, conciertos, lugares...); false si es
    un falso positivo del rastreador.
  "topic_type": el tipo del PROTAGONISTA principal del post, uno de:
    "persona", "banda", "disco", "cancion", "evento", "lugar", "premio",
    "efemeride", "otro".
  "subject": el nombre propio del protagonista (la banda/persona/disco/evento del
    que VA la noticia; si es un homenaje/versión, QUIEN lo hace, no Robe).
  "is_event": true si la noticia trata de un EVENTO con fecha concreta (concierto,
    festival, homenaje, gala, presentación, firma de discos...); false si es
    atemporal (biografía, análisis, efeméride recurrente, opinión).
  "event_date": la fecha del evento en formato ISO "YYYY-MM-DD", SOLO si aparece
    EXPLÍCITA y completa en el titular o el extracto (o es deducible sin ambigüedad
    con la fecha de hoy). REGLA DURA: si no hay una fecha exacta y verificable en el
    texto, devuelve null. NUNCA inventes ni estimes una fecha. Si el evento dura
    varios días, usa el PRIMER día.
  "web_query": una consulta de Google para investigar ese protagonista, ADAPTADA
    al tipo (p.ej. banda -> "X grupo trayectoria"; disco -> "X disco año sello";
    evento -> "X fecha lugar"; persona -> "X músico biografía"). Con contexto
    suficiente para no traer homónimos.
  "image_query": consulta para una FOTO del protagonista (banda/persona/disco/
    lugar), con contexto. Vacío si no hay nada fotografiable claro.
  "video_query": consulta de YouTube del vídeo MÁS relevante del tema (la versión,
    la actuación, la entrevista, el videoclip...). Vacío si no aplica un vídeo.
  "focus": en una frase, QUÉ información es la más relevante a destacar según el
    tipo (de un disco: fecha, sello, tracklist, contexto; de un evento: fecha,
    lugar, quién actúa SOLO si la noticia lo nombra (si no hay cartel anunciado,
    eso mismo es el dato) y qué tiene que ver con Robe; de una persona/banda:
    quiénes son, trayectoria, relación con Robe; etc.).
"""
    plan = _json(_PLAN_SYS, user)
    plan.setdefault("is_relevant", True)
    plan.setdefault("topic_type", "otro")
    plan.setdefault("is_event", False)
    plan.setdefault("event_date", None)
    return plan


# --------------------------------------------------------------------------- #
# 2. Investigación: web (snippets de Google) + corpus propio
# --------------------------------------------------------------------------- #
_SIGNOS_CONSULTA = re.compile(r"[«»\"“”‘’'º¿?¡!]")


def limpiar_consulta(query: str) -> str:
    """La consulta sin los signos que hacen fallar a DataForSEO.

    El 18-11-2026 «el buscador estaba caído» toda la tarde y no lo estaba: medido en
    prod, «"El poder del arte" dura nueve minutos» da 40101 y sin comillas da 7
    resultados; «…publicado en 1996.» falla y sin el punto final no. Las consultas que
    son frases enteras (las del verificador) eran las que fallaban."""
    q = _SIGNOS_CONSULTA.sub(" ", query or "")
    q = re.sub(r"\s+", " ", q).strip().rstrip(".,;:").strip()
    return q


def web_research(query: str, n: int = 6, *, estado: dict | None = None) -> list[dict]:
    """Títulos + snippets de Google (no scrapea páginas): material factual para
    el LLM, no copia. Vía DataForSEO.

    `estado`: si se pasa, queda `estado["fallo"] = True` cuando la búsqueda NO se pudo
    hacer (error de DataForSEO, red). Una búsqueda fallida no es «no hay nada»: el
    18-11-2026 el error 40101 hizo que se descartaran datos ciertos como no hallados."""
    login = os.environ.get("DATAFORSEO_LOGIN")
    pwd = os.environ.get("DATAFORSEO_PASSWORD")
    if not query or not login or not pwd:
        return []
    consulta = limpiar_consulta(query)
    try:
        corta = " ".join(consulta.split()[:8])
        # 40101 es en parte aleatorio (la misma consulta falla y a los segundos responde):
        # se reintenta tras una pausa y, la última vez, con sus primeras palabras.
        # Medido en prod: viene por rachas, y el endpoint `regular` respondía mientras el
        # `advanced` daba 40101 con la misma consulta.
        intentos = ((consulta, _SERP), (corta, _SERP), (consulta, _SERP_REGULAR))
        # El SERP en vivo tarda a veces casi 30 s (medido el 11-12-2026: 29,5 s), y con
        # el tope en 30 un análisis perdía TODA su corroboración por timeouts en racha.
        # Un timeout se reintenta como un 40101; el último se propaga.
        with httpx.Client(timeout=60.0) as c:
            for i, (intento, endpoint) in enumerate(intentos):
                if i:
                    time.sleep(2)
                payload = [{
                    "keyword": intento, "location_code": _LOCATION_ES,
                    "language_code": _LANG_ES, "depth": n,
                }]
                try:
                    r = c.post(endpoint, auth=(login, pwd),
                               json=etiquetar(payload, PROYECTO_DFS))
                except httpx.TimeoutException:
                    if i == len(intentos) - 1:
                        raise
                    continue
                r.raise_for_status()
                respuesta = r.json()
                registrar(respuesta, PROYECTO_DFS)
                tarea = respuesta["tasks"][0]
                if tarea.get("status_code") != 40101:
                    break
        # Una tarea con error llega con `result: null`, y el `[0]` de después
        # dejaba en el log «'NoneType' object is not subscriptable» (varias veces
        # al día del 18 al 22-10-2026) en vez del motivo que da DataForSEO.
        if not tarea.get("result"):
            logger.warning("[news_research] SERP sin resultado '%s': %s %s", query,
                           tarea.get("status_code"), tarea.get("status_message"))
            if estado is not None and tarea.get("status_code") != 20000:
                estado["fallo"] = True
            return []
        items = tarea["result"][0].get("items") or []
    except Exception as exc:  # noqa: BLE001
        logger.warning("[news_research] SERP falló '%s': %s", query, exc)
        if estado is not None:
            estado["fallo"] = True
        return []
    from app.services import serp_goto

    out = []
    for it in items:
        if it.get("type") == "organic" and (it.get("title") or it.get("description")):
            out.append({
                "title": it.get("title") or "",
                "snippet": it.get("description") or "",
                "url": it.get("url") or "",
                "dominio": serp_goto.dominio_de_item(it),
            })
        if len(out) >= n:
            break
    # Google envuelve los resultados en `google.com/goto?url=…` (08-12-2026). Aquí no se
    # resuelven: casi nadie abre las páginas (la verificación de hechos lee los
    # fragmentos) y resolverlas todas hace que Google frene. Quien abre una página la
    # pide con `serp_goto.url_de(hit)`.
    logger.info("[news_research] web '%s' -> %d resultados", query, len(out))
    return out


def corpus_research(db, query: str, n: int = 4) -> list[dict]:
    """Extractos de NUESTRO corpus (interpretation_sources) que mencionen el
    tema. Conocimiento propio para enriquecer y cruzar.

    Dos pasadas: primero la LITERAL (ILIKE, exacta y baratísima) y, si no llena el
    cupo, la SEMÁNTICA sobre los embeddings del corpus. La segunda hace falta
    porque el ILIKE solo encuentra lo que repite el titular palabra por palabra, y
    porque más de la mitad de las fuentes no están ligadas a ninguna canción: sin
    ella, ese material está indexado y nunca se recupera.
    """
    if db is None or not query:
        return []
    out: list[dict] = []
    vistos: set[str] = set()
    try:
        from app.db.models import InterpretationSource
        rows = db.execute(
            select(InterpretationSource.title, InterpretationSource.content_clean,
                   InterpretationSource.kind)
            .where(InterpretationSource.content_clean.ilike(f"%{query}%"))
            .limit(n)
        ).all()
        for t, c, kind in rows:
            # Todo el corpus (David, 12-12-2026), pero la novela va rotulada como ficción.
            rotulo = (f"NOVELA DE ROBE, FICCIÓN: no se afirma como hecho · {t}"
                      if kind == "robe_prose" else t or "")
            out.append({"title": rotulo, "excerpt": (c or "")[:600]})
            vistos.add(t or "")
    except Exception as exc:  # noqa: BLE001
        logger.warning("[news_research] corpus literal falló: %s", exc)

    if len(out) >= n:
        return out
    try:
        from app.services.embeddings import get_embedder
        from app.services.retrieval import search_interpretations_passages
        qvec = get_embedder().embed_one(query)
        for p in search_interpretations_passages(db, qvec, k=n * 2):
            titulo = p.get("title") or ""
            if titulo in vistos:
                continue
            vistos.add(titulo)
            out.append({"title": titulo, "excerpt": (p.get("fragmento") or "")[:600]})
            if len(out) >= n:
                break
    except Exception as exc:  # noqa: BLE001
        logger.warning("[news_research] corpus semántico falló: %s", exc)
    return out


# Lo que marca un título como TÍTULO en el texto: comillas de cualquier tipo o
# cursiva de markdown, justo antes y justo después.
_ABRE_TITULO = "«\"“'‘*_"
_CIERRA_TITULO = "»\"”'’*_"


def nombra_titulo(texto: str, titulo: str) -> bool:
    """¿El texto NOMBRA esta canción o disco como título, y no usa sus palabras?

    El #662 (15-12-2026), una noticia de RTVE sobre el documental «Robe, el buen
    guerrero», salió hablando de «Salir» y de *Canciones prohibidas*. El artículo
    juega con títulos («Esta locura transitoria…», «algo dentro que necesita
    salir», «Érase una vez un humilde músico…») y el casado por subcadena reconocía
    siete canciones. Ganaba la de `Song.id` más bajo. Ninguna era el tema de la
    noticia.

    Cuenta como nombrado:
      - entre comillas o en cursiva («Salir», "Salir", *Salir*);
      - con una mayúscula que no sea solo la de empezar la frase («Calle
        Esperanza S/N», «…con Jesucristo García…»).
    La comparación es sin tildes, pero CON mayúsculas, como `album_cover.nombra_disco`.
    """
    import re
    import unicodedata

    def plano(x: str) -> str:
        # Fuera SOLO las tildes: las comillas («», “”) y los ¿¡ son la prueba.
        return "".join(c for c in unicodedata.normalize("NFKD", x or "")
                       if not unicodedata.combining(c))

    palabras = plano(titulo).split()
    if not palabras:
        return False
    t = plano(texto)
    patron = r"(?<!\w)" + r"\s+".join(re.escape(w) for w in palabras) + r"(?!\w)"
    for m in re.finditer(patron, t, re.IGNORECASE):
        antes = t[m.start() - 1] if m.start() > 0 else ""
        despues = t[m.end()] if m.end() < len(t) else ""
        if antes and antes in _ABRE_TITULO and despues and despues in _CIERRA_TITULO:
            return True
        hallado = m.group(0)
        if any(c.isupper() for c in hallado[1:]):
            return True
        if hallado[:1].isupper():
            # Un salto de línea también abre frase (el titular y el cuerpo
            # llegan en líneas distintas): por eso no se quita al recortar.
            previo = t[: m.start()].rstrip(" \t")
            arranque_de_frase = not previo or previo[-1] in ".!?:;\n¿¡"
            if not arranque_de_frase:
                return True
    return False


def entity_dossiers(db, blob: str, *, max_songs: int = 2, solo_nombrados: bool = False) -> str:
    """Dossier de las ENTIDADES del catálogo que menciona la noticia.

    `corpus_research` busca por el sujeto tal cual lo nombra el titular, y eso deja
    fuera lo mejor que tenemos: una noticia sobre el bar Umore Ona daba 0 resultados,
    cuando va de «Calle Esperanza S/N» —canción nuestra, con letra, créditos y
    fuentes—. Aquí se detecta de qué canciones del catálogo habla el texto y se trae
    su dossier completo (el mismo que alimenta las páginas SEO profundas), más el de
    su disco. SUMA a `corpus_research`, no lo sustituye.

    Con `solo_nombrados`, una canción cuenta solo si el texto la NOMBRA como título
    (`nombra_titulo`), no si usa sus palabras. Lo pide Instagram, donde el texto es
    el artículo entero de un medio ajeno.

    Devuelve "" si no reconoce ninguna entidad: entonces no hay nada que añadir."""
    if db is None or not blob:
        return ""
    try:
        from app.db.models import Album, Song
        from app.services.deep_research import gather_entity_dossier
        from scripts.research.common import find_referenced_titles, get_all_song_titles

        titulos = get_all_song_titles(db)
        song_ids = find_referenced_titles(blob, titulos)
        if solo_nombrados:
            por_id = dict(titulos)
            song_ids = [i for i in song_ids if nombra_titulo(blob, por_id.get(i, ""))]
        if not song_ids:
            return ""
        # De cada canción se habla en su versión ORIGINAL: si el texto nombra «De
        # Acero (En Directo)», el dossier es el de «De Acero» en «Deltoya» (1992),
        # no el del directo de 1997. Se deduplica tras redirigir.
        from app.services.versiones import version_original

        songs = []
        for s in db.query(Song).filter(Song.id.in_(song_ids)).order_by(Song.id).all():
            o = version_original(db, s)
            if o.id not in {x.id for x in songs}:
                songs.append(o)
        songs = songs[:max_songs]
        if not songs:
            return ""

        def _fmt(kind: str, title: str, dossier, cap: int) -> str:
            """Datos duros + corpus del dossier, capados. `hard_facts` es lo canónico
            (año, disco, créditos): va primero para que sobreviva al recorte."""
            hard = (dossier.hard_facts or "").strip()
            mat = (dossier.material or "").strip()
            body = "\n\n".join(p for p in (hard, mat[: max(cap - len(hard), 0)]) if p)
            return f"### {kind} «{title}»\n{body}" if body else ""

        blocks: list[str] = []
        for s in songs:
            blk = _fmt("Canción", s.title, gather_entity_dossier(db, "song", s), 6000)
            if blk:
                blocks.append(blk)

        # El disco de la primera canción reconocida: contexto del álbum (año, sello,
        # tracklist, recepción) sin repetir dossieres por cada corte del mismo disco.
        album_ids = [s.album_id for s in songs if s.album_id]
        if album_ids:
            album = db.query(Album).filter(Album.id == album_ids[0]).first()
            if album is not None:
                blk = _fmt("Disco", album.title,
                           gather_entity_dossier(db, "album", album), 4000)
                if blk:
                    blocks.append(blk)

        if not blocks:
            return ""
        return (
            "DOSSIER DE NUESTRO CATÁLOGO (entidades reconocidas en la noticia; es "
            "material PROPIO y verificado: úsalo para aportar lo que ningún medio "
            "tiene, sin inventar nada que no esté aquí)\n\n" + "\n\n".join(blocks)
        )
    except Exception as exc:  # noqa: BLE001 — el dossier es un extra, nunca un bloqueo
        logger.warning("[news_research] dossier de entidades falló: %s", exc)
        return ""


# --------------------------------------------------------------------------- #
# 3. Vídeo relevante (YouTube) — con selección por el LLM para no embeber uno
#    equivocado (homónimo / canal ajeno).
# --------------------------------------------------------------------------- #
def find_video(query: str, subject: str) -> dict | None:
    key = os.environ.get("YOUTUBE_API_KEY")
    if not query or not key:
        return None
    try:
        with httpx.Client(timeout=20.0) as c:
            s = c.get(
                "https://www.googleapis.com/youtube/v3/search",
                params={"part": "snippet", "q": query, "type": "video",
                        "maxResults": 5, "key": key},
            ).json()
            cands = [
                {"id": it["id"]["videoId"],
                 "title": it["snippet"]["title"],
                 "channel": it["snippet"]["channelTitle"]}
                for it in s.get("items", [])
            ]
            if not cands:
                return None
            # El LLM elige el vídeo correcto del sujeto, o ninguno.
            sel = _json(
                "Eliges el vídeo de YouTube correcto para un tema, o ninguno. JSON.",
                f"Tema/protagonista: {subject}\nCandidatos:\n"
                + "\n".join(f"{i}. [{v['channel']}] {v['title']}"
                            for i, v in enumerate(cands))
                + "\n\nDevuelve {\"index\": N} con el candidato que sea CLARAMENTE "
                  "del protagonista (su canal oficial o título inequívoco), o "
                  "{\"index\": -1} si ninguno encaja con seguridad. Ante la duda, -1.",
                max_tokens=50,
            )
            idx = sel.get("index", -1)
            if not isinstance(idx, int) or idx < 0 or idx >= len(cands):
                return None
            vid = cands[idx]["id"]
            v = c.get(
                "https://www.googleapis.com/youtube/v3/videos",
                params={"part": "snippet", "id": vid, "key": key},
            ).json()
            sn = v["items"][0]["snippet"]
            return {"youtube_id": vid, "title": sn["title"],
                    # Entero, con hora y zona: Google da por inválido un
                    # `uploadDate` con la fecha sola (GSC, 20-11-2026).
                    "upload_date": sn["publishedAt"],
                    "channel": sn["channelTitle"]}
    except Exception as exc:  # noqa: BLE001
        logger.warning("[news_research] vídeo falló '%s': %s", query, exc)
        return None


def find_image(query: str) -> dict | None:
    """Foto web del sujeto de la noticia como PAQUETE hero coherente, o None.

    Para noticias el usuario autoriza foto web sin crédito CC (la investigación es
    nuestra): `attribution`/`license` van a None de forma coherente, `source`
    conserva la URL original (procedencia). El paquete tiene la forma canónica de
    `hero_io` para aplicarse con `apply_hero` sin desincronizar campos.
    """
    if not query:
        return None
    from app.services.blog_hero import es_portada_de_otro_evento

    cands = [
        c for c in (web_image.search(query) or [])
        if not es_portada_de_otro_evento(c.get("url"))
        and not es_portada_de_otro_evento(c.get("page_url"))
    ]
    if not cands:
        return None
    top = cands[0]
    url = top.get("url")
    if not url:
        return None
    return {
        "url": url,
        "alt": (top.get("title") or "").strip() or None,
        "attribution": None,
        "license": None,
        "source": url,
    }


# --------------------------------------------------------------------------- #
# 4. Orquestador: investiga + escribe el post (sin acreditar al medio)
# --------------------------------------------------------------------------- #
_WRITE_SYS = (
    "Eres el redactor de Entre Interiores, un sitio sobre Robe y "
    "Extremoduro. Escribes en español de España, cercano y con criterio, en "
    "tercera persona cálida (sin 'yo' vivencial). Refiérete a él como 'Robe' o "
    "'Roberto Iniesta', NUNCA 'Robe Iniesta' (no le gustaba). NUNCA mencionas ni acreditas "
    "al medio del que sale la noticia (ni 'según', ni 'vía', ni el nombre del "
    "medio): la investigación es nuestra. " + robe_facts.anchor_prompt() + " "
    "REGLA CRÍTICA: no inventes datos; usa solo lo que aparezca en el material. "
    "FECHAS Y NÚMEROS: no afirmes fechas, años ni números de edición ('3ª "
    "edición', 'Premios 2023') que NO aparezcan explícitamente en el material; "
    "si no constan, no los pongas (mejor omitir el año que inventarlo). No "
    "mezcles eventos distintos en uno: céntrate en el hecho de la noticia. "
    "FOCO (IMPRESCINDIBLE): el post va del HECHO de la noticia y de sus "
    "PROTAGONISTAS (qué pasa, cuándo, dónde, y su relación con Robe/Extremoduro). "
    "CARTEL Y PARTICIPANTES: nombra a quien actúa, participa o asiste SOLO si el "
    "EXTRACTO DE LA NOTICIA lo nombra. Si la noticia no da nombres, escribe que "
    "aún no se han anunciado: es un dato, no un hueco que rellenar. JAMÁS "
    "completes un cartel con músicos del corpus, del dossier o de la web, aunque "
    "hayan hablado de Robe o tengan ficha aquí. NO dediques secciones ni párrafos al "
    "LUGAR/RECINTO/SEDE ni a su historia, arquitectura o contexto general (p.ej. "
    "el museo donde se celebra): como mucho, una mención de pasada. Nada de "
    "relleno enciclopédico ajeno al protagonista. No uses la raya larga."
)


_VERIFY_SYS = (
    "Eres un verificador de hechos ESTRICTO de Entre Interiores. Te doy un "
    "ARTÍCULO y el MATERIAL en el que debe basarse. Tu trabajo: devolver el "
    "artículo corregido eliminando o suavizando TODA afirmación concreta "
    "—fechas, años, números de edición ('3ª edición', '2023'), cifras de "
    "asistentes/premios, nombres propios, lugares y eventos— que NO aparezca o "
    "no se deduzca CLARAMENTE del material. Reglas: (1) si un dato no está en el "
    "material, quítalo o reescribe la frase sin él (mejor sin el dato que con "
    "uno inventado); (2) NO añadas información nueva; (3) no mezcles eventos "
    "distintos: si el artículo cuela un evento que no está en el material, "
    "elimínalo; (4) conserva el estilo, los encabezados y los enlaces markdown "
    "tal cual. Devuelve SOLO JSON: {\"body_md\": \"<artículo corregido>\"}."
)


def verify_facts(body_md: str, material: str) -> str:
    """Pasada de verificación factual contra el material. Quita lo no respaldado
    (anti-alucinación). Si falla, devuelve el cuerpo original."""
    if not body_md.strip():
        return body_md
    out = _json(
        _VERIFY_SYS,
        f"MATERIAL (única fuente de verdad):\n\"\"\"{material[:7000]}\"\"\"\n\n"
        f"ARTÍCULO A VERIFICAR:\n\"\"\"{body_md}\"\"\"",
        max_tokens=2600,
    )
    verified = (out.get("body_md") or "").strip()
    return verified if len(verified) > 200 else body_md


def _parse_event_date(value: Any):
    """Convierte un ISO 'YYYY-MM-DD' del LLM en date, o None. Conservador: solo
    acepta fechas completas y plausibles (no inventa nada)."""
    from datetime import date as _date

    if not value or not isinstance(value, str):
        return None
    try:
        d = _date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None
    # Descarta fechas absurdas (fuera de un rango razonable del proyecto).
    if d.year < 1980 or d.year > 2100:
        return None
    return d


_MONTHS_ES = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]


def _date_mentioned(d, text: str) -> bool:
    """True si la fecha `d` aparece LITERALMENTE en `text` (en alguna de las
    formas habituales en español). Guardia anti-invención: el LLM a veces
    devuelve una fecha (p.ej. la de hoy) que NO está en la fuente; solo la
    aceptamos si el texto la respalda de verdad."""
    if not d or not text:
        return False
    t = text.lower()
    month = _MONTHS_ES[d.month - 1]
    forms = [
        f"{d.day} de {month}",                       # 11 de junio
        f"{d.isoformat()}",                          # 2026-06-11
        f"{d.day:02d}/{d.month:02d}/{d.year}",       # 11/06/2026
        f"{d.day}/{d.month}/{d.year}",               # 11/6/2026
        f"{d.day:02d}/{d.month:02d}",                # 11/06
        f"{d.day}/{d.month}",                        # 11/6
        f"{d.day:02d}-{d.month:02d}-{d.year}",       # 11-06-2026
    ]
    return any(f in t for f in forms)


def validated_event_date(value: Any, text: str):
    """`event_date` validada: la parsea y SOLO la devuelve si aparece literal en
    `text` (la fuente). Si el LLM la inventó (no está en el texto), devuelve None.
    Cumple la regla dura: nunca una fecha que no esté en el material."""
    d = _parse_event_date(value)
    if d is None:
        return None
    return d if _date_mentioned(d, text) else None


def _slugify(s: str) -> str:
    """Slug kebab-case determinista (sin acentos, máx 6 palabras). Más fiable
    que pedírselo al LLM (que a veces alucina el slug)."""
    import re
    import unicodedata
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    parts = [p for p in re.sub(r"[^a-zA-Z0-9]+", "-", s).lower().split("-") if p]
    return "-".join(parts[:6])[:80]


def _news_meta(subject: str, body_md: str) -> dict[str, Any]:
    """Title/excerpt/meta/slug del post a partir del cuerpo ya escrito."""
    return _json(
        "Eres editor de Entre Interiores. Devuelves SOLO JSON. Refiérete al "
        "protagonista como 'Robe' o 'Roberto Iniesta', NUNCA 'Robe Iniesta'.",
        f"Para este post sobre «{subject}», a partir del CUERPO, devuelve JSON con: "
        "title (titular atractivo y honesto, <=70 chars), excerpt (1 frase gancho, "
        "<=160 chars), meta_title (<=60 chars, con el protagonista al inicio), "
        "meta_description (<=155 chars), slug (kebab-case, 3-5 palabras).\n\n"
        f"CUERPO:\n\"\"\"{body_md[:4500]}\"\"\"",
        max_tokens=300,
    )


def suggest_titles(
    body_md: str,
    current_title: str,
    *,
    subject: str | None = None,
    n: int = 3,
) -> list[dict[str, str]]:
    """Propone `n` titulares ALTERNATIVOS a partir del cuerpo ya escrito.

    No persiste nada: el llamador muestra los candidatos y guarda el elegido.
    Cada candidato es {title (<=70), meta_title (<=60)}, distinto del actual y
    saneado (anti em-dash + política de nombre: nunca 'Robe Iniesta').
    """
    from app.services.text_sanitizer import enforce_name_policy, strip_ai_tells

    body = (body_md or "").strip()
    if not body:
        return []
    hint = (subject or current_title or "").strip()
    out = _json(
        "Eres editor de Entre Interiores, un sitio sobre Robe y Extremoduro. "
        "Devuelves SOLO JSON. Refiérete al protagonista como 'Robe' o 'Roberto "
        "Iniesta', NUNCA 'Robe Iniesta'. No uses la raya larga.",
        f"A partir del CUERPO de este post"
        + (f" sobre «{hint}»" if hint else "")
        + f", propón {n} TITULARES alternativos, atractivos y honestos. "
        "CADA UNO con un ÁNGULO CLARAMENTE DISTINTO entre sí y distinto del "
        f"titular actual («{current_title}»): p.ej. (1) informativo y directo "
        "(el hecho concreto: qué pasa, quién), (2) evocador o emocional (un verso, "
        "una imagen, el tono), (3) con un gancho o detalle específico que aparezca "
        "en el cuerpo (un nombre, un lugar, una cifra real). Varía la estructura y "
        "las palabras de inicio; NO repitas el mismo molde ('Robe: X y su Y'). No "
        "inventes datos que no estén en el cuerpo. "
        "Devuelve JSON {\"candidates\": [{\"title\": <=70 chars, "
        "\"meta_title\": <=60 chars con el protagonista al inicio}, ...]}.\n\n"
        f"CUERPO:\n\"\"\"{body[:4500]}\"\"\"",
        max_tokens=400,
        temperature=0.95,
    )
    raw = out.get("candidates") if isinstance(out, dict) else None
    if not isinstance(raw, list):
        return []
    candidates: list[dict[str, str]] = []
    seen: set[str] = set()
    for c in raw:
        if not isinstance(c, dict) or not c.get("title"):
            continue
        title = (enforce_name_policy(strip_ai_tells(str(c["title"]))) or "").strip()[:240]
        if not title or title.lower() in seen:
            continue
        seen.add(title.lower())
        meta = c.get("meta_title")
        meta_title = (
            (enforce_name_policy(strip_ai_tells(str(meta))) or "").strip()[:60]
            if meta
            else title[:60]
        )
        candidates.append({"title": title, "meta_title": meta_title})
        if len(candidates) >= n:
            break
    return candidates


def _boost_queries(topic_type: str, subject: str) -> list[str]:
    """Consultas de refuerzo por tipo de tema, para cuando el primer intento sale
    sin sustancia. Buscan lo CONCRETO que un fan quiere leer (declaraciones,
    anécdotas, fechas, nombres), que es justo lo que echa en falta el gate."""
    common = [
        f"{subject} Extremoduro Robe relación historia",
        f"{subject} declaraciones entrevista qué dijo",
    ]
    by_type = {
        "lugar": [
            f"{subject} historia anécdotas músicos que pasaron",
            f"{subject} cierre año qué fue testimonios",
        ],
        "persona": [
            f"{subject} biografía trayectoria discos",
            f"{subject} colaboración Robe Extremoduro",
        ],
        "banda": [
            f"{subject} grupo formación miembros discos",
            f"{subject} versión homenaje Extremoduro",
        ],
        "disco": [f"{subject} disco grabación sello críticas", f"{subject} canciones tracklist"],
        "cancion": [f"{subject} letra significado grabación", f"{subject} directo versiones"],
        "evento": [f"{subject} fecha lugar entradas cartel", f"{subject} quién actúa invitados"],
    }
    return common + by_type.get(topic_type, [f"{subject} qué es contexto detalles"])


MESES_DE_NOTICIAS_DE_CASA = 12
_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
          "septiembre", "octubre", "noviembre", "diciembre")


def _mes_y_anio(dia) -> str:
    """«noviembre de 2026» de una fecha (o de su ISO); vacío si no hay."""
    from datetime import date

    try:
        d = dia if hasattr(dia, "month") else date.fromisoformat(str(dia)[:10])
    except (TypeError, ValueError):
        return ""
    return f"{_MESES[d.month - 1]} de {d.year}"


# Desde esta fecha una noticia se escribe con su artículo delante y se comprueba contra él
# (`source_grounding`): su cuerpo es afirmable. De las anteriores solo vale el titular.
NOTICIAS_FIABLES_DESDE = "2026-09-23"
MAX_FICHAS_DE_CASA = 3
_NO_SON_CONTEXTO = ("robe", "extremoduro", "robe iniesta", "roberto iniesta")


def _sin_markdown(texto: str) -> str:
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", texto or "")
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"^https?://\S+\s*$", "", t, flags=re.M)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def noticias_de_casa(db, *, hoy=None, maximo: int = 12) -> str:
    """Lo que ya hemos publicado como noticia en el último año.

    Es el contexto que David escribió a mano en la noticia del cuadro («Un año de
    homenajes», 19-11-2026): otros hechos del mismo asunto que ya contamos. Solo posts
    PUBLICADOS. De los escritos con su artículo delante va el cuerpo (ahí están el día
    y la cifra exactos); de los anteriores, solo titular y entradilla.
    """
    from datetime import UTC, datetime, timedelta

    from app.db.models import Post

    if db is None:
        return ""
    ahora = hoy or datetime.now(UTC)
    fiables = datetime.fromisoformat(NOTICIAS_FIABLES_DESDE).replace(tzinfo=UTC)
    filas = (db.query(Post)
             .filter(Post.status == "published", Post.kind == "news",
                     Post.published_at >= ahora - timedelta(days=30 * MESES_DE_NOTICIAS_DE_CASA))
             .order_by(Post.published_at.desc()).limit(maximo).all())
    bloques = []
    for p in filas:
        # Sin la fecha de publicación: el redactor la daría por la fecha del hecho.
        cabecera = f"NOTICIA NUESTRA: {p.title}. {(p.excerpt or '').strip()}".strip()
        cuerpo = (_sin_markdown(p.body_md)[:1500]
                  if p.published_at and p.published_at >= fiables else "")
        bloques.append(f"{cabecera}\n{cuerpo}".strip())
    return "\n\n".join(bloques)


def fichas_nombradas(db, texto: str, *, maximo: int = MAX_FICHAS_DE_CASA) -> str:
    """Las fichas publicadas de las personas, grupos, sellos y lugares que nombra el
    texto. Son nuestras y pasaron sus guardas: es lo que sabemos de quien sale en la
    noticia (la de Uoho y Rebrote no tenía contexto sin la ficha de Uoho, 20-11-2026).
    Robe y Extremoduro quedan fuera: todo el sitio va de ellos y no sitúan nada."""
    from app.db.models import SeoContent
    from app.services.entity_resolver import _normalize, build_corpus_index
    from scripts.seo.gsc_optimize import _resolve_entity

    if db is None or not (texto or "").strip():
        return ""
    plano = f" {_normalize(texto)} "
    vistos: dict[str, tuple[int, str]] = {}
    for e in build_corpus_index(db):
        if e["type"] not in ("person", "band", "place") or e["norm"] in _NO_SON_CONTEXTO:
            continue
        pos = plano.find(f" {e['norm']} ")
        if pos >= 0 and (e["url"] not in vistos or pos < vistos[e["url"]][0]):
            vistos[e["url"]] = (pos, e["name"])
    bloques = []
    for url, (_pos, nombre) in sorted(vistos.items(), key=lambda x: x[1][0]):
        ent = _resolve_entity(db, "/" + url.split("/", 3)[-1]) if "://" in url else None
        if not ent:
            continue
        sc = (db.query(SeoContent)
              .filter(SeoContent.entity_type == ent[0], SeoContent.entity_id == ent[1],
                      SeoContent.published.is_(True)).first())
        if sc and (sc.body_md or "").strip():
            bloques.append(f"FICHA NUESTRA de {nombre}:\n{_sin_markdown(sc.body_md)[:1800]}")
        if len(bloques) >= maximo:
            break
    return "\n\n".join(bloques)


CABECERA_RECONOCIMIENTOS = "RECONOCIMIENTOS Y HOMENAJES A ROBE (lista de casa, con fuente):"


def hechos_reconocidos() -> tuple[str, ...]:
    """Las frases de la lista de reconocimientos, de la más antigua a la más reciente."""
    texto = reconocimientos_de_casa()
    return tuple(x[2:] for x in texto.splitlines()[1:]) if texto else ()


def reconocimientos_de_casa() -> str:
    """Los reconocimientos a Robe de `data/reconocimientos_robe.yaml`, una frase por línea.

    La lista la cura David (20-11-2026): es el «año de homenajes» que en las noticias del
    sello y del cuadro hubo que pegar a mano. Cada frase tiene su fuente en el YAML; aquí
    solo viaja el hecho, que es lo que el redactor puede afirmar. Sin fichero, vacío.
    """
    import yaml

    from app.services.jsonld_audit import ruta_data

    try:
        datos = yaml.safe_load(ruta_data("reconocimientos_robe.yaml").read_text("utf-8")) or {}
    except (FileNotFoundError, yaml.YAMLError) as exc:
        logger.warning("[news_research] sin lista de reconocimientos: %s", exc)
        return ""
    hechos = [" ".join(str(r["hecho"]).split())
              for r in sorted(datos.get("reconocimientos") or [], key=lambda r: str(r["fecha"]))
              if r.get("hecho") and r.get("fuentes")]
    return (CABECERA_RECONOCIMIENTOS + "\n" + "\n".join(f"- {h}" for h in hechos)) if hechos else ""


def material_de_casa(db, texto: str, *, hoy=None) -> str:
    """El material NUESTRO que puede dar contexto a una noticia: las fichas de quien
    nombra, lo propio de los dossieres de sus canciones (letra, créditos, hechos duros,
    consenso; nunca el fondo de terceros) y las noticias que ya publicamos. Determinista
    y sin red: el día de publicar se vuelve a reunir igual para comprobar el texto."""
    from app.services.corpus_for_queries import separar_material

    propio = separar_material(entity_dossiers(db, texto))[0]
    return "\n\n".join(x for x in (reconocimientos_de_casa(), fichas_nombradas(db, texto),
                                    propio[:5000], noticias_de_casa(db, hoy=hoy))
                       if x.strip())


NOTICIAS_POR_HISTORIAS: ContextVar[bool] = ContextVar(
    "NOTICIAS_POR_HISTORIAS", default=os.environ.get("BLOG_NOTICIAS_HISTORIAS") == "1")


def _cerrar_noticia(db, *, subject, body_md, source_excerpt, cronica_txt, dossier_txt,
                    target_kw, video, image, event_date, plan) -> dict[str, Any]:
    """El final común de una noticia: saneado, comprobación contra el artículo, meta,
    vídeo y cabecera. Lo comparten el motor de siempre y el redactor por historias."""
    # Saneado final (anti em-dash + política de nombre: nunca 'Robe Iniesta').
    from app.services.text_sanitizer import strip_ai_tells
    body_md = strip_ai_tells(body_md) or body_md

    # Lo que la noticia no dice no se afirma: comparación determinista con el
    # artículo (y juez CONTRA EL ARTÍCULO para lo que no se ve por texto). Va
    # DESPUÉS del pulido, que reescribe sin volver a verificar.
    from app.services import source_grounding

    fuente_check = source_excerpt + (f"\n\n{cronica_txt}" if cronica_txt else "")
    grounding = source_grounding.revisar(
        body_md, fuente_check, casa=source_grounding.nombres_de_casa(db), propio=dossier_txt,
    )
    if grounding.bloqueos:
        logger.warning("[news_research] %s", grounding.motivo())
        body_md = source_grounding.quitar_frases(body_md, grounding)

    # Metadatos del post a partir del cuerpo final.
    meta = _news_meta(subject, body_md)
    out = {
        "title": meta.get("title") or subject,
        "excerpt": meta.get("excerpt") or "",
        "body_md": body_md,
        "meta_title": meta.get("meta_title") or "",
        "meta_description": meta.get("meta_description") or "",
        "slug": _slugify(meta.get("title") or subject),
        "target_keyword": target_kw,
        # Lo que se retiró por no constar en la noticia (para el panel y el log).
        "grounding_retirado": grounding.motivo() if grounding.bloqueos else "",
    }

    # El vídeo se embebe poniendo su URL en su propia línea (MarkdownArticle lo
    # detecta) y se publica su VideoObject vía posts.video.
    if video:
        out["body_md"] = (out.get("body_md") or "").rstrip() + (
            f"\n\nhttps://www.youtube.com/watch?v={video['youtube_id']}\n"
        )
    out["video"] = video
    # Paquete hero coherente (url+alt+attribution+license+source) para apply_hero.
    # `image_url` se mantiene por compatibilidad con lectores antiguos.
    out["hero"] = image
    out["image_url"] = image["url"] if image else None
    out["event_date"] = event_date  # date o None (solo si explícita en la fuente)
    out["is_event"] = bool(plan.get("is_event"))
    out["is_relevant"] = True
    return out


def research_and_write(
    *, db, headline: str, source_excerpt: str, matched_term: str,
    today=None, tense: str = "informativo", boost: bool = False,
) -> dict[str, Any]:
    """Investiga el tema (adaptado a su tipo) y escribe el post. Devuelve el
    dict del post + 'video' (metadatos reales o None) + 'image_url' (o None) +
    'event_date' (date o None, solo si explícita) + 'is_relevant'. NO acredita al
    medio.

    `tense`:
      - "informativo" (def.): redacta el hecho tal cual (futuro o presente).
      - "cronica": el evento YA pasó; redacta en PASADO como crónica de lo que
        ocurrió (lo usa la caducidad cuando hay material de crónica).

    `boost`: segunda pasada tras un rechazo del gate de rigor. Amplía la búsqueda
    web con consultas por tipo de tema (`_boost_queries`). NO relaja ningún
    criterio: solo trae más material real para que haya de qué escribir.
    """
    today_iso = today.isoformat() if hasattr(today, "isoformat") else today
    plan = plan_research(headline, source_excerpt, matched_term, today=today_iso)
    if not plan.get("is_relevant", True):
        return {"title": "", "is_relevant": False}

    subject = (plan.get("subject") or matched_term or "").strip()
    # Solo aceptamos la fecha si aparece LITERAL en la fuente (anti-invención).
    event_date = validated_event_date(plan.get("event_date"), source_excerpt)
    web = web_research(plan.get("web_query") or subject)
    if boost:
        seen_urls = {r.get("url") for r in web if r.get("url")}
        for q in _boost_queries(str(plan.get("topic_type") or ""), subject):
            for r in web_research(q, n=4):
                if r.get("url") and r["url"] not in seen_urls:
                    seen_urls.add(r["url"])
                    web.append(r)
    corpus = corpus_research(db, subject)
    video = find_video(plan.get("video_query") or "", subject)
    image = find_image(plan.get("image_query") or "")

    # CRÓNICA: investigación REFORZADA de los específicos que un fan quiere (setlist,
    # qué se dijo de Robe, quién más estuvo, anécdotas). Sin esto, el texto sale
    # genérico y lo mata el gate de rigor; con esto, hay base real (validada).
    cronica_txt = ""
    if tense == "cronica":
        extra: list[dict] = []
        for q in (
            f"{subject} setlist canciones que tocaron",
            f"{subject} crónica reseña qué pasó",
            f"{subject} homenaje Robe Extremoduro qué dijo",
            f"{subject} invitados asistentes quién estuvo",
        ):
            extra.extend(web_research(q, n=4))
        # Dedup por URL/título.
        seen_u: set[str] = set()
        uniq = []
        for r in extra:
            kref = r.get("url") or r.get("title") or ""
            if kref and kref not in seen_u:
                seen_u.add(kref)
                uniq.append(r)
        cronica_txt = "\n".join(f"- {r['title']}: {r['snippet']}" for r in uniq[:10])
        # Validación contra BD: qué canciones de nuestro catálogo aparecen en el
        # material de la crónica (para citar setlist real, no inventado/ajeno).
        try:
            from scripts.research.common import find_referenced_titles, get_all_song_titles
            blob = " ".join(f"{r['title']} {r['snippet']}" for r in uniq)
            song_ids = find_referenced_titles(blob, get_all_song_titles(db))
            if song_ids:
                from app.db.models import Song
                rows = db.query(Song.title).filter(Song.id.in_(song_ids)).all()
                titles = ", ".join(t for (t,) in rows)
                if titles:
                    cronica_txt += f"\n\nCANCIONES DEL CATÁLOGO DETECTADAS (setlist real validado): {titles}"
        except Exception as exc:  # noqa: BLE001
            logger.warning("[news_research] validación setlist falló: %s", exc)

    web_txt = "\n".join(f"- {r['title']}: {r['snippet']}" for r in web) or "(sin resultados web)"
    corpus_txt = "\n".join(f"- {r['title']}: {r['excerpt']}" for r in corpus) or "(sin material en el corpus)"

    # Dossier de las entidades del catálogo que nombra la noticia. Va APARTE del
    # corpus por sujeto (que se busca por el titular y a veces no engancha nada) y
    # es lo que permite aportar algo que ningún medio tiene.
    dossier_txt = entity_dossiers(
        db, " ".join([headline, source_excerpt[:4000], web_txt])
    )

    # Redactor por historias (19-11-2026), detrás de `BLOG_NOTICIAS_HISTORIAS`: el motor de
    # siempre hablaba del proceso («la información disponible no identifica…»), montaba
    # secciones sobre lo que no sabía y copiaba errores del artículo. Sin historias
    # bastantes no hay post: no se cae al motor de siempre.
    if NOTICIAS_POR_HISTORIAS.get() and tense == "informativo":
        from app.services.historias_disco import escribir_noticia
        # El contexto sale de lo que nombra el ARTÍCULO, no de la búsqueda web: una
        # canción que solo aparece en un resultado de Google no es de lo que va la noticia.
        casa = material_de_casa(db, f"{headline}\n{source_excerpt[:6000]}")
        from datetime import date as _date

        from app.services.historias_disco import anios_de_fechas, nota_de_fechas

        hoy = (today if hasattr(today, "year")
               else _date.fromisoformat(str(today)[:10]) if today else _date.today())
        cuerpo = escribir_noticia(db, headline, source_excerpt, casa=casa,
                                  fecha=_mes_y_anio(today), hoy=hoy,
                                  reconocimientos=hechos_reconocidos())
        if not cuerpo:
            return {"title": "", "is_relevant": False,
                    "motivo": "sin historias bastantes en el artículo"}
        # Quien comprueba el cuerpo contra el artículo tiene que saber el año que el
        # artículo determina sin escribirlo, o retira la frase que lo lleva (la fecha del
        # concierto de Rebrote, medido el 23-11-2026).
        nota = nota_de_fechas(anios_de_fechas(f"{headline}\n{source_excerpt}", hoy))
        return _cerrar_noticia(db, subject=subject, body_md=cuerpo,
                               source_excerpt=f"{nota}\n\n{source_excerpt}".strip(),
                               cronica_txt="",
                               dossier_txt="\n\n".join(
                                   [dossier_txt, casa, *robe_facts.must_facts_lines(db)]),
                               target_kw=subject,
                               video=video, image=image, event_date=event_date, plan=plan)

    # En modo crónica el evento ya ocurrió: redacta en pasado, sin anunciar nada
    # a futuro. En informativo, respeta el tiempo del hecho.
    tense_line = (
        "TIEMPO: el evento YA OCURRIÓ. Redacta en PASADO, como CRÓNICA de PRIMERA "
        "MANO. OBLIGATORIO ser ESPECÍFICO: qué canciones concretas sonaron, qué se "
        "dijo/dedicó sobre Robe o Extremoduro, quién más estuvo (con nombre), alguna "
        "anécdota o momento. Usa SOLO lo que conste en el material (incl. el setlist "
        "validado). Si no hay específicos, escribe MUY POCO y honesto: NO inventes ni "
        "rellenes con generalidades. NUNCA lo anuncies como futuro.\n"
        if tense == "cronica"
        else ""
    )
    # Material unificado (única fuente de hechos) + datos duros + KW objetivo.
    # El veto a hablar del lugar nació para que la crónica de un concierto no derive
    # en la historia de la sala. Cuando el protagonista ES el lugar, ese veto deja al
    # texto sin nada que desarrollar y sale dando vueltas: ahí se invierte.
    if plan.get("topic_type") == "lugar":
        foco_line = (
            "FOCO OBLIGATORIO: el protagonista ES el lugar. Cuéntalo con lo concreto "
            "que haya en el material (qué fue, quién pasó por allí con nombre, qué "
            "canciones o discos lo nombran, qué queda hoy) y ATA el relato a nuestro "
            "catálogo: si el dossier trae una canción, el ancla es ella —de qué habla "
            "su letra, en qué disco salió—, no el bar en abstracto. Nada de párrafos "
            "de ambiente ni de repetir la misma idea con otras palabras."
        )
    else:
        foco_line = (
            "FOCO OBLIGATORIO: céntrate en el hecho y sus protagonistas (qué, cuándo, "
            "dónde y su relación con Robe/Extremoduro). Quién actúa o participa, SOLO "
            "si lo nombra el EXTRACTO DE LA NOTICIA; si no, di que no se ha anunciado. "
            "Prohibido dedicar secciones al lugar/recinto/sede o su historia: solo "
            "mención de pasada."
        )
    hard = (
        f"{tense_line}"
        f"Titular de partida: {headline}\n"
        f"Tipo de tema: {plan.get('topic_type')}\n"
        f"Protagonista: {subject}\n"
        f"Enfoque (qué destacar): {plan.get('focus') or ''}\n"
        f"{foco_line}"
    )
    material = (
        f"EXTRACTO DE LA NOTICIA (punto de partida, NO copiar literal):\n"
        f"\"\"\"{source_excerpt[:4000]}\"\"\"\n\n"
        f"INVESTIGACIÓN WEB:\n{web_txt}\n\n"
        + (f"CRÓNICA / ESPECÍFICOS DEL EVENTO:\n{cronica_txt}\n\n" if cronica_txt else "")
        + f"NUESTRO CORPUS:\n{corpus_txt}"
        + (f"\n\n{dossier_txt}" if dossier_txt else "")
    )
    # Lo que se puede AFIRMAR no es todo lo que el redactor ve. La web y el corpus
    # orientan; un dato de la noticia sale de la noticia. Verificar contra el
    # material mezclado dejó pasar un cartel con Kutxi Romero y Fito Cabrales
    # (post #65, 12-10-2026): el corpus sí los trae hablando de Robe.
    afirmable = (
        f"EXTRACTO DE LA NOTICIA:\n\"\"\"{source_excerpt[:4000]}\"\"\""
        + (f"\n\nCRÓNICA / ESPECÍFICOS DEL EVENTO:\n{cronica_txt}" if cronica_txt else "")
        + (f"\n\n{dossier_txt}" if dossier_txt else "")
    )
    target_kw = subject  # KW primaria del post = el protagonista de la noticia
    kw_block = (
        f"KEYWORD OBJETIVO: «{target_kw}» (úsala con naturalidad en el título y el "
        "texto; en los headings, solo si encaja sola). "
        + seo_style.PROMPT_HEADING_RULES
        + "Prima el conocimiento real del material.\n"
    )

    # Generación PROFUNDA: mismo motor que las páginas SEO (outline adaptativo +
    # sección a sección + verificación factual por sección). Sustituye al antiguo
    # one-shot de 2600 tokens que salía flaco. Import perezoso (contexto script).
    body_md = ""
    try:
        from openai import OpenAI

        from scripts.seo.generate_deep import (
            _outline,
            _polish,
            _verify_section,
            _write_section,
        )

        client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
        outline = _outline(client, subject, kw_block, hard, material)
        headings = [s["heading"] for s in outline]
        parts: list[str] = []
        prior = ""
        for s in outline:
            # `prior` evita que cada sección repita lo ya dicho (anti-redundancia).
            sec = _write_section(client, subject, s, headings, hard, material, kw_block, prior=prior)
            sec = _verify_section(client, sec, afirmable)
            if sec.strip():
                parts.append(sec.strip())
                prior = "\n\n".join(parts)
        body_md = "\n\n".join(parts)
        # Pulido final: colapsa repeticiones y quita relleno (no estaba en el camino
        # de noticias; es la causa de las 8 repeticiones de "banda tributo").
        if len(body_md.strip()) > 400:
            body_md = _polish(client, subject, body_md) or body_md
    except Exception as exc:  # noqa: BLE001 — degradar al one-shot
        logger.warning("[news_research] motor profundo falló (%s); fallback one-shot", exc)

    # Fallback one-shot si el motor profundo no dio cuerpo suficiente. SIN suelo de
    # palabras: longitud PROPORCIONAL a la sustancia real (mejor corto y denso que
    # largo y vacío). Prohibido rellenar/repetir.
    if len((body_md or "").strip()) < 300:
        oneshot = _call(
            f"Escribe un post de Entre Interiores sobre «{subject}» "
            f"({plan.get('topic_type')}). Enfoque: {plan.get('focus') or ''}.\n\n"
            f"MATERIAL (única fuente de hechos):\n{material}\n\n"
            "REGLAS DURAS: usa SOLO datos CONCRETOS del material (nombres, canciones, "
            "fechas, citas, anécdotas). La longitud la marca la sustancia real: si hay "
            "poco material, escribe POCO (incluso 3-4 frases). PROHIBIDO rellenar, "
            "repetir la misma idea o usar fórmulas vacías ('rindió homenaje', 'conectó "
            "con el público', 'dejó huella'). No acredites al medio. No inventes nada. "
            "Devuelve JSON con body_md.",
            max_tokens=2200, system_prompt=_WRITE_SYS,
        )
        body_md = verify_facts(oneshot.get("body_md") or body_md, afirmable)

    return _cerrar_noticia(db, subject=subject, body_md=body_md, source_excerpt=source_excerpt,
                           cronica_txt=cronica_txt, dossier_txt=dossier_txt,
                           target_kw=target_kw, video=video, image=image,
                           event_date=event_date, plan=plan)
