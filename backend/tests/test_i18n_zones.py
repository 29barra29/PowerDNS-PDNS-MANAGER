"""``X-UI-Language`` an den Endpunkten fuer Zonen, Records, Bulk, Import, Verlauf, Suche und LUA (3.0.2, WP2).

Jeder Fall laeuft gegen die echte App (``app.main``) mit In-Memory-PowerDNS: ohne Header und mit ``de`` der deutsche
Text, sonst der Text aus dem Katalog; Status und Maschinenwerte bleiben in jeder Sprache gleich. Audit und Webhooks
bekommen immer den deutschen Text.
"""
from __future__ import annotations

import copy
import json
import os
import re
from datetime import datetime
from types import SimpleNamespace

os.environ.setdefault("JWT_SECRET_KEY", "testsecret")
os.environ.setdefault("DATABASE_URL", "mysql+aiomysql://x:y@127.0.0.1:3306/z")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from fakes.pdns import FakePowerDNSClient, FakeResult, make_zone, rr  # noqa: E402
from test_pdns5_servers import BAD_NAPTR, ConfigRow, FILE_LUA, FILE_NO_NS, N as NEW, NS, SOA, V49, V51, Z  # noqa: E402
from test_rollback import HistoryDB, UPDATE_CHANGE, WWW, entry, snap  # noqa: E402
from app import main  # noqa: E402
from app.core.auth import get_admin_session_user, get_current_user, get_db  # noqa: E402
from app.i18n import LANGUAGES, M, core, join  # noqa: E402
from app.models.models import ServerConfig, User  # noqa: E402
from app.routers import history, records, zones  # noqa: E402
from app.services import audit, bulk, dnssec_service, fanout, lua_records, webhook_outbox, zone_index  # noqa: E402
from app.services.pdns_client import CODE_RECORD_UNREADABLE, PowerDNSAPIError, pdns_manager  # noqa: E402

A = "/api/v1"
FOREIGN = [lang for lang in LANGUAGES if lang != "de"]
SIP = "sip.example.com."
LUA_BODY = 'A "return \'192.0.2.7\'"'
# Woerter, an denen ein nicht uebersetzter Rest auffaellt
GERMAN = re.compile(r"\b(nicht|wurden?|Zeilen?|Bitte|bitte|für|sind|ist|der|die|das|Server '|Einstellungen)\b|[ß]")


class DB(HistoryDB):
    """Wie im Rollback-Test, dazu ServerConfig auch als ``select(ServerConfig.name)``."""

    def _handle(self, stmt):
        desc = getattr(stmt, "column_descriptions", None) or []
        if desc and desc[0].get("entity") is ServerConfig:
            return FakeResult(self.server_configs)
        return super()._handle(stmt)

    async def scalar(self, stmt, *a, **k):
        return (await self.execute(stmt)).scalar()

    async def refresh(self, obj):
        return None


