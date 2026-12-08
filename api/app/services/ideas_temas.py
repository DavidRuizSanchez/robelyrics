"""Temas que el blog todavía no cuenta, y solo los que se pueden escribir.

David (04-12-2026): «tenemos que ser capaces de extraer ideas para publicar… temáticas
que no estemos cubriendo… no hace falta que todos los temas tengan volumen de búsqueda,
si nos ayuda a completar los topic clusters». El generador del lunes solo sacaba
ampliaciones: sus semillas eran nombres de entidades que ya tienen ficha, y el reparto
las mandaba (con razón) a esa ficha.

El camino, en este orden:
1. **Descubrir** (`descubrir`): búsquedas relacionadas de DataForSEO Labs y las preguntas
   de la SERP («Más preguntas», búsquedas relacionadas) sobre Robe y Extremoduro, SIN
   suelo de volumen, más los temas de los capítulos del corpus. Un LLM barato los agrupa
   en temas TRANSVERSALES (una época, un oficio, un lugar, un tipo de obra…). Se cachea
   `DIAS_CACHE` días: cada pasada cuesta dinero.
2. **Cobertura** (`cobertura`): un tema sin keywords no puede pasar por
   `content_placement.analyze` (con 0 keywords da «nuevo» por defecto), así que se mide
   el parecido semántico con lo publicado. Si una página ya lo trata, no es un post.
3. **Puerta de material** (`medir`): el inventario de historias con web de
   `historias_disco`. Sin `MIN_HISTORIAS_TEMA` historias afirmables no hay propuesta, y la
   salida dice QUÉ FUENTE FALTA: casi siempre Juancares contando lo que dijo Robe en una
   entrevista que no está en el corpus (medido el 04-12-2026 con «Robe de joven» y los
   videoclips).

Lo que no pasa la puerta se guarda descartado (`discarded_by="material"`) con su motivo:
se ve en el panel y se vuelve a medir a los `DIAS_PARA_REMEDIR` días, cuando el corpus
haya crecido. Nada de esto publica nada.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

logger = logging.getLogger(__name__)

TEMAS_POR_SEMANA = 2
CANDIDATOS_A_MEDIR = 6          # cada medición: ~2 min de LLM y búsquedas web
DIAS_PARA_REMEDIR = 60
DIAS_CACHE = 28
# Calibrado el 04-12-2026 sobre 14 temas reales: todo el sitio habla de Extremoduro y
# con 0,60 (el umbral de «ampliar») «Las portadas» salía cubierto por la ficha de
# «Mayéutica» (0,68) y «La separación» por el post de la gira de 2014 (0,65). Los que sí
# están cubiertos de verdad dan 0,72-0,77 (/lugares/plasencia, /personas).
SIM_CUBIERTO = 0.72
SEMILLAS = ("extremoduro", "robe iniesta")
CABECERAS_SERP = ("extremoduro", "robe iniesta", "historia de extremoduro",
                  "robe iniesta vida", "curiosidades de extremoduro",
                  "robe iniesta extremoduro canciones")
LIMITE_KEYWORDS = 400

_DATA = Path(__file__).resolve().parents[2] / "data"

# Fuera siempre: vida privada (David, PLAN_v2 de autoridad), tienda, entradas, letras y
# acordes (son de la ficha de cada canción) y descargas (prohibidas).
_VETO = re.compile(
    r"\b(mujer|esposa|pareja|novia|hij[oa]s?|herencia|enfermedad|camisetas?|sudaderas?|"
    r"vinilos?|tienda|entradas?|tickets?|acordes|tabs?|tablaturas?|karaoke|mp3|torrent|"
    r"descargar?|letras?)\b", re.I)
_DEL_UNIVERSO = re.compile(r"extremoduro|\brobe\b|iniesta", re.I)


@dataclass
class Tema:
    slug: str
    titulo: str
    angulo: str
    terminos: list[str]                 # lo que un pasaje TIENE que nombrar (el 1.º, clave)
    consultas: list[str]                # para el corpus
    web: list[str] = field(default_factory=list)       # para Google
    cluster: str = ""
    origen: str = ""
    keywords: list[dict] = field(default_factory=list)  # [{"keyword", "volume"}]
    # Medición
    cubierto_por: str | None = None
    similitud: float | None = None
    historias: int = 0
    falta: str = ""
    descarte: str = ""

    @property
    def content_key(self) -> str:
        return f"tema:{self.slug}"

    @property
    def source_id(self) -> int:
        return int(hashlib.sha1(self.slug.encode()).hexdigest()[:7], 16)

    def ficha(self) -> dict:
        return {k: v for k, v in asdict(self).items()
                if k in ("slug", "terminos", "consultas", "web", "cluster", "origen")}

    @classmethod
    def de_ficha(cls, titulo: str, angulo: str, ficha: dict) -> Tema:
        return cls(slug=ficha["slug"], titulo=titulo, angulo=angulo or "",
                   terminos=list(ficha.get("terminos") or []),
                   consultas=list(ficha.get("consultas") or []),
                   web=list(ficha.get("web") or []), cluster=ficha.get("cluster") or "",
                   origen=ficha.get("origen") or "")


def plegar(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def slug_de(titulo: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", plegar(titulo)).strip("-")[:80]


def nombra(texto: str, termino: str) -> bool:
    t = plegar(termino).strip()
    return bool(t) and re.search(rf"\b{re.escape(t)}", plegar(texto)) is not None


def keyword_valida(kw: str) -> bool:
    from app.services.kw_normalize import es_descarga
    return bool(kw) and bool(_DEL_UNIVERSO.search(kw)) and not _VETO.search(kw) \
        and not es_descarga(kw)


# --------------------------------------------------------------------------- #
# 1. Descubrir
# --------------------------------------------------------------------------- #
def _keywords_relacionadas() -> list[dict]:
    from app.services import seo_research as dfs

    out: list[dict] = []
    for semilla in SEMILLAS:
        task = dfs._post("dataforseo_labs/google/related_keywords/live", [{
            "keyword": semilla, "location_code": dfs.LOCATION_SPAIN,
            "language_code": dfs.LANG_ES, "depth": 2, "limit": LIMITE_KEYWORDS}])
        for it in ((task or {}).get("result") or [{}])[0].get("items") or []:
            kd = it.get("keyword_data") or {}
            kw = (kd.get("keyword") or "").strip()
            if keyword_valida(kw):
                out.append({"keyword": kw,
                            "volume": (kd.get("keyword_info") or {}).get("search_volume")})
    return list({k["keyword"]: k for k in out}.values())


def _preguntas_serp() -> list[str]:
    """«Más preguntas» y búsquedas relacionadas: lo que la gente pregunta, sin volumen."""
    from app.services import seo_research as dfs

    out: list[str] = []
    for q in CABECERAS_SERP:
        task = dfs._post("serp/google/organic/live/advanced", [{
            "keyword": q, "location_code": dfs.LOCATION_SPAIN, "language_code": dfs.LANG_ES,
            "device": "desktop", "depth": 10}])
        for it in ((task or {}).get("result") or [{}])[0].get("items") or []:
            if it.get("type") == "people_also_ask":
                out += [(x.get("title") or "") for x in it.get("items") or []]
            elif it.get("type") == "related_searches":
                out += [x if isinstance(x, str) else (x.get("title") or "")
                        for x in it.get("items") or []]
    return [x.strip() for x in dict.fromkeys(out) if x and keyword_valida(x)]


def _capitulos(db) -> list[str]:
    """Los temas que trata el canal de análisis del corpus (sus títulos, no su texto)."""
    from sqlalchemy import or_, select

    from app.db.models import InterpretationSource

    filas = db.execute(select(InterpretationSource.title).where(or_(
        InterpretationSource.title.ilike("CAPÍTULO %"),
        InterpretationSource.title.ilike("%HISTORIA DE EXTREMODURO%")))).all()
    limpios = {re.sub(r"\s*[\(\[].*$", "", t or "").strip() for (t,) in filas}
    return sorted(x for x in limpios if x)[:200]


_SYS_TEMAS = (
    "Eres el editor de un blog de fans de Robe (Roberto Iniesta) y Extremoduro. Te dan "
    "BÚSQUEDAS reales de Google (con su volumen mensual, a veces 0 o nulo), PREGUNTAS de "
    "Google y TÍTULOS de capítulos de un canal de análisis. Propón TEMAS para posts NUEVOS.\n"
    "REGLAS:\n"
    "- Un tema es TRANSVERSAL: una época, un oficio, un lugar, una costumbre, una relación, "
    "un tipo de obra (videoclips, portadas, giras, colaboraciones, libros), un episodio. NO "
    "un disco, una canción o una persona sueltos: ya tienen su ficha.\n"
    "- Prohibido: vida privada (pareja, hijos, herencia, salud), la noticia de su muerte, "
    "tienda, entradas, letras, acordes y descargas.\n"
    "- Vale un tema sin búsquedas si completa el mapa de un cluster (que no quede un hueco "
    "evidente en la historia de Robe y Extremoduro).\n"
    "- «titulo»: natural, en español, como lo escribiría una persona; sin Title Case y sin "
    "el molde «Sujeto: tema».\n"
    "- «angulo»: una frase con lo que contaría el post.\n"
    "- «cluster»: epoca | gente | lugares | obra | directo | oficio | legado.\n"
    "- «terminos»: 1 a 3 palabras que un pasaje TIENE que contener para hablar del tema; la "
    "primera, la más específica (p. ej. «videoclip»).\n"
    "- «consultas»: 5 preguntas para buscar en un corpus de entrevistas a Robe y su "
    "entorno.\n"
    "- «web»: 3 búsquedas de Google para encontrar hechos del tema.\n"
    "- «keywords»: las búsquedas de la lista que apoyan el tema (copiadas tal cual).\n"
    "- «origen»: busquedas | preguntas | capitulos.\n"
    "Entre 8 y 15 temas, distintos entre sí.\n"
    'Devuelve JSON {"temas": [{"titulo": "...", "angulo": "...", "cluster": "...", '
    '"terminos": ["..."], "consultas": ["..."], "web": ["..."], "keywords": ["..."], '
    '"origen": "..."}]}'
)


def agrupar(keywords: list[dict], preguntas: list[str], capitulos: list[str]) -> list[Tema]:
    from app.services.news_research import _json

    vol = {k["keyword"]: k.get("volume") for k in keywords}
    lista = "\n".join(f"- {k['keyword']} ({k.get('volume') or 0})"
                      for k in sorted(keywords, key=lambda k: -(k.get("volume") or 0))[:300])
    data = _json(_SYS_TEMAS,
                 f"BÚSQUEDAS:\n{lista}\n\nPREGUNTAS:\n" + "\n".join(f"- {p}" for p in preguntas[:80])
                 + "\n\nCAPÍTULOS:\n" + "\n".join(f"- {c}" for c in capitulos),
                 max_tokens=4000, temperature=0.4)
    out: list[Tema] = []
    for t in (data or {}).get("temas") or []:
        titulo = (t.get("titulo") or "").strip()
        terminos = [x.strip() for x in t.get("terminos") or [] if x and x.strip()]
        if not titulo or not terminos or _VETO.search(titulo):
            continue
        out.append(Tema(
            slug=slug_de(titulo), titulo=titulo, angulo=(t.get("angulo") or "").strip(),
            terminos=terminos[:3], consultas=[c for c in t.get("consultas") or [] if c][:6],
            web=[w for w in t.get("web") or [] if w][:3], cluster=t.get("cluster") or "",
            origen=t.get("origen") or "",
            # Una cabecera («extremoduro», 90.500) no dice nada del tema: no cuenta.
            keywords=[{"keyword": k, "volume": vol.get(k)} for k in t.get("keywords") or []
                      if k in vol and len(k.split()) >= 3]))
    return out


def _ruta_cache() -> Path:
    from app.services.historias_disco import _dir_inventario
    return _dir_inventario() / "temas_descubiertos.json"


def descubrir(db, *, refrescar: bool = False) -> list[Tema]:
    """Los temas candidatos, del caché si es reciente."""
    ruta = _ruta_cache()
    if ruta.exists() and not refrescar:
        try:
            g = json.loads(ruta.read_text())
            if datetime.fromisoformat(g["fecha"]) > datetime.now(UTC) - timedelta(
                    days=DIAS_CACHE):
                return [Tema(**t) for t in g["temas"]]
        except Exception:  # noqa: BLE001 — caché rota: se rehace
            pass
    keywords = _keywords_relacionadas()
    preguntas = _preguntas_serp()
    temas = agrupar(keywords, preguntas, _capitulos(db))
    logger.info("[temas] descubiertos %d temas (%d búsquedas, %d preguntas)",
                len(temas), len(keywords), len(preguntas))
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(json.dumps({"fecha": datetime.now(UTC).isoformat(),
                                    "temas": [asdict(t) for t in temas]},
                                   ensure_ascii=False, indent=1))
    except OSError as exc:
        logger.warning("[temas] no se pudo guardar el caché: %s", exc)
    return temas


# --------------------------------------------------------------------------- #
# 2. Cobertura y 3. material
# --------------------------------------------------------------------------- #
def cobertura(tema: Tema, vecinos=None) -> None:
    """¿Una página publicada ya trata el tema? Sin keywords no hay GSC ni reparto que
    valga: se mide el parecido con lo publicado (`pages_v1`)."""
    if vecinos is None:
        from app.services.content_placement import semantic_neighbours
        vecinos = semantic_neighbours(f"{tema.titulo}. {tema.angulo}", k=3)
    if not vecinos:
        return
    tema.similitud = round(vecinos[0]["score"], 2)
    if vecinos[0]["score"] >= SIM_CUBIERTO:
        tema.cubierto_por = vecinos[0]["path"]
        tema.descarte = f"ya lo trata {tema.cubierto_por} (parecido {tema.similitud})"


def hechos_de_tema(tema: Tema, *, data: Path | None = None) -> str:
    """Los hechos verificados que nombran el tema: el mapa del homenaje y los testimonios
    aprobados de `data/reference` (los dos son material propio)."""
    base = data or _DATA
    ficheros = [base / "temas" / "hechos_mapa.md", *sorted((base / "reference").glob("*.md"))]
    lineas: list[str] = []
    for f in ficheros:
        if not f.exists():
            continue
        for ln in f.read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if len(ln) >= 40 and not ln.startswith("#") and any(
                    nombra(ln, t) for t in tema.terminos):
                lineas.append(ln)
    return "\n".join(dict.fromkeys(lineas))[:6000]


def que_falta(historias) -> str:
    """La fuente que desbloquearía el tema: lo que solo cuenta un tercero."""
    fuera = [h for h in historias if not h.afirmable]
    if not fuera:
        return "no hay nada del tema ni en el corpus ni en la web"
    partes = [f"«{h.gancho[:90]}» ({h.fuente.split('·', 1)[-1].strip()[:60]}: {h.motivo})"
              for h in fuera[:3]]
    return "falta la fuente original de: " + "; ".join(partes)


def medir(db, tema: Tema, *, refrescar: bool = False, inventario=None) -> list:
    from app.services import historias_disco as hd

    hechos = hechos_de_tema(tema)
    hist = (inventario or hd.inventario_tema_congelado)(
        db, tema, hechos_duros=hechos, refrescar=refrescar)
    buenas = [h for h in hist if h.afirmable]
    tema.historias = len(buenas)
    if len(buenas) < hd.MIN_HISTORIAS_TEMA:
        tema.falta = que_falta(hist)
        tema.descarte = (f"sin material: {len(buenas)} historia(s) afirmable(s) de "
                         f"{hd.MIN_HISTORIAS_TEMA}")
    return hist


# --------------------------------------------------------------------------- #
# Al banco
# --------------------------------------------------------------------------- #
def _evidencia(tema: Tema) -> str:
    vol = sum(int(k.get("volume") or 0) for k in tema.keywords)
    demanda = (f"{vol} búsquedas/mes (DataForSEO)" if vol else
               "sin volumen medido: completa el cluster «" + (tema.cluster or "?") + "»")
    return (f"Historias afirmables: {tema.historias}. Demanda: {demanda}. "
            f"Página más parecida: parecido {tema.similitud if tema.similitud is not None else 'n/d'}.")


def _guardar(db, tema: Tema, previo) -> None:
    from app.db.models import ContentProposal

    ahora = datetime.now(UTC)
    p = previo or ContentProposal(kind="evergreen", source_type="tema",
                                  source_id=tema.source_id, content_key=tema.content_key)
    p.title = tema.titulo[:240]
    p.angle = (f"{tema.angulo} {_evidencia(tema)}").strip()
    p.keywords = tema.keywords
    p.search_volume = sum(int(k.get("volume") or 0) for k in tema.keywords) or None
    p.signal_source = "tema"
    p.tema = tema.ficha()
    if tema.descarte:
        p.status, p.discarded_by, p.discarded_at = "discarded", "material", ahora
        p.discard_reason = f"{tema.descarte}. {tema.falta}"[:2000]
    else:
        p.status, p.discarded_by, p.discarded_at, p.discard_reason = "proposed", None, None, None
    if previo is None:
        db.add(p)
    db.flush()


def _se_puede_medir(previo, ahora: datetime) -> bool:
    """Nunca se pisa lo que decidió una persona; lo descartado por falta de material se
    vuelve a medir cuando ha pasado tiempo (el corpus crece)."""
    if previo is None:
        return True
    if previo.status != "discarded" or previo.discarded_by != "material":
        return False
    cuando = previo.discarded_at
    if cuando is not None and cuando.tzinfo is None:
        cuando = cuando.replace(tzinfo=UTC)
    return cuando is None or cuando < ahora - timedelta(days=DIAS_PARA_REMEDIR)


def proponer(db, *, n: int = TEMAS_POR_SEMANA, max_medir: int = CANDIDATOS_A_MEDIR,
             dry_run: bool = False, temas: list[Tema] | None = None,
             medidor=None, cubridor=None) -> dict:
    """Mide temas hasta tener `n` escribibles. Devuelve {"propuestos", "informe"}."""
    from app.db.models import ContentProposal
    from app.services.content_dedup import published_title_corpus, title_collision

    ahora = datetime.now(UTC)
    temas = descubrir(db) if temas is None else temas
    previos = {p.content_key: p for p in db.query(ContentProposal)
               .filter(ContentProposal.source_type == "tema").all()}
    titulos = published_title_corpus(db)
    propuestos, informe, medidos = [], [], 0
    for t in temas:
        if len(propuestos) >= n or medidos >= max_medir:
            break
        previo = previos.get(t.content_key)
        if not _se_puede_medir(previo, ahora):
            continue
        choque = title_collision(t.titulo, titulos)
        if choque:
            t.descarte = f"choca con «{choque}»"
            informe.append(t)
            continue
        (cubridor or cobertura)(t)
        if t.descarte:
            informe.append(t)
            continue
        medidos += 1
        (medidor or medir)(db, t)
        informe.append(t)
        if not dry_run:
            _guardar(db, t, previo)
        if not t.descarte:
            propuestos.append(t)
    logger.info("[temas] %d escribibles de %d medidos; fuera: %s", len(propuestos), medidos,
                "; ".join(f"{t.titulo} ({t.descarte})" for t in informe if t.descarte))
    return {"propuestos": propuestos, "informe": informe}
