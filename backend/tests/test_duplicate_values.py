"""RRsets, in denen derselbe Wert zweimal steht (3.0.2).

Ein Import (derselbe Wert verschieden geschrieben) und direkte Datenbankzugriffe legen Doppel an. PowerDNS lehnt danach
jede Aenderung am RRset ab: 5.1 auch bei verschiedener Schreibweise (``"Büro"`` neben ``"B\\195\\188ro"``), 4.9 und 5.0
nur bei woertlich gleichen Werten.
"""
from __future__ import annotations

import logging

import pytest

from fakes.pdns import FakeDB, server_config
from test_pdns5_servers import V49, V50, V51, WWW, Z, delete, mixed_rr, panel, rec_body, update  # noqa: F401 - Fixture
from test_rollback import entry
from app.schemas.bulk import BulkRecordUpdate
from app.services import acme, bulk, fanout, record_history
from app.services.pdns_content import value_key
from app.services.rrsets import merge_equal_values

RAW, DDD = '"Büro"', '"B\\195\\188ro"'
T = "t.example.com."


def recs(*values):
    return [{"content": v[0], "disabled": v[1]} if isinstance(v, tuple) else {"content": v, "disabled": False}
            for v in values]


# ------------------------------------------------------------------------------------------------ gleich oder nicht
@pytest.mark.parametrize("rtype, a, b", [
    ("TXT", RAW, DDD), ("TXT", '"a\\;b"', '"a;b"'), ("TXT", '"a\\098c"', '"abc"'), ("TXT", '"a\\"b"', '"a\\034b"'),
    ("TXT", '"a\\\\b"', '"a\\092b"'), ("SPF", '"a\\;b"', '"a;b"'), ("CAA", '0 issue "a.example\\; x=1"', '0 issue "a.example; x=1"'),
    ("HINFO", '"a\\098c" "x"', '"abc" "x"'), ("NAPTR", '10 10 "u" "x" "!a\\;b!" .', '10 10 "u" "x" "!a;b!" .'),
    ("A", "192.0.2.1", "192.0.2.1")])
def test_equal_values(rtype, a, b):
    assert value_key(rtype, a) == value_key(rtype, b)
    assert merge_equal_values(rtype, recs(a, b)) == recs(a) and merge_equal_values(rtype, recs(b, a)) == recs(b)


@pytest.mark.parametrize("rtype, a, b", [
    ("TXT", '"abc" "def"', '"abcdef"'), ("TXT", '"Abc"', '"abc"'), ("TXT", '""', '"" ""'), ("TXT", '"a\\\\;b"', '"a\\;b"'),
    ("MX", "10 Mail.example.", "10 mail.example."), ("NS", "a\\.b.example.", "a.b.example."),
    ("HTTPS", '1 . key7="/a\\098c"', '1 . key7="/abc"'), ("LUA", 'A "return \'\\097\'"', 'A "return \'a\'"')])
def test_different_values_stay(rtype, a, b):
    """PowerDNS speichert diese Paare nebeneinander (gemessen) bzw. sie bedeuten nicht sicher dasselbe."""
    assert value_key(rtype, a) != value_key(rtype, b)
    assert merge_equal_values(rtype, recs(a, b)) == recs(a, b)


def test_active_value_wins(caplog):
    with caplog.at_level(logging.WARNING):
        assert merge_equal_values("TXT", recs((RAW, True), '"x"', DDD), name=T) == recs(RAW, '"x"')
        assert merge_equal_values("TXT", recs(RAW, (DDD, True)), name=T) == recs(RAW)
        assert merge_equal_values("TXT", recs((RAW, True), (DDD, True)), name=T) == recs((RAW, True))
    assert ["bleibt aktiv" in m and T in m for m in caplog.messages] == [True, True, False]


def test_pinned_value_is_not_merged():
    assert merge_equal_values("A", recs("192.0.2.1", "192.0.2.2", "192.0.2.1"), pinned=0) == recs(
        "192.0.2.1", "192.0.2.2", "192.0.2.1")


