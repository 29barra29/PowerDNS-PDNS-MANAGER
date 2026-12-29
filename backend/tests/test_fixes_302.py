"""Nacharbeiten an 3.0.2: unbekannter Server, Zone nirgends angelegt, NOTIFY-Hinweis, Punycode-TLD, Zeilennummer beim
Import, unlesbarer Record loeschen, Basis-URL beim Setup ueber einen SSH-Tunnel, PTR-Text der DynDNS-Antwort."""
from __future__ import annotations

import logging

import pytest
from sqlalchemy import select

from fakes.pdns import FakeResult, fake_pdns, rr, server_config  # noqa: F401 - Fixture
from test_dyndns_update import HOME, TOKEN, Recorder, env as ddns  # noqa: F401 - Fixture
from test_i18n_auth_sso import detached, env as accounts  # noqa: F401 - Fixtures
from test_i18n_settings_tokens import _basic, say
from test_i18n_zones import detail_message, lab  # noqa: F401 - Fixture
from test_pdns5_servers import V49, V50, V51, WWW, Z
from app import main
from app.core.config import Settings, settings
from app.i18n import LANGUAGES, M, use_language
from app.models.models import SystemSetting, User
from app.schemas.dns import ZoneCreate
from app.schemas.dyndns import DynDnsHostResult
from app.services import ptr, zone_import_diff
from app.services.password_reset_mail import is_loopback_url
from app.services.pdns_client import PowerDNSAPIError, pdns_manager

BODY = {"name": WWW, "type": "A", "ttl": 300, "records": [{"content": "192.0.2.1", "disabled": False}]}
UPD = {"name": WWW, "type": "A", "ttl": 300, "old_content": "192.0.2.1", "new_content": "192.0.2.2"}
WRITES = [("POST", "", BODY), ("PUT", "", UPD), ("DELETE", "/delete", {"name": WWW, "type": "A"})]


# ------------------------------------------------------------------------------------------------ Records: Server fehlt
@pytest.mark.parametrize("method, path, body", WRITES, ids=["create", "update", "delete"])
def test_write_to_unknown_server_is_404(lab, method, path, body):  # noqa: F811
    p = lab()
    p.add_zone(rr(WWW, "A", "192.0.2.1"))
    p.check(404, lambda b: b["detail"], M("Server '{server}' nicht gefunden", server="nix"),
            method, f"/records/nix/{Z}{path}", json=body)
    assert not p.ns1.patches and not p.stored


@pytest.mark.parametrize("method, path, body", WRITES, ids=["create", "update", "delete"])
def test_write_to_read_only_server_stays_403(lab, method, path, body):  # noqa: F811
    p = lab()
    p.add_zone(rr(WWW, "A", "192.0.2.1"))
    p.db.server_configs[:] = [server_config("ns1", allow_writes=False), server_config("ns2")]
    r = p.call(method, f"/records/ns1/{Z}{path}", json=body)
    assert r.status_code == 403 and "Speichern: Nein" in r.json()["detail"], r.text


@pytest.mark.parametrize("method, path, body", WRITES, ids=["create", "update", "delete"])
def test_write_to_unloaded_server_is_503(lab, method, path, body):  # noqa: F811
    p = lab()
    p.add_zone(rr(WWW, "A", "192.0.2.1"))
    p.mp.setattr(pdns_manager, "clients", {"ns2": p.ns2})
    p.mp.setattr(pdns_manager, "unloaded", {"ns1": "api key unreadable"})
    r = p.call(method, f"/records/ns1/{Z}{path}", json=body)
    assert r.status_code == 503 and "ns1" in r.json()["detail"], r.text


@pytest.mark.parametrize("server", ["ns1", "nix"])
@pytest.mark.parametrize("method, path, body", WRITES, ids=["create", "update", "delete"])
def test_foreign_zone_does_not_reveal_servers(lab, method, path, body, server):  # noqa: F811
    """Das Zonenrecht wird zuerst geprueft: ohne Recht dieselbe Antwort fuer bekannte und unbekannte Server."""
    p = lab(role="user")
    p.db.perm = None
    p.add_zone(rr(WWW, "A", "192.0.2.1"))
    r = p.call(method, f"/records/{server}/{Z}{path}", json=body)
    assert r.status_code == 403 and "Zone" in r.json()["detail"] and server not in r.json()["detail"], r.text


# ------------------------------------------------------------------------------------------------ Zone anlegen
def create(p, language=None, **kw):
    return p.call("POST", "/zones", language, json={"name": "neu.example", "nameservers": ["ns1.example.com."], **kw})


