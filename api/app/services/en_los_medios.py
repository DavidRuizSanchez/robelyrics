"""Lo que otros medios han publicado sobre Entre Interiores, para la newsletter.

Va en código, como los estudios, porque no lo escribe el motor: lo elige David.
La página `/enlaces` tiene su propia lista (`web/lib/enlaces.ts`, `EXTERNOS`),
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
