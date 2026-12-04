"""La cola de IG con colchón (04-12-2026): iba «al día» (≈2 creados y ≈2 publicados al
día) porque los clips propuestos se comían el hueco del evergreen y los pozos de
anécdotas y frases de Robe llevaban desde junio agotados."""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.models import InstagramQueueItem, InstagramQueueMedia, VideoClip
from app.services.instagram import config, evergreen
from scripts.instagram import prepare_evergreen as pe


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    InstagramQueueItem.__table__.create(engine)
    InstagramQueueMedia.__table__.create(engine)
    VideoClip.__table__.create(engine)
    with Session(engine) as s:
        yield s


def _en_cola(db, n, **kw):
    for i in range(n):
        base = dict(day=date.today(), slot=2, position=i, content_type="quote",
                    title=f"x{i}", status="prepared", attempts=0, media_type="IMAGE",
                    media_locked=False)
        base.update(kw)
        db.add(InstagramQueueItem(**base))
    db.commit()


def test_el_colchon_es_de_dos_semanas():
    assert config.BACKLOG_THRESHOLD >= 28


def test_los_clips_propuestos_no_se_comen_el_hueco_del_evergreen(db):
    _en_cola(db, 7, content_type="clip", status="proposed", media_type="CLIP")
    _en_cola(db, 3)
    assert pe._hueco_de_goteo(db) == config.BACKLOG_THRESHOLD - 3


def test_un_pozo_agotado_lo_cubren_los_versos(db, monkeypatch):
    def gen(tipo, disponibles):
        def _g(db, n, used):   # como los de verdad: no repite lo usado
            libres = [f"{tipo}:{i}" for i in range(disponibles) if f"{tipo}:{i}" not in used]
            return [{"content_type": tipo, "content_key": k} for k in libres[:n]]
        return _g

    monkeypatch.setattr(evergreen, "_GENERATORS", {
        "quote": gen("quote", 100), "anecdote": gen("anecdote", 0),
        "robe_quote": gen("robe_quote", 1), "product": gen("product", 0),
        "ephemeris": gen("ephemeris", 0)})
    lote = evergreen.generate_batch(db, {"quote": 6, "anecdote": 4, "robe_quote": 3,
                                         "product": 1, "ephemeris": 4})
    tipos = [c["content_type"] for c in lote]
    # 4 anécdotas + 2 frases que no hay → 6 versos más. Producto y efemérides no se relevan.
    assert tipos.count("quote") == 12 and tipos.count("robe_quote") == 1
    assert len({c["content_key"] for c in lote}) == len(lote)
