"""Adresse der PowerDNS-Server nur fuer Admins (3.0.2): Antworten, Audit, Webhooks, Log.

Echter ``PowerDNSClient`` gegen einen Transport, der wie ein abgeschalteter Server antwortet, mit echter Anmeldung
(Sitzung bzw. Panel-Token) ueber ``app.main``.
"""
from __future__ import annotations

import json
import logging
import sys
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from authfakes import FakeSession, make_token, make_user, PLAIN
from fakes.pdns import FakePowerDNSClient, make_zone, rr
from app import main
from app.core.auth import create_access_token, get_db
from app.core.request_context import caller_is_admin, effective_admin_ctx, reset_request_context
from app.i18n import LANGUAGES, core
from app.models.models import ServerConfig
from app.services import fanout, lua_records, pdns_client, webhook_outbox, zone_index
from app.services.pdns_client import (
    CODE_UNREACHABLE,
    PowerDNSAPIError,
    PowerDNSClient,
    audit_error_text,
    pdns_error_text,
    pdns_http_error,
    pdns_manager,
)

Z = "example.com."
HOST = "pdns-intern.example"
URL = f"http://{HOST}:8081"
WWW = "www.example.com."
A_RR = {"name": WWW, "type": "A", "ttl": 300, "records": [{"content": "192.0.2.1", "disabled": False}]}
UPD = {"name": WWW, "type": "A", "ttl": 300, "old_content": "192.0.2.1", "new_content": "192.0.2.2"}
CONNECT_TEXT = "Cannot connect to PowerDNS server 'ns1'"

# (Methode, Pfad, JSON); alle Endpunkte mit Zugriff auf PowerDNS, die ein Nutzer mit Schreibrecht erreicht
USER_CALLS = [
    ("GET", "/servers/ns1", None),
    ("GET", "/servers", None),
    ("GET", "/zones/ns1", None),
    ("GET", f"/zones/ns1/{Z}/detail", None),
    ("GET", f"/zones/ns1/{Z}/export", None),
    ("POST", f"/zones/ns1/{Z}/notify", {}),
    ("GET", f"/zones/ns1/{Z}/soa-check", None),
    ("GET", f"/zones/ns1/{Z}/propagation", None),
    ("GET", f"/zones/ns1/{Z}/history", None),
    ("GET", f"/records/ns1/{Z}", None),
    ("POST", f"/records/ns1/{Z}", A_RR),
    ("PUT", f"/records/ns1/{Z}", UPD),
    ("DELETE", f"/records/ns1/{Z}/delete", {"name": WWW, "type": "A"}),
    ("DELETE", f"/records/ns1/{Z}/delete", {"name": WWW, "type": "A", "content": "192.0.2.1"}),
    ("POST", f"/records/ns1/{Z}/bulk", {"create": [A_RR]}),
    ("POST", f"/records/ns1/{Z}/bulk/preview", {"ops": {"create": [A_RR]}}),
    ("GET", "/search/ns1?q=www", None),
    ("GET", "/search?q=www", None),
    ("GET", f"/dnssec/ns1/{Z}/status", None),
    ("GET", f"/dnssec/ns1/{Z}/ds", None),
    ("GET", f"/dnssec/ns1/{Z}/keys", None),
    ("POST", f"/dnssec/ns1/{Z}/enable", {}),
    ("POST", f"/dnssec/ns1/{Z}/disable", {}),
    ("PUT", f"/dnssec/ns1/{Z}/nsec3", {"nsec_mode": "nsec"}),
]


class Row(tuple):
    """ServerConfig-Zeile, auch als ``(name,)`` lesbar."""

    is_active = allow_writes = True
    url, api_key, id, display_name = URL, "k", 1, None

    @property
    def name(self):
        return self[0]


