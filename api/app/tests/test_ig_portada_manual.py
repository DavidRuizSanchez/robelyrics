"""Cambiar SOLO la imagen de un post de IG desde el panel (14-12-2026).

El #662, una noticia sobre el documental «Robe, el buen guerrero», salió con la
contraportada de *Rock Transgresivo* porque su titular decía «el poeta del rock
transgresivo». Para arreglarlo había que rehacer el material entero, que vuelve a
escribir el texto. Estos tests fijan las dos cosas: que el estilo ya no casa con
el disco, y que regenerar la imagen solo cambia la portada y el crédito del pie.
"""
from __future__ import annotations

import os

import pytest
from sqlalchemy import select

from app.db.models import (
    Album,
    Artist,
    InstagramPostEvidence,
    InstagramQueueItem,
    InstagramQueueMedia,
    Person,
    SeoContent,
)
from app.services.instagram import album_cover, carousel, imaging, portada_manual
from app.tests.test_admin_summary import _con_dependencias

TITULO_662 = ("Un año sin 'Robe, el buen guerrero', el documental que recuerda al "
              "poeta del rock transgresivo")

CAPTION = (
    "Un año sin Robe, canción por canción\n\n"
    "El documental llega al primer aniversario.\n\n"
    "#Robe #EntreInteriores\n\n"
    "🕯️ Día 369 sin Robe · #DíasSinRobe"
)


@pytest.fixture()
def db():
    from sqlalchemy import ARRAY, JSON, MetaData, Text, create_engine
    from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
    from sqlalchemy.orm import Session

    md = MetaData()
    modelos = (Person, SeoContent, Artist, Album, InstagramQueueItem,
               InstagramQueueMedia, InstagramPostEvidence)
    for tabla in _con_dependencias([m.__table__ for m in modelos]):
        t = tabla.to_metadata(md)
        for col in t.columns:
            if isinstance(col.type, (JSONB, ARRAY)):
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


@pytest.fixture()
def catalogo(db):
    ext = Artist(slug="extremoduro", name="Extremoduro")
    db.add(ext)
    db.flush()
    for titulo, slug, anio in (("Rock transgresivo", "rock-transgresivo", 1989),
                               ("Canciones prohibidas", "canciones-prohibidas", 1998),
                               ("Agila", "agila", 1996)):
        db.add(Album(artist_id=ext.id, title=titulo, slug=slug, year=anio,
                     cover_url=f"/album-covers/{slug}.jpg"))
    robe = Person(slug="robe", full_name="Roberto Iniesta", stage_name="Robe",
                  image_url="/personas/robe.jpg",
                  image_attribution="Foto: [Fulano](https://x) — Commons",
                  image_license="CC BY-SA 4.0")
    sin_foto = Person(slug="kaito", full_name="Kaíto")
    db.add_all([robe, sin_foto])
    db.flush()
    for p in (robe, sin_foto):
        db.add(SeoContent(entity_type="person", entity_id=p.id, slug=p.slug, body_md="x",
                          published=True, entities=[], secondary_keywords=[], outline=[]))
    db.commit()


# --- La causa del #662 ------------------------------------------------------ #

def test_el_estilo_en_minuscula_no_es_el_disco():
    assert not album_cover.nombra_disco(TITULO_662, "Rock transgresivo")


def test_el_disco_se_nombra_con_su_mayuscula_y_palabras_completas():
    assert album_cover.nombra_disco("Reeditan Rock Transgresivo en vinilo", "Rock transgresivo")
    assert album_cover.nombra_disco("Treinta años de «Agila»", "Agila")
    assert not album_cover.nombra_disco("Agilarte, nuevo festival", "Agila")


def test_find_ya_no_da_portada_al_662(db, catalogo):
    assert album_cover.find(db, {"title": TITULO_662}) is None


# --- Qué se pide ------------------------------------------------------------ #

def test_una_url_manda_y_el_resto_es_el_credito(db, catalogo):
    e = portada_manual.interpretar(
        db, "https://rtve.es/imagenes/cartel.jpg Crédito: RTVE")
    assert (e.fuente, e.url, e.credito) == ("url", "https://rtve.es/imagenes/cartel.jpg", "RTVE")


def test_portada_de_un_disco(db, catalogo):
    e = portada_manual.interpretar(db, "pon la portada de canciones prohibidas")
    assert e.fuente == "portada"
    assert e.url.endswith("/album-covers/canciones-prohibidas.jpg")
    assert e.kind == "cover"


def test_portada_de_un_disco_que_no_existe_no_se_sustituye(db, catalogo):
    with pytest.raises(portada_manual.IndicacionNoValida):
        portada_manual.interpretar(db, "la portada del disco nuevo")


