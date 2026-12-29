"""Webhook-Test und "Erneut senden" in der Sprache der Oberflaeche, gegen MariaDB (3.0.2; ``requires_db``).

Uebersetzt wird nur die Antwort: ``webhook_deliveries.last_error``, Nutzlast und Audit bleiben deutsch/unveraendert.
"""
from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.i18n import LANGUAGES, core
from dbutil import requires_db
from test_webhook_outbox_db import _db, _delivery, _get, _hook, _rows, _run, _user, transport  # noqa: F401 - Fixtures

pytestmark = requires_db


def _say(template, lang, **params):
    text = template if lang is None else core.CATALOG[template].get(lang, template)
    assert lang in (None, "de") or text != template
    return text.format(**params)


def _client(uid, lang):
    from app.core.auth import create_access_token
    from app.main import app
    from app.models.models import User

    user = _run(_get(User, uid))
    c = TestClient(app, raise_server_exceptions=False)
    c.headers["Authorization"] = f"Bearer {create_access_token(data={'sub': str(user.id)}, user=user)}"
    if lang:
        c.headers["X-UI-Language"] = lang
    return c


@pytest.mark.parametrize("lang", [None, *LANGUAGES])
def test_webhook_test_message_is_translated_but_stored_german(transport, lang):  # noqa: F811
    from app.routers import webhooks as webhooks_router

    uid = _run(_user("i18n"))
    hid = _run(_hook(uid))
    c = _client(uid, lang)
    path = f"/api/v1/auth/me/webhooks/{hid}/test"

    r = c.post(path)
    assert r.status_code == 200, r.text
    ms = r.json()["delivery"]["last_duration_ms"]
    assert r.json()["message"] == _say("Test erfolgreich (HTTP {status}, {ms} ms)", lang, status=200, ms=ms)
    r = c.post(path)
    assert r.status_code == 429
    template = "Bitte {sekunden} Sekunden warten, bevor du erneut einen Test sendest"
    left = int(r.headers.get("retry-after") or next(w for w in r.json()["detail"].split() if w.isdigit()))
    assert r.json() == {"detail": _say(template, lang, sekunden=left)}

    webhooks_router._last_test.clear()
    transport["handler"] = lambda req: httpx.Response(302, headers={"Location": "https://example.org/"})
    r = c.post(path)
    redirect = "Weiterleitung (HTTP {code}) wird nicht verfolgt"
    assert r.json()["message"] == _say("Test fehlgeschlagen: {grund}", lang, grund=_say(redirect, lang, code=302))

    def refuse(req):
        raise httpx.ConnectError("Connection refused")

    webhooks_router._last_test.clear()
    transport["handler"] = refuse
    r = c.post(path)
    assert r.json()["message"] == _say("Test fehlgeschlagen: {grund}", lang, grund=_say(
        "Verbindungsaufbau fehlgeschlagen", lang) + " (ConnectError): Connection refused")
    assert r.json()["delivery"]["last_error"] == "Verbindungsaufbau fehlgeschlagen (ConnectError): Connection refused"

    rows = _run(_rows(webhook_id=hid))
    assert [x.last_error for x in rows] == [
        None, "Weiterleitung (HTTP 302) wird nicht verfolgt",
        "Verbindungsaufbau fehlgeschlagen (ConnectError): Connection refused"]
    # das Protokoll liefert den gespeicherten Text (die Seite zeigt last_error_code)
    listed = c.get(f"/api/v1/auth/me/webhooks/{hid}/deliveries").json()["deliveries"]
    assert {x["last_error"] for x in listed} == {x.last_error for x in rows}
    # Nutzlast unabhaengig von der Sprache der Oberflaeche
    for req in transport["requests"]:
        assert "X-UI-Language" not in req.headers
        assert json.loads(req.content)["data"]["message"] == "Test-Zustellung aus PDNS Manager"


@pytest.mark.parametrize("lang", [None, *LANGUAGES])
def test_retry_messages(lang):
    uid = _run(_user("i18n_retry"))
    hid = _run(_hook(uid))
    c = _client(uid, lang)
    queued = _run(_delivery(hid, uid, status="queued"))
    dead = _run(_delivery(hid, uid, status="dead", attempts=6))
    base = f"/api/v1/auth/me/webhooks/{hid}/deliveries"
    r = c.post(f"{base}/{queued}/retry")
    assert (r.status_code, r.json()) == (409, {"detail": _say(
        "Diese Zustellung ist bereits eingeplant oder wird gerade gesendet", lang)})
    r = c.post(f"{base}/{dead}/retry")
    assert r.status_code == 200 and r.json()["message"] == _say("Zustellung neu eingeplant", lang)
    from app.models.models import Webhook
    from test_webhook_outbox_db import _set

    _run(_set(Webhook, hid, is_active=False))
    r = c.post(f"{base}/{dead}/retry")
    assert (r.status_code, r.json()) == (409, {"detail": _say("Webhook ist deaktiviert – bitte zuerst aktivieren", lang)})
