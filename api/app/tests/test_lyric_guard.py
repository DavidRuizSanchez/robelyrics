"""Tests del guardia de citas de letra (anti-alucinación de versos).

Blindan dos propiedades opuestas:
  1. Un verso INVENTADO atribuido a una canción se BLOQUEA (caso real del incidente).
  2. Un verso REAL con variaciones triviales (comas, acentos, apócope castizo,
     singular/plural, fragmento parcial) NO se bloquea (cero falsos positivos).

Son unitarios: el corpus se inyecta con monkeypatch, no hace falta BD.
"""
from __future__ import annotations

import pytest

from app.services import lyric_guard as lg

# --- Corpus sintético mínimo con letras reales del catálogo ------------------
SO_PAYASO = (
    "Quiero ser tu perro fiel, tu esclavo sin rechistar\n"
    "So payaso y me tiemblan los pies a su lado\n"
    "Me dice que estoy descolorío', la empiezo a besar\n"
    "So cretino y me tiemblan los pies a su lado\n"
)
SALIR = (
    "Tú, harta de tanta duda; yo, de preguntarle al viento\n"
    "Salir, beber, el rollo de siempre\n"
    "Meterme mil rayas, hablar con la gente\n"
    "Y llegar a la cama y joder qué guarrada sin ti\n"
)
SI_TE_VAS = (
    "Si te vas, me quedo en esta calle sin salida\n"
    "buscando una salida que no existe\n"
)
AMA = (
    "Ama, ama, ama y ensancha el alma\n"
    "que el mundo es de los que se atreven a soñar\n"
)


def _corpus():
    return [
        lg._SongLyrics("So Payaso", "Agila", 1996, lg.normalize(SO_PAYASO), True),
        lg._SongLyrics("Salir", "Canciones prohibidas", 1998, lg.normalize(SALIR), True),
        lg._SongLyrics("Si te vas...", "Material defectuoso", 2011, lg.normalize(SI_TE_VAS), True),
        lg._SongLyrics("Ama, Ama, Ama y Ensancha el Alma", "Deltoya", 1992, lg.normalize(AMA), True),
        # Canción SIN letra en el corpus (Genius roto): cita literal no verificable.
        lg._SongLyrics("Standby", "Pedrá", 1995, "", False),
    ]


@pytest.fixture(autouse=True)
def _patch_corpus(monkeypatch):
    monkeypatch.setattr(lg, "_load_songs", lambda db: _corpus())
    monkeypatch.setattr(lg, "_external_verses", lambda: [])


def _statuses(body):
    rep = lg.check_lyrics(None, body)
    return {v.quote: v.status for v in rep.verdicts}, rep


# --------------------------------------------------------------------------- #
# 1. El incidente real: versos inventados deben bloquear
# --------------------------------------------------------------------------- #
def test_verso_inventado_atribuido_bloquea():
    body = (
        'En "So payaso", del álbum Agila, Robe canta: '
        '"Si te vas, te voy a colgar de las piernas, te voy a colgar".'
    )
    _, rep = _statuses(body)
    assert rep.blocking, "el verso inventado de So payaso debía bloquear"
    assert rep.blocking[0].status == "fabricated"


def test_segundo_verso_inventado_bloquea():
    body = (
        'En "Salir", del disco Canciones prohibidas, suena: '
        '"Por una vez, en la vida, quisiera que el alma me saliera de su escondite".'
    )
    _, rep = _statuses(body)
    assert rep.blocking
    assert rep.blocking[0].status == "fabricated"


# --------------------------------------------------------------------------- #
# 2. Anti-falsos-positivos: versos reales con variaciones triviales pasan
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("quote", [
    "Y me tiemblan los pies a su lado",              # literal
    "Y me tiemblan los pies, a su lado",             # coma añadida
    "y me tiemblan los pies a su lado",              # minúscula
    "Me dice que estoy descolorido",                 # apócope castizo → forma plena
])
def test_verso_real_so_payaso_no_bloquea(quote):
    body = f'En "So payaso" Robe canta: "{quote}".'
    _, rep = _statuses(body)
    assert not rep.blocking, f"«{quote}» es un verso REAL y no debía bloquear"


def test_fragmento_parcial_de_verso_real_pasa():
    body = 'En "Salir": "Meterme mil rayas, hablar con la gente".'
    _, rep = _statuses(body)
    assert rep.is_clean


