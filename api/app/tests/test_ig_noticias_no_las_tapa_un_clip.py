"""Un clip del día no tapa las noticias del día.

Del 22-11 al 04-12-2026 `prepare_daily` escribió «Ya había posts de noticias para hoy»
9 de 13 días: `propose_clips` (07:50) mete su clip con `day=hoy` y `slot=2`, y la
comprobación de `_enqueue_news` (08:30) contaba cualquier fila del día, fuera del tipo
que fuera.
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.models import InstagramQueueItem, InstagramQueueMedia, VideoClip
from scripts.instagram import prepare_daily as pd


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    InstagramQueueItem.__table__.create(engine)
    InstagramQueueMedia.__table__.create(engine)
    VideoClip.__table__.create(engine)
    with Session(engine) as s:
        yield s


@pytest.fixture()
def seleccion(monkeypatch):
    llamadas = []
    monkeypatch.setattr(pd.topics, "select", lambda db, count: llamadas.append(count) or [])
    return llamadas


def _fila(db, **kw):
    base = dict(day=date.today(), slot=2, position=1, title="x", status="proposed",
                attempts=0, media_type="IMAGE", media_locked=False)
    base.update(kw)
    db.add(InstagramQueueItem(**base))
    db.commit()


@pytest.mark.parametrize("tipo", ["clip", "quote", "ephemeris", "product"])
def test_otro_tipo_del_dia_no_tapa_las_noticias(db, seleccion, tipo):
    _fila(db, content_type=tipo)
    pd._enqueue_news(db, date.today(), prepare=False)
    assert seleccion, f"un {tipo} del día ha tapado las noticias"


def test_las_noticias_del_dia_si_cuentan(db, seleccion):
    _fila(db, content_type="news", slot=1, status="prepared")
    assert pd._enqueue_news(db, date.today(), prepare=False) == 0
    assert seleccion == []


def test_un_post_del_blog_no_es_la_noticia_del_dia(db, seleccion):
    """El blog entra como `content_type='news'` con `blog_post_id`: no es una noticia."""
    _fila(db, content_type="news", slot=1, status="prepared", blog_post_id=7)
    pd._enqueue_news(db, date.today(), prepare=False)
    assert seleccion
