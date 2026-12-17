"""«Esta semana en nuestro Instagram» (`ig_semana`): validación, pintado, cuándo entra
en el boletín y los botones de aprobar. Textos de ejemplo inventados para el test."""
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.services import auth, ig_semana
from app.services.email import render_newsletter_digest_email

BUENO = (
    "Esta semana nos corrigió [un post](https://www.instagram.com/p/AbC123/) "
    "quien mejor podía hacerlo.\n\n"
    "Lo contamos entero en [la web](https://entreinteriores.com/blog/x)."
)


# --------------------------------------------------------------------------- #
# Validación
# --------------------------------------------------------------------------- #
def test_un_texto_bueno_no_tiene_problemas():
    assert ig_semana.problemas("Lo que ha pasado", BUENO) == []


def test_raya_larga_y_robe_iniesta_no_pasan():
    ps = ig_semana.problemas("Robe Iniesta", "Algo — otra cosa")
    assert any("raya larga" in p for p in ps)
    assert any("Robe Iniesta" in p for p in ps)


def test_solo_enlaces_a_nuestro_instagram_o_la_web():
    ps = ig_semana.problemas("T", "Mira [esto](https://twitter.com/x/status/1).")
    assert ps == ["enlace fuera de nuestro Instagram y de la web: https://twitter.com/x/status/1"]


def test_una_url_suelta_no_pasa():
    ps = ig_semana.problemas("T", "Mira https://www.instagram.com/p/AbC123/ ya.")
    assert any("URL suelta" in p for p in ps)


def test_vacio_no_pasa():
    assert set(ig_semana.problemas("", "")) == {"falta el título", "el cuerpo está vacío"}


# --------------------------------------------------------------------------- #
# Pintado
# --------------------------------------------------------------------------- #
def test_html_escapa_el_texto_y_pinta_los_enlaces():
    ps = ig_semana.parrafos_html("Hola <b>tú</b> y [post](https://www.instagram.com/p/A/)",
                                 "#e85050")
    assert ps == ['Hola &lt;b&gt;tú&lt;/b&gt; y <a href="https://www.instagram.com/p/A/" '
                  'style="color:#e85050;text-decoration:underline;">post</a>']


def test_texto_plano_pone_la_url_entre_parentesis():
    assert ig_semana.texto_plano(BUENO).startswith(
        "Esta semana nos corrigió un post (https://www.instagram.com/p/AbC123/) quien")
    assert "\n\nLo contamos" in ig_semana.texto_plano(BUENO)


def test_el_boletin_solo_con_la_seccion():
    ig = {"id": 1, "titulo": "Lo que ha pasado", "cuerpo_md": BUENO}
    html, texto = render_newsletter_digest_email([], "https://x/baja", "https://x", ig=ig)
    assert "esta semana en nuestro instagram" in html
    assert "Lo que ha pasado" in html and "instagram.com/p/AbC123/" in html
    assert texto.startswith("Esta semana en nuestro Instagram")
    assert "ESTA SEMANA EN NUESTRO INSTAGRAM" in texto


def test_sin_seccion_el_boletin_no_cambia():
    post = {"title": "T", "excerpt": "E", "url": "https://x/p", "kind_label": "Noticia",
            "published_at_human": "hoy"}
    html, _ = render_newsletter_digest_email([post], "https://x/baja", "https://x")
    assert "nuestro instagram" not in html.lower()


# --------------------------------------------------------------------------- #
# Cuándo entra en el boletín
# --------------------------------------------------------------------------- #
AHORA = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def test_entra_lo_aprobado_despues_del_ultimo_envio():
    aprobado = AHORA - timedelta(days=2)
    assert ig_semana.entra("aprobado", aprobado, AHORA - timedelta(days=7), AHORA)
    assert not ig_semana.entra("aprobado", aprobado, AHORA - timedelta(days=1), AHORA)


def test_lo_viejo_no_entra_ni_a_quien_acaba_de_suscribirse():
    assert ig_semana.entra("aprobado", AHORA - timedelta(days=3), None, AHORA)
    assert not ig_semana.entra("aprobado", AHORA - timedelta(days=9), None, AHORA)


def test_un_borrador_no_entra():
    assert not ig_semana.entra("borrador", AHORA, None, AHORA)
    assert not ig_semana.entra("aprobado", None, None, AHORA)


# --------------------------------------------------------------------------- #
# Botones
# --------------------------------------------------------------------------- #
def test_el_token_es_de_esta_seccion_y_de_nada_mas():
    tok = auth.create_ig_semana_token(7, "approve")
    assert auth.decode_ig_semana_token(tok)["semana_id"] == 7
    # Un token de otro correo no aprueba esto, ni al revés.
    assert auth.decode_ig_semana_token(auth.create_clip_action_token(7, "approve")) is None
    assert auth.decode_clip_action_token(tok) is None


def test_el_correo_de_aprobacion_lleva_la_vista_previa_y_los_dos_botones():
    fila = SimpleNamespace(id=3, titulo="Lo que ha pasado", cuerpo_md=BUENO)
    asunto, html, texto = ig_semana.correo_de_aprobacion(fila, "https://entreinteriores.com")
    assert asunto == "Para aprobar · Esta semana en nuestro Instagram · Lo que ha pasado"
    assert html.count("/api/public/ig-semana-action?token=") == 2
    assert "Aprobar: sale el domingo" in html and "Descartar" in html
    assert "instagram.com/p/AbC123/" in html
    assert "Aprobar: https://entreinteriores.com/api/public/ig-semana-action?token=" in texto
