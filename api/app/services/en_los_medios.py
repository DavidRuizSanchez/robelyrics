"""Lo que otros medios han publicado sobre Entre Interiores, para la newsletter.

Va en código, como los estudios, porque no lo escribe el motor: lo elige David.
La web tiene su propia lista (`web/lib/medios.ts`: /en-los-medios y /enlaces),
porque el web y el api no se ven. Al añadir una pieza, hay que tocar las dos.

Cada pieza sale UNA vez en el correo de cada suscriptor: la que se dio de alta
después de su último envío (`anunciada_utc > last_sent_at`). Es el mismo criterio
que los estudios, y por eso no se repite cada domingo. `anunciada_utc` es cuándo
se añadió aquí, no cuándo la publicó el medio: el reportaje de El Periódico es
de octubre y no había salido nunca en el correo.

Los textos son propios. Los dos medios bloquean las descargas automáticas (robots
y WAF), y el titular de un medio no se copia.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime


@dataclass(frozen=True)
class PiezaEnMedios:
    url: str
    medio: str
    formato: str
    titulo: str
    nota: str
    publicada: str  # fecha en que la publicó el medio, para enseñarla
    anunciada_utc: datetime


EN_LOS_MEDIOS: tuple[PiezaEnMedios, ...] = (
    # Las del aniversario (06 al 10-12-2026): decisión de David del 10-12, las de
    # antes no se anuncian. La lista completa del web está en `web/lib/medios.ts`.
    PiezaEnMedios(
        url="https://cadenaser.com/audio/ser_extremadura2_hoyporhoyextremadura_20261210_122000_130000/",
        medio="Cadena SER",
        formato="Entrevista en la radio",
        titulo="La entrevista en Hoy por Hoy Extremadura",
        nota=(
            "El día del primer aniversario: cómo nació el mapa de la vida de Robe, el "
            "estudio de sus conciertos y lo que viene. Empieza en el minuto 12:30."
        ),
        publicada="10 de diciembre de 2026",
        anunciada_utc=datetime(2026, 12, 10, 23, 0, tzinfo=UTC),
    ),
    PiezaEnMedios(
        url=(
            "https://metalcry.com/entrevista-a-david-ruiz-entre-interiores-robe-tenia-esa-"
            "cualidad-de-describir-sentimientos-que-llevas-dentro-y-crees-que-son-solo-tuyos/"
        ),
        medio="Metalcry",
        formato="Entrevista",
        titulo="La entrevista en Metalcry",
        nota="Once respuestas sobre Robe, la web y el mapa de su vida.",
        publicada="10 de diciembre de 2026",
        anunciada_utc=datetime(2026, 12, 10, 23, 0, tzinfo=UTC),
    ),
    PiezaEnMedios(
        url=(
            "https://www.telecinco.es/famosos/20261210/"
            "robe-primer-aniversario-muerte-fans-homenaje-mapa-vida-ano-triste_18_020923273.html"
        ),
        medio="Telecinco",
        formato="Reportaje",
        titulo="El mapa de Robe, en Telecinco",
        nota=(
            "El mapa de su vida en el primer aniversario, con el bar Simetría de Plasencia "
            "y sus primeras clases de guitarra."
        ),
        publicada="10 de diciembre de 2026",
        anunciada_utc=datetime(2026, 12, 10, 23, 0, tzinfo=UTC),
    ),
    PiezaEnMedios(
        url=(
            "https://www.diariodemallorca.es/cultura/2026/12/10/"
            "aniversario-muerte-lider-extremoduro-robe-137331216.html"
        ),
        medio="Diario de Mallorca",
        formato="Reportaje",
        titulo="La huella de Robe en Mallorca",
        nota="Sus conciertos en la isla, desde El Barco de Palma en 1992.",
        publicada="10 de diciembre de 2026",
        anunciada_utc=datetime(2026, 12, 10, 23, 0, tzinfo=UTC),
    ),
    PiezaEnMedios(
        url=(
            "https://www.elperiodicoextremadura.com/caceres-local/2026/12/06/"
            "243-huellas-robe-primeros-acordes-137100795.html"
        ),
        medio="El Periódico de Extremadura",
        formato="Reportaje",
        titulo="El homenaje, en El Periódico de Extremadura",
        nota=(
            "Cómo nació el mapa: la cinta de la maqueta, los dieciséis momentos de Plasencia "
            "y los boletos que llegaron a la Casa Real."
        ),
        publicada="6 de diciembre de 2026",
        anunciada_utc=datetime(2026, 12, 10, 23, 0, tzinfo=UTC),
    ),
    PiezaEnMedios(
        url="https://www.laganzua.net/entrevistas/entrevista-david-ruiz-entre-interiores-338",
        medio="La Ganzúa",
        formato="Entrevista",
        titulo="La entrevista en La Ganzúa",
        nota=(
            "Cómo conocí a Extremoduro, por qué nació Entre Interiores y los "
            "primeros conciertos en Plasencia."
        ),
        publicada="29 de noviembre de 2026",
        anunciada_utc=datetime(2026, 11, 29, 19, 0, tzinfo=UTC),
    ),
    PiezaEnMedios(
        url=(
            "https://www.elperiodicoextremadura.com/caceres-local/2026/10/18/"
            "caceres-segunda-provincia-espana-conciertos-135294649.html"
        ),
        medio="El Periódico de Extremadura",
        formato="Reportaje",
        titulo="El mapa de conciertos, en El Periódico de Extremadura",
        nota=(
            "El estudio de los conciertos de Extremoduro y Robe, con Cáceres como "
            "segunda provincia en actuaciones."
        ),
        publicada="18 de octubre de 2026",
        anunciada_utc=datetime(2026, 11, 29, 19, 0, tzinfo=UTC),
    ),
)


def _por_orden(piezas: Iterable[PiezaEnMedios]) -> list[PiezaEnMedios]:
    # El orden de la tupla es el del correo: lo más reciente, arriba.
    return list(piezas)


def pendientes_desde(desde: datetime | None) -> list[PiezaEnMedios]:
    """Piezas dadas de alta después de `desde`.

    `desde` a None (suscriptor recién confirmado) devuelve todas, igual que los
    estudios: quien acaba de llegar no las ha visto.
    """
    if desde is None:
        return _por_orden(EN_LOS_MEDIOS)
    return _por_orden(p for p in EN_LOS_MEDIOS if p.anunciada_utc > desde)