def test_verso_real_atribuido_correctamente_es_ok():
    body = 'En "Si te vas...": "Si te vas, me quedo en esta calle sin salida".'
    smap, _ = _statuses(body)
    assert all(s == "ok" for s in smap.values())


# --------------------------------------------------------------------------- #
# 3. Misatribución: verso real atribuido a la canción equivocada → revisión
# --------------------------------------------------------------------------- #
def test_verso_real_mal_atribuido_va_a_revision():
    # verso de "Salir" atribuido a "So payaso"
    body = 'En "So payaso" Robe canta: "Meterme mil rayas, hablar con la gente".'
    _, rep = _statuses(body)
    assert rep.to_review and rep.to_review[0].status == "misattributed"
    assert rep.to_review[0].matched_song == "Salir"


# --------------------------------------------------------------------------- #
# 4. Cita literal de canción SIN letra en el corpus → bloqueo (parafrasear)
# --------------------------------------------------------------------------- #
def test_cita_de_cancion_sin_letra_bloquea():
    body = 'En "Standby", del disco Pedrá: "un verso cualquiera que no podemos verificar".'
    _, rep = _statuses(body)
    assert rep.blocking and rep.blocking[0].status == "no_lyrics"


# --------------------------------------------------------------------------- #
# 5. Citar el TÍTULO de una canción no es citar un verso → se ignora
# --------------------------------------------------------------------------- #
def test_citar_titulo_no_se_trata_como_verso():
    body = 'No se puede hablar de amor sin mencionar "Ama, ama y ensancha el alma".'
    _, rep = _statuses(body)
    assert rep.is_clean


# --------------------------------------------------------------------------- #
# 6. Cita sin canción cercana (declaración de entrevista) → fuera del guardia
# --------------------------------------------------------------------------- #
def test_cita_sin_cancion_no_es_asunto_del_guardia():
    body = 'En una entrevista de 2020, Robe reflexionaba: "esto es una frase inventada larga".'
    _, rep = _statuses(body)
    assert rep.is_clean


# --------------------------------------------------------------------------- #
# 7. Funciones puras del matcher
# --------------------------------------------------------------------------- #
def test_normalize_apocope_castizo():
    assert lg.normalize("descolorío'") == "descolorio"
    assert lg.normalize("¡Pa' ná!") == "pa na"


def test_best_ratio_subcadena_exacta_es_uno():
    lyric = lg.normalize(SO_PAYASO)
    assert lg.best_ratio(lg.normalize("y me tiemblan los pies a su lado"), lyric) == 1.0


def test_best_ratio_verso_inventado_es_bajo():
    lyric = lg.normalize(SO_PAYASO)
    r = lg.best_ratio(lg.normalize("te voy a colgar de las piernas"), lyric)
    assert r < lg._REVIEW_RATIO


# --------------------------------------------------------------------------- #
# 8. Los slugs dentro de URLs de enlaces no falsean la atribución
# --------------------------------------------------------------------------- #
def test_verso_enlazado_a_su_cancion_no_es_misatribucion():
    # Verso de "Salir" citado tras mencionar "So payaso" en prosa, PERO con enlace
    # interno a Salir: está bien citado (el enlace lo ancla) → no misatribución.
    body = ('Hablando de "So payaso", recordamos el [Salir](https://x.com/extremoduro/salir) '
            'con "Meterme mil rayas, hablar con la gente".')
    _, rep = _statuses(body)
    assert not any(v.status == "misattributed" for v in rep.to_review)


def test_url_de_enlace_no_falsea_la_atribucion():
    # Verso real de "Salir" atribuido correctamente, pero con un enlace markdown a
    # OTRA canción justo antes: el slug de la URL no debe robar la atribución.
    body = ('En "[Si te vas...](https://x.com/extremoduro/salir/si-te-vas)" y en '
            '"Salir" suena "Meterme mil rayas, hablar con la gente".')
    _, rep = _statuses(body)
    assert not rep.blocking
    assert not any(v.status == "misattributed" for v in rep.to_review)


def test_mask_link_urls_preserva_longitud():
    s = 'texto "[A](https://larga/url/aqui)" fin'
    assert len(lg._mask_link_urls(s)) == len(s)


# --------------------------------------------------------------------------- #
# 9. Completado de versos: un fragmento se expande a la línea completa
# --------------------------------------------------------------------------- #
_AFUEGO_LINE = "Y llega en tu braguita, el amor, de visita"


