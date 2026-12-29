"""API routes for zone management.

Zonen anlegen/loeschen/importieren sind Admin-Funktionen (``get_admin_user``, Token nur mit ``allow_admin``)
und pruefen zusaetzlich den Zonen-Scope eines Panel-Tokens (``assert_token_scope``, F14 5.6). Erfolgs-Audits
laufen in der Request-Session (``DbWrite``: Commit vor der Antwort), Webhook-Ereignisse ueber die Outbox
(``await enqueue_event``), danach wird der Zonen-Index fuer DynDNS/PTR verworfen (``zone_index.invalidate``).

NOTIFY und Export (F2) werden auditiert (``ZONE_NOTIFY``, ``ZONE_EXPORT``); PowerDNS-Fehler kommen als lesbare,
deutsche Texte zurueck. Nach dem Anlegen setzt ``_update_zone_soa`` nur mname/rname des SOA (F0, [D13]).

DNSSEC beim Anlegen (F4 5.7, Plan [F7]): ``dnssec_service.enable_dnssec_on_new_zone`` nur auf dem **ersten** Server,
auf dem die Zone tatsaechlich angelegt wurde (``created``). Weitere angelegte Server haben eine eigene Datenbank und
bekommen ``created; dnssec-skipped`` (keine abweichenden Schluessel je Server); bei ``synced`` (409, gemeinsame
Datenbank) passiert nichts. Scheitert DNSSEC, bleibt die Zone angelegt: ``created; dnssec-error: <text>``.

LUA beim Import (F15 3.6/5.8): Die Vorschau versteht LUA-/ALIAS-Zeilen (``zone_import_diff``) und meldet
``lua_count``/``lua_issues`` sowie ``lua_policy``/``lua_blocked``/``lua_blocked_lines``. Bei Policy ``disabled``
lehnt ``import_zone`` Dateien mit LUA-Records vor jedem PowerDNS-Zugriff mit 403 ab (Fehler-Audit ``IMPORT`` mit
``lua_count`` und ``lines``); geprueft wird konservativ aus PowerDNS-Sicht (``zone_import_diff.lua_gate_lines``).
"""
import asyncio
import logging
import re
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import delete as sql_delete

from app.core.auth import (
    _normalize_zone_name,
    assert_token_scope,
    assert_zone_access,
    effective_zone_filter,
    get_admin_user,
    get_current_user,
    is_effective_admin,
)
from app.core.database import DbRead, DbWrite
from app.i18n import M, N, join
from app.services import dnssec_service, fanout, zone_index
from app.services.audit import write_audit
from app.services.pdns_client import (
    CODE_RECORD_UNREADABLE,
    PDNS_LOG_HINT,
    PowerDNSAPIError,
    pdns_http_error,
    pdns_manager,
    zone_read_error,
)
from app.schemas.dns import (
    ZoneCreate, ZoneUpdate, ZoneResponse, ZoneListResponse,
    ZoneImport, MessageResponse,
)
from app.schemas.dnssec import DNSSECEnable
from app.models.models import AuditLog, User, UserZoneAccess, ServerConfig

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/zones", tags=["Zones"])


async def _log_action(
    db: AsyncSession, action: str, resource_name: str,
    server_name: str = None, details: dict = None,
    status: str = "success", error_message: str = None,
    user_id: int = None,
) -> Optional[AuditLog]:
    """Audit-Eintrag (resource_type ``zone``, ``zone_name`` = Zone) ueber ``write_audit``.

    Erfolg: Eintrag in der Request-Session (Rueckgabe mit ``id``); Fehler: eigene Session
    (``write_audit_detached``), Rueckgabe ``None``.
    """
    return await write_audit(
        db, action, "zone", resource_name, user_id=user_id, details=details, status=status,
        error_message=error_message, server_name=server_name, zone_name=resource_name,
    )


_ZONE_EXISTS_RE = re.compile(r"(?:domain|zone)\b.*\balready exists|conflict\b", re.I | re.S)


def _zone_already_exists(exc: PowerDNSAPIError) -> bool:
    """Hat der Server die Zone schon? (409, bei alten Versionen 422 ``Domain '…' already exists``)

    Nur am Anfang der Meldung: PowerDNS wiederholt beim Import den abgelehnten Inhalt im Text (vgl. F6).
    """
    return exc.status_code == 409 or (exc.status_code < 500 and bool(_ZONE_EXISTS_RE.match(exc.pdns_message)))


@router.get("/{server_name}", response_model=ZoneListResponse)
async def list_zones(
    server_name: str,
    db: DbRead,
    current_user: User = Depends(get_current_user),
):
    """List zones on a server. Sichtbar: Zonenrechte des Benutzers, bei Panel-Token geschnitten mit dem Scope."""
    try:
        client = pdns_manager.get_client(server_name)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    allowed_zones = await effective_zone_filter(db, current_user)

    try:
        zones_data = await client.list_zones()
        zones = []
        for z in zones_data:
            zone_name = z.get("name", "")

            if allowed_zones is not None and _normalize_zone_name(zone_name) not in allowed_zones:
                continue

            zones.append(ZoneResponse(
                id=z.get("id", zone_name),
                name=zone_name,
                kind=z.get("kind", ""),
                serial=z.get("serial", 0),
                edited_serial=z.get("edited_serial"),
                notified_serial=z.get("notified_serial"),
                dnssec=z.get("dnssec", False),
                account=z.get("account"),
                last_check=z.get("last_check"),
                masters=z.get("masters", []),
            ))
        return ZoneListResponse(server=server_name, zones=zones)
    except PowerDNSAPIError as e:
        raise pdns_http_error(e)