def test_disco_sin_titulo_es_una_escena(db, catalogo):
    e = portada_manual.interpretar(db, "un disco de vinilo girando bajo un foco")
    assert e.fuente == "arte"


def test_foto_de_una_persona_es_la_de_su_ficha(db, catalogo):
    e = portada_manual.interpretar(db, "una foto de Robe")
    assert e.fuente == "ficha"
    assert e.url.endswith("/personas/robe.jpg")
    assert "Fulano" in e.credito and "CC BY-SA 4.0" in e.credito
    assert "[" not in e.credito and "—" not in e.credito


def test_nombrar_a_alguien_sin_pedir_foto_es_una_escena(db, catalogo):
    e = portada_manual.interpretar(db, "un escenario vacío en homenaje a Robe")
    assert e.fuente == "arte"


def test_foto_de_algo_que_no_tenemos_se_dice(db, catalogo):
    with pytest.raises(portada_manual.IndicacionNoValida):
        portada_manual.interpretar(db, "una foto de un cine antiguo")
    with pytest.raises(portada_manual.IndicacionNoValida, match="no tiene foto"):
        portada_manual.interpretar(db, "foto de Kaíto")


def test_vacio_es_otro_arte(db, catalogo):
    e = portada_manual.interpretar(db, "")
    assert (e.fuente, e.escena) == ("arte", "")


# --- El crédito del pie ----------------------------------------------------- #

def test_el_credito_nuevo_sustituye_solo_al_viejo():
    con = CAPTION + "\n\n📷 Alguien · CC BY 4.0"
    assert portada_manual.con_credito(con, "Otro") == CAPTION + "\n\n📷 Otro"
    assert portada_manual.con_credito(con, "") == CAPTION
    assert portada_manual.con_credito(CAPTION, "") == CAPTION


# --- Regenerar --------------------------------------------------------------- #

@pytest.fixture()
def carrusel(db, tmp_path):
    item = InstagramQueueItem(
        day=__import__("datetime").date(2026, 12, 14), slot=1, position=0,
        content_type="news", title=TITULO_662, category="Cultura",
        caption=CAPTION, media_type="CAROUSEL", status="prepared",
        image_origin="portada", needs_human=True,
    )
    db.add(item)
    db.flush()
    rutas = []
    for i, rol in enumerate(("cover", "fact", "closing")):
        ruta = tmp_path / f"post_{item.id}_{i}.jpg"
        ruta.write_bytes(b"x")
        rutas.append(str(ruta))
        item.media.append(InstagramQueueMedia(
            position=i, kind="image", role=rol, local_path=str(ruta),
            url="https://res.cloudinary.com/viejo.jpg" if i == 0 else None))
    item.image_path = rutas[0]
    db.add(InstagramPostEvidence(item_id=item.id, photo_source="portada",
                                 photo_verdict="accredited"))
    db.commit()
    return item


@pytest.fixture()
def pintor(monkeypatch, tmp_path):
    """Sustituye a `imaging.generate`: apunta lo que recibe y escribe un fichero."""
    visto: dict = {}

    def generate(topic, slot=1):
        visto.update(topic)
        ruta = tmp_path / f"nueva_{topic['item_id']}.jpg"
        ruta.write_bytes(b"nueva")
        topic["fondo_usado"] = "foto" if topic.get("image_hint") else "ia"
        return str(ruta), bool(topic.get("image_hint")) and not visto.get("_falla")

    monkeypatch.setattr(imaging, "generate", generate)
    monkeypatch.setattr(carousel, "_marcar_portada", lambda ruta, total: None)
    return visto


def test_regenerar_cambia_solo_la_portada(db, catalogo, carrusel, pintor):
    otras = [(m.position, m.local_path) for m in carrusel.media if m.position > 0]
    vieja = carrusel.media[0].local_path

    e = portada_manual.regenerar(db, carrusel, "foto de Robe")

    db.refresh(carrusel)
    portada = next(m for m in carrusel.media if m.position == 0)
    assert e.fuente == "ficha"
    assert portada.local_path != vieja and os.path.exists(portada.local_path)
    assert not os.path.exists(vieja)                 # la vieja ya no sirve
    assert portada.url is None                       # si no, `publish` subiría la vieja
    assert carrusel.image_path == portada.local_path
    assert [(m.position, m.local_path) for m in carrusel.media if m.position > 0] == otras
    assert carrusel.caption.startswith(CAPTION)      # el texto no se toca
    assert carrusel.caption.endswith("📷 Fulano · Commons · CC BY-SA 4.0")
    assert carrusel.image_origin == "ficha"
    assert carrusel.needs_human is True              # revisar sigue siendo cosa de David
    ev = db.execute(select(InstagramPostEvidence)).scalar_one()
    assert ev.photo_verdict == "elegida_a_mano" and "foto de Robe" in ev.photo_reason


