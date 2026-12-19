"""Un mismo listón para quien escribe, quien recorta y quien juzga una pieza del blog.

Plan del blog (18-11-2026). El post del 10.º aniversario de «Destrozares» se escribió
con un encargo que pedía «el sello», el filtro de foco le quitó la sección «El lugar
del álbum en la obra de Robe» (que el encargo y la rúbrica exigían) y el juez lo
descartó por no dar «fecha de publicación ni contexto de grabación, ni el sello». Tres
piezas leyendo tres listas distintas, y una de ellas pedía un dato que nadie había
buscado.

Aquí vive la lista por tipo de pieza. Cada punto dice qué hecho duro lo cubre: si el
hecho está, se exige; si no está en ninguna fuente, se quita del encargo y se le dice
al juez que no consta, para que no castigue lo que no se puede escribir.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Punto:
    clave: str
    encargo: str            # lo que se le pide al redactor
    # Prefijos de línea de los hechos duros que lo cubren. Vacío = siempre se puede
    # escribir con el material (no depende de un dato concreto).
    cubierto_por: tuple[str, ...] = ()
    # Si ningún hecho duro lo cubre, qué se le pregunta al corpus para buscarlo
    # («{t}» = el título, «{a}» = el artista). Un punto sin consultas y sin hecho, no se exige.
    consultas: tuple[str, ...] = ()
    # Y qué se busca en la WEB si el corpus no lo trae (David, 01-12-2026: el análisis
    # musical de una canción no está en el corpus; se busca online). Lo encontrado entra
    # como fondo y solo se afirma lo que `corroborar` confirma.
    web: tuple[str, ...] = ()


LISTAS: dict[str, tuple[Punto, ...]] = {
    "album-anniversary": (
        Punto("fecha", "la fecha de publicación exacta", ("Fecha de publicación:",)),
        Punto("sello", "el sello que lo editó", ("Sello:",)),
        Punto("produccion", "quién participó en la producción", ("Producción:",)),
        Punto("grabacion", "la grabación: cuándo, dónde y con quién",
              ("Grabación:",),
              ("cómo se grabó el disco {t}", "estudio y producción de {t}")),
        # David (18-11-2026), tras leer «Se nos lleva el aire»: «enumerar canciones y decir
        # los versos que tienen cansa». Dos o tres con algo que contar, no el tracklist.
        Punto("canciones", "las canciones que tengan algo que contar (NO un repaso del "
              "tracklist canción-verso): por qué importan, qué quieren decir sus versos (con "
              "algún verso LITERAL explicado), nombradas por su TÍTULO", ("Tracklist",)),
        Punto("curiosidades", "las anécdotas y los detalles curiosos del disco (cómo nació, "
              "el título, la portada, el videoclip, lo que contó Robe, los directos)", (),
              ("anécdotas y curiosidades del disco {t}", "Robe cuenta cómo nació el disco {t}",
               "portada y título del disco {t}", "videoclip y presentación de {t}")),
        Punto("sonido", "el sonido y la formación que lo toca", (),
              ("sonido y arreglos del disco {t}", "músicos que tocan en {t}")),
        Punto("recepcion", "cómo se recibió (primer sencillo, ventas, listas) si consta",
              ("Listas:", "Certificación:", "Primer sencillo:")),
        # La muerte de Robe NO se exige aquí (David, 18-11-2026: solo donde merece ir).
        Punto("trayectoria", "su lugar en la trayectoria (los discos de antes y de "
              "después), en una o dos frases", ("Discografía:",)),
    ),
}


# «Cómo se hizo un disco» (idea de catálogo) pide lo mismo que su aniversario.
LISTAS["album-historia"] = LISTAS["album-anniversary"]

# Análisis de una canción (spotlight). El juez exige «versos citados, significado
# concreto, música/contexto del disco» (`editorial_review._RUBRIC`), y el redactor no
# tenía listón ni búsqueda: le llegaba el dossier sin nada sobre la música y
# respondía «la letra no aclara…». Cinco retenidas (34-58) el 01-12-2026. Criterio de
# David: el listón NO se toca; el material musical se busca online.
LISTAS["song-analysis"] = (
    # Como mucho cuatro en TODO el texto (David, 19-12-2026): lo cuenta
    # `historias_disco.versos_citados` al juzgar.
    Punto("versos", "dos a cuatro versos LITERALES de [LETRA] en TODO el texto (cuenta cada "
          "línea), cada uno explicado, nombrando la canción; el resto, con tus palabras"),
    Punto("significado", "una lectura propia y concreta que conecte los detalles de la letra "
          "(NO un resumen de escenas, NO una lista de lo que la letra no dice)"),
    # Cubierto por los datos de la grabación (`song_facts`: MusicBrainz por pista o el
    # personal del disco) y por el sonido medido en su audio (`song_audio`), que van en
    # los hechos duros con estos rótulos.
    Punto("musica", "cómo suena: instrumentos, arreglos, quién toca, cómo se grabó",
          ("Músicos de la grabación", "Grabación de la canción", "Músicos del disco",
           "Cómo suena la grabación"),
          ("arreglos e instrumentos de la canción {t}", "cómo suena {t} de {a}",
           "músicos que tocan en {t}"),
          web=("{t} {a} canción guitarra arreglos", "{t} {a} grabación músicos",
               "{t} {a} análisis musical")),
    Punto("origen", "cómo nació la canción o lo que contó Robe de ella", (),
          ("Robe habla de la canción {t}", "cómo nació la canción {t}"),
          web=("{t} {a} Robe entrevista canción",)),
    # La primera línea de los hechos duros de una canción es ««Título» es una canción de
    # X, del disco «Y» (año)»: si está, el disco se puede contar.
    Punto("disco", "su lugar en el disco y en la trayectoria, en una o dos frases",
          ("«",)),
)


# Un post de TEMA (`ideas_temas`, 04-12-2026): ni disco ni canción, un asunto transversal
# («Robe de joven», «los videoclips de Extremoduro»). Sin listón propio el juez lo medía
# con la vara genérica, como pasó con los spotlights.
LISTAS["tema"] = (
    Punto("hechos", "los hechos concretos del tema, con fechas, lugares y nombres"),
    Punto("voz", "lo que contaron Robe o su entorno, si consta", (),
          ("Robe cuenta {t}", "entrevista a Robe sobre {t}")),
    Punto("obra", "su relación con discos o canciones concretas, nombradas por su TÍTULO"),
    Punto("contexto", "dónde encaja en la trayectoria de Robe y Extremoduro, en una o dos "
          "frases"),
)


@dataclass
class Listón:
    tipo: str
    exigibles: list[Punto]
    no_constan: list[Punto]

    def encargo(self) -> str:
        """El encargo del redactor: SOLO lo que se puede escribir con lo que hay."""
        if not self.exigibles:
            return ""
        return ("Cuenta, por este orden de importancia: "
                + "; ".join(p.encargo for p in self.exigibles) + ".")

    def enfoque(self) -> str:
        """Para el filtro de foco: lo que el encargo pide NO es desviación."""
        if not self.exigibles:
            return ""
        return ("Por encargo, la pieza DEBE tratar: "
                + "; ".join(p.encargo for p in self.exigibles)
                + ". Esas secciones no son desviación y no se recortan.")

    def para_el_juez(self) -> str:
        """Lo que el juez no debe exigir porque no consta en ninguna fuente."""
        if not self.no_constan:
            return ""
        return ("Estos datos NO constan en ninguna fuente verificada (se buscaron): "
                + "; ".join(p.encargo for p in self.no_constan)
                + ". Su ausencia no es motivo de rechazo; inventarlos sí lo sería.")


def _cubierto(p: Punto, lineas: list[str]) -> bool:
    return any(ln.startswith(pre) for ln in lineas for pre in p.cubierto_por)


def pendientes(tipo: str, hechos_duros: str) -> list[Punto]:
    """Puntos que los hechos duros no cubren y que se pueden BUSCAR en el corpus."""
    lineas = [ln.strip() for ln in (hechos_duros or "").splitlines()]
    return [p for p in LISTAS.get(tipo, ()) if p.consultas and not _cubierto(p, lineas)]


def liston(tipo: str, hechos_duros: str, con_material: set[str] | None = None) -> Listón | None:
    """El listón de `tipo`: se exige lo que cubren los hechos duros y lo que la búsqueda
    en el corpus encontró (`con_material`, claves de punto); lo demás «no consta»."""
    puntos = LISTAS.get(tipo)
    if not puntos:
        return None
    lineas = [ln.strip() for ln in (hechos_duros or "").splitlines()]
    exigibles, faltan = [], []
    for p in puntos:
        libre = not p.cubierto_por and not p.consultas   # se escribe con el material
        if libre or _cubierto(p, lineas) or (con_material is not None and p.clave in con_material):
            exigibles.append(p)
        elif p.consultas and con_material is None:
            # Sin saber qué encontró la búsqueda (el juez no lo sabe), un punto buscable es
            # DESCONOCIDO: ni se exige ni se declara inexistente. Decirle al juez que «el
            # sonido y la formación no constan» con la formación en el texto le hacía
            # leerla como inventada: 0 sobre 100 (18-11-2026).
            continue
        else:
            faltan.append(p)
    return Listón(tipo, exigibles, faltan)