class Lab:
    def __init__(self, monkeypatch, *versions, lua_updates=True, role="admin"):
        self.mp = monkeypatch
        self.servers = [FakePowerDNSClient(f"ns{i + 1}", version=v, lua_updates=lua_updates)
                        for i, v in enumerate(versions or (V51, V51))]
        self.ns1, self.ns2 = (self.servers + [None])[:2]
        self.configs = [ConfigRow((s.name,)) for s in self.servers]
        self.db = DB(configs=self.configs)
        self.user = User(id=1, username="alice", role=role, is_active=True, hashed_password="x")
        monkeypatch.setattr(pdns_manager, "clients", {s.name: s for s in self.servers})
        monkeypatch.setattr(pdns_manager, "unloaded", {})
        monkeypatch.setattr(fanout, "REREAD_DELAY", 0)
        monkeypatch.setattr(lua_records, "_status_cache", {})
        zone_index.invalidate()
        self.stored: list[str] = []  # was Audit und Webhook als JSON speichern wuerden

        async def write_audit(db, action, resource_type, resource_name=None, **kw):
            self.stored.append(json.dumps([action, kw.get("error_message"), kw.get("details")], ensure_ascii=False,
                                          default=str))
            return SimpleNamespace(id=900) if kw.get("status", "success") == "success" else None

        async def enqueue(db, event, **kw):
            self.stored.append(json.dumps([event, kw["data"]], ensure_ascii=False, default=str))
            return 1

        for mod in (zones, records, history, bulk, audit):
            monkeypatch.setattr(mod, "write_audit", write_audit)
        monkeypatch.setattr(webhook_outbox, "enqueue_event", enqueue)

        async def session():
            yield self.db

        overrides = {get_db: session, get_current_user: lambda: self.user, get_admin_session_user: lambda: self.user}
        for dep, call in overrides.items():
            monkeypatch.setitem(main.app.dependency_overrides, dep, call)
        self.http = TestClient(main.app, raise_server_exceptions=False, headers={"Authorization": "Bearer x"})

    def add_zone(self, *rrsets, servers=None, name=Z):
        for s in servers or self.servers:
            s.add_zone(make_zone(name, [SOA, NS, *rrsets]))

    def call(self, method, path, language=None, *, headers=None, **kw):
        headers = {**(headers or {}), **({"X-UI-Language": language} if language else {})}
        state = [copy.deepcopy(s.zones) for s in self.servers]  # jede Sprache sieht denselben Stand
        r = self.http.request(method, A + path, headers=headers, **kw)
        for s, z in zip(self.servers, state):
            s.zones = z
        return r

    def check(self, status, pick, expected, method, path, **kw):
        """Ohne Header der erwartete deutsche Text, sonst dessen Fassung aus dem Katalog; gibt alle Texte zurueck."""
        assert isinstance(expected, core.Msg)
        german = str.__str__(expected)
        r = self.call(method, path, **kw)
        assert r.status_code == status, r.text
        assert pick(r.json()) == german
        out = {None: pick(r.json())}
        for language in LANGUAGES:
            r = self.call(method, path, language, **kw)
            assert r.status_code == status and r.headers["content-language"] == language
            text = out[language] = pick(r.json())
            assert text == expected.render(language), language
            english_source = core.CATALOG.get(expected.template, {}).get("source") == "en"
            if language != "de" and not (language == "en" and english_source):
                assert text != german and not GERMAN.search(text), (language, text)
        assert len({out[lang] for lang in ("de", "en", "sr", "hu")}) == 4
        return out


@pytest.fixture
def lab(monkeypatch):
    return lambda *versions, **kw: Lab(monkeypatch, *versions, **kw)


def detail(body):
    return body["detail"]


def detail_message(body):
    return body["detail"]["message"]


def message(body):
    return body["message"]


def validation(body):
    """Text des Validators; ohne Header mit dem Praefix von Pydantic."""
    (e,) = body["detail"]
    return e["msg"].removeprefix("Value error, ")


def rec(name, rtype, content, **kw):
    return {"name": name, "type": rtype, "ttl": 300, "records": [{"content": content, "disabled": False}], **kw}


# ------------------------------------------------------------------------------------------------ Records
def test_record_errors(lab):
    p = lab()
    p.add_zone(rr(WWW, "A", "192.0.2.1"))
    p.check(404, detail, M("Zone '{zone}' existiert auf Server '{server}' nicht", zone="fehlt.example.", server="ns1"),
            "POST", "/records/ns1/fehlt.example.", json=rec("a.fehlt.example.", "A", "192.0.2.1"))
    p.check(404, detail, M("Wert '{content}' nicht im RRset {name} {type} vorhanden", content="192.0.2.9", name=WWW,
                           type="A"),
            "DELETE", f"/records/ns1/{Z}/delete", json={"name": WWW, "type": "A", "content": "192.0.2.9"})
    p.check(404, detail, M("RRset {name} {type} nicht vorhanden", name=WWW, type="AAAA"),
            "DELETE", f"/records/ns1/{Z}/delete", json={"name": WWW, "type": "AAAA", "content": "2001:db8::1"})
    p.check(404, detail, M("Original record content not found in {name}", name=WWW), "PUT", f"/records/ns1/{Z}",
            json={"name": WWW, "type": "A", "old_content": "192.0.2.9", "new_content": "192.0.2.3", "ttl": 300})
    p.check(422, validation, M("Unknown record type: {type}", type="QUATSCH"),
            "POST", f"/records/ns1/{Z}", json=rec(WWW, "QUATSCH", "x"))
    unknown = M("Server '{server}' not found. Available servers: {available}", server="ns9", available=["ns1", "ns2"])
    p.check(404, detail, unknown, "GET", f"/records/ns9/{Z}")


