"""SOA-Hostmaster-Reparatur (3.0.1): Pruefen und Korrigieren eines falschen SOA-RNAME aus 2.2.0 bis 2.4.1.

Eigener Router (Bauplan B.13: ``ROUTER_ORDER = 57``, Prefix ``/zones``), eingebunden vor ``routers/zones.py``
(Ordnung 60), damit keine generische Zonenroute die Pfade verdeckt. Logik in ``services/soa_repair.py``.

Zone (``get_current_user`` + ``assert_zone_access``, Panel-Tokens mit Zonen-Scope erlaubt):

- ``GET  /zones/{server_name}/{zone_id:path}/soa-check``  – Lesezugriff genuegt, kein Audit.
- ``POST /zones/{server_name}/{zone_id:path}/soa-repair`` – Schreibrecht wie beim Record-Editor (Lese-Rolle und
  Lese-Token -> 403), Fan-out auf alle schreibbaren Server, Audit ``UPDATE`` (record, ``source: "soa_repair"``),
  Webhook ``record.updated``. Optionaler Body ``{"expected_rname": "..."}``; 409 bei "nichts zu tun" bzw. bei
  zwischenzeitlich geaendertem SOA (``detail = {"message", "code"}``).

Admin (``get_admin_user``; Panel-Tokens nur mit ``allow_admin`` und nur fuer Zonen im Scope):

- ``GET  /zones/maintenance/soa-check``  – alle Zonen mit falschem Hostmaster (begrenzt, siehe Service).
- ``POST /zones/maintenance/soa-repair`` – gegebene Liste (hoechstens ``MAX_BULK_ZONES`` = 25 Zonen je Anfrage)
  nacheinander reparieren, Ergebnis je Zone, ein Fehler bricht den Lauf nicht ab. Groessere Mengen teilt die
  Oberflaeche in Bloecke, damit keine Anfrage in den Timeout eines Reverse-Proxys laeuft.
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from app.core.auth import (
    assert_token_scope,
    assert_zone_access,
    effective_zone_filter,
    get_admin_user,
    get_current_user,
)
from app.core.database import DbRead, DbWrite
from app.core.names import normalize_zone_name
from app.i18n import M
from app.models.models import User
from app.schemas.soa_repair import (
    SoaBulkRequest,
    SoaBulkResponse,
    SoaCheckResponse,
    SoaRepairRequest,
    SoaRepairResult,
    SoaScanResponse,
)
from app.services import soa_repair as svc

logger = logging.getLogger(__name__)

ROUTER_ORDER = 57

router = APIRouter(prefix="/zones", tags=["SOA-Reparatur"])

MSG_BULK_INTERNAL = M("Interner Fehler bei der Reparatur – Details im Server-Log.")


def _http_error(exc: svc.SoaRepairError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail={"message": exc.message, "code": exc.code})


def _repaired(outcome: svc.RepairOutcome) -> SoaRepairResult:
    return SoaRepairResult(zone=outcome.zone, server=outcome.server, status="repaired", message=outcome.message,
                           old_rname=outcome.old_rname, new_rname=outcome.new_rname, fanout=outcome.fanout)


# --- Admin: Uebersicht und Sammel-Reparatur (vor den {zone_id:path}-Routen deklariert) ------------------------
@router.get("/maintenance/soa-check", response_model=SoaScanResponse)
async def scan_soa_hostmaster(
    db: DbRead,
    admin: User = Depends(get_admin_user),
):
    """Alle Zonen mit falschem SOA-Hostmaster (bei Panel-Tokens nur Zonen im Scope)."""
    allowed = await effective_zone_filter(db, admin)
    return await svc.scan_zones(db, allowed_zones=allowed)


@router.post("/maintenance/soa-repair", response_model=SoaBulkResponse)
async def repair_soa_hostmaster_bulk(
    body: SoaBulkRequest,
    db: DbWrite,
    admin: User = Depends(get_admin_user),
):
    """Gegebene Zonen nacheinander reparieren; Ergebnis je Zone (``repaired``/``unchanged``/``error``)."""
    known = await svc.configured_nameservers(db)
    results: list[SoaRepairResult] = []
    seen: set[tuple[str, str]] = set()
    for item in body.zones:
        zone_norm = normalize_zone_name(item.zone)
        key = (item.server, zone_norm)
        if key in seen:
            continue
        seen.add(key)
        base = {"zone": zone_norm, "server": item.server}
        try:
            assert_token_scope(item.zone, write=True)
            outcome = await svc.repair_zone(db, admin, item.server, item.zone, expected_rname=item.expected_rname,
                                            known=known)
            results.append(_repaired(outcome))
        except svc.SoaRepairError as exc:
            status = "unchanged" if exc.code == svc.CODE_NOTHING_TO_DO else "error"
            results.append(SoaRepairResult(**base, status=status, message=exc.message, code=exc.code,
                                           status_code=exc.status_code))
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
            results.append(SoaRepairResult(**base, status="error", message=detail, status_code=exc.status_code))
        except Exception as exc:  # noqa: BLE001 - eine Zone darf den Lauf nicht abbrechen
            logger.exception("SOA-Reparatur %s auf %s fehlgeschlagen: %s", zone_norm, item.server,
                             type(exc).__name__)
            results.append(SoaRepairResult(**base, status="error", message=MSG_BULK_INTERNAL, status_code=500))
    return SoaBulkResponse(
        results=results,
        repaired=sum(1 for r in results if r.status == "repaired"),
        unchanged=sum(1 for r in results if r.status == "unchanged"),
        failed=sum(1 for r in results if r.status == "error"),
    )


# --- Zone ------------------------------------------------------------------------------------------------------
@router.get("/{server_name}/{zone_id:path}/soa-check", response_model=SoaCheckResponse)
async def check_zone_soa(
    server_name: str,
    zone_id: str,
    db: DbRead,
    current_user: User = Depends(get_current_user),
):
    """Zeigt der SOA-Hostmaster (RNAME) auf einen Nameserver? Mit Vorschlag ``hostmaster.<zone>.``."""
    await assert_zone_access(db, current_user, zone_id)
    try:
        result = await svc.check_zone(db, server_name, zone_id)
    except svc.SoaRepairError as exc:
        raise _http_error(exc) from None
    return SoaCheckResponse(server=server_name, **result.to_dict())


@router.post("/{server_name}/{zone_id:path}/soa-repair", response_model=SoaRepairResult)
async def repair_zone_soa(
    server_name: str,
    zone_id: str,
    db: DbWrite,
    body: Optional[SoaRepairRequest] = None,
    current_user: User = Depends(get_current_user),
):
    """Setzt nur das RNAME des SOA auf ``hostmaster.<zone>.`` (alle schreibbaren Server mit der Zone)."""
    await assert_zone_access(db, current_user, zone_id, write=True)
    expected = body.expected_rname if body is not None else None
    try:
        outcome = await svc.repair_zone(db, current_user, server_name, zone_id, expected_rname=expected)
    except svc.SoaRepairError as exc:
        raise _http_error(exc) from None
    return _repaired(outcome)
