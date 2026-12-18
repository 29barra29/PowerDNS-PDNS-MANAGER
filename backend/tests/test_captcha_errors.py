"""Captcha-Pruefung (3.0.1): Fehlerklassen, Meldungen, fail-closed, Login-Antwort und Admin-Test.

Der Provider wird ueber ``captcha.set_transport_for_tests(httpx.MockTransport(...))`` simuliert – es geht keine
Anfrage nach draussen. Hintergrund: nach einem Host-Neustart lieferte jede Anmeldung nur "Captcha konnte nicht
geprueft werden", Ursache war die Namensaufloesung im Container.
"""
from __future__ import annotations

import logging
import socket

import httpx
import pytest
from fastapi import HTTPException

from app.services import captcha

SECRET = "captcha-geheim-0815"
TOKEN = "browser-token-xyz"
TURNSTILE_HOST = "challenges.cloudflare.com"


@pytest.fixture(autouse=True)
def _clean():
    captcha._failure_log_state.clear()
    yield
    captcha.set_transport_for_tests(None)
    captcha._failure_log_state.clear()


def provider(handler):
    """MockTransport mit Aufrufliste; ``handler(request)`` liefert Response oder wirft."""
    calls: list[httpx.Request] = []

    def _h(request: httpx.Request):
        calls.append(request)
        return handler(request)

    captcha.set_transport_for_tests(httpx.MockTransport(_h))
    return calls


def dns_error(request):
    """So kommt "Temporary failure in name resolution" bei httpx an (gaierror als Ursache)."""
    try:
        raise socket.gaierror(socket.EAI_AGAIN, "Temporary failure in name resolution")
    except socket.gaierror as exc:
        raise httpx.ConnectError("[Errno -3] Temporary failure in name resolution", request=request) from exc


async def check(**kw):
    args = {"provider": "turnstile", "secret_key": SECRET, "token": TOKEN}
    args.update(kw)
    return await captcha.check_captcha_token(**args)


async def raised(monkeypatch, token=TOKEN, settings=None) -> HTTPException:
    async def _settings(db):
        return settings or {"provider": "turnstile", "site_key": "site", "secret_key": SECRET,
                            "secret_unreadable": False}

    monkeypatch.setattr(captcha, "get_captcha_settings", _settings)
    with pytest.raises(HTTPException) as exc_info:
        await captcha.verify_or_raise(None, token, "192.0.2.7")
    return exc_info.value


# ---------------------------------------------------------------------------------------------------------------------
# Erfolg und Anfrage
# ---------------------------------------------------------------------------------------------------------------------
async def test_success_sends_form_to_provider(monkeypatch):
    calls = provider(lambda r: httpx.Response(200, json={"success": True}))
    res = await check(remote_ip="192.0.2.7")
    assert res.ok and res.code is None and res.user_message is None and res.admin_message is None
    assert len(calls) == 1
    req = calls[0]
    assert str(req.url) == "https://challenges.cloudflare.com/turnstile/v0/siteverify" and req.method == "POST"
    body = req.content.decode()
    assert f"secret={SECRET}" in body and f"response={TOKEN}" in body and "remoteip=192.0.2.7" in body
    assert await captcha.verify_captcha_token("turnstile", SECRET, TOKEN) == (True, None)

    async def _settings(db):
        return {"provider": "turnstile", "site_key": "s", "secret_key": SECRET, "secret_unreadable": False}

    monkeypatch.setattr(captcha, "get_captcha_settings", _settings)
    assert await captcha.verify_or_raise(None, TOKEN) is None


@pytest.mark.parametrize("prov,host", [("turnstile", "challenges.cloudflare.com"), ("hcaptcha", "api.hcaptcha.com"),
                                       ("recaptcha", "www.google.com"), ("none", None), ("", None), ("x", None)])
def test_verify_host(prov, host):
    assert captcha.verify_host(prov) == host


