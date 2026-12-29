"""``app.i18n.core``: Meldungstyp, Katalogsuche, Text/Tree in Antwortmodellen (3.0.2)."""
from __future__ import annotations

import copy
import json
import pickle
from typing import Any, Optional

import pytest
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, TypeAdapter, field_validator

from app.i18n import M, Msg, N, Text, Tree, core, current_language, join, localize, parse_language, untranslated, \
    use_language

ZONE = "Zone '{zone}' fehlt auf {server}"
CATALOG = {
    ZONE: {"en": "Zone '{zone}' is missing on {server}", "hu": "A(z) '{zone}' zóna hiányzik innen: {server}"},
    "Test fehlgeschlagen: {grund}": {"en": "Test failed: {grund}"},
    "unbekannter Fehler": {"en": "unknown error", "sr": "nepoznata greška"},
    "Ungueltig": {"de": "Ungültig", "en": "Invalid"},
    "Zone created": {"source": "en", "de": "Zone angelegt"},
    "Kaputt {a}": {"en": "Broken {b}"},
}


@pytest.fixture(autouse=True)
def _catalog(monkeypatch):
    monkeypatch.setattr(core, "CATALOG", CATALOG)


@pytest.fixture
def msg():
    return M(ZONE, zone="a.example", server="ns1")


# --------------------------------------------------------------------------------------------------- Msg ist ein str
def test_message_is_the_german_string(msg):
    text = "Zone 'a.example' fehlt auf ns1"
    assert isinstance(msg, str) and msg == text and hash(msg) == hash(text)
    assert msg in {text} and f"{msg}!" == text + "!" and "%s" % msg == text
    assert json.dumps({"d": msg, "l": [msg]}, ensure_ascii=False) == json.dumps({"d": text, "l": [text]}, ensure_ascii=False)
    assert msg.encode() == text.encode() and msg.upper() == text.upper()


def test_message_survives_str_exception_slice_strip_copy(msg):
    for same in (str(msg), str(ValueError(msg)), msg[:500], msg.strip(), copy.deepcopy(msg),
                 pickle.loads(pickle.dumps(msg))):
        assert isinstance(same, Msg) and same.render("en") == "Zone 'a.example' is missing on ns1"
    # abgeschnitten/verkettet: normaler deutscher Text, nie halb uebersetzt
    for plain in (msg[:4], msg + "!", msg.replace("ns1", "ns2")):
        assert type(plain) is str


def test_constants_with_late_format():
    const = M(ZONE, server="ns1")
    assert const == ZONE  # noch unvollstaendig: Vorlage bleibt lesbar, keine Ausnahme beim Import
    done = const.format(zone="b.example")
    assert done == "Zone 'b.example' fehlt auf ns1" and done.render("en") == "Zone 'b.example' is missing on ns1"
    assert const == ZONE
    assert M("Muster {username} ohne Parameter") == "Muster {username} ohne Parameter"


def test_nested_messages_and_exceptions():
    inner = M("unbekannter Fehler")
    for grund in (inner, ValueError(inner), RuntimeError(inner)):
        outer = M("Test fehlgeschlagen: {grund}", grund=grund)
        assert outer == "Test fehlgeschlagen: unbekannter Fehler"
        assert outer.render("en") == "Test failed: unknown error"
        assert not isinstance(outer.params["grund"], BaseException)
    assert M("Test fehlgeschlagen: {grund}", grund=OSError("connection refused")).render("en") == \
        "Test failed: connection refused"


def test_parameter_values_are_never_templates():
    evil = "{0.__class__} {zone}"
    m = M(ZONE, zone=evil, server="{server}")
    assert m == "Zone '{0.__class__} {zone}' fehlt auf {server}"
    assert m.render("en") == "Zone '{0.__class__} {zone}' is missing on {server}"


def test_neutral_and_join():
    inner = M("unbekannter Fehler")
    n = N("error: {detail}", detail=inner)
    assert n == "error: unbekannter Fehler" and n.render("en") == "error: unknown error"
    assert n.render("de") == "error: unbekannter Fehler" and n.startswith("error: ")
    assert N("{a}: {b}").format(a="x", b=inner).render("en") == "x: unknown error"
    j = join("; ", [inner, "ns1", ValueError(inner)])
    assert j == "unbekannter Fehler; ns1; unbekannter Fehler" and j.render("en") == "unknown error; ns1; unknown error"
    assert pickle.loads(pickle.dumps(j)).render("en") == j.render("en")
    assert join(", ", []) == ""


