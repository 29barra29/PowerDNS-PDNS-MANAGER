"""Meldungen von Einstellungen, Vorlagen, API-/ACME-/DynDNS-Tokens und Webhooks in der Sprache der Oberflaeche (3.0.2).

Die echte App laeuft gegen eine SQLite-Session (``f10fakes``). Jede Anfrage wird ohne Header und mit allen sechs
Sprachen gestellt: ohne ``X-UI-Language`` kommt unveraendert der deutsche Quelltext, sonst der Katalogtext.
Audit-Eintraege, gespeicherte Zustellfehler und die dyndns2-Antworten bleiben gleich, egal welche Sprache kommt.
"""
from __future__ import annotations

import asyncio
import base64
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import main
from app.core import auth as core_auth
from app.core.database import get_db
from app.i18n import LANGUAGES, core, localize, use_language
from app.models.models import AcmeToken, DynDnsToken, ServerConfig, Webhook, ZoneTemplate
from app.routers import dyndns as dyndns_router, webhooks as webhooks_router
from app.services import acme as acme_service, captcha, dyndns, email_service, webhook_sender, zone_index
from f10fakes import F10Env, SqliteSession, make_engine
from fakes.pdns import fake_pdns  # noqa: F401 - Fixture (von ddns)
from test_dyndns_update import HOME, OFFICE, TOKEN, TOKEN2, env as ddns  # noqa: F401 - Fixture

A = "/api/v1"
ALL = [None, *LANGUAGES]
all_languages = pytest.mark.parametrize("lang", ALL)


def say(template: str, lang, **params) -> str:
    """Erwarteter Text: ohne Sprache der Quelltext, sonst der Katalogtext (muss es fuer jede Fremdsprache geben)."""
    entry = core.CATALOG[template]
    text = template if lang is None else entry.get(lang, template) if lang == "de" else entry[lang]
    if lang not in (None, "de", "en"):  # Englisch darf gleich lauten ("{meldung} Details: {detail}")
        assert text != template
    return text.format(**params)


class App(F10Env):
    """Echte App statt Einzel-Router; Admin ``root`` und Benutzer ``bob`` sind angelegt."""

    def __init__(self, monkeypatch):
        self.engine = make_engine()
        for model in (ServerConfig, ZoneTemplate, AcmeToken):
            model.__table__.create(self.engine)
        self.session = Session(self.engine, expire_on_commit=False)
        self.db = SqliteSession(self.session)
        self.app = main.app
        self.admin = self.add_user("root", role="admin", preferred_language="de")
        self.bob = self.add_user("bob")
        self.lang = None
        self.http = TestClient(main.app, raise_server_exceptions=False, base_url="https://testserver")

        async def _db():
            try:
                yield self.db
                await self.db.commit()
            except Exception:
                await self.db.rollback()
                raise

        monkeypatch.setitem(main.app.dependency_overrides, get_db, _db)

    def call(self, method, path, *, user="admin", headers=None, **kw):
        h = dict(headers or {})
        if user:
            row = getattr(self, user)
            h["Authorization"] = f"Bearer {core_auth.create_access_token(data={'sub': str(row.id)}, user=row)}"
        if self.lang:
            h["X-UI-Language"] = self.lang
        return self.http.request(method, A + path, headers=h, **kw)


@pytest.fixture
def api(monkeypatch):
    dyndns.reset_state_for_tests()
    zone_index.invalidate()
    webhooks_router._last_test.clear()
    webhooks_router._tests_running.clear()
    e = App(monkeypatch)
    yield e
    webhooks_router._last_test.clear()
    webhooks_router._tests_running.clear()
    dyndns.reset_state_for_tests()
    zone_index.invalidate()
    e.close()


@pytest.fixture(params=ALL, ids=lambda v: v or "ohne")
def tapi(api, request):
    api.lang = request.param
    return api


# =====================================================================================================================
# Einstellungen
# =====================================================================================================================
def test_settings_saved_messages(tapi):
    lang = tapi.lang
    for path, body, text in (
        ("/settings/app-info", {"app_name": "Mein Panel"}, "Einstellungen aktualisiert"),
        ("/settings/smtp", {"host": "mail.example.com", "port": 25, "from_email": "dns@example.com"},
         "SMTP-Einstellungen gespeichert"),
        ("/settings/captcha", {"provider": "none"}, "Captcha-Einstellungen gespeichert"),
        ("/settings/welcome-email", {"enabled": False}, "Welcome-Mail-Einstellungen gespeichert"),
        ("/settings/dyndns", {"allow_private": True}, "DynDNS-Einstellungen gespeichert"),
        ("/settings/ptr", {"auto_default": True}, "PTR-Einstellungen gespeichert"),
        ("/settings/lua", {"policy": "disabled"}, "LUA-Einstellungen gespeichert"),
    ):
        r = tapi.call("PUT", path, json=body)
        assert r.status_code == 200, (path, r.text)
        assert r.json()["message"] == say(text, lang), path


