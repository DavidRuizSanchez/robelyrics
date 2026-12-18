"""Reglas de «cómo suena» (`song_audio`): qué se afirma de la medida del audio.

Las curvas de intensidad son sintéticas (la muestra del 16-12-2026 se guardó ya
resumida en tramos, sin `rms_db`); los umbrales son los que salieron de esa muestra.
"""
import numpy as np

from app.services import song_audio as sa
from app.services.song_facts import DatoCancion

HOP = 0.5


def _croma(tonalidad: str) -> list[float]:
    nota, modo = tonalidad.rsplit(" ", 1)
    perfil = sa.PERFIL_MAYOR if modo == "mayor" else sa.PERFIL_MENOR
    return list(np.roll(perfil, sa._CLASE[nota]))


def _curva(duracion: float, tramos: list[tuple[float, float, float]], base=-12.0):
    """rms_db cada 0,5 s: `base` salvo en los tramos (desde, hasta, dB)."""
    rms = np.full(int(duracion / HOP), base)
    for a, b, db in tramos:
        rms[int(a / HOP):int(b / HOP)] = db
    return list(rms)


def _lineas(desde: float, hasta: float, cada: float = 4.0):
    return [(t, f"verso {int(t)}") for t in np.arange(desde, hasta + 0.01, cada)]


# --------------------------------------------------------------------------- #
# Acordes y tonalidad
# --------------------------------------------------------------------------- #
def test_solo_cuentan_las_lineas_que_son_enteras_acordes():
    texto = "Am   F   C   G\nLa luna se esconde\nMI  LAm7  RE/FA#\nAh\nEh   Ah\nDO"
    assert sa.acordes_de_texto(texto) == ["LAm", "FA", "DO", "SOL", "MI", "LAm", "RE", "DO"]


def test_una_interjeccion_no_es_un_acorde():
    # Con sufijo libre, «Ah» y «Eh» solos en una línea salían como LA y MI.
    assert sa.acordes_de_texto("Ah\nEh\nOh, oh") == []


def test_la_misma_transcripcion_da_la_misma_huella():
    a = sa.acordes_de_texto("Am F C G")
    assert sa.huella_de_acordes(a) == sa.huella_de_acordes(sa.acordes_de_texto("LAm FA DO SOL"))
    assert sa.huella_de_acordes(a) != sa.huella_de_acordes(sa.acordes_de_texto("Am F G C"))


def test_tonalidad_inglesa():
    assert sa.tonalidad_inglesa("E", "minor") == "mi menor"
    assert sa.tonalidad_inglesa("F♯", "Major") == "fa# mayor"
    assert sa.tonalidad_inglesa("Bb", "major") == "sib mayor"
    assert sa.tonalidad_inglesa("C", "dorian") is None
    assert sa.tonalidad_inglesa("H", "major") is None


def test_tonalidad_de_acordes():
    assert sa.tonalidad_de_acordes({"LA": 8, "RE": 4, "MI": 4})[0] == "la mayor"
    assert sa.tonalidad_de_acordes({"MIm": 8, "DO": 3, "SOL": 3, "RE": 2})[0] == "mi menor"


def test_la_tonalidad_del_audio_se_afirma_si_coincide_con_todas_las_referencias():
    medida = {"croma": _croma("la mayor")}
    refs = {"songbpm": {"tonalidad": "la mayor"},
            "acordes": [{"conteo": {"LA": 8, "RE": 4, "MI": 4}, "huella": "a"}]}
    assert sa.tonalidad_afirmable(medida, refs) == "la mayor"


def test_una_referencia_que_contradice_tumba_la_tonalidad():
    medida = {"croma": _croma("la mayor")}
    refs = {"songbpm": {"tonalidad": "la mayor"},
            "acordes": [{"conteo": {"MIm": 8, "DO": 3, "SOL": 3}, "huella": "b"}]}
    assert sa.tonalidad_afirmable(medida, refs) is None


def test_sin_referencias_no_se_afirma_la_tonalidad():
    assert sa.tonalidad_afirmable({"croma": _croma("la mayor")}, {}) is None


def test_las_copias_cuentan_una_vez():
    # acordesweb copia a lacuerda: la segunda transcripción idéntica no se vuelve a leer.
    medida = {"croma": _croma("mi menor")}
    copia = {"conteo": {"MIm": 8, "DO": 3, "SOL": 3, "RE": 2}, "huella": "misma"}
    assert sa.tonalidad_afirmable(medida, {"acordes": [copia, dict(copia)]}) == "mi menor"