def _song_lines_corpus():
    return [{
        "title": "A Fuego",
        "lines": [(_AFUEGO_LINE, lg.normalize(_AFUEGO_LINE)),
                  ("otra línea cualquiera del tema", lg.normalize("otra línea cualquiera del tema"))],
        "tokens": frozenset(lg.normalize(_AFUEGO_LINE + " otra linea cualquiera del tema").split()),
    }]


def test_complete_verses_expande_fragmento(monkeypatch):
    monkeypatch.setattr(lg, "_load_song_lines", lambda db: _song_lines_corpus())
    # fragmento con palabras del medio caídas ("el amor")
    body = 'En "A Fuego" suena "en tu braguita, de visita".'
    out = lg.complete_verses(None, body)
    assert _AFUEGO_LINE in out
    assert "en tu braguita, de visita" not in out.replace(_AFUEGO_LINE, "")


def test_complete_verses_no_toca_verso_ya_completo(monkeypatch):
    monkeypatch.setattr(lg, "_load_song_lines", lambda db: _song_lines_corpus())
    body = f'En "A Fuego": "{_AFUEGO_LINE}".'
    assert lg.complete_verses(None, body) == body


# --------------------------------------------------------------------------- #
# Canción y disco homónimos: «Destrozares» (post #51, 09-10-2026)
# --------------------------------------------------------------------------- #
DONDE_OLAS = (
    "Ha pasado el tiempo y voy\nTotalmente a oscuras\n"
    "Si te da por volver\nAl venir, si te acuerdas\nDe traer, del amor\nDe una vez\n"
)
DESTROZARES = "Destrozares, destrozares, todo lo que toco se destroza\n"
_DESTROZ_ALBUM = "Destrozares, Canciones para el Final de los Tiempos"


@pytest.fixture
def _corpus_destrozares(monkeypatch):
    extra = [
        lg._SongLyrics("Donde se rompen las olas", _DESTROZ_ALBUM, 2016,
                       lg.normalize(DONDE_OLAS), True),
        lg._SongLyrics("Destrozares", _DESTROZ_ALBUM, 2016, lg.normalize(DESTROZARES), True),
        # disco y canción homónimos de verdad: aquí la mención sigue siendo ambigua
        lg._SongLyrics("Agila", "Agila", 1996, lg.normalize("Agila, agila vuela\n"), True),
    ]
    monkeypatch.setattr(lg, "_load_songs", lambda db: _corpus() + extra)


@pytest.mark.parametrize("intro", [
    # texto literal del post #51 en producción
    'La canción, parte del disco "[Destrozares, Canciones para el Final de los Tiempos]'
    '(https://entreinteriores.com/robe/destrozares)" (2016), inicia con nostalgia. ',
    "Abre el disco Destrozares y su estribillo dice ",
    "El disco [Destrozares](/robe/destrozares) abre con este verso: ",
])
def test_disco_homonimo_no_es_atribucion_a_la_cancion(_corpus_destrozares, intro):
    body = intro + '"Ha pasado el tiempo y voy / Totalmente a oscuras".'
    _, rep = _statuses(body)
    assert not rep.to_review and not rep.blocking, [v.reason for v in rep.verdicts]


def test_cancion_homonima_mal_atribuida_se_sigue_cazando(_corpus_destrozares):
    body = 'En la canción "[Destrozares](/robe/destrozares/destrozares)" Robe canta: ' \
           '"Ha pasado el tiempo y voy / Totalmente a oscuras".'
    _, rep = _statuses(body)
    assert rep.to_review and rep.to_review[0].status == "misattributed"


def test_disco_igual_que_cancion_sigue_atribuyendo(_corpus_destrozares):
    body = 'En "Agila" Robe canta: "Meterme mil rayas, hablar con la gente".'
    _, rep = _statuses(body)
    assert rep.to_review and rep.to_review[0].attributed_song == "Agila"


def test_misatribucion_explicita_se_caza_aunque_el_post_vaya_de_esa_cancion(_corpus_destrozares):
    """Regresión del 09-10-2026: con la excepción por «sujeto del post» esto
    pasaba. Decir que un verso es de «So payaso» cuando es de otra canción es
    falso, vaya de lo que vaya el post."""
    body = ('En "So payaso" se oye algo parecido, pero el estribillo dice '
            '"Si te da por volver / Al venir, si te acuerdas".')
    rep = lg.check_lyrics(None, body)
    assert rep.to_review and rep.to_review[0].status == "misattributed"