def test_record_success_messages(lab):
    p = lab()
    p.add_zone(rr(WWW, "A", "192.0.2.1", "192.0.2.2"))
    who = {"name": WWW, "type": "A", "zone": Z}
    p.check(200, message, M("Record '{name}' ({type}) created/updated in zone '{zone}'", **who),
            "POST", f"/records/ns1/{Z}", json=rec(WWW, "A", "192.0.2.3"))
    p.check(200, message, M("Record '{name}' ({type}) updated in zone '{zone}'", **who), "PUT", f"/records/ns1/{Z}",
            json={"name": WWW, "type": "A", "old_content": "192.0.2.1", "new_content": "192.0.2.3", "ttl": 300})
    p.check(200, message, M("Record '{name}' ({type}) deleted from zone '{zone}'", **who),
            "DELETE", f"/records/ns1/{Z}/delete", json={"name": WWW, "type": "A"})
    p.check(200, message, M("Value '{content}' removed from record '{name}' ({type}) in zone '{zone}'",
                            content="192.0.2.1", **who),
            "DELETE", f"/records/ns1/{Z}/delete", json={"name": WWW, "type": "A", "content": "192.0.2.1"})


def test_read_only_server(lab):
    p = lab()
    p.add_zone()
    p.configs[0].allow_writes = False
    out = p.check(403, detail, fanout.read_only_error("ns1").detail,
                  "POST", f"/records/ns1/{Z}", json=rec(WWW, "A", "192.0.2.3"))
    # Beschriftungen wie in der Oberflaeche
    assert "“Save: No”" in out["en"] and "Settings → DNS servers" in out["en"]
    assert "„Pisanje: Ne“" in out["sr"] and "„Spremanje: Ne”" in out["hr"] and "„Mentés: Nem”" in out["hu"]


def test_known_pdns_errors_keep_code(lab):
    p = lab(V51, lua_updates=False)
    p.add_zone(rr(SIP, "NAPTR", BAD_NAPTR))
    exc = PowerDNSAPIError(422, json.dumps({"error": "x", "errors": ["update of lua records is not allowed"]}), "ns1")
    out = p.check(409, detail_message, exc.user_message, "POST", f"/records/ns1/{Z}",
                  json=rec("l.example.com.", "LUA", LUA_BODY))
    assert all("enable-lua-record-updates=yes" in text for text in out.values())
    german = p.call("GET", f"/records/ns1/{Z}").json()["detail"]
    for language in FOREIGN:
        r = p.call("GET", f"/records/ns1/{Z}", language)
        d = r.json()["detail"]
        assert r.status_code == 422 and not GERMAN.search(d["message"]) and "ns1" in d["message"]
        assert {k: v for k, v in d.items() if k != "message"} == {
            "code": CODE_RECORD_UNREADABLE, "server": "ns1", "record": SIP, "type": "NAPTR",
            "reason": german["reason"]}
        assert "DELETE" in d["message"] and "content" in d["message"] and SIP in d["message"]
    # was im Panel geht und was nicht
    assert "weder ändern noch ergänzen" in german["message"] and "direkt auf dem Server" in german["message"]


