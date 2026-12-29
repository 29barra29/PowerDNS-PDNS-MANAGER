"""SOA-Hostmaster-Reparatur (3.0.1, ``services/soa_repair.py`` und ``routers/soa_repair.py``).

- Erkennung (rein): Matrix MNAME / NS am Apex / konfigurierte Nameserver / eigene Mailboxen / unlesbar.
- Reparatur gegen zwei In-Memory-PowerDNS-Server (``tests/fakes/pdns.py``): nur das RNAME aendert sich, Fan-out auf
  den Peer, Audit ``UPDATE`` v2 mit ``source: "soa_repair"``, Webhook ``record.updated``.
- Idempotenz (409 ``nothing_to_do``), Konflikt (``expected_rname``), Rechte (Lese-Rolle, Lese-Token, Scope,
  Server "Speichern: Nein"), Sekundaerzonen, PowerDNS-Fehler (Fehler-Audit).
- Admin: Uebersicht (begrenzt, Scope, Sekundaerzonen, Primary vor Sekundaerzone je Zone) und Sammel-Reparatur
  mit Teilfehlern (hoechstens 25 Zonen je Anfrage).
- NSEC3-Hinweis ``nsec3_legacy_params`` (RFC 9276) und Standard ``1 0 0 -``.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from fakes.pdns import FakeDB, FakeResult, fake_db, fake_pdns, make_zone, rr, server_config  # noqa: F401
from app.core.request_context import TokenScope, current_token_scope
from app.models.models import User
from app.routers import soa_repair as router
from app.routers.zones import build_created_zone_soa, hostmaster_rname
from app.schemas.dnssec import DNSSECEnable, Nsec3Update
from app.schemas.soa_repair import SoaBulkItem, SoaBulkRequest, SoaRepairRequest
from app.services import dnssec_logic as L
from app.services import fanout, webhook_outbox
from app.services import soa_repair as svc
from app.services.pdns_client import PowerDNSAPIError

Z = "example.com."
Z2 = "example.net."
SOA_WRONG = "ns1.example.com. ns2.example.com. 2026100501 10800 3600 604800 3600"
SOA_OK = "ns1.example.com. hostmaster.example.com. 2026100501 10800 3600 604800 3600"


# =============================================================================================
# Erkennung (rein)
# =============================================================================================
def _assess(content, ns=("ns1.example.com.", "ns2.example.com."), known=(), zone=Z):
    return svc.assess_rname(zone, content, ns_targets=ns, configured_nameservers=known)


@pytest.mark.parametrize("content,ns,known,ok,reason", [
    # Fehler aus 2.2.0 bis 2.4.1: zweiter Nameserver als RNAME
    (SOA_WRONG, ("ns1.example.com.", "ns2.example.com."), (), False, svc.REASON_ZONE_NS),
    # Gross/klein und fehlender Punkt aendern nichts
    ("ns1.example.com. NS2.Example.COM 1 2 3 4 5", ("ns1.example.com.", "ns2.example.com."), (), False,
     svc.REASON_ZONE_NS),
    ("ns1.example.com. ns2.example.com. 1 2 3 4 5", ("NS1.EXAMPLE.COM", "ns2.example.com"), (), False,
     svc.REASON_ZONE_NS),
    # RNAME = MNAME
    ("ns1.example.com. ns1.example.com. 1 2 3 4 5", (), (), False, svc.REASON_MNAME),
    ("ns1.example.com. NS1.example.com 1 2 3 4 5", ("ns1.example.com.",), (), False, svc.REASON_MNAME),
    # NS am Apex inzwischen geaendert, aber Nameserver aus der Vorlage
    ("ns1.example.com. ns3.example.net. 1 2 3 4 5", ("ns1.example.com.", "ns4.example.com."),
     ("ns3.example.net",), False, svc.REASON_CONFIGURED_NS),
    # korrekte bzw. eigene, gueltige Mailboxen
    (SOA_OK, ("ns1.example.com.", "ns2.example.com."), (), True, None),
    ("ns1.example.com. HOSTMASTER.example.com 1 2 3 4 5", ("ns1.example.com.",), (), True, None),
    ("ns1.example.com. admin.example.org. 1 2 3 4 5", ("ns1.example.com.", "ns2.example.com."),
     ("ns1.example.com", "ns2.example.com"), True, None),
    ("ns1.example.com. dns-admin.example.net. 1 2 3 4 5", ("ns1.example.com.", "dns.example.net."),
     ("ns1.example.com",), True, None),
    ("ns1.example.com. hostmaster.example.org. 1 2 3 4 5", ("ns1.example.com.",), (), True, None),
    # unlesbar / fehlt: nichts automatisch zu reparieren
    ("kaputt", ("ns1.example.com.",), (), True, svc.REASON_SOA_UNREADABLE),
    (None, ("ns1.example.com.",), (), True, svc.REASON_SOA_MISSING),
])
def test_assess_rname_matrix(content, ns, known, ok, reason):
    res = _assess(content, ns, known)
    assert res.ok is ok, res
    assert res.reason == reason
    assert res.suggested_rname == "hostmaster.example.com."
    assert res.repairable is (not ok)


def test_assess_rname_fields_and_suggestion_rule():
    res = svc.assess_rname("Sub.Example.COM", "ns1.example.com. ns2.example.com. 7 1 2 3 4",
                           ns_targets=["ns2.example.com."])
    assert res.to_dict() == {"zone": "sub.example.com.", "ok": False, "current_rname": "ns2.example.com.",
                             "suggested_rname": "hostmaster.sub.example.com.", "reason": svc.REASON_ZONE_NS,
                             "mname": "ns1.example.com."}
    # gleiche Regel wie das Anlegen einer Zone (3.0.0, build_created_zone_soa)
    assert hostmaster_rname("Sub.Example.COM.") == "hostmaster.sub.example.com."
    created = build_created_zone_soa(SOA_WRONG, "example.com", ["ns1.example.com.", "ns2.example.com."])
    assert created.split()[1] == svc.suggested_rname(Z) == hostmaster_rname(Z)


def test_replace_rname_and_apex_state():
    assert svc.replace_rname("a.example. b.example. 2026100501 1 2 3 4", "hostmaster.example.") == \
        "a.example. hostmaster.example. 2026100501 1 2 3 4"
    with pytest.raises(ValueError):
        svc.replace_rname("a b c", "x.")
    zone = make_zone(Z, [rr(Z, "SOA", SOA_WRONG), rr(Z, "NS", "ns1.example.com.", "ns2.example.com."),
                         rr("www." + Z, "NS", "ns9.example.org.")])
    soa, ns = svc.apex_state(zone, Z)
    assert soa["type"] == "SOA" and sorted(ns) == ["ns1.example.com.", "ns2.example.com."]
    assert svc.apex_state([], Z) == (None, [])


def test_rname_builder_semantics():
    build = svc.rname_builder(Z, "ns2.example.com.", "hostmaster.example.com.")
    wrong = make_zone(Z, [rr(Z, "SOA", SOA_WRONG, ttl=600, disabled=[SOA_WRONG])])
    (payload,) = build("ns1", wrong)
    assert payload == {"name": Z, "type": "SOA", "ttl": 600, "changetype": "REPLACE",
                       "records": [{"content": SOA_OK, "disabled": True}]}
    assert build("ns1", make_zone(Z, [rr(Z, "SOA", SOA_OK)])) == []          # schon korrekt
    other = "ns1.example.com. admin.example.org. 1 2 3 4 5"
    assert build("ns1", make_zone(Z, [rr(Z, "SOA", other)])) is None         # anderes RNAME: nicht anfassen
    assert build("ns1", make_zone(Z, [])) is None                            # kein SOA
    slave = make_zone(Z, [rr(Z, "SOA", SOA_WRONG)], kind="Slave")
    assert build("ns2", slave) is None                                       # Sekundaerzone: per AXFR


def test_rname_builder_keeps_stored_ttl_zero():
    """Eine gespeicherte TTL 0 bleibt 0 (frueher machte ``or 3600`` daraus 3600); nur eine fehlende TTL -> 3600."""
    build = svc.rname_builder(Z, "ns2.example.com.", "hostmaster.example.com.")
    (payload,) = build("ns1", make_zone(Z, [rr(Z, "SOA", SOA_WRONG, ttl=0)]))
    assert payload["ttl"] == 0 and payload["records"][0]["content"] == SOA_OK
    no_ttl = make_zone(Z, [rr(Z, "SOA", SOA_WRONG)])
    del no_ttl["rrsets"][0]["ttl"]
    (payload,) = build("ns1", no_ttl)
    assert payload["ttl"] == 3600
    assert svc.stored_ttl({"ttl": 0}) == 0 and svc.stored_ttl({"ttl": "300"}) == 300
    assert svc.stored_ttl({}) == svc.stored_ttl(None) == svc.DEFAULT_TTL == 3600


async def test_configured_nameservers_from_templates_and_servers():
    tpl_dict = SimpleNamespace(records={"nameservers": ["NS7.example.org.", " ", "ns8.example.org"]})
    tpl_json = SimpleNamespace(records=json.dumps({"nameservers": ["ns9.example.org."]}))
    tpl_broken = SimpleNamespace(records="{kaputt")
    servers = [SimpleNamespace(name="server1", display_name="Nameserver 1"),
               SimpleNamespace(name="ns5.example.net", display_name="NS5"),
               SimpleNamespace(name="ns6", display_name="ns6.example.net."),
               SimpleNamespace(name="x", display_name="192.0.2.10")]
    calls = []

    def handler(stmt):
        calls.append(stmt)
        return FakeResult([tpl_dict, tpl_json, tpl_broken] if len(calls) == 1 else servers)

    known = await svc.configured_nameservers(FakeDB(execute_handler=handler))
    assert known == {"ns7.example.org", "ns8.example.org", "ns9.example.org", "ns5.example.net", "ns6.example.net"}

    db = FakeDB()
    db.fail_execute = RuntimeError("db weg")
    assert await svc.configured_nameservers(db) == set()


# =============================================================================================
# Fixtures fuer Router-Tests
# =============================================================================================
@pytest.fixture
def admin():
    return User(id=1, username="admin", role="admin", is_active=True, hashed_password="x")


@pytest.fixture
def alice():
    return User(id=5, username="alice", role="user", is_active=True, hashed_password="x")


class AuditRecorder:
    def __init__(self):
        self.calls = []

    async def __call__(self, db, action, resource_type, resource_name=None, **kw):
        self.calls.append({"action": action, "resource_type": resource_type, "resource_name": resource_name, **kw})
        if kw.get("status", "success") != "success":
            return None
        return SimpleNamespace(id=500 + len(self.calls))


class EventRecorder:
    def __init__(self):
        self.calls = []

    async def __call__(self, db, event, *, actor, data, zone=None, server=None, audit_log_id=None, actor_via=None):
        self.calls.append({"event": event, "data": data, "zone": zone, "server": server, "audit_log_id": audit_log_id})
        return 1


@pytest.fixture
def audit(monkeypatch):
    rec = AuditRecorder()
    monkeypatch.setattr(svc, "write_audit", rec)
    return rec


@pytest.fixture
def events(monkeypatch):
    rec = EventRecorder()
    monkeypatch.setattr(webhook_outbox, "enqueue_event", rec)
    return rec


def _zone(soa=SOA_WRONG, *, name=Z, kind="Native", ns=("ns1.example.com.", "ns2.example.com."), ttl=3600):
    mname = soa.split()[0] if soa else "ns1.example.com."
    rrsets = [rr(name, "NS", *ns)] if ns else []
    if soa:
        rrsets.insert(0, rr(name, "SOA", soa, ttl=ttl))
    rrsets.append(rr("www." + name, "A", "192.0.2.1"))
    z = make_zone(name, rrsets, kind=kind)
    assert mname
    return z


@pytest.fixture
def two(fake_pdns, monkeypatch):
    """ns1 (Primary) und ns2 mit getrennten Datenbanken, beide mit dem falschen RNAME aus 2.2.0 bis 2.4.1."""
    monkeypatch.setattr(fanout, "REREAD_DELAY", 0)
    fake_pdns.ns1.add_zone(_zone())
    fake_pdns.ns2.add_zone(_zone(SOA_WRONG.replace("2026100501", "2026100577")))
    return fake_pdns


def _soa(client, zone=Z):
    return client.values(zone, zone, "SOA")[0]


def _perm_db(perm):
    """FakeDB fuer Nicht-Admins: UserZoneAccess liefert ``perm`` (None = kein Recht), sonst ServerConfig-Zeilen."""

    def handler(stmt):
        text = str(stmt)
        if "user_zone_access" in text:
            return FakeResult([perm] if perm is not None else [])
        return FakeResult([])

    return FakeDB(execute_handler=handler)


def _detail(exc: HTTPException) -> dict:
    assert isinstance(exc.detail, dict), exc.detail
    return exc.detail


# =============================================================================================
# GET soa-check
# =============================================================================================
async def test_check_reports_wrong_rname(two, fake_db, admin):
    res = await router.check_zone_soa("ns1", "Example.COM", fake_db, admin)
    assert res.model_dump() == {"zone": Z, "server": "ns1", "ok": False, "current_rname": "ns2.example.com.",
                                "suggested_rname": "hostmaster.example.com.", "reason": svc.REASON_ZONE_NS,
                                "mname": "ns1.example.com."}
    assert two.ns1.count("PATCH") == 0


async def test_check_ok_and_read_only_user_may_check(fake_pdns, alice):
    fake_pdns.ns1.add_zone(_zone(SOA_OK))
    res = await router.check_zone_soa("ns1", Z, _perm_db("read"), alice)
    assert res.ok is True and res.reason is None and res.current_rname == "hostmaster.example.com."


async def test_check_errors(fake_pdns, fake_db, admin, alice, monkeypatch):
    with pytest.raises(HTTPException) as e:
        await router.check_zone_soa("ns1", Z, _perm_db(None), alice)
    assert e.value.status_code == 403
    with pytest.raises(HTTPException) as e:
        await router.check_zone_soa("nsX", Z, fake_db, admin)
    assert e.value.status_code == 404 and _detail(e.value)["code"] == svc.CODE_SERVER_UNKNOWN
    monkeypatch.setattr(fake_pdns.manager, "unloaded", {"ns3": "api key"})
    with pytest.raises(HTTPException) as e:
        await router.check_zone_soa("ns3", Z, fake_db, admin)
    assert e.value.status_code == 503
    with pytest.raises(HTTPException) as e:
        await router.check_zone_soa("ns1", "missing.example.", fake_db, admin)
    assert e.value.status_code == 404 and _detail(e.value)["code"] == svc.CODE_ZONE_MISSING
    fake_pdns.ns1.add_zone(_zone())
    fake_pdns.ns1.fail_on_get = PowerDNSAPIError(500, "boom", "ns1")
    with pytest.raises(HTTPException) as e:
        await router.check_zone_soa("ns1", Z, fake_db, admin)
    assert e.value.status_code == 502 and "boom" not in _detail(e.value)["message"]


async def test_check_secondary_zone_is_not_flagged(fake_pdns, fake_db, admin, audit):
    fake_pdns.ns1.add_zone(_zone(kind="Slave"))
    res = await router.check_zone_soa("ns1", Z, fake_db, admin)
    assert res.ok is True and res.reason == svc.REASON_SECONDARY and res.current_rname == "ns2.example.com."
    with pytest.raises(HTTPException) as e:
        await router.repair_zone_soa("ns1", Z, fake_db, None, admin)
    assert e.value.status_code == 400 and _detail(e.value)["code"] == svc.CODE_SECONDARY
    assert fake_pdns.ns1.count("PATCH") == 0 and audit.calls == []


# =============================================================================================
# POST soa-repair
# =============================================================================================
async def test_repair_changes_only_rname_on_all_servers(two, fake_db, admin, audit, events):
    ns1_before = _soa(two.ns1)
    ns2_before = _soa(two.ns2)
    www_before = two.ns1.values(Z, "www." + Z, "A")
    res = await router.repair_zone_soa("ns1", Z, fake_db, SoaRepairRequest(expected_rname="NS2.example.com"), admin)
    assert res.status == "repaired" and res.zone == Z and res.server == "ns1"
    assert (res.old_rname, res.new_rname) == ("ns2.example.com.", "hostmaster.example.com.")
    assert res.fanout == {"ns1": "saved", "ns2": "saved"}
    for client, before in ((two.ns1, ns1_before), (two.ns2, ns2_before)):
        after = _soa(client)
        b, a = before.split(), after.split()
        assert a[1] == "hostmaster.example.com."
        assert a[:1] + a[2:] == b[:1] + b[2:]  # MNAME, Serial (je Server!), Timer unveraendert gesendet
        assert client.rrset(Z, Z, "SOA")["ttl"] == 3600
    # genau ein PATCH je Server, nur das SOA-RRset
    for client in (two.ns1, two.ns2):
        (patch,) = client.patches
        assert [(p["name"], p["type"], p["changetype"]) for p in patch] == [(Z, "SOA", "REPLACE")]
    assert two.ns1.values(Z, "www." + Z, "A") == www_before
    assert two.ns1.values(Z, Z, "NS") == ["ns1.example.com.", "ns2.example.com."]

    (a,) = audit.calls
    assert (a["action"], a["resource_type"], a["resource_name"], a["server_name"], a["zone_name"], a["user_id"]) == \
        ("UPDATE", "record", Z, "ns1", Z, 1)
    d = a["details"]
    assert d["version"] == 2 and d["source"] == "soa_repair" and d["reason"] == svc.REASON_ZONE_NS
    assert d["rname_before"] == "ns2.example.com." and d["rname_after"] == "hostmaster.example.com."
    assert d["type"] == "SOA" and d["old"] == ns1_before and d["new"].split()[1] == "hostmaster.example.com."
    assert d["fanout"] == {"ns1": "saved", "ns2": "saved"} and d["primary_outcome"] == "ok"
    (ch,) = d["changes"]
    assert ch["name"] == Z and ch["type"] == "SOA"
    assert ch["before"]["records"][0]["content"] == ns1_before
    assert ch["after"]["records"][0]["content"].split()[1] == "hostmaster.example.com."
    (ev,) = events.calls
    assert ev["event"] == "record.updated" and ev["audit_log_id"] == 501 and ev["zone"] == Z and ev["server"] == "ns1"
    assert ev["data"]["type"] == "SOA" and ev["data"]["source"] == "soa_repair"
    assert ev["data"]["old_content"] == ns1_before and ev["data"]["changes"][0]["type"] == "SOA"


async def test_repair_is_idempotent(two, fake_db, admin, audit, events):
    await router.repair_zone_soa("ns1", Z, fake_db, None, admin)
    patches = (len(two.ns1.patches), len(two.ns2.patches))
    with pytest.raises(HTTPException) as e:
        await router.repair_zone_soa("ns1", Z, fake_db, None, admin)
    assert e.value.status_code == 409 and _detail(e.value)["code"] == svc.CODE_NOTHING_TO_DO
    assert "Nichts zu tun" in _detail(e.value)["message"]
    assert (len(two.ns1.patches), len(two.ns2.patches)) == patches
    assert len(audit.calls) == 1 and len(events.calls) == 1
    check = await router.check_zone_soa("ns1", Z, fake_db, admin)
    assert check.ok is True


async def test_repair_expected_rname_mismatch_conflict(two, fake_db, admin, audit):
    with pytest.raises(HTTPException) as e:
        await router.repair_zone_soa("ns1", Z, fake_db, SoaRepairRequest(expected_rname="ns3.example.com."), admin)
    assert e.value.status_code == 409 and _detail(e.value)["code"] == svc.CODE_SOA_CHANGED
    assert two.ns1.patches == [] and audit.calls == []


async def test_repair_peer_already_fixed_or_custom_is_left_alone(fake_pdns, fake_db, admin, audit, events,
                                                                 monkeypatch):
    monkeypatch.setattr(fanout, "REREAD_DELAY", 0)
    fake_pdns.ns1.add_zone(_zone())
    fake_pdns.ns2.add_zone(_zone("ns1.example.com. admin.example.org. 9 1 2 3 4"))
    res = await router.repair_zone_soa("ns1", Z, fake_db, None, admin)
    assert res.fanout == {"ns1": "saved", "ns2": "skipped (no matching content)"}
    assert _soa(fake_pdns.ns2).split()[1] == "admin.example.org." and fake_pdns.ns2.patches == []
    fake_pdns.ns2.zones.clear()
    fake_pdns.ns2.add_zone(_zone(SOA_OK))
    fake_pdns.ns1.zones.clear()
    fake_pdns.ns1.add_zone(_zone())
    res = await router.repair_zone_soa("ns1", Z, fake_db, None, admin)
    assert res.fanout == {"ns1": "saved", "ns2": "skipped (no changes needed)"}


async def test_repair_leaves_secondary_peer_alone(fake_pdns, fake_db, admin, audit, events, monkeypatch):
    monkeypatch.setattr(fanout, "REREAD_DELAY", 0)
    fake_pdns.ns1.add_zone(_zone())
    fake_pdns.ns2.add_zone(_zone(kind="Slave"))
    res = await router.repair_zone_soa("ns1", Z, fake_db, None, admin)
    assert res.fanout == {"ns1": "saved", "ns2": "skipped (no matching content)"} and fake_pdns.ns2.patches == []


async def test_repair_race_soa_changed_between_check_and_write(two, fake_db, admin, audit, monkeypatch):
    real_apply = fanout.apply_rrsets

    async def apply_after_change(*args, **kwargs):
        two.ns1.rrset(Z, Z, "SOA")["records"][0]["content"] = "ns1.example.com. ns9.example.com. 5 1 2 3 4"
        return await real_apply(*args, **kwargs)

    monkeypatch.setattr(fanout, "apply_rrsets", apply_after_change)
    with pytest.raises(HTTPException) as e:
        await router.repair_zone_soa("ns1", Z, fake_db, None, admin)
    assert e.value.status_code == 409 and _detail(e.value)["code"] == svc.CODE_SOA_CHANGED
    assert two.ns1.patches == [] and two.ns2.patches == []  # kein Peer-Write ohne Primary
    (a,) = audit.calls
    assert a["status"] == "error" and a["action"] == "UPDATE" and a["details"]["source"] == "soa_repair"


async def test_repair_primary_patch_error_is_audited(two, fake_db, admin, audit, events):
    two.ns1.fail_on_patch = PowerDNSAPIError(422, json.dumps({"error": "RRset kaputt"}), "ns1")
    with pytest.raises(HTTPException) as e:
        await router.repair_zone_soa("ns1", Z, fake_db, None, admin)
    assert e.value.status_code == 422 and _detail(e.value)["code"] == svc.CODE_PDNS
    assert two.ns2.patches == []
    (a,) = audit.calls
    assert a["status"] == "error" and a["details"]["fanout"]["ns1"].startswith("error:")
    assert events.calls == []


async def test_repair_permissions(two, admin, alice, audit, monkeypatch):
    # Lese-Rolle auf die Zone
    with pytest.raises(HTTPException) as e:
        await router.repair_zone_soa("ns1", Z, _perm_db("read"), None, alice)
    assert e.value.status_code == 403
    # kein Zonenrecht
    with pytest.raises(HTTPException) as e:
        await router.repair_zone_soa("ns1", Z, _perm_db(None), None, alice)
    assert e.value.status_code == 403
    # Lese-Token (auch fuer Admins)
    tok = current_token_scope.set(TokenScope(token_id=1, name="t", token_prefix="pdm_x", zones=None,
                                             permission="read", allow_admin=True))
    try:
        with pytest.raises(HTTPException) as e:
            await router.repair_zone_soa("ns1", Z, FakeDB(), None, admin)
        assert e.value.status_code == 403
    finally:
        current_token_scope.reset(tok)
    # Token mit Zonen-Scope ohne diese Zone
    tok = current_token_scope.set(TokenScope(token_id=2, name="t", token_prefix="pdm_y", zones=frozenset({Z2}),
                                             permission="manage", allow_admin=True))
    try:
        with pytest.raises(HTTPException) as e:
            await router.repair_zone_soa("ns1", Z, FakeDB(), None, admin)
        assert e.value.status_code == 403
    finally:
        current_token_scope.reset(tok)
    assert two.ns1.patches == [] and audit.calls == []
    # Benutzer mit Schreibrecht darf reparieren
    res = await router.repair_zone_soa("ns1", Z, _perm_db("manage"), None, alice)
    assert res.status == "repaired" and audit.calls[0]["user_id"] == 5


async def test_repair_read_only_server(two, admin, audit):
    db = FakeDB(server_configs=[server_config("ns1", allow_writes=False), server_config("ns2")])
    with pytest.raises(HTTPException) as e:
        await router.repair_zone_soa("ns1", Z, db, None, admin)
    assert e.value.status_code == 403 and _detail(e.value)["code"] == svc.CODE_READ_ONLY
    assert two.ns1.patches == [] and two.ns2.patches == []


async def test_repair_skips_read_only_peer(two, admin, audit, events):
    db = FakeDB(server_configs=[server_config("ns1"), server_config("ns2", allow_writes=False)])
    res = await router.repair_zone_soa("ns1", Z, db, None, admin)
    assert res.fanout == {"ns1": "saved", "ns2": "skipped (read-only)"} and two.ns2.patches == []


async def test_repair_keeps_ttl_zero_in_patch_and_webhook(fake_pdns, fake_db, admin, audit, events, monkeypatch):
    monkeypatch.setattr(fanout, "REREAD_DELAY", 0)
    fake_pdns.ns1.add_zone(_zone(ttl=0))
    fake_pdns.ns2.add_zone(_zone(ttl=0))
    res = await router.repair_zone_soa("ns1", Z, fake_db, None, admin)
    assert res.status == "repaired" and res.fanout == {"ns1": "saved", "ns2": "saved"}
    for client in (fake_pdns.ns1, fake_pdns.ns2):
        (patch,) = client.patches
        assert patch[0]["ttl"] == 0
        assert client.rrset(Z, Z, "SOA")["ttl"] == 0
    (ev,) = events.calls
    assert ev["data"]["ttl"] == 0


# =============================================================================================
# Admin: Uebersicht und Sammel-Reparatur
# =============================================================================================
@pytest.fixture
def many(fake_pdns, monkeypatch):
    monkeypatch.setattr(fanout, "REREAD_DELAY", 0)
    a = "a.example."
    b = "b.example."
    c = "c.example."
    sec = "sec.example."
    fake_pdns.ns1.add_zone(_zone("ns1.example.com. ns2.example.com. 1 2 3 4 5", name=a))
    fake_pdns.ns1.add_zone(_zone("ns1.example.com. hostmaster.b.example. 1 2 3 4 5", name=b))
    fake_pdns.ns1.add_zone(_zone("ns1.example.com. ns1.example.com. 1 2 3 4 5", name=c))
    fake_pdns.ns2.add_zone(_zone("ns1.example.com. ns2.example.com. 1 2 3 4 5", name=sec, kind="Slave"))
    fake_pdns.ns2.add_zone(_zone("ns1.example.com. ns2.example.com. 1 2 3 4 5", name=a))
    return SimpleNamespace(pdns=fake_pdns, a=a, b=b, c=c, sec=sec)


async def test_scan_lists_wrong_zones_only(many, fake_db, admin):
    res = await router.scan_soa_hostmaster(fake_db, admin)
    assert [(z["zone"], z["server"], z["reason"]) for z in res["zones"]] == [
        (many.a, "ns1", svc.REASON_ZONE_NS), (many.c, "ns1", svc.REASON_MNAME)]
    assert res["zones"][0]["suggested_rname"] == "hostmaster.a.example." and res["zones"][0]["writable"] is True
    assert (res["checked"], res["total"], res["truncated"], res["errors"]) == (3, 3, False, [])


async def test_scan_limit_scope_and_errors(many, fake_db, admin, monkeypatch):
    res = await svc.scan_zones(fake_db, limit=1)
    assert (res["checked"], res["total"], res["truncated"]) == (1, 3, True)
    assert [z["zone"] for z in res["zones"]] == [many.a]
    res = await svc.scan_zones(fake_db, allowed_zones={many.c})
    assert [z["zone"] for z in res["zones"]] == [many.c] and res["total"] == 1
    tok = current_token_scope.set(TokenScope(token_id=3, name="t", token_prefix="pdm_z", zones=frozenset({many.c}),
                                             permission="manage", allow_admin=True))
    try:
        res = await router.scan_soa_hostmaster(fake_db, admin)
    finally:
        current_token_scope.reset(tok)
    assert [z["zone"] for z in res["zones"]] == [many.c]
    monkeypatch.setattr(many.pdns.ns2, "list_zones", _failing_list)
    res = await svc.scan_zones(fake_db)
    assert [e["server"] for e in res["errors"]] == ["ns2"] and len(res["zones"]) == 2


@pytest.mark.parametrize("status, text, answer", [
    (500, "Parsing record content (try 'pdnsutil check-zone'): unable to parse", 422),  # PowerDNS bis 5.0
    (500, "irgendetwas", 502), (401, "Unauthorized", 502)])
def test_read_error_names_the_cause(status, text, answer):
    err = svc._pdns_read_error(PowerDNSAPIError(status, text, "ns1"), "ns1", Z)
    assert err.status_code == answer
    assert (err.message == svc.MSG_PDNS_UNAVAILABLE) is (text == "irgendetwas")


async def _failing_list(timeout=30.0):
    raise PowerDNSAPIError(503, "nicht erreichbar", "ns2")


async def test_scan_read_only_server_marks_issue_not_writable(many, admin):
    db = FakeDB(server_configs=[server_config("ns1", allow_writes=False), server_config("ns2")])
    res = await svc.scan_zones(db)
    by_zone = {z["zone"]: z for z in res["zones"]}
    # a liegt auch auf dem schreibbaren ns2 -> dort gepruft; c nur auf ns1 (nur lesend)
    assert by_zone[many.a]["server"] == "ns2" and by_zone[many.a]["writable"] is True
    assert by_zone[many.c]["server"] == "ns1" and by_zone[many.c]["writable"] is False


async def test_scan_prefers_primary_over_secondary_listed_first(fake_pdns, fake_db, admin):
    """Slave auf ns1 (zuerst gelistet) und Master auf ns2: die Zone wird auf ns2 geprueft, nicht ausgelassen."""
    fake_pdns.ns1.add_zone(_zone(kind="Slave"))
    fake_pdns.ns2.add_zone(_zone(kind="Master"))
    res = await router.scan_soa_hostmaster(fake_db, admin)
    assert [(z["zone"], z["server"], z["reason"], z["writable"]) for z in res["zones"]] == [
        (Z, "ns2", svc.REASON_ZONE_NS, True)]
    assert (res["checked"], res["total"], res["truncated"], res["errors"]) == (1, 1, False, [])
    # Consumer (Katalogzone) zaehlt ebenfalls als Sekundaerzone
    fake_pdns.ns1.zones.clear()
    fake_pdns.ns1.add_zone(_zone(kind="Consumer"))
    res = await svc.scan_zones(fake_db)
    assert [(z["zone"], z["server"]) for z in res["zones"]] == [(Z, "ns2")] and res["checked"] == 1


async def test_scan_prefers_primary_on_read_only_server_over_writable_secondary(fake_pdns, admin):
    """Master nur auf dem lesenden ns1, Slave auf dem schreibbaren ns2: geprueft wird ns1 (``writable=False``)."""
    fake_pdns.ns1.add_zone(_zone(kind="Master"))
    fake_pdns.ns2.add_zone(_zone(kind="Slave"))
    db = FakeDB(server_configs=[server_config("ns1", allow_writes=False), server_config("ns2")])
    res = await svc.scan_zones(db)
    assert [(z["zone"], z["server"], z["writable"]) for z in res["zones"]] == [(Z, "ns1", False)]
    assert (res["checked"], res["total"]) == (1, 1)
    # beide Primaries: der schreibbare gewinnt, auch wenn er spaeter in list_servers() steht
    fake_pdns.ns2.zones.clear()
    fake_pdns.ns2.add_zone(_zone(kind="Native"))
    res = await svc.scan_zones(db)
    assert [(z["zone"], z["server"], z["writable"]) for z in res["zones"]] == [(Z, "ns2", True)]


async def test_scan_skips_zone_that_is_secondary_everywhere(fake_pdns, fake_db, admin):
    fake_pdns.ns1.add_zone(_zone(kind="Slave"))
    fake_pdns.ns2.add_zone(_zone(kind="Secondary"))
    res = await router.scan_soa_hostmaster(fake_db, admin)
    assert (res["zones"], res["checked"], res["total"], res["errors"]) == ([], 0, 0, [])
    assert fake_pdns.ns1.count("GET", "/zones/") == 0 and fake_pdns.ns2.count("GET", "/zones/") == 0


async def test_bulk_repair_partial_failure_continues(many, fake_db, admin, audit, events, monkeypatch):
    many.pdns.ns1.add_zone(_zone("ns1.example.com. ns2.example.com. 1 2 3 4 5", name="d.example."))
    many.pdns.ns1.add_zone(_zone("ns1.example.com. ns2.example.com. 1 2 3 4 5", name="e.example."))
    body = SoaBulkRequest(zones=[
        SoaBulkItem(server="ns1", zone=many.a, expected_rname="ns2.example.com."),
        SoaBulkItem(server="ns1", zone="missing.example."),
        SoaBulkItem(server="ns1", zone=many.b),
        SoaBulkItem(server="ns1", zone="d.example.", expected_rname="ns7.example.com."),
        SoaBulkItem(server="nsX", zone=many.c),
        SoaBulkItem(server="ns1", zone=many.c),
        SoaBulkItem(server="ns1", zone="C.Example"),  # doppelt -> einmal
        SoaBulkItem(server="ns1", zone="e.example."),
    ])
    real_repair = svc.repair_zone

    async def flaky(db, user, server, zone, **kw):
        if zone == "e.example.":
            raise RuntimeError("unerwartet")
        return await real_repair(db, user, server, zone, **kw)

    monkeypatch.setattr(svc, "repair_zone", flaky)
    res = await router.repair_soa_hostmaster_bulk(body, fake_db, admin)
    statuses = [(x.zone, x.server, x.status, x.status_code) for x in res.results]
    assert statuses == [
        (many.a, "ns1", "repaired", None),
        ("missing.example.", "ns1", "error", 404),
        (many.b, "ns1", "unchanged", 409),
        ("d.example.", "ns1", "error", 409),
        (many.c, "nsX", "error", 404),
        (many.c, "ns1", "repaired", None),
        ("e.example.", "ns1", "error", 500),
    ]
    assert (res.repaired, res.unchanged, res.failed) == (2, 1, 4)
    assert res.results[0].fanout == {"ns1": "saved", "ns2": "saved"}  # a auch auf ns2 korrigiert
    assert _soa(many.pdns.ns2, many.a).split()[1] == "hostmaster.a.example."
    assert _soa(many.pdns.ns1, many.c).split()[1] == "hostmaster.c.example."
    assert _soa(many.pdns.ns1, "d.example.").split()[1] == "ns2.example.com."
    assert [a.get("status", "success") for a in audit.calls] == ["success", "success"]
    assert len(events.calls) == 2


async def test_bulk_respects_token_scope(many, fake_db, admin, audit):
    body = SoaBulkRequest(zones=[SoaBulkItem(server="ns1", zone=many.a), SoaBulkItem(server="ns1", zone=many.c)])
    tok = current_token_scope.set(TokenScope(token_id=4, name="t", token_prefix="pdm_w", zones=frozenset({many.c}),
                                             permission="manage", allow_admin=True))
    try:
        res = await router.repair_soa_hostmaster_bulk(body, fake_db, admin)
    finally:
        current_token_scope.reset(tok)
    assert [(x.zone, x.status, x.status_code) for x in res.results] == [
        (many.a, "error", 403), (many.c, "repaired", None)]
    assert _soa(many.pdns.ns1, many.a).split()[1] == "ns2.example.com."


def test_bulk_request_limits():
    # 25 Zonen je Anfrage: bleibt auch mit mehreren Servern deutlich unter Proxy-Timeouts (nginx 60 s, Tunnel 100 s)
    assert svc.MAX_BULK_ZONES == 25
    ok = SoaBulkRequest(zones=[SoaBulkItem(server="ns1", zone=f"z{i}.example.") for i in range(svc.MAX_BULK_ZONES)])
    assert len(ok.zones) == 25
    with pytest.raises(Exception):
        SoaBulkRequest(zones=[])
    with pytest.raises(Exception):
        SoaBulkRequest(zones=[SoaBulkItem(server="ns1", zone=f"z{i}.example.") for i in range(svc.MAX_BULK_ZONES + 1)])
    with pytest.raises(Exception):
        SoaRepairRequest(expected_rname="x", foo=1)


def test_router_order_and_paths():
    from app.main import ROUTER_MODULES, app
    from route_policy import iter_app_routes

    names = [m.__name__.rsplit(".", 1)[-1] for m in ROUTER_MODULES]
    assert router.ROUTER_ORDER == 57 and names.index("soa_repair") < names.index("zones")
    keys = {r.key for r in iter_app_routes(app)}
    assert {("GET", "/api/v1/zones/maintenance/soa-check"), ("POST", "/api/v1/zones/maintenance/soa-repair"),
            ("GET", "/api/v1/zones/{server_name}/{zone_id:path}/soa-check"),
            ("POST", "/api/v1/zones/{server_name}/{zone_id:path}/soa-repair")} <= keys


def test_routes_match_without_shadowing():
    """``TestClient`` ohne lifespan: Routen matchen (401 statt 404/405/SPA)."""
    from fastapi.testclient import TestClient

    from app.main import app

    c = TestClient(app, raise_server_exceptions=False)
    auth = {"Authorization": "Bearer x"}
    for method, path in [("GET", "/api/v1/zones/maintenance/soa-check"),
                         ("POST", "/api/v1/zones/maintenance/soa-repair"),
                         ("GET", f"/api/v1/zones/ns1/{Z}/soa-check"),
                         ("POST", f"/api/v1/zones/ns1/{Z}/soa-repair"),
                         ("GET", "/api/v1/zones/ns1/sub.example.com/soa-check")]:
        r = c.request(method, path, headers=auth, json={} if method == "POST" else None)
        assert r.status_code == 401, (method, path, r.status_code, r.text[:200])
        assert "text/html" not in r.headers.get("content-type", "")


# =============================================================================================
# NSEC3 nach RFC 9276
# =============================================================================================
def _hints_for(param, keys=None):
    keys = [L.KeyView(id=1, keytype="csk", flags=257, active=True, published=True, algorithm_number=13)] \
        if keys is None else keys
    meta = {"kind": "Native", "api_rectify": True, "nsec3param": param}
    nsec = L.nsec_info(meta, keys)
    return L.build_hints(keys=keys, meta=meta, nsec=nsec, supports_published=True, version="4.9.4", server="ns1",
                         server_writable=True, peers=None, rollover=L.derive_rollover(keys))


def _legacy(hints):
    return [h for h in hints if h["code"] == "nsec3_legacy_params"]


def test_nsec3_legacy_hint_for_iterations_or_salt():
    (h,) = _legacy(_hints_for("1 0 1 ab"))
    assert h == {"code": "nsec3_legacy_params", "level": "info",
                 "params": {"nsec3param": "1 0 1 ab", "iterations": 1, "salt": "ab", "recommended": "1 0 0 -"}}
    (h,) = _legacy(_hints_for("1 1 0 cafe"))  # nur Salt, Opt-out bleibt in der Empfehlung
    assert h["params"]["recommended"] == "1 1 0 -" and h["params"]["iterations"] == 0
    (h,) = _legacy(_hints_for("1 0 12 -"))     # nur Iterationen
    assert h["params"]["salt"] == "-" and h["params"]["iterations"] == 12
    assert _legacy(_hints_for("1 0 0 -")) == []
    assert _legacy(_hints_for("1 1 0 -")) == []
    assert _legacy(_hints_for("")) == []                 # NSEC
    assert _legacy(_hints_for("kaputt")) == []           # unlesbar
    assert _legacy(_hints_for("1 0 1 ab", keys=[])) == []  # ohne Schluessel kein NSEC3-Modus


def test_nsec3_recommended_values_and_defaults():
    assert L.recommended_nsec3().to_param() == "1 0 0 -"
    assert L.recommended_nsec3(True).to_param() == "1 1 0 -"
    assert L.nsec3_is_legacy({"mode": "nsec3", "iterations": 0, "salt": "-"}) is False
    assert L.nsec3_is_legacy({"mode": "nsec3", "iterations": 0, "salt": "ab"}) is True
    assert L.nsec3_is_legacy({"mode": "nsec", "iterations": 5, "salt": "ab"}) is False
    assert L.nsec3_is_legacy(None) is False
    # Standard fuer neu aktiviertes NSEC3 ist bereits RFC 9276
    assert DNSSECEnable().effective_nsec3param() == "1 0 0 -"
    assert Nsec3Update().effective_nsec3param() == "1 0 0 -"
    # Body der Oberflaeche (Umstellen, Narrow/Opt-out bleiben) ist gueltig
    body = Nsec3Update(nsec_mode="nsec3", nsec3_iterations=0, nsec3_salt="-", nsec3_optout=True, nsec3narrow=True)
    assert body.effective_nsec3param() == "1 1 0 -" and body.effective_narrow() is True