# ------------------------------------------------------------------------------------------------------ Katalogsuche
def test_fallback_order(msg):
    assert msg.render("hu") == "A(z) 'a.example' zóna hiányzik innen: ns1"
    assert msg.render("sr") == "Zone 'a.example' is missing on ns1"  # fehlt -> Englisch
    assert msg.render("de") == msg.render(None) == "Zone 'a.example' fehlt auf ns1"
    assert M("Ohne Eintrag").render("en") == "Ohne Eintrag"  # -> deutscher Quelltext
    assert type(msg.render(None)) is str


def test_german_override_only_when_requested():
    m = M("Ungueltig")
    assert m == "Ungueltig" and m.render(None) == "Ungueltig"
    assert m.render("de") == "Ungültig" and m.render("hu") == "Invalid"


def test_english_source_text():
    m = M("Zone created")
    assert m == "Zone created" and m.render("de") == "Zone angelegt"
    assert m.render("en") == m.render("bs") == "Zone created"


def test_broken_translation_falls_back_to_german(caplog):
    assert M("Kaputt {a}", a=1).render("en") == "Kaputt 1"
    assert "Kaputt" in caplog.text


@pytest.mark.parametrize("value, expected", [
    ("en", "en"), ("EN", "en"), (" hu ", "hu"), ("de-AT", "de"), ("sr_Latn_RS", "sr"), ("hr", "hr"), ("bs", "bs"),
    ("fr", None), ("", None), (None, None), ("en,de;q=0.5", None), ("*", None), ("../en", None),
])
def test_parse_language(value, expected):
    assert parse_language(value) == expected


# ---------------------------------------------------------------------------------------------------------- Ausgabe
def test_localize_walks_structures(msg):
    data = {"m": msg, "l": [msg, 1, None], "t": (msg,), "d": {"x": {"y": msg}}, "s": "Zone", "b": True}
    assert localize(data) is data  # keine Sprache -> dasselbe Objekt, kein Durchlauf
    en = "Zone 'a.example' is missing on ns1"
    assert localize(data, "en") == {"m": en, "l": [en, 1, None], "t": [en], "d": {"x": {"y": en}}, "s": "Zone", "b": True}
    with use_language("en"):
        assert localize(msg) == en and current_language() == "en"
        with untranslated():
            assert localize(msg) == msg
    assert current_language() is None


class Plain(BaseModel):
    message: str
    error: Optional[str] = None
    warnings: list[str] = []
    fanout: Optional[dict[str, str]] = None
    details: Optional[dict[str, Any]] = None


class Localized(BaseModel):
    message: Text
    error: Optional[Text] = None
    warnings: list[Text] = []
    fanout: Optional[dict[str, Text]] = None
    details: Tree[Optional[dict[str, Any]]] = None


def _data(m):
    return {"message": m, "error": m, "warnings": [m], "fanout": {"ns1": m}, "details": {"a": [m, {"b": m}], "n": 1.5}}


def test_text_and_tree_fields(msg):
    model = Localized(**_data(msg))
    german = Plain(**_data(str.__str__(msg)))
    # ohne Sprache: Byte fuer Byte wie mit str-Feldern
    assert model.model_dump_json() == german.model_dump_json()
    assert TypeAdapter(Localized).dump_json(model) == TypeAdapter(Plain).dump_json(german)
    en = "Zone 'a.example' is missing on ns1"
    with use_language("en"):
        assert json.loads(model.model_dump_json()) == _data(en)
        assert model.model_dump(mode="json") == jsonable_encoder(model) == _data(en)
        # fuer Audit/Datenbank: Python-Modus behaelt Msg (= deutsch), JSON-Modus nur in untranslated()
        assert model.model_dump() == _data(msg)
        with untranslated():
            assert model.model_dump(mode="json") == _data(msg)
    # dasselbe Objekt (Cache) danach wieder deutsch bzw. in anderer Sprache
    assert json.loads(model.model_dump_json()) == _data(msg)
    with use_language("hu"):
        assert model.model_dump(mode="json")["message"] == "A(z) 'a.example' zóna hiányzik innen: ns1"


def test_plain_str_field_loses_translation_but_stays_german(msg):
    with use_language("en"):
        assert Plain(message=msg).model_dump(mode="json")["message"] == msg


def test_text_keeps_validation_and_schema():
    with pytest.raises(ValueError):
        Localized(message=5)
    for mode in ("validation", "serialization"):
        a, b = Localized.model_json_schema(mode=mode), Plain.model_json_schema(mode=mode)
        assert {**a, "title": ""} == {**b, "title": ""}


def test_validator_message_is_reachable():
    class In(BaseModel):
        name: str

        @field_validator("name")
        @classmethod
        def _check(cls, v):
            raise ValueError(M("Ungueltig"))

    with pytest.raises(ValueError) as exc:
        In(name="x")
    (err,) = exc.value.errors()
    assert err["msg"] == "Value error, Ungueltig"
    assert str(err["ctx"]["error"]).render("en") == "Invalid"