# ------------------------------------------------------------------------------------------------ Endpunkte
# (Version, Paar): was die jeweilige Version nach einem Import nicht mehr schreiben laesst
BLOCKED = [(V49, '"abc"', '"abc"'), (V50, '"abc"', '"abc"'), (V51, RAW, DDD), (V51, '"a\\;b"', '"a;b"')]


@pytest.mark.parametrize("version, a, b", BLOCKED)
def test_rrset_with_duplicate_is_editable(panel, version, a, b):  # noqa: F811
    for step in ("create", "update", "delete", "bulk"):
        p = panel(version)
        p.add_zone(mixed_rr(T, "TXT", a, '"x"', b))
        if step == "create":
            r = p.http.post(p.url(), json=rec_body(T, "TXT", '"neu"'))
            rest = ['"neu"', '"x"']
        elif step == "update":
            r = update(p, T, "TXT", '"x"', '"y"')
            rest = ['"y"']
        elif step == "delete":
            r = delete(p, T, "TXT", '"x"')
            rest = []
        else:
            r = p.http.post(p.url("/bulk"), json={"merge": [
                {"name": T, "type": "TXT", "records": [{"content": '"neu"', "disabled": False}]}]})
            rest = ['"neu"', '"x"']
        assert r.status_code == 200, (step, r.text)
        stored = p.stored(T, "TXT")
        assert len(stored) == len(rest) + 1 and {v for v, _ in stored} >= set(rest), (step, stored)
        assert not any(disabled for _, disabled in stored)


@pytest.mark.parametrize("version, a, b", BLOCKED)
def test_disabling_the_value_disables_every_copy(panel, version, a, b):  # noqa: F811
    p = panel(version)
    p.add_zone(mixed_rr(T, "TXT", a, b))
    r = update(p, T, "TXT", b, b, disabled=True)
    assert r.status_code == 200, r.text
    ((_, disabled),) = p.stored(T, "TXT")
    assert disabled is True


def test_ttl_change_on_the_disabled_copy_keeps_the_value_active(panel):  # noqa: F811
    """Das deaktivierte Exemplar bearbeitet, ohne es umzuschalten: das aktive hat bisher geantwortet und bleibt aktiv."""
    p = panel(V51)
    p.add_zone(mixed_rr(T, "TXT", RAW, (DDD, True)))
    assert update(p, T, "TXT", DDD, DDD, disabled=True).status_code == 200
    assert [d for _, d in p.stored(T, "TXT")] == [False]


def test_changing_one_copy_keeps_the_other(panel):  # noqa: F811
    p = panel(V51)
    p.add_zone(mixed_rr(T, "TXT", '"a\\;b"', '"a;b"'))
    assert update(p, T, "TXT", '"a\\;b"', '"neu"').status_code == 200
    assert sorted(v for v, _ in p.stored(T, "TXT")) == ['"a;b"', '"neu"']


@pytest.mark.parametrize("version", [V49, V50, V51])
@pytest.mark.parametrize("order", [1, -1])
def test_disabled_copy_does_not_take_the_active_value_with_it(panel, version, order):  # noqa: F811
    """Derselbe Wert aktiv und deaktiviert (direkt in der Datenbank): das deaktivierte Exemplar loeschen oder aendern."""
    p = panel(version)
    values = ["192.0.2.1", ("192.0.2.1", True)][::order]
    p.add_zone(mixed_rr(WWW, "A", *values))
    assert delete(p, WWW, "A", "192.0.2.1").status_code == 200
    assert p.stored(WWW, "A") == [("192.0.2.1", False)]
    p.add_zone(mixed_rr(WWW, "A", *values))
    assert update(p, WWW, "A", "192.0.2.1", "192.0.2.2", disabled=True).status_code == 200
    assert sorted(p.stored(WWW, "A")) == [("192.0.2.1", False), ("192.0.2.2", True)]
    p.add_zone(mixed_rr(WWW, "A", *values))  # umgekehrt: den aktiven Wert aendern
    assert update(p, WWW, "A", "192.0.2.1", "192.0.2.2").status_code == 200
    assert sorted(p.stored(WWW, "A")) == [("192.0.2.1", True), ("192.0.2.2", False)]