@router.get("/{server_name}/{zone_id:path}/detail")
async def get_zone(
    server_name: str,
    zone_id: str,
    db: DbRead,
    current_user: User = Depends(get_current_user),
):
    """Get a specific zone with all records (Auth + Zone-ACL)."""
    await assert_zone_access(db, current_user, zone_id)
    try:
        client = pdns_manager.get_client(server_name)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    try:
        zone = await client.get_zone(zone_id)
        return zone
    except PowerDNSAPIError as e:
        raise await zone_read_error(client, zone_id, e)


# Fallback-Timer, falls der gelesene SOA nicht parsebar ist (Werte wie 2.4.1 / PowerDNS-Default)
_SOA_DEFAULT_TIMERS = ("10800", "3600", "604800", "3600")


def _abs_name(name: str) -> str:
    n = (name or "").strip()
    return n if n.endswith(".") else n + "."


def hostmaster_rname(zone_name: str) -> str:
    """Hostmaster-Mailbox (SOA-RNAME) einer Zone: ``hostmaster.<zone>.`` (klein, ein Punkt am Ende).

    Gemeinsame Regel fuer neu angelegte Zonen (``build_created_zone_soa``) und die SOA-Reparatur
    (``services/soa_repair.py``).
    """
    return f"hostmaster.{zone_name.strip().rstrip('.').lower()}."


def build_created_zone_soa(current_content: Optional[str], zone_name: str, nameservers, *, today=None) -> Optional[str]:
    """SOA-Inhalt nach dem Anlegen einer Zone (F0, Bauplan [D13]).

    - mname = erster Nameserver, rname = ``hostmaster.<zone>.`` (2.4.1 setzte bei >= 2 Nameservern faelschlich
      den zweiten Nameserver als Hostmaster-Mailbox).
    - Serial des gelesenen SOA bleibt erhalten (PowerDNS hat ihn per SOA-EDIT-API ggf. schon gesetzt); nur ein
      Serial ``0`` (oder ein unlesbarer SOA) wird zu ``YYYYMMDD01``.
    - Refresh/Retry/Expire/Minimum bleiben wie gelesen.
    ``None``, wenn keine Nameserver angegeben sind (dann bleibt der SOA von PowerDNS unveraendert).
    """
    ns = [n for n in (nameservers or []) if str(n or "").strip()]
    if not ns:
        return None
    mname = _abs_name(str(ns[0]))
    rname = hostmaster_rname(zone_name)
    parts = (current_content or "").split()
    serial = 0
    timers = _SOA_DEFAULT_TIMERS
    if len(parts) >= 7:
        try:
            serial = int(parts[2])
        except ValueError:
            serial = 0
        timers = tuple(parts[3:7])
    if serial <= 0:
        serial = int((today or datetime.now()).strftime("%Y%m%d") + "01")
    return f"{mname} {rname} {serial} {' '.join(timers)}"


async def _update_zone_soa(client, server_name: str, zone_name: str, zone_data: ZoneCreate):
    """SOA nach dem Anlegen setzen (mname/rname, F0 [D13]). Fehler werden nur geloggt (die Zone existiert ja).

    Der DNSSEC-Teil (2.4.1: ``client.enable_dnssec``) ist entfallen; DNSSEC richtet ``create_zone`` ueber
    ``dnssec_service.enable_dnssec_on_new_zone`` ein (F4 5.7).
    """
    try:
        zone_details = await client.get_zone(zone_name)
        soa_rrset = next((rr for rr in zone_details.get("rrsets", []) if rr.get("type") == "SOA"), None)
        if soa_rrset:
            records = soa_rrset.get("records") or []
            current = records[0].get("content") if records else None
            new_soa_content = build_created_zone_soa(current, zone_name, zone_data.nameservers)
            if new_soa_content and new_soa_content != current:
                await client.add_record(
                    zone_id=zone_name, name=soa_rrset.get("name") or zone_name, record_type="SOA",
                    content=[new_soa_content], ttl=int(soa_rrset.get("ttl") or 3600),
                )
    except Exception as e:
        logger.warning(f"Failed to update SOA for {zone_name} on {server_name}: {e}")


# Ergebnis-Werte je Server bei DNSSEC beim Anlegen (UI-Vertrag ZonesPage, F4 2.10)
DNSSEC_ERROR_PREFIX = "created; dnssec-error: "
DNSSEC_SKIPPED = "created; dnssec-skipped"