def test_fanout_status_per_server(lab):
    """Praefixe bleiben (die Oberflaeche wertet sie aus), der Grund dahinter ist uebersetzt."""
    p = lab(V49, V51, lua_updates=False)
    p.add_zone()
    pdns_manager.mark_unloaded("ns3", "api key unreadable")
    reasons = {"de": "API-Key nicht lesbar", "en": "API key cannot be read", "hu": "az API-kulcs nem olvasható",
               None: "api key unreadable"}
    seen = {}
    for language in (None, *LANGUAGES):
        r = p.call("POST", f"/records/ns1/{Z}", language, json=rec("l.example.com.", "LUA", LUA_BODY))
        assert r.status_code == 200, r.text
        d = r.json()["details"]
        assert d["ns1"] == "saved" and d["ns2"].startswith("error: ")
        assert "enable-lua-record-updates=yes" in d["ns2"] and "{" not in d["ns2"]
        assert re.fullmatch(r"skipped \(not loaded: [^()]+\)", d["ns3"])
        if language in reasons:
            assert d["ns3"] == f"skipped (not loaded: {reasons[language]})"
        if language in FOREIGN:
            assert not GERMAN.search(d["ns2"]), d["ns2"]
        seen[language] = d["ns2"]
    assert seen[None] == seen["de"].replace("„", "'").replace("“", "'") and len(set(seen.values())) == 7
    # Audit und Webhook speichern in jeder Sprache dasselbe
    assert len(set(p.stored)) == 2 and all("lehnt Änderungen" in s and "api key unreadable" in s for s in p.stored)


def test_unclear_result_after_timeout(lab):
    p = lab()
    p.add_zone()
    p.ns2.timeout_status = 504
    for language in (None, *LANGUAGES):
        p.ns2.timeout_before_patch = True
        r = p.call("POST", f"/records/ns1/{Z}", language, json=rec(WWW, "A", "192.0.2.3"))
        status = r.json()["details"]["ns2"]
        assert r.status_code == 200 and status.startswith("error: "), r.text
        assert language not in FOREIGN or not GERMAN.search(status), status


# ------------------------------------------------------------------------------------------------ LUA
@pytest.mark.parametrize("content,template,params", [
    (" ", "LUA-Inhalt fehlt.", {}),
    ("ifportup(443)", "LUA-Inhalt muss mit dem Ziel-Typ beginnen, z. B. {example}.",
     {"example": "A \"ifportup(443, {'192.0.2.1'})\""}),
    ('A "x(1"', "Klammern im LUA-Code sind nicht ausgeglichen ({pairs}).", {"pairs": "(), {}, []"}),
    ('SOA "x()"', "Ziel-Typ {t} ist für LUA nicht erlaubt. Erlaubt: {allowed}",
     {"t": "SOA", "allowed": ", ".join(lua_records.LUA_TARGET_TYPES)}),
])
def test_lua_content_errors(lab, content, template, params):
    p = lab()
    p.add_zone()
    p.check(422, validation, M(template, **params), "POST", f"/records/ns1/{Z}",
            json=rec("l.example.com.", "LUA", content))


def test_lua_policy_and_status(lab):
    p = lab(role="user")
    p.db.perm = "manage"
    p.db.lua_policy = "admin"
    p.check(200, lambda b: b["reason"], lua_records.MSG_DENIED_ADMIN, "GET", "/lua/policy")
    p.db.lua_policy = "disabled"
    p.check(200, lambda b: b["reason"], lua_records.MSG_DENIED_DISABLED, "GET", "/lua/policy")
    p.db.perm = None
    p.check(403, detail, M("Der LUA-Status der Server ist nur mit Zugriff auf mindestens eine Zone abrufbar"),
            "GET", "/lua/server-status")
    p = lab()

    async def down(*a, **k):
        raise PowerDNSAPIError(401, "Unauthorized", "ns1")

    p.ns1.get_config = down
    p.check(200, lambda b: next(s for s in b["servers"] if s["name"] == "ns1")["error"],
            M("API-Key abgelehnt (HTTP {code})", code=401), "GET", "/lua/server-status")


# ------------------------------------------------------------------------------------------------ Bulk
def preview(p, language=None, **body):
    r = p.call("POST", f"/records/ns1/{Z}/bulk/preview", language, json=body)
    assert r.status_code == 200, r.text
    return r.json()


