"""El aviso de errata exige un email para poder contestar (08-12-2026).

Quien avisaba sin sesión quedaba «anónimo» y no había a quién darle las gracias ni
pedirle la fuente (#54, #55). Con sesión vale el email de la cuenta.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.routers.errata import ErrataIn, report_errata


class _DB:
    def __init__(self):
        self.added = []

    def add(self, obj):
        obj.id = 1
        self.added.append(obj)

    def commit(self):
        pass

    def refresh(self, obj):
        pass


class _User:
    email = "lector@example.com"


def _aviso(**kw):
    base = dict(target_type="content", page_ref="/personas/x",
                reported_wrong="mal", suggested_right="bien")
    base.update(kw)
    return ErrataIn(**base)


def test_sin_sesion_y_sin_email_se_rechaza():
    with pytest.raises(HTTPException) as e:
        report_errata(_aviso(), db=_DB(), user=None)
    assert e.value.status_code == 422
    assert "email" in e.value.detail


def test_email_mal_formado_se_rechaza():
    with pytest.raises(HTTPException):
        report_errata(_aviso(email="no-es-un-email"), db=_DB(), user=None)


def test_sin_sesion_guarda_email_y_nombre():
    db = _DB()
    report_errata(_aviso(email="  Ana@Example.com ", name=" Ana "), db=db, user=None)
    rep = db.added[0]
    assert rep.contact_email == "ana@example.com"
    assert rep.contact_name == "Ana"
    assert rep.reporter == "anónimo"


def test_nombre_es_opcional():
    db = _DB()
    report_errata(_aviso(email="ana@example.com"), db=db, user=None)
    assert db.added[0].contact_name is None


def test_con_sesion_vale_el_email_de_la_cuenta():
    db = _DB()
    report_errata(_aviso(), db=db, user=_User())
    assert db.added[0].contact_email == "lector@example.com"