def _dnssec_create_details(opts: DNSSECEnable, dnssec_server: Optional[str], *, skipped: bool = False) -> dict:
    """``details.dnssec`` des Zonen-``CREATE``-Audits (F4 5.7): Optionen ohne das Legacy-Feld ``nsec3param``."""
    out = {"enabled": True, "server": dnssec_server, "options": opts.model_dump(exclude={"nsec3param"})}
    if skipped:
        out["skipped"] = True
    return out


def _allow_writes_column():
    """Spalte allow_writes kann bei alter DB fehlen."""
    return getattr(ServerConfig, "allow_writes", None)


READ_ONLY_HINT = M("read-only")  # ohne X-UI-Language gleich fanout.INFO_READ_ONLY
CREATE_FAILED_MESSAGE = M("Die Zone '{zone}' wurde auf keinem Server angelegt. {reasons}")


def _zone_failed(code: str, message: str, zone: str, results: dict[str, str],
                 errors: dict[str, PowerDNSAPIError]) -> HTTPException:
    """Kein Server hat die Zone: der gemeinsame 4xx-Status von PowerDNS, sonst 502; Gruende je Server im Objekt.

    401/403 von PowerDNS (API-Key) werden zu 502 – fuer den Browser hiesse 401 "Sitzung abgelaufen". Uebersprungene
    Server (nur lesen) stehen in ``results``, zaehlen aber nicht als Fehler.
    """
    results = fanout.caller_results(results, errors)
    failed = {name: status for name, status in results.items() if status.startswith("error: ")}
    statuses = {e.status_code for e in errors.values()}
    same_4xx = (len(errors) == len(failed) and len(statuses) == 1 and 400 <= min(statuses) < 500
                and not statuses & {401, 403})
    reasons = join(" · ", [N("{server}: {reason}", server=name, reason=fanout.status_reason(status))
                           for name, status in failed.items()])
    return HTTPException(
        status_code=statuses.pop() if same_4xx else 502,
        detail={"message": message.format(zone=zone, reasons=reasons), "code": code, "results": results},
    )


@router.post("", response_model=MessageResponse)
async def create_zone(
    zone_data: ZoneCreate,
    db: DbWrite,
    admin: User = Depends(get_admin_user),
):
    """Create a new zone (Admin only). Only servers with allow_writes=True are used.

    Hat am Ende kein Server die Zone angelegt oder schon gehabt, kommt ein Fehler (``code: zone_create_failed``, Gruende
    je Server in ``results``); Teilerfolge bleiben 200 mit ``details``.
    """
    assert_token_scope(zone_data.name, write=True)
    results: dict[str, str] = {}
    errors: dict[str, PowerDNSAPIError] = {}
    if zone_data.servers:
        # F0: auch explizit gewaehlte Server muessen Schreiben erlauben ("Auf diesem Server speichern")
        aw = await fanout.allow_writes_map(db)
        requested = list(dict.fromkeys(zone_data.servers))
        target_servers = [name for name in requested if aw.get(name, True)]
        read_only = [name for name in requested if not aw.get(name, True)]
        if read_only and not target_servers:
            if len(read_only) == 1:
                raise fanout.read_only_error(read_only[0])
            raise HTTPException(
                status_code=403,
                detail=M(
                    "Die gewählten Server ({servers}) sind auf „Speichern: Nein“ gesetzt. "
                    "In Einstellungen → DNS-Server „Auf diesem Server speichern“ aktivieren.",
                    servers=", ".join(read_only),
                ),
            )
        for name in read_only:
            results[name] = fanout.skipped_status(READ_ONLY_HINT)
    else:
        col = _allow_writes_column()
        if col is not None:
            r = await db.execute(select(ServerConfig.name).where(ServerConfig.is_active == True, col == True))  # noqa: E712
            target_servers = [row[0] for row in r.all()]
        else:
            target_servers = pdns_manager.list_servers()
    if not target_servers:
        raise HTTPException(
            status_code=400,
            detail=M("Kein DNS-Server mit Schreibrechten. In Einstellungen → DNS-Server bei mindestens einem Server "
                     "„Auf diesem Server speichern“ aktivieren."),
        )
    zone_name = zone_data.name
    payload = {
        "name": zone_name,
        "kind": zone_data.kind,
        "nameservers": zone_data.nameservers,
        "soa_edit_api": zone_data.soa_edit_api,
    }
    if zone_data.masters:
        payload["masters"] = zone_data.masters

    dnssec_opts: Optional[DNSSECEnable] = None
    if zone_data.enable_dnssec:
        dnssec_opts = zone_data.dnssec_options or DNSSECEnable()
    # Erster Server, auf dem die Zone tatsaechlich angelegt wurde -> dort (und nur dort) DNSSEC (F4 5.7)
    dnssec_server: Optional[str] = None
    dnssec_client = None
    dnssec_skipped: list[str] = []

    first_audit: Optional[AuditLog] = None
    for server_name in target_servers:
        try:
            client = pdns_manager.get_client(server_name)
            await client.create_zone(payload)
            await _update_zone_soa(client, server_name, zone_name, zone_data)
            results[server_name] = "created"
            dnssec_details = False
            if dnssec_opts is not None:
                if dnssec_server is None:
                    dnssec_server, dnssec_client = server_name, client
                    dnssec_details = _dnssec_create_details(dnssec_opts, dnssec_server)
                else:
                    # eigene Datenbank: keine zweiten, abweichenden Schluessel (Abgleich manuell, Doku Multi-Server)
                    dnssec_skipped.append(server_name)
                    dnssec_details = _dnssec_create_details(dnssec_opts, dnssec_server, skipped=True)
            audit = await _log_action(db, "CREATE", zone_name, server_name, {
                "kind": zone_data.kind,
                "nameservers": zone_data.nameservers,
                "dnssec": dnssec_details,
            }, user_id=admin.id)
            first_audit = first_audit or audit
        except PowerDNSAPIError as e:
            if _zone_already_exists(e):
                results[server_name] = "synced"
                audit = await _log_action(db, "CREATE", zone_name, server_name,
                                          {"action": "synced (zone already present)"},
                                          user_id=admin.id)
                first_audit = first_audit or audit
            else:
                results[server_name] = fanout.error_status(e)
                errors[server_name] = e
                await _log_action(db, "CREATE", zone_name, server_name,
                                  status="error", error_message=e.audit_message,
                                  user_id=admin.id)
        except ValueError as e:
            results[server_name] = fanout.error_text_status(e)

    if not any(v in ("created", "synced") for v in results.values()):
        raise _zone_failed("zone_create_failed", CREATE_FAILED_MESSAGE, zone_name, results, errors)

    zone_index.invalidate()
    from app.services.webhook_outbox import enqueue_event
    # zone.created vor dnssec.enabled (Reihenfolge der Ereignisse fuer Empfaenger)
    await enqueue_event(
        db, "zone.created", actor=admin, zone=zone_name,
        data={
            "zone": zone_name,
            "kind": zone_data.kind,
            "nameservers": list(zone_data.nameservers),
            "dnssec": bool(zone_data.enable_dnssec),
            "results": dict(results),
        },
        audit_log_id=first_audit.id if first_audit else None,
    )
    results = fanout.caller_results(results, errors)

    if dnssec_server is not None:
        # Audit DNSSEC_ENABLE (source=zone_create) und Ereignis dnssec.enabled bzw. Fehler-Audit schreibt der Dienst
        dnssec_error = await dnssec_service.enable_dnssec_on_new_zone(
            db, dnssec_client, dnssec_server, zone_name, dnssec_opts, admin,
        )
        if dnssec_error is not None:
            results[dnssec_server] = N("{prefix}{text}", prefix=DNSSEC_ERROR_PREFIX, text=dnssec_error)
        for server_name in dnssec_skipped:
            results[server_name] = DNSSEC_SKIPPED

    return MessageResponse(
        message=M("Zone '{zone}' creation completed", zone=zone_name),
        details=results,
    )


