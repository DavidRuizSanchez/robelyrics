"""Un tributo que cobra entrada no se promociona (David, 13-12-2026)."""
from app.services import voice
from app.services.tributos_de_pago import promo_tributo_de_pago


def test_el_sinfonico_de_tributo_con_entradas_cae():
    # Un sinfónico de tributo anunciado con sus entradas.
    motivo = promo_tributo_de_pago(
        "Robe y Extremoduro, en clave sinfónica",
        "El Sinfónico Extremo llega el 26 de diciembre al Palacio de Congresos de "
        "Salamanca. Las entradas, desde 20 euros, ya están a la venta.",
    )
    assert motivo and "tributo de pago" in motivo


def test_una_banda_tributo_con_precio_cae():
    assert promo_tributo_de_pago(
        "La banda tributo a Extremoduro vuelve a la sala",
        "Precio: 15 € en venta anticipada.",
    )


def test_un_homenaje_sin_dinero_no_cae():
    # Una calle, una placa o un acto público no son un tributo cobrando.
    assert promo_tributo_de_pago(
        "Plasencia dedica una calle a Robe",
        "El homenaje a Robe fue un acto abierto en la plaza.",
    ) is None
    assert promo_tributo_de_pago(
        "Concierto homenaje gratuito en el parque",
        "Acceso libre hasta completar aforo.",
    ) is None


def test_una_noticia_con_entradas_que_no_es_tributo_no_cae():
    assert promo_tributo_de_pago(
        "Los Suaves anuncian gira",
        "Las entradas salen el lunes a 30 euros.",
    ) is None


def test_si_toca_alguien_de_los_robe_no_es_un_tributo_ajeno():
    assert promo_tributo_de_pago(
        "Concierto homenaje con Lorenzo González y Woody Amores",
        "Entradas a 25 euros.",
    ) is None


def test_sin_cuerpo_solo_juzga_el_titular():
    assert promo_tributo_de_pago("El tributo más fiel a Robe, en Cáceres") is None


def test_la_voz_lleva_el_respeto_a_los_robe_en_ig_blog_y_fichas():
    for family in ("instagram", "blog", "seo"):
        prompt = voice.build_system_prompt(family=family)
        assert "LOS MÚSICOS DE ROBE" in prompt
        assert "tributos que cobran entrada" in prompt
    # El consultorio es la voz de Robe: no lleva este bloque.
    assert "LOS MÚSICOS DE ROBE" not in voice.build_system_prompt(family="consultorio")


def test_el_bloque_no_usa_raya_larga():
    assert "—" not in voice._LOS_ROBE and "–" not in voice._LOS_ROBE