def test_sin_ficha_de_portada_el_titular_sale_del_caption(db, catalogo, carrusel, pintor):
    portada_manual.regenerar(db, carrusel, "una sala de cine vacía")
    assert pintor["headline"] == "Un año sin Robe, canción por canción"
    assert pintor["category"] == "Cultura"
    assert "una sala de cine vacía" in pintor["ai_subject"]
    assert carrusel.image_origin == "ia_a_mano"


def test_con_ficha_de_portada_se_repinta_igual(db, catalogo, carrusel, pintor):
    carrusel.portada = {"headline": "Titular escrito", "category": "Cine",
                        "verse": {"line": "un verso"}}
    db.commit()
    portada_manual.regenerar(db, carrusel, "")
    assert (pintor["headline"], pintor["category"]) == ("Titular escrito", "Cine")
    assert pintor["verse"] == {"line": "un verso"}


def test_si_la_imagen_no_baja_no_se_cambia_nada(db, catalogo, carrusel, pintor):
    antes = (carrusel.media[0].local_path, carrusel.caption, carrusel.image_origin)
    pintor["_falla"] = True
    with pytest.raises(portada_manual.ImagenNoUsable):
        portada_manual.regenerar(db, carrusel, "https://x.org/foto.jpg Fulano")
    db.refresh(carrusel)
    assert (carrusel.media[0].local_path, carrusel.caption, carrusel.image_origin) == antes
    assert os.path.exists(antes[0])


def test_un_clip_no_cambia_de_imagen(db, catalogo, carrusel, pintor):
    carrusel.media_type = "CLIP"
    with pytest.raises(portada_manual.IndicacionNoValida):
        portada_manual.regenerar(db, carrusel, "")


# --- Buscar en internet -------------------------------------------------------- #

def test_busca_no_elige_nada_por_su_cuenta(db, catalogo):
    with pytest.raises(portada_manual.IndicacionNoValida, match="Buscar en internet"):
        portada_manual.interpretar(db, "busca la portada oficial del documental")


def test_entre_comillas_se_busca_tal_cual(carrusel, monkeypatch):
    monkeypatch.setattr(portada_manual, "_consulta_con_modelo",
                        lambda *a: pytest.fail("no debía llamar al modelo"))
    assert portada_manual.consulta_de_busqueda(
        carrusel, "busca «cartel Robe el buen guerrero»") == "cartel Robe el buen guerrero"


def test_la_consulta_lleva_el_contexto_del_post(carrusel, monkeypatch):
    monkeypatch.setattr(portada_manual, "_consulta_con_modelo",
                        lambda pedido, ctx: "cartel oficial documental Robe el buen guerrero")
    assert portada_manual.consulta_de_busqueda(
        carrusel, "busca la portada oficial del documental"
    ) == "cartel oficial documental Robe el buen guerrero"


def test_un_nombre_inventado_por_el_modelo_no_se_busca(carrusel, monkeypatch):
    monkeypatch.setattr(portada_manual, "_consulta_con_modelo",
                        lambda pedido, ctx: "cartel documental Netflix Robe")
    consulta = portada_manual.consulta_de_busqueda(carrusel, "busca el cartel del documental")
    assert "Netflix" not in consulta
    assert consulta.startswith("el cartel del documental") and "buen guerrero" in consulta


def test_buscar_reintenta_una_vez_y_deduplica(carrusel, monkeypatch):
    from app.services.instagram import web_image

    llamadas = []

    def search(q, depth=20):
        llamadas.append(q)
        if len(llamadas) == 1:
            return []        # el timeout suelto de DataForSEO
        r = {"url": "https://img.rtve.es/cartel.jpg", "thumb": "https://t/1",
             "title": "Robe: el buen guerrero", "site": "RTVE.es", "page_url": "https://rtve.es/x"}
        return [r, dict(r), {"url": "data:image/jpeg;base64,xx"}]

    monkeypatch.setattr(web_image, "search", search)
    consulta, candidatos = portada_manual.buscar(carrusel, "busca «Robe el buen guerrero»")
    assert len(llamadas) == 2
    assert [c["url"] for c in candidatos] == ["https://img.rtve.es/cartel.jpg"]


def test_la_elegida_de_la_galeria_deja_su_procedencia(db, catalogo, carrusel, pintor):
    portada_manual.regenerar(db, carrusel, "https://img.rtve.es/cartel.jpg RTVE.es",
                             pagina="https://www.rtve.es/play/x")
    ev = db.execute(select(InstagramPostEvidence)).scalar_one()
    assert (ev.photo_page_url, ev.photo_site) == ("https://www.rtve.es/play/x", "RTVE.es")
    assert carrusel.caption.endswith("📷 RTVE.es")
    assert carrusel.image_origin == "a_mano"