@router.put("/{server_name}/{zone_id:path}", response_model=MessageResponse)
async def update_zone(
    server_name: str,
    zone_id: str,
    zone_data: ZoneUpdate,
    db: DbWrite,
    current_user: User = Depends(get_current_user),
):
    """Update zone metadata (Auth + Zone-ACL; kind/masters/account nur Admin)."""
    await assert_zone_access(db, current_user, zone_id, write=True)
    # Replikationsart, Master-Liste und Account veraendern, wer die Zone kontrolliert
    # (AXFR von fremden Mastern, Umgehung des Panel-Audits) – das bleibt Admins vorbehalten.
    # Panel-Token ohne allow_admin zaehlt hier nicht als Admin (F14 3.10).
    if not is_effective_admin(current_user) and any(
        getattr(zone_data, f) is not None for f in ("kind", "masters", "account")
    ):
        raise HTTPException(status_code=403, detail=M("kind, masters und account darf nur ein Admin aendern"))
    try:
        client = pdns_manager.get_client(server_name)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    try:
        update_data = zone_data.model_dump(exclude_none=True)
        await client.update_zone(zone_id, update_data)

        audit = await _log_action(db, "UPDATE", zone_id, server_name, update_data, user_id=current_user.id)
        from app.services.webhook_outbox import enqueue_event
        await enqueue_event(
            db, "zone.updated", actor=current_user, zone=zone_id, server=server_name,
            data={"zone": zone_id, "server": server_name, "changed": dict(update_data)},
            audit_log_id=audit.id if audit else None,
        )

        return MessageResponse(
            message=M("Zone '{zone}' updated successfully on '{server}'", zone=zone_id, server=server_name)
        )
    except PowerDNSAPIError as e:
        await _log_action(
            db, "UPDATE", zone_id, server_name,
            status="error", error_message=e.audit_message,
            user_id=current_user.id,
        )
        raise pdns_http_error(e)