TEXT = ("$GENERATE 1-3 x A 192.0.2.$\n$ORIGIN\nwww 30 IN A 192.0.2.1\nfoo.example.org. 300 IN A 192.0.2.1\n"
        "bad 300 IN A kein-ip\nwww 300 IN\n@ 300 IN SOA a. b. 1 2 3 4 5\n@ 300 CH A 192.0.2.1\n")


def test_bulk_text_issues(lab):
    p = lab()
    p.add_zone(rr(WWW, "A", "192.0.2.1"))
    body = {"text": {"content": TEXT, "mode": "merge"}}
    german = preview(p, **body)["issues"]
    assert len(german) >= 6 and "Zeile 1: $GENERATE wird nicht unterstützt." in [i["message"] for i in german]
    assert preview(p, "de", **body)["issues"][0]["message"] == german[0]["message"]
    for language in FOREIGN:
        issues = preview(p, language, **body)["issues"]
        assert [(i["code"], i["line"], i["name"], i["type"]) for i in issues] == [
            (i["code"], i["line"], i["name"], i["type"]) for i in german]
        for issue, source in zip(issues, german):
            assert issue["message"] != source["message"] and not GERMAN.search(issue["message"]), issue
            # auch der Grund in ``params`` (die Oberflaeche setzt ihn in ihren eigenen Text ein)
            assert not GERMAN.search(str(issue["params"].get("message", ""))), issue


def test_bulk_preview_hints(lab):
    p = lab()
    p.add_zone(rr(WWW, "A", "192.0.2.1"))
    pdns_manager.mark_unloaded("ns3", "api key empty")
    body = {"ops": {"create": [rec(WWW, "RRSIG", "x")], "delete": [{"name": "x.example.com.", "type": "A"}]}}
    assert preview(p, **body)["skipped_servers"] == {"ns3": "not loaded: api key empty"}
    b = preview(p, "hr", **body)
    assert b["skipped_servers"] == {"ns3": "not loaded: API ključ nedostaje"}
    assert not [i for i in b["issues"] if GERMAN.search(i["message"])], b["issues"]


def test_bulk_errors(lab):
    p = lab()
    p.add_zone(rr(WWW, "A", "192.0.2.1"))
    url = f"/records/ns1/{Z}/bulk"
    p.check(422, detail_message, bulk.MSG_EMPTY, "POST", url, json={})
    p.check(422, detail_message, bulk.MSG_INVALID, "POST", url,
            json={"create": [rec("a.example.org.", "A", "192.0.2.1")]})
    p.check(422, detail_message, bulk.MSG_BLOCKED, "POST", url, json={"create": [rec(WWW, "CNAME", "a.example.org.")]})
    gone = {"delete": [{"name": WWW, "type": "A", "content": "192.0.2.9"}]}
    p.check(404, detail_message, bulk.MSG_MISSING, "POST", url, json=gone)
    issue = lambda b: b["detail"]["issues"][0]["message"]  # noqa: E731
    p.check(404, issue, M("{name} {type}: Wert {content} ist nicht (mehr) vorhanden. Bitte Zone neu laden.", name=WWW,
                          type="A", content="192.0.2.9"), "POST", url, json=gone)
    p.check(409, detail_message, bulk.MSG_CONFLICT, "POST", url,
            json={"create": [rec(WWW, "A", "192.0.2.5")],
                  "expected": [{"name": WWW, "type": "A", "fingerprint": "absent"}]})
    p.check(422, validation, M("{name} {type}: doppelt in 'create'", name=WWW, type="A"), "POST", url,
            json={"create": [rec(WWW, "A", "192.0.2.5"), rec(WWW, "A", "192.0.2.6")]})
    p.check(200, message, bulk.MSG_NO_CHANGES, "POST", url, json={"create": [rec(WWW, "A", "192.0.2.1", ttl=3600)]})
    # Audit immer deutsch
    assert p.stored and all("nicht (mehr) vorhanden" in s or "Konflikt mit aktuellem Stand" in s for s in p.stored)
    p.check(200, message, M("Bulk-Änderung angewendet: {n} RRsets geändert", n=1), "POST", url,
            json={"create": [rec(WWW, "A", "192.0.2.5")]})


