"""Temas nuevos del blog (`ideas_temas`, 04-12-2026): se descubren sin suelo de volumen,
pero solo se proponen si una página no los trata ya y si su material da para un post."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import JSON, MetaData, Text, create_engine
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Session

from app.db.models import ContentProposal, Post, User
from app.services import historias_disco as hd
from app.services import ideas_temas as it


@pytest.fixture()
def db():
    """SQLite en memoria con las tablas del blog (mismo truco que test_blog_backfill)."""
    md = MetaData()
    for modelo in (User, Post, ContentProposal):
        t = modelo.__table__.to_metadata(md)
        for col in t.columns:
            if isinstance(col.type, JSONB):
                col.type = JSON()
            elif isinstance(col.type, TSVECTOR):
                col.type = Text()
            sd = col.server_default
            if sd is not None and "::" in str(getattr(sd, "arg", "")):
                col.server_default = None
        t.indexes.clear()
    engine = create_engine("sqlite://")
    md.create_all(engine)
    with Session(engine) as s:
        yield s


def _tema(titulo="Los videoclips de Extremoduro", terminos=("videoclip",)):
    return it.Tema(slug=it.slug_de(titulo), titulo=titulo, angulo="Cómo se rodaron.",
                   terminos=list(terminos), consultas=["videoclip de So payaso"],
                   web=["Extremoduro videoclip"], cluster="obra", origen="preguntas")


def _historia(afirmable, gancho="g", fuente="P1 · CAPÍTULO 52", motivo=""):
    return hd.Historia(gancho, "video", fuente, "x" * 40, "tercero", afirmable,
                       motivo=motivo)


def test_fuera_vida_privada_tienda_letras_y_descargas():
    assert it.keyword_valida("videoclips de extremoduro")
    assert it.keyword_valida("robe iniesta de joven")
    for kw in ("robe iniesta mujer", "hijos de robe iniesta", "camiseta extremoduro",
               "entradas extremoduro", "letra so payaso extremoduro", "acordes extremoduro",
               "descargar extremoduro", "julia roberts"):
        assert not it.keyword_valida(kw), kw


def test_un_tema_que_ya_trata_una_pagina_no_es_un_post():
    t = _tema()
    it.cobertura(t, vecinos=[{"path": "/lugares/plasencia", "score": 0.77}])
    assert t.cubierto_por == "/lugares/plasencia" and "ya lo trata" in t.descarte

    t = _tema()
    it.cobertura(t, vecinos=[{"path": "/robe/mayeutica", "score": 0.68}])
    assert t.cubierto_por is None and not t.descarte and t.similitud == 0.68


def test_los_hechos_salen_del_mapa_y_de_los_testimonios(tmp_path: Path):
    (tmp_path / "temas").mkdir()
    (tmp_path / "reference").mkdir()
    (tmp_path / "temas" / "hechos_mapa.md").write_text(
        "# Cabecera con videoclip que no cuenta\n"
        "- 1997: «So payaso» gana el premio al mejor videoclip de los Premios de la Música.\n"
        "- 1988: Primeros conciertos, en Torre Lucía, en Plasencia, con el trío inicial.\n")
    (tmp_path / "reference" / "t.md").write_text(
        "- Alguien cuenta que el videoclip de «Puta» se grabó con los fans delante.\n"
        "- corto videoclip\n")
    h = it.hechos_de_tema(_tema(), data=tmp_path)
    assert "So payaso" in h and "«Puta»" in h
    assert "Torre Lucía" not in h and "Cabecera" not in h and "corto" not in h


def test_sin_historias_bastantes_no_hay_propuesta_y_se_dice_que_falta(monkeypatch):
    monkeypatch.setattr(it, "hechos_de_tema", lambda t: "")
    t = _tema()
    pocas = [_historia(True), _historia(True),
             _historia(False, "El rodaje de «Puta» en un sanatorio", "P3 · CAPÍTULO 52",
                       "un tercero, sin corroborar")]
    it.medir(None, t, inventario=lambda db, tema, **k: pocas)
    assert t.historias == 2 and t.descarte.startswith("sin material")
    assert "falta la fuente original" in t.falta and "CAPÍTULO 52" in t.falta

    t = _tema()
    it.medir(None, t, inventario=lambda db, tema, **k: [_historia(True)] * 3)
    assert t.historias == 3 and not t.descarte


def test_proponer_guarda_lo_escribible_y_aparta_lo_que_no(db, monkeypatch):
    monkeypatch.setattr("app.services.content_dedup.published_title_corpus", lambda db: [])
    buena, floja, cubierta = (_tema("Los videoclips de Extremoduro"),
                              _tema("Robe de joven en Plasencia", ("Plasencia",)),
                              _tema("Las portadas de los discos", ("portada",)))

    def cubridor(t):
        if t is cubierta:
            t.cubierto_por, t.descarte = "/discografia", "ya lo trata /discografia"

    def medidor(db, t):
        t.historias = 4 if t is buena else 1
        if t is floja:
            t.descarte, t.falta = "sin material: 1 de 3", "falta la entrevista original"

    res = it.proponer(db, temas=[buena, floja, cubierta], medidor=medidor, cubridor=cubridor)
    db.commit()
    assert [t.titulo for t in res["propuestos"]] == ["Los videoclips de Extremoduro"]
    filas = {p.title: p for p in db.query(ContentProposal).all()}
    assert filas["Los videoclips de Extremoduro"].status == "proposed"
    assert filas["Los videoclips de Extremoduro"].tema["terminos"] == ["videoclip"]
    assert filas["Robe de joven en Plasencia"].status == "discarded"
    assert filas["Robe de joven en Plasencia"].discarded_by == "material"
    assert "falta la entrevista original" in filas["Robe de joven en Plasencia"].discard_reason
    assert "Las portadas de los discos" not in filas     # lo cubierto no se guarda


def test_lo_descartado_por_material_se_vuelve_a_medir_a_los_60_dias(db, monkeypatch):
    monkeypatch.setattr("app.services.content_dedup.published_title_corpus", lambda db: [])
    t = _tema()
    vieja = ContentProposal(kind="evergreen", source_type="tema", source_id=t.source_id,
                            content_key=t.content_key, title=t.titulo, status="discarded",
                            discarded_by="material",
                            discarded_at=datetime.now(UTC) - timedelta(days=10))
    db.add(vieja)
    db.commit()
    medidos = []

    def medidor(db, tema):
        medidos.append(tema.titulo)

    it.proponer(db, temas=[_tema()], medidor=medidor, cubridor=lambda t: None)
    assert medidos == []                                  # 10 días: todavía no
    vieja.discarded_at = datetime.now(UTC) - timedelta(days=61)
    db.commit()
    it.proponer(db, temas=[_tema()], medidor=medidor, cubridor=lambda t: None)
    db.commit()
    assert medidos == [t.titulo] and vieja.status == "proposed"

    # Lo que decidió una persona no se toca nunca.
    vieja.status, vieja.discarded_by = "discarded", "admin"
    vieja.discarded_at = datetime.now(UTC) - timedelta(days=200)
    db.commit()
    it.proponer(db, temas=[_tema()], medidor=medidor, cubridor=lambda t: None)
    assert medidos == [t.titulo]


def test_un_tema_se_juzga_con_su_liston():
    from app.services.draft_generator import tipo_pieza_de
    from app.services.piece_checklist import liston

    p = ContentProposal(kind="evergreen", source_type="tema", title="x")
    assert tipo_pieza_de(p) == "tema"
    lst = liston("tema", "")
    assert {x.clave for x in lst.exigibles} >= {"hechos", "obra", "contexto"}


def test_la_ficha_del_tema_viaja_con_la_propuesta():
    t = _tema()
    vuelta = it.Tema.de_ficha(t.titulo, t.angulo, json.loads(json.dumps(t.ficha())))
    assert (vuelta.slug, vuelta.terminos, vuelta.consultas, vuelta.web) == (
        t.slug, t.terminos, t.consultas, t.web)


def test_hechos_mapa_al_dia():
    """`data/temas/hechos_mapa.md` es una copia generada del mapa del homenaje: si el mapa
    cambia, hay que correr `python -m scripts.blog.exportar_hechos_mapa`."""
    raiz = Path(__file__).resolve().parents[3]
    origen = raiz / "web" / "components" / "estudio" / "mapa-robe" / "datos-mapa-robe.json"
    destino = raiz / "data" / "temas" / "hechos_mapa.md"
    if not origen.exists() or not destino.exists():
        pytest.skip("sin web/ o data/ (contenedor)")
    from scripts.blog.exportar_hechos_mapa import lineas
    esperado = lineas(json.loads(origen.read_text(encoding="utf-8")))
    actual = [ln for ln in destino.read_text(encoding="utf-8").splitlines() if ln.startswith("- ")]
    assert actual == esperado