@router.delete("/{server_name}/{zone_id:path}", response_model=MessageResponse)
async def delete_zone(
    server_name: str,
    zone_id: str,
    db: DbWrite,
    admin: User = Depends(get_admin_user),
):
    """Delete a zone (Admin only)."""
    assert_token_scope(zone_id, write=True)
    try:
        client = pdns_manager.get_client(server_name)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    try:
        await client.delete_zone(zone_id)

        # Zonenrechte mit entfernen: sonst haette ein frueherer Nutzer bei einer spaeter neu
        # angelegten Zone gleichen Namens sofort wieder Zugriff (Zombie-ACL).
        zname = _normalize_zone_name(zone_id)
        # Nur aufraeumen, wenn kein anderer aktiver Server die Zone noch fuehrt
        # (Mixed-Setups: nicht jeder Server hostet jede Zone).
        still_exists = False
        for other in pdns_manager.list_servers():
            if other == server_name:
                continue
            try:
                await pdns_manager.get_client(other).get_zone(zone_id)
                still_exists = True
                break
            except PowerDNSAPIError as exc:
                # Nur ein echtes "nicht vorhanden" zaehlt; 5xx/Timeouts (Peer nicht erreichbar)
                # -> Rechte lieber behalten.
                if fanout.zone_not_found_for(exc):
                    continue
                still_exists = True
                break
            except Exception:  # noqa: BLE001 - nicht erreichbar: lieber Rechte behalten
                still_exists = True
                break
        # Ereignis VOR dem Entfernen der Zonenrechte einreihen: Empfaenger mit scope="zones" werden ueber
        # UserZoneAccess ermittelt (F6 3.9); der Audit-Eintrag entsteht erst danach (audit_log_id=None).
        from app.services.webhook_outbox import enqueue_event
        await enqueue_event(
            db, "zone.deleted", actor=admin, zone=zone_id, server=server_name,
            data={"zone": zone_id, "server": server_name, "zone_still_on_other_server": still_exists},
        )
        removed = None
        pruned = 0
        if not still_exists:
            removed = await db.execute(sql_delete(UserZoneAccess).where(UserZoneAccess.zone_name == zname))
            # Zone aus den Scopes der Panel-Tokens entfernen (F14 3.10)
            from app.services import panel_token as ptk
            pruned = await ptk.remove_zone_from_scopes(db, zname)
        await _log_action(
            db, "DELETE", zone_id, server_name,
            {"removed_zone_access_rows": int(getattr(removed, "rowcount", 0) or 0) if removed is not None else 0,
             "zone_still_on_other_server": still_exists,
             "pruned_panel_token_scopes": int(pruned or 0)},
            user_id=admin.id,
        )
        zone_index.invalidate()

        return MessageResponse(
            message=M("Zone '{zone}' deleted successfully from '{server}'", zone=zone_id, server=server_name)
        )
    except PowerDNSAPIError as e:
        await _log_action(
            db, "DELETE", zone_id, server_name,
            status="error", error_message=e.audit_message,
            user_id=admin.id,
        )
        raise pdns_http_error(e)


# Gleicher Text wie main.pdns_error_handler (keine PowerDNS-Interna bei 5xx)
_PDNS_UNAVAILABLE = M(
    "PowerDNS-Server ist derzeit nicht erreichbar. Bitte Server-Konfiguration und Erreichbarkeit prüfen."
)



def _unavailable(exc: PowerDNSAPIError) -> HTTPException:
    """5xx von PowerDNS ohne dessen Text; Verbindungsfehler und 4xx wie ueberall (``pdns_http_error``)."""
    if exc.code is None and exc.status_code >= 500:
        return HTTPException(status_code=exc.status_code, detail=_PDNS_UNAVAILABLE)
    return pdns_http_error(exc)


def _export_filename(zone_norm: str) -> str:
    """Dateiname fuer den Zonen-Export: ``<zone ohne Punkt>.txt``, nur ``[a-z0-9._-]`` (Rest -> ``_``)."""
    base = (zone_norm or "").rstrip(".") or "zone"
    return re.sub(r"[^a-z0-9._-]", "_", base.lower()) + ".txt"


def _export_content(raw) -> str:
    """PowerDNS liefert den Export als Text; aeltere/abweichende Versionen als ``{"zone": "..."}``."""
    if isinstance(raw, str):
        return raw
    if isinstance(raw, dict) and isinstance(raw.get("zone"), str):
        return raw["zone"]
    return ""


