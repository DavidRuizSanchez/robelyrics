"""«Rehacer material» de IG en segundo plano, conservando la imagen elegida (16-12-2026).

`prepare` tardó ~8,6 min con el #662 (15-12-2026) y Cloudflare corta a los 100 s:
desde el panel solo se veía un 524. Además, rehacer pintaba la portada desde cero y se llevaba por
delante la imagen elegida a mano. Estos tests fijan:

- la reserva atómica (un doble clic no lanza dos `prepare`) y su caducidad;
- que el goteo no publica lo que se está rehaciendo (contra la consulta REAL);
- que un rehacer que no sale deja el material de antes y retiene el post, sin
  `failed` ni intentos gastados (eso abriría el cortacircuitos de Meta);
- que el bloque reserva cada post al empezarlo, no todos al encolar;
- que la elección manual se guarda y se vuelve a aplicar.
"""
from __future__ import annotations

import os
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi import BackgroundTasks, HTTPException
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import (
    Album,
    Artist,
    InstagramPostEvidence,
    InstagramQueueItem,
    InstagramQueueMedia,
    Person,
    SeoContent,
    VideoClip,
)
from app.services.instagram import imaging, portada_manual, publisher, rehacer
from app.tests.test_admin_summary import _con_dependencias

AHORA = datetime.now(UTC)


@pytest.fixture()
def fabrica():
    """Una fábrica de sesiones sobre la MISMA base en memoria: el trabajo en
    segundo plano abre la suya, como en prod."""
    from sqlalchemy import ARRAY, JSON, MetaData, Text, create_engine
    from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR

    md = MetaData()
    modelos = (Person, SeoContent, Artist, Album, InstagramQueueItem,
               InstagramQueueMedia, InstagramPostEvidence, VideoClip)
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
    engine = create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    md.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture()
def db(fabrica):
    s = fabrica()
    yield s
    s.close()


def _item(db, **kw) -> InstagramQueueItem:
    base = dict(day=date.today(), slot=1, position=0, content_type="quote",
                title="Un verso", category="Letras", caption="texto de antes",
                image_path="/tmp/no-existe.jpg", media_type="IMAGE", status="prepared",
                attempts=0, needs_human=False)
    base.update(kw)
    it = InstagramQueueItem(**base)
    db.add(it)
    db.commit()
    db.refresh(it)
    return it


# --- La reserva ------------------------------------------------------------------ #

def test_la_reserva_es_de_uno_solo(db):
    it = _item(db)
    assert rehacer.reservar(db, it.id) is True
    assert rehacer.reservar(db, it.id) is False      # el doble clic no lanza otro


def test_lo_publicado_no_se_rehace(db):
    it = _item(db, status="published")
    assert rehacer.reservar(db, it.id) is False


def test_una_reserva_muerta_caduca(db):
    """Un reinicio (un deploy) mata el trabajo sin que nadie lo marque."""
    it = _item(db, rehacer_desde=AHORA - timedelta(minutes=publisher.CADUCA_REHACER_MIN + 1))
    db.refresh(it)
    assert publisher.rehacer_perdido(it) and not publisher.rehaciendo(it)
    assert rehacer.reservar(db, it.id) is True


def test_reservar_limpia_lo_de_la_vez_anterior(db):
    it = _item(db, rehacer_error="viejo", rehacer_aviso="viejo")
    rehacer.reservar(db, it.id)
    db.refresh(it)
    assert (it.rehacer_error, it.rehacer_aviso) == (None, None)
    assert publisher.rehaciendo(it)


# --- El goteo no publica lo que se está rehaciendo ---------------------------- #

def test_el_goteo_salta_lo_que_se_esta_rehaciendo(db):
    it = _item(db, rehacer_desde=AHORA)
    assert publisher.next_pending(db) is None
    assert publisher.due_pinned(db) == []
    it.publish_at = AHORA - timedelta(minutes=5)
    db.commit()
    assert publisher.due_pinned(db) == []


