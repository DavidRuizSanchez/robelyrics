"""El fact-check ve la biografía autorizada ENTERA de una canción (11-12-2026).

Con el tope de 4.000 caracteres, «Jesucristo García» (citada en muchas secciones de
De profundis) se quedaba con las tres primeras, y su actuación en Plàstic salía «sin
confirmar» aunque el libro la cuenta. El material solo lo lee `tramos_con`, que manda al
modelo los trozos donde salen las claves, así que no hay coste en dárselo entero."""
from app.services import corpus_for_queries as cfq
from app.services import draft_generator as dg


def test_biografia_pide_sin_el_tope_de_4000(monkeypatch):
    visto = {}

    def falso(db, titulo, *, song_id=None, ventana=700, maximo=4000):
        visto.update(titulo=titulo, song_id=song_id, maximo=maximo)
        return "x"

    monkeypatch.setattr(cfq, "pasajes_autorizados", falso)
    assert dg._biografia(None, "Jesucristo García", 7) == "x"
    assert visto["song_id"] == 7
    assert visto["maximo"] == dg.MAX_BIOGRAFIA_FACT_CHECK >= 40_000


def test_un_pasaje_lejano_entra_con_el_tope_nuevo():
    def relleno(clave: str) -> str:
        # Distinto en cada sitio: un tramo que empieza igual que otro se da por repetido.
        return " ".join(f"{clave}{i}" for i in range(300))

    # Tres menciones separadas en la sección A: sus tramos (±700) ya llenan los 4.000.
    seccion_a = " ".join(f"«Jesucristo García» aquí. {relleno(f'a{n}_')}" for n in range(3))
    seccion_b = (relleno("b") + " Su aparición en Plàstic: Extremoduro interpretó "
                 "«Jesucristo García» en playback.")
    filas = [("De profundis · A", seccion_a, [7]), ("De profundis · B", seccion_b, [7])]
    corto = cfq.tramos_autorizados(filas, "Jesucristo García", song_id=7)
    largo = cfq.tramos_autorizados(filas, "Jesucristo García", song_id=7,
                                   maximo=dg.MAX_BIOGRAFIA_FACT_CHECK)
    assert "Plàstic" not in corto
    assert "Plàstic" in largo


def test_el_titulo_con_subtitulo_encuentra_el_pasaje():
    """La BD guarda «Villancico del rey de Extremadura (Vaya puta mierda de villancico,
    colega)» y el libro lo cita sin el paréntesis: salían 0 pasajes (22-12-2026)."""
    from app.services import corpus_for_queries as cfq

    filas = [("De profundis · Canciones prohibidas",
              "Cierra el disco esa oda al exceso que es «Villancico del rey de Extremadura», "
              "a la que en el libreto se le añade una coletilla.", [86])]
    largo = "Villancico del rey de Extremadura (Vaya puta mierda de villancico, colega)"
    assert "oda al exceso" in cfq.tramos_autorizados(filas, largo, song_id=86)
    # Sin canción enlazada, nada: el título corto no abre la puerta a otra sección.
    assert cfq.tramos_autorizados(filas, largo, song_id=99) == ""
