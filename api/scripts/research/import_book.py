"""Mete el texto ÍNTEGRO de un libro (epub) en el corpus vectorizado.

Hasta el 09-12-2026 los libros del corpus eran resúmenes: las fuentes `libro` de
`data/reference_sources.yaml` son «extractos parafraseados» sacados de la web, y
cuando hubo que citar lo que dice *De profundis* de una canción concreta no había
nada literal. Este script lee el epub y guarda cada SECCIÓN del libro como una
`InterpretationSource` de `kind="book"`.

Por qué por secciones y no el libro entero en una fila:

- `fetch_sources_for_entity` y los fetchers de canción/disco devuelven los primeros
  2.000-3.000 caracteres de cada fuente: con una fila de 700.000, cualquier entidad
  nombrada en el libro recibiría siempre su arranque.
- `search_interpretations_passages` da UN pasaje por fuente.
- Las canciones se vinculan por fuente: el libro entero se vincularía a casi todas.

Las canciones se vinculan solo cuando el libro las CITA entre «» y el título casa
entero con el catálogo. Sobre la prosa, «Salir», «Puta» o «Sucede» casan con
palabras corrientes (el propio libro escribe «Sucede, no obstante…»).

`kind="book"` es FONDO: el análisis de un tercero orienta, no se cita y un dato que
solo esté aquí no se afirma (ver «La voz es nuestra» en el CLAUDE.md). El texto vive
solo en la BD: **el repo es público y el libro no entra en él**, ni el epub ni
extractos. El epub se copia al contenedor, se importa y se borra.

La biografía autorizada (`corpus_for_queries.OBRAS_AUTORIZADAS`) es la excepción:
lo que cuenta se AFIRMA en nuestra voz, pero tampoco se nombra ni se cita.

Un libro DE Robe (su novela) entra con `--kind robe_prose`: va a `robe_voice_v1` con
`embed_robe_voice`, que alimenta el consultorio y «Como lo diría Robe». Es ficción: los
caminos que escriben fichas y posts no la ven como «lo que dijo Robe» (ver
`retrieval.search_robe_voice`).

Un libro en papel entra igual con `--texto` (fotos o PDF → `ocr_vision.swift` →
`libro_a_texto.py` en la Mac, revisado a mano). Mismo troceo y misma integridad.

Uso (en prod, con el epub copiado al contenedor):
    python -m scripts.research.import_book --epub /tmp/libro.epub --slug de-profundis \
        --titulo "De profundis" --autor "Javier Menéndez Flores" --anio 2013 --dry-run
    ...y después sin --dry-run. Luego:
    python -m scripts.research.embed_interpretations --only-missing --kinds book
"""
from __future__ import annotations

import argparse
import posixpath
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from html.parser import HTMLParser

KIND = "book"
KINDS = ("book", "robe_prose")
URL_BASE = "https://entreinteriores.com/_ref/{slug}/texto"
MAX_CHARS = 8000
# Lo que no es el libro: portada, créditos de la edición, índice, dedicatoria y la
# solapa del autor. Se reconocen por el nombre del fichero del epub.
SALTAR_POR_DEFECTO = ("cubierta", "sinopsis", "titulo", "info", "toc", "dedicatoria", "autor")

_BLOQUES = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote", "pre"}


@dataclass
class Bloque:
    tag: str  # p | h1 | h2 | h3 ...
    texto: str


@dataclass
class Seccion:
    capitulo: str
    apartado: str  # h2 · h3 que la abre ("" si es el arranque del capítulo)
    parte: int
    parrafos: list[str] = field(default_factory=list)

    @property
    def texto(self) -> str:
        return "\n\n".join(self.parrafos)