def test_una_reserva_caducada_no_lo_deja_fuera_para_siempre(db):
    it = _item(db, rehacer_desde=AHORA - timedelta(hours=1))
    assert publisher.next_pending(db).id == it.id


def test_sin_reserva_sale_como_siempre(db):
    it = _item(db)
    assert publisher.next_pending(db).id == it.id


# --- El trabajo ------------------------------------------------------------------ #

def test_rehecho_suelta_la_reserva(db, fabrica, monkeypatch):
    it = _item(db)
    rehacer.reservar(db, it.id)

    def prepare(s, item):
        item.caption = "texto nuevo"
        s.commit()
        return item

    monkeypatch.setattr(publisher, "prepare", prepare)
    rehacer.ejecutar(it.id, sesion=fabrica)
    db.expire_all()
    it = db.get(InstagramQueueItem, it.id)
    assert it.caption == "texto nuevo"
    assert it.rehacer_desde is None and it.rehacer_error is None
    assert it.needs_human is False


def test_si_no_sale_queda_el_material_de_antes_y_retenido(db, fabrica, monkeypatch):
    it = _item(db)
    rehacer.reservar(db, it.id)

    def prepare(s, item):
        item.caption = "a medio escribir"
        raise publisher.SinMaterial("no hay cuerpo del artículo: pégalo a mano")

    monkeypatch.setattr(publisher, "prepare", prepare)
    rehacer.ejecutar(it.id, sesion=fabrica)
    db.expire_all()
    it = db.get(InstagramQueueItem, it.id)
    assert it.caption == "texto de antes"                 # rollback
    assert it.status == "prepared" and it.attempts == 0   # no es un fallo de Meta
    assert it.needs_human is True                          # no vuelve solo al goteo
    assert "pégalo a mano" in it.rehacer_error
    assert it.error.startswith("No se ha podido rehacer")
    assert it.rehacer_desde is None


def test_un_reventon_tambien_se_cuenta(db, fabrica, monkeypatch):
    it = _item(db)
    rehacer.reservar(db, it.id)
    monkeypatch.setattr(publisher, "prepare",
                        lambda s, item: (_ for _ in ()).throw(KeyError("x")))
    rehacer.ejecutar(it.id, sesion=fabrica)
    db.expire_all()
    it = db.get(InstagramQueueItem, it.id)
    assert it.rehacer_error.startswith("error inesperado")
    assert it.rehacer_desde is None and it.needs_human is True


def test_el_bloque_reserva_cada_post_al_empezarlo(db, fabrica, monkeypatch):
    """Reservarlos todos al encolar haría caducar al tercero mientras espera."""
    a, b, ocupado = _item(db), _item(db, position=1), _item(db, position=2)
    rehacer.reservar(db, ocupado.id)
    visto = []

    def prepare(s, item):
        otro = s.get(InstagramQueueItem, b.id if item.id == a.id else a.id)
        visto.append((item.id, publisher.rehaciendo(item), publisher.rehaciendo(otro)))
        return item

    monkeypatch.setattr(publisher, "prepare", prepare)
    rehacer.ejecutar_bloque([a.id, b.id, ocupado.id], sesion=fabrica)
    assert visto == [(a.id, True, False), (b.id, True, False)]   # el ocupado se salta


# --- El panel ------------------------------------------------------------------- #

def test_el_panel_encola_y_responde_al_momento(db, monkeypatch):
    from app.routers import admin

    it = _item(db)
    tareas = BackgroundTasks()
    out = admin.admin_ig_prepare(it.id, tareas, db=db, _admin=None)
    assert out.rehaciendo is True
    assert [t.func for t in tareas.tasks] == [rehacer.ejecutar]
    with pytest.raises(HTTPException) as exc:
        admin.admin_ig_prepare(it.id, BackgroundTasks(), db=db, _admin=None)
    assert exc.value.status_code == 409


