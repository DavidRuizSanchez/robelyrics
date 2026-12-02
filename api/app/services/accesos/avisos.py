"""Avisos semanales de los logs de acceso: solo lo que pide hacer algo (F4, 02-12-2026).

Criterio de David: un correo trae lo que se puede accionar, nunca un informe. Cada aviso
lleva qué pasa, la evidencia (rutas, cifras y periodo) y qué hacer. Si no hay avisos, no
hay correo. Si los avisos son los mismos que la última vez, tampoco, salvo un recordatorio
cada `RECORDATORIO_DIAS`.

Umbrales medidos el 02-12-2026 sobre los logs del 16-11 al 01-12 (BD local, copia de
prod), para que la semana normal salga en silencio:

  - páginas con ≥10 clics en GSC (28 días) sin Googlebot en 14 días: 0;
  - agentes sin registrar vistos por primera vez en la semana con ≥50 peticiones: 1
    (`ccrawl`, 98);
  - bots que no vienen de donde dicen: ~100 a la semana, sobre todo Baiduspider y
    GoogleOther, y la mitad son imágenes y estáticos. Solo se avisa por encima de 500;
  - lecturas desde asistentes: ChatGPT-User 199 → 295 por semana. Se avisa si la semana
    dobla la media de las anteriores y pasa de 100;
  - 404 de buscadores e IA: `/null` (8). Los chunks viejos de `/_next` tras un deploy no
    son páginas y no cuentan.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from html import escape

from sqlalchemy import text
from sqlalchemy.orm import Session

KIND = "accesos_semanal"
RECORDATORIO_DIAS = 28

CLICS_PAGINA_CLAVE = 10
DIAS_SIN_GOOGLEBOT = 14
MIN_404 = 5
MIN_5XX = 3
MIN_AGENTE_NUEVO = 50
MIN_FALSOS = 500
MIN_ASISTENTES = 100
FACTOR_ASISTENTES = 2.0
RASTREO_CADUCADO_DIAS = 9
GSC_CADUCADO_DIAS = 7
LOGS_CADUCADOS_HORAS = 26

_BUSCADORES_E_IA = ("buscador", "ia_busqueda", "ia_usuario", "agente", "ia_entrenamiento")


@dataclass
class Aviso:
    clave: str            # entra en la firma: tipo + lo afectado, sin cifras que bailen
    titulo: str
    accion: str
    evidencia: list[str] = field(default_factory=list)


def _semana(hoy: date) -> tuple[date, date]:
    """Los 7 días completos anteriores a `hoy`."""
    return hoy - timedelta(days=7), hoy - timedelta(days=1)


def _n(n: int, una: str, varias: str) -> str:
    return f"{n} {una if n == 1 else varias}"


def _lista(rutas: list[str], n: int = 8) -> str:
    return ", ".join(rutas[:n]) + (f" y {len(rutas) - n} más" if len(rutas) > n else "")


# --------------------------------------------------------------------------- avisos
def _salud(db: Session, hoy: date, ahora: datetime) -> list[Aviso]:
    """Que los datos sigan llegando: un aviso que falla en silencio no avisa de nada."""
    out = []
    ult_log = db.execute(text("SELECT max(ts) FROM access_log")).scalar()
    if ult_log is None or ahora - ult_log > timedelta(hours=LOGS_CADUCADOS_HORAS):
        out.append(Aviso(
            "salud:logs", "Los logs de acceso no están entrando",
            "Mira la ingesta horaria en /var/log/robelyrics-cron.log y que Caddy siga "
            "escribiendo /data/access-entreinteriores.log.",
            [f"Última petición cargada: {ult_log:%d-%m-%Y %H:%M} UTC" if ult_log
             else "No hay ninguna petición cargada."]))
    ult_gsc = db.execute(text("SELECT max(day) FROM gsc_page_daily")).scalar()
    if ult_gsc is None or (hoy - ult_gsc).days > GSC_CADUCADO_DIAS:
        out.append(Aviso(
            "salud:gsc", "Search Console por página no está llegando",
            "Lo baja la Mac en el job com.robelyrics.archivar-logs (paso 4). Mira su log y "
            "si el token de GSC ha caducado.",
            [f"Último día cargado: {ult_gsc:%d-%m-%Y}" if ult_gsc else "No hay datos de GSC."]))
    ult_rastreo = db.execute(text("SELECT max(crawled_at) FROM crawl_pages")).scalar()
    if ult_rastreo is None or ahora - ult_rastreo > timedelta(days=RASTREO_CADUCADO_DIAS):
        out.append(Aviso(
            "salud:rastreo", "El rastreo del domingo no ha corrido",
            "Lánzalo a mano (python -m scripts.accesos.rastrear) y mira el log del cron.",
            [f"Último rastreo: {ult_rastreo:%d-%m-%Y}" if ult_rastreo else "No hay ningún rastreo."]))
    return out


def _rastreo(db: Session) -> list[Aviso]:
    out = []
    malos = db.execute(text("""
        SELECT path, status, redirect_to, inlinks, ejemplo_origen FROM crawl_pages
        WHERE inlinks > 0 AND status <> 200 ORDER BY inlinks DESC, path""")).all()
    if malos:
        out.append(Aviso(
            "enlaces:" + ",".join(sorted(p for p, *_ in malos)),
            "La web enlaza a " + _n(len(malos), "dirección que redirige o falla",
                                    "direcciones que redirigen o fallan"),
            "Cambia cada enlace por la dirección final. A Googlebot, cada uno le cuesta un "
            "rastreo de más.",
            [f"{p} → {r or s} ({n} enlaces; por ejemplo, desde {o})"
             for p, s, r, n, o in malos[:15]]))
    huerfanas = db.execute(text("""
        SELECT path FROM crawl_pages WHERE in_sitemap AND inlinks = 0 AND path <> '/'
        ORDER BY path""")).scalars().all()
    if huerfanas:
        out.append(Aviso(
            "huerfanas:" + ",".join(huerfanas),
            _n(len(huerfanas), "página", "páginas") + " del sitemap sin ningún enlace que llegue",
            "Enlázalas desde una página relacionada, o sácalas del sitemap si no deben estar.",
            [_lista(huerfanas, 15)]))
    return out


def _googlebot_ausente(db: Session, hoy: date) -> list[Aviso]:
    primero = db.execute(text("SELECT min(day) FROM access_page_daily")).scalar()
    if primero is None or (hoy - primero).days < DIAS_SIN_GOOGLEBOT:
        return []  # sin historia bastante, «no ha venido» no significa nada
    filas = db.execute(text("""
        WITH g AS (
            SELECT path, sum(clicks) AS clics FROM gsc_page_daily
            WHERE day > (SELECT max(day) FROM gsc_page_daily) - 28 GROUP BY path
        ), gb AS (
            SELECT path, max(day) AS ultimo FROM access_page_daily
            WHERE agent_name LIKE 'Googlebot%' AND hits > 0 GROUP BY path
        )
        SELECT g.path, g.clics, gb.ultimo FROM g LEFT JOIN gb ON gb.path = g.path
        WHERE g.clics >= :min AND (gb.ultimo IS NULL OR gb.ultimo < :limite)
        ORDER BY g.clics DESC"""),
        {"min": CLICS_PAGINA_CLAVE, "limite": hoy - timedelta(days=DIAS_SIN_GOOGLEBOT)}).all()
    if not filas:
        return []
    return [Aviso(
        "googlebot_ausente:" + ",".join(sorted(p for p, *_ in filas)),
        f"Googlebot lleva {DIAS_SIN_GOOGLEBOT} días sin pasar por "
        + ("una página que trae clics" if len(filas) == 1
           else f"{len(filas)} páginas que traen clics"),
        "Pide que la rastree en Search Console (Inspección de URLs) y comprueba que la "
        "enlaza alguna página que Googlebot sí visita.",
        [f"{p}: {c} clics en 28 días (GSC); última visita de Googlebot: "
         f"{u:%d-%m-%Y}" if u else f"{p}: {c} clics en 28 días (GSC); sin visita en los logs"
         for p, c, u in filas[:15]])]


def _errores(db: Session, hoy: date) -> list[Aviso]:
    d0, d1 = _semana(hoy)
    p = {"t0": datetime.combine(d0, datetime.min.time(), UTC),
         "t1": datetime.combine(hoy, datetime.min.time(), UTC), "clases": list(_BUSCADORES_E_IA)}
    out = []
    e5 = db.execute(text("""
        SELECT path, count(*), string_agg(DISTINCT status::text, ',') FROM access_log
        WHERE ts >= :t0 AND ts < :t1 AND status >= 500
          AND (agent_class = ANY(:clases) OR agent_class = 'persona_probable')
        GROUP BY path ORDER BY 2 DESC"""), p).all()
    if sum(n for _, n, _ in e5) >= MIN_5XX:
        out.append(Aviso(
            "5xx:" + ",".join(sorted(a for a, *_ in e5)),
            f"La web ha dado {sum(n for _, n, _ in e5)} errores de servidor",
            "Mira los logs del api y de la web a esas horas (docker logs robelyrics-api).",
            [f"{a}: {n} ({s})" for a, n, s in e5[:15]]))
    e4 = db.execute(text("""
        SELECT path, count(*), string_agg(DISTINCT agent_name, ', ') FROM access_log
        WHERE ts >= :t0 AND ts < :t1 AND status = 404 AND resource_type = 'pagina'
          AND agent_class = ANY(:clases)
        GROUP BY path HAVING count(*) >= :min ORDER BY 2 DESC"""), {**p, "min": MIN_404}).all()
    if e4:
        out.append(Aviso(
            "404:" + ",".join(sorted(a for a, *_ in e4)),
            "Buscadores e IA piden " + ("una página que no existe" if len(e4) == 1
                                        else f"{len(e4)} páginas que no existen"),
            "Si la dirección existió o se parece a una real, redirígela a la buena; si sale "
            "de un enlace nuestro, corrígelo.",
            [f"{a}: {n} peticiones ({g})" for a, n, g in e4[:15]]))
    return out


def _agentes(db: Session, hoy: date) -> list[Aviso]:
    d0, d1 = _semana(hoy)
    out = []
    nuevos = db.execute(text("""
        SELECT agent_name, sum(hits) FROM access_page_daily
        WHERE agent_class = 'otro_bot' GROUP BY agent_name
        HAVING min(day) >= :d0 AND sum(hits) FILTER (WHERE day BETWEEN :d0 AND :d1) >= :min
        ORDER BY 2 DESC"""), {"d0": d0, "d1": d1, "min": MIN_AGENTE_NUEVO}).all()
    if nuevos:
        out.append(Aviso(
            "agente_nuevo:" + ",".join(sorted(a for a, _ in nuevos)),
            ("Un bot nuevo" if len(nuevos) == 1 else f"{len(nuevos)} bots nuevos")
            + " sin clasificar y con volumen",
            "Busca quién es y añádelo a data/agentes.yaml con su clase (después, "
            "`ingest --reclasificar`). Si no te interesa, valora bloquearlo en robots.txt.",
            [f"{a}: {int(n)} peticiones" for a, n in nuevos]))
    p = {"t0": datetime.combine(d0, datetime.min.time(), UTC),
         "t1": datetime.combine(hoy, datetime.min.time(), UTC)}
    falsos = db.execute(text("""
        SELECT agent_name, count(*), count(DISTINCT ip) FROM access_log
        WHERE ts >= :t0 AND ts < :t1 AND verification = 'no_coincide'
        GROUP BY agent_name ORDER BY 2 DESC"""), p).all()
    total = sum(n for _, n, _ in falsos)
    if total >= MIN_FALSOS:
        out.append(Aviso(
            "falsos:" + ",".join(sorted(a for a, *_ in falsos)),
            f"{total} peticiones de bots que no vienen de donde dicen",
            "Se hacen pasar por buscadores o asistentes. Si sigue, valora una regla de "
            "Cloudflare que bloquee ese user-agent cuando no sea un bot verificado.",
            [f"{a}: {n} peticiones desde {i} IPs" for a, n, i in falsos[:10]]))
    return out


def _asistentes(db: Session, hoy: date) -> list[Aviso]:
    d0, d1 = _semana(hoy)
    primero = db.execute(text("SELECT min(day) FROM access_page_daily")).scalar()
    if primero is None or primero > d0 - timedelta(days=7):
        return []  # sin una semana completa anterior no hay con qué comparar
    dias = min(21, (d0 - primero).days)
    previas = db.execute(text("""
        SELECT coalesce(sum(hits), 0) FROM access_page_daily
        WHERE agent_class = 'ia_usuario' AND day >= :p0 AND day < :d0"""),
        {"d0": d0, "p0": d0 - timedelta(days=dias)}).scalar()
    media = previas / dias * 7
    ahora = db.execute(text("""
        SELECT coalesce(sum(hits), 0) FROM access_page_daily
        WHERE agent_class = 'ia_usuario' AND day BETWEEN :d0 AND :d1"""),
        {"d0": d0, "d1": d1}).scalar()
    if ahora < MIN_ASISTENTES or ahora < FACTOR_ASISTENTES * media:
        return []
    paginas = db.execute(text("""
        SELECT path, sum(hits) FROM access_page_daily
        WHERE agent_class = 'ia_usuario' AND day BETWEEN :d0 AND :d1
        GROUP BY path ORDER BY 2 DESC LIMIT 10"""), {"d0": d0, "d1": d1}).all()
    return [Aviso(
        f"asistentes:{d0.isoformat()}",
        f"Los asistentes leen la web el doble que de costumbre ({int(ahora)} lecturas)",
        "Son las páginas que ChatGPT, Claude y compañía abren para responder a alguien: "
        "revisa que estén al día y que respondan pronto a lo que se pregunta.",
        [f"Media de las semanas anteriores: {media:.0f} lecturas"]
        + [f"{a}: {int(n)}" for a, n in paginas])]


def calcular(db: Session, hoy: date | None = None, ahora: datetime | None = None) -> list[Aviso]:
    ahora = ahora or datetime.now(UTC)
    hoy = hoy or ahora.date()
    return (_salud(db, hoy, ahora) + _rastreo(db) + _googlebot_ausente(db, hoy)
            + _errores(db, hoy) + _agentes(db, hoy) + _asistentes(db, hoy))


def firma(avisos: list[Aviso]) -> str:
    return hashlib.sha256("\n".join(sorted(a.clave for a in avisos)).encode()).hexdigest()


# --------------------------------------------------------------------------- correo
def correo(avisos: list[Aviso], hoy: date, site: str) -> tuple[str, str, str]:
    """(asunto, texto, html) con el armazón de los correos SEO."""
    from app.services.seo_opportunity_mail import _ACCENT, _cta, _etiqueta, _marco

    d0, d1 = _semana(hoy)
    n = len(avisos)
    asunto = f"Accesos: {n} {'cosa que mirar' if n == 1 else 'cosas que mirar'} esta semana"
    periodo = f"Semana del {d0:%d-%m} al {d1:%d-%m-%Y}."
    panel = f"{site.rstrip('/')}/biblioteca/admin/accesos"

    texto = [asunto, periodo, ""]
    partes = []
    p = ('style="font-family:Georgia,serif;font-size:15px;line-height:1.55;'
         'color:rgba(237,228,211,0.85);margin:0 0 8px;"')
    li = ('style="font-family:\'Courier New\',monospace;font-size:12px;line-height:1.5;'
          'color:rgba(237,228,211,0.7);margin:0 0 4px;word-break:break-word;"')
    for i, a in enumerate(avisos, 1):
        texto += [f"{i}. {a.titulo}", f"   Qué hacer: {a.accion}"]
        texto += [f"   - {e}" for e in a.evidencia]
        texto.append("")
        partes.append(_etiqueta(f"{i}. {escape(a.titulo)}"))
        partes.append(f'<p {p}><span style="color:{_ACCENT};">Qué hacer:</span> '
                      f"{escape(a.accion)}</p>")
        partes.extend(f"<p {li}>{escape(e)}</p>" for e in a.evidencia)
    texto.append(f"Panel: {panel}")
    partes.append(f'<p style="margin:28px 0 0;">{_cta(panel, "Abrir el panel")}</p>')

    html = _marco(escape(asunto), escape(periodo), "".join(partes))
    # El armazón es el de las oportunidades SEO; aquí solo cambia la etiqueta. Cuando
    # entre el #199 (correo_marco), pasar `etiqueta_superior` en vez de reemplazar.
    html = html.replace("entre interiores · oportunidades seo", "entre interiores · accesos")
    return asunto, "\n".join(texto), html