# ---------------------------------------------------------------------------------------------------------------------
# (a) nicht erreichbar
# ---------------------------------------------------------------------------------------------------------------------
async def test_dns_failure_is_unreachable_with_hint(caplog, monkeypatch):
    provider(dns_error)
    with caplog.at_level(logging.ERROR, logger="app.services.captcha"):
        res = await check()
    assert not res.ok and res.unavailable and res.code == captcha.CODE_UNREACHABLE
    assert res.user_message == (
        "Captcha-Dienst nicht erreichbar: Der Server kann den Captcha-Anbieter nicht erreichen "
        "(Netzwerk/DNS des Servers pruefen). Bitte den Administrator informieren."
    )
    # Admin-Test: technisches Detail mit Host und Resolver-Meldung
    assert res.admin_message.startswith(captcha.MSG_UNREACHABLE + " Details: challenges.cloudflare.com: ")
    assert "Namensaufloesung fehlgeschlagen" in res.admin_message
    assert "Temporary failure in name resolution" in res.admin_message
    errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1
    assert TURNSTILE_HOST in errors[0] and "/etc/resolv.conf" in errors[0] and "INSTALL.md" in errors[0]
    assert "neu starten" in errors[0]
    assert SECRET not in caplog.text and TOKEN not in caplog.text

    exc = await raised(monkeypatch)
    assert exc.status_code == 503
    assert exc.detail == {"message": res.user_message, "code": "captcha_unreachable"}


async def test_connection_refused_is_unreachable_without_dns_hint(caplog):
    def refused(request):
        raise httpx.ConnectError("[Errno 111] Connection refused", request=request)

    provider(refused)
    with caplog.at_level(logging.ERROR, logger="app.services.captcha"):
        res = await check()
    assert res.code == captcha.CODE_UNREACHABLE and res.message == captcha.MSG_UNREACHABLE
    assert res.detail == f"{TURNSTILE_HOST}: [Errno 111] Connection refused"
    msg = caplog.records[-1].getMessage()
    assert "Firewall" in msg and "/etc/resolv.conf" not in msg


async def test_other_transport_errors_are_unreachable():
    def reset(request):
        raise httpx.ReadError("Connection reset by peer", request=request)

    provider(reset)
    assert (await check()).code == captcha.CODE_UNREACHABLE


# ---------------------------------------------------------------------------------------------------------------------
# (b) Zeitueberschreitung
# ---------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("exc_cls", [httpx.ConnectTimeout, httpx.ReadTimeout, httpx.PoolTimeout])
async def test_timeout(exc_cls, monkeypatch):
    def slow(request):
        raise exc_cls("timed out", request=request)

    provider(slow)
    res = await check()
    assert res.code == captcha.CODE_TIMEOUT and res.unavailable
    assert res.user_message == (captcha.MSG_TIMEOUT
                                + " Bitte spaeter erneut versuchen oder den Administrator informieren.")
    assert exc_cls.__name__ in res.admin_message and "5 s" in res.admin_message
    exc = await raised(monkeypatch)
    assert exc.status_code == 503 and exc.detail["code"] == "captcha_timeout"


# ---------------------------------------------------------------------------------------------------------------------
# (c) HTTP-Fehler, (d) ungueltige Antwort
# ---------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("status", [500, 502, 403, 302])
async def test_http_error_status(status, monkeypatch, caplog):
    provider(lambda r: httpx.Response(status, text="<html>kaputt</html>", headers={"location": "https://example.com/"}))
    with caplog.at_level(logging.WARNING, logger="app.services.captcha"):
        res = await check()
    assert res.code == captcha.CODE_PROVIDER_ERROR and res.unavailable
    assert res.message == f"Captcha-Dienst gestoert: Der Captcha-Anbieter hat mit HTTP {status} geantwortet."
    assert res.detail == f"{TURNSTILE_HOST}: HTTP {status}"
    assert f"HTTP {status}" in caplog.text
    exc = await raised(monkeypatch)
    assert exc.status_code == 503 and exc.detail["code"] == "captcha_provider_error"


