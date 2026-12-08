"""La revisión de fidelidad quita frases, no noticias (#618, 08-12-2026)."""
from app.services import historias_disco as hd

CUERPO = (
    "El Teatro Campos Elíseos de Bilbao acoge el 13 de febrero de 2027 «Descubriendo a "
    "Extremoduro», un concierto de Rock en familia. La función empieza a las 12:30. "
    "Robe falleció a los 63 años.\n\n"
    "El espectáculo combina banda en directo, adaptaciones de las canciones, juegos y "
    "marionetas para público de todas las edades."
)


def test_quitar_frases_quita_solo_la_senalada():
    out = hd.quitar_frases(CUERPO, ["Robe falleció a los 63 años."])
    assert out is not None
    assert "63 años" not in out
    assert "12:30" in out and "13 de febrero de 2027" in out and "marionetas" in out


def test_quitar_frases_con_la_frase_a_medias_quita_la_frase_entera():
    out = hd.quitar_frases(CUERPO, ["falleció a los 63 años"])
    assert out is not None and "63" not in out and "12:30" in out


def test_quitar_frases_sin_encontrarla_no_toca_nada():
    assert hd.quitar_frases(CUERPO, ["Fito actuará como invitado."]) is None
    assert hd.quitar_frases(CUERPO, [""]) is None


def test_quitar_frases_no_se_lleva_mas_de_la_mitad():
    frases = ["La función empieza a las 12:30.", "Robe falleció a los 63 años.",
              "El espectáculo combina banda en directo"]
    assert hd.quitar_frases(CUERPO, frases) is None


def test_quitar_frases_respeta_encabezados():
    texto = "## Otros datos\n\nUna frase buena del todo. Otra frase que falla aquí. Y otra más."
    out = hd.quitar_frases(texto, ["Otra frase que falla aquí."])
    assert out == "## Otros datos\n\nUna frase buena del todo. Y otra más."


def _parchear(monkeypatch, revisiones):
    import scripts.seo.generate_deep as gd

    monkeypatch.setattr(gd, "_chat", lambda *a, **k: {"body_md": CUERPO, "datos": ["d"]})
    monkeypatch.setattr(gd, "_verify_section", lambda client, sec, fuente: sec)
    llamadas = iter(revisiones)
    monkeypatch.setattr(hd, "fidelidad", lambda texto, fuente: next(llamadas))


def test_seccion_quita_la_frase_infiel_en_vez_de_perder_el_cuerpo(monkeypatch):
    infiel = [("Robe falleció a los 63 años.", "el pasaje no lo liga al evento")]
    _parchear(monkeypatch, [infiel, infiel, infiel, []])
    sec, datos = hd._seccion(None, "p", "fuente", [], max_tokens=10, intentos=3)
    assert sec and "63 años" not in sec and "12:30" in sec
    assert datos == ["d"]


def test_seccion_fuera_si_lo_recortado_tampoco_es_fiel(monkeypatch):
    infiel = [("Robe falleció a los 63 años.", "x")]
    _parchear(monkeypatch, [infiel, infiel, [("La función empieza a las 12:30.", "y")]])
    sec, _ = hd._seccion(None, "p", "fuente", [], max_tokens=10, intentos=2)
    assert sec == ""


def test_seccion_fuera_si_el_revisor_no_da_la_frase(monkeypatch):
    infiel = [("", "algo no lo dice el pasaje")]
    _parchear(monkeypatch, [infiel, infiel])
    sec, _ = hd._seccion(None, "p", "fuente", [], max_tokens=10, intentos=2)
    assert sec == ""


def test_seccion_fuera_si_no_se_pudo_comprobar(monkeypatch):
    _parchear(monkeypatch, [None, None])
    sec, _ = hd._seccion(None, "p", "fuente", [], max_tokens=10, intentos=2)
    assert sec == ""


def test_seccion_fiel_a_la_primera(monkeypatch):
    _parchear(monkeypatch, [[]])
    sec, _ = hd._seccion(None, "p", "fuente", [], max_tokens=10, intentos=3)
    assert sec == CUERPO


def test_fallos_de_fidelidad_acepta_el_formato_viejo(monkeypatch):
    import app.services.news_research as nr

    monkeypatch.setattr(nr, "_json", lambda *a, **k: {"fallos": ["texto suelto"]})
    assert hd.fallos_de_fidelidad("s", "f") == ["texto suelto"]
    monkeypatch.setattr(nr, "_json", lambda *a, **k: {"fallos": [{"frase": "F.", "motivo": "m"}]})
    assert hd.fallos_de_fidelidad("s", "f") == ["m («F.»)"]
    monkeypatch.setattr(nr, "_json", lambda *a, **k: {"nada": 1})
    assert hd.fallos_de_fidelidad("s", "f") == ["no se pudo comprobar la fidelidad"]