def test_mientras_se_rehace_no_se_toca(db):
    from app.routers import admin

    it = _item(db, rehacer_desde=AHORA)
    for accion in (
        lambda: admin.admin_ig_discard(it.id, db=db, _admin=None),
        lambda: admin.admin_ig_update(it.id, admin.AdminIGUpdateIn(caption="x"),
                                      db=db, _admin=None),
        lambda: admin.admin_ig_publish(it.id, admin.AdminIGPublishIn(dry_run=True),
                                       db=db, _admin=None),
        lambda: admin.admin_ig_imagen(it.id, admin.AdminIGImagenIn(indicaciones=""),
                                      db=db, _admin=None),
    ):
        with pytest.raises(HTTPException) as exc:
            accion()
        assert exc.value.status_code == 409
    db.refresh(it)
    assert it.status == "prepared" and it.caption == "texto de antes"


def test_el_estado_dice_si_se_perdio(db):
    from app.routers import admin

    it = _item(db, rehacer_desde=AHORA - timedelta(hours=1))
    estado = admin.admin_ig_rehacer_estado(it.id, db=db, _admin=None)
    assert estado.rehaciendo is False and "reinicio" in estado.rehacer_error


# --- La imagen elegida a mano --------------------------------------------------- #

@pytest.fixture()
def carrusel(db, tmp_path):
    item = _item(db, content_type="news", title="Titular", category="Cultura",
                 caption="Texto\n\n📷 Viejo", media_type="CAROUSEL")
    rutas = []
    for i, rol in enumerate(("cover", "fact")):
        ruta = tmp_path / f"post_{item.id}_{i}.jpg"
        ruta.write_bytes(b"x")
        rutas.append(str(ruta))
        item.media.append(InstagramQueueMedia(position=i, kind="image", role=rol,
                                              local_path=str(ruta)))
    item.image_path = rutas[0]
    item.portada = {"headline": "Titular", "category": "Cultura", "verse": {}}
    db.add(InstagramPostEvidence(item_id=item.id, photo_source="google_images"))
    db.commit()
    return item


@pytest.fixture()
def pintor(monkeypatch, tmp_path):
    visto: dict = {}

    def generate(topic, slot=1):
        visto.update(topic)
        ruta = tmp_path / f"nueva_{topic['item_id']}.jpg"
        ruta.write_bytes(b"nueva")
        topic["fondo_usado"] = "foto" if topic.get("image_hint") else "ia"
        if topic.get("guardar_fondo"):
            with open(topic["guardar_fondo"], "wb") as f:
                f.write(b"fondo")
        return str(ruta), bool(topic.get("image_hint"))

    monkeypatch.setattr(imaging, "generate", generate)
    monkeypatch.setattr(portada_manual.carousel, "_marcar_portada", lambda r, t: None)
    monkeypatch.setattr(portada_manual.config, "IMAGES_DIR", str(tmp_path))
    return visto


def test_cambiar_la_imagen_guarda_la_eleccion(db, carrusel, pintor):
    portada_manual.regenerar(db, carrusel, "https://img.rtve.es/cartel.jpg RTVE.es",
                             pagina="https://www.rtve.es/play/x")
    db.refresh(carrusel)
    manual = portada_manual.manual_de(carrusel)
    assert manual["fuente"] == "url" and manual["url"] == "https://img.rtve.es/cartel.jpg"
    assert manual["credito"] == "RTVE.es" and manual["pagina"] == "https://www.rtve.es/play/x"
    assert carrusel.portada["headline"] == "Titular"          # lo de antes sigue


def test_el_arte_elegido_guarda_su_fondo(db, carrusel, pintor):
    portada_manual.regenerar(db, carrusel, "una sala de cine vacía")
    db.refresh(carrusel)
    manual = portada_manual.manual_de(carrusel)
    assert manual["fuente"] == "arte" and os.path.exists(manual["fondo"])
    topic: dict = {"image_hint": "https://auto/foto.jpg", "image_credit": "Auto"}
    assert portada_manual.aplicar_a_topic(topic, manual) is None
    assert topic["fondo_local"] == manual["fondo"]
    assert "image_hint" not in topic and "image_credit" not in topic
    assert topic["image_origin"] == "ia_a_mano"