def test_bulk_peer_reasons_and_unloaded_primary(lab):
    p = lab()
    p.add_zone(rr(WWW, "A", "192.0.2.1"), servers=[p.ns1])
    p.add_zone(rr("a.example.com.", "A", "192.0.2.1"), rr("b.example.com.", "A", "192.0.2.1"), servers=[p.ns2])
    body = {"create": [rec(f"{n}.example.com.", "CNAME", "x.example.org.") for n in "ab"]}
    one = "{name}: Ein CNAME darf nicht neben anderen Record-Typen stehen."
    german = join("; ", [M(one, name="a.example.com."), M(one, name="b.example.com.")])
    p.check(200, lambda b: b["details"]["fanout"]["ns2"].removeprefix("error: "), german,
            "POST", f"/records/ns1/{Z}/bulk", json=body)
    assert len(set(p.stored)) == 2 and all("darf nicht neben" in s for s in p.stored)

    p.mp.setattr(pdns_manager, "clients", {"ns2": p.ns2})
    pdns_manager.mark_unloaded("ns1", "api key unreadable")
    out = p.check(503, detail, M("Server '{server}' ist nicht geladen ({reason}).", server="ns1",
                                 reason=M("api key unreadable")), "POST", f"/records/ns1/{Z}/bulk", json=body)
    assert out["en"] == "Server “ns1” is not loaded (API key cannot be read)."


def test_peer_reasons_are_cut_between_messages():
    long = [{"severity": "error", "message": M("{name}: Ein CNAME darf nur einen Wert haben.", name=f"n{i}" * 50)}
            for i in range(9)]
    text = bulk._peer_reasons(long + [{"severity": "warning", "message": "x"}])
    assert len(text) <= bulk.PEER_ERROR_MAX + 6 and text.endswith(". (+6)")
    assert "Ein CNAME" not in text.render("en") and text.render("en").endswith(". (+6)")
    assert bulk._peer_reasons([{"severity": "error", "message": "x" * 900}]) == "x" * bulk.PEER_ERROR_MAX


# ------------------------------------------------------------------------------------------------ Zonen und Import
def test_zone_messages(lab):
    p = lab()
    p.add_zone()
    p.check(422, validation, M("'{name}' ist kein gültiger Domainname. Ein Domainname muss mindestens eine TLD haben "
                               "(z. B. example.com, example.org)", name="ohnepunkt"),
            "POST", "/zones", json={"name": "ohnepunkt", "nameservers": ["ns1.example.com."]})
    p.check(200, message, M("Zone '{zone}' creation completed", zone=NEW), "POST", "/zones",
            json={"name": NEW, "nameservers": ["ns1.example.com."]})
    p.check(404, detail, M("Zone '{zone}' existiert auf '{server}' nicht", zone="fehlt.example.", server="ns1"),
            "POST", "/zones/ns1/fehlt.example./notify")
    p.check(200, message, M("Zone '{zone}' deleted successfully from '{server}'", zone=Z, server="ns1"),
            "DELETE", f"/zones/ns1/{Z}")
    p.configs[0].allow_writes = p.configs[1].allow_writes = False
    out = p.check(403, detail, M("Die gewählten Server ({servers}) sind auf „Speichern: Nein“ gesetzt. In "
                                 "Einstellungen → DNS-Server „Auf diesem Server speichern“ aktivieren.",
                                 servers="ns1, ns2"),
                  "POST", "/zones", json={"name": NEW, "nameservers": ["ns1.example.com."], "servers": ["ns1", "ns2"]})
    assert "“Save on this server”" in out["en"] and "„Mentés ezen a szerveren”" in out["hu"]