@pytest.mark.parametrize("response", [
    httpx.Response(200, text="<html>Wartung</html>", headers={"content-type": "text/html; charset=utf-8"}),
    httpx.Response(200, json=["success", True]),
    httpx.Response(200, content=b"\xff\xfe\x00"),
])
async def test_invalid_answer(response, monkeypatch):
    provider(lambda r: response)
    res = await check()
    assert res.code == captcha.CODE_INVALID_RESPONSE and res.unavailable
    assert res.message == captcha.MSG_INVALID_RESPONSE and "kein JSON-Objekt" in res.detail
    exc = await raised(monkeypatch)
    assert exc.status_code == 503 and exc.detail["code"] == "captcha_invalid_response"


async def test_unexpected_error_is_fail_closed(monkeypatch):
    def boom(request):
        raise RuntimeError("unerwartet")

    provider(boom)
    res = await check()
    assert res.code == captcha.CODE_ERROR and not res.ok
    assert res.user_message == captcha.MSG_ERROR + " Bitte den Administrator informieren."
    exc = await raised(monkeypatch)
    assert exc.status_code == 503 and exc.detail["code"] == "captcha_error"


# ---------------------------------------------------------------------------------------------------------------------
# (e) abgelehntes Token (Verhalten wie bisher: 400 mit Text)
# ---------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("codes", [["timeout-or-duplicate"], ["invalid-input-response"], ["missing-input-response"]])
async def test_expired_token(codes, monkeypatch):
    provider(lambda r: httpx.Response(200, json={"success": False, "error-codes": codes}))
    res = await check()
    assert res.code == captcha.CODE_EXPIRED and not res.unavailable
    assert res.user_message == "Captcha ist abgelaufen oder ungueltig - bitte nochmal probieren"
    exc = await raised(monkeypatch)
    assert exc.status_code == 400 and exc.detail == "Captcha ist abgelaufen oder ungueltig - bitte nochmal probieren"


async def test_rejected_token_admin_sees_provider_codes(monkeypatch):
    provider(lambda r: httpx.Response(200, json={"success": False, "error-codes": ["invalid-input-secret"]}))
    ok, msg = await captcha.verify_captcha_token("turnstile", SECRET, TOKEN)
    assert ok is False
    assert msg == "Captcha-Pruefung fehlgeschlagen Details: Fehlercodes des Anbieters: invalid-input-secret"
    exc = await raised(monkeypatch)
    assert exc.status_code == 400 and exc.detail == "Captcha-Pruefung fehlgeschlagen"


@pytest.mark.parametrize("body", [{"success": "true"}, {"success": 1}, {}, {"success": False, "errorCodes": "x"}])
async def test_success_must_be_boolean_true(body):
    provider(lambda r: httpx.Response(200, json=body))
    res = await check()
    assert res.ok is False and res.code == captcha.CODE_REJECTED


async def test_missing_token_and_config_never_call_provider(monkeypatch):
    calls = provider(lambda r: httpx.Response(200, json={"success": True}))
    res = await check(token=None)
    assert (res.ok, res.code, res.user_message) == (False, captcha.CODE_MISSING_TOKEN, "Captcha-Token fehlt")
    res = await check(secret_key="")
    assert (res.code, res.message) == (captcha.CODE_CONFIG, "Captcha-Secret fehlt in den Einstellungen")
    res = await check(provider="altavista")
    assert (res.code, res.message) == (captcha.CODE_CONFIG, "Unbekannter Captcha-Provider: altavista")
    assert (await check(provider="none")).ok is True
    assert calls == []
    exc = await raised(monkeypatch, token="")
    assert exc.status_code == 400 and exc.detail == "Captcha-Token fehlt"


# ---------------------------------------------------------------------------------------------------------------------
# Logs
# ---------------------------------------------------------------------------------------------------------------------
async def test_failure_logs_are_throttled_per_code(caplog):
    provider(dns_error)
    with caplog.at_level(logging.WARNING, logger="app.services.captcha"):
        for _ in range(3):
            assert (await check()).code == captcha.CODE_UNREACHABLE
        assert len([r for r in caplog.records if r.levelno == logging.ERROR]) == 1
        captcha._failure_log_state[captcha.CODE_UNREACHABLE]["last"] -= captcha._FAILURE_LOG_INTERVAL + 1
        await check()
        provider(lambda r: httpx.Response(500))
        await check()  # anderer Code -> eigene Drossel
    msgs = [r.getMessage() for r in caplog.records]
    assert len(msgs) == 3
    assert "(2 gleiche Meldungen in der letzten Minute unterdrueckt)" in msgs[1]
    assert "HTTP 500" in msgs[2]