def test_settings_validation_errors(tapi):
    r = tapi.call("PUT", "/settings/app-info", json={"app_name": "Mein Panel", "app_base_url": "ftp://example.com"})
    assert r.status_code == 422
    msg = r.json()["detail"][0]["msg"]
    assert msg.endswith(say("Basis-URL muss http(s)://host[:port] enthalten", tapi.lang))
    r = tapi.call("PUT", "/settings/captcha", json={"provider": "gibtsnicht"})
    assert r.status_code == 422
    expected = say("Unbekannter Provider. Erlaubt: {erlaubt}", tapi.lang, erlaubt=sorted(captcha.PROVIDERS))
    assert r.json()["detail"][0]["msg"].endswith(expected)


def test_secret_reentry_message(tapi):
    from app.core.secret_mask import SecretReentryRequired

    tapi.set_settings(smtp_host="mail.example.com", smtp_port="587", smtp_username="dns", smtp_password="geheim")
    r = tapi.call("PUT", "/settings/smtp", json={"host": "evil.example.org", "from_email": "dns@example.com"})
    assert r.status_code == 400, r.text
    assert say(str(SecretReentryRequired.DEFAULT_MESSAGE), tapi.lang) in r.text


def test_smtp_connection_test(tapi, monkeypatch):
    from app.routers import settings as settings_router

    lang, audits = tapi.lang, []

    async def write_audit(db, action, *a, **kw):
        audits.append((action, kw["error_message"]))

    monkeypatch.setattr(settings_router, "write_audit", write_audit)
    assert tapi.call("POST", "/settings/smtp/test").json() == {
        "success": False, "error": say("Kein SMTP-Server angegeben.", lang)}

    class Smtp:
        def __init__(self, *a, **k):
            pass

        def __getattr__(self, name):
            return lambda *a, **k: None

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(email_service.smtplib, "SMTP", Smtp)
    r = tapi.call("POST", "/settings/smtp/test", json={"host": "mail.example.com", "port": 25, "encryption": "none"})
    assert r.json() == {"success": True, "message": say("Verbindung zu {host}:{port} erfolgreich!", lang,
                                                        host="mail.example.com", port=25)}

    def refuse(*a, **k):
        raise OSError("Connection refused")

    monkeypatch.setattr(email_service.smtplib, "SMTP", refuse)
    r = tapi.call("POST", "/settings/smtp/test", json={"host": "mail.example.com", "port": 25, "encryption": "none"})
    assert r.json()["error"] == say("Verbindung fehlgeschlagen: {fehler}", lang, fehler="Connection refused")
    failed = ("SMTP_TEST", "SMTP-Test fehlgeschlagen")  # Protokoll bleibt deutsch
    assert audits == [failed, ("SMTP_TEST", None), failed]


def test_test_mails(tapi, monkeypatch):
    lang, to = tapi.lang, {"to_email": "ops@example.com"}
    disabled = say("SMTP ist nicht aktiviert. Bitte zuerst in den Einstellungen konfigurieren.", lang)
    assert tapi.call("POST", "/settings/smtp/test-email", json=to).json() == {"success": False, "error": disabled}
    assert tapi.call("POST", "/settings/welcome-email/test", json=to).json() == {"success": False, "error": disabled}
    sent = []
    monkeypatch.setattr(email_service, "send_email", lambda *a, **k: sent.append(a))
    assert tapi.call("POST", "/settings/smtp/test-email", json=to).json() == {
        "success": True, "message": say("Test-E-Mail an {email} gesendet!", lang, email="ops@example.com")}
    assert tapi.call("POST", "/settings/welcome-email/test", json=to).json() == {
        "success": True, "message": say("Test-Welcome-Mail an {email} gesendet", lang, email="ops@example.com")}
    assert len(sent) == 2