def test_un_croma_plano_no_da_tonalidad():
    assert sa.tonalidad_de_perfil([1.0] * 12) is None
    assert sa.tonalidad_de_perfil([0.0] * 12) is None


# --------------------------------------------------------------------------- #
# Tempo
# --------------------------------------------------------------------------- #
def test_tempo_con_margen_del_tres_por_ciento():
    assert sa.tempo_afirmable({"tempo": 123.0}, {"songbpm": {"tempo": 120}}) == 123
    assert sa.tempo_afirmable({"tempo": 124.0}, {"songbpm": {"tempo": 120}}) is None


def test_tempo_en_proporcion_tres_a_dos_no_se_afirma():
    # En la muestra, 112 frente a 164: no se sabe quién acierta.
    assert sa.tempo_afirmable({"tempo": 112.3}, {"songbpm": {"tempo": 164}}) is None


def test_sin_songbpm_no_hay_tempo():
    assert sa.tempo_afirmable({"tempo": 120.0}, {}) is None


# --------------------------------------------------------------------------- #
# Intensidad, ligada a la letra
# --------------------------------------------------------------------------- #
def test_introduccion_baja_antes_de_la_voz():
    medida = {"rms_db": _curva(120, [(0, 20, -24)]), "hop_s": HOP}
    frases = sa.intensidad(medida, _lineas(20, 100), 120)
    assert frases[0].startswith("la introducción, antes de que entre la voz en el 0:20")
    # La subida al entrar la voz es el mismo hecho: no se cuenta dos veces.
    assert not any("sube" in f for f in frases)


def test_la_subida_se_liga_al_verso_que_arranca_ahi():
    medida = {"rms_db": _curva(120, [(0, 60, -18), (60, 120, -8)]), "hop_s": HOP}
    lineas = _lineas(20, 56) + [(60.0, "y ahora entra el estribillo")] + _lineas(64, 100)
    frases = sa.intensidad(medida, lineas, 120)
    subida = [f for f in frases if "sube" in f]
    assert subida == ["hacia el 1:00 la canción sube 10 dB, cuando arranca "
                      "«y ahora entra el estribillo»"]


def test_el_final_de_la_curva_no_fabrica_una_subida():
    # Con el suavizado relleno de ceros (0 dB, el máximo) todas las canciones «subían»
    # en sus últimos segundos.
    medida = {"rms_db": _curva(120, []), "hop_s": HOP}
    assert sa.subidas(np.asarray(medida["rms_db"]), HOP) == []
    assert sa.intensidad(medida, _lineas(10, 100), 120) == []


def test_el_final_que_se_apaga():
    medida = {"rms_db": _curva(120, [(104, 120, -30)]), "hop_s": HOP}
    frases = sa.intensidad(medida, _lineas(10, 100), 120)
    assert any(f.startswith("tras el último verso la canción se apaga") for f in frases)


def test_el_silencio_del_principio_no_fabrica_una_subida():
    # Lucha contigo (18-12-2026): silencio digital hasta el 0:03 y la canción plana daba
    # «hacia el 0:08 la canción sube 27 dB».
    medida = {"rms_db": _curva(120, [(0, 3.5, -70)]), "hop_s": HOP}
    assert sa.intensidad(medida, _lineas(10, 100), 120) == []


def test_el_silencio_del_final_no_es_que_se_apague():
    # Standby trae 36 s de silencio tras la última nota: acabar en seco no es apagarse.
    medida = {"rms_db": _curva(150, [(104, 150, -80)]), "hop_s": HOP}
    assert sa.intensidad(medida, _lineas(10, 100), 150) == []


def test_el_final_que_se_apaga_antes_del_silencio():
    medida = {"rms_db": _curva(150, [(104, 124, -30), (124, 150, -80)]), "hop_s": HOP}
    frases = sa.intensidad(medida, _lineas(10, 100), 150)
    assert any(f.startswith("tras el último verso la canción se apaga") for f in frases)


def test_la_intro_baja_no_cuenta_el_silencio_de_delante():
    medida = {"rms_db": _curva(120, [(0, 3, -70), (3, 20, -24)]), "hop_s": HOP}
    frases = sa.intensidad(medida, _lineas(20, 100), 120)
    # Contando el silencio, la intro salía 16 dB por debajo; sin él, 10.
    assert frases == ["la introducción, antes de que entre la voz en el 0:20, va 10 dB "
                      "por debajo de la media de la canción"]