def test_la_eleccion_se_vuelve_a_aplicar(monkeypatch):
    monkeypatch.setattr(imaging, "descargar_imagen", lambda url, timeout=60.0: object())
    manual = {"fuente": "ficha", "url": "https://x/robe.jpg", "credito": "Fulano · CC BY",
              "kind": "photo", "detalle": "la foto de la ficha de Robe"}
    topic = {"image_hint": "https://auto/otra.jpg", "image_hint_thumb": "https://t",
             "image_credit": "Auto"}
    assert portada_manual.aplicar_a_topic(topic, manual) is None
    assert topic["image_hint"] == "https://x/robe.jpg" and "image_hint_thumb" not in topic
    assert topic["image_credit"] == "Fulano · CC BY" and topic["image_origin"] == "ficha"


def test_si_ya_no_baja_se_avisa_y_no_se_toca_nada(monkeypatch):
    def falla(url, timeout=60.0):
        raise OSError("404")

    monkeypatch.setattr(imaging, "descargar_imagen", falla)
    manual = {"fuente": "url", "url": "https://x/caida.jpg", "detalle": "la imagen de x"}
    topic = {"image_hint": "https://auto/otra.jpg"}
    aviso = portada_manual.aplicar_a_topic(topic, manual)
    assert "ya no se puede descargar" in aviso
    assert topic == {"image_hint": "https://auto/otra.jpg"}


def test_sin_eleccion_no_hay_manual(carrusel):
    assert portada_manual.manual_de(carrusel) is None


def test_mientras_se_rehace_no_se_cambia_la_imagen(db, carrusel, pintor):
    carrusel.rehacer_desde = AHORA
    db.commit()
    with pytest.raises(portada_manual.IndicacionNoValida, match="rehaciendo"):
        portada_manual.regenerar(db, carrusel, "")


def test_prepare_conserva_la_imagen_elegida(db, monkeypatch, tmp_path):
    """El camino entero: rehacer reescribe el texto y pinta con la imagen elegida,
    no con la que habría buscado solo."""
    monkeypatch.setattr(publisher, "_redactar_con_corpus", lambda *a, **k: None)
    monkeypatch.setattr(publisher, "_corpus_context", lambda *a, **k: {})
    monkeypatch.setattr(publisher.robe_quote, "verso_de_cancion", lambda *a, **k: {})
    monkeypatch.setattr(publisher.carousel, "plan", lambda *a, **k: None)
    monkeypatch.setattr(publisher, "captions", type("C", (), {
        "build": staticmethod(lambda db, topic: f"texto nuevo\n\n📷 {topic.get('image_credit')}"),
    }))
    monkeypatch.setattr(imaging, "descargar_imagen", lambda url, timeout=60.0: object())
    pintado: dict = {}

    def generate(topic, slot=1):
        pintado.update(topic)
        ruta = tmp_path / "portada.jpg"
        ruta.write_bytes(b"x")
        topic["fondo_usado"] = "foto"
        return str(ruta), True

    monkeypatch.setattr(imaging, "generate", generate)
    it = _item(db, content_type="news", category="Blog", title="Un post del blog",
               summary="Resumen del post del blog.", status="pending")
    it.portada = {"headline": "Viejo", "category": "Blog", "verse": {}, "manual": {
        "fuente": "url", "url": "https://img.rtve.es/cartel.jpg", "credito": "RTVE.es",
        "kind": "photo", "detalle": "la imagen de rtve", "escena": "", "fondo": "",
        "indicaciones": "https://img.rtve.es/cartel.jpg RTVE.es", "pagina": ""}}
    db.add(InstagramPostEvidence(item_id=it.id, photo_source="google_images"))
    db.commit()

    publisher.prepare(db, it)
    db.refresh(it)
    assert pintado["image_hint"] == "https://img.rtve.es/cartel.jpg"
    assert it.image_origin == "a_mano"
    assert it.caption.endswith("📷 RTVE.es")
    assert portada_manual.manual_de(it)["url"] == "https://img.rtve.es/cartel.jpg"
    ev = db.query(InstagramPostEvidence).one()
    assert ev.photo_verdict == "elegida_a_mano"
