"""Cómo suena una canción, MEDIDO en su audio de estudio, y qué de eso se puede afirmar.

Los análisis de canción caían en el juez por «los tiempos se enumeran, no dice cómo
suena» (medición del 16-12-2026: las 8 canciones). La letra sincronizada ya daba los
tiempos (`song_facts.estructura`); lo que faltaba es el sonido, y está en el audio.

La medida la hace la Mac (`scripts.audio.medir_canciones`) y vive en bruto en
`song_audio_facts`. Aquí se decide qué se afirma, con las reglas que salieron de la
muestra del 16-12-2026 (9 canciones, `data/correcciones/audio_muestra_20261216/`):

- **Tonalidad**: la del audio (Krumhansl-Schmuckler sobre el croma medio) solo si
  coincide con TODAS las referencias independientes que haya (songbpm y las
  transcripciones de acordes) y hay al menos una. En la muestra coincidía con songbpm
  5 de 5 y con los acordes 4 de 8. Dos transcripciones idénticas son una copia y
  cuentan como una: acordesweb copia a lacuerda letra por letra.
- **Tempo**: solo si el del audio y el de songbpm coinciden con ±3 %. En la muestra
  fallaban 2 de 5 en proporción 3:2 (112 frente a 164), y ahí no se sabe quién acierta.
- **Intensidad**: solo lo que se mueve 6 dB o más, que es lo que se oye en un disco
  comprimido (las estrofas se mueven ±2-3 dB): una introducción baja, un tramo sin
  voz que destaca, una subida (ligada al verso que arranca ahí) y un final que se
  apaga. Nunca qué instrumento suena.

Todo es determinista y sin red: lo que no se mide o no se corrobora, no se dice.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata

import numpy as np

NOTAS = ["do", "do#", "re", "mib", "mi", "fa", "fa#", "sol", "lab", "la", "sib", "si"]
_CLASE = {"do": 0, "do#": 1, "reb": 1, "re": 2, "re#": 3, "mib": 3, "mi": 4, "fa": 5,
          "fa#": 6, "solb": 6, "sol": 7, "sol#": 8, "lab": 8, "la": 9, "la#": 10, "sib": 10,
          "si": 11}
_INGLES = {"C": "do", "D": "re", "E": "mi", "F": "fa", "G": "sol", "A": "la", "B": "si"}
# Perfiles de Krumhansl-Kessler desde do.
PERFIL_MAYOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
PERFIL_MENOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])

UMBRAL_DB = 6.0          # lo que se mueve menos que esto no se afirma
FUERTE_DB = 10.0         # desde aquí, para el redactor, «mucho» / «con fuerza»
MARGEN_TEMPO = 0.03      # tempo del audio frente al de referencia
HUECO_S = 12             # sin verso nuevo durante esto = tramo sin voz
LINEA_S = 4              # lo que dura, más o menos, una línea cantada
MIN_TRAMO_S = 8          # un tramo más corto no da para decir nada
VENTANA = 16             # ventanas de intensidad para suavizar (16 × 0,5 s = 8 s)
SILENCIO_DB = -50.0      # por debajo, en los bordes del audio, no suena nada (silencio digital)


# --------------------------------------------------------------------------- #
# Tonalidad
# --------------------------------------------------------------------------- #
def tonalidad_de_perfil(perfil) -> tuple[str, float] | None:
    """(«la mayor», margen sobre la segunda) de un perfil de 12 clases de altura."""
    pc = np.asarray(perfil, dtype=float)
    if pc.shape != (12,) or not pc.any() or np.allclose(pc, pc[0]):
        return None
    ranking = sorted(
        ((f"{NOTAS[i]} {modo}", float(np.corrcoef(pc, np.roll(p, i))[0, 1]))
         for i in range(12) for modo, p in (("mayor", PERFIL_MAYOR), ("menor", PERFIL_MENOR))),
        key=lambda x: -x[1])
    return ranking[0][0], round(ranking[0][1] - ranking[1][1], 3)


# Raíz, alteración, menor y lo que puede llevar detrás un acorde (7, maj7, sus4, add9,
# /bajo). Nada más: con un sufijo libre, «Ah» o «Eh» solos en una línea eran LA y MI.
_RAIZ = r"(?:DO|RE|MI|FA|SOL|LA|SI|[A-G])(?:#|b)?"
_ACORDE = re.compile(r"^(DO|RE|MI|FA|SOL|LA|SI|[A-G])(#|b)?(m(?!aj))?"
                     r"((?:maj|dim|aug|sus|add|[0-9]|\+)*(?:/" + _RAIZ + r")?)$")


def acordes_de_texto(texto: str) -> list[str]:
    """Los acordes de una transcripción, en orden y en notación latina («LAm», «FA#»).
    Solo cuentan las líneas que son ENTERAS acordes: una línea de letra con «La» o «Mi»
    dentro no es un acorde."""
    out = []
    for linea in (texto or "").splitlines():
        toks = linea.replace("*", "").replace("\xa0", " ").split()
        if toks and all(_ACORDE.match(t) for t in toks):
            for t in toks:
                m = _ACORDE.match(t)
                raiz = _INGLES.get(m.group(1), m.group(1).lower()).upper()
                out.append(f"{raiz}{m.group(2) or ''}{'m' if m.group(3) else ''}")
    return out


def huella_de_acordes(acordes: list[str]) -> str:
    """Igual en dos webs = la misma transcripción copiada."""
    return hashlib.sha1(" ".join(acordes).encode()).hexdigest()[:16]


def tonalidad_de_acordes(conteo: dict[str, int]) -> tuple[str, float] | None:
    """Tonalidad de una transcripción por las notas de sus tríadas, pesadas por uso."""
    pc = np.zeros(12)
    for acorde, n in (conteo or {}).items():
        menor = acorde.endswith("m")
        raiz = (acorde[:-1] if menor else acorde).lower()
        if raiz not in _CLASE:
            continue
        for iv in ((0, 3, 7) if menor else (0, 4, 7)):
            pc[(_CLASE[raiz] + iv) % 12] += n
    return tonalidad_de_perfil(pc)


def tonalidad_inglesa(nota: str, modo: str) -> str | None:
    """«E», «minor» → «mi menor». «F♯»/«F#» y «B♭»/«Bb» valen."""
    m = re.fullmatch(r"([A-G])([#♯b♭]?)", (nota or "").strip())
    if not m or (modo or "").lower() not in ("major", "minor"):
        return None
    clase = _CLASE[_INGLES[m.group(1)]] + {"#": 1, "♯": 1, "b": -1, "♭": -1}.get(m.group(2), 0)
    return f"{NOTAS[clase % 12]} {'mayor' if modo.lower() == 'major' else 'menor'}"


def _misma(a: str, b: str) -> bool:
    na, ma = a.rsplit(" ", 1)
    nb, mb = b.rsplit(" ", 1)
    return _CLASE.get(na) == _CLASE.get(nb) and ma == mb


def tonalidad_afirmable(medida: dict, referencias: dict) -> str | None:
    audio = tonalidad_de_perfil((medida or {}).get("croma") or [])
    if not audio:
        return None
    independientes: list[str] = []
    sb = (referencias or {}).get("songbpm") or {}
    if sb.get("tonalidad"):
        independientes.append(sb["tonalidad"])
    vistas: set[str] = set()
    for a in (referencias or {}).get("acordes") or []:
        if not a.get("conteo") or a.get("huella") in vistas:
            continue
        vistas.add(a.get("huella"))
        t = tonalidad_de_acordes(a["conteo"])
        if t:
            independientes.append(t[0])
    if independientes and all(_misma(audio[0], k) for k in independientes):
        return audio[0]
    return None


def tempo_afirmable(medida: dict, referencias: dict) -> int | None:
    tempo = (medida or {}).get("tempo")
    ref = ((referencias or {}).get("songbpm") or {}).get("tempo")
    if not tempo or not ref:
        return None
    return int(round(tempo)) if abs(tempo - ref) / ref <= MARGEN_TEMPO else None


# --------------------------------------------------------------------------- #
# Intensidad, casada con la letra
# --------------------------------------------------------------------------- #
def _mmss(seg: float) -> str:
    seg = int(round(seg))
    return f"{seg // 60}:{seg % 60:02d}"


def _media(rms: np.ndarray, hop: float, a: float, b: float) -> float | None:
    i, j = int(a / hop), int(b / hop)
    trozo = rms[max(0, i):max(0, j)]
    return float(trozo.mean()) if trozo.size else None


def tramos(inicios: list[float], duracion: float) -> list[tuple[str, float, float]]:
    """Intro, bloques de versos, tramos sin voz y final, por los arranques de verso."""
    if not inicios:
        return []
    ini = sorted(set(inicios))
    out = [("intro", 0.0, ini[0])]
    bloque = ini[0]
    for a, b in zip(ini, ini[1:], strict=False):
        if b - a >= HUECO_S:
            out.append(("versos", bloque, a + LINEA_S))
            out.append(("sin_voz", a + LINEA_S, b))
            bloque = b
    out.append(("versos", bloque, ini[-1] + LINEA_S))
    out.append(("final", ini[-1] + LINEA_S, duracion))
    return [t for t in out if t[2] - t[1] >= 1]


def subidas(rms: np.ndarray, hop: float) -> list[tuple[float, float]]:
    """(segundo, dB) donde la media de los 8 s siguientes supera en UMBRAL_DB o más a la
    de los 8 s anteriores. El segundo es la frontera entre las dos ventanas, tomada en
    el PICO de cada tramo que pasa el umbral (el primer cruce cae antes de la subida y
    la ataba al verso de antes). Una por cada 20 s como mucho.

    Las medias son de ventanas enteras: rellenar los bordes con ceros (0 dB, el máximo)
    fabricaba una subida en el último tramo de todas las canciones.

    Una subida cuyo pico cae en la PRIMERA frontera posible no se da: la subida empieza
    antes de lo que la ventana alcanza a fechar, y todas salían «hacia el 0:08» (23 de
    92 canciones medidas el 18-12-2026). Lo que se oye ahí lo cuenta la intro baja."""
    if rms.size < 3 * VENTANA:
        return []
    media = np.convolve(rms, np.ones(VENTANA) / VENTANA, mode="valid")  # media[k] = rms[k:k+V]
    sube = media[VENTANA:] - media[:-VENTANA]                            # frontera en k+V
    out: list[tuple[float, float]] = []
    k = 0
    while k < sube.size:
        if sube[k] < UMBRAL_DB:
            k += 1
            continue
        fin = k
        while fin + 1 < sube.size and sube[fin + 1] >= UMBRAL_DB:
            fin += 1
        pico = k + int(np.argmax(sube[k:fin + 1]))
        seg = (pico + VENTANA) * hop
        if pico > 0 and (not out or seg - out[-1][0] > 20):
            out.append((seg, float(sube[pico])))
        k = fin + 1
    return out


def sonando(rms: np.ndarray) -> tuple[int, int] | None:
    """Primer y último índice en que suena algo (por encima de SILENCIO_DB), o None.

    Los audios de YouTube traen a menudo 1-4 s de silencio digital (−65 a −80 dB) al
    principio y al final, y Standby 36 s al final. Contado como música, ese silencio
    fabricaba subidas («Lucha contigo sube 27 dB hacia el 0:08»: silencio hasta el 0:03
    y la canción plana) y finales que «se apagan» donde la canción acaba en seco."""
    suena = np.flatnonzero(rms > SILENCIO_DB)
    if suena.size == 0:
        return None
    return int(suena[0]), int(suena[-1])


def _cuanto(db: float) -> str:
    """Cómo se oye una diferencia, para el redactor (que no escribe decibelios)."""
    # Redondeado igual que la cifra de la revisión: «10 dB» allí es «mucho» aquí.
    return "mucho" if round(db) >= FUERTE_DB else "bastante"


def intensidad(medida: dict, lineas: list[tuple[float, str]], duracion: float,
               *, para_redactor: bool = False) -> list[str]:
    """Las frases de intensidad que se pueden afirmar. `lineas`: (segundo, verso).

    Con `para_redactor`, sin cifras: «suena mucho más baja», «sube con fuerza». Las
    cifras se quedan en la revisión en seco del importador. El 17-12-2026 el redactor
    copiaba «9 dB por debajo de la media» aunque su encargo le pedía no hacerlo, y el
    juez lo leía como ficha técnica, no como lectura de la canción."""
    rms = np.asarray((medida or {}).get("rms_db") or [], dtype=float)
    hop = float((medida or {}).get("hop_s") or 0.5)
    lineas = sorted((float(t), (v or "").strip()) for t, v in lineas if t is not None)
    if rms.size == 0 or len(lineas) < 4:
        return []
    bordes = sonando(rms)
    if bordes is None:
        return []
    # Solo cuenta lo que suena: el silencio digital de los bordes no es la canción.
    i0, i1 = bordes
    desde, hasta = i0 * hop, (i1 + 1) * hop
    if lineas[-1][0] >= min(duracion, hasta) - 2:
        # La letra está sincronizada con otra grabación (más larga): ligar la intensidad
        # a sus versos los ataría a lo que no suena ahí.
        return []
    media = float(rms[i0:i1 + 1].mean())
    ts = [(tipo, max(a, desde), min(b, hasta))
          for tipo, a, b in tramos([t for t, _ in lineas], duracion)]
    estrofas = [m for tipo, a, b in ts if tipo == "versos"
                for m in [_media(rms, hop, a, b)] if m is not None]
    media_estrofas = float(np.mean(estrofas)) if estrofas else media
    partes: list[str] = []
    entra_la_voz = None  # si la intro baja ya se ha contado, su subida es el mismo hecho
    for tipo, a, b in ts:
        if b - a < MIN_TRAMO_S:
            continue
        m = _media(rms, hop, a, b)
        if m is None:
            continue
        if tipo == "intro" and m - media <= -UMBRAL_DB:
            entra_la_voz = b
            if para_redactor:
                partes.append(f"la introducción, antes de que entre la voz en el {_mmss(b)}, "
                              f"suena {_cuanto(abs(m - media))} más baja que el resto de la "
                              "canción")
            else:
                partes.append(f"la introducción, antes de que entre la voz en el {_mmss(b)}, "
                              f"va {abs(m - media):.0f} dB por debajo de la media de la canción")
        elif tipo == "sin_voz" and abs(m - media_estrofas) >= UMBRAL_DB:
            if para_redactor:
                como = "fuerte" if m > media_estrofas else "bajo"
                partes.append(f"el tramo sin voz del {_mmss(a)} al {_mmss(b)} suena "
                              f"{_cuanto(abs(m - media_estrofas))} más {como} que las estrofas")
            else:
                lado = "por encima" if m > media_estrofas else "por debajo"
                partes.append(f"el tramo sin voz del {_mmss(a)} al {_mmss(b)} va "
                              f"{abs(m - media_estrofas):.0f} dB {lado} de las estrofas")
        elif tipo == "final" and m - media <= -UMBRAL_DB:
            if para_redactor:
                partes.append("tras el último verso la canción se apaga: el final suena "
                              f"{_cuanto(abs(m - media))} más bajo que el resto")
            else:
                partes.append(f"tras el último verso la canción se apaga: el final va "
                              f"{abs(m - media):.0f} dB por debajo de la media")
    for seg_rel, db in subidas(rms[i0:i1 + 1], hop):
        seg = desde + seg_rel
        if entra_la_voz is not None and abs(seg - entra_la_voz) <= 6:
            continue
        # El verso que la recibe es el que arranca junto a la frontera (un redoble suele
        # adelantarse un poco al verso).
        cerca = [(abs(t - seg), v) for t, v in lineas if seg - 2 <= t <= seg + 6 and v]
        verso = min(cerca)[1] if cerca else None
        cuando = f", cuando arranca «{verso}»" if verso else ", en un tramo sin verso nuevo"
        if para_redactor:
            fuerza = "con fuerza" if round(db) >= FUERTE_DB else "de forma clara"
            partes.append(f"hacia el {_mmss(seg)} la canción sube {fuerza}{cuando}")
        else:
            partes.append(f"hacia el {_mmss(seg)} la canción sube {db:.0f} dB{cuando}")
    return partes


def sonido(medida: dict, referencias: dict, lineas: list[tuple[float, str]],
           duracion: float | None, *, para_redactor: bool = False) -> str | None:
    """La línea de «cómo suena» de una canción, o None si no hay nada afirmable.

    Con `para_redactor`: sin cifras de intensidad y con los momentos ligados a la letra
    DELANTE. La tonalidad y el tempo van al final: si abren la línea, el redactor abre
    el texto con ellos y el juez lo lee como ficha («los datos de tempo, tonalidad y
    niveles no se conectan con una lectura de la canción», Correcaminos, 17-12-2026)."""
    duracion = float(duracion or (medida or {}).get("duracion") or 0)
    ficha: list[str] = []
    tono = tonalidad_afirmable(medida, referencias)
    if tono:
        ficha.append(f"está en {tono}")
    tempo = tempo_afirmable(medida, referencias)
    if tempo:
        ficha.append(f"va a unos {tempo} pulsos por minuto")
    momentos = intensidad(medida, lineas, duracion, para_redactor=para_redactor) if duracion else []
    if not para_redactor:
        return "; ".join(ficha + momentos) or None
    partes = list(momentos)
    if ficha:
        partes.append("la grabación " + " y ".join(ficha))
    return "; ".join(partes) or None


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", (s or "").lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9ñ]+", " ", s).strip()


def sonido_de_cancion(db, song):
    """El `DatoCancion` de sonido de una canción, o None si no está medida o no hay
    nada que afirmar."""
    from sqlalchemy import select

    from app.db.models import Line, SongAudioFacts
    from app.services.song_facts import DatoCancion

    fila = db.execute(select(SongAudioFacts).where(
        SongAudioFacts.song_id == song.id, SongAudioFacts.estado == "medido")).scalar_one_or_none()
    if fila is None or not fila.medida:
        return None
    lineas = db.execute(select(Line.start_seconds, Line.text).where(Line.song_id == song.id)
                        .order_by(Line.line_index)).all()
    valor = sonido(fila.medida, fila.referencias or {}, [tuple(x) for x in lineas],
                   fila.duracion_audio, para_redactor=True)
    if not valor:
        return None
    return DatoCancion("sonido", valor, [{"fuente": "audio de estudio",
                                          "dato": "medido", "youtube_id": fila.youtube_id}])