@router.post("/{server_name}/{zone_id:path}/notify", response_model=MessageResponse)
async def notify_zone(
    server_name: str,
    zone_id: str,
    db: DbWrite,
    current_user: User = Depends(get_current_user),
):
    """DNS NOTIFY fuer die Zone vom angegebenen Server aus (Auth + Zone-ACL mit Schreibrecht, F2 3.1.1).

    Kein Fan-out (F3 E3) und keine allow_writes-Pruefung (E4: NOTIFY aendert keine Daten). Auditiert als
    ``ZONE_NOTIFY`` (Fehler detached mit ``status_code``).
    """
    await assert_zone_access(db, current_user, zone_id, write=True)
    zone_norm = _normalize_zone_name(zone_id)
    try:
        client = pdns_manager.get_client(server_name)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    try:
        await client.notify_zone(zone_id)
    except PowerDNSAPIError as e:
        msg = e.pdns_message
        await _log_action(
            db, "ZONE_NOTIFY", zone_norm, server_name,
            details={"server": server_name, "status_code": e.status_code},
            status="error", error_message=e.audit_message[:500], user_id=current_user.id,
        )
        if e.status_code in (400, 422):
            # PowerDNS nimmt den Auftrag bei jeder Zonenart an (ohne Empfaenger oder primary=yes sendet es nur nichts)
            raise HTTPException(status_code=422, detail=M("NOTIFY fehlgeschlagen: {message}. {hint}",
                                                          message=msg, hint=PDNS_LOG_HINT))
        if e.status_code == 404:
            raise HTTPException(status_code=404, detail=M("Zone '{zone}' existiert auf '{server}' nicht",
                                                          zone=zone_norm, server=server_name))
        raise _unavailable(e)
    await _log_action(db, "ZONE_NOTIFY", zone_norm, server_name, details={"server": server_name},
                      user_id=current_user.id)
    return MessageResponse(
        message=M("NOTIFY für Zone '{zone}' auf '{server}' ausgelöst", zone=zone_norm, server=server_name),
        details={"server": server_name},
    )


@router.get("/{server_name}/{zone_id:path}/export")
async def export_zone(
    server_name: str,
    zone_id: str,
    db: DbWrite,
    current_user: User = Depends(get_current_user),
):
    """Zone als BIND-Zonendatei (Auth + Zone-ACL, Leserecht genuegt; F2 3.1.2).

    Antwort wie 2.4.1 plus ``filename``. Ein erfolgreicher Export ist ein vollstaendiger Datenabzug und wird als
    ``ZONE_EXPORT`` auditiert (nur Groesse/Zeilen). ``DbWrite``, damit der Audit-Eintrag vor der Antwort committet ist.
    """
    await assert_zone_access(db, current_user, zone_id)
    zone_norm = _normalize_zone_name(zone_id)
    try:
        client = pdns_manager.get_client(server_name)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    try:
        content = _export_content(await client.get_zone_axfr(zone_id))
    except PowerDNSAPIError as e:
        if e.code is None:
            raise _unavailable(e)
        raise await zone_read_error(client, zone_id, e)
    await _log_action(
        db, "ZONE_EXPORT", zone_norm, server_name,
        details={"server": server_name, "bytes": len(content.encode("utf-8")), "lines": content.count("\n")},
        user_id=current_user.id,
    )
    return {
        "zone": zone_id,
        "server": server_name,
        "format": "bind",
        "content": content,
        "filename": _export_filename(zone_norm),
    }


LUA_IMPORT_BLOCKED_DETAIL = M("Die Zonendatei enthält LUA-Records, LUA-Records sind in diesem Panel deaktiviert.")
SURROGATE_DETAIL = M("Die Zonendatei enthält ein ungültiges Zeichen (einzelnes UTF-16-Surrogat) in Zeile {line}.")
NO_WRITABLE_SERVER_DETAIL = M(
    "Kein DNS-Server mit Schreibrechten. In Einstellungen → DNS-Server „Auf diesem Server speichern“ aktivieren."
)


def _assert_valid_text(import_data: ZoneImport) -> None:
    """400 statt 500 bei einzelnen UTF-16-Surrogaten (JSON-Escape wie ``\\ud800``), die sich nicht als UTF-8 senden
    lassen (Review-Fund W3-L4) – vor Vorschau, Gate und PowerDNS."""
    from app.services.zone_import_diff import lone_surrogate_line

    line = lone_surrogate_line(import_data.content)
    if line is not None:
        raise HTTPException(status_code=400, detail=SURROGATE_DETAIL.format(line=line))


@router.post("/import/preview")
async def import_zone_preview(
    import_data: ZoneImport,
    db: DbWrite,
    admin: User = Depends(get_admin_user),
):
    """Vergleich Zonefile vs. bestehende PDNS-Zone (erster schreibender Server) – kein Schreiben."""
    assert_token_scope(import_data.name, write=False)
    _assert_valid_text(import_data)
    from app.services.lua_records import get_lua_policy
    from app.services.zone_import_diff import MAX_GATE_LINES, build_import_diff, lua_gate_lines

    col = _allow_writes_column()
    if col is not None:
        r = await db.execute(select(ServerConfig.name).where(ServerConfig.is_active == True, col == True))  # noqa: E712
        target_servers = [row[0] for row in r.all()]
    else:
        target_servers = pdns_manager.list_servers()
    if not target_servers:
        raise HTTPException(status_code=400, detail=NO_WRITABLE_SERVER_DETAIL)
    existing = None
    for server_name in target_servers:
        try:
            client = pdns_manager.get_client(server_name)
            existing = await client.get_zone(import_data.name)
            break
        except PowerDNSAPIError as e:
            # Nur eine wirklich fehlende Zone ueberspringen: eine Zone, die PowerDNS wegen eines Records nicht
            # ausliefern kann (5.1: 422), existiert (P2)
            if fanout.zone_not_found_for(e):
                continue
            raise await zone_read_error(client, import_data.name, e)
        except ValueError:
            continue
    # Parser im Thread: grosse Zonendateien blockieren den Event-Loop nicht (F15 5.7)
    result = await asyncio.to_thread(build_import_diff, import_data.name, import_data.content, existing)
    policy = await get_lua_policy(db)
    result["lua_policy"] = policy
    # gleiche (konservative) Pruefung wie das Gate in import_zone: PowerDNS-Sicht + Panel-Scanner
    lines: list[int] = []
    if policy == "disabled":
        lines = await asyncio.to_thread(lua_gate_lines, import_data.content)
    result["lua_blocked"] = policy == "disabled" and (bool(lines) or result.get("lua_count", 0) > 0)
    result["lua_blocked_lines"] = lines[:MAX_GATE_LINES]
    result["lua_updates_blocked"] = (
        await _lua_import_blockers(import_data.name, target_servers) if result.get("lua_count", 0) > 0 else []
    )
    return result


