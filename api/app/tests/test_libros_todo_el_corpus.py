"""Los libros, enteros y en todos los caminos que escriben (David, 12-12-2026).

Las biografías (De profundis y Talento innato) son contexto verificado: se afirman sin
nombrarse. La novela de Robe llega también al blog, siempre rotulada como ficción y fuera
de lo que ve el verificador. Y se marca qué es de Robe y qué cuenta el autor."""
from __future__ import annotations

from app.services import consult
from app.services import corpus_for_queries as cfq
from app.services import source_guard as sg


def test_talento_innato_se_afirma_pero_no_es_la_autorizada():
    assert cfq.es_obra_autorizada("book", "Talento innato · Los primeros años")
    assert cfq.es_obra_autorizada("book", "De profundis · Agila")
    assert not cfq.es_biografia_autorizada("book", "Talento innato · Los primeros años")
    assert cfq.es_biografia_autorizada("book", "De profundis · Agila")
    assert not cfq.es_obra_autorizada("book", "Otro libro · Capítulo")


def test_el_blog_afirma_las_biografias_y_aparta_la_novela():
    bloque = cfq.bloque_material([
        {"kind": "book", "title": "Talento innato · Agila", "fragmento": "Grabaron en Iñaki.",
         "consulta": "agila"},
        {"kind": "robe_prose", "title": "El viaje íntimo de la locura", "consulta": "locura",
         "fragmento": "El protagonista huye al monte."},
        {"kind": "book", "title": "Un blog cualquiera", "fragmento": "Opinión ajena.",
         "consulta": "agila"},
    ])
    afirmable = cfq.parte_afirmable(bloque)
    assert "Grabaron en Iñaki." in afirmable
    assert "lo dijo él" in afirmable  # qué es de Robe y qué cuenta el autor
    assert "huye al monte" in bloque and "huye al monte" not in afirmable
    assert "FICCIÓN" in bloque
    assert "Opinión ajena." not in afirmable


def test_una_cita_sin_medio_no_se_inventa_el_medio():
    bloque = cfq.bloque_material([{"kind": "robe_interview", "title": "Robe",
                                   "fragmento": "No hago canciones para niños."}])
    assert "sin medio conocido" in bloque
    assert "No hago canciones para niños." in cfq.parte_afirmable(bloque)


def test_la_novela_tiene_atribucion_y_no_se_descarta():
    assert cfq.atribucion({"kind": "robe_prose", "author": "Robe"})


def test_talento_innato_no_se_nombra_pero_la_expresion_si_vale():
    for frase in ("Como cuenta el libro «Talento innato», grabaron en Iñaki.",
                  "Jesús Casañas cuenta que grabaron en Iñaki.",
                  "En *Talento innato* se cuenta que grabaron en Iñaki."):
        assert sg.fuentes_nombradas(frase), frase
    assert sg.fuentes_nombradas("Robe tenía un talento innato para la melodía.") == []


def test_el_consultorio_no_llama_autorizada_a_la_otra_biografia(monkeypatch):
    import app.services.retrieval as retrieval

    monkeypatch.setattr(retrieval, "search_interpretations_passages", lambda db, v, k=3: [
        {"kind": "book", "title": "Talento innato · Agila", "fragmento": "Grabaron en Iñaki."},
        {"kind": "book", "title": "De profundis · Agila", "fragmento": "Grabaron en Iñaki."},
    ])
    tipos = [p.tipo for p in consult._corpus_passages(None, [0.0], k=2)]
    assert tipos == ["biografia", "biografia_autorizada"]