# --------------------------------------------------------------------------- #
# Declaraciones junto a una canción (aniversario de «Destrozares», 18-11-2026)
# --------------------------------------------------------------------------- #
def test_declaracion_cerca_de_una_cancion_no_es_verso():
    body = (
        'En "So payaso" hay piano. En una entrevista, Robe explicó que '
        '"el violín es otro instrumento más" y que "no es la guitarra lo que define el rock".'
    )
    st, rep = _statuses(body)
    assert not rep.blocking and not rep.to_review, st


def test_verso_inventado_tras_canta_sigue_bloqueando():
    body = ('En "So payaso", Robe dijo que era su favorita y luego canta '
            '"te voy a colgar de las piernas en la plaza".')
    _, rep = _statuses(body)
    assert rep.blocking


def test_la_cancion_dice_no_cuenta_como_declaracion():
    body = 'En "So payaso" la canción dice: "te voy a colgar de las piernas en la plaza".'
    _, rep = _statuses(body)
    assert rep.blocking


def test_letra_presentada_como_declaracion_se_sigue_mirando():
    # Si la frase SÍ es un verso (de otra canción), no se salta: sigue el camino de siempre.
    body = 'En "So payaso", Robe dijo: "Si te vas, me quedo en esta calle sin salida".'
    st, _ = _statuses(body)
    assert st["Si te vas, me quedo en esta calle sin salida"] in ("ok", "misattributed", "review")


class _DbDiscos:
    """Lo justo para `select(Album.title)`: devuelve los títulos de los discos."""

    def __init__(self, titulos):
        self.titulos = titulos

    def execute(self, _stmt):
        return self

    def scalars(self):
        return self.titulos


def test_disco_sin_canciones_propias_es_titulo_no_verso():
    # «Bienvenidos al temporal» es un directo (sin filas Song) y también un verso.
    body = ('Después de "So payaso", Robe publicó el directo "Bienvenidos al temporal" '
            '(2018).')
    rep = lg.check_lyrics(_DbDiscos(["Bienvenidos al temporal"]), body)
    assert not rep.blocking and not rep.to_review


def test_tras_una_declaracion_un_titulo_corta_la_herencia():
    # Asesor 18-11: «Robe dijo: «…». En «So payaso»: «verso inventado»» no puede colar.
    body = ('Robe dijo: "esto es otra cosa distinta". En "So payaso": '
            '"te voy a colgar de las piernas en la plaza".')
    _, rep = _statuses(body)
    assert rep.blocking


def test_blockquote_tras_declaracion_no_hereda():
    body = ('En "So payaso", Robe explicó que "el violín es otro instrumento más".\n'
            '> te voy a colgar de las piernas en la plaza mayor')
    _, rep = _statuses(body)
    assert rep.blocking


def test_complete_verses_no_convierte_un_titulo_en_verso(monkeypatch):
    """«Hoy al mundo renuncio» es el TÍTULO; antes se «completaba» al verso entero y el
    tracklist del aniversario de «Destrozares» salió en versos (18-11-2026)."""
    linea = "Y no ver más que anuncios de mierda / Pero hoy al mundo renuncio"
    corpus = [{"title": "Hoy al mundo renuncio",
               "lines": [("Y no ver más que anuncios de mierda", lg.normalize("Y no ver más que anuncios de mierda")),
                         ("Pero hoy al mundo renuncio", lg.normalize("Pero hoy al mundo renuncio"))],
               "tokens": frozenset(lg.normalize(linea.replace("/", " ")).split())}]
    monkeypatch.setattr(lg, "_load_song_lines", lambda db: corpus)
    body = "El disco abre con «Hoy al mundo renuncio» y sigue."
    assert lg.complete_verses(None, body) == body


def test_comparo_tambien_es_una_declaracion():
    """Aniversario de «Destrozares» (18-11-2026): «También comparó ambos al hablar de los
    punteos: «…»» salía como verso inventado de la canción nombrada antes."""
    body = ('En "So payaso" suenan violín y piano. También comparó ambos al hablar de los '
            'punteos: "cuando estás haciendo un punteo no es tan diferente una guitarra".')
    _, rep = _statuses(body)
    assert not rep.blocking and not rep.to_review


