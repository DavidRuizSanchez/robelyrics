"""Gate de RIGOR editorial — el "editor jefe" que decide si una pieza merece
publicarse.

Principio UNIVERSAL (todos los tipos de contenido): un texto solo se publica si
demuestra conocimiento CONCRETO y de PRIMERA MANO, con datos específicos y valor
diferencial. Lo genérico —afirmaciones que valdrían para cualquier banda, disco o
evento— NO se publica. Nada de relleno, redundancia ni frases vacías.

Veredicto:
  - "pass":   listo para publicar.
  - "revise": salvable; se devuelve `tightened_body_md` (mismo texto, sin paja ni
              repeticiones). El llamador publica esa versión tensa.
  - "reject": no llega al listón y NO se puede salvar tensando (lo que falta son
              HECHOS, y no se inventan) → no se publica.

Anti-invención (regla dura del proyecto): el critic SOLO condensa/quita; jamás
añade un dato, una cita o un setlist que no esté ya en el cuerpo.

Consumidores: publicación de posts del blog (`auto_publish_post`,
`materialize_proposals`), generación de páginas SEO, reproceso del banco y
auditoría de lo ya publicado.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from typing import Literal

from app.services import robe_facts
from app.services.openai_chat import openai_chat_kwargs

logger = logging.getLogger(__name__)

# Mínimo de palabras de prosa real para que un post sea publicable. NO se rellena
# para alcanzarlo: si no llega con sustancia, se rechaza (o el admin lo fuerza).
MIN_WORDS = 250
# Una persona con un papel acotado en la historia (quien tocó en un concierto, un
# muralista, una corista) no da para 250 palabras de sustancia, y pedírselas era
# pedir relleno: las fichas del cap. 64 se rechazaban «por cortas» con todo
# verificado. Criterio de David (10-11-2026): una ficha breve vale si todo es concreto.
# Y una noticia breve vale si dice qué, quién, cuándo y dónde con datos exactos: la del
# cuadro «El rey de Extremadura», que David aprobó escrita a mano (20-11-2026), no llega
# a 250 palabras, y la muestra de ese día rechazaba con 58 una noticia correcta solo
# «por quedar por debajo de las 250 palabras».
# 120 y no 150: la del sello de Correos, con todos sus datos y un 82 de nota, se quedaba
# en 139 palabras y salía rechazada solo por el suelo.
MIN_WORDS_POR_TIPO = {"person": 150, "news": 120}


def _min_words(kind: str) -> int:
    return MIN_WORDS_POR_TIPO.get(kind, MIN_WORDS)


def _criterio_desarrollo(kind: str) -> str:
    """El criterio 5 del juez. En una noticia la extensión NO la juzga el modelo.

    Medido el 02-12-2026: «El rey de la baraja» (158 palabras, todos sus datos) sacaba
    reject 58 tres de tres veces, con y sin su artículo, porque el criterio general
    («un post de unas frases no es publicable») mandaba más que la vara de NOTICIA
    BREVE que el mismo prompt le daba unas líneas antes, y le pedía páginas, formato y
    citas que el artículo no traía. Criterio de David ese día: breve vale si es
    concreta; el suelo de palabras lo pone el código (`MIN_WORDS_POR_TIPO`). Lo que sí
    es defecto en una noticia es dejarse lo que el ARTÍCULO trae."""
    if kind == "news":
        return (
            "5. DESARROLLO (NOTICIA): la extensión la controla el sistema, no tú. NO la "
            "penalices por breve ni le pidas lo que su ARTÍCULO no trae (páginas, formato, "
            "citas, antecedentes, valoraciones). SÍ es defecto, y dilo con el dato concreto: "
            "dejarse un dato que el ARTÍCULO (en el material) sí da —fecha exacta, lugar, "
            "quién, cifra—; una fecha relativa ('este viernes', 'ayer', 'la semana pasada') "
            "o un día sin su año cuando el artículo permite saberlo; y contar lo que la "
            "noticia NO dice ('no explica', 'no informa', 'no aclara').\n"
        )
    return (
        "5. DESARROLLO: un post de apenas unas frases, sin desarrollo, NO es "
        f"publicable aunque sea correcto (mínimo ~{_min_words(kind)} palabras de sustancia real). "
        "Si no hay material para desarrollarlo, es 'reject' (jamás se rellena).\n"
    )


# Lo que devuelve `review` cuando NO ha juzgado (sin clave o con el LLM caído). Es un
# `pass` para no parar una publicación por infraestructura, pero no es un juicio: nadie
# debe GUARDARLO como «pasa» (asesor, 02-12-2026), o el día D se fiaría de él.
SIN_JUICIO = ("sin API key, gate omitido", "gate falló, omitido")


def sin_juicio(verdict: "EditorialVerdict") -> bool:
    return any(r in SIN_JUICIO for r in (verdict.reasons or []))

Verdict = Literal["pass", "revise", "reject"]


def _word_count(body_md: str) -> int:
    """Cuenta palabras de PROSA real: quita bloques de código, URLs sueltas
    (vídeos embebidos), sintaxis markdown y encabezados de adorno."""
    import re

    t = body_md or ""
    t = re.sub(r"```.*?```", " ", t, flags=re.DOTALL)       # bloques de código
    t = re.sub(r"^\s*https?://\S+\s*$", " ", t, flags=re.MULTILINE)  # URL sola (embed)
    t = re.sub(r"!?\[([^\]]*)\]\([^)]+\)", r"\1", t)         # links/imágenes → texto
    t = re.sub(r"[#>*_`~|-]", " ", t)                        # adornos markdown
    return len([w for w in t.split() if any(c.isalnum() for c in w)])

# Fórmulas vacías típicas (ejemplos para el critic; no es exhaustivo).
_FILLER_EXAMPLES = (
    "rindió homenaje, conectó con el público, dejó (una) huella (imborrable), "
    "una noche inolvidable, la esencia del rock, su legado perdura, marcó un antes "
    "y un después, hizo vibrar al público, no dejó indiferente, puso el broche de oro"
)

# Qué cuenta como "específico" según el tipo de contenido. Calibra el listón sin
# cambiar el principio (concreción + primera mano + valor diferencial).
_RUBRIC: dict[str, str] = {
    "news": (
        "Noticia/actualidad. Si es la CRÓNICA de un evento ya ocurrido, exige al "
        "menos varios de estos detalles REALES: canciones/temas concretos que "
        "sonaron, palabras o dedicatorias sobre Robe/Extremoduro, otros artistas o "
        "invitados presentes (con nombre), una anécdota o momento concreto. Si es el "
        "ANUNCIO de un evento futuro, exige cuándo/dónde y qué es, y por qué le "
        "importa a un fan (no se le pide setlist). El cartel, solo si está "
        "anunciado: 'aún no se han anunciado los nombres' es un dato CONCRETO y "
        "correcto, nunca motivo de reject. Genérico ('ofrecieron actuaciones', "
        "'rindió homenaje') sin detalles → reject."
    ),
    "spotlight": (
        "Análisis de canción. Exige versos citados textualmente (pocos: como mucho "
        "cuatro en todo el texto; recitar la letra no es analizarla), significado "
        "concreto de la letra, música/contexto del disco. Sin versos ni lectura "
        "propia → reject."
    ),
    "evergreen": (
        "Tema de fondo. Exige ejemplos concretos: canciones/versos citados, hechos, "
        "nombres. Reflexión genérica sin anclas → reject."
    ),
    "anniversary": (
        "Efeméride de Robe. Exige hechos biográficos concretos y datados, no "
        "loas genéricas."
    ),
    "album-anniversary": (
        "Aniversario de disco. Exige canciones clave, contexto de grabación, sello, "
        "sonido, lugar en la trayectoria. Sin concreción → reject."
    ),
    # No a todos se les pide discografía: a un muralista le quitaba puntos por no
    # tener discos (10-11-2026). Lo que se exige es su obra o su papel, con nombre.
    "person": ("Persona: su obra o su papel con NOMBRE (discos y proyectos si es músico; "
               "obras si es artista; cargos si es figura pública), hechos datados y relación "
               "real con Robe. Una ficha breve es válida si todo lo que dice es concreto: no "
               "se penaliza que alguien con un papel acotado no tenga trayectoria larga."),
    "band": "Banda: historia, miembros, discos célebres con nombre, vínculo real con Robe/Extremoduro.",
    "album": "Disco: canciones clave, grabación, sonido, contexto. Sin concreción → reject.",
    "song": "Canción: versos citados, significado, música, lugar en el disco.",
    "theme": "Tema/concepto: versos citados que lo encarnan + cómo lo trabaja Robe.",
    "place": "Lugar: relación REAL y concreta con Robe/Extremoduro (canciones, hechos), no contexto turístico.",
    "concept": "Concepto: ejemplos concretos en la obra, versos, hechos.",
}


@dataclass
class EditorialVerdict:
    verdict: Verdict
    score: int                       # 0-100 (cuánto merece leerse un fan)
    reasons: list[str] = field(default_factory=list)
    tightened_body_md: str | None = None


def _rubric_for(kind: str) -> str:
    return _RUBRIC.get(kind, "Contenido general: exige hechos concretos, nombres y datos; nada genérico.")


_DISCOGRAFIA_CACHE: str | None = None


def discografia_real() -> str:
    """La discografía de Extremoduro y Robe desde la BD, para el juez. Sin ella, el
    18-11-2026 rechazó la efeméride del 10-12 por «omitir La voz de los sueños (2024)»,
    un disco que no existe: su contexto le pide no dejarse discos posteriores y él
    rellenaba la lista de memoria."""
    global _DISCOGRAFIA_CACHE
    if _DISCOGRAFIA_CACHE is not None:
        return _DISCOGRAFIA_CACHE
    try:
        from app.db.session import SessionLocal

        db = SessionLocal()
        try:
            obra = robe_facts.discography(db)
        finally:
            db.close()
    except Exception:  # noqa: BLE001 — sin BD, sin lista (no se inventa)
        return ""
    if not obra:
        return ""
    _DISCOGRAFIA_CACHE = (
        "DISCOGRAFÍA DE EXTREMODURO Y ROBE QUE CONSTA (de la base de datos): no exijas ni "
        "reproches la ausencia de ningún disco de Extremoduro o de Robe que no esté en esta "
        "lista (los discos de otros artistas son menciones legítimas): "
        + "; ".join(f"{x.title} ({x.year}, {'Robe' if x.artist_slug == 'robe' else 'Extremoduro'}"
                    f", {x.kind})" for x in obra) + ".\n")
    return _DISCOGRAFIA_CACHE


def foco_persona(subject: str) -> str:
    """El oficio REAL de la persona, para que la rúbrica `person` se aplique a lo que
    hace: la obra de un muralista, los discos de un bajista, los cargos de un
    alcalde. Vacío si no se encuentra (la rúbrica genérica sigue valiendo)."""
    try:
        from sqlalchemy import func, or_

        from app.db.models import Person
        from app.db.session import SessionLocal
        from app.services.person_jsonld import papeles

        nombre = (subject or "").strip().lower()
        if not nombre:
            return ""
        db = SessionLocal()
        try:
            p = (db.query(Person)
                 .filter(or_(func.lower(Person.stage_name) == nombre,
                             func.lower(Person.full_name) == nombre)).first())
            lista = papeles(db, p) if p else []
        finally:
            db.close()
    except Exception:  # noqa: BLE001 — sin BD, rúbrica genérica
        return ""
    if not lista:
        return ""
    return ("Lo que consta de su papel: " + "; ".join(lista[:6]) + ". Juzga su obra según "
            "ESE papel: no le pidas discos si no es músico ni trayectoria larga si su papel "
            "fue acotado.")


# Medido el 18-12-2026: en 4 de 16 juicios de análisis de canción el JSON llegaba cortado
# («Unterminated string» hacia el carácter 800-1100). El modelo razona y, si además
# devuelve el texto tensado entero, no le llega el presupuesto. Era un «juez caído» que
# dejaba la pieza sin veredicto; con más presupuesto, el segundo intento juzga.
PRESUPUESTO_JUEZ = (3500, 8000)


def _juzgar_json(key: str, sys: str, user: str) -> dict:
    from openai import OpenAI

    client = OpenAI(api_key=key)
    for i, tope in enumerate(PRESUPUESTO_JUEZ):
        resp = client.chat.completions.create(
            messages=[{"role": "system", "content": sys}, {"role": "user", "content": user}],
            response_format={"type": "json_object"},
            **openai_chat_kwargs("chat", temperature=0.2, max_completion_tokens=tope),
        )
        try:
            return json.loads(resp.choices[0].message.content or "{}")
        except json.JSONDecodeError as exc:
            if i == len(PRESUPUESTO_JUEZ) - 1:
                raise
            logger.info("[editorial_review] JSON cortado (%s, fin: %s): se reintenta con %d",
                        exc, resp.choices[0].finish_reason, PRESUPUESTO_JUEZ[i + 1])
    return {}


def review(
    body_md: str,
    *,
    kind: str,
    subject: str,
    focus: str = "",
    material: str | None = None,
    event_when: str | None = None,  # 'past' | 'future' | None (pista para news)
    allowed_terms: set[str] | None = None,  # nombres propios que pueden repetirse
    spotlight: str | None = None,  # el texto AÑADIDO, para que no se juzgue a ciegas
    repeats_per_1000: float | None = None,  # presupuesto de repetición relativo
    no_consta: str = "",  # lo que se buscó y no está en ninguna fuente (piece_checklist)
    letra: str = "",  # la letra entera de la canción, en un análisis de canción
) -> EditorialVerdict:
    """Juzga el rigor de una pieza. Degrada a `pass` si no hay API key o el LLM
    falla (no bloquea la publicación por un fallo de infraestructura; el resto de
    gates siguen actuando)."""
    body = (body_md or "").strip()
    if not body:
        return EditorialVerdict("reject", 0, ["cuerpo vacío"], None)
    if kind == "person" and not focus:
        focus = foco_persona(subject)

    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        return EditorialVerdict("pass", 100, ["sin API key, gate omitido"], None)

    when_line = ""
    if event_when == "past":
        when_line = "Es la CRÓNICA de un evento que YA ocurrió: aplica la vara de crónica (setlist, citas, asistentes, anécdotas).\n"
    elif event_when == "future":
        when_line = (
            "Es el ANUNCIO de un evento FUTURO: vara MÁS LENIENTE. Si indica de forma "
            "CONCRETA cuándo + dónde + qué (y quién toca, si está anunciado), es ÚTIL "
            "para un fan que quiera ir → 'pass' (o 'revise' si hay paja). NO exijas "
            "setlist, ni 'por qué es relevante', ni un cartel que no se ha anunciado: "
            "decir que aún no hay nombres es correcto. Solo 'reject' si es vago en "
            "cuándo/dónde.\n"
        )

    if kind == "news":
        # Ni crónica ni anuncio de concierto: un premio, un sello, una publicación, una
        # declaración. La rúbrica solo conocía los dos primeros casos y medía estas
        # noticias con la vara de una crónica (rigor 18-38 en tres de tres, 19-11-2026).
        # Va también cuando el hecho tiene fecha: al sello de Correos, que sale el 23-11,
        # se le reprochaba «no decir dónde se celebra» como a un concierto.
        when_line += (
            "Si NO es un concierto ni un evento con cartel, sino la noticia de un HECHO "
            "(un premio, una emisión, una publicación, un homenaje institucional, una "
            "declaración), la vara es la de una NOTICIA BREVE: si dice con datos EXACTOS "
            "qué ha pasado, quién, cuándo y dónde, y lo sitúa para un fan, es ÚTIL → "
            "'pass' aunque sea corta. NO le exijas setlist, invitados ni anécdotas que la "
            "noticia no tiene. 'reject' solo si es vaga, genérica o rellena con loas.\n"
            # Medido el 23-11-2026 por el camino completo: el juez tomaba por desvío la
            # sección «Otros reconocimientos a Robe», que es el contexto que David pidió
            # (cuadro: 58, 42 y 35 con ella; 72 y 72 la semana anterior con otro reparto).
            "Una sección FINAL de contexto con otros hechos datados del mismo asunto (otros "
            "reconocimientos a Robe, antecedentes) es lo que se le pide a una noticia para "
            "situarla: NO es desvío ni relleno, no tiene que explicar su relación con el "
            "hecho principal y cuenta como desarrollo.\n"
        )

    material_block = ""
    if material:
        material_block = (
            "\nMATERIAL DISPONIBLE (para juzgar si lo genérico es por falta de "
            "material; NO lo uses para añadir nada al texto):\n"
            f"\"\"\"{material[:4000]}\"\"\"\n"
        )

    # La letra entera, en un análisis de canción. Sin ella el juez tumbaba lecturas que
    # están en la letra («la sonrisa y el sueño no aparecen» de «Posado en un nenúfar»,
    # que canta «Y al sonreír me has hecho otra vez soñar»): le llegaban solo los hechos
    # duros, cortados a 4.000 caracteres (18-12-2026). Es lo que el artículo es a una
    # noticia.
    if letra.strip():
        material_block += (
            "\nLETRA DE LA CANCIÓN (para comprobar lo que el artículo dice de ella: un verso, "
            "una imagen o una repetición que estén aquí NO son inventados; NO la uses para "
            "añadir nada al texto):\n"
            f"\"\"\"{letra.strip()[:5000]}\"\"\"\n"
        )

    # Linter léxico determinista (Eje E): pista concreta para el criterio 7, para
    # que el editor no dependa solo de su "olfato" con la repetición.
    _lexical_note = ""
    try:
        from app.services.text_sanitizer import lexical_repetition_report

        _rep = lexical_repetition_report(
            body, allowed=(allowed_terms or {(subject or "").lower()}),
            repeats_per_1000=repeats_per_1000)
        if _rep.has_problems:
            _lexical_note = (
                "AVISO del linter (detección determinista, tenlo MUY en cuenta en los "
                f"criterios 6 y 7): {_rep.summary()}.\n"
            )
    except Exception:  # noqa: BLE001 — nunca romper el gate por el linter
        _lexical_note = ""

    # El texto AÑADIDO, aparte. Sin esto, una ampliación sobre un cuerpo que ya pasa
    # de 9.000 caracteres se juzga a ciegas: lo añadido va al final, cae fuera del
    # corte, y el juez puntúa el mismo prefijo de antes —pero con el aviso del linter
    # empeorado justo por lo que no ha leído—. Penalización sin evidencia.
    # Se enseña DENTRO del contexto, no suelto: el criterio de redundancia compara
    # unas secciones con otras, y una sección aislada siempre parece no redundante.
    _spotlight_block = ""
    if spotlight and spotlight.strip():
        _spotlight_block = (
            "\n\nAMPLIACIÓN QUE SE QUIERE AÑADIR (NO está todavía en el artículo de "
            "arriba: es lo que se le sumaría al final). Juzga el conjunto que "
            "quedaría, y muy en especial si REPITE algo que el artículo ya dice:"
            f"\n\"\"\"{spotlight[:4000]}\"\"\""
        )

    sys = (
        "Eres el editor jefe de Entre Interiores, un sitio sobre Robe y Extremoduro, "
        "y eres DURÍSIMO con la calidad. Solo aprueblas piezas que un fan de "
        "Extremoduro querría leer de verdad: concretas, de primera mano, con datos "
        "específicos y una mirada diferencial. RECHAZAS sin piedad el relleno, la "
        "redundancia y lo genérico. Devuelves SOLO JSON.\n"
        # Sale de `robe_facts`, no escrito a mano: aquí ponía que Extremoduro se
        # disolvió «en 2018» cuando la fuente del propio repo dice 17-12-2019, así
        # que el editor jefe llevaba tiempo juzgando artículos con un dato falso
        # en su contexto. Y antes solo decía «no penalices que lo mencione», que
        # evita el error de tiempo verbal pero no exige contar lo que hay que
        # contar: por eso pasó un recorrido por toda la trayectoria que terminaba
        # en 2021 sin decir que Robe había muerto.
        + robe_facts.anchor_for_editor()
        + "\n" + discografia_real()
    )
    user = (
        f"TIPO: {kind}. PROTAGONISTA: «{subject}».\n"
        f"{when_line}"
        f"QUÉ EXIGE ESTE TIPO: {_rubric_for(kind)}\n"
        + (f"ENFOQUE esperado: {focus}\n" if focus else "")
        # Sin esto el juez pedía el sello de un disco que no consta en ninguna fuente:
        # la pieza no podía pasar sin inventarlo (aniversario de «Destrozares»).
        + (f"{no_consta}\n" if no_consta else "")
        + "\nEvalúa el ARTÍCULO con estos criterios DUROS:\n"
        "1. ESPECIFICIDAD Y PRIMERA MANO: ¿aporta detalles concretos y trazables "
        "(nombres propios, canciones/versos, fechas, citas textuales, cifras, "
        "anécdotas) o son afirmaciones genéricas que valdrían para cualquier "
        "banda/disco/evento? Lo genérico es el peor pecado.\n"
        "2. REDUNDANCIA: ¿repite el mismo hecho o idea en varias secciones con otras "
        "palabras? (p.ej. decir N veces 'banda tributo', 'rindió homenaje').\n"
        f"3. RELLENO: ¿usa fórmulas vacías ({_FILLER_EXAMPLES})?\n"
        "4. VALOR DIFERENCIAL: ¿aporta algo que un fan no encuentre ya en una ficha "
        "o un cartel genérico?\n"
        + _criterio_desarrollo(kind) +
        "6. SOBRE-INTERPRETACIÓN / PSEUDO-ERUDICIÓN: NO vale llamar 'metáfora' o "
        "'símbolo' a lo que es una afirmación DIRECTA (p.ej. una crítica social "
        "explícita no es 'una metáfora poderosa'), ni adornar con lirismo hueco no "
        "trazable a las fuentes/versos. Una lectura floja disfrazada de honda es un "
        "defecto: exige que la interpretación nazca de un detalle real (un verso, "
        "una decisión musical, algo que dijo Robe), no de tópico literario.\n"
        "7. VARIEDAD LÉXICA: penaliza la repetición machacona de una misma palabra "
        "distintiva o muletilla.\n"
        + _lexical_note +
        "\nPuntúa de 0 a 100 (100 = imprescindible y concreto; 0 = paja genérica).\n"
        "Decide el VEREDICTO:\n"
        " - 'pass' si ya está concreto y sin relleno.\n"
        " - 'revise' si tiene sustancia real pero hay redundancia/relleno que QUITAR: "
        "entonces devuelve `tightened_body_md` con el MISMO artículo condensado "
        "(elimina repeticiones y frases vacías, conserva TODOS los datos concretos, "
        "los encabezados útiles, los enlaces markdown y los versos citados). PUEDE "
        "quedar bastante más corto: mejor breve y denso.\n"
        " - 'reject' si es GENÉRICO o le faltan los específicos que exige su tipo: no "
        "se puede salvar tensando porque lo que falta son HECHOS, y NO se inventan. "
        "También 'reject' si tras quitar la paja no quedaría nada que merezca leerse.\n"
        "REGLA DURA: en `tightened_body_md` NUNCA añadas un dato, cita o canción que "
        "no esté ya en el artículo. Solo se quita y se condensa.\n\n"
        "Devuelve SOLO JSON: {\"score\": int, \"verdict\": \"pass|revise|reject\", "
        "\"reasons\": [\"...\"], \"tightened_body_md\": <texto o null>}.\n"
        f"{material_block}\n"
        f"ARTÍCULO:\n\"\"\"{body[:9000]}\"\"\""
        f"{_spotlight_block}"
    )

    try:
        data = _juzgar_json(key, sys, user)
    except Exception as exc:  # noqa: BLE001 — no bloquear por fallo del gate
        logger.warning("[editorial_review] falló: %s", exc)
        return EditorialVerdict("pass", 100, ["gate falló, omitido"], None)

    score = int(data.get("score") or 0)
    verdict = data.get("verdict")
    reasons = [str(r) for r in (data.get("reasons") or []) if r][:6]
    tightened = data.get("tightened_body_md")
    tightened = tightened.strip() if isinstance(tightened, str) else None

    if verdict not in ("pass", "revise", "reject"):
        # Sin veredicto fiable: decide por score.
        verdict = "pass" if score >= 70 else "reject"

    if verdict == "revise":
        if not tightened or len(tightened) < max(200, int(len(body) * 0.2)):
            # Falta la versión tensa. Antes esto era `reject` directo, y resultó ser
            # la mayor fuente de rechazos FALSOS: 'revise' significa que el editor le
            # ve sustancia y solo quiere condensar, así que rechazar porque el LLM se
            # dejó un campo es castigar un fallo de formato como si fuera de calidad.
            # Medido sobre un mismo post (85/100, «específico, aporta ejemplos
            # concretos»): 3 pasadas → revise, reject, reject, según viniera o no el
            # campo. El veredicto no puede depender de eso.
            # Desempata el score con el mismo umbral que ya usa el fallback de
            # arriba: con nota de sobra se publica el original; sin ella, reject.
            if score >= 70:
                verdict, tightened = "pass", None
                reasons = (reasons or []) + [
                    "sin versión condensada del editor; se mantiene el original "
                    f"(rigor {score}/100)"
                ]
            else:
                verdict, tightened = "reject", None
        else:
            from app.services.text_sanitizer import strip_ai_tells
            tightened = strip_ai_tells(tightened) or tightened

    # SUELO DE LONGITUD: el texto que se publicaría (tensado si revise, original
    # si pass) debe tener ≥ MIN_WORDS palabras de prosa real. Si no llega, no es
    # publicable (sin rellenar): reject. No aplica a 'reject' (ya fuera).
    if verdict in ("pass", "revise"):
        final_body = tightened if verdict == "revise" else body
        words = _word_count(final_body)
        minimo = _min_words(kind)
        if words < minimo:
            if verdict == "revise" and _word_count(body) >= minimo:
                # El ORIGINAL sí llega al suelo y es la TIJERA la que se ha pasado.
                # Antes esto era `reject`, y castigaba al editor por hacer bien su
                # trabajo: un post de 256 palabras condensado a 188/242/246 salía
                # rechazado 3 de 3 veces «por falta de material», teniendo un 85/100
                # y material de sobra. Cuanto mejor condensaba, más seguro el
                # rechazo. Se publica el original, que ya cumple.
                verdict, tightened = "pass", None
                reasons = (reasons or []) + [
                    f"la versión condensada se quedaba en {words} palabras (< "
                    f"{minimo}): se mantiene el original, que sí llega"
                ]
            else:
                verdict, tightened = "reject", None
                reasons = (reasons or []) + [
                    f"demasiado corto ({words} palabras < {minimo}); "
                    "sin material para ampliarlo con sustancia"
                ]

    return EditorialVerdict(
        verdict=verdict,  # type: ignore[arg-type]
        score=score,
        reasons=reasons,
        tightened_body_md=tightened if verdict == "revise" else None,
    )