def test_una_subida_en_la_primera_frontera_no_se_puede_fechar():
    rms = np.asarray(_curva(120, [(0, 6, -30)]))
    assert sa.subidas(rms, HOP) == []


def test_sin_nada_que_suene_no_hay_intensidad():
    medida = {"rms_db": _curva(120, [], base=-80), "hop_s": HOP}
    assert sa.intensidad(medida, _lineas(10, 100), 120) == []


def test_tramo_sin_voz_que_destaca():
    medida = {"rms_db": _curva(140, [(54, 80, -4)]), "hop_s": HOP}
    lineas = _lineas(10, 50) + _lineas(80, 120)
    frases = sa.intensidad(medida, lineas, 140)
    assert any(f.startswith("el tramo sin voz del 0:54 al 1:20 va 8 dB por encima")
               for f in frases)


def test_lo_que_se_mueve_menos_de_seis_db_no_se_dice():
    medida = {"rms_db": _curva(120, [(0, 20, -16), (60, 120, -8)], base=-12), "hop_s": HOP}
    assert sa.intensidad(medida, _lineas(20, 100), 120) == []


def test_con_pocas_lineas_no_hay_intensidad():
    medida = {"rms_db": _curva(120, [(0, 20, -30)]), "hop_s": HOP}
    assert sa.intensidad(medida, _lineas(20, 28), 120) == []


def test_letra_sincronizada_con_otra_grabacion():
    # El último verso cae después de que acabe este audio: los tiempos son de otra toma.
    medida = {"rms_db": _curva(120, [(0, 20, -30)]), "hop_s": HOP}
    assert sa.intensidad(medida, _lineas(20, 130), 120) == []


# --------------------------------------------------------------------------- #
# La línea entera
# --------------------------------------------------------------------------- #
def test_sonido_junta_lo_afirmable():
    medida = {"croma": _croma("la mayor"), "tempo": 121.0,
              "rms_db": _curva(120, [(0, 20, -24)]), "hop_s": HOP}
    refs = {"songbpm": {"tonalidad": "la mayor", "tempo": 120}}
    linea = sa.sonido(medida, refs, _lineas(20, 100), 120)
    assert linea.startswith("está en la mayor; va a unos 121 pulsos por minuto; "
                            "la introducción")


def test_sin_nada_afirmable_no_hay_linea():
    medida = {"croma": _croma("la mayor"), "tempo": 112.0, "rms_db": _curva(120, []),
              "hop_s": HOP}
    refs = {"songbpm": {"tonalidad": "mi menor", "tempo": 164}}
    assert sa.sonido(medida, refs, _lineas(20, 100), 120) is None


def test_rotulo_del_dato():
    dato = DatoCancion("sonido", "está en la mayor", [])
    assert dato.linea() == ("Cómo suena la grabación (medido sobre su audio de estudio): "
                            "está en la mayor.")


# --------------------------------------------------------------------------- #
# Importar: no degradar y no casar la medida de otro vídeo
# --------------------------------------------------------------------------- #
def test_importar_no_degrada_ni_importa_otro_video():
    from types import SimpleNamespace

    from scripts.audio.importar_medidas import decidir

    song = SimpleNamespace(youtube_id="abc")
    medida = SimpleNamespace(estado="medido")
    assert decidir({"estado": "medido", "youtube_id": "abc"}, None, song) is None
    assert decidir({"estado": "medido", "youtube_id": "abc"}, medida, song) is None
    assert "ya estaba medida" in decidir({"estado": "bloqueado", "youtube_id": "abc"},
                                         medida, song)
    assert "otro audio" in decidir({"estado": "medido", "youtube_id": "xyz"}, None, song)
    assert decidir({"estado": "raro", "youtube_id": "abc"}, None, song)
    assert decidir({"estado": "medido", "youtube_id": "abc"}, None, None)


# --------------------------------------------------------------------------- #
# Referencias de la Mac (medir_canciones): coletilla, alteraciones e identificación
# --------------------------------------------------------------------------- #
# Texto real de songbpm.com/@extremoduro/emparedado (17-12-2026), recortado.
_SONGBPM_EMPAREDADO = (
    "<title>BPM and key for Emparedado by Extremoduro | Tempo for Emparedado</title>"
    "<p>Emparedado is a neutral song by Extremoduro with a tempo of 181 BPM. It can also "
    "be used half-time at 91 BPM. The track runs 4 minutes and 14 seconds long with a "
    "F♯/G♭ key and a minor mode.</p><dd>Duration 4:14</dd>")


