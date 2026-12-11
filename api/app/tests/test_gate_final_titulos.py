"""Un título casi igual a uno del catálogo es un título mal escrito (11-12-2026).

Una slide del carrusel del aniversario dijo «Se nos lleva el viento» por «Se nos lleva
el aire». Va quemada en la imagen: publicada, no se corrige."""
from app.services.instagram.gate_final import _norm_titulo, revisar, titulos_deformados

TITULOS = {_norm_titulo(t) for t in ("Se nos lleva el aire", "Lo que aletea en nuestras cabezas",
                                     "Agila", "La ley innata", "El hombre pájaro")}
VERSOS = {_norm_titulo(v) for v in ("Necesito que vengas, que se me lleva el aire",)}


def test_caza_el_titulo_mal_escrito():
    r = titulos_deformados("«Se nos lleva el viento», publicado en 2023, fue su último disco",
                           TITULOS, VERSOS, donde="slide 4")
    assert len(r) == 1 and "slide 4" in r[0] and "se nos lleva el aire" in r[0]


def test_el_titulo_bueno_pasa():
    assert titulos_deformados("«Se nos lleva el aire» (2023) y «Agila»", TITULOS, VERSOS) == []


def test_un_verso_parecido_no_es_un_titulo():
    assert titulos_deformados("Canta «que se me lleva el aire» al final", TITULOS, VERSOS) == []


def test_lo_que_no_se_parece_a_nada_no_se_juzga():
    assert titulos_deformados("versionaron «Me estoy quitando», de Tabletom", TITULOS, VERSOS) == []


def test_el_gate_mira_las_slides():
    v = revisar(caption="Un año sin Robe", slides=["«Se nos lleva el viento», en 2023"],
                titulos=(TITULOS, VERSOS))
    assert not v.ok and "slide 1" in v.motivo
