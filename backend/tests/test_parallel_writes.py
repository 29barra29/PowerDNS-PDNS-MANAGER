"""Gleichzeitige Aenderungen am selben RRset: kein Wert geht verloren (``services/zone_lock.py``)."""
from __future__ import annotations

import asyncio
import logging

import pytest
from fastapi import HTTPException

from fakes.pdns import FakeDB, FakePowerDNSClient, make_zone, rr, server_config
from test_ptr_service import HOST, REV, World, ptr_name, rm_op, set_op
from test_rollback import UPDATE_CHANGE, HistoryDB, _rollback, admin, audit, entry, events  # noqa: F401 - Fixtures
from app.services import acme, dnssec_service, fanout, zone_index, zone_lock
from app.services.pdns_client import pdns_manager

Z = "example.com."
WWW = "www.example.com."
CHALLENGE = "_acme-challenge.www.example.com."


class SlowClient(FakePowerDNSClient):
    """Gibt vor jedem Schreiben den Event-Loop frei, wie ein echter Server zwischen GET und PATCH."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.delays = []  # Wartezeit der naechsten Schreibzugriffe, danach 10 ms

    async def update_records(self, *args, **kwargs):
        await asyncio.sleep(self.delays.pop(0) if self.delays else 0.01)
        return await super().update_records(*args, **kwargs)


@pytest.fixture
def servers(monkeypatch):
    out = [SlowClient("ns1", version="4.9.21"), SlowClient("ns2", version="5.1.8")]
    for s in out:
        s.add_zone(make_zone(Z, [rr(Z, "SOA", "ns1.example.com. h.example.com. 1 10800 3600 604800 3600")]))
    monkeypatch.setattr(pdns_manager, "clients", {s.name: s for s in out})
    monkeypatch.setattr(fanout, "REREAD_DELAY", 0)
    return out


def apply(servers, builder, name=WWW, rtype="A"):
    return fanout.apply_rrsets(None, "ns1", Z, build=builder, targets=[(s.name, s) for s in servers],
                               read_rrset=(name, rtype))


async def test_parallel_creates_keep_every_value(servers):
    values = [f"192.0.2.{i}" for i in range(1, 6)]
    fans = await asyncio.gather(*(apply(servers, fanout.create_builder(WWW, "A", 300, [{"content": v}]))
                                  for v in values))
    assert all(f.results == {"ns1": "saved", "ns2": "saved"} for f in fans)
    for s in servers:
        assert sorted(s.values(Z, WWW, "A")) == values, s.name


async def test_parallel_updates_keep_every_value(servers):
    await apply(servers, fanout.create_builder(WWW, "A", 300, [{"content": "192.0.2.1"}, {"content": "192.0.2.2"}]))
    fans = await asyncio.gather(*(apply(servers, fanout.update_builder(WWW, "A", f"192.0.2.{i}", f"198.51.100.{i}", 300))
                                  for i in (1, 2)))
    assert all(f.primary_success for f in fans)
    for s in servers:
        assert sorted(s.values(Z, WWW, "A")) == ["198.51.100.1", "198.51.100.2"], s.name


async def test_blocked_zone_is_written_after_the_wait(servers, monkeypatch, caplog):
    """Haengt eine Aenderung an einem Server, laufen die anderen nach ``LOCK_WAIT`` weiter."""
    monkeypatch.setattr(zone_lock, "LOCK_WAIT", 0.05)
    async with zone_lock.zone_write_lock("ns1", "EXAMPLE.com"):
        with caplog.at_level(logging.WARNING, logger=zone_lock.__name__):
            fan = await asyncio.wait_for(
                apply(servers, fanout.create_builder(WWW, "A", 300, [{"content": "192.0.2.1"}])), 5)
    assert fan.results == {"ns1": "saved", "ns2": "saved"}
    assert "ohne Sperre" in caplog.text
    async with zone_lock.zone_write_lock("ns1", Z):  # die eigene Sperre ist wieder frei
        pass


async def test_long_queue_keeps_every_value(servers, monkeypatch, caplog):
    """Die Schlange dauert laenger als ``LOCK_WAIT``, rueckt aber vor: niemand schreibt ohne Sperre."""
    monkeypatch.setattr(zone_lock, "LOCK_WAIT", 0.05)
    ns1 = servers[0]
    read = ns1.get_rrsets

    async def slow(*args, **kwargs):
        await asyncio.sleep(0.02)
        return await read(*args, **kwargs)

    monkeypatch.setattr(ns1, "get_rrsets", slow)
    values = [f"192.0.2.{n}" for n in range(1, 21)]
    with caplog.at_level(logging.WARNING, logger=zone_lock.__name__):
        await asyncio.gather(*(
            apply(servers[:1], fanout.create_builder(WWW, "A", 300, [{"content": v}])) for v in values))
    assert set(values) <= set(ns1.values(Z, WWW, "A")) and "ohne Sperre" not in caplog.text


async def test_cancelled_waiter_leaves_the_queue_intact():
    order = []

    async def work(n):
        async with zone_lock.zone_write_lock("ns1", Z):
            order.append(n)

    async with zone_lock.zone_write_lock("ns1", Z) as held:
        tasks = [asyncio.create_task(work(n)) for n in range(3)]
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        tasks[0].cancel()
        held.release()
        tasks[1].cancel()  # moeglicherweise schon an der Reihe
        await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), 5)
    assert order == [2]
    async with asyncio.timeout(5), zone_lock.zone_write_lock("ns1", Z):
        pass


async def test_acme_domain_and_wildcard_at_the_same_time(servers):
    db = FakeDB([server_config("ns1"), server_config("ns2")])
    kw = {"fqdn": "www.example.com", "allowed_zones": [Z]}
    values = ["basis", "wildcard"]
    await asyncio.gather(*(acme.present_challenge(db, validation=v, **kw) for v in values))
    for s in servers:
        assert sorted(s.values(Z, CHALLENGE, "TXT")) == ['"basis"', '"wildcard"'], s.name
    await asyncio.gather(*(acme.cleanup_challenge(db, validation=v, **kw) for v in values))
    for s in servers:
        assert s.rrset(Z, CHALLENGE, "TXT") is None, s.name


async def test_acme_leaves_disabled_values_disabled(servers):
    old = rr(CHALLENGE, "TXT", '"alt"')
    old["records"][0]["disabled"] = True
    for s in servers:
        s.add_zone(make_zone(Z, [rr(Z, "SOA", "ns1.example.com. h.example.com. 1 10800 3600 604800 3600"), old]))
    db = FakeDB([server_config("ns1"), server_config("ns2")])
    kw = {"fqdn": "www.example.com", "validation": "neu", "allowed_zones": [Z]}

    def stored(s):
        return {r["content"]: r["disabled"] for r in s.rrset(Z, CHALLENGE, "TXT")["records"]}

    res = await acme.present_challenge(db, **kw)
    assert [s["values"] for s in res["servers"]] == [2, 2]
    assert all(stored(s) == {'"alt"': True, '"neu"': False} for s in servers)
    await acme.cleanup_challenge(db, **kw)
    assert all(stored(s) == {'"alt"': True} for s in servers)
    res = await acme.cleanup_challenge(db, fqdn="nichts.example.com", validation="x", allowed_zones=[Z])
    assert all(s == {"server": s["server"], "ok": True, "noop": True} for s in res["servers"])


async def test_acme_writes_a_value_stored_twice_only_once(servers):
    """PowerDNS lehnt ein RRset mit doppeltem Wert ab (422): der Bestand wird zusammengefasst, aktiv gewinnt."""
    old = rr(CHALLENGE, "TXT", '"alt"')
    old["records"] = [{"content": '"alt"', "disabled": True}, {"content": '"alt"', "disabled": False}]
    for s in servers:
        s.add_zone(make_zone(Z, [rr(Z, "SOA", "ns1.example.com. h.example.com. 1 10800 3600 604800 3600"), old]))
    db = FakeDB([server_config("ns1"), server_config("ns2")])
    kw = {"fqdn": "www.example.com", "validation": "neu", "allowed_zones": [Z]}
    await acme.present_challenge(db, **kw)
    for s in servers:
        assert [(r["content"], r["disabled"]) for r in s.rrset(Z, CHALLENGE, "TXT")["records"]] == [
            ('"alt"', False), ('"neu"', False)], s.name
    await acme.cleanup_challenge(db, **kw)
    for s in servers:
        assert s.values(Z, CHALLENGE, "TXT") == ['"alt"'], s.name


# ------------------------------------------------------------------------------------------------ Lesen beim Aufrufer
# Rollback, PTR-Pflege und SOA-Serial lesen den Bestand selbst; DynDNS ersetzt das ganze RRset (Betriebsart A).
def add(servers, value, name=WWW, rtype="A", zone=Z, primary="ns1"):
    return fanout.apply_rrsets(None, primary, zone, build=fanout.create_builder(name, rtype, 300, [{"content": value}]),
                               targets=[(s.name, s) for s in servers], read_rrset=(name, rtype))


@pytest.mark.parametrize("rollback_first", [True, False])
async def test_rollback_and_new_value_at_the_same_time(servers, admin, audit, events, rollback_first):  # noqa: F811
    """Frueher ging der neue Wert verloren (beide Anfragen meldeten ``saved``) oder das Zuruecksetzen."""
    for s in servers:
        s.zone(Z)["rrsets"].append(rr(WWW, "A", "192.0.2.2"))
    calls = [_rollback(HistoryDB([entry([UPDATE_CHANGE])]), admin), add(servers, "192.0.2.9")]
    res = await asyncio.gather(*(calls if rollback_first else calls[::-1]), return_exceptions=True)
    back = res[0 if rollback_first else 1]
    if rollback_first:
        assert back.details["primary_outcome"] == "ok"
        expected = ["192.0.2.1", "192.0.2.9"]
    else:
        assert isinstance(back, HTTPException) and back.status_code == 409
        expected = ["192.0.2.2", "192.0.2.9"]
    for s in servers:
        assert s.values(Z, WWW, "A") == expected, s.name


async def test_whole_rrset_is_not_replaced_by_the_old_state(servers):
    """DynDNS schreibt die neue Adresse, waehrend jemand am selben Namen einen Wert ergaenzt."""
    await add(servers, "192.0.2.1")
    for s in servers:
        s.delays = [0.05]
    new = [{"name": WWW, "type": "A", "ttl": 60, "changetype": "REPLACE",
            "records": [{"content": "198.51.100.7", "disabled": False}]}]
    await asyncio.gather(add(servers, "192.0.2.9"),
                         fanout.apply_rrsets(None, "ns1", Z, new, targets=[(s.name, s) for s in servers], info={}))
    for s in servers:
        assert s.values(Z, WWW, "A") == ["198.51.100.7"], s.name


@pytest.fixture
def reverse(servers, monkeypatch):
    zone_index.invalidate()
    for s in servers:
        s.add_zone(make_zone(REV, [rr(ptr_name(20), "PTR", "a.example.com.", "b.example.com.")]))
    monkeypatch.setattr(pdns_manager, "unloaded", {})
    yield World(monkeypatch, None)
    zone_index.invalidate()


async def test_ptr_does_not_overwrite_a_ptr_created_at_the_same_time(servers, reverse):
    """Zwei Namen mit derselben Adresse und ein PTR von Hand: der erste gewinnt, fremde PTRs bleiben stehen."""
    first, (second,) = await asyncio.gather(add(servers, "von-hand.example.com.", ptr_name(10), "PTR", REV),
                                            reverse.sync([set_op(10)]))
    assert first.primary_success and (second["action"], second["reason"]) == ("skipped", "conflict")
    for s in servers:
        assert s.values(REV, ptr_name(10), "PTR") == ["von-hand.example.com."], s.name


async def test_ptrs_removed_at_the_same_time(servers, reverse):
    res = await asyncio.gather(*(reverse.sync([rm_op(20, target)]) for target in ("a.example.com.", "b.example.com.")))
    assert [r["action"] for (r,) in res] == ["removed", "removed"]
    for s in servers:
        assert s.rrset(REV, ptr_name(20), "PTR") is None, s.name


async def test_opposite_primaries_do_not_wait_for_each_other(servers, reverse, caplog):
    """Dieselbe Reverse-Zone ueber verschiedene Server: keine Sperre halten, waehrend man auf eine andere wartet."""
    with caplog.at_level(logging.WARNING, logger=zone_lock.__name__):
        res = await asyncio.wait_for(asyncio.gather(
            *(reverse.sync([set_op(n)], preferred_server=srv) for n, srv in ((11, "ns1"), (12, "ns2")))), 5)
    assert [r["fanout"] for (r,) in res] == [{"ns1": "saved", "ns2": "saved"}] * 2
    assert "ohne Sperre" not in caplog.text
    for s in servers:
        assert s.values(REV, ptr_name(11), "PTR") == s.values(REV, ptr_name(12), "PTR") == [HOST], s.name


async def test_soa_serial_keeps_a_change_of_the_soa(servers, monkeypatch):
    async def no_audit(*args, **kwargs):
        return None

    monkeypatch.setattr(dnssec_service, "write_audit", no_audit)
    ns1 = servers[0]
    old = ns1.values(Z, Z, "SOA")[0]
    edited = old.replace("3600 604800", "1800 604800")
    fan, out = await asyncio.gather(
        apply(servers[:1], fanout.update_builder(Z, "SOA", old, edited, 300), Z, "SOA"),
        dnssec_service.after_key_change(None, ns1, Z, bump_serial=True, user=None, trigger="TEST", kind="Master"))
    assert fan.primary_success and out["serial_bumped"] is True
    assert " 1800 604800" in ns1.values(Z, Z, "SOA")[0] and not ns1.values(Z, Z, "SOA")[0].startswith(old[:35])


async def test_no_lock_stays_behind(servers, reverse):
    """Abgebrochene und gescheiterte Anfragen geben die Sperre frei; ohne Wartende bleibt kein Eintrag stehen."""
    task = asyncio.create_task(add(servers, "192.0.2.1"))
    waiting = asyncio.create_task(add(servers, "192.0.2.2"))
    await asyncio.sleep(0)
    for t in (waiting, task):
        t.cancel()
    await asyncio.gather(task, waiting, return_exceptions=True)
    with pytest.raises(RuntimeError):
        async with zone_lock.zone_write_lock("ns1", Z) as lock:
            lock.release()
            raise RuntimeError
    await asyncio.wait_for(add(servers, "192.0.2.3"), 5)
    assert all("192.0.2.3" in s.values(Z, WWW, "A") for s in servers)
    del task, waiting, lock
    assert list(zone_lock._locks) == []