async def _lua_import_blockers(zone_name: str, target_servers: list[str]) -> list[str]:
    """Zielserver, die eine Datei mit LUA-Records ablehnen (``enable-lua-record-updates=no``, ab PowerDNS 5.1).

    Server, die die Zone schon haben, zaehlen nicht: dort schreibt der Import nichts.
    """
    from app.services.lua_records import servers_refusing_lua

    out = []
    for name in await servers_refusing_lua(target_servers):
        try:
            await pdns_manager.get_client(name).get_zone_meta(zone_name)
        except PowerDNSAPIError as exc:
            if not fanout.zone_not_found_for(exc):
                logger.warning("Import-Vorschau: %s auf %s nicht pruefbar (HTTP %s)", zone_name, name, exc.status_code)
            out.append(name)
    return out


IMPORT_FAILED_MESSAGE = M("Die Zone '{zone}' wurde auf keinem Server importiert. {reasons}")
IMPORT_UNREADABLE_DETAIL = M("PowerDNS kann einen Record der Zonendatei nicht auswerten: {reason}. "
                             "Korrigiere die Zeile und importiere die Datei erneut.")
IMPORT_LEFTOVER_DETAIL = M("PowerDNS kann einen Record der Zonendatei nicht auswerten: {reason}. "
                           "Die Zone liegt jetzt unlesbar auf dem Server; lösche sie vor dem nächsten Versuch.")
RECTIFY_FAILED = M("rectify fehlgeschlagen")
_NS_MIXED_TEXT = "nameservers list must not be mixed with zone-level ns"


async def _create_imported_zone(client, payload: dict) -> None:
    """Zone anlegen. Zwei Antworten von PowerDNS brauchen einen zweiten Schritt:

    - NS-Records in der Datei, die der Scanner nicht erkannt hat: noch einmal ohne Nameserver-Liste.
    - Einen Record, den es nicht auswerten kann (``A kein-ip``), meldet PowerDNS in jeder Version erst **nach** dem
      Anlegen, die Zone steht dann unlesbar in der Datenbank: die eben angelegte Zone wieder entfernen.
    """
    try:
        await client.create_zone(payload)
    except PowerDNSAPIError as exc:
        if payload.get("nameservers") and _NS_MIXED_TEXT in exc.pdns_message.lower():
            await _create_imported_zone(client, {**payload, "nameservers": []})
            return
        if exc.code == CODE_RECORD_UNREADABLE:
            raise await _drop_unreadable_import(client, payload["name"], exc)
        raise


async def _drop_unreadable_import(client, zone: str, exc: PowerDNSAPIError) -> PowerDNSAPIError:
    """Eben importierte, fuer PowerDNS unlesbare Zone loeschen; liefert den Fehler fuer das Ergebnis des Servers.

    Bestehende Zonen trifft das nie: PowerDNS prueft zuerst, ob es die Zone schon gibt (409).
    """
    text = IMPORT_UNREADABLE_DETAIL
    try:
        await client.delete_zone(zone)
    except PowerDNSAPIError as err:
        if not fanout.zone_not_found_for(err):  # 404: diese Version hat die Zone gar nicht erst angelegt
            logger.error("Import: unlesbare Zone %s auf %s nicht entfernt (HTTP %s)", zone, exc.server, err.status_code)
            text = IMPORT_LEFTOVER_DETAIL
    return PowerDNSAPIError(422, text.format(reason=exc.unreadable_reason[:300]), exc.server)



async def _assert_lua_import_allowed(db: AsyncSession, import_data: ZoneImport, admin: User) -> None:
    """Policy ``disabled`` + LUA in der Datei -> 403 vor jedem PowerDNS-Zugriff (F15 3.6), mit Fehler-Audit.

    Prueft konservativ aus PowerDNS-Sicht (``lua_gate_lines``): PowerDNS liest die Datei roh, der Panel-Zaehler
    allein liess Varianten wie ``www 300 IN IN LUA …`` durch (Review Welle 3).
    """
    from app.services.lua_records import get_lua_policy
    from app.services.zone_import_diff import MAX_GATE_LINES, lua_gate_lines

    if await get_lua_policy(db) != "disabled":
        return
    lines = await asyncio.to_thread(lua_gate_lines, import_data.content)
    if not lines:
        return
    shown = ", ".join(str(n) for n in lines[:10]) + (f" (+{len(lines) - 10})" if len(lines) > 10 else "")
    detail = M("{reason} Betroffene Zeilen: {lines}.", reason=LUA_IMPORT_BLOCKED_DETAIL, lines=shown)
    await _log_action(db, "IMPORT", import_data.name, None,
                      {"lua_count": len(lines), "lines": lines[:MAX_GATE_LINES]}, status="error",
                      error_message=detail, user_id=admin.id)
    raise HTTPException(status_code=403, detail=detail)