def fail_create(p, server, *exc):
    async def fail(payload):
        raise PowerDNSAPIError(*exc, server.name)
    p.mp.setattr(server, "create_zone", fail)


def test_create_zone_failed_everywhere(lab):  # noqa: F811
    p = lab()
    for s in p.servers:
        fail_create(p, s, 422, '{"error": "Nameserver is not canonical"}')
    r = create(p)
    assert r.status_code == 422
    assert r.json()["detail"] == {
        "message": "Die Zone 'neu.example.' wurde auf keinem Server angelegt. ns1: Nameserver is not canonical · "
                   "ns2: Nameserver is not canonical",
        "code": "zone_create_failed",
        "results": {"ns1": "error: Nameserver is not canonical", "ns2": "error: Nameserver is not canonical"}}
    assert not any("zone.created" in s for s in p.stored)
    texts = {detail_message(create(p, lang).json()) for lang in LANGUAGES}
    assert len(texts) >= 5 and sum("angelegt" in t for t in texts) == 1


@pytest.mark.parametrize("first, second, status", [
    ((422, "a"), (422, "b"), 422), ((422, "a"), (400, "b"), 502), ((401, "Unauthorized"), (401, "Unauthorized"), 502),
    ((500, "x"), (500, "x"), 502)])
def test_create_zone_failed_status(lab, first, second, status):  # noqa: F811
    p = lab()
    fail_create(p, p.ns1, *first)
    fail_create(p, p.ns2, *second)
    r = create(p)
    assert r.status_code == status and r.json()["detail"]["code"] == "zone_create_failed"


def test_create_existing_zone_is_no_error(lab):  # noqa: F811
    p = lab()
    p.add_zone(name="neu.example.")
    r = create(p)
    assert r.status_code == 200 and r.json()["details"] == {"ns1": "synced", "ns2": "synced"}


def test_create_zone_partly_failed_stays_200(lab):  # noqa: F811
    p = lab()
    fail_create(p, p.ns2, 422, '{"error": "abgelehnt"}')
    r = create(p)
    assert r.status_code == 200 and r.json()["details"] == {"ns1": "created", "ns2": "error: abgelehnt"}
    assert any("zone.created" in s for s in p.stored)


@pytest.mark.parametrize("fails", [False, True])
def test_create_zone_with_read_only_server(lab, fails):  # noqa: F811
    """``skipped (read-only)`` ist uebersetzt, das Praefix bleibt; der Server zaehlt nicht als Fehler."""
    p = lab()
    p.db.server_configs[:] = [server_config("ns1"), server_config("ns2", allow_writes=False)]
    if fails:
        fail_create(p, p.ns1, 422, '{"error": "abgelehnt"}')
    seen = set()
    for language in (None, *LANGUAGES):
        r = create(p, language, servers=["ns1", "ns2"])
        d = r.json()
        assert r.status_code == (422 if fails else 200), r.text
        results = d["detail"]["results"] if fails else d["details"]
        assert results["ns1"] == ("error: abgelehnt" if fails else "created")
        assert results["ns2"].startswith("skipped (") and results["ns2"].endswith(")")
        if language is None:
            assert results["ns2"] == "skipped (read-only)"
        if fails:
            assert "ns2" not in d["detail"]["message"]
        seen.add(results["ns2"])
    assert {"skipped (read-only)", "skipped (nur lesen)", "skipped (csak olvasható)"} <= seen


# ------------------------------------------------------------------------------------------------ Unlesbarer Record
@pytest.mark.parametrize("version", [V49, V50, V51])
def test_unreadable_rrset_can_be_deleted(lab, version):  # noqa: F811
    p = lab(version)
    bad = {"name": "alt.example.com.", "type": "A"}
    p.add_zone(rr(bad["name"], "A", "kein-ip"), rr(WWW, "A", "192.0.2.1"))
    r = p.call("GET", f"/records/ns1/{Z}")
    d = r.json()["detail"]
    assert r.status_code == 422 and d["code"] == "zone_record_unreadable" and "DELETE ohne content" in d["message"]
    if version == V51:  # nennt den Record: damit loescht der Knopf in der Zonenansicht
        assert (d["record"], d["type"]) == (bad["name"], "A") and "in der Zonenansicht" in d["message"]
    else:
        assert "record" not in d and "Zonenansicht" not in d["message"]
    r = p.http.request("DELETE", f"/api/v1/records/ns1/{Z}/delete", json=bad)
    assert r.status_code == 200 and r.json()["details"] == {"ns1": "deleted"}, r.text
    r = p.call("GET", f"/records/ns1/{Z}")
    assert r.status_code == 200 and bad["name"] not in r.text


