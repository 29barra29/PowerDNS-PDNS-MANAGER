"""Gleichzeitige Aenderungen am selben RRset: kein Wert geht verloren (``services/zone_lock.py``)."""
from __future__ import annotations

import asyncio
import logging

import pytest

from fakes.pdns import FakeDB, FakePowerDNSClient, make_zone, rr, server_config
from app.services import acme, fanout, zone_lock
from app.services.pdns_client import pdns_manager

Z = "example.com."
WWW = "www.example.com."
CHALLENGE = "_acme-challenge.www.example.com."


class SlowClient(FakePowerDNSClient):
    """Gibt vor jedem Schreiben den Event-Loop frei, wie ein echter Server zwischen GET und PATCH."""

    async def update_records(self, *args, **kwargs):
        await asyncio.sleep(0.01)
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