def test_test_mail_answer_without_header_follows_the_profile(api, monkeypatch):
    """Ohne Header wie in 3.0.1 (deutsch oder englisch nach der Sprache im Profil), mit Header die Sprache der Seite."""
    monkeypatch.setattr(email_service, "send_email", lambda *a, **k: None)
    path, to = "/settings/smtp/test-email", {"to_email": "ops@example.com"}
    for profile, header, expected in (
        ("de", None, "Test-E-Mail an ops@example.com gesendet!"), ("en", None, "Test email sent to ops@example.com!"),
        ("hu", None, "Test email sent to ops@example.com!"), ("en", "de", "Test-E-Mail an ops@example.com gesendet!"),
        ("en", "hu", say("Test-E-Mail an {email} gesendet!", "hu", email="ops@example.com")),
    ):
        api.admin.preferred_language, api.lang = profile, header
        api.session.commit()
        assert api.call("POST", path, json=to).json()["message"] == expected, (profile, header)


def test_captcha_test_messages(tapi, monkeypatch):
    lang = tapi.lang
    path, body = "/settings/captcha/test", {"token": "t"}
    assert tapi.call("POST", path, json=body).json()["error"] == say("Kein Captcha-Provider konfiguriert", lang)
    tapi.set_settings(captcha_provider="turnstile", captcha_site_key="s")
    assert tapi.call("POST", path, json=body).json()["error"] == say("Kein Secret-Key gespeichert", lang)
    tapi.set_settings(captcha_secret_key="geheim")
    answers = [httpx.Response(200, json={"success": True}), httpx.Response(503, text="x"),
               httpx.Response(200, json={"success": False, "error-codes": ["timeout-or-duplicate"]})]
    transport = httpx.MockTransport(lambda req: answers.pop(0))
    real = httpx.AsyncClient
    monkeypatch.setattr(captcha.httpx, "AsyncClient", lambda *a, **k: real(transport=transport))
    assert tapi.call("POST", path, json=body).json() == {
        "success": True, "message": say("Captcha-Konfiguration funktioniert", lang)}
    error = tapi.call("POST", path, json=body).json()["error"]
    base = say("Captcha-Dienst gestoert: Der Captcha-Anbieter hat mit HTTP {status} geantwortet.", lang, status=503)
    assert error == say("{meldung} Details: {detail}", lang, meldung=base,
                        detail="challenges.cloudflare.com: HTTP 503")
    error = tapi.call("POST", path, json=body).json()["error"]
    assert say("Captcha ist abgelaufen oder ungueltig - bitte nochmal probieren", lang) in error


@all_languages
def test_captcha_user_message_keeps_the_hint(lang):
    check = captcha.CaptchaCheck(False, captcha.MSG_PROVIDER_ERROR.format(status=503), captcha.CODE_PROVIDER_ERROR,
                                 "challenges.cloudflare.com: HTTP 503")
    base = "Captcha-Dienst gestoert: Der Captcha-Anbieter hat mit HTTP {status} geantwortet."
    text = localize(check.user_message, lang)
    assert text.startswith(say(base, lang, status=503) + " ") and "  " not in text
    assert "cloudflare" not in text


def test_server_messages(tapi, monkeypatch):
    lang = tapi.lang
    data = {"name": "ns1", "url": "http://192.0.2.10:8081", "api_key": "geheim"}
    r = tapi.call("POST", "/settings/servers", json=data)
    assert r.status_code == 201, r.text
    assert r.json()["message"] == say("Server '{name}' hinzugefuegt", lang, name="ns1")
    sid = r.json()["id"]
    try:
        r = tapi.call("POST", "/settings/servers", json=data)
        assert r.status_code == 400 and r.json() == {"detail": say("Server '{name}' existiert bereits", lang, name="ns1")}
        r = tapi.call("PUT", f"/settings/servers/{sid}", json={"description": "x"})
        assert r.json()["message"] == say("Server '{name}' aktualisiert", lang, name="ns1")
        r = tapi.call("PUT", "/settings/servers/999", json={"description": "x"})
        assert r.status_code == 404 and r.json() == {"detail": say("Server-Konfiguration nicht gefunden", lang)}
        tapi.session.get(ServerConfig, sid).api_key = ""
        tapi.session.commit()
        r = tapi.call("GET", f"/settings/servers/{sid}/api-key")
        assert say("Für diesen Server ist kein API-Key gespeichert.", lang) in r.text
    finally:
        r = tapi.call("DELETE", f"/settings/servers/{sid}")
    assert r.json()["message"] == say("Server '{name}' geloescht", lang, name="ns1")


CLOSED = ("{url} hat die Verbindung ohne Antwort geschlossen. Meist fehlt dort in der pdns.conf bei webserver-allow-from "
          "die Adresse des Panels (läuft es in Docker, das Docker-Netz, z. B. 172.16.0.0/12).")