@pytest.mark.parametrize("version", [V49, V50, V51])
@pytest.mark.parametrize("disabled", [False, True])
def test_editing_into_an_existing_value_is_still_refused(panel, version, disabled):  # noqa: F811
    """Ein Doppel, das erst durch die Aenderung entsteht, meldet PowerDNS wie bisher; geschrieben wird nichts."""
    p = panel(version)
    p.add_zone(mixed_rr(WWW, "A", "192.0.2.1", ("192.0.2.2", True)))
    r = update(p, WWW, "A", "192.0.2.2", "192.0.2.1", disabled=disabled)
    assert r.status_code == 422, r.text
    assert sorted(p.stored(WWW, "A")) == [("192.0.2.1", False), ("192.0.2.2", True)]


# ------------------------------------------------------------------------------------------------ Bulk, Verlauf, PTR
def test_bulk_plan_keeps_the_active_copy():
    zone = {"name": Z, "rrsets": [mixed_rr(T, "TXT", (RAW, True), DDD)]}
    ops = BulkRecordUpdate(set_ttl=[{"name": T, "type": "TXT", "ttl": 600}])
    (change,) = bulk.build_plan(Z, zone, ops, strict=True).changes
    # die Vorschau zeigt die Bereinigung als Aenderung des RRsets, nicht als Umschalten des Werts
    assert change.after["records"] == recs(DDD) and change.disabled_changed == [] and change.kept == [DDD]


def test_rollback_target_with_duplicates():
    before = {"ttl": 300, "records": recs(RAW, (DDD, True)), "comments": []}
    after = {"ttl": 300, "records": recs('"neu"'), "comments": []}
    log = entry([{"name": T, "type": "TXT", "before": before, "after": after}])
    plan, _ = record_history.plan_rollback(log, [{"name": T, "type": "TXT", "ttl": 300, "records": recs('"neu"')}])
    (rrset,) = record_history.inverse_rrsets(plan)
    assert rrset["records"] == recs(RAW)


def test_builders_do_not_change_rrsets_without_duplicates():
    zone = {"name": Z, "rrsets": [mixed_rr(WWW, "A", ("192.0.2.3", True), "192.0.2.1", "192.0.2.2")]}
    (rrset,) = fanout.update_builder(WWW, "A", "192.0.2.1", "192.0.2.9", 60, True)("ns1", zone)
    assert rrset["records"] == recs(("192.0.2.3", True), ("192.0.2.9", True), "192.0.2.2")


async def test_client_delete_record_with_duplicates(panel):  # noqa: F811
    p = panel(V51)
    p.add_zone(mixed_rr(T, "TXT", '"a\\;b"', '"x"', '"a;b"'))
    await p.ns1.delete_record(Z, T, "TXT", '"x"')
    assert len(p.stored(T, "TXT")) == 1


async def test_acme_with_duplicate_values(panel):  # noqa: F811
    name, values = "_acme-challenge.example.com.", ('"alt"', '"alt"', '"weg"')
    p = panel(V51)
    p.add_zone(mixed_rr(name, "TXT", *values))
    db = FakeDB([server_config("ns1")])
    result = await acme.present_challenge(db, fqdn="example.com", validation="neu", allowed_zones=[Z])
    assert result["servers"] == [{"server": "ns1", "ok": True, "values": 3}]
    assert sorted(v for v, _ in p.stored(name, "TXT")) == ['"alt"', '"neu"', '"weg"']
    p.add_zone(mixed_rr(name, "TXT", *values))
    result = await acme.cleanup_challenge(db, fqdn="example.com", validation="weg", allowed_zones=[Z])
    assert result["servers"] == [{"server": "ns1", "ok": True, "values": 1}]
