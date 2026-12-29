"""``Msg`` gegen eine echte MariaDB (aiomysql): gespeichert wird immer der deutsche Text (Gate ``requires_db``)."""
from __future__ import annotations

import asyncio

from dbutil import requires_db

pytestmark = requires_db


def test_message_is_stored_as_german_text(fresh_db):
    from sqlalchemy import select, text

    from app.core.database import async_session
    from app.i18n import M, N, join, use_language
    from app.models.models import AuditLog
    from app.services.audit import write_audit, write_audit_detached

    name = "o'x\\y\";%s"
    msg = M("Zone '{zone}' fehlt", zone=name)
    german = f"Zone '{name}' fehlt"
    nested = N("error: {detail}", detail=msg)
    both = join("; ", [msg, M("Zeitüberschreitung")])

    async def run():
        with use_language("hu"):  # wie in einer Anfrage mit X-UI-Language
            async with async_session() as db:
                row = await write_audit(db, "UPDATE", "zone", M("Benutzer nicht gefunden"),
                                        details={"message": msg, "fanout": {"ns1": nested}, "all": [both]})
                ok_id = row.id
                await db.commit()
            err_id = await write_audit_detached("UPDATE", "zone", "a.example.", error_message=msg)
            async with async_session() as db:
                ok, err = await db.get(AuditLog, ok_id), await db.get(AuditLog, err_id)
                # auch als Parameter in SQL und im Vergleich
                hits = (await db.execute(select(AuditLog.id).where(AuditLog.error_message == msg))).scalars().all()
                raw = await db.scalar(text("SELECT CONCAT('', :m)"), {"m": msg})
                return ok.resource_name, ok.details, err.error_message, hits == [err_id], raw

    resource, details, error, found, raw = asyncio.run(run())
    assert resource == "Benutzer nicht gefunden"
    assert details["message"] == german and details["fanout"] == {"ns1": f"error: {german}"}
    assert details["all"] == [f"{german}; Zeitüberschreitung"]
    assert error == german and found and raw == german
    assert type(error) is str