def test_server_connection_test(tapi, monkeypatch):
    from app.routers import settings as settings_router

    lang, url = tapi.lang, "http://192.0.2.10:8081"
    state = SimpleNamespace(handler=None)
    transport = httpx.MockTransport(lambda req: state.handler(req))
    real = httpx.AsyncClient
    monkeypatch.setattr(settings_router.httpx, "AsyncClient", lambda *a, **k: real(transport=transport))

    def fail(exc, reason="aus"):
        def handler(req):
            raise exc(reason)
        return handler

    for handler, text, params in (
        (lambda req: httpx.Response(401), "API-Key ungueltig (401 Unauthorized)", {}),
        (lambda req: httpx.Response(403), "Zugriff verweigert (403 Forbidden)", {}),
        (lambda req: httpx.Response(500), "Server-Fehler: HTTP {status}", {"status": 500}),
        (fail(httpx.ConnectError), "Verbindung zu {url} fehlgeschlagen. Ist der Server erreichbar?", {"url": url}),
        (fail(httpx.ReadTimeout), "Zeitueberschreitung bei {url}. Server antwortet nicht.", {"url": url}),
        (fail(httpx.ReadError), CLOSED, {"url": url}),
        (fail(httpx.RemoteProtocolError, "Server disconnected without sending a response."), CLOSED, {"url": url}),
        (fail(RuntimeError), "Unbekannter Fehler: {fehler}", {"fehler": "aus"}),
        (fail(httpx.RemoteProtocolError, "illegal status line"), "Unbekannter Fehler: {fehler}",
         {"fehler": "illegal status line"}),  # dort antwortet etwas, aber kein HTTP
    ):
        state.handler = handler
        r = tapi.call("POST", "/settings/servers/test", json={"url": url, "api_key": "k"})
        assert r.status_code == 200, r.text
        assert r.json() == {"success": False, "error": say(text, lang, **params)}
    state.handler = lambda req: httpx.Response(200, json=[] if req.url.path.endswith("zones") else {"type": "Server"})
    r = tapi.call("POST", "/settings/servers/test", json={"url": url, "api_key": "k"})
    assert r.json()["server_info"]["version"] == say("nicht angegeben", lang)


def test_logo_errors(tapi):
    r = tapi.call("POST", "/settings/app-logo", files={"file": ("a.txt", b"kein bild", "text/plain")})
    assert r.status_code == 400 and r.json() == {"detail": say("Nur PNG, JPG, WEBP oder SVG erlaubt", tapi.lang)}


def test_metrics_token_messages(tapi):
    lang = tapi.lang
    r = tapi.call("PUT", "/settings/metrics", json={"enabled": True})
    assert r.status_code == 409 and r.json() == {"detail": say("Bitte zuerst einen Scrape-Token erzeugen.", lang)}
    r = tapi.call("DELETE", "/settings/metrics/token")
    assert r.status_code == 404 and r.json() == {"detail": say("Es ist kein Scrape-Token gespeichert.", lang)}
    assert tapi.call("POST", "/settings/metrics/token").status_code == 201
    r = tapi.call("DELETE", "/settings/metrics/token")
    assert r.json() == {"message": say("Scrape-Token gelöscht, /metrics deaktiviert.", lang)}


def test_template_messages(tapi):
    lang = tapi.lang
    r = tapi.call("POST", "/templates", json={"name": "Basis"})
    assert r.status_code == 200 and r.json()["message"] == say("Vorlage '{name}' erstellt", lang, name="Basis")
    tid = r.json()["id"]
    r = tapi.call("POST", "/templates", json={"name": "Basis"})
    assert r.status_code == 409 and r.json() == {"detail": say("Vorlage '{name}' existiert bereits", lang, name="Basis")}
    r = tapi.call("PUT", f"/templates/{tid}", json={"description": "x"})
    assert r.json() == {"message": say("Vorlage '{name}' aktualisiert", lang, name="Basis")}
    assert tapi.call("DELETE", f"/templates/{tid}").json() == {"message": say("Vorlage '{name}' gelöscht", lang, name="Basis")}
    r = tapi.call("DELETE", f"/templates/{tid}")
    assert r.status_code == 404 and r.json() == {"detail": say("Vorlage nicht gefunden", lang)}


