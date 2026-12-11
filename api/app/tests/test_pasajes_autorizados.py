"""La biografía autorizada llega al juez del análisis de canción (11-12-2026)."""
from __future__ import annotations

import pytest
from sqlalchemy import ARRAY as SA_ARRAY
from sqlalchemy import JSON, MetaData, Text, create_engine
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import Session

from app.db.models import InterpretationSource
from app.services.corpus_for_queries import pasajes_autorizados


@pytest.fixture
def db():
    md = MetaData()
    t = InterpretationSource.__table__.to_metadata(md)
    for col in t.columns:
        if isinstance(col.type, (JSONB, ARRAY, SA_ARRAY)):
            col.type = JSON()
        elif isinstance(col.type, TSVECTOR):
            col.type = Text()
        sd = col.server_default
        if sd is not None and "::" in str(getattr(sd, "arg", "")):
            col.server_default = None
    t.foreign_keys.clear()
    for c in t.columns:
        c.foreign_keys.clear()
    t.constraints = {c for c in t.constraints
                     if not c.__class__.__name__.startswith("ForeignKey")}
    t.indexes.clear()
    engine = create_engine("sqlite://")
    md.create_all(engine)
    with Session(engine) as s:
        yield s


def _fuente(db, kind, title, texto):
    db.execute(InterpretationSource.__table__.insert().values(
        kind=kind, title=title, url=f"https://x/{title}", content_raw=texto,
        content_clean=texto))


def test_solo_la_obra_autorizada_y_alrededor_del_titulo(db):
    _fuente(db, "book", "De profundis · Yo, minoría absoluta",
            "Relleno " * 200 + "En «Menamoro» Batiz puso el slide y Javi Isasi la trompeta."
            + " Más relleno" * 200)
    _fuente(db, "book", "Otro libro · capítulo", "En «Menamoro» tocó otro músico inventado.")
    _fuente(db, "blog", "De profundis en un blog", "Menamoro y un dato de un tercero.")
    out = pasajes_autorizados(db, "Menamoro", ventana=100)
    assert out.startswith("[BIOGRAFÍA AUTORIZADA")
    assert "Javi Isasi la trompeta" in out
    assert "inventado" not in out and "tercero" not in out
    assert len(out) < 400  # el tramo, no la sección entera


def test_un_titulo_cortisimo_no_busca(db):
    _fuente(db, "book", "De profundis · x", "Uno dos tres.")
    assert pasajes_autorizados(db, "Uno") == ""
