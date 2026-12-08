"""Correo semanal de avisos de accesos (`app/services/accesos/avisos.py`): la parte pura.

La lógica es SQL de Postgres y el CI no levanta Postgres; se probó contra la BD local
con casos sembrados en una transacción (02-12-2026)."""
from __future__ import annotations

from datetime import date

from app.services.accesos.avisos import Aviso, correo, firma


def _avisos():
    return [
        Aviso("404:/null", "Buscadores e IA piden una página que no existe",
              "Redirígela o corrige el enlace.", ["/null: 8 peticiones (meta-webindexer)"]),
        Aviso("agente_nuevo:ccrawl", "Un bot nuevo sin clasificar y con volumen",
              "Añádelo a data/agentes.yaml.", ["ccrawl: 98 peticiones <script>"]),
    ]


def test_la_firma_no_depende_del_orden_ni_de_las_cifras():
    a, b = _avisos()
    assert firma([a, b]) == firma([b, a])
    otra = Aviso(a.clave, a.titulo, a.accion, ["/null: 30 peticiones"])
    assert firma([otra, b]) == firma([a, b])
    assert firma([a]) != firma([a, b])


def test_correo_con_periodo_acciones_y_panel():
    asunto, texto, html = correo(_avisos(), date(2026, 12, 7), "https://entreinteriores.com/")
    assert asunto == "Accesos: 2 cosas que mirar esta semana"
    assert "Semana del 30-11 al 06-12-2026." in texto
    assert "Qué hacer: Redirígela o corrige el enlace." in texto
    assert "https://entreinteriores.com/biblioteca/admin/accesos" in html
    assert "entre interiores · accesos" in html and "oportunidades seo" not in html
    # Lo que viene de los logs (un user-agent, una ruta) no se cuela como HTML.
    assert "<script>" not in html and "&lt;script&gt;" in html


def test_un_solo_aviso_en_singular():
    asunto, _, _ = correo(_avisos()[:1], date(2026, 12, 7), "https://x")
    assert asunto == "Accesos: 1 cosa que mirar esta semana"