def test_titulos_de_busqueda_quita_la_coletilla():
    from scripts.audio.medir_canciones import titulos_de_busqueda

    assert titulos_de_busqueda("Emparedado (Rock transgresivo)") == [
        "Emparedado (Rock transgresivo)", "Emparedado"]
    assert titulos_de_busqueda("So payaso") == ["So payaso"]


def test_songbpm_lee_la_alteracion_doble_y_busca_sin_coletilla(monkeypatch):
    import scripts.audio.medir_canciones as mc

    pedidas = []

    def falso_pedir(url):
        pedidas.append(url)
        return (200, _SONGBPM_EMPAREDADO) if url.endswith("/emparedado") else (404, "")

    monkeypatch.setattr(mc, "pedir", falso_pedir)
    r = mc.songbpm("extremoduro", "Emparedado (Rock transgresivo)")
    assert r["tempo"] == 181 and r["tonalidad"] == "fa# menor" and r["duracion"] == 254
    assert pedidas[-1].endswith("/@extremoduro/emparedado")


def test_las_webs_de_referencia_reciben_un_agente_identificado(monkeypatch):
    import scripts.audio.medir_canciones as mc

    vistas = []

    class Respuesta:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"ok"

    def falso_urlopen(peticion, timeout):
        vistas.append(peticion.get_header("User-agent"))
        return Respuesta()

    monkeypatch.setattr(mc, "PAUSA_WEB_S", 0)
    monkeypatch.setattr(mc.urllib.request, "urlopen", falso_urlopen)
    assert mc.pedir("https://songbpm.com/x") == (200, "ok")
    assert vistas == [mc.USER_AGENT] and "entreinteriores" in mc.USER_AGENT


# --------------------------------------------------------------------------- #
# Lo que le llega al redactor: sin cifras y con los momentos delante (17-12-2026)
# --------------------------------------------------------------------------- #
def test_al_redactor_no_le_llegan_decibelios():
    medida = {"rms_db": _curva(140, [(0, 20, -24), (54, 80, -4), (124, 140, -30)]),
              "hop_s": HOP}
    lineas = _lineas(20, 50) + _lineas(80, 120)
    frases = sa.intensidad(medida, lineas, 140, para_redactor=True)
    assert frases and not any("dB" in f for f in frases)
    assert frases[0].startswith("la introducción, antes de que entre la voz en el 0:20, "
                                "suena mucho más baja")
    assert any(f.startswith("el tramo sin voz del 0:52 al 1:20 suena bastante más fuerte")
               for f in frases)
    assert any(f.endswith("el final suena mucho más bajo que el resto") for f in frases)


def test_al_redactor_la_subida_se_dice_como_se_oye():
    medida = {"rms_db": _curva(120, [(0, 60, -18), (60, 120, -8)]), "hop_s": HOP}
    lineas = _lineas(20, 56) + [(60.0, "y ahora entra el estribillo")] + _lineas(64, 100)
    subida = [f for f in sa.intensidad(medida, lineas, 120, para_redactor=True) if "sube" in f]
    assert subida == ["hacia el 1:00 la canción sube con fuerza, cuando arranca "
                      "«y ahora entra el estribillo»"]


def test_al_redactor_los_momentos_van_antes_que_la_tonalidad():
    medida = {"croma": _croma("la mayor"), "tempo": 121.0,
              "rms_db": _curva(120, [(0, 20, -24)]), "hop_s": HOP}
    refs = {"songbpm": {"tonalidad": "la mayor", "tempo": 120}}
    linea = sa.sonido(medida, refs, _lineas(20, 100), 120, para_redactor=True)
    assert linea.startswith("la introducción")
    assert linea.endswith("la grabación está en la mayor y va a unos 121 pulsos por minuto")
    assert "dB" not in linea
    # La revisión en seco conserva las cifras.
    assert "dB" in sa.sonido(medida, refs, _lineas(20, 100), 120)


def test_el_sonido_medido_cubre_la_musica_del_liston():
    from app.services.piece_checklist import liston
    hechos = ("«X» es una canción de Extremoduro, del disco «Y» (1996).\n"
              "Cómo suena la grabación (medido sobre su audio de estudio): la introducción…")
    lst = liston("song-analysis", hechos, set())
    assert "musica" in {p.clave for p in lst.exigibles}