def test_zone_create_dnssec_error_keeps_prefix(lab):
    p = lab()

    async def fail(*a, **k):
        return M("Zeitüberschreitung")

    p.mp.setattr(dnssec_service, "enable_dnssec_on_new_zone", fail)
    body = {"name": NEW, "nameservers": ["ns1.example.com."], "enable_dnssec": True}
    texts = {lang: p.call("POST", "/zones", lang, json=body).json()["details"]["ns1"] for lang in (None, "en", "hu")}
    assert texts == {None: "created; dnssec-error: Zeitüberschreitung", "en": "created; dnssec-error: Timed out",
                     "hu": "created; dnssec-error: Időtúllépés"}


def test_zone_update_admin_only_fields(lab):
    p = lab(role="user")
    p.add_zone()
    p.db.perm = "manage"
    out = p.check(403, detail, M("kind, masters und account darf nur ein Admin aendern"),
                  "PUT", f"/zones/ns1/{Z}", json={"kind": "Master"})
    # ohne Header unveraendert zu 3.0.1, mit ``de`` echte Umlaute
    assert out[None].endswith("aendern") and out["de"].endswith("ändern")


def do_import(p, content, language=None):
    return p.call("POST", "/zones/import", language, json={"name": "neu.example", "content": content})


def test_import_failed_everywhere(lab):
    p = lab(V51, V51, lua_updates=False)
    german = do_import(p, FILE_LUA).json()["detail"]
    assert german["message"].startswith(f"Die Zone '{NEW}' wurde auf keinem Server importiert. ns1: PowerDNS auf ")
    for language in FOREIGN:
        r = do_import(p, FILE_LUA, language)
        d = r.json()["detail"]
        assert r.status_code == 422 and d["code"] == "zone_import_failed" and set(d["results"]) == {"ns1", "ns2"}
        assert all(v.startswith("error: ") for v in d["results"].values())
        for text in (d["message"], *d["results"].values()):
            assert not GERMAN.search(text) and "enable-lua-record-updates=yes" in text, text
        assert "error: " not in d["message"] and " · ns2: " in d["message"]
    assert all("lehnt Änderungen" in s for s in p.stored)


@pytest.mark.parametrize("delete_fails", [False, True])
def test_import_partly_failed(lab, delete_fails):
    p = lab(V49, V51)
    if delete_fails:
        async def fail(zone_id):
            raise PowerDNSAPIError(500, "kaputt", "ns2")
        p.mp.setattr(p.ns2, "delete_zone", fail)
    content = FILE_NO_NS + "sip IN NAPTR " + BAD_NAPTR + "\n"
    seen = set()
    for language in FOREIGN:
        r = do_import(p, content, language)
        d = r.json()["details"]
        assert r.status_code == 200 and d["ns1"].startswith("imported") and d["ns2"].startswith("error: "), r.text
        assert "sip.neu.example." in d["ns2"] and not GERMAN.search(d["ns2"]) and not GERMAN.search(message(r.json()))
        seen.add(d["ns2"])
    assert len(seen) == 5


def test_import_refused(lab):
    p = lab()
    p.db.lua_policy = "disabled"
    reason = M("Die Zonendatei enthält LUA-Records, LUA-Records sind in diesem Panel deaktiviert.")
    p.check(403, detail, M("{reason} Betroffene Zeilen: {lines}.", reason=reason, lines="3"),
            "POST", "/zones/import", json={"name": "neu.example", "content": FILE_LUA})
    p.check(400, detail, M("Die Zonendatei enthält ein ungültiges Zeichen (einzelnes UTF-16-Surrogat) in Zeile {line}.",
                           line=2), "POST", "/zones/import",
            content=b'{"name": "neu.example", "content": "a\\nb \\ud800"}',
            headers={"Content-Type": "application/json"})
    assert p.stored and all(reason in s for s in p.stored)


def test_import_preview_lua_issues(lab):
    p = lab()
    content = FILE_NO_NS + "l IN LUA A \"x(1\"\n"
    p.check(200, lambda b: b["lua_issues"][0]["message"], lua_records.MSG_UNBALANCED,
            "POST", "/zones/import/preview", json={"name": "neu.example", "content": content})


