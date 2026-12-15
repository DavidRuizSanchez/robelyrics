"""El dossier de una canción entra en un post de IG solo si el texto la NOMBRA.

#662 (15-12-2026): una noticia de RTVE sobre el documental «Robe, el buen
guerrero» salió hablando de «Salir» y de *Canciones prohibidas*. El artículo
juega con títulos de canciones en minúscula y el casado por subcadena reconocía
siete; ganaba la de `Song.id` más bajo. Los fragmentos son literales del artículo.
"""
from __future__ import annotations

import pytest

from app.services.instagram import material
from app.services.news_research import nombra_titulo

RTVE = (
    "Un año sin 'Robe, el buen guerrero', el documental que recuerda al poeta del rock "
    "transgresivo\n"
    "Érase una vez un humilde músico nacido en Plasencia. Esta locura transitoria le llevó "
    "a reunir dinero suficiente. Capaz de otear unas flores amarillas junto a la vereda de "
    "la puerta de atrás. En una especie de Jesucristo (García) que prefirió ser un indio. "
    "Vivió sin nada que perder. Roberto Iniesta con el documental El buen guerrero, escrito "
    "y dirigido por Cristina. Cuando hay algo dentro que necesita salir, no hay industria."
)


@pytest.mark.parametrize("titulo", [
    "Salir", "Érase una vez", "La vereda de la puerta de atrás", "Locura transitoria",
    "Guerrero", "Nada que perder", "Jesucristo García",
])
def test_jugar_con_las_palabras_de_un_titulo_no_es_nombrarlo(titulo):
    assert not nombra_titulo(RTVE, titulo)


@pytest.mark.parametrize("texto, titulo", [
    ("«Puta» · Extremoduro · Yo, minoría absoluta (2002)", "Puta"),       # verso de IG
    ("Canciones perfectas: «El poder del arte» de Robe (2023)", "El poder del arte"),
    ("“Romperás” es el homenaje de Yeska a Roberto Iniesta", "Romperás"),
    ("El bar está en la calle que da nombre a Calle Esperanza S/N, de Robe.",
     "Calle Esperanza S/N"),
    ("Tocaron *Salir* al final.", "Salir"),
    ("ni por la performance de Jesucristo García.", "Jesucristo García"),
    ("Abrió con Salir y cerró con Golfa.", "Salir"),
])
def test_nombrar_como_titulo_si_cuenta(texto, titulo):
    assert nombra_titulo(texto, titulo)


@pytest.mark.parametrize("texto, titulo", [
    ("Qué guapa eres hija de puta", "Puta"),                 # la palabra, no la canción
    ("Salir de casa fue lo primero.", "Salir"),              # mayúscula de inicio de frase
    ("Titular sin punto\nSalir de casa fue lo primero.", "Salir"),  # ni tras un salto de línea
])
def test_la_mayuscula_de_empezar_frase_no_cuenta(texto, titulo):
    assert not nombra_titulo(texto, titulo)


def _captura(monkeypatch):
    llamadas = []

    def falso(db, blob, *, max_songs=2, solo_nombrados=False):
        llamadas.append((blob, solo_nombrados))
        return ""

    from app.services import news_research

    monkeypatch.setattr(news_research, "entity_dossiers", falso)
    return llamadas


def test_una_noticia_busca_su_cancion_en_el_titular_no_en_el_articulo(monkeypatch):
    llamadas = _captura(monkeypatch)
    material._dossier(object(), {"content_type": "news", "title": "Un año sin el documental",
                                 "summary": "", "material": RTVE})
    blob, estricto = llamadas[0]
    assert estricto
    assert "Jesucristo" not in blob and "salir" not in blob


def test_un_clip_conserva_su_cancion_identificada(monkeypatch):
    llamadas = _captura(monkeypatch)
    material._dossier(object(), {"content_type": "clip", "corpus": {"song": "Salir"},
                                 "title": "x", "material": RTVE})
    assert llamadas == [("Salir", False)]


def test_un_verso_lee_su_resumen_en_lineas_separadas(monkeypatch):
    llamadas = _captura(monkeypatch)
    material._dossier(object(), {"content_type": "quote", "title": "¡No me mira!",
                                 "summary": "«Puta» · Extremoduro"})
    blob, estricto = llamadas[0]
    assert estricto and blob == "¡No me mira!\n«Puta» · Extremoduro"
