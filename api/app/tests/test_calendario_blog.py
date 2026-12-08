"""Tests de la revisión del calendario con días de margen (`calendario_blog`).

El caso que blindan: el 01-12-2026 el blog no publicó porque 11 de las 17 piezas
programadas estaban retenidas desde que se prepararon, y nadie lo supo hasta las 08:00
del día D. Se reutiliza la base SQLite de los tests de la repesca.
"""
from __future__ import annotations

from datetime import timedelta

from app.services.calendario_blog import AVISO_DIAS, correo, revisar
from app.tests.test_blog_backfill import HOY, _prop, db  # noqa: F401 — fixture


def _CON_ARTICULO(_db, _p):  # noqa: N802
    return "El cuerpo del artículo."


def _SIN_ARTICULO(_db, _p):  # noqa: N802
    return ""


def test_una_atemporal_retenida_sale_y_su_dia_lo_tapa_una_que_pasa(db):  # noqa: F811
    retenida = _prop(db, "Nenúfar", dias=2, kind="spotlight", review_verdict="retenida",
                     review_score=34, review_reasons={"bloquea": "rigor", "motivos": ["flojo"]})
    buena = _prop(db, "Buena", dias=12, review_verdict="pasa", review_score=80)
    sin_juzgar = _prop(db, "Sin juzgar", dias=4)

    rev = revisar(db, HOY, articulo_de=_CON_ARTICULO)

    assert retenida.status == "approved" and retenida.scheduled_for is None
    assert buena.scheduled_for == HOY + timedelta(days=2)
    assert sin_juzgar.scheduled_for == HOY + timedelta(days=4)  # no se juega el día
    assert len(rev.desprogramadas) == 1 and len(rev.adelantadas) == 1
    assert rev.avisos == []  # lo arreglado solo no se avisa


def test_una_efemeride_retenida_se_reescribe_una_vez_y_luego_avisa(db):  # noqa: F811
    efe = _prop(db, "Aniversario", dias=2, kind="album-anniversary",
                recommended_date=HOY + timedelta(days=2), review_verdict="retenida",
                review_score=34, review_reasons={"nota": "cambia el titular",
                                                 "bloquea": "rigor", "motivos": ["flojo"]})
    _prop(db, "Otra", dias=1, review_verdict="pasa")

    rev = revisar(db, HOY, articulo_de=_CON_ARTICULO)
    assert efe.scheduled_for == HOY + timedelta(days=2)  # su día no se mueve
    assert efe.body_md is None and efe.review_verdict is None
    assert efe.review_reasons == {"reescrita_auto": HOY.isoformat(),
                                  "nota": "cambia el titular"}
    assert rev.reescritas and not rev.avisos

    # El cron la reescribe y sigue sin pasar: la marca sobrevive al juicio (`con_nota`).
    from app.services.draft_generator import con_nota
    efe.body_md, efe.review_verdict, efe.review_score = "Cuerpo nuevo.", "retenida", 40
    efe.review_reasons = con_nota({"pasa": False, "bloquea": "rigor", "motivos": ["sigue"]},
                                  efe.review_reasons)
    db.commit()

    rev = revisar(db, HOY, articulo_de=_CON_ARTICULO)
    assert efe.body_md == "Cuerpo nuevo."  # no se reescribe dos veces
    assert [a.tipo for a in rev.avisos] == ["efemeride_retenida"]


def test_una_noticia_sin_articulo_se_avisa_con_margen(db):  # noqa: F811
    _prop(db, "Bulo presenta Vértigo", dias=2, kind="news")
    _prop(db, "Lejana sin artículo", dias=AVISO_DIAS + 2, kind="news")
    rev = revisar(db, HOY, articulo_de=_SIN_ARTICULO)
    assert [a.tipo for a in rev.avisos] == ["noticia_sin_articulo"]
    assert "Bulo presenta Vértigo" in rev.avisos[0].texto


def test_sin_nada_publicable_se_avisa(db):  # noqa: F811
    _prop(db, "Retenida", dias=1, review_verdict="retenida")
    rev = revisar(db, HOY, articulo_de=_CON_ARTICULO)
    assert "sin_nada" in [a.tipo for a in rev.avisos]
    asunto, texto = correo(rev, "https://x")
    assert "Fuera del calendario" in texto and "/biblioteca/admin/blog" in texto


def test_dry_run_no_toca_nada(db):  # noqa: F811
    p = _prop(db, "Retenida", dias=1, review_verdict="retenida")
    rev = revisar(db, HOY, articulo_de=_CON_ARTICULO, aplicar=False)
    assert rev.desprogramadas and p.status == "scheduled"


def test_la_firma_no_cambia_si_el_aviso_es_el_mismo(db):  # noqa: F811
    _prop(db, "Noticia", dias=2, kind="news")
    a = revisar(db, HOY, articulo_de=_SIN_ARTICULO).firma()
    b = revisar(db, HOY, articulo_de=_SIN_ARTICULO).firma()
    assert a == b