class World:
    def __init__(self, monkeypatch):
        self.mp, self.exc, self.stored = monkeypatch, httpx.ConnectError("weg"), []
        real = httpx.AsyncClient

        def handler(request):
            assert request.url.host == HOST
            if isinstance(self.exc, Exception):
                raise self.exc
            return httpx.Response(self.exc, json={"error": "Unauthorized"})  # der Server lebt, lehnt aber ab

        monkeypatch.setattr(pdns_client.httpx, "AsyncClient",
                            lambda *a, **kw: real(*a, **{**kw, "transport": httpx.MockTransport(handler)}))
        self.clients({"ns1": PowerDNSClient("ns1", URL, "k")})
        monkeypatch.setattr(pdns_manager, "unloaded", {})
        monkeypatch.setattr(fanout, "REREAD_DELAY", 0)
        monkeypatch.setattr(lua_records, "_status_cache", {})

        async def write_audit(db, action, resource_type, resource_name=None, **kw):
            self.stored.append(("audit", action, str(kw.get("error_message")), json.dumps(kw.get("details"), default=str)))
            return SimpleNamespace(id=1) if kw.get("status", "success") == "success" else None

        async def enqueue(db, event, **kw):
            self.stored.append(("webhook", event, "", json.dumps(kw["data"], default=str)))
            return 1

        for name, mod in list(sys.modules.items()):
            if name.startswith("app.") and hasattr(mod, "write_audit"):
                monkeypatch.setattr(mod, "write_audit", write_audit)
        monkeypatch.setattr(webhook_outbox, "enqueue_event", enqueue)

    def clients(self, clients):
        self.mp.setattr(pdns_manager, "clients", clients)
        zone_index.invalidate()


    def http(self, role, *, token=None):
        user = make_user(role=role)
        session = FakeSession(token_row=token, user_row=user, zone_access=[(Z, "manage")],
                              extra={ServerConfig: [Row((n,)) for n in pdns_manager.clients]})

        async def db():
            yield session

        self.mp.setitem(main.app.dependency_overrides, get_db, db)
        http = TestClient(main.app, raise_server_exceptions=False)
        bearer = PLAIN if token else create_access_token(data={"sub": str(user.id)}, user=user)
        http.headers["Authorization"] = f"Bearer {bearer}"
        return http


@pytest.fixture
def world(monkeypatch):
    return World(monkeypatch)


def call(http, method, path, body, **kw):
    return http.request(method, "/api/v1" + path, **({} if body is None else {"json": body}), **kw)


def detail_of(r):
    d = r.json()["detail"]
    return d if isinstance(d, dict) else {"message": d, "code": r.json().get("code")}


# ---------------------------------------------------------------------------------------------- Antworten
@pytest.mark.parametrize("exc", [httpx.ConnectError("All connection attempts failed"), httpx.ReadTimeout("t"),
                                 httpx.ReadError(f"reset by {HOST}")], ids=["connect", "timeout", "transport"])
@pytest.mark.parametrize("method, path, body", USER_CALLS, ids=[f"{m} {p}" for m, p, _ in USER_CALLS])
def test_no_url_in_answers_to_users(world, method, path, body, exc):
    world.exc = exc
    http = world.http("user")
    for headers in ({}, {"X-UI-Language": "hu"}):
        r = call(http, method, path, body, headers=headers)
        assert r.status_code in (200, 502, 503, 504), (r.status_code, r.text)  # nicht schon vorher abgelehnt
        assert HOST not in r.text and "8081" not in r.text, r.text


@pytest.mark.parametrize("exc, status", [(httpx.ConnectError("x"), 503), (httpx.ReadTimeout("x"), 504),
                                         (httpx.ReadError("x"), 502)])
@pytest.mark.parametrize("method, path, body", [c for c in USER_CALLS if c[1] in (
    "/servers/ns1", "/zones/ns1", f"/zones/ns1/{Z}/detail", f"/zones/ns1/{Z}/export", f"/zones/ns1/{Z}/notify",
    f"/records/ns1/{Z}", f"/records/ns1/{Z}/bulk", f"/records/ns1/{Z}/bulk/preview", f"/dnssec/ns1/{Z}/ds",
    f"/dnssec/ns1/{Z}/keys")], ids=lambda v: v if isinstance(v, str) else "")
def test_code_pdns_unreachable(world, method, path, body, exc, status):
    world.exc = exc
    r = call(world.http("user"), method, path, body)
    assert r.status_code == status, r.text
    assert detail_of(r)["code"] == CODE_UNREACHABLE and "ns1" in detail_of(r)["message"]


@pytest.mark.parametrize("path", ["/servers/ns1", f"/zones/ns1/{Z}/detail", f"/records/ns1/{Z}", "/zones/ns1"])
def test_admins_see_the_url(world, path):
    r = call(world.http("admin"), "GET", path, None)
    assert r.status_code == 503
    assert detail_of(r) == {"message": f"{CONNECT_TEXT} at {URL}", "code": CODE_UNREACHABLE, "server": "ns1"}
    # dieselbe Anfrage danach von einem Nutzer: der Kontext gilt nur fuer die eine Anfrage
    assert HOST not in call(world.http("user"), "GET", path, None).text