@router.post("/import", response_model=MessageResponse)
async def import_zone(
    import_data: ZoneImport,
    db: DbWrite,
    admin: User = Depends(get_admin_user),
):
    """Import a zone from BIND zonefile format (Admin only). Only servers with allow_writes=True are used.

    ``nameservers`` darf leer sein und wird nur gesendet, wenn die Datei keine NS-Records am Apex enthaelt (PowerDNS
    lehnt beides zusammen ab). Hat am Ende kein Server die Zone importiert oder schon gehabt, kommt ein Fehler
    (``code: zone_import_failed``, Gruende je Server in ``results``); Teilerfolge bleiben 200 mit ``details``.
    """
    assert_token_scope(import_data.name, write=True)
    _assert_valid_text(import_data)
    await _assert_lua_import_allowed(db, import_data, admin)
    col = _allow_writes_column()
    if col is not None:
        r = await db.execute(select(ServerConfig.name).where(ServerConfig.is_active == True, col == True))  # noqa: E712
        target_servers = [row[0] for row in r.all()]
    else:
        target_servers = pdns_manager.list_servers()
    if not target_servers:
        raise HTTPException(status_code=400, detail=NO_WRITABLE_SERVER_DETAIL)

    from app.services.zone_import_diff import has_apex_ns

    results: dict[str, str] = {}
    errors: dict[str, PowerDNSAPIError] = {}
    first_audit: Optional[AuditLog] = None
    nameservers = import_data.nameservers
    if nameservers and await asyncio.to_thread(has_apex_ns, import_data.name, import_data.content):
        nameservers = []
    payload = {
        "name": import_data.name,
        "kind": import_data.kind,
        "nameservers": nameservers,
        "zone": import_data.content,
        "soa_edit_api": "DEFAULT",
    }

    # Auf JEDEM schreibbaren Server anlegen (wie create_zone): Server mit getrennten
    # Datenbanken bekommen die Zone so wirklich; bei gemeinsamer Datenbank antwortet der
    # zweite Server mit 409 (existiert bereits) -> "synced".
    for server_name in target_servers:
        try:
            client = pdns_manager.get_client(server_name)
            try:
                await _create_imported_zone(client, payload)
                results[server_name] = "imported"
                audit = await _log_action(db, "IMPORT", import_data.name, server_name, {
                    "kind": import_data.kind,
                    "content_length": len(import_data.content),
                }, user_id=admin.id)
                first_audit = first_audit or audit
            except PowerDNSAPIError as e:
                if _zone_already_exists(e):
                    results[server_name] = "synced"
                    audit = await _log_action(db, "IMPORT", import_data.name, server_name, {
                        "action": "synced (Zone existiert bereits, z. B. gemeinsame Datenbank)",
                    }, user_id=admin.id)
                    first_audit = first_audit or audit
                else:
                    raise
            try:
                await client.rectify_zone(import_data.name)
            except Exception as rexc:  # noqa: BLE001
                logger.warning("rectify nach Import auf %s fehlgeschlagen: %s", server_name, rexc)
                results[server_name] = N("{status} ({hint})", status=results[server_name], hint=RECTIFY_FAILED)

        except PowerDNSAPIError as e:
            results[server_name] = fanout.error_status(e)
            errors[server_name] = e
            await _log_action(
                db, "IMPORT", import_data.name, server_name,
                status="error", error_message=e.audit_message,
                user_id=admin.id,
            )
        except ValueError as e:  # aktiv, aber nicht geladen (API-Key unlesbar)
            results[server_name] = fanout.error_text_status(e)

    if not any(v.startswith(("imported", "synced")) for v in results.values()):
        raise _zone_failed("zone_import_failed", IMPORT_FAILED_MESSAGE, import_data.name, results, errors)

    # Ereignis nur, wenn mindestens ein Server die Zone importiert oder bereits hatte (F6 5.9)
    zone_index.invalidate()
    from app.services.webhook_outbox import enqueue_event
    await enqueue_event(
        db, "zone.imported", actor=admin, zone=import_data.name,
        data={
            "zone": import_data.name,
            "kind": import_data.kind,
            "content_length": len(import_data.content),
            "results": dict(results),
        },
        audit_log_id=first_audit.id if first_audit else None,
    )
    return MessageResponse(
        message=M("Zone '{zone}' import completed", zone=import_data.name),
        details=fanout.caller_results(results, errors),
    )