def test_una_declaracion_que_se_parece_a_medias_a_un_verso_pasa():
    body = ('En "So payaso" hay piano. Sobre el título, Robe dijo que reflejaba '
            '"tu esclavo sin rechistar nunca jamás".')
    _, rep = _statuses(body)
    assert not rep.blocking and not rep.to_review


def _corpus_carrera():
    return _corpus() + [
        lg._SongLyrics("La carrera", "Agila", 1996,
                       lg.normalize("Corre, corre, que te pillo\nque te pillo en la carrera\n"), True),
        lg._SongLyrics("Correcaminos ¡Estate al loro!", "Agila", 1996,
                       lg.normalize("Correcaminos, yo soy un coyote\n"
                                    "Y voy con dos cojones pisándote los talones\n"), True),
    ]


def test_frase_corriente_en_minuscula_no_atribuye_el_verso(monkeypatch):
    """#490 (11-12-2026): «la carrera arranca» no es la canción «La carrera», y el
    guardia retenía un análisis de «Correcaminos» con notas de 72-78."""
    monkeypatch.setattr(lg, "_load_songs", lambda db: _corpus_carrera())
    body = ("En «Correcaminos ¡Estate al loro!», la carrera arranca con el aviso. "
            "Luego canta: «Correcaminos, yo soy un coyote».")
    st, rep = _statuses(body)
    assert st["Correcaminos, yo soy un coyote"] == "ok"
    assert not rep.blocking


def test_titulo_con_mayuscula_o_comillas_si_atribuye(monkeypatch):
    monkeypatch.setattr(lg, "_load_songs", lambda db: _corpus_carrera())
    body = "En «La carrera» canta: «Correcaminos, yo soy un coyote»."
    st, _ = _statuses(body)
    assert st["Correcaminos, yo soy un coyote"] == "misattributed"


# --------------------------------------------------------------------------- #
# Lo que va entre paréntesis es una voz aparte (#505, 16-12-2026)
# --------------------------------------------------------------------------- #
# Fragmento literal de `songs.lyrics_clean` de «Poema sobrecogido» en prod.
POEMA_SOBRECOGIDO = (
    "En cada bocanada\n"
    "Salgo desde nada (Eh-eh-eh-eh, eh-ah)\n\n"
    "Y veo que algo me crece\n"
    "Y ya no me apetece\n"
)
CON_CORO = (
    "Me voy a la calle (Si me escapo, ve a buscarme)\n"
    "y no vuelvo hasta que salga el sol\n"
)


def _corpus_con_parentesis():
    return [lg._SongLyrics(t, "Disco", 2008, lg.normalize(letra), True,
                           sin_coros=lg.sin_parentesis(letra))
            for t, letra in (("Poema sobrecogido", POEMA_SOBRECOGIDO),
                             ("Con coro", CON_CORO))]


def test_un_verso_con_vocalizacion_en_medio_es_literal(monkeypatch):
    monkeypatch.setattr(lg, "_load_songs", lambda db: _corpus_con_parentesis())
    st, rep = _statuses('En "Poema sobrecogido" canta: '
                        '"Salgo desde nada / Y veo que algo me crece".')
    assert rep.is_clean, rep.verdicts
    assert list(st.values()) == ["ok"]


def test_saltarse_un_coro_con_palabras_o_citarlo_casan(monkeypatch):
    monkeypatch.setattr(lg, "_load_songs", lambda db: _corpus_con_parentesis())
    sin, _ = _statuses('En "Con coro": "Me voy a la calle y no vuelvo hasta que salga el sol".')
    con, _ = _statuses('En "Con coro": "Me voy a la calle, si me escapo, ve a buscarme".')
    assert list(sin.values()) == ["ok"] and list(con.values()) == ["ok"]


def test_sin_parentesis_no_cuela_un_verso_inventado(monkeypatch):
    monkeypatch.setattr(lg, "_load_songs", lambda db: _corpus_con_parentesis())
    _, rep = _statuses('En "Poema sobrecogido" canta: '
                       '"Salgo desde nada y vuelvo a la cama de siempre".')
    assert not rep.is_clean


def test_sin_parentesis():
    assert lg.sin_parentesis("Una letra sin nada aparte") == ""
    assert lg.sin_parentesis("Salgo desde nada (Eh-eh, eh-ah)\nY veo") == "salgo desde nada y veo"
    assert lg.sin_parentesis("Uno (\nAh\n) dos") == "uno dos"
