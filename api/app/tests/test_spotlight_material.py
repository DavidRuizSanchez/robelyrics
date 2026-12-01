"""Análisis de canción con listón y material buscado, y «Cómo se hizo» medido antes.

01-12-2026: cinco análisis de canción retenidos (34-58). El redactor no tenía listón,
ni búsqueda, ni la letra de la canción: el juez pedía «versos citados» y «música», y el
texto respondía «la letra no aclara…». Criterio de David: el listón no se toca y el
material musical se busca online. Y los «Cómo se hizo» sin historias bastantes no
entran al banco.
"""
from __future__ import annotations

from types import SimpleNamespace

from app.services import catalog_ideas
from app.services import draft_generator as dg
from app.services.piece_checklist import liston, pendientes
from app.services.source_guard import confiesa, quitar_confesiones

HECHOS = ("«Posado en un nenúfar» es una canción de Extremoduro, del disco «¿Dónde están "
          "mis amigos?» (1993).\nTemas que toca: Naturaleza, Locura.")


def test_un_spotlight_de_cancion_tiene_su_liston():
    p = SimpleNamespace(kind="spotlight", source_type="song", source_id=47)
    assert dg.tipo_pieza_de(p) == "song-analysis"
    lst = liston("song-analysis", HECHOS)
    claves = {x.clave for x in lst.exigibles}
    assert {"versos", "significado", "disco"} <= claves
    # La música y el origen no están en los hechos duros: se buscan (corpus y web).
    assert {x.clave for x in pendientes("song-analysis", HECHOS)} == {"musica", "origen"}


def test_el_artista_sale_de_los_hechos_duros():
    assert dg._artista_de(HECHOS) == "Extremoduro"
    assert dg._artista_de("sin línea de canción") == ""


def test_la_letra_de_la_cancion_llega_al_redactor():
    s = SimpleNamespace(title="Posado en un nenúfar", lyrics_clean="Verso uno\nVerso dos")
    bloque = dg._letras_del_disco(None, "song", s)
    assert bloque.startswith("[LETRA · «Posado en un nenúfar»]") and "Verso dos" in bloque
    assert dg._letras_del_disco(None, "song", SimpleNamespace(title="X", lyrics_clean="")) == ""


def test_la_web_no_trae_letras_ni_videos_y_va_al_fondo(monkeypatch):
    hits = [
        {"title": "Letra", "snippet": "la letra", "url": "https://www.letras.com/x"},
        {"title": "Vídeo", "snippet": "vídeo", "url": "https://www.youtube.com/watch?v=1"},
        {"title": "Análisis", "snippet": "guitarra acústica y violín",
         "url": "https://blog.example/posado"},
    ]
    monkeypatch.setattr("app.services.news_research.web_research", lambda q, n=6: hits)
    bajadas = []

    def _fetch(url, **kw):
        bajadas.append(url)
        return SimpleNamespace(ok=True, text="El violín lo graba Iñaki Antón.")

    monkeypatch.setattr("app.services.article_extract.fetch_article", _fetch)
    pasajes = dg._material_web(["posado en un nenufar extremoduro arreglos"])
    assert bajadas == ["https://blog.example/posado"]
    assert {p["kind"] for p in pasajes} == {"web"}  # nunca propio: va al FONDO
    assert any("violín" in p["fragmento"] for p in pasajes)
    from app.services.corpus_for_queries import bloque_material, parte_afirmable
    bloque = bloque_material(pasajes, ["El violín lo graba Iñaki Antón."])
    # Al verificador solo le llega lo corroborado, no el fondo de la web.
    assert "guitarra acústica" not in parte_afirmable(bloque)
    assert "Iñaki Antón" in parte_afirmable(bloque)


def test_narrar_lo_que_la_letra_no_dice_se_quita():
    assert confiesa("La letra no aclara quién se va ni por qué.")
    assert not confiesa("El verso «la letra no aclara nada» es suyo.")  # dentro de cita
    texto, quitadas = quitar_confesiones(
        "Habla de un deseo que no se cumple. La letra no explica la partida.")
    assert texto == "Habla de un deseo que no se cumple." and len(quitadas) == 1


def test_un_como_se_hizo_sin_historias_no_entra_al_banco(monkeypatch):
    ideas = [{"tipo": "album", "angulo": "historia", "entidad_id": eid, "titulo": f"Cómo se hizo {eid}",
              "encargo": "cuenta", "material_propio": 1, "material_total": 3, "fuentes": [],
              "gsc_impresiones": None, "volumen": None, "keyword": ""}
             for eid in (4, 2, 16)]
    monkeypatch.setattr(catalog_ideas, "banco", lambda db, muestra, solo: {"muestra": ideas})
    medidas = {4: (3, 3), 2: (1, 3), 16: None}
    monkeypatch.setattr(catalog_ideas, "historias_del_disco", lambda db, aid: medidas[aid])
    filas = catalog_ideas.filas_para_el_banco(None, n=2)
    assert [f["source_id"] for f in filas] == [4]
    assert "Historias afirmables: 3 (mínimo 3)" in filas[0]["angle"]


def test_el_patron_sql_no_lleva_signos_de_apertura():
    """`unaccent` convierte «¿» en «?» también en el patrón: `\\m?Donde` reventaba la
    consulta y abortaba la transacción del motor (01-12-2026, medido contra prod)."""
    from app.services.corpus_for_queries import patron_palabra

    assert patron_palabra("¿Dónde están mis amigos?") == r"\mDónde\ están\ mis\ amigos\M"
    assert patron_palabra("¡Hijos de puta!") == r"\mHijos\ de\ puta\M"
    assert patron_palabra("«Agila»") == r"\mAgila\M"
    assert patron_palabra("¿?") == ""


def test_el_material_musical_solo_cuenta_lo_que_nombra_la_cancion(monkeypatch):
    """Lo de Robe cuenta si nombra la canción; lo de la web, solo si se corrobora."""
    album = SimpleNamespace(title="¿Dónde están mis amigos?", year=1993, artist_id=1)
    song = SimpleNamespace(title="Posado en un nenúfar", album_id=9)
    db = SimpleNamespace(get=lambda modelo, i: album if i == 9 else SimpleNamespace(name="Extremoduro"))
    monkeypatch.setattr("app.services.corpus_for_queries.material_para_consultas",
                        lambda db, c, k=4, max_pasajes=8: [
                            {"kind": "robe_interview", "title": "RockFM",
                             "fragmento": "En Posado en un nenúfar metimos un violín."},
                            {"kind": "robe_interview", "title": "RockFM",
                             "fragmento": "Otra canción que no viene a cuento."},
                            {"kind": "blog", "title": "x", "fragmento": "Posado en un nenúfar suena…"}])
    monkeypatch.setattr(dg, "_material_web", lambda consultas: [
        {"kind": "web", "title": "t", "fragmento": "Posado en un nenúfar lleva un violín."}])
    vistos = []

    def _corroborar(client, fondo, propio, consultas, db=None):
        vistos.append(fondo)
        return ["El violín lo graba Iñaki Antón."], []

    monkeypatch.setattr("app.services.corpus_for_queries.corroborar", _corroborar)
    monkeypatch.setattr("openai.OpenAI", lambda **kw: None)
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    n, detalle = dg.material_musical(db, song)
    assert n == 2  # 1 de Robe que la nombra + 1 corroborado
    assert detalle.startswith("1 de Robe o su entorno, 1 corroborado(s)")
    assert vistos and "violín" in vistos[0]
