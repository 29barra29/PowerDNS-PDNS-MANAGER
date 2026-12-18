"""SOA-Hostmaster-Reparatur gegen MariaDB (``requires_db``, Fixture ``fresh_db``; 3.0.1).

PowerDNS ist ein In-Memory-Fake (``tests/fakes/pdns.py``), Audit, Webhook-Outbox, Zonenvorlagen und Zonenrechte
laufen gegen eine echte Datenbank:

- Erkennung ueber die Nameserver einer echten Zonenvorlage (``rname_is_configured_ns``),
- Reparatur ueber den Router mit echtem ``write_audit``/``enqueue_event``: der Eintrag steht im Zonenverlauf
  (``UPDATE``/``record``, SOA vorher/nachher, ``source: "soa_repair"``) und ist nicht zuruecksetzbar
  (``only_excluded_records``, SOA ist vom Rollback ausgenommen),
- Lese-Recht (``UserZoneAccess.permission = "read"``) darf pruefen, aber nicht reparieren.
"""
from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from dbutil import requires_db
from fakes.pdns import fake_pdns, make_zone, rr  # noqa: F401 - Fixture
from app.services import fanout

pytestmark = requires_db

NS = ("ns1.example.com.", "ns2.example.com.")


def _list_kwargs(**kw):
    base = dict(limit=50, offset=0, action=None, resource_type=None, record_type=None, name=None, q=None,
                user_id=None, status_filter=None, date_from=None, date_to=None)
    base.update(kw)
    return base


async def _setup(prefix: str):
    """Admin, Lese-Benutzer mit Zonenrecht ``read`` und eine Zonenvorlage mit einem weiteren Nameserver."""
    from app.core.database import async_session
    from app.models.models import User, UserZoneAccess, ZoneTemplate

    zone = f"{prefix}.example."
    async with async_session() as s:
        admin = User(username=f"{prefix}-admin", hashed_password="x", role="admin", is_active=True)
        reader = User(username=f"{prefix}-reader", hashed_password="x", role="user", is_active=True)
        s.add_all([admin, reader])
        await s.flush()
        s.add(UserZoneAccess(user_id=reader.id, zone_name=zone, permission="read"))
        s.add(ZoneTemplate(name=f"{prefix}-tpl", description="t",
                           records={"nameservers": ["ns1.example.com.", "NS5.example.net"], "kind": "Native",
                                    "records": [], "is_default": False}))
        await s.commit()
        return zone, admin.id, reader.id


async def _user(user_id):
    from app.core.database import async_session
    from app.models.models import User

    async with async_session() as s:
        return (await s.execute(select(User).where(User.id == user_id))).scalar_one()


