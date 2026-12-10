"""«Entre Interiores en los medios» en el correo del domingo.

Cada pieza llega una sola vez a cada suscriptor (como los estudios), y puede
disparar el envío por sí sola: hasta el 9-12-2026 no había entradas programadas,
y con la prensa colgando de los posts el correo no habría salido.
"""
from datetime import UTC, datetime

from app.services import en_los_medios
from app.services.email import render_newsletter_digest_email
from app.services.newsletter import _pieza_to_dict

ALTA = datetime(2026, 11, 29, 19, 0, tzinfo=UTC)
POST = {
    "title": "Cómo se hizo «Mayéutica»", "excerpt": "Resumen.", "url": "https://x/blog/m",
    "kind_label": "Editorial", "published_at_human": "26 de noviembre de 2026",
}


def _medios():
    return [_pieza_to_dict(m) for m in en_los_medios.EN_LOS_MEDIOS]


def test_cada_pieza_sale_una_vez():
    # El correo de ese domingo salió a las 12:00: las dos piezas de noviembre van al
    # siguiente, y las cinco del aniversario (dadas de alta el 10-12) también.
    assert len(en_los_medios.pendientes_desde(datetime(2026, 11, 29, 12, 0, tzinfo=UTC))) == 7
    # A quien ya recibió las de noviembre solo le llegan las del aniversario...
    aniversario = en_los_medios.pendientes_desde(datetime(2026, 12, 6, 12, 0, tzinfo=UTC))
    assert {p.medio for p in aniversario} == {
        "Cadena SER", "Metalcry", "Telecinco", "Diario de Mallorca", "El Periódico de Extremadura",
    }
    assert len(en_los_medios.pendientes_desde(ALTA)) == 5
    # ...y una vez recibidas, ya no vuelven.
    assert en_los_medios.pendientes_desde(datetime(2026, 12, 13, 12, 0, tzinfo=UTC)) == []


def test_suscriptor_nuevo_las_recibe_todas():
    assert len(en_los_medios.pendientes_desde(None)) == len(en_los_medios.EN_LOS_MEDIOS)


def test_el_bloque_lleva_los_dos_enlaces():
    html, text = render_newsletter_digest_email(
        [POST], "https://x/baja", "https://x", medios=_medios()
    )
    assert "entre interiores en los medios" in html
    assert "laganzua.net/entrevistas/entrevista-david-ruiz-entre-interiores-338" in html
    assert "elperiodicoextremadura.com/caceres-local/2026/10/18/" in html
    assert "Leer en La Ganzúa&nbsp;↗" in html
    assert "ENTRE INTERIORES EN LOS MEDIOS" in text
    # La prensa va después de lo nuestro.
    assert html.index("Cómo se hizo") < html.index("entre interiores en los medios")


def test_solo_prensa_tiene_titular_propio():
    html, text = render_newsletter_digest_email([], "https://x/baja", "https://x", medios=_medios())
    assert "Entre Interiores en los medios" in html
    assert "en el diario" not in html
    assert text.startswith("Entre Interiores en los medios")


def test_sin_prensa_no_hay_bloque():
    html, _ = render_newsletter_digest_email([POST], "https://x/baja", "https://x")
    assert "en los medios" not in html