# =====================================================================================================================
# ACME- und Panel-Tokens
# =====================================================================================================================
def test_acme_tokens_and_hook_errors(tapi, monkeypatch):
    lang = tapi.lang
    r = tapi.call("POST", "/settings/acme/tokens", json={"name": "certbot", "allowed_zones": [" "]})
    assert r.status_code == 400 and r.json() == {"detail": say("Mindestens eine erlaubte Zone angeben", lang)}
    r = tapi.call("POST", "/settings/acme/tokens", json={"name": "certbot", "allowed_zones": ["example.com"]})
    assert r.status_code == 201, r.text
    assert r.json()["warning"] == say("Dieser Token wird kein zweites Mal angezeigt - jetzt sicher abspeichern.", lang)
    plain, tid = r.json()["plaintext_token"], tapi.session.execute(select(AcmeToken.id)).scalar_one()
    body = {"domain": "www.example.org", "validation": "abc"}
    r = tapi.call("POST", "/acme/present", user=None, json=body)
    assert r.status_code == 401 and r.json() == {"detail": say("Bearer-Token fehlt", lang)}
    assert r.headers["www-authenticate"] == "Bearer"
    r = tapi.call("POST", "/acme/present", user=None, json=body, headers={"Authorization": "Bearer acme_falsch"})
    assert r.status_code == 401 and r.json() == {"detail": say("Ungueltiger oder deaktivierter Token", lang)}

    stored = []

    async def detached(*a, **kw):
        stored.append(kw)

    from app.routers import acme as acme_router
    monkeypatch.setattr(acme_router, "write_audit_detached", detached)
    r = tapi.call("POST", "/acme/present", user=None, json=body, headers={"Authorization": f"Bearer {plain}"})
    text = "Domain {domain!r} liegt in keiner erlaubten Zone"
    shown = "www.example.org."
    assert r.status_code == 403 and r.json() == {"detail": say(text, lang, domain=shown)}
    assert stored[0]["error_message"] == text.format(domain=shown)  # Protokoll deutsch
    assert tapi.call("DELETE", f"/settings/acme/tokens/{tid}").json() == {"message": say("Token geloescht", lang)}
    r = tapi.call("DELETE", f"/settings/acme/tokens/{tid}")
    assert r.status_code == 404 and r.json() == {"detail": say("Token nicht gefunden", lang)}


def test_acme_server_errors(tapi, monkeypatch):
    """502 der Hook-Endpunkte: der Text kommt als ``str(exc)`` aus dem Dienst und bleibt uebersetzbar."""
    from app.routers import acme as acme_router
    from app.services.pdns_client import PowerDNSAPIError

    lang, clients, stored = tapi.lang, [], []

    async def writable(db, zone):
        return clients

    async def detached(*a, **kw):
        stored.append(kw["error_message"])

    async def refuse(*a, **k):
        raise PowerDNSAPIError(500, "kaputt", server="ns1")

    monkeypatch.setattr(acme_service, "_writable_clients_for_zone", writable)
    monkeypatch.setattr(acme_router, "write_audit_detached", detached)
    r = tapi.call("POST", "/settings/acme/tokens", json={"name": "certbot", "allowed_zones": ["example.com"]})
    auth = {"Authorization": f"Bearer {r.json()['plaintext_token']}"}
    body = {"domain": "www.example.com", "validation": "abc"}

    r = tapi.call("POST", "/acme/present", user=None, json=body, headers=auth)
    text = "Keine schreibfaehigen PowerDNS-Server fuer Zone {zone}"
    assert r.status_code == 502 and r.json() == {"detail": say(text, lang, zone="example.com.")}
    clients.append(("ns1", SimpleNamespace(get_rrsets=refuse)))
    r = tapi.call("POST", "/acme/present", user=None, json=body, headers=auth)
    failed = "ACME-TXT konnte auf keinem Server gesetzt werden: "
    assert r.status_code == 502
    assert r.json()["detail"].startswith(say(failed + "{ergebnisse}", lang, ergebnisse="ns1: "))
    assert stored[0] == text.format(zone="example.com.") and stored[1].startswith(failed)


