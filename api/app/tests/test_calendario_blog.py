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


# --- Noticia caducada y disco repetido (22-12-2026) ---------------------------------

def _hace(dias):
    from datetime import datetime, time

    return datetime.combine(HOY - timedelta(days=dias), time(9, 0))


def test_una_noticia_vieja_sin_evento_se_descarta_y_su_dia_se_tapa(db):  # noqa: F811
    # La #641: entró el 14-12 y salía el 21-12 contando en presente un acto del 10-12.
    vieja = _prop(db, "Plasencia recuerda a Robe", dias=2, kind="news",
                  review_verdict="pasa", created_at=_hace(5))
    buena = _prop(db, "Buena", dias=6, review_verdict="pasa", review_score=80)

    rev = revisar(db, HOY, articulo_de=_CON_ARTICULO)

    assert vieja.status == "discarded" and vieja.scheduled_for is None
    assert vieja.discarded_by == "calendario" and "caducada" in vieja.discard_reason
    assert buena.scheduled_for == HOY + timedelta(days=2)
    assert len(rev.descartadas) == 1 and rev.avisos == []
    _, texto = correo(rev, "https://x")
    assert "Descartada" in texto


def test_una_noticia_reciente_o_con_evento_por_delante_sigue(db):  # noqa: F811
    reciente = _prop(db, "Reciente", dias=2, kind="news", review_verdict="pasa",
                     created_at=_hace(1))
    con_evento = _prop(db, "Concierto en marzo", dias=2, kind="news", review_verdict="pasa",
                       created_at=_hace(20), event_date=HOY + timedelta(days=80))
    forzada = _prop(db, "Forzada", dias=3, kind="news", force_publish=True,
                    created_at=_hace(20))
    revisar(db, HOY, articulo_de=_CON_ARTICULO)
    assert {reciente.status, con_evento.status, forzada.status} == {"scheduled"}


def test_un_evento_ya_pasado_no_salva_a_una_noticia_vieja(db):  # noqa: F811
    p = _prop(db, "Acto del día 10", dias=1, kind="news", review_verdict="pasa",
              created_at=_hace(8), event_date=HOY - timedelta(days=4))
    rev = revisar(db, HOY, articulo_de=_CON_ARTICULO)
    assert p.status == "discarded" and "evento ya pasado" in rev.descartadas[0]


def _post(db, content_key, dias_atras, titulo="Post"):  # noqa: F811
    from datetime import datetime

    from app.db.models import Post

    post = Post(slug=f"p-{content_key}", kind="evergreen", status="published", title=titulo,
                body_md="x", content_key=content_key, entities=[],
                published_at=datetime.combine(HOY - timedelta(days=dias_atras),
                                              datetime.min.time()))
    db.add(post)
    db.commit()
    return post


def test_una_historia_de_un_disco_recien_contado_se_descarta(db, monkeypatch):  # noqa: F811
    # La #578 («Cómo se hizo Se nos lleva el aire») calcaba el post 83, su aniversario.
    from app.services import calendario_blog

    monkeypatch.setattr(calendario_blog, "disco_entero",
                        lambda _db, ck: {"catalogo:album_16:historia": 16,
                                         "album-anniversary:se-nos-lleva-el-aire_2026": 16,
                                         "catalogo:album_11:historia": 11}.get(ck or ""))
    _post(db, "album-anniversary:se-nos-lleva-el-aire_2026", 6, "Se nos lleva el aire")
    calco = _prop(db, "Cómo se hizo Se nos lleva el aire", dias=2,
                  content_key="catalogo:album_16:historia", review_verdict="pasa")
    otro = _prop(db, "Cómo se hizo Material defectuoso", dias=3,
                 content_key="catalogo:album_11:historia", review_verdict="pasa")

    rev = revisar(db, HOY, articulo_de=_CON_ARTICULO)

    assert calco.status == "discarded" and "repite disco" in calco.discard_reason
    assert otro.status == "scheduled"
    assert any("Se nos lleva el aire" in d for d in rev.descartadas)


def test_un_aniversario_que_repite_disco_no_se_descarta_solo(db, monkeypatch):  # noqa: F811
    from app.services import calendario_blog

    monkeypatch.setattr(calendario_blog, "disco_entero", lambda _db, ck: 6 if ck else None)
    _post(db, "catalogo:album_6:historia", 10)
    aniv = _prop(db, "Aniversario de Agila", dias=2, kind="album-anniversary",
                 content_key="album-anniversary:agila_2027", review_verdict="pasa",
                 recommended_date=HOY + timedelta(days=2))
    rev = revisar(db, HOY, articulo_de=_CON_ARTICULO)
    assert aniv.status == "scheduled"
    assert [a.tipo for a in rev.avisos] == ["repetida"]


def test_disco_entero_lee_las_huellas():
    from app.services.calendario_blog import disco_entero

    assert disco_entero(None, "catalogo:album_16:historia") == 16
    assert disco_entero(None, "spotlight:song_90") is None
    assert disco_entero(None, None) is None