# ---------------------------------------------------------------------------------------------------------------------
# Ende-zu-Ende: Login-Route und Admin-Test
# ---------------------------------------------------------------------------------------------------------------------
@pytest.fixture
def login_env(monkeypatch):
    from f10fakes import F10Env

    from app.core import login_rate_limit as lrl
    from app.core import secrets as secret_store
    from app.routers import auth as auth_router
    from app.routers import settings_sso
    from app.routers import sso as sso_router
    from app.services import audit

    async def _detached(*a, **kw):
        return None

    monkeypatch.setattr(audit, "write_audit_detached", _detached)
    monkeypatch.setattr(sso_router, "write_audit_detached", _detached)
    lrl.reset_for_tests()
    secret_store.configure_for_tests()
    env = F10Env(auth_router, sso_router, settings_sso)
    env.add_user("anna", password="Passwort-123")
    env.set_settings(captcha_provider="turnstile", captcha_site_key="site-1", captcha_secret_key=SECRET)
    yield env
    env.close()
    lrl.reset_for_tests()


def test_login_returns_503_with_code_when_provider_unreachable(login_env):
    calls = provider(dns_error)
    c = login_env.client()
    r = c.post("/api/v1/auth/login", data={"username": "anna", "password": "Passwort-123", "captcha_token": TOKEN})
    assert r.status_code == 503, r.text
    assert r.json() == {"detail": {
        "message": "Captcha-Dienst nicht erreichbar: Der Server kann den Captcha-Anbieter nicht erreichen "
                   "(Netzwerk/DNS des Servers pruefen). Bitte den Administrator informieren.",
        "code": "captcha_unreachable"}}
    assert "set-cookie" not in {k.lower() for k in r.headers}  # fail-closed: keine Sitzung
    assert len(calls) == 1

    provider(lambda req: httpx.Response(200, json={"success": False, "error-codes": ["timeout-or-duplicate"]}))
    r = c.post("/api/v1/auth/login", data={"username": "anna", "password": "Passwort-123", "captcha_token": TOKEN})
    assert r.status_code == 400
    assert r.json() == {"detail": "Captcha ist abgelaufen oder ungueltig - bitte nochmal probieren"}

    provider(lambda req: httpx.Response(200, json={"success": True}))
    r = c.post("/api/v1/auth/login", data={"username": "anna", "password": "Passwort-123", "captcha_token": TOKEN})
    assert r.status_code == 200, r.text


def test_admin_captcha_test_shows_detail(monkeypatch):
    """``POST /settings/captcha/test`` (routers/settings.py) bekommt die Admin-Meldung mit Detail."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.core.auth import get_admin_session_user
    from app.core.database import get_db
    from app.routers import settings as settings_router
    from authfakes import FakeSession, make_user

    async def _settings(db):
        return {"provider": "hcaptcha", "site_key": "s", "secret_key": SECRET, "secret_unreadable": False}

    async def _db():
        yield FakeSession()

    async def _admin():
        return make_user(role="admin")

    monkeypatch.setattr(captcha, "get_captcha_settings", _settings)
    app = FastAPI()
    app.include_router(settings_router.router, prefix="/api/v1")
    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_admin_session_user] = _admin
    provider(dns_error)
    r = TestClient(app).post("/api/v1/settings/captcha/test", json={"token": TOKEN})
    assert r.status_code == 200
    data = r.json()
    assert data["success"] is False
    assert data["error"].startswith(captcha.MSG_UNREACHABLE + " Details: api.hcaptcha.com: Namensaufloesung")
    assert SECRET not in r.text

    provider(lambda req: httpx.Response(200, json={"success": True}))
    assert TestClient(app).post("/api/v1/settings/captcha/test", json={"token": TOKEN}).json() == {
        "success": True, "message": "Captcha-Konfiguration funktioniert"}