# ------------------------------------------------------------------------------------------------ Verlauf und Protokoll
def test_history_messages(lab):
    p = lab()
    p.add_zone(rr(WWW, "A", "192.0.2.2"))
    newer = entry([UPDATE_CHANGE], id=11)
    newer.details["changes"] = [{**UPDATE_CHANGE, "after": snap("192.0.2.7")}]
    done = entry([{**UPDATE_CHANGE, "before": snap("192.0.2.2"), "after": snap("192.0.2.2")}], id=12)
    for log in (entry([], version=1), newer, done, entry([UPDATE_CHANGE], id=13)):
        p.db.objects[(type(log), log.id)] = log
    url = f"/zones/ns1/{Z}/history"
    legacy = history.BLOCK_MESSAGES["legacy_format"]
    p.check(200, lambda b: b["blocked_message"], legacy, "GET", f"{url}/10/rollback-preview")
    p.check(422, detail_message, legacy, "POST", f"{url}/10/rollback", json={})
    p.check(409, detail_message, history.ROLLBACK_CONFLICT_MESSAGE, "POST", f"{url}/11/rollback", json={})
    p.check(200, message, M("Änderung #{id} zurückgesetzt", id=13), "POST", f"{url}/13/rollback", json={})
    p.check(404, detail, M("Audit-Eintrag nicht gefunden"), "GET", f"{url}/99")
    p.check(400, detail, M("Ungültiger Zeitraum: 'date_from' liegt nach 'date_to'"),
            "GET", f"{url}?date_from=2026-10-02T00:00:00&date_to=2026-10-01T00:00:00")
    p.check(422, validation, M("retention_days muss 0 (unbegrenzt) oder zwischen {min} und {max} liegen", min=7,
                               max=3650),
            "PUT", "/audit-log/settings", json={"retention_days": 3})


def test_history_entry_stays_as_stored(lab):
    """Gespeicherte Statuswerte bleiben (die Oberflaeche uebersetzt sie); der Ersatztext fuer Nicht-Admins nicht."""
    p = lab(role="user")
    p.db.perm = "read"
    log = entry([UPDATE_CHANGE], status="error")
    log.timestamp, log.error_message = datetime(2026, 10, 1), '{"error": "intern"}'
    log.details["fanout"] = {"ns1": "saved", "ns2": "error: unklar – bitte Zone neu laden", "ns3": "error: intern"}
    p.db.objects[(type(log), log.id)] = log
    out = p.check(200, lambda b: b["error_message"], M("PowerDNS-Fehler"), "GET", f"/zones/ns1/{Z}/history/10")
    assert out["hu"] == "PowerDNS-hiba"
    for language in (None, *LANGUAGES):
        assert p.call("GET", f"/zones/ns1/{Z}/history/10", language).json()["details"]["fanout"] == {
            "ns1": "saved", "ns2": "error: unklar – bitte Zone neu laden", "ns3": "error: PowerDNS-Fehler"}


def test_search_error_per_server(lab):
    p = lab()

    async def down(*a, **k):
        raise PowerDNSAPIError(502, "http://intern.example.org", "ns1")

    p.ns1.search = down
    p.check(200, lambda b: b["servers"]["ns1"]["error"], M("Suche auf diesem Server fehlgeschlagen"),
            "GET", "/search?q=www")


# ------------------------------------------------------------------------------------------------ Katalog
@pytest.mark.parametrize("token", [
    "enable-lua-record-updates=yes", "enable-lua-record-updates=no", "pdns.conf", "force=true", "_acme-challenge", ";@disabled", "$ORIGIN", "$TTL", "[[…]]", "--[[ … ]]",
    "'sync_scope'", "'date_from'", "'date_to'", "'delete'", "'create'", "'ops'", "'text'", "retention_days", "DELETE",
])
def test_technical_names_survive_translation(token):
    """Die Oberflaeche erkennt ``enable-lua-record-updates`` im Text (lib/apiErrorText.js), der Rest ist abzutippen."""
    found = {source: entry for source, entry in core.CATALOG.items() if token in source}
    assert found
    for source, entry in found.items():
        missing = [lang for lang in LANGUAGES if lang in entry and token not in entry[lang]]
        assert not missing, (source, missing)