# ------------------------------------------------------------------------------------------------ NOTIFY
def test_notify_error_names_no_wrong_cause(lab):  # noqa: F811
    p = lab(V51)
    p.add_zone()

    async def refuse(zone_id, **kw):
        raise PowerDNSAPIError(422, '{"error": "Failed to add to the queue - see server log"}', "ns1")

    p.mp.setattr(p.ns1, "notify_zone", refuse)
    hint = M("Den Grund nennt das Log von PowerDNS auf diesem Server.")
    for language in (None, *LANGUAGES):
        r = p.call("POST", f"/zones/ns1/{Z}/notify", language, json={})
        assert r.status_code == 422 and "see server log" in r.json()["detail"]
        assert r.json()["detail"].endswith(hint.render(language) if language else str(hint)), r.text
        assert "primary" not in r.json()["detail"] and "Producer" not in r.json()["detail"]


# ------------------------------------------------------------------------------------------------ Punycode-TLD
@pytest.mark.parametrize("name", ["example.xn--p1ai", "xn--bcher-kva.xn--p1ai", "example.xn--fiqs8s", "Example.XN--P1AI."])
def test_punycode_tld(name):
    assert ZoneCreate(name=name).name == name.lower().rstrip(".") + "."


@pytest.mark.parametrize("name", ["example.xn--", "example.xn--a-", "example.x1", "example.1a", "example.a-b", "example",
                                  "example.xn--" + "a" * 60, "exa mple.xn--p1ai", "example.xn--p1ai/../x"])
def test_invalid_tld_still_refused(name):
    with pytest.raises(ValueError):
        ZoneCreate(name=name)


# ------------------------------------------------------------------------------------------------ Import: Zeilennummer
@pytest.mark.parametrize("content, line", [
    ("www IN A kaputt\n", 1),
    ("$ORIGIN example.com.\n$TTL 300\nwww IN A kaputt\n", 3),
    ("$TTL 300\n\n; Kommentar\nok IN A 192.0.2.1\nwww IN A kaputt\n", 5),
    ("$TTL 300\nl IN LUA A \"return '192.0.2.7'\"\nwww IN A kaputt\n", 3),
    ("$TTL 300\nx IN TXT ( \"a\"\n  \"b\" )\nwww IN A kaputt\n", 4),
    ("$TTL 300\nx IN TXT ( \"a\"\n  \"b\"\nwww IN A 192.0.2.1\n", 2),
])
def test_parse_error_names_the_line_of_the_file(content, line):
    text = zone_import_diff.build_import_diff("example.com", content, None)["parse_error"]
    assert text.startswith(f"Zeile {line}: ") and "<string>" not in text, text


# ------------------------------------------------------------------------------------------------ Basis-URL beim Setup
@pytest.mark.parametrize("url, loopback", [
    ("http://localhost:5380", True), ("http://LOCALHOST", True), ("https://panel.localhost", True),
    ("http://127.0.0.1:5380", True), ("http://127.8.9.1", True), ("http://[::1]:5380", True),
    ("http://[::ffff:127.0.0.1]", True), ("http://0.0.0.0:5380", True), ("http://localhost.", True),
    ("https://dns.example.com", False), ("http://192.0.2.5:5380", False), ("http://10.0.0.5", False),
    ("https://localhost.example.com", False), ("http://[2001:db8::1]", False), ("", False), (None, False),
    ("http://[kaputt", False)])
def test_is_loopback_url(url, loopback):
    assert is_loopback_url(url) is loopback


SETUP = {"username": "root", "email": "root@example.com", "password": "Neues-Passwort-1", "display_name": "Root"}


@pytest.mark.parametrize("with_origin", [True, False])
@pytest.mark.parametrize("url, stored", [
    ("http://localhost:5380", False), ("http://127.0.0.1:5380", False), ("https://dns.example.com", True),
    ("http://192.0.2.5:5380", True)])
def test_setup_stores_no_loopback_base_url(accounts, monkeypatch, caplog, url, stored, with_origin):  # noqa: F811
    monkeypatch.setattr(settings, "ENABLE_REGISTRATION", True)
    with caplog.at_level(logging.WARNING):
        r = accounts.client(base_url=url).post("/api/v1/setup/register", json=SETUP,
                                               headers={"Origin": url} if with_origin else {})
    assert r.status_code == 201, r.text
    rows = accounts.session.execute(select(SystemSetting.value).where(SystemSetting.key == "app_base_url")).all()
    assert [row[0] for row in rows] == ([url] if stored else [])
    assert any("Keine App-Basis-URL gesetzt" in m for m in caplog.messages) is not stored