def test_panel_token_messages(tapi):
    lang, base = tapi.lang, "/auth/me/panel-tokens"
    r = tapi.call("POST", base, user="bob", json={"name": "  "})
    assert r.status_code in (400, 422) and say("Bezeichnung darf nicht leer sein", lang) in r.text
    r = tapi.call("POST", base, user="bob", json={"name": "ci", "scope_zones": []})
    assert r.status_code == 400 and r.json() == {"detail": say(
        "Mindestens eine Zone angeben – oder scope_zones weglassen bzw. null senden (= alle Zonen)", lang)}
    r = tapi.call("POST", base, user="bob", json={"name": "ci", "scope_zones": ["a b"]})
    assert r.status_code == 400 and r.json() == {"detail": say("Ungültiger Zonenname: {name}", lang, name="a b")}
    r = tapi.call("POST", base, user="bob", json={"name": "ci", "scope_zones": ["example.org"]})
    assert r.status_code == 403, r.text
    assert r.json() == {"detail": say("Keine Berechtigung für Zone „{zone}“ – ein Token darf nur eigene Zonen enthalten",
                                      lang, zone="example.org.")}
    r = tapi.call("POST", base, user="bob", json={"name": "ci", "allow_admin": True})
    assert r.status_code == 403 and r.json() == {"detail": say("Admin-Funktionen kann nur ein Administrator freigeben", lang)}
    r = tapi.call("POST", base, user="bob", json={"name": "ci"})
    assert r.status_code == 201, r.text
    assert r.json()["warning"] == say("Dieser Token wird nur einmal angezeigt – bitte sicher speichern.", lang)
    tid = r.json()["token"]["id"]
    assert tapi.call("PUT", f"{base}/{tid}", user="bob", json={"name": "ci"}).json()["message"] == say("Keine Änderungen", lang)
    assert tapi.call("PUT", f"{base}/{tid}", user="bob", json={"name": "ci2"}).json()["message"] == say("Token gespeichert", lang)
    assert tapi.call("DELETE", f"{base}/{tid}", user="bob").json() == {"message": say("Token widerrufen", lang)}
    r = tapi.call("DELETE", f"{base}/{tid}", user="bob")
    assert r.status_code == 404 and r.json() == {"detail": say("Token nicht gefunden", lang)}
    r = tapi.call("DELETE", f"/auth/users/{tapi.bob.id}/panel-tokens")
    assert r.json() == {"message": say("{n} Token widerrufen", lang, n=0), "revoked": 0}


# =====================================================================================================================
# DynDNS
# =====================================================================================================================
def _basic(token):
    return {"Authorization": "Basic " + base64.b64encode(f"dyndns:{token}".encode()).decode()}


@all_languages
def test_dyndns_json_errors(ddns, lang):  # noqa: F811
    h = {"X-UI-Language": lang} if lang else {}
    path = f"{A}/dyndns/update"

    def get(token=TOKEN, headers=None, **params):
        return ddns.client.get(path, params=params, headers={**h, **(_basic(token) if token else {}), **(headers or {})})

    r = get(token=TOKEN2, hostname=HOME)
    assert (r.status_code, r.json()) == (401, {"result": "badauth",
                                               "detail": say("Ungueltiger oder fehlender DynDNS-Token", lang)})
    r = get(headers={"Sec-Fetch-Site": "cross-site"}, hostname=HOME)
    assert r.json() == {"result": "badauth", "detail": say("Browser-Anfragen von fremden Seiten sind nicht erlaubt", lang)}
    r = get(hostname=HOME, myip="999.1.1.1")
    assert (r.status_code, r.json()) == (400, {"result": "badip",
                                               "detail": say("Ungueltige IP-Adresse: {wert}", lang, wert="999.1.1.1")})
    # der Protokolleintrag dazu bleibt deutsch
    assert ddns.audits("DYNDNS_UPDATE") or ddns.detached.calls
    texts = [c.kwargs.get("error_message") for c in ddns.detached.calls + ddns.audit.calls]
    assert "Ungueltige IP-Adresse: 999.1.1.1" in texts
    r = get(hostname=",".join(f"h{i}.example.com" for i in range(dyndns_router.MAX_HOSTNAMES + 1)), myip="203.0.113.5")
    assert r.json() == {"result": "numhost",
                        "detail": say("Zu viele Hostnamen (maximal {n})", lang, n=dyndns_router.MAX_HOSTNAMES)}
    r = get(hostname=OFFICE, myip="203.0.113.5")
    assert r.status_code == 200
    (host,) = r.json()["hosts"]
    assert host["result"] == "nohost" and host["detail"] == say("Hostname nicht im Token-Scope", lang)
    r = ddns.client.post(path, content=b"{kaputt", headers={**h, **_basic(TOKEN), "Content-Type": "application/json"})
    assert r.status_code == 400 and r.json()["detail"] == say("Ungueltiger JSON-Body", lang)
    ddns.settings["dyndns_enabled"] = False
    r = get(hostname=HOME)
    assert (r.status_code, r.json()) == (403, {"result": "badauth",
                                               "detail": say("DynDNS ist vom Administrator deaktiviert", lang)})
    ddns.settings["dyndns_enabled"] = True
    r = get(token=None, hostname=HOME, password=TOKEN)
    assert r.status_code == 401
    assert r.json()["detail"] == say(str(dyndns_router.MSG_TOKEN_IN_QUERY), lang)


