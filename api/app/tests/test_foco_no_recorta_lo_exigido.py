"""El recorte del foco no se lleva la música de un análisis de canción.

Sobre el MISMO texto de «Posado en un nenúfar» (#576, 11-12-2026) el juez daba 82 o 58:
el 58 era cuando el foco recortaba la sección de la grabación y después el juez de
rigor decía que el texto no hablaba de la música."""
from app.services.blog_gates import recorte_pierde_lo_exigido
from app.services.piece_checklist import liston

HECHOS = (
    "Grabación de la canción: Box Studios, 1993; producción de Ventura Rico.\n"
    "Músicos de la grabación: Robe (voz y guitarra), Iñaki «Uoho» Antón (guitarra).\n"
    "Estructura de la canción (de los tiempos de su letra sincronizada): 18 versos; "
    "la voz entra en el 0:45.\n"
)
ORIGINAL = (
    "## Lo que dice\n\nUn hombre posado en un nenúfar.\n\n"
    "## La grabación\n\nSe grabó en Box Studios en 1993, con Ventura Rico a los mandos "
    "y Uoho a la guitarra. La voz no entra hasta el 0:45.\n"
)
RECORTADO = "## Lo que dice\n\nUn hombre posado en un nenúfar.\n"


def test_no_se_recorta_si_se_pierde_la_musica():
    lst = liston("song-analysis", HECHOS)
    assert recorte_pierde_lo_exigido(ORIGINAL, RECORTADO, HECHOS, lst)


def test_se_recorta_si_lo_exigido_sigue():
    lst = liston("song-analysis", HECHOS)
    recortado = ORIGINAL.replace("## Lo que dice\n\nUn hombre posado en un nenúfar.\n\n", "")
    assert not recorte_pierde_lo_exigido(ORIGINAL, recortado, HECHOS, lst)


def test_sin_datos_exigidos_en_el_texto_se_recorta():
    lst = liston("song-analysis", HECHOS)
    assert not recorte_pierde_lo_exigido(RECORTADO + "\nDeriva.\n", RECORTADO, HECHOS, lst)


def test_sin_liston_mira_solo_estructura_y_lugar():
    assert not recorte_pierde_lo_exigido(ORIGINAL, RECORTADO, "", None)
