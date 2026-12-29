"""Panel gegen PowerDNS 4.9, 5.0 und 5.1 (3.0.2): Client, Fan-out, Records-, Zonen- und Verlauf-Endpunkte.

Die Server sind ``fakes.pdns.FakePowerDNSClient`` mit ``version=…``; deren Regeln sind an echten Servern aufgezeichnet
(``test_pdns5_fake.py``).
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from authfakes import FakeSession, build_app, make_user
from fakes.pdns import FakeDB, FakePowerDNSClient, make_zone, rr, server_config
from app.core.auth import create_access_token
from app.models.models import ServerConfig
from app.routers import lua as lua_router, records, zones
from app.services import fanout, lua_records, webhook_outbox, zone_index
from app.services.pdns_client import (
    NameEscapeError,
    PowerDNSAPIError,
    PowerDNSClient,
    pdns_error_text,
    pdns_http_error,
    pdns_manager,
)

Z = "example.com."
WWW = "www.example.com."
T = "t.example.com."
V49, V50, V51 = "4.9.21", "5.0.11", "5.1.8"
SOA = rr(Z, "SOA", "ns1.example.com. hostmaster.example.com. 2026010101 10800 3600 604800 3600", ttl=3600)
NS = rr(Z, "NS", "ns1.example.com.", ttl=3600)
BAD_NAPTR = '100 10 "u" "E2U+sip" "!^(.*)$!sip:\\1@example.com!" .'


def recs(*values):
    """``("v", True)`` = deaktiviert."""
    return [{"content": v[0], "disabled": v[1]} if isinstance(v, tuple) else {"content": v, "disabled": False}
            for v in values]


def mixed_rr(name, rtype, *values, ttl=300):
    return {**rr(name, rtype, *[r["content"] for r in recs(*values)], ttl=ttl), "records": recs(*values)}


class ConfigRow(tuple):
    """ServerConfig-Zeile, die auch als ``(name,)`` lesbar ist (``select(ServerConfig.name)`` im Import)."""

    is_active = allow_writes = True
    url, api_key = "http://x", "k"

    @property
    def name(self):
        return self[0]


class Panel:
    """Test-App mit zwei Servern (``ns1``, ``ns2``) und Admin-Anmeldung; Audit/Ereignisse gehen ins Leere."""

    def __init__(self, monkeypatch, versions, *, lua_updates=True):
        self.servers = [FakePowerDNSClient(f"ns{i + 1}", version=v, lua_updates=lua_updates)
                        for i, v in enumerate(versions)]
        self.ns1, self.ns2 = (self.servers + [None])[:2]
        monkeypatch.setattr(pdns_manager, "clients", {s.name: s for s in self.servers})
        monkeypatch.setattr(fanout, "REREAD_DELAY", 0)
        monkeypatch.setattr(lua_records, "_status_cache", {})
        zone_index.invalidate()

        async def enqueue(db, event, **kw):
            return 1

        async def write_audit(db, action, resource_type, resource_name=None, **kw):
            self.audits.append((action, kw.get("status", "success"), kw.get("error_message")))
            return SimpleNamespace(id=1)

        self.audits = []
        monkeypatch.setattr(webhook_outbox, "enqueue_event", enqueue)
        monkeypatch.setattr(zones, "write_audit", write_audit)
        monkeypatch.setattr(records, "write_audit", write_audit)
        user = make_user()
        configs = [ConfigRow((s.name,)) for s in self.servers]
        app = build_app(FakeSession(user_row=user, extra={ServerConfig: configs}), records, zones, lua_router)
        self.http = TestClient(app, raise_server_exceptions=True)
        self.http.headers["Authorization"] = f"Bearer {create_access_token(data={'sub': str(user.id)}, user=user)}"

    def add_zone(self, *rrsets, name=Z):
        for s in self.servers:
            s.add_zone(make_zone(name, [SOA, NS, *rrsets]))

    def url(self, path="", zone=Z):
        return f"/api/v1/records/ns1/{zone}{path}"

    def stored(self, name, rtype, server=None):
        r = (server or self.ns1).rrset(Z, name, rtype)
        return [(x["content"], x["disabled"]) for x in (r or {}).get("records", [])]


@pytest.fixture
def panel(monkeypatch):
    return lambda *versions, **kw: Panel(monkeypatch, versions, **kw)


def rec_body(name, rtype, content, ttl=300, **kw):
    return {"name": name, "type": rtype, "ttl": ttl, "records": [{"content": content, "disabled": False}], **kw}


def update(p, name, rtype, old, new, **kw):
    return p.http.put(p.url(), json={"name": name, "type": rtype, "old_content": old, "new_content": new, "ttl": 300,
                                     **kw})


def delete(p, name, rtype, content=None):
    return p.http.request("DELETE", p.url("/delete"), json={"name": name, "type": rtype, "content": content})


# --------------------------------------------------------------------------- P1: deaktivierte Werte
@pytest.mark.parametrize("version", [V49, V50, V51])
def test_disabled_value_survives_create_edit_and_delete(panel, version):
    p = panel(version)
    p.add_zone(mixed_rr(WWW, "A", "192.0.2.1", ("192.0.2.66", True)))
    r = p.http.post(p.url(), json=rec_body(WWW, "A", "192.0.2.2"))
    assert r.status_code == 200, r.text
    assert ("192.0.2.66", True) in p.stored(WWW, "A") and len(p.stored(WWW, "A")) == 3
    r = update(p, WWW, "A", "192.0.2.2", "192.0.2.3")
    assert r.status_code == 200, r.text
    r = delete(p, WWW, "A", "192.0.2.1")
    assert r.status_code == 200, r.text
    assert sorted(p.stored(WWW, "A")) == [("192.0.2.3", False), ("192.0.2.66", True)]


async def test_filtered_read_only_from_50(panel):
    for version, filtered in ((V49, False), (V50, True), (V51, True)):
        p = panel(version)
        p.add_zone(mixed_rr(WWW, "A", "192.0.2.1", ("192.0.2.66", True)))
        (rrset,) = await p.ns1.get_rrsets(Z, WWW, "A")
        assert [r["disabled"] for r in rrset["records"]] == [False, True]
        read = [c for c in p.ns1.calls if c[0] == "GET" and c[1].startswith("/zones/")]
        assert bool(read[-1][3].get("rrset_name")) is filtered


async def test_unknown_version_reads_whole_zone(panel):
    p = panel(V49)
    p.ns1.server_info.pop("version")
    p.add_zone(mixed_rr(WWW, "A", ("192.0.2.66", True)))
    assert await p.ns1.get_version() is None
    assert (await p.ns1.get_rrsets(Z, WWW, "A"))[0]["records"] == recs(("192.0.2.66", True))


@pytest.mark.parametrize("version", [V49, V50, V51])
def test_create_switches_disabled_value_on(panel, version):
    """Derselbe Wert ist deaktiviert vorhanden: "gespeichert" ohne Wirkung waere falsch (3.0.1 auf 4.9: aktiv)."""
    p = panel(version)
    p.add_zone(mixed_rr(WWW, "A", ("192.0.2.66", True), ("192.0.2.67", True)))
    r = p.http.post(p.url(), json=rec_body(WWW, "A", "192.0.2.66"))
    assert r.status_code == 200, r.text
    assert sorted(p.stored(WWW, "A")) == [("192.0.2.66", False), ("192.0.2.67", True)]
    # umgekehrt schaltet Anlegen nichts ab
    body = rec_body(WWW, "A", "192.0.2.66")
    body["records"][0]["disabled"] = True
    assert p.http.post(p.url(), json=body).status_code == 200
    assert ("192.0.2.66", False) in p.stored(WWW, "A")


def test_create_many_values_computes_each_key_once(panel, monkeypatch):
    """Aufwand linear: 500 neue Werte zu 500 vorhandenen haben den Event-Loop sonst > 10 s blockiert."""
    from app.services import rrsets

    calls = []
    real = rrsets.content_key
    monkeypatch.setattr(rrsets, "content_key", lambda *a: calls.append(a) or real(*a))
    zone = {"name": Z, "rrsets": [rr(WWW, "A", *[f"10.0.0.{i}" for i in range(200)])]}
    new = [{"content": f"10.0.1.{i}"} for i in range(200)]
    (out,) = fanout.create_builder(WWW, "A", 300, new)("ns1", zone)
    assert len(out["records"]) == 400 and len(calls) <= 3 * 400


async def test_unknown_version_never_uses_incomplete_read(panel):
    """4.9 ohne Versionsangabe, Zone unlesbar: lieber ein Fehler als ein RRset ohne die deaktivierten Werte."""
    p = panel(V49)
    p.ns1.server_info.pop("version")
    p.add_zone(mixed_rr(WWW, "A", "192.0.2.1", ("192.0.2.66", True)), rr("x.example.com.", "A", "kein-ip"))
    for read in (p.ns1.get_rrsets(Z, WWW, "A"), p.ns1.get_rrsets_for_keys(Z, [(WWW, "A"), (T, "TXT")])):
        with pytest.raises(PowerDNSAPIError) as ei:
            await read
        assert ei.value.code == "zone_record_unreadable"


@pytest.mark.parametrize("version", [V49, V50, V51])
async def test_dyndns_reads_state_next_to_unreadable_record(panel, version):
    """DynDNS ersetzt das RRset ganz; ein anderer kaputter Record der Zone darf es nicht anhalten."""
    from app.services import dyndns

    p = panel(version)
    p.add_zone(rr(WWW, "A", "192.0.2.1"), rr("x.example.com.", "A", "kein-ip"))
    states, unreachable = await dyndns._read_states(Z, WWW, ["ns1"])
    assert unreachable == [] and [r["content"] for r in states["ns1"][0]["records"]] == ["192.0.2.1"]


async def test_dns_checks_do_not_read_whole_zone_per_rrset(panel):
    """Lesewege ohne Bedarf an deaktivierten Werten: auf 4.9 weiter gefiltert, PTR-Namen mit einem Lesezugriff."""
    from app.routers import dnssec
    from app.services import propagation, ptr

    def reads():
        got = [c[3].get("rrset_name") for c in p.ns1.calls if c[0] == "GET" and c[1].startswith("/zones/")]
        p.ns1.calls.clear()
        return got

    p = panel(V49)
    p.add_zone(rr("ns1.example.com.", "A", "192.0.2.53"), rr(WWW, "A", "192.0.2.1"))
    settings = propagation.PropagationSettings()
    zone = await dnssec._ns_zone_json(p.ns1, Z, Z, settings)
    assert propagation.extract_reference(zone, Z)["glue"] == {"ns1.example.com.": ["192.0.2.53"]}
    got = reads()
    assert got and None not in got
    await propagation._fetch_peer(p.ns1, Z, WWW, "A", False, 3.0)
    assert reads() == [WWW]
    found = await ptr._read_names(p.ns1, Z, [WWW, "ns1.example.com."], timeout=5)
    assert {r["name"] for r in found} == {WWW, "ns1.example.com."} and reads() == [None]


async def test_version_is_cached_and_refreshed_after_connection_loss(monkeypatch):
    c = PowerDNSClient("ns1", "http://pdns.invalid", "k")
    seen = []

    async def request(self, method, url, **kw):
        seen.append(url)
        if len(seen) == 3:
            raise httpx.ConnectError("weg")
        return httpx.Response(200, json={"version": V49 if len(seen) < 3 else V51}, request=httpx.Request(method, url))

    monkeypatch.setattr(httpx.AsyncClient, "request", request)
    assert await c.get_version() == (4, 9, 21) and await c.get_version() == (4, 9, 21)
    assert len(seen) == 1
    await c.get_config()
    with pytest.raises(PowerDNSAPIError):
        await c.get_config()
    assert await c.get_version() == (5, 1, 8)  # nach einem Abbruch neu erfragt: Update des Servers


# --------------------------------------------------------------------------- P3: Umlaute und Steuerzeichen
@pytest.mark.parametrize("version", [V49, V50, V51])
def test_umlaut_create_edit_delete(panel, version):
    p = panel(version)
    p.add_zone()
    r = p.http.post(p.url(), json=rec_body(T, "TXT", '"Grüße"'))
    assert r.status_code == 200, r.text
    assert p.stored(T, "TXT") == [('"Gr\\195\\188\\195\\159e"', False)]
    # der Nutzer darf beide Schreibweisen angeben
    r = update(p, T, "TXT", '"Grüße"', '"Tschüß"')
    assert r.status_code == 200, r.text
    assert p.stored(T, "TXT") == [('"Tsch\\195\\188\\195\\159"', False)]
    r = delete(p, T, "TXT", '"Tschüß"')
    assert r.status_code == 200, r.text
    assert p.stored(T, "TXT") == []


def test_raw_value_in_rrset_no_longer_blocks_changes(panel):
    """Aus 4.9 uebernommener Rohwert: 5.1 lehnt ihn beim Mitschreiben ab, das Panel kodiert ihn dabei."""
    p = panel(V51)
    p.add_zone(rr(T, "TXT", '"Büro"', '"zwei"'))
    r = p.http.post(p.url(), json=rec_body(T, "TXT", '"drei"'))
    assert r.status_code == 200, r.text
    assert sorted(c for c, _ in p.stored(T, "TXT")) == ['"B\\195\\188ro"', '"drei"', '"zwei"']
    r = p.http.post(p.url("/bulk"), json={"delete": [{"name": T, "type": "TXT", "content": '"Büro"'}]})
    assert r.status_code == 200, r.text
    assert sorted(c for c, _ in p.stored(T, "TXT")) == ['"drei"', '"zwei"']


async def test_every_client_write_encodes(panel):
    p = panel(V51)
    p.add_zone()
    await p.ns1.create_zone({"name": "neu.example.", "kind": "Native", "nameservers": [],
                             "rrsets": [rr("t.neu.example.", "TXT", '"ü"')]})
    assert p.ns1.values("neu.example.", "t.neu.example.", "TXT") == ['"\\195\\188"']
    lua = "TXT \"return 'ü'\""
    payload = [{"name": "l.example.com.", "type": "LUA", "ttl": 60, "changetype": "REPLACE", "records": recs(lua)}]
    await p.ns1.update_records(Z, payload)
    assert p.ns1.patches[-1] == payload and p.ns1.values(Z, "l.example.com.", "LUA") == [lua]


def test_text_editor_round_trip(panel):
    """Unveraenderter Text aus dem Editor ist auf jeder Version keine Aenderung, neue Zeilen kommen richtig an."""
    values = {"s": ("HTTPS", "1 . alpn=h2,h3 port=443"),
              "l": ("LOC", "50 7 30.000 N 8 40 50.000 E 10.00m 1.00m 10000.00m 10.00m"),
              "t": ("TXT", '"B\\195\\188ro"')}
    lines = ['s 300 IN HTTPS 1 . alpn="h2,h3" port=443', "l 300 IN LOC 50 7 30 N 8 40 50 E 10m", 't 300 IN TXT "Büro"']
    for version in (V49, V51):
        p = panel(version)
        p.add_zone()
        text = {"content": "\n".join(lines), "mode": "merge"}
        r = p.http.post(p.url("/bulk/preview"), json={"text": text})
        assert r.status_code == 200 and not r.json()["issues"], r.text
        r = p.http.post(p.url("/bulk"), json=r.json()["ops"])
        assert r.status_code == 200, r.text
        for label, (rtype, content) in values.items():
            assert p.stored(f"{label}.example.com.", rtype) == [(content, False)]
        again = p.http.post(p.url("/bulk/preview"), json={"text": text}).json()
        assert again["changes"] == [] and again["ops"] is None, again["changes"]


# --------------------------------------------------------------------------- P8: Server mit verschiedener Schreibweise
@pytest.mark.parametrize("versions", [(V49, V51), (V51, V49)])
def test_mixed_servers_find_rewritten_values(panel, versions):
    p = panel(*versions)
    p.add_zone()
    r = p.http.post(p.url(), json=rec_body(T, "TXT", '"v=DMARC1\\; p=none"'))
    assert r.status_code == 200 and r.json()["details"]["ns2"] == "saved", r.text
    assert p.stored(T, "TXT", p.ns1) != p.stored(T, "TXT", p.ns2)  # 5.1 speichert ohne Backslash
    old = p.stored(T, "TXT", p.ns1)[0][0]
    r = update(p, T, "TXT", old, '"neu"')
    assert r.status_code == 200 and r.json()["details"]["ns2"] == "saved", r.text
    assert p.stored(T, "TXT", p.ns1) == p.stored(T, "TXT", p.ns2) == [('"neu"', False)]
    # derselbe Wert in anderer Schreibweise wird nicht doppelt angelegt
    assert p.http.post(p.url(), json=rec_body("v6.example.com.", "AAAA", "2001:db8::1")).status_code == 200
    r = p.http.post(p.url(), json=rec_body("v6.example.com.", "AAAA", "2001:0DB8:0::1"))
    assert r.status_code == 200, r.text
    assert p.stored("v6.example.com.", "AAAA") == [("2001:db8::1", False)]


# --------------------------------------------------------------------------- P4: LUA-Sperre von 5.1
def test_lua_refused_by_primary_is_409(panel):
    p = panel(V51, lua_updates=False)
    p.add_zone(rr("alt.example.com.", "LUA", 'A "return \'192.0.2.1\'"'))
    r = p.http.post(p.url(), json=rec_body("l.example.com.", "LUA", 'A "return \'192.0.2.7\'"'))
    assert r.status_code == 409, r.text
    d = r.json()["detail"]
    assert d["code"] == "lua_updates_disabled" and d["server"] == "ns1"
    assert "enable-lua-record-updates=yes" in d["message"] and "ns1" in d["message"] and "{" not in d["message"]
    r = delete(p, "alt.example.com.", "LUA")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "lua_updates_disabled"
    r = p.http.post(p.url("/bulk"), json={"create": [rec_body(n, "LUA", 'A "return \'192.0.2.7\'"')
                                                      for n in ("a.example.com.", "b.example.com.")]})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "lua_updates_disabled", r.text
    assert p.stored("a.example.com.", "LUA") == []


def test_lua_refused_by_peer_is_readable(panel):
    p = panel(V49, V51, lua_updates=False)
    p.add_zone()
    r = p.http.post(p.url(), json=rec_body("l.example.com.", "LUA", 'A "return \'192.0.2.7\'"'))
    assert r.status_code == 200, r.text
    peer = r.json()["details"]["ns2"]
    assert peer.startswith("error: ") and "enable-lua-record-updates=yes" in peer and "{" not in peer


def preview(p, **body):
    r = p.http.post(p.url("/bulk/preview"), json={"ops": body})
    assert r.status_code == 200, r.text
    return r.json()


def test_bulk_preview_reports_lua_block(panel):
    p = panel(V49, V51, lua_updates=False)
    p.add_zone()
    create = [rec_body("l.example.com.", "LUA", 'A "return \'192.0.2.7\'"')]
    (issue,) = [i for i in preview(p, create=create)["issues"] if i["code"] == "lua_updates_disabled"]
    assert issue["severity"] == "error" and issue["params"] == {"server": "ns2"}
    assert "ns2" in issue["message"]
    # ohne LUA keine Meldung
    assert preview(p, create=[rec_body(T, "TXT", '"x"')])["issues"] == []
    # fuehrt der Server die Zone nicht, blockiert er nicht
    p.ns2.zones.clear()
    assert "lua_updates_disabled" not in [i["code"] for i in preview(p, create=create)["issues"]]


def test_bulk_preview_ignores_unknown_lua_status(panel):
    p = panel(V49, V51)
    p.add_zone()
    create = [rec_body("l.example.com.", "LUA", 'A "return \'192.0.2.7\'"')]
    assert "lua_updates_disabled" not in [i["code"] for i in preview(p, create=create)["issues"]]


def test_lua_status_fields(panel):
    p = panel(V49, V51, lua_updates=False)
    r = p.http.get("/api/v1/lua/server-status")
    assert r.status_code == 200, r.text
    got = {s["name"]: (s["version"], s["record_updates"]) for s in r.json()["servers"]}
    assert got == {"ns1": (V49, None), "ns2": (V51, False)}


@pytest.mark.parametrize("value,expected", [("yes", True), ("no", False), ("off", False), ("", True), ("on", True)])
def test_record_updates_follows_must_do(value, expected):
    cfg = [{"name": "enable-lua-record-updates", "value": value}]
    assert lua_records.parse_lua_config(cfg)["record_updates"] is expected
    cfg = [{"name": "lua-records-insert-whitespace", "value": value}]
    assert lua_records.parse_lua_config(cfg)["insert_whitespace"] is expected


# --------------------------------------------------------------------------- P2: unlesbarer Record
def test_unreadable_zone_names_record_and_can_be_repaired(panel):
    p = panel(V51)
    p.add_zone(rr("sip.example.com.", "NAPTR", BAD_NAPTR), rr(T, "TXT", '"ok"'))
    r = p.http.get(p.url())
    assert r.status_code == 422, r.text
    d = r.json()["detail"]
    assert d["code"] == "zone_record_unreadable" and d["record"] == "sip.example.com." and d["server"] == "ns1"
    assert d["type"] == "NAPTR" and "sip.example.com." in d["message"] and "{" not in d["message"]
    r = p.http.get(f"/api/v1/zones/ns1/{Z}/detail")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "zone_record_unreadable"
    # andere RRsets bleiben aenderbar, das kaputte laesst sich loeschen
    assert p.http.post(p.url(), json=rec_body(T, "TXT", '"neu"')).status_code == 200
    r = delete(p, "sip.example.com.", "NAPTR")
    assert r.status_code == 200, r.text
    assert p.http.get(p.url()).status_code == 200


async def test_acme_works_next_to_unreadable_record(panel):
    from app.services import acme

    p = panel(V49, V51)
    p.add_zone(rr("sip.example.com.", "NAPTR", BAD_NAPTR), rr("_acme-challenge.www.example.com.", "TXT", '"alt"'))
    db = FakeDB([server_config("ns1"), server_config("ns2")])
    kw = {"fqdn": "www.example.com", "validation": "neu", "allowed_zones": [Z]}
    res = await acme.present_challenge(db, **kw)
    assert [s["ok"] for s in res["servers"]] == [True, True], res
    for srv in p.servers:
        assert srv.values(Z, "_acme-challenge.www.example.com.", "TXT") == ['"alt"', '"neu"']
    res = await acme.cleanup_challenge(db, **kw)
    assert [s["ok"] for s in res["servers"]] == [True, True], res
    assert p.ns2.values(Z, "_acme-challenge.www.example.com.", "TXT") == ['"alt"']


def test_import_preview_does_not_hide_unreadable_zone(panel):
    p = panel(V51)
    p.add_zone(rr("sip.example.com.", "NAPTR", BAD_NAPTR))
    r = p.http.post("/api/v1/zones/import/preview", json={"name": Z, "content": "$TTL 60\na IN A 192.0.2.1\n"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "zone_record_unreadable", r.text


# --------------------------------------------------------------------------- P6: maskierte Punkte in Namen
@pytest.mark.parametrize("rtype,content", [("CNAME", "a\\.b.example.com."),
                                           ("SOA", "ns1.example.com. max\\.m.example.com. 2 10800 3600 604800 3600")])
async def test_escaped_dot_is_refused_from_51(panel, rtype, content):
    payload = [{"name": Z if rtype == "SOA" else WWW, "type": rtype, "ttl": 300, "changetype": "REPLACE",
                "records": recs(content)}]
    p = panel(V49, V51)
    p.add_zone()
    await p.ns1.update_records(Z, payload)
    with pytest.raises(NameEscapeError) as ei:
        await p.ns2.update_records(Z, payload)
    assert p.ns2.patches == [] and ei.value.code == "name_escape_unsupported"
    assert "Es wurde nichts geschrieben" in ei.value.user_message


def test_escaped_dot_in_other_value_blocks_with_code(panel):
    p = panel(V51)
    p.add_zone(rr(WWW, "PTR", "a\\.b.example.com."))
    r = p.http.post(p.url(), json=rec_body(WWW, "PTR", "c.example.com."))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "name_escape_unsupported", r.text
    assert p.stored(WWW, "PTR") == [("a\\.b.example.com.", False)]
    body = {"create": [rec_body("n.example.com.", "CNAME", "a\\.b.example.com.")]}
    (issue,) = [i for i in preview(p, **body)["issues"] if i["code"] == "name_escape_unsupported"]
    assert issue["severity"] == "error" and issue["params"]["value"] == "a\\.b.example.com."


# --------------------------------------------------------------------------- F1–F3, F6: Fehlertexte
def err(body, status=422):
    return PowerDNSAPIError(status, json.dumps(body) if isinstance(body, dict) else body, "ns1")


def test_error_text_contains_reasons():
    e = err({"error": "Multiple errors found in RRset", "errors": [f"Grund {i}" for i in range(7)] + ["Grund 1"]})
    assert e.pdns_message == "Multiple errors found in RRset: Grund 0; Grund 1; Grund 2; Grund 3; Grund 4 (+2)"
    assert e.detail == e.pdns_message and "{" not in str(e) and pdns_error_text(e) == f"PowerDNS (ns1): {e.pdns_message}"
    assert pdns_http_error(e).detail == e.pdns_message
    lua = err({"error": "Multiple errors found in RRset", "errors": ["RRset a. IN LUA: update of Lua records is not allowed"]})
    assert lua.code == "lua_updates_disabled" and pdns_http_error(lua).status_code == 409


@pytest.mark.parametrize("detail", ['{"error": "roh \x01 kaputt', "", '{"error": 5}', '[]', '{"errors": ["x"]}'])
def test_error_without_expected_body(detail):
    e = err(detail)
    assert isinstance(e.pdns_message, str) and e.code is None and pdns_http_error(e).status_code == 422


def test_unreadable_record_text():
    new = err({"error": "Ill-formed record contents found for t.example.com.: Parsing record content (try 'pdnsutil zone "
                        "check'): Data field in DNS contains an invalid escape at position 5 of '\"re \\1 x\"'"})
    assert new.unreadable_record == "t.example.com." and new.user_message.startswith(
        "PowerDNS auf Server 'ns1' kann einen gespeicherten Record nicht auswerten: t.example.com. (Data field in DNS "
        "contains an invalid escape at position 5 of '\"re \\1 x\"'). Solange")
    old = err({"error": "Parsing record content (try 'pdnsutil check-zone'): while parsing IP address"}, 500)
    assert old.code == new.code == "zone_record_unreadable" and old.unreadable_record is None
    assert "nicht auswerten: while parsing IP address. Solange" in old.user_message
    assert pdns_http_error(old).status_code == 422


def test_rejected_content_is_not_a_missing_zone():
    msg = "Record x./TXT 'could not find domain 404 not found': Not in expected format"
    assert fanout.zone_not_found_for(err({"error": msg})) is False
    assert fanout.zone_not_found_for(err("Not Found", 404)) is True
    assert fanout.zone_not_found_for(err({"error": "Could not find domain 'x.'"})) is True


async def test_undecodable_bytes_keep_their_value(monkeypatch):
    """Latin-1 aus alten Datenbanken: das Byte wird zu ``\\DDD``, auch wenn schon ein Backslash davorsteht (F14)."""
    async def request(self, method, url, **kw):
        body = (b'{"name": "z.", "rrsets": [{"name": "t.z.", "type": "TXT", "ttl": 60, "records": '
                b'[{"content": "\\"Gr\xfc\\\\\xdfe \\\\\\\\\xe4\\"", "disabled": false}]}]}')
        return httpx.Response(200, content=body, headers={"Content-Type": "application/json"},
                              request=httpx.Request(method, url))

    monkeypatch.setattr(httpx.AsyncClient, "request", request)
    zone = await PowerDNSClient("ns1", "http://pdns.invalid", "k").get_zone("z.")
    # "Gr<fc>\<df>e \\<e4>": maskiertes Byte bleibt ein Byte, ein maskierter Backslash bleibt einer
    assert zone["rrsets"][0]["records"][0]["content"] == '"Gr\\252\\223e \\\\\\228"'
    raw = b't IN TXT "\xfc \\\xdf"'
    assert raw.decode("utf-8", "pdns_text") == 't IN TXT "\\252 \\223"'


async def test_search_finds_spaces_and_both_spellings(monkeypatch):
    """PowerDNS vergleicht den gespeicherten Text und liest "+" nicht als Leerzeichen."""
    seen = []
    old, new = ({"object_type": "record", "name": n, "type": "TXT", "content": c}
                for n, c in (("a.z.", '"Büro 1"'), ("b.z.", '"B\\195\\188ro 1"')))

    async def request(self, method, url, **kw):
        assert not kw.get("params")
        seen.append(str(httpx.URL(url)).partition("q=")[2])
        return httpx.Response(200, json=[old] if "%C3%BC" in seen[-1] else [new, old],
                              request=httpx.Request(method, url))

    monkeypatch.setattr(httpx.AsyncClient, "request", request)
    c = PowerDNSClient("ns1", "http://pdns.invalid", "k")
    assert await c.search("Büro 1", 10) == [old, new]
    assert seen == ["%2AB%C3%BCro%201%2A&max=10&object_type=all", "%2AB%5C195%5C188ro%201%2A&max=10&object_type=all"]
    assert await c.search("Büro 1", 1) == [old]
    seen.clear()
    await c.search("www", 10)
    await c.search("bücher", 10, "zone")  # Zonennamen enthalten kein \\DDD
    assert len(seen) == 2


async def test_undecodable_error_body_is_readable(monkeypatch):
    """5.1 wiederholt im Fehlertext Bytes, die kein UTF-8 sind (F1)."""
    async def request(self, method, url, **kw):
        return httpx.Response(422, content=b'{"error": "Invalid character \\\\xc3 in \'B\xc3ro\'"}',
                              headers={"Content-Type": "application/json"}, request=httpx.Request(method, url))

    monkeypatch.setattr(httpx.AsyncClient, "request", request)
    with pytest.raises(PowerDNSAPIError) as ei:
        await PowerDNSClient("ns1", "http://pdns.invalid", "k").get_config()
    assert ei.value.status_code == 422 and ei.value.pdns_message.startswith("Invalid character")


# --------------------------------------------------------------------------- Import (Vertrag 4/5)
FILE_NS = ("$TTL 3600\n@ IN SOA ns1.neu.example. h.neu.example. 1 2 3 4 5\n@ IN NS ns1.neu.example.\n"
           "www IN A 192.0.2.1\n")
FILE_NO_NS = "$TTL 3600\nwww IN A 192.0.2.1\n"
FILE_LUA = FILE_NO_NS + "l IN LUA A \"return '192.0.2.7'\"\n"
N = "neu.example."


def do_import(p, content, **kw):
    return p.http.post("/api/v1/zones/import", json={"name": "neu.example", "content": content, **kw})


@pytest.mark.parametrize("content,nameservers,sent", [
    (FILE_NS, [], []), (FILE_NS, ["ns1.neu.example"], []), (FILE_NO_NS, ["ns1.neu.example", " "], ["ns1.neu.example."]),
    (FILE_NO_NS, [], []),
])
def test_import_nameservers(panel, content, nameservers, sent):
    p = panel(V51)
    r = do_import(p, content, nameservers=nameservers)
    assert r.status_code == 200 and r.json()["details"]["ns1"].startswith("imported"), r.text
    (post,) = [c for c in p.ns1.calls if c[0] == "POST"]
    assert post[2]["nameservers"] == sent


def test_import_failure_is_an_error(panel):
    p = panel(V51, V51, lua_updates=False)
    r = do_import(p, FILE_LUA)
    assert r.status_code == 422, r.text
    d = r.json()["detail"]
    assert d["code"] == "zone_import_failed" and set(d["results"]) == {"ns1", "ns2"}
    assert "enable-lua-record-updates=yes" in d["message"] and "{" not in d["message"]
    assert all(status == "error" for _, status, _ in p.audits) and p.audits

    # verschiedene Ursachen oder Status 401/403/5xx -> 502
    for s, status in ((p.ns1, 401), (p.ns2, 401)):
        async def fail(payload, s=s, status=status):
            raise PowerDNSAPIError(status, "Unauthorized", s.name)
        s.create_zone = fail
    assert do_import(p, FILE_NO_NS).status_code == 502


@pytest.mark.parametrize("delete_fails", [False, True])
def test_import_of_unreadable_record_leaves_no_zone(panel, monkeypatch, delete_fails):
    """5.1 legt die Zone an und meldet erst danach 422; ohne Aufraeumen bliebe eine unlesbare Zone zurueck."""
    p = panel(V49, V51)
    if delete_fails:
        async def fail(zone_id):
            raise PowerDNSAPIError(500, "kaputt", "ns2")
        monkeypatch.setattr(p.ns2, "delete_zone", fail)
    r = do_import(p, FILE_NO_NS + 'sip IN NAPTR ' + BAD_NAPTR + "\n")
    assert r.status_code == 200, r.text
    d = r.json()["details"]
    assert d["ns1"].startswith("imported") and N in p.ns1.zones
    assert d["ns2"].startswith("error: ") and "sip.neu.example." in d["ns2"] and "{" not in d["ns2"]
    assert (N in p.ns2.zones) is delete_fails and ("unlesbar" in d["ns2"]) is delete_fails


def test_import_error_without_created_zone_mentions_no_leftover(panel, monkeypatch):
    """Lehnt PowerDNS vor dem Anlegen ab, ist nichts zu entfernen (DELETE -> 404)."""
    p = panel(V51)

    async def refuse(payload):
        raise PowerDNSAPIError(422, json.dumps({"error": f"Ill-formed record contents found for x.{N}: kaputt"}), "ns1")

    monkeypatch.setattr(p.ns1, "create_zone", refuse)
    d = do_import(p, FILE_NO_NS).json()["detail"]
    assert d["code"] == "zone_import_failed" and "unlesbar" not in d["message"] and "Korrigiere" in d["message"]


@pytest.mark.parametrize("version", [V49, V50, V51])
def test_failed_import_leaves_no_zone(panel, version):
    """``A kein-ip``: jede Version legt die Zone an und meldet dann den Fehler; 4.9/5.0 mit Status 500."""
    p = panel(version)
    r = do_import(p, "www 300 IN A kein-ip\n")
    assert r.status_code == 422, r.text
    d = r.json()["detail"]
    assert d["code"] == "zone_import_failed" and "kein-ip" in d["results"]["ns1"] and "{" not in d["message"]
    assert p.ns1.zones == {}


@pytest.mark.parametrize("version", [V49, V50, V51])
def test_unreadable_zone_has_code_in_every_version(panel, version):
    p = panel(version)
    p.add_zone(rr(WWW, "A", "kein-ip"))
    r = p.http.get(p.url())
    d = r.json()["detail"]
    assert r.status_code == 422 and d["code"] == "zone_record_unreadable" and "kein-ip" in d["message"], r.text
    assert d.get("record") == (WWW if version == V51 else None)  # bis 5.0 nennt PowerDNS den Namen nicht
    assert d.get("type") == ("A" if version == V51 else None)
    # Grund ohne die festen Satzteile: bis 5.0 der einzige Hinweis auf den Record, die Oberflaeche zeigt ihn an
    assert d["reason"].startswith("while parsing IP address") and d["reason"].endswith("'kein-ip'")
    export = p.http.get(f"/api/v1/zones/ns1/{Z}/export")
    assert export.status_code == 422 and export.json()["detail"]["code"] == "zone_record_unreadable", export.text
    assert delete(p, WWW, "A").status_code == 200  # geht ohne den Bestand zu lesen
    assert p.http.get(p.url()).status_code == 200


def test_import_partial_success_stays_200(panel):
    p = panel(V49, V51, lua_updates=False)
    r = do_import(p, FILE_LUA)
    assert r.status_code == 200, r.text
    assert r.json()["details"]["ns1"].startswith("imported") and r.json()["details"]["ns2"].startswith("error: ")
    p2 = panel(V51)
    p2.add_zone(name=N)
    assert do_import(p2, FILE_NO_NS).status_code == 200  # hatte die Zone schon


def test_import_preview_lists_blocked_servers(panel):
    p = panel(V49, V51, lua_updates=False)
    url = "/api/v1/zones/import/preview"
    r = p.http.post(url, json={"name": N, "content": FILE_LUA})
    assert r.status_code == 200 and r.json()["lua_updates_blocked"] == ["ns2"], r.text
    r = p.http.post(url, json={"name": N, "content": FILE_NS})
    assert r.json()["lua_updates_blocked"] == []


def test_import_preview_after_import_shows_no_difference(panel):
    """F7: die Vorschau einer unveraenderten Datei meldet nichts, auch wenn PowerDNS anders schreibt."""
    p = panel(V51)
    p.ns1.add_zone(make_zone(N, [
        rr(N, "SOA", "ns1.neu.example. h.neu.example. 2026010101 2 3 4 5", ttl=3600),
        rr(N, "NS", "ns1.neu.example.", ttl=3600),
        rr("t.neu.example.", "TXT", '"B\\195\\188ro; x"', ttl=3600),
        rr("s.neu.example.", "HTTPS", "1 . alpn=h2,h3 port=443", ttl=3600)]))
    content = (FILE_NS.replace("www IN A 192.0.2.1\n", "")
               + 't IN TXT "Büro\\; x"\ns IN HTTPS 1 . alpn="h2,h3" port=443\n')
    d = p.http.post("/api/v1/zones/import/preview", json={"name": N, "content": content}).json()
    assert d["zone_exists"] and d["would_add"] == [] and d["would_remove"] == [], d
