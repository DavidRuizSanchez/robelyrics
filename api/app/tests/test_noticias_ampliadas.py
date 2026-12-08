"""Una noticia se completa con su propia ficha y con lo comprobado fuera (08-12-2026).

Caso real: «Descubriendo a Extremoduro» (#618), tumbada por no decir cuándo ni dónde. Su
página (kulturklik) traía Bilbao, 13-02-2027, 12:30, Teatro Campos Elíseos y el precio,
y el extractor lo tiraba. La fixture es el JSON-LD y el bloque de la ficha tal cual.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from app.services import ficha_evento, noticia_ampliada, serp_goto
from app.services.noticia_ampliada import Ampliacion, Hecho, afirmables

FIXTURE = Path(__file__).parent / "fixtures" / "kulturklik_rock_en_familia.html"
CUERPO_618 = ("Rock en familia presenta Descubriendo a Extremoduro, una oportunidad para que "
              "padres e hijos disfruten juntos del repertorio de la banda")


# --------------------------------------------------------------------------- #
# La ficha de la propia página
# --------------------------------------------------------------------------- #

def test_la_ficha_de_kulturklik_da_cuando_donde_y_cuanto():
    f = ficha_evento.ficha(FIXTURE.read_text(), cuerpo=CUERPO_618)
    assert f.startswith(ficha_evento.CABECERA)
    # Una sola línea: UN tramo de más de 25 caracteres, que el redactor cuenta entero.
    [linea] = f.split("\n")[1:]
    assert linea == ('- Evento: Rock en familia: "Descubriendo a extremoduro"; '
                     "Fecha: 13 de febrero de 2027; "
                     "Lugar: Teatro Campos Elíseos, Bilbao; Hora: 12:30; "
                     "Precio: 14 / 20 €")
    # Los otros eventos de la barra lateral («8 de Diciembre», Ballet de Kiev) no entran.
    assert "Kiev" not in f and "Diciembre" not in f


def _html(ld: dict, cuerpo: str = "") -> str:
    return (f'<html><head><script type="application/ld+json">{json.dumps(ld)}</script>'
            f"</head><body><p>{cuerpo}</p></body></html>")


def test_jsonld_compacto_con_hora_precio_y_varios_eventos():
    ld = {"@context": "https://schema.org", "@graph": [
        {"@type": "MusicEvent", "name": "Sinfónico Extremo",
         "startDate": "2026-12-26T20:30:00+01:00",
         "location": {"@type": "Place", "name": "Gran Teatro",
                      "address": {"streetAddress": "C/ San Antón, 1",
                                  "addressLocality": "Cáceres"}},
         "offers": {"@type": "Offer", "price": "25", "priceCurrency": "EUR"},
         "performer": [{"@type": "MusicGroup", "name": "Orquesta X"}]},
        {"@type": "Event", "name": "Mercadillo navideño", "startDate": "2026-12-20"}]}
    f = ficha_evento.ficha(_html(ld), cuerpo="El Sinfónico Extremo vuelve a Cáceres")
    assert "Fecha: 26 de diciembre de 2026, 20:30" in f
    assert "Lugar: Gran Teatro, Cáceres" in f and "San Antón" not in f
    assert "Precio: 25 EUR" in f
    assert "Actúan: Orquesta X" in f
    assert "Mercadillo" not in f


def test_si_las_etiquetas_dan_otro_dia_que_el_jsonld_se_quedan_fuera():
    ld = {"@type": "Event", "name": "Acto", "startDate": "2027-03-01"}
    html = _html(ld).replace("<body>", "<body><div>Fecha</div><div>5 de marzo de 2027</div>"
                                       "<div>Lugar</div><div>Sala Y</div>")
    f = ficha_evento.ficha(html)
    assert "1 de marzo de 2027" in f
    assert "5 de marzo" not in f and "Sala Y" not in f


def test_enlaces_salientes_de_la_ficha():
    html = ('<a href="https://twitter.com/kulturklik">x</a>'
            '<a href="/agenda">Agenda</a>'
            '<a href="https://www.kulturklik.euskadi.eus/otro">otro</a>'
            '<a href="http://www.teatrocampos.com/">Web</a>'
            '<a href="https://teatrocampos.com/event/descubriendo-a-extremoduro-rock-en-'
            'familia/?utm_source=newsletter&amp;utm_medium=email">Comprar</a>')
    enlaces = ficha_evento.enlaces_salientes(
        html, "https://www.kulturklik.euskadi.eus/evento/2027/02/13/x")
    assert enlaces == [
        {"texto": "Web", "url": "http://www.teatrocampos.com/"},
        {"texto": "Comprar",
         "url": "https://teatrocampos.com/event/descubriendo-a-extremoduro-rock-en-familia/"}]


def test_sin_evento_no_hay_ficha():
    assert ficha_evento.ficha("<html><body><p>Una entrevista.</p></body></html>") == ""
    assert ficha_evento.fecha_en_espanol("2027-02-30") == ""


# --------------------------------------------------------------------------- #
# Los enlaces envenenados de Google
# --------------------------------------------------------------------------- #

def test_dominio_de_breadcrumb():
    assert serp_goto.dominio_de_breadcrumb("https://www.findevalencia.es › evento") == \
        "findevalencia.es"
    assert serp_goto.dominio_de_breadcrumb("2 reacciones · hace 2 años") == ""


def test_resolver_sigue_los_saltos_hasta_salir_de_google():
    saltos = {
        "https://google.com/goto?url=AAA": "https://www.google.com/goto?url=AAA",
        "https://www.google.com/goto?url=AAA": "https://tickets.atgtickets.es/espectaculo/x",
    }

    def manejador(req: httpx.Request) -> httpx.Response:
        destino = saltos.get(str(req.url))
        return httpx.Response(301 if destino else 200, headers={"location": destino or ""})

    with httpx.Client(transport=httpx.MockTransport(manejador)) as c:
        assert serp_goto.resolver("https://google.com/goto?url=AAA", client=c) == \
            "https://tickets.atgtickets.es/espectaculo/x"
    assert serp_goto.resolver("https://ejemplo.es/a") == "https://ejemplo.es/a"


def test_web_research_da_el_dominio_real_sin_resolver_nada(monkeypatch):
    from app.services import news_research

    monkeypatch.setenv("DATAFORSEO_LOGIN", "x")
    monkeypatch.setenv("DATAFORSEO_PASSWORD", "y")
    items = [{"type": "organic", "title": "T", "description": "D", "domain": "google.com",
              "url": "https://google.com/goto?url=AAA",
              "breadcrumb": "https://tickets.atgtickets.es › espectaculo"},
             {"type": "organic", "title": "T2", "description": "D2", "domain": "google.com",
              "url": "https://google.com/goto?url=BBB", "breadcrumb": "hace 2 años"}]

    class _Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"tasks": [{"status_code": 20000, "result": [{"items": items}]}]}

    class _Client:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, *a, **k):
            return _Resp()

    monkeypatch.setattr(news_research.httpx, "Client", _Client)
    monkeypatch.setattr(news_research, "registrar", lambda *a, **k: None)
    monkeypatch.setattr(serp_goto, "resolver", lambda *a, **k: pytest.fail("no se resuelve"))
    a, b = news_research.web_research("x")
    assert a["dominio"] == "tickets.atgtickets.es" and a["url"].startswith("https://google")
    assert b["dominio"] == ""      # sin breadcrumb, el «google.com» de DataForSEO no vale


def test_url_de_resuelve_una_vez_y_se_frena_si_google_no_redirige(monkeypatch):
    llamadas = []

    def resolver(url, **k):
        llamadas.append(url)
        return None if "MAL" in url else "https://rockenfamilia.com/eventos"

    monkeypatch.setattr(serp_goto, "resolver", resolver)
    monkeypatch.setattr(serp_goto, "_CACHE", {})
    monkeypatch.setattr(serp_goto, "_frenado_hasta", 0.0)
    monkeypatch.setattr(serp_goto, "PAUSA_S", 0)
    bueno = {"url": "https://google.com/goto?url=BIEN"}
    assert serp_goto.url_de(bueno) == "https://rockenfamilia.com/eventos"
    assert serp_goto.url_de(bueno) == "https://rockenfamilia.com/eventos"
    assert serp_goto.url_de({"url": "https://google.com/goto?url=MAL"}) == ""
    # Frenado: la siguiente ni se pide.
    assert serp_goto.url_de({"url": "https://google.com/goto?url=OTRA"}) == ""
    assert llamadas == ["https://google.com/goto?url=BIEN", "https://google.com/goto?url=MAL"]
    assert serp_goto.url_de({"url": "https://ejemplo.es/a"}) == "https://ejemplo.es/a"


# --------------------------------------------------------------------------- #
# Qué se puede afirmar de fuera
# --------------------------------------------------------------------------- #

HOY = date(2026, 12, 8)
OBJETO = "Descubriendo a Extremoduro"
ARTICULO = (f"{ficha_evento.CABECERA}\n- Evento: Descubriendo a Extremoduro; "
            "Fecha: 13 de febrero de 2027; Lugar: Teatro Campos Elíseos, Bilbao\n\n"
            + CUERPO_618)


def _h(tramo, dominio, **k):
    return Hecho(k.pop("tipo", "fecha"), tramo, f"https://{dominio}/p", dominio, **k)


def _afirmar(candidatos):
    return afirmables(candidatos, objeto=OBJETO, articulo=ARTICULO, hoy=HOY,
                      nombres_oficiales=[OBJETO, "Rock en familia", "Teatro Campos Elíseos"])


def test_lo_de_la_web_oficial_entra_solo():
    [h], descartados = _afirmar([_h("Domingo 7 de marzo de 2027, 12:00 h. Teatro Rialto, "
                                    "Madrid", "rockenfamilia.es", fecha="2027-03-07",
                                    ciudad="Madrid")])
    assert h.por == "oficial" and not descartados


def test_una_sola_fuente_que_no_es_la_oficial_no_entra():
    afirmados, [d] = _afirmar([_h("7 de marzo de 2027 en el Teatro Rialto de Madrid",
                                  "livesic.com", fecha="2027-03-07", ciudad="Madrid")])
    assert afirmados == [] and d["motivo"] == "una sola fuente y no es la oficial"


def test_dos_dominios_que_coinciden_entran_y_se_apuntan_los_dos():
    a = _h("Teatro Rialto, Madrid. 7 de marzo de 2027", "livesic.com", fecha="2027-03-07",
           ciudad="Madrid")
    b = _h("domingo, 7 de marzo de 2027 a las 12:00 en Teatro Rialto (Madrid)",
           "musicat.fm", fecha="2027-03-07", ciudad="Madrid")
    [h], descartados = _afirmar([a, b])
    assert h.por == "dos_fuentes" and h.tambien == ["https://musicat.fm/p"]
    assert descartados == []


def test_dos_subdominios_del_mismo_sitio_son_una_fuente():
    a = _h("7 de marzo de 2027 en el Teatro Rialto de Madrid", "entradas.livesic.com",
           fecha="2027-03-07", ciudad="Madrid")
    b = _h("Madrid, 7 de marzo de 2027, Teatro Rialto", "www.livesic.com",
           fecha="2027-03-07", ciudad="Madrid")
    assert _afirmar([a, b])[0] == []


def test_lo_ya_pasado_y_lo_que_contradice_la_ficha_no_entran():
    pasado = _h("15 de noviembre de 2026, Teatro Rialto, Madrid", "rockenfamilia.es",
                fecha="2026-11-15", ciudad="Madrid")
    otro_dia = _h("Bilbao, Teatro Campos Elíseos, 14 de febrero de 2027", "rockenfamilia.es",
                  fecha="2027-02-14", recinto="Teatro Campos Elíseos")
    afirmados, descartados = _afirmar([pasado, otro_dia])
    assert afirmados == []
    assert {d["motivo"] for d in descartados} == {
        "fecha pasada", "contradice la fecha de la ficha de la noticia"}


def test_la_fecha_del_modelo_solo_vale_si_el_tramo_la_trae_entera():
    assert noticia_ampliada._fecha_valida("2027-03-07", "Domingo 7 de marzo de 2027") == \
        "2027-03-07"
    assert noticia_ampliada._fecha_valida("2027-03-07", "Domingo 7 de marzo") == ""
    assert noticia_ampliada._fecha_valida("2027-03-07", "07/03/2027 a las 12:00") == \
        "2027-03-07"


@pytest.mark.parametrize("objeto,valido", [
    ("Descubriendo a Extremoduro", True), ("Extremoduro", False), ("Robe", False),
    ("Un espectáculo inventado", False)])
def test_el_objeto_tiene_que_ser_un_nombre_de_la_noticia(objeto, valido):
    assert noticia_ampliada.objeto_valido(objeto, "Rock en familia", ARTICULO) is valido


def test_es_oficial():
    nombres = [OBJETO, "Rock en familia", "Teatro Campos Elíseos"]
    assert noticia_ampliada.es_oficial("rockenfamilia.es", nombres)
    assert noticia_ampliada.es_oficial("www.teatrocampos.com", nombres)
    assert not noticia_ampliada.es_oficial("livesic.com", nombres)
    assert not noticia_ampliada.es_oficial("rock.es", nombres)


def test_el_bloque_lleva_solo_lo_afirmado_y_sobrevive_a_la_bd():
    a = Ampliacion("2026-12-08T10:00:00+00:00", objeto=OBJETO,
                   hechos=[_h("Domingo 7 de marzo de 2027, Teatro Rialto, Madrid",
                              "rockenfamilia.es", fecha="2027-03-07", por="oficial")],
                   descartados=[{"tramo": "otra cosa", "url": "u", "motivo": "m"}])
    texto = noticia_ampliada.bloque(json.loads(json.dumps(a.to_dict())))
    assert texto.startswith(noticia_ampliada.CABECERA)
    assert "Teatro Rialto" in texto and "otra cosa" not in texto
    assert noticia_ampliada.bloque(None) == ""
    assert noticia_ampliada.bloque({"hechos": []}) == ""


# --------------------------------------------------------------------------- #
# Cómo entra en la preparación
# --------------------------------------------------------------------------- #

class _P:
    def __init__(self, ampliacion=None):
        self.id, self.title, self.source_url = 618, "Descubriendo a Extremoduro", ""
        self.ampliacion = ampliacion


def test_la_primera_vez_se_amplia_y_pide_reescribir(monkeypatch):
    from app.services import noticia_prep

    hecho = _h("Domingo 7 de marzo de 2027, Teatro Rialto, Madrid", "rockenfamilia.es",
               fecha="2027-03-07", por="oficial")
    monkeypatch.setattr(noticia_ampliada, "ampliar",
                        lambda *a, **k: Ampliacion("t", objeto=OBJETO, hechos=[hecho]))
    p = _P()
    texto, ampliada = noticia_prep.ampliar_noticia(p, CUERPO_618, hoy=HOY)
    assert ampliada and texto.startswith(noticia_ampliada.CABECERA)
    assert p.ampliacion["hechos"][0]["dominio"] == "rockenfamilia.es"
    # La segunda vez no se vuelve a buscar. Si la reescritura no salió (no está `aplicada`),
    # se pide otra vez; si salió, ya no.
    monkeypatch.setattr(noticia_ampliada, "ampliar", lambda *a, **k: pytest.fail("otra vez"))
    assert noticia_prep.ampliar_noticia(p, texto, hoy=HOY) == (texto, True)
    p.ampliacion = {**p.ampliacion, "aplicada": True}
    assert noticia_prep.ampliar_noticia(p, texto, hoy=HOY) == (texto, False)
    assert noticia_ampliada.Ampliacion.from_dict(p.ampliacion).hechos


def test_solo_con_la_ficha_tambien_se_reescribe(monkeypatch):
    from app.services import noticia_prep

    monkeypatch.setattr(noticia_ampliada, "ampliar",
                        lambda *a, **k: Ampliacion("t", motivo="nada comprobado"))
    texto, ampliada = noticia_prep.ampliar_noticia(_P(), ARTICULO, hoy=HOY)
    assert ampliada and texto == ARTICULO


def test_si_la_busqueda_fallo_se_reintenta_y_si_revienta_no_rompe(monkeypatch):
    from app.services import noticia_prep

    p = _P({"fallo": True, "hechos": []})

    def revienta(*a, **k):
        raise RuntimeError("DataForSEO caído")

    monkeypatch.setattr(noticia_ampliada, "ampliar", revienta)
    assert noticia_prep.ampliar_noticia(p, CUERPO_618, hoy=HOY) == (CUERPO_618, False)
    assert p.ampliacion == {"fallo": True, "hechos": []}


def test_si_la_reescritura_por_datos_nuevos_falla_se_juzga_el_cuerpo_de_antes(monkeypatch):
    from app.services import noticia_prep
    from app.services.blog_gates import Juicio

    class P:
        id, title, source_url, created_at = 618, "Descubriendo a Extremoduro", "", None
        body_md, excerpt, meta_title, meta_description = "cuerpo bueno", None, None, None
        review_reasons, review_attempts, status, ampliacion = {"redactor": "historias"}, 0, \
            "approved", None

    p = P()
    monkeypatch.setattr(noticia_prep, "ampliar_noticia", lambda p, t, **k: (t, True))

    def reescribir(db, p, *a, **k):
        p.body_md = "a medias"
        return False

    monkeypatch.setattr(noticia_prep, "_reescribir", reescribir)
    juzgado = []
    monkeypatch.setattr(noticia_prep, "_juzgar",
                        lambda db, p, t: juzgado.append(p.body_md) or Juicio(True, None, [], 80))
    noticia_prep.preparar_noticia(None, p, articulo=ARTICULO, hoy=HOY)
    assert juzgado == ["cuerpo bueno"] and p.review_verdict == "pasa"


@pytest.mark.parametrize("sale", [True, False])
def test_la_ampliacion_queda_aplicada_solo_si_la_reescritura_sale(monkeypatch, sale):
    from app.services import noticia_prep
    from app.services.blog_gates import Juicio

    class P:
        id, title, source_url, created_at = 618, "Descubriendo a Extremoduro", "", None
        body_md, excerpt, meta_title, meta_description = "cuerpo", None, None, None
        review_reasons, review_attempts, status = {"redactor": "historias"}, 0, "approved"
        ampliacion = {"consultado": "t", "hechos": []}

    p = P()
    monkeypatch.setattr(noticia_prep, "ampliar_noticia", lambda p, t, **k: (t, True))
    monkeypatch.setattr(noticia_prep, "_reescribir", lambda db, p, *a, **k: sale)
    monkeypatch.setattr(noticia_prep, "_juzgar", lambda db, p, t: Juicio(True, None, [], 80))
    noticia_prep.preparar_noticia(None, p, articulo=ARTICULO, hoy=HOY)
    assert bool(p.ampliacion.get("aplicada")) is sale


@pytest.mark.parametrize("lugar, esperado", [
    ("Teatro Campos Elíseos, Bertendona, 5, Bilbao", "Teatro Campos Elíseos, Bilbao"),
    ("Gran Teatro, C/ San Antón, 1, Cáceres", "Gran Teatro, Cáceres"),
    ("Sala Copérnico, Calle Fernández de los Ríos, 67, 28015 Madrid",
     "Sala Copérnico, Madrid"),
    ("Plaza Mayor, Cáceres", "Plaza Mayor, Cáceres"),
    ("WiZink Center, Avenida Felipe II, Madrid", "WiZink Center, Madrid"),
    ("Sala 0", "Sala 0"),
    ("", ""),
])
def test_sin_calle(lugar, esperado):
    assert ficha_evento.sin_calle(lugar) == esperado


def test_la_etiqueta_direccion_no_entra():
    html = ("<html><body><div>Fecha</div><div>13 de febrero de 2027</div>"
            "<div>Dirección</div><div>C/ Bertendona 3 bis, Bilbao</div>"
            "<p>Descubriendo a Extremoduro llega a Bilbao.</p></body></html>")
    f = ficha_evento.ficha(html, cuerpo="Descubriendo a Extremoduro llega a Bilbao.")
    assert "Bertendona" not in f