@pytest.mark.parametrize("base, webauthn, expected", [
    ("http://localhost:5380", "", "App-Basis-URL ist http://localhost:5380"), ("", "", "Keine App-Basis-URL konfiguriert"),
    ("", "https://dns.example.com", None), ("https://dns.example.com", "", None)])
async def test_startup_warning_for_base_url(monkeypatch, caplog, base, webauthn, expected):
    from app.services import system_settings

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return None

    async def get_setting(session, key):
        assert key == "app_base_url"
        return base

    monkeypatch.setattr(main, "async_session", Session)
    monkeypatch.setattr(system_settings, "get_setting", get_setting)
    monkeypatch.setattr(settings, "WEBAUTHN_ORIGIN", webauthn)
    with caplog.at_level(logging.WARNING):
        await main._warn_missing_base_url()
    assert [m for m in caplog.messages if "Basis-URL" in m and expected and expected in m] if expected else not caplog.messages


@pytest.mark.parametrize("stored, webauthn, link", [
    ("https://dns.example.com/", "", "https://dns.example.com/login"),
    ("", "https://panel.example.org,https://x.example.org", "https://panel.example.org/login"),
    ("", "", "http://aufruf.example.com/login")])
async def test_welcome_mail_link(monkeypatch, stored, webauthn, link):
    """Ohne gespeicherte Basis-URL (Setup ueber einen SSH-Tunnel) gilt wie bei Reset-Mails WEBAUTHN_ORIGIN, danach wie
    bisher die Adresse der Registrierung."""
    from app.core import database
    from app.routers import auth
    from app.services import email_service, system_settings

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return None

        async def execute(self, stmt):
            user = User(id=5, username="bob", email="bob@example.com", role="user")
            return FakeResult([user] if stmt.column_descriptions[0]["entity"] is User else [])

    async def value(result):
        return result

    async def get_setting(session, key):
        return stored

    sent = []
    monkeypatch.setattr(database, "async_session", Session)
    monkeypatch.setattr(settings, "WEBAUTHN_ORIGIN", webauthn)
    monkeypatch.setattr(system_settings, "get_setting", get_setting)
    monkeypatch.setattr(email_service, "get_welcome_email_settings",
                        lambda db: value({"enabled": True, "subject": "Hallo", "body": "<a href='{login_url}'>x</a>"}))
    monkeypatch.setattr(email_service, "get_smtp_settings", lambda db: value({"enabled": True, "host": "mail"}))
    monkeypatch.setattr(email_service, "send_email", lambda *a: sent.append(a))
    await auth._send_welcome_email_safe(5, "http://aufruf.example.com")
    ((_, to, _, html, _),) = sent
    assert to == "bob@example.com" and f"'{link}'" in html


def test_default_database_host_matches_compose():
    assert "@dns-manager-db:3306/" in Settings.model_fields["DATABASE_URL"].default


# ------------------------------------------------------------------------------------------------ DynDNS: PTR-Text
@pytest.mark.parametrize("lang", [None, *LANGUAGES])
def test_dyndns_ptr_detail_is_translated(ddns, monkeypatch, lang):  # noqa: F811
    ddns.token.update_ptr = True
    result = {"ip": "203.0.113.5", "ptr": "5.113.0.203.in-addr.arpa.", "zone": None, "action": "error", "op": "set",
              "reason": "error", "detail": ptr.MSG_FORBIDDEN_ZONE}
    monkeypatch.setattr(ptr, "sync_ptrs", Recorder(ret=[result]))
    r = ddns.client.get("/api/v1/dyndns/update", params={"hostname": HOME, "myip": "203.0.113.5"},
                        headers={**_basic(TOKEN), **({"X-UI-Language": lang} if lang else {})})
    (item,) = r.json()["hosts"][0]["ptr"]
    assert item == {**result, "detail": say(str(ptr.MSG_FORBIDDEN_ZONE), lang)}
    # auch als Antwortmodell (der Endpunkt baut seine Antwort heute selbst)
    with use_language(lang):
        body = DynDnsHostResult(hostname=HOME, result="good", ptr=[result]).model_dump(mode="json")
    assert body["ptr"] == [item]