def _protocol_dialog(e, headers):
    """Alle Antwortarten von ``/nic/update`` als (Status, Bytes, Header)."""
    seen = []

    def get(token=TOKEN, extra=None, **params):
        r = e.client.get("/nic/update", params=params, headers={**headers, **(_basic(token) if token else {}), **(extra or {})})
        keep = {k: v for k, v in r.headers.items() if k in ("content-type", "www-authenticate", "cache-control", "content-length",
                                                            "content-language", "vary")}
        seen.append((r.status_code, r.content, keep))
        return r.text

    assert get(hostname=HOME, myip="203.0.113.5") == "good 203.0.113.5"
    assert get(hostname=HOME, myip="203.0.113.5") == "nochg 203.0.113.5"
    assert get(token=None, hostname=HOME) == "badauth"
    assert get(token=TOKEN2, hostname=HOME) == "badauth"
    assert get(extra={"Sec-Fetch-Site": "cross-site"}, hostname=HOME) == "badauth"
    assert get(hostname=OFFICE, myip="203.0.113.5") == "nohost"
    assert get(hostname="kein_host!", myip="203.0.113.5") == "notfqdn"
    assert get(hostname=HOME, myip="999.1.1.1") == "badip"
    assert get(hostname=",".join(["a.example.com"] * (dyndns_router.MAX_HOSTNAMES + 1)), myip="203.0.113.5") == "numhost"
    assert get(hostname=f"{HOME},{OFFICE}", myip="203.0.113.5") == "nochg 203.0.113.5\nnohost"
    e.settings["dyndns_enabled"] = False
    assert get(hostname=HOME) == "badauth"
    e.settings["dyndns_enabled"] = True
    assert get(token=None, hostname=HOME, password=TOKEN) == "badauth"
    return seen


@pytest.mark.parametrize("lang", LANGUAGES)
def test_dyndns_text_protocol_is_byte_identical(ddns, lang):  # noqa: F811
    """dyndns2-Antworten sind Protokoll: mit Sprach-Header kommt Byte fuer Byte dasselbe wie ohne."""
    plain = _protocol_dialog(ddns, {})
    # gleicher Ausgangszustand fuer den zweiten Durchlauf
    dyndns.reset_state_for_tests()
    ddns.tokens.clear()
    ddns.add_token(TOKEN, id=1, hostnames=[HOME])
    for ns in (ddns.pdns.ns1, ddns.pdns.ns2):
        ns.rrset("example.com.", HOME, "A")["records"] = [{"content": "198.51.100.1", "disabled": False}]
    assert _protocol_dialog(ddns, {"X-UI-Language": lang}) == plain


def test_dyndns_token_management(tapi, monkeypatch):
    lang, base = tapi.lang, "/dyndns/tokens"

    async def find_zone(db, h):
        return SimpleNamespace(zone="example.com.") if h.endswith("example.com.") else None

    monkeypatch.setattr(zone_index, "find_zone", find_zone)
    for hostname, status, text, params in (
        ("*.example.com", 400, "Wildcard-Hostnamen sind nicht erlaubt: {hostname}", {"hostname": "*.example.com"}),
        ("a b.example.com", 400, "Ungueltiger Hostname: {hostname}", {"hostname": "a b.example.com"}),
        ("home.example.org", 400,
         "Hostname {hostname} liegt in keiner vom Panel verwalteten Zone (nur Server mit 'Speichern: Ja')",
         {"hostname": "home.example.org."}),
        ("home.example.com", 403, "Keine Berechtigung für diesen Hostnamen: {hostname}", {"hostname": "home.example.com."}),
    ):
        r = tapi.call("POST", base, user="bob", json={"name": "Router", "hostnames": [hostname]})
        assert (r.status_code, r.json()) == (status, {"detail": say(text, lang, **params)})
    r = tapi.call("POST", base, json={"name": "Router", "hostnames": ["home.example.com"]})
    assert r.status_code == 201, r.text
    assert say("Dieser Token wird nur einmal angezeigt – bitte sicher speichern.", lang) in r.text
    tid = tapi.session.execute(select(DynDnsToken.id)).scalar_one()
    r = tapi.call("DELETE", f"{base}/{tid}", user="bob")
    assert r.status_code == 404 and r.json() == {"detail": say("Token nicht gefunden", lang)}
    assert tapi.call("DELETE", f"{base}/{tid}").json() == {"message": say("DynDNS-Token geloescht", lang)}


# =====================================================================================================================
# Webhooks (Zustellung gegen MariaDB: test_i18n_webhooks_db.py)
# =====================================================================================================================
HOOK = "https://hooks.example.com/in"