class _Lector(HTMLParser):
    """Bloques de texto de un xhtml, en orden. Lo que quede fuera de un bloque
    (texto suelto en un div) también se recoge, para que la comprobación de
    integridad no lo pierda."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.bloques: list[Bloque] = []
        self.texto_total: list[str] = []
        self._pila: list[str] = []
        self._buf: list[str] = []
        self._en_head = False
        self._en_title = False
        self.titulo_doc = ""  # el <title> del xhtml: nombra la sección que no lleva encabezado

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._en_title = True
        if tag == "head":
            self._en_head = True
        if tag in _BLOQUES:
            self._cerrar("p")
            self._pila.append(tag)
        elif tag == "br":
            self._buf.append(" ")

    def handle_endtag(self, tag):
        if tag == "title":
            self._en_title = False
        if tag == "head":
            self._en_head = False
        if tag in _BLOQUES and self._pila:
            self._cerrar(self._pila.pop())

    def handle_data(self, data):
        if self._en_title:
            self.titulo_doc += data
        if self._en_head:
            return
        self._buf.append(data)
        # Los encabezados viajan en el título de cada sección, no en su texto.
        if not any(t.startswith("h") for t in self._pila):
            self.texto_total.append(data)

    def _cerrar(self, tag: str) -> None:
        texto = re.sub(r"\s+", " ", "".join(self._buf)).strip()
        self._buf = []
        if texto:
            self.bloques.append(Bloque(tag if tag.startswith("h") else "p", texto))

    def close(self):
        super().close()
        self._cerrar("p")


def _orden_de_lectura(z: zipfile.ZipFile) -> list[str]:
    """Rutas de los xhtml en el orden del spine del OPF."""
    opf_path = next(n for n in z.namelist() if n.endswith(".opf"))
    opf = z.read(opf_path).decode("utf-8", "ignore")
    base = posixpath.dirname(opf_path)
    hrefs = {}
    for m in re.finditer(r"<item\b[^>]*>", opf):
        item = m.group(0)
        id_ = re.search(r'\bid="([^"]+)"', item)
        href = re.search(r'\bhref="([^"]+)"', item)
        if id_ and href:
            hrefs[id_.group(1)] = posixpath.normpath(posixpath.join(base, href.group(1)))
    return [hrefs[i] for i in re.findall(r'<itemref\b[^>]*\bidref="([^"]+)"', opf) if i in hrefs]


def leer_epub(ruta: str, saltar: tuple[str, ...] = SALTAR_POR_DEFECTO,
              ) -> list[tuple[str, list[Bloque], str]]:
    """[(fichero, bloques, texto_total)] de cada documento del libro, en orden."""
    out = []
    with zipfile.ZipFile(ruta) as z:
        for nombre in _orden_de_lectura(z):
            raiz = posixpath.splitext(posixpath.basename(nombre))[0].lower()
            if raiz in saltar:
                continue
            lector = _Lector()
            lector.feed(z.read(nombre).decode("utf-8", "ignore"))
            lector.close()
            bloques = lector.bloques
            titulo = re.sub(r"\s+", " ", lector.titulo_doc).strip()
            if titulo and bloques and not any(b.tag.startswith("h") for b in bloques):
                bloques = [Bloque("h1", titulo), *bloques]
            out.append((nombre, bloques, "".join(lector.texto_total)))
    return out


def leer_texto(ruta: str) -> list[tuple[str, list[Bloque], str]]:
    """Un libro en texto plano (el de `libro_a_texto.py`, revisado a mano): párrafos
    separados por una línea en blanco, «# » abre capítulo y «## » / «### » apartado.
    Devuelve lo mismo que `leer_epub`, como un único documento."""
    with open(ruta, encoding="utf-8") as f:
        crudo = f.read()
    bloques: list[Bloque] = []
    total: list[str] = []
    for trozo in re.split(r"\n\s*\n", crudo):
        texto = re.sub(r"\s+", " ", trozo).strip()
        if not texto:
            continue
        m = re.match(r"^(#{1,3})\s+(.+)$", texto)
        if m:
            bloques.append(Bloque(f"h{len(m.group(1))}", m.group(2).strip()))
        else:
            bloques.append(Bloque("p", texto))
            total.append(texto)
    return [(ruta, bloques, "".join(total))]


def trocear(documentos: list[tuple[str, list[Bloque], str]], max_chars: int = MAX_CHARS,
            ) -> list[Seccion]:
    """Una sección por cada h2/h3; si pasa de `max_chars`, se parte por párrafos.

    El título del h1 es el capítulo y viaja como cabecera de cada sección. Ningún
    párrafo se parte por la mitad, así que una parte puede pasarse del tope si un
    solo párrafo ya lo hace.
    """
    secciones: list[Seccion] = []
    # Un documento que es solo un h1 («PRIMERA PARTE») titula los capítulos que le siguen: sin
    # esto, la novela tenía tres «CAPÍTULO PRIMERO» sin decir de qué parte.
    heredado = ""
    for _nombre, bloques, _ in documentos:
        capitulo, h2, h3 = heredado, "", ""
        if bloques and all(b.tag == "h1" for b in bloques):
            heredado = " · ".join(b.texto for b in bloques)
            continue
        if any(b.tag == "h1" for b in bloques):
            heredado = ""  # un capítulo con título propio (el epílogo) cierra la parte
        actual: Seccion | None = None
        for b in bloques:
            if b.tag == "h1":
                capitulo, h2, h3 = b.texto, "", ""
                actual = None
                continue
            if b.tag == "h2":
                h2, h3 = b.texto, ""
                actual = None
                continue
            if b.tag in ("h3", "h4", "h5", "h6"):
                h3 = b.texto
                actual = None
                continue
            if actual is None or (actual.parrafos
                                  and len(actual.texto) + len(b.texto) + 2 > max_chars):
                parte = 1 if actual is None else actual.parte + 1
                actual = Seccion(capitulo=capitulo, apartado=" · ".join(x for x in (h2, h3) if x),
                                 parte=parte)
                secciones.append(actual)
            actual.parrafos.append(b.texto)
    return [s for s in secciones if s.parrafos]


def _sin_espacios(s: str) -> str:
    return re.sub(r"\s+", "", s)


def comprobar_integridad(documentos, secciones: list[Seccion]) -> None:
    """Aborta si algo del libro no ha llegado a las secciones.

    Se compara el texto completo de los documentos (salvo los encabezados, que
    viajan en el título de cada sección) con la concatenación de las secciones,
    sin espacios: un párrafo perdido, un texto suelto fuera de un `<p>` o un
    documento que no se leyó lo hacen saltar.
    """
    esperado = "".join(_sin_espacios(total) for _n, _b, total in documentos)
    obtenido = "".join(_sin_espacios(s.texto) for s in secciones)
    if esperado != obtenido:
        raise SystemExit(
            f"integridad: el texto troceado ({len(obtenido)} car.) no es el del epub "
            f"({len(esperado)} car.). No se importa nada.")
    vacias = [s for s in secciones if not s.texto.strip()]
    if vacias:
        raise SystemExit(f"integridad: {len(vacias)} secciones vacías. No se importa nada.")


def _base_titulo(s: str) -> str:
    """Título comparable: sin tildes, minúsculas, sin paréntesis final ni signos de
    los extremos («¡Qué sonrisa tan rara!» = «Qué sonrisa tan rara», «Si te vas…»)."""
    s = unicodedata.normalize("NFD", s)
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn").lower()
    s = re.sub(r"\s*\([^()]*\)\s*$", "", s.strip())
    s = re.sub(r"^[\s¡¿\"'.…]+|[\s!?\"'.,;:…]+$", "", s)
    return re.sub(r"\s+", " ", s)


_ENTRECOMILLADO = re.compile(r"«([^«»]{1,80})»")


def canciones_citadas(texto: str, titulos: list[tuple[int, str]]) -> list[int]:
    """song_ids cuyo título aparece ENTERO entre «» en el texto.

    Un verso entre comillas no vincula aunque contenga un título («meterme mil
    rayas, salir…»): tiene que ser el título, nada más.
    """
    citados = {_base_titulo(m.group(1)) for m in _ENTRECOMILLADO.finditer(texto)}
    citados.discard("")
    return sorted({sid for sid, titulo in titulos
                   if len(_base_titulo(titulo)) >= 3 and _base_titulo(titulo) in citados})


def _slug(s: str, n: int = 50) -> str:
    s = unicodedata.normalize("NFD", s)
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn").lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:n].strip("-") or "seccion"


def filas(secciones: list[Seccion], *, slug: str, titulo_libro: str,
          titulos: list[tuple[int, str]]) -> list[dict]:
    """Lo que se guarda por sección. La url lleva el orden (NNN) y el apartado,
    así que re-importar el mismo epub da las mismas urls."""
    base = URL_BASE.format(slug=slug)
    out = []
    for i, s in enumerate(secciones, start=1):
        cabecera = " · ".join(x for x in (s.capitulo, s.apartado) if x)
        parte = f" ({s.parte})" if s.parte > 1 else ""
        title = f"{titulo_libro} · {cabecera}{parte}"[:512]
        out.append({
            "url": f"{base}#{i:03d}-{_slug((s.apartado or s.capitulo).split(' · ')[-1])}",
            "title": title,
            # La cabecera va dentro del texto: es lo que dice de qué parte del libro
            # sale el pasaje cuando se recupera por parecido.
            "content_raw": f"{title}\n\n{s.texto}",
            "song_ids": canciones_citadas(s.texto, titulos),
        })
    return out


def _borrar_puntos(source_ids: list[int], kind: str = KIND) -> None:
    """Quita de Qdrant los trozos de estas fuentes. `embed_interpretations` no
    borra nunca: si una sección se acorta o desaparece, sus trozos viejos se
    quedarían respondiendo con un texto que ya no está."""
    if not source_ids:
        return
    from qdrant_client import QdrantClient
    from qdrant_client.http.models import FieldCondition, Filter, FilterSelector, MatchAny

    from app.config import get_settings
    from scripts.research.embed_interpretations import COLLECTION
    from scripts.research.embed_robe_voice import COLLECTION as VOZ

    qdrant = QdrantClient(url=get_settings().qdrant_url)
    qdrant.delete(collection_name=VOZ if kind == "robe_prose" else COLLECTION, points_selector=FilterSelector(filter=Filter(
        must=[FieldCondition(key="source_id", match=MatchAny(any=source_ids))])))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    origen = ap.add_mutually_exclusive_group(required=True)
    origen.add_argument("--epub")
    origen.add_argument("--texto", help="texto plano de libro_a_texto.py (libros en papel)")
    ap.add_argument("--slug", required=True, help="p.ej. de-profundis")
    ap.add_argument("--titulo", required=True, help="título corto del libro")
    ap.add_argument("--autor", required=True)
    ap.add_argument("--anio", type=int, required=True, help="año de la edición del epub")
    ap.add_argument("--kind", choices=KINDS, default=KIND,
                    help="book (de un tercero, FONDO) o robe_prose (escrito por Robe)")
    ap.add_argument("--max-chars", type=int, default=MAX_CHARS)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    from sqlalchemy import delete, select

    from app.db.models import InterpretationSource, Song
    from scripts.research.common import clean_text, get_session, log, upsert_source

    documentos = leer_epub(args.epub) if args.epub else leer_texto(args.texto)
    secciones = trocear(documentos, args.max_chars)
    comprobar_integridad(documentos, secciones)
    total = sum(len(s.texto) for s in secciones)
    log(f"{len(documentos)} documentos · {len(secciones)} secciones · {total} caracteres", "ok")

    with get_session() as db:
        titulos = [(s.id, s.title) for s in db.query(Song).all()]
        nuevas = filas(secciones, slug=args.slug, titulo_libro=args.titulo, titulos=titulos)
        por_id = {sid: t for sid, t in titulos}
        for f in nuevas:
            canciones = ", ".join(sorted({por_id[i] for i in f["song_ids"]}))[:120]
            log(f"  {f['url'].rsplit('#', 1)[1]:<58} {len(f['content_raw']):>6} car."
                f"{'  · ' + canciones if canciones else ''}")
        base = URL_BASE.format(slug=args.slug) + "#%"
        previas = {r.url: (r.id, r.content_clean) for r in db.execute(
            select(InterpretationSource.url, InterpretationSource.id,
                   InterpretationSource.content_clean)
            .where(InterpretationSource.kind == args.kind, InterpretationSource.url.like(base)))}
        urls_nuevas = {f["url"] for f in nuevas}
        sobran = [sid for url, (sid, _) in previas.items() if url not in urls_nuevas]
        cambian = [previas[f["url"]][0] for f in nuevas if f["url"] in previas
                   and previas[f["url"]][1] != clean_text(f["content_raw"])]
        log(f"ya había {len(previas)} · cambian {len(cambian)} · sobran {len(sobran)}")
        if args.dry_run:
            log("DRY-RUN: no se escribe nada", "warn")
            db.rollback()
            return

        _borrar_puntos(sobran + cambian, args.kind)
        if sobran:
            db.execute(delete(InterpretationSource).where(InterpretationSource.id.in_(sobran)))
        publicado = datetime(args.anio, 1, 1, tzinfo=UTC)
        for f in nuevas:
            upsert_source(
                db, kind=args.kind, url=f["url"], title=f["title"], author=args.autor,
                published_at=publicado, content_raw=f["content_raw"],
                content_clean=clean_text(f["content_raw"]),
                # [] y no None: «procesada, sin canciones citadas». None dejaría que
                # `link_sources_to_songs` la volviera a vincular por la prosa.
                # La novela no se vincula a canciones: los fetchers por canción la leerían como fuente.
                referenced_song_ids=f["song_ids"] if args.kind == "book" else [],
                quality_score=0.85, for_seo_only=True)
    siguiente = ("embed_robe_voice --kinds robe_prose" if args.kind == "robe_prose"
                 else f"embed_interpretations --only-missing --kinds {args.kind}")
    log(f"{len(nuevas)} secciones guardadas. Falta: {siguiente}", "ok")


if __name__ == "__main__":
    main()
