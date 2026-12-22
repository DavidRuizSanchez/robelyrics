"""Qué mención de la muerte de Robe pide persona (David, 22-12-2026).

Desde el primer aniversario casi toda noticia la menciona, y retenerlas todas
paró 6 de 9 posts en una semana. Las frases son las de los posts reales.
"""
import pytest

from app.services import sensitive_topics as st

DE_PASADA = [
    # #685: el dato estaba en la diapositiva y en el artículo.
    "La propuesta llega recién cumplido el primer aniversario de la muerte de Robe, "
    "el 10 de diciembre de 2025. Sus letras siguen siendo el centro del reto.",
    # #684 y #662
    "La Medalla de Oro al Mérito en las Bellas Artes llegó a título póstumo a manos "
    "de Alén Ayerdi en mayo de 2026.",
    # #705
    "Robe murió el 10 de diciembre de 2025, a los 63 años.",
]


@pytest.mark.parametrize("texto", DE_PASADA)
def test_la_mencion_de_pasada_no_retiene(texto):
    assert st.menciona_fallecimiento(texto)
    assert st.muerte_delicada(texto, titular="Robe, el camino del buen guerrero") is None


def test_la_enfermedad_retiene():
    # #676
    texto = ("El dato confirmado sobre la salud de Robe antes de cancelar sus "
             "conciertos es el tromboembolismo pulmonar.")
    assert st.muerte_delicada(texto) == (
        "habla de la enfermedad o de la causa de la muerte de Robe")
    assert st.muerte_delicada("", titular="Lo que se sabe de su enfermedad")


def test_un_titular_sobre_su_muerte_retiene():
    assert st.muerte_delicada("Un texto cualquiera.", titular="Así se vivió su muerte") == (
        "tiene por tema la muerte de Robe")
    # «Un año sin Robe» es un aniversario, no un titular sobre la muerte.
    assert st.muerte_delicada("Un texto cualquiera.", titular="Un año sin Robe") is None


def test_se_muere_de_los_nervios_no_es_la_muerte_de_robe():
    # #688: Dani Martín, hablando de conocer a Robe.
    assert not st.menciona_fallecimiento(
        "Cuando por fin habló con Robe, Dani dijo que casi se muere de los nervios.")
    assert st.menciona_fallecimiento("Robe muere en Plasencia.")


def test_las_letras_no_son_la_muerte():
    # #497: «el entierro absurdo» es de una canción.
    assert st.muerte_delicada("Robe explicó que el entierro absurdo era entregarse.") is None
