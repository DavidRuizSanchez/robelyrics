"""Dos posts con el mismo titular no comparten ficheros de imagen (11-12-2026)."""
import os

from app.services.instagram import carousel, config, imaging


def test_prefijo_lleva_el_id_del_item():
    assert imaging.prefijo_fichero({"item_id": 607}, 389779) == "post_607_389779"
    assert imaging.prefijo_fichero({"item_id": 608}, 389779) == "post_608_389779"
    assert imaging.prefijo_fichero({}, 389779) == "post_389779"


def test_dos_versos_de_la_misma_cancion_no_se_pisan(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "IMAGES_DIR", str(tmp_path))
    monkeypatch.setattr(imaging, "_ai_background", lambda subject, seed: imaging._gradient_background(seed))
    rutas = {}
    for item_id in (607, 608):
        topic = {"item_id": item_id, "title": "Pedrá", "headline": "Pedrá", "category": "Música"}
        specs = [{"kind": "cover"}, {"kind": "fact", "eyebrow": "1995", "text": f"Texto del item {item_id}."}]
        rutas[item_id], _ = carousel.render(topic, specs, slot=2)
    assert not set(rutas[607]) & set(rutas[608])
    assert all(os.path.exists(r) for r in rutas[607] + rutas[608])
