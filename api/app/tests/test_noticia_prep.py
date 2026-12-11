"""Las noticias se juzgan antes de su día y lo retenido no se queda parado (02-12-2026).

Ese día el blog no publicó nada: «El rey de la baraja» (#564) sacaba reject 58 tres de
tres veces porque el criterio general de «desarrollo» mandaba sobre la vara de noticia
breve; la del Pleno Infantil (#567) traía «este viernes» y «La noticia no explica…»; y
la #574 se descartó para siempre porque Google News falló al resolver su enlace un
segundo después de haberlo resuelto. Nada de eso volvía a intentarse.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.services import noticia_prep
from app.services.blog_gates import JuezCaido, Juicio
from app.services.editorial_review import EditorialVerdict, _criterio_desarrollo, sin_juicio
from app.tests.test_blog_backfill import HOY, _prop, db, gates  # noqa: F401 — fixtures

CUERPO_564 = (
    "En *El rey de la baraja*, publicado por Altamarea el 10 de diciembre, Nava cuenta la "
    "trayectoria de Robe desde sus comienzos, sus años al frente de Extremoduro y su etapa "
    "en solitario. El libro incluye las cartas que Robe envió a la reina y a varios políticos "
    "para pedir financiación para sus discos."
)


# --------------------------------------------------------------------------- #
# El juez: una noticia breve y concreta no cae por breve
# --------------------------------------------------------------------------- #
def test_el_juez_no_pide_desarrollo_a_una_noticia():
    noticia = _criterio_desarrollo("news")
    assert "NO es publicable" not in noticia
    assert "NO la penalices por breve" in noticia
    assert "fecha relativa" in noticia and "no explica" in noticia
    # El resto de piezas conserva su listón (los análisis de canción, David 01-12).
    assert "NO es publicable" in _criterio_desarrollo("evergreen")
    assert "NO es publicable" in _criterio_desarrollo("spotlight")


def test_un_pase_sin_juicio_se_reconoce():
    assert sin_juicio(EditorialVerdict("pass", 100, ["gate falló, omitido"], None))
    assert sin_juicio(EditorialVerdict("pass", 100, ["sin API key, gate omitido"], None))
    assert not sin_juicio(EditorialVerdict("pass", 80, ["concreta"], None))


def test_la_cascada_no_guarda_un_pase_que_no_es_juicio(monkeypatch):
    from app.services import blog_gates, editorial_review

    monkeypatch.setattr(editorial_review, "review",
                        lambda *a, **k: EditorialVerdict("pass", 100, ["gate falló, omitido"],
                                                         None))
    with pytest.raises(JuezCaido):
        blog_gates.cascada_en_seco(None, kind="news", subject="Nacho Nava", title="t",
                                   body_md=CUERPO_564, foco=False, usar_web=False)


# --------------------------------------------------------------------------- #
# El redactor: fechas relativas y confesiones
# --------------------------------------------------------------------------- #
def test_fechas_relativas():
    assert noticia_prep.fechas_relativas(
        "En el Pleno Infantil celebrado en Cáceres este viernes, Carlos propuso…") == [
        "este viernes"]
    assert noticia_prep.fechas_relativas("Lo contó ayer en la radio.") == ["ayer"]
    assert noticia_prep.fechas_relativas("El 20 de noviembre de 2026, en Cáceres.") == []
    # Dentro de una cita es lo que dijo alguien, no una fecha nuestra.
    assert noticia_prep.fechas_relativas("Robe cantó «la semana pasada me fui».") == []


def test_una_noticia_no_cuenta_lo_que_su_articulo_no_dice():
    from app.services.source_guard import quitar_confesiones

    texto = ("Carlos, de 12 años, propuso tres canciones. La noticia no explica la elección "
             "de esos títulos ni informa de que el Ayuntamiento la haya aprobado.")
    limpio, quitadas = quitar_confesiones(texto)
    assert limpio == "Carlos, de 12 años, propuso tres canciones."
    assert len(quitadas) == 1


# --------------------------------------------------------------------------- #
# El artículo: un fallo pasajero se reintenta y no descarta
# --------------------------------------------------------------------------- #
class _SinPegado:
    def execute(self, *_a, **_k):
        return SimpleNamespace(scalar_one_or_none=lambda: None)


def test_el_articulo_se_reintenta_si_el_fallo_es_pasajero(monkeypatch):
    from app.services import article_extract

    respuestas = [article_extract.ArticleFetch(None, article_extract.UNRESOLVED),
                  article_extract.ArticleFetch("Texto del artículo. " * 30, article_extract.OK)]
    monkeypatch.setattr(article_extract, "fetch_article", lambda url: respuestas.pop(0))
    p = SimpleNamespace(id=574, source_url="https://news.google.com/rss/articles/X")
    art = noticia_prep.articulo_de_propuesta(_SinPegado(), p, pausa_s=0)
    assert art.texto.startswith("Texto del artículo") and art.estado == "ok"
    assert noticia_prep.ultimo_estado(574) == "ok"


def test_un_bloqueo_no_se_reintenta(monkeypatch):
    from app.services import article_extract

    llamadas = []
    monkeypatch.setattr(article_extract, "fetch_article",
                        lambda url: llamadas.append(url) or article_extract.ArticleFetch(
                            None, article_extract.BLOCKED, 406))
    p = SimpleNamespace(id=1, source_url="https://www.deia.eus/x")
    art = noticia_prep.articulo_de_propuesta(_SinPegado(), p, pausa_s=0)
    assert art.texto == "" and not art.pasajero and len(llamadas) == 1


def test_google_news_no_se_resuelve_dos_veces(monkeypatch):
    from app.services import google_news_url as g

    g._RESUELTAS.clear()
    g._RESUELTAS["https://news.google.com/rss/articles/A"] = "https://medio.es/noticia"
    monkeypatch.setattr(g.httpx, "Client", lambda *a, **k: pytest.fail("no debía pedir nada"))
    assert g.resolve("https://news.google.com/rss/articles/A") == "https://medio.es/noticia"
    g._RESUELTAS.clear()


def test_sin_articulo_por_un_fallo_pasajero_se_aplaza_y_no_se_descarta(db, gates, monkeypatch):  # noqa: F811
    from scripts.blog import materialize_proposals as mp

    def _sin_articulo(_db, p):
        noticia_prep._ULTIMO_ESTADO[p.id] = "unresolved"
        return ""

    monkeypatch.setattr(mp, "_articulo_de_propuesta", _sin_articulo)
    p = _prop(db, "Rock en familia", dias=0, kind="news",
              created_at=datetime(2026, 11, 30, tzinfo=UTC))
    assert mp._materialize_one(db, p, HOY) == "skipped"
    assert p.status == "scheduled" and p.scheduled_for == HOY + timedelta(days=1)
    assert p.review_reasons["fallos_articulo"] == 1
    assert gates["mails"] == []  # nada que hacer a mano: se reintenta solo

    # Al tercer día seguido sin artículo se da por perdida, con su aviso.
    p.review_reasons = {"fallos_articulo": mp.MAX_DIAS_SIN_ARTICULO - 1}
    p.scheduled_for = HOY
    db.commit()
    assert mp._materialize_one(db, p, HOY) == "discarded"
    assert p.status == "discarded"


# --------------------------------------------------------------------------- #
# Preparar: reescribir lo viejo, juzgar con el artículo, reescribir con los motivos
# --------------------------------------------------------------------------- #
@pytest.fixture()
def redactor(monkeypatch):
    estado = {"reescrituras": [], "juicios": []}

    def _reescribir(_db, p, articulo, correcciones="", *, hoy=None):  # noqa: ARG001
        estado["reescrituras"].append(correcciones)
        p.body_md = f"Versión {len(estado['reescrituras'])}. " * 40
        return True

    def _juzgar(_db, p, articulo):  # noqa: ARG001
        return estado["juicios"].pop(0)

    monkeypatch.setattr(noticia_prep, "_reescribir", _reescribir)
    monkeypatch.setattr(noticia_prep, "_juzgar", _juzgar)
    return estado


def test_una_noticia_vieja_se_reescribe_y_se_juzga(db, redactor):  # noqa: F811
    p = _prop(db, "El rey de la baraja", dias=5, kind="news",
              created_at=datetime(2026, 11, 23, tzinfo=UTC))
    redactor["juicios"] = [Juicio(True, None, ["concreta"], 78, "")]
    juicio = noticia_prep.preparar_noticia(db, p, articulo="El artículo.")
    assert juicio.pasa and p.review_verdict == "pasa" and p.review_score == 78
    assert redactor["reescrituras"] == [""]  # una vez, por ser del motor viejo
    assert p.review_reasons["redactor"] == "historias"
    assert p.status == "scheduled"


def test_si_no_pasa_se_reescribe_con_los_motivos_y_luego_se_retiene(db, redactor):  # noqa: F811
    p = _prop(db, "Calles de Cáceres", dias=5, kind="news",
              created_at=datetime(2026, 11, 30, tzinfo=UTC))
    redactor["juicios"] = [
        Juicio(False, "rigor", ["fecha relativa «este viernes»"], 45, ""),
        Juicio(False, "rigor", ["se deja que lo presidía el alcalde"], 52, ""),
        Juicio(False, "rigor", ["sigue floja"], 50, ""),
    ]
    noticia_prep.preparar_noticia(db, p, articulo="El artículo.")
    # Dos reescrituras con los motivos delante (la nueva no es del motor viejo).
    assert redactor["reescrituras"] == ["fecha relativa «este viernes»",
                                        "se deja que lo presidía el alcalde"]
    assert p.review_verdict == "retenida" and p.review_score == 52  # se queda la mejor
    assert p.status == "approved" and p.scheduled_for is None  # no ocupa el calendario


def test_un_bloqueo_de_hechos_no_se_reescribe(db, redactor):  # noqa: F811
    p = _prop(db, "Hechos", dias=5, kind="news", created_at=datetime(2026, 11, 30, tzinfo=UTC))
    redactor["juicios"] = [Juicio(False, "facts", ["sin confirmar: «X»"], 70, "")]
    noticia_prep.preparar_noticia(db, p, articulo="El artículo.")
    assert redactor["reescrituras"] == []
    assert p.review_verdict == "retenida"


# --------------------------------------------------------------------------- #
# Lo retenido: se reescribe una vez y, si no, llega con «Publicar tal cual»
# --------------------------------------------------------------------------- #
def test_una_noticia_retenida_llega_una_vez_con_su_boton(db):  # noqa: F811
    from app.services.calendario_blog import revisar

    p = _prop(db, "El rey de la baraja", dias=0, kind="news", status="approved",
              scheduled_for=None, review_verdict="retenida", review_score=58,
              review_reasons={"bloquea": "rigor", "motivos": ["breve"],
                              "redactor": "historias"})
    rev = revisar(db, HOY, enlace_publicar=lambda x: f"https://x/force/{x.id}")
    avisos = [a for a in rev.avisos if a.tipo == "retenida_para_ti"]
    assert len(avisos) == 1 and f"https://x/force/{p.id}" in avisos[0].texto
    assert p.review_reasons["avisada"] == HOY.isoformat()

    rev = revisar(db, HOY, enlace_publicar=lambda x: f"https://x/force/{x.id}")
    assert not [a for a in rev.avisos if a.tipo == "retenida_para_ti"]  # una sola vez


def test_una_retenida_que_no_se_reescribio_se_manda_a_reescribir(db):  # noqa: F811
    from app.services.calendario_blog import revisar

    p = _prop(db, "Cómo se hizo Agila", dias=0, kind="evergreen", status="approved",
              scheduled_for=None, review_verdict="retenida", review_score=55,
              review_attempts=1,
              review_reasons={"bloquea": "rigor", "motivos": ["genérico en el final"]})
    rev = revisar(db, HOY, enlace_publicar=lambda x: "https://x")
    assert p.body_md is None and p.review_verdict is None
    assert p.review_reasons["reescrita_auto"] == HOY.isoformat()
    assert "genérico en el final" in p.review_reasons["nota"]
    assert rev.reescritas and not [a for a in rev.avisos if a.tipo == "retenida_para_ti"]


def test_sin_boton_si_lo_que_frena_no_lo_salta(db, monkeypatch):  # noqa: F811
    from app.services import publishing
    from app.services.calendario_blog import revisar

    monkeypatch.setattr(publishing, "EN_PAUSA", frozenset({"spotlight"}))

    _prop(db, "Con un verso ajeno", dias=0, kind="news", status="approved", scheduled_for=None,
          review_verdict="retenida", review_reasons={"bloquea": "lyrics", "motivos": ["verso"],
                                                     "redactor": "historias"})
    _prop(db, "Análisis en pausa", dias=0, kind="spotlight", status="approved",
          scheduled_for=None, review_verdict="retenida", review_attempts=3,
          review_reasons={"bloquea": "rigor", "motivos": ["flojo"]})
    rev = revisar(db, HOY, enlace_publicar=lambda x: "https://x")
    assert not [a for a in rev.avisos if a.tipo == "retenida_para_ti"]


def test_publicar_tal_cual_programa_en_el_primer_dia_libre(db, monkeypatch):  # noqa: F811
    from app.routers.public import _publicar_tal_cual
    from app.services import publishing

    monkeypatch.setattr(publishing, "_now",
                        lambda: datetime.combine(HOY, datetime.min.time(), tzinfo=UTC))
    _prop(db, "Ocupa mañana", dias=1, review_verdict="pasa")
    p = _prop(db, "El rey de la baraja", dias=0, kind="news", status="approved",
              scheduled_for=None, review_verdict="retenida")
    msg, ok = _publicar_tal_cual(db, p)
    assert ok and p.force_publish and p.status == "scheduled"
    assert p.scheduled_for == HOY + timedelta(days=2)
    # Idempotente: el segundo clic no la mueve.
    msg, ok = _publicar_tal_cual(db, p)
    assert ok and "No se ha tocado nada" in msg and p.scheduled_for == HOY + timedelta(days=2)


def test_el_juicio_recibe_el_anio_que_fija_el_articulo(monkeypatch):
    # «Sinfónico Extremo» (#589): el artículo dice «el próximo sábado, 26 de diciembre» y la
    # comprobación de hechos daba el 2026 por «sin confirmar» porque nadie se lo decía.
    from app.services import blog_gates, news_research

    vistos = {}

    def _cascada(_db, **kw):
        vistos.update(kw)
        return Juicio(True, None, [], 80, kw["body_md"])

    monkeypatch.setattr(blog_gates, "cascada_en_seco", _cascada)
    monkeypatch.setattr(news_research, "material_de_casa", lambda _db, _t, **_k: "")
    p = SimpleNamespace(title="Sinfónico Extremo", target_keyword=None,
                        body_md="Llegará a Salamanca el sábado 26 de diciembre de 2026.")
    noticia_prep._juzgar(None, p, "El Palacio de Congresos acogerá el próximo sábado, "
                                  "26 de diciembre, un concierto.")
    assert "26 de diciembre de 2026" in vistos["hard_facts"]