@pytest.mark.parametrize("allow_admin, shown", [(False, False), (True, True)])
def test_admin_url_through_panel_token_only_with_admin_rights(world, allow_admin, shown):
    token = make_token(scope_zones=None, allow_admin=allow_admin)
    r = call(world.http("admin", token=token), "GET", f"/records/ns1/{Z}", None)
    assert r.status_code == 503 and (HOST in r.text) is shown, r.text


@pytest.mark.parametrize("method,path,body", USER_CALLS)
def test_rejected_api_key_does_not_end_the_session(world, method, path, body):
    """401 heisst "nicht am Panel angemeldet"; einen falschen API-Key darf die Antwort nicht so melden."""
    for world.exc in (401, 403):
        r = call(world.http("user"), method, path, body)
        assert r.status_code in (200, 502, 503), r.text


def test_rejected_api_key_is_named(world):
    for path in (f"/records/ns1/{Z}", f"/dnssec/ns1/{Z}/status", f"/zones/ns1/{Z}/soa-check"):
        for world.exc, text in ((401, "hat den API-Key abgelehnt (HTTP 401)"), (403, "wurde verweigert (HTTP 403)")):
            r = call(world.http("user"), "GET", path, None)
            assert r.status_code == 502 and text in r.text and HOST not in r.text, r.text


def test_message_is_translated(world):
    http = world.http("user")
    entry = core.CATALOG["Cannot connect to PowerDNS server '{server}'"]
    for language in LANGUAGES:
        r = call(http, "GET", f"/records/ns1/{Z}", None, headers={"X-UI-Language": language})
        assert detail_of(r)["message"] == entry[language].format(server="ns1"), language


# ---------------------------------------------------------------------------------------------- Audit, Webhook, Log
@pytest.mark.parametrize("role", ["user", "admin"])
@pytest.mark.parametrize("method, path, body", [
    c for c in USER_CALLS if c[0] != "GET" and "preview" not in c[1] and not c[1].startswith("/dnssec")],
    ids=lambda v: v if isinstance(v, str) else "")
def test_audit_keeps_the_url(world, role, method, path, body):
    call(world.http(role), method, path, body)
    texts = [s[2] for s in world.stored if s[0] == "audit"]
    assert texts and all(f"{CONNECT_TEXT} at {URL}" in t for t in texts), world.stored


def test_log_keeps_the_url(world, caplog):
    with caplog.at_level(logging.ERROR):
        call(world.http("user"), "GET", f"/records/ns1/{Z}", None)
    assert any(URL in m for m in caplog.messages)


@pytest.mark.parametrize("role", ["user", "admin"])
def test_peer_error_in_a_successful_write(world, role):
    """Primary geschrieben, zweiter Server weg: Antwort je nach Aufrufer, Audit-Details und Webhook ohne Adresse."""
    ns1 = FakePowerDNSClient("ns1", [make_zone(Z, [rr(WWW, "A", "192.0.2.9")])])
    world.clients({"ns1": ns1, "ns2": PowerDNSClient("ns2", URL, "k")})
    r = call(world.http(role), "POST", f"/records/ns1/{Z}", A_RR)
    assert r.status_code == 200, r.text
    text = "error: Cannot connect to PowerDNS server 'ns2'"
    assert r.json()["details"] == {"ns1": "saved", "ns2": text + (f" at {URL}" if role == "admin" else "")}
    saved = [s for s in world.stored if s[1] in ("CREATE", "record.created")]
    assert len(saved) == 2 and all(text in s[3] and HOST not in s[3] for s in saved), saved


# ---------------------------------------------------------------------------------------------- Bausteine
def error():
    return PowerDNSAPIError(503, core.M("Cannot connect to PowerDNS server '{server}'", server="ns1"), "ns1",
                            transport_error=False, code=CODE_UNREACHABLE,
                            internal=core.M("Cannot connect to PowerDNS server '{server}' at {url}", server="ns1", url=URL))


def test_texts_of_the_error():
    e = error()
    assert URL not in e.user_message and URL not in e.detail and URL not in str(e) and URL not in pdns_error_text(e)
    assert URL in e.audit_message and URL in pdns_error_text(e, audit=True)
    assert e.caller_message == e.user_message
    http = pdns_http_error(e)
    assert URL not in http.detail["message"] and URL in audit_error_text(http)
    effective_admin_ctx.set(True)
    try:
        assert URL in e.caller_message and URL in pdns_error_text(e, caller=True)
        assert URL in pdns_http_error(e).detail["message"] and URL not in fanout.error_status(e)
    finally:
        reset_request_context()
    assert caller_is_admin() is False