async def test_repair_is_audited_in_zone_history(fresh_db, fake_pdns, monkeypatch):
    from app.core.database import async_session
    from app.models.models import AuditLog
    from app.routers import history
    from app.routers import soa_repair as router
    from app.services import soa_repair as svc

    monkeypatch.setattr(fanout, "REREAD_DELAY", 0)
    zone, admin_id, reader_id = await _setup("soa" + uuid.uuid4().hex[:6])
    wrong = "ns1.example.com. ns5.example.net. 2026100501 10800 3600 604800 3600"
    fake_pdns.ns1.add_zone(make_zone(zone, [rr(zone, "SOA", wrong), rr(zone, "NS", *NS)]))
    admin = await _user(admin_id)
    reader = await _user(reader_id)

    # Erkennung ueber die echte Zonenvorlage; Lese-Benutzer darf pruefen ...
    async with async_session() as db:
        res = await router.check_zone_soa("ns1", zone, db, reader)
    assert (res.ok, res.reason, res.current_rname) == (False, svc.REASON_CONFIGURED_NS, "ns5.example.net.")
    # ... aber nicht reparieren
    async with async_session() as db:
        with pytest.raises(HTTPException) as e:
            await router.repair_zone_soa("ns1", zone, db, None, reader)
    assert e.value.status_code == 403 and fake_pdns.ns1.patches == []

    async with async_session() as db:
        out = await router.repair_zone_soa("ns1", zone, db, None, admin)
        await db.commit()
    assert out.status == "repaired" and out.new_rname == f"hostmaster.{zone}"
    assert fake_pdns.ns1.values(zone, zone, "SOA") == [wrong.replace("ns5.example.net.", f"hostmaster.{zone}")]

    async with async_session() as db:
        rows = (await db.execute(select(AuditLog).where(AuditLog.zone_name == zone))).scalars().all()
    (log,) = rows
    assert (log.action, log.resource_type, log.resource_name, log.server_name, log.status, log.user_id) == (
        "UPDATE", "record", zone, "ns1", "success", admin_id)
    assert log.details["source"] == "soa_repair" and log.details["version"] == 2

    async with async_session() as db:
        hist = await history.list_zone_history("ns1", zone, db, current_user=admin, **_list_kwargs())
    (entry,) = hist["entries"]
    assert entry["action"] == "UPDATE" and entry["changes"][0]["type"] == "SOA"
    assert entry["changes"][0]["before"]["records"][0]["content"] == wrong
    assert entry["can_rollback"] is False and entry["rollback_blocked_reason"] == "only_excluded_records"

    # Lese-Benutzer sieht den Eintrag (oeffentliche Details) ohne Rollback
    async with async_session() as db:
        hist = await history.list_zone_history("ns1", zone, db, current_user=reader, **_list_kwargs())
    (entry,) = hist["entries"]
    assert entry["details"]["source"] == "soa_repair" and entry["can_rollback"] is False

    async with async_session() as db:
        prev = await history.rollback_preview("ns1", zone, log.id, db, current_user=admin)
    assert prev["rollbackable"] is False and prev["blocked_reason"] == "only_excluded_records"

    # zweiter Aufruf: nichts zu tun, kein weiterer Audit-Eintrag
    async with async_session() as db:
        with pytest.raises(HTTPException) as e:
            await router.repair_zone_soa("ns1", zone, db, None, admin)
        await db.commit()
    assert e.value.status_code == 409 and e.value.detail["code"] == svc.CODE_NOTHING_TO_DO
    async with async_session() as db:
        count = len((await db.execute(select(AuditLog.id).where(AuditLog.zone_name == zone))).all())
    assert count == 1


async def test_scan_and_bulk_with_real_db(fresh_db, fake_pdns, monkeypatch):
    from app.core.database import async_session
    from app.models.models import AuditLog
    from app.routers import soa_repair as router
    from app.schemas.soa_repair import SoaBulkItem, SoaBulkRequest

    monkeypatch.setattr(fanout, "REREAD_DELAY", 0)
    prefix = "sb" + uuid.uuid4().hex[:6]
    zone, admin_id, _ = await _setup(prefix)
    ok_zone = f"ok-{prefix}.example."
    fake_pdns.ns1.add_zone(make_zone(zone, [rr(zone, "SOA", "ns1.example.com. ns2.example.com. 5 1 2 3 4"),
                                            rr(zone, "NS", *NS)]))
    fake_pdns.ns1.add_zone(make_zone(ok_zone, [rr(ok_zone, "SOA", f"ns1.example.com. admin.{ok_zone} 5 1 2 3 4"),
                                               rr(ok_zone, "NS", *NS)]))
    admin = await _user(admin_id)

    async with async_session() as db:
        scan = await router.scan_soa_hostmaster(db, admin)
    assert [z["zone"] for z in scan["zones"]] == [zone] and scan["checked"] == 2

    body = SoaBulkRequest(zones=[SoaBulkItem(server="ns1", zone=zone, expected_rname="ns2.example.com."),
                                 SoaBulkItem(server="ns1", zone=ok_zone)])
    async with async_session() as db:
        res = await router.repair_soa_hostmaster_bulk(body, db, admin)
        await db.commit()
    assert [(r.zone, r.status) for r in res.results] == [(zone, "repaired"), (ok_zone, "unchanged")]
    async with async_session() as db:
        logs = (await db.execute(select(AuditLog).where(AuditLog.zone_name.in_([zone, ok_zone])))).scalars().all()
    assert [(log.zone_name, log.action, log.status) for log in logs] == [(zone, "UPDATE", "success")]