def test_webhook_messages(tapi, monkeypatch):
    from app.core.config import settings
    from app.services import webhook_service

    lang, base = tapi.lang, "/auth/me/webhooks"
    monkeypatch.setattr(settings, "WEBHOOK_ALLOW_PRIVATE_URLS", False)
    r = tapi.call("POST", base, user="bob", json={"name": "h", "url": "http://127.0.0.1/x"})
    assert r.status_code == 400 and r.json() == {"detail": say(str(webhook_service.PRIVATE_WEBHOOK_ERROR), lang)}
    monkeypatch.setattr(settings, "WEBHOOK_ALLOW_PRIVATE_URLS", True)
    r = tapi.call("POST", base, user="bob", json={"name": "h", "url": HOOK, "events": ["gibts.nicht"]})
    assert r.status_code in (400, 422) and say("Unbekanntes Ereignis: {ereignis}", lang, ereignis="gibts.nicht") in r.text
    r = tapi.call("POST", base, user="bob", json={"name": " ", "url": HOOK})
    assert r.status_code == 422 and say("Name darf nicht leer sein", lang) in r.json()["detail"][0]["msg"]
    r = tapi.call("POST", base, user="bob", json={"name": "h", "url": HOOK})
    assert r.status_code == 201, r.text
    assert r.json()["warning"] == say(str(webhooks_router.CREATED_WARNING), lang)
    hid = tapi.session.execute(select(Webhook.id)).scalar_one()
    r = tapi.call("GET", f"{base}/{hid}/deliveries/999", user="bob")
    assert r.status_code == 404 and r.json() == {"detail": say("Zustellung nicht gefunden", lang)}
    webhooks_router._tests_running.add(tapi.bob.id)
    r = tapi.call("POST", f"{base}/{hid}/test", user="bob")
    assert r.status_code == 429 and r.json() == {"detail": say(str(webhooks_router.TEST_BUSY_USER), lang)}
    assert tapi.call("DELETE", f"{base}/{hid}", user="bob").json() == {
        "message": say("Webhook gelöscht", lang), "deleted_deliveries": 0}
    r = tapi.call("DELETE", f"{base}/{hid}", user="bob")
    assert r.status_code == 404 and r.json() == {"detail": say("Webhook nicht gefunden", lang)}


@pytest.mark.parametrize("url, handler, code, template, params", [
    (HOOK, lambda r: httpx.Response(302), "redirect", "Weiterleitung (HTTP {code}) wird nicht verfolgt", {"code": 302}),
    (HOOK, lambda r: httpx.Response(410), "gone",
     "Empfänger meldet „Gone“ (HTTP 410) – Zustellung endgültig aufgegeben", {}),
    ("ftp://hooks.example.com/x", None, "invalid_url", "Ungültige Ziel-URL (nur http:// oder https:// erlaubt)", {}),
])
def test_sender_result_is_german_text_with_translation(monkeypatch, url, handler, code, template, params):
    from app.core.config import settings

    monkeypatch.setattr(settings, "WEBHOOK_ALLOW_PRIVATE_URLS", True)
    monkeypatch.setattr(webhook_sender, "_client_factory",
                        lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler or (lambda r: httpx.Response(200)))))
    with use_language("hu"):
        result = asyncio.run(webhook_sender.send_delivery(url=url, body=b"{}", headers={}))
    assert result.error_code == code
    assert result.error == template.format(**params)  # das wird gespeichert
    for lang in ALL:
        assert localize(result.error, lang) == say(template, lang, **params)


def test_safe_error_keeps_german_text_limit_and_translation():
    """``webhook_deliveries.last_error``: Text, Klammer mit Typ und 200-Zeichen-Grenze wie in 3.0.1."""
    prefix = core.M("Verbindungsaufbau fehlgeschlagen")
    exc = httpx.ConnectError("[Errno 111] Connection refused by https://hooks.example.com/geheim")
    text = webhook_sender.safe_error(prefix, exc, "https://hooks.example.com/geheim")
    assert text.startswith("Verbindungsaufbau fehlgeschlagen (ConnectError)") and "geheim" not in text
    for lang in ALL:
        assert localize(text, lang).startswith(say("Verbindungsaufbau fehlgeschlagen", lang) + " (ConnectError)")
    long = webhook_sender.safe_error(prefix, httpx.ConnectError("x" * 500))
    head = "Verbindungsaufbau fehlgeschlagen (ConnectError): "
    assert str.__str__(long) == head + "x" * (webhook_sender.MAX_ERROR_TEXT - len(head))
    assert localize(long, "en").startswith("Connection could not be established (ConnectError): xxx")
