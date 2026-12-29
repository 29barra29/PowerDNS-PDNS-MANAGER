"""SOA-Hostmaster-Reparatur (3.0.1): falsches RNAME aus 2.2.0 bis 2.4.1 erkennen und gezielt korrigieren.

Die Versionen 2.2.0 bis 2.4.1 setzten beim Anlegen einer Zone mit mindestens zwei Nameservern den **zweiten
Nameserver** als Hostmaster-Mailbox (SOA-RNAME), z. B. ``ns2.example.com.`` statt ``hostmaster.example.com.``
(2.1.0 und 3.0.0 sind nicht betroffen). 3.0.0 korrigiert das nur fuer neue Zonen
(``routers/zones.build_created_zone_soa``). Dieses Modul findet betroffene Bestandszonen und setzt dort
ausschliesslich das RNAME.

Erkennung (``assess_rname``, rein): Das RNAME gilt als falsch, wenn es – als DNS-Name verglichen (Gross-/Klein-
schreibung egal, Punkt am Ende egal) – dem SOA-MNAME, einem NS-Ziel am Zonen-Apex oder einem konfigurierten
Nameserver entspricht. Konfigurierte Nameserver (``configured_nameservers``) sind die Nameserver-Listen der
Zonenvorlagen (Quelle der Nameserver im Zonen-Dialog) sowie FQDN-artige Namen/Anzeigenamen der PowerDNS-Server.
Eigene, gueltige Mailboxen (``admin.example.org.``, ``dns-admin.example.net.``) werden nie markiert. Vorschlag:
dieselbe Regel wie beim Anlegen (``routers/zones.hostmaster_rname``: ``hostmaster.<zone>.``).

Reparatur (``repair_zone``): Fan-out Betriebsart B (``fanout.apply_rrsets``) auf alle schreibbaren Server mit der
Zone, Primary (Server aus der URL) zuerst. Je Server wird dessen SOA gelesen und nur das RNAME ersetzt – MNAME,
Serial, Timer, TTL und disabled-Flag bleiben wie gelesen (wie der Einzel-Editor des SOA: PowerDNS erhoeht den
Serial selbst laut SOA-EDIT-API). Ein Server, dessen RNAME schon stimmt, bekommt keinen Write
(``skipped (no changes needed)``); ein Server mit einem anderen RNAME bleibt unberuehrt
(``skipped (no matching content)``, am Primary: 409 "zwischenzeitlich geaendert").

Audit wie eine Record-Aenderung: ``UPDATE`` (resource_type ``record``, Name = Zonen-Apex) mit Details v2
(``record_history.describe_change``), Zusatz ``source: "soa_repair"``. Der Eintrag erscheint im Zonenverlauf;
zuruecksetzen laesst er sich nicht (SOA ist vom Rollback ausgenommen, ``record_history.exclusion_reason``).
Webhook ``record.updated`` wie beim Einzel-Editor.

Fehler: ``SoaRepairError`` (``status_code``, deutsche ``message``, ``code``) – der Router macht daraus HTTP-Fehler,
der Sammel-Endpunkt ein Ergebnis je Zone.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.names import normalize_zone_name
from app.i18n import M
from app.models.models import ServerConfig, ZoneTemplate
from app.routers.zones import hostmaster_rname
from app.services import fanout, webhook_outbox
from app.services.audit import write_audit
from app.services.pdns_client import CODE_RECORD_UNREADABLE, PowerDNSAPIError, pdns_error_text, pdns_manager
from app.services.record_history import PrimaryCapture, describe_change, rr_key, webhook_changes

logger = logging.getLogger(__name__)

# Gruende (Antwortfeld ``reason``; die Oberflaeche uebersetzt sie)
REASON_MNAME = "rname_is_mname"
REASON_ZONE_NS = "rname_is_zone_ns"
REASON_CONFIGURED_NS = "rname_is_configured_ns"
REASON_SOA_MISSING = "soa_missing"
REASON_SOA_UNREADABLE = "soa_unreadable"
REASON_SECONDARY = "secondary_zone"
WRONG_REASONS = frozenset({REASON_MNAME, REASON_ZONE_NS, REASON_CONFIGURED_NS})

# Fehlercodes (``SoaRepairError.code``)
CODE_NOTHING_TO_DO = "nothing_to_do"
CODE_SOA_CHANGED = "soa_changed"
CODE_SECONDARY = "secondary_zone"
CODE_SERVER_UNKNOWN = "server_unknown"
CODE_SERVER_NOT_LOADED = "server_not_loaded"
CODE_READ_ONLY = "read_only"
CODE_ZONE_MISSING = "zone_missing"
CODE_PDNS = "pdns_error"

SECONDARY_KINDS = frozenset({"slave", "secondary", "consumer"})
READ_TIMEOUT = 10.0
MAX_SCAN_ZONES = 1000
SCAN_CONCURRENCY = 4
# Sammel-Reparatur: hoechstens so viele Zonen je Anfrage. Jede Zone kostet mehrere PowerDNS-Aufrufe je Server und
# wird nacheinander bearbeitet; die Oberflaeche teilt groessere Mengen in Bloecke dieser Groesse, damit eine Anfrage
# deutlich unter den Timeouts eines Reverse-Proxys (nginx 60 s, Cloudflare-Tunnel 100 s) bleibt.
MAX_BULK_ZONES = 25
DEFAULT_TTL = 3600
SOURCE = "soa_repair"

MSG_NOTHING_TO_DO = M("Nichts zu tun: Der SOA-Hostmaster der Zone {zone} ist bereits korrekt ({rname}).")
MSG_SOA_CHANGED = M("Der SOA der Zone {zone} wurde zwischenzeitlich geändert (Hostmaster jetzt {rname}). "
                    "Bitte neu laden und erneut prüfen.")
MSG_SECONDARY = M("Die Zone {zone} ist auf Server {server} eine Sekundärzone – den SOA bitte auf dem Primary "
                  "korrigieren.")
MSG_SOA_UNREADABLE = M("Der SOA der Zone {zone} ist nicht lesbar – keine automatische Reparatur möglich.")
MSG_SERVER_UNKNOWN = M("Server '{server}' ist nicht konfiguriert.")
MSG_SERVER_NOT_LOADED = M("Server '{server}' ist nicht geladen (API-Key fehlt oder ist nicht lesbar).")
MSG_ZONE_MISSING = M("Zone '{zone}' existiert auf Server '{server}' nicht")
MSG_PDNS_UNAVAILABLE = M("PowerDNS-Server ist derzeit nicht erreichbar. Bitte Server-Konfiguration und Erreichbarkeit "
                         "prüfen.")
MSG_NO_TARGET = M("Kein schreibbarer Server hat die Änderung übernommen")
MSG_REPAIRED = M("SOA-Hostmaster der Zone {zone} von {old} auf {new} korrigiert.")


class SoaRepairError(Exception):
    """Fachlicher Fehler der SOA-Reparatur (Router -> HTTP ``status_code``, ``message`` deutsch)."""

    def __init__(self, status_code: int, message: str, code: str, *, audit_text: Optional[str] = None):
        super().__init__(message)
        self.status_code = int(status_code)
        self.message = message
        self.code = code
        self.audit_text = audit_text or message


def _pdns_failure(exc: PowerDNSAPIError, status: Optional[int] = None, code: str = CODE_PDNS) -> SoaRepairError:
    return SoaRepairError(status or exc.http_status, pdns_error_text(exc, caller=True), code,
                          audit_text=pdns_error_text(exc, audit=True))


# =============================================================================
# Erkennung (rein)
# =============================================================================
def name_key(name: Any) -> str:
    """Vergleichsform eines DNS-Namens: getrimmt, klein, ohne Punkte am Ende; leer -> ``""``."""
    return str(name or "").strip().lower().rstrip(".")


def abs_name(name: Any) -> str:
    """Absoluter Name (klein, genau ein Punkt am Ende); leer -> ``""``."""
    key = name_key(name)
    return f"{key}." if key else ""


def parse_soa(content: Optional[str]) -> Optional[list[str]]:
    """SOA-Inhalt in seine sieben Felder (mname rname serial refresh retry expire minimum); sonst ``None``."""
    parts = str(content or "").split()
    if len(parts) != 7 or not parts[0] or not parts[1]:
        return None
    return parts


def replace_rname(content: str, new_rname: str) -> str:
    """SOA-Inhalt mit neuem RNAME; alle anderen Felder bleiben unveraendert (``ValueError`` bei unlesbarem SOA)."""
    parts = parse_soa(content)
    if parts is None:
        raise ValueError(f"SOA-Inhalt nicht lesbar: {content!r}")
    parts[1] = abs_name(new_rname)
    return " ".join(parts)


def suggested_rname(zone: str) -> str:
    """Vorschlag wie beim Anlegen einer Zone: ``hostmaster.<zone>.``."""
    return hostmaster_rname(normalize_zone_name(zone))


@dataclass
class SoaAssessment:
    """Ergebnis der Pruefung einer Zone (``ok`` = nichts zu reparieren)."""

    zone: str
    ok: bool
    current_rname: Optional[str] = None
    suggested_rname: Optional[str] = None
    reason: Optional[str] = None
    mname: Optional[str] = None
    soa_content: Optional[str] = None

    @property
    def repairable(self) -> bool:
        return not self.ok and self.reason in WRONG_REASONS

    def to_dict(self) -> dict:
        return {"zone": self.zone, "ok": self.ok, "current_rname": self.current_rname,
                "suggested_rname": self.suggested_rname, "reason": self.reason, "mname": self.mname}


def assess_rname(zone: str, soa_content: Optional[str], *, ns_targets: Iterable[Any] = (),
                 configured_nameservers: Iterable[Any] = ()) -> SoaAssessment:
    """Prueft das SOA-RNAME einer Zone (siehe Modul-Docstring).

    Reihenfolge der Gruende: MNAME, NS am Apex, konfigurierte Nameserver. ``soa_content=None`` ->
    ``soa_missing``, unlesbar -> ``soa_unreadable`` (beides ``ok=True``: nichts automatisch zu reparieren).
    """
    zone_norm = normalize_zone_name(zone)
    suggested = suggested_rname(zone_norm)
    if soa_content is None:
        return SoaAssessment(zone_norm, True, suggested_rname=suggested, reason=REASON_SOA_MISSING)
    parts = parse_soa(soa_content)
    if parts is None:
        return SoaAssessment(zone_norm, True, suggested_rname=suggested, reason=REASON_SOA_UNREADABLE,
                             soa_content=soa_content)
    mname, rname = parts[0], parts[1]
    out = SoaAssessment(zone_norm, True, current_rname=rname, suggested_rname=suggested, mname=mname,
                        soa_content=soa_content)
    key = name_key(rname)
    if not key or key == name_key(suggested):
        return out
    reason = None
    if key == name_key(mname):
        reason = REASON_MNAME
    elif key in {name_key(n) for n in ns_targets or ()}:
        reason = REASON_ZONE_NS
    elif key in {name_key(n) for n in configured_nameservers or ()}:
        reason = REASON_CONFIGURED_NS
    if reason is None:
        return out
    out.ok = False
    out.reason = reason
    return out


def apex_state(rrsets: Any, zone: str) -> tuple[Optional[dict], list[str]]:
    """``(SOA-RRset|None, NS-Ziele am Apex)`` aus einer RRset-Liste bzw. einem Zonen-JSON."""
    apex = normalize_zone_name(zone)
    items = rrsets if isinstance(rrsets, list) else ((rrsets or {}).get("rrsets") or [])
    soa = None
    ns: list[str] = []
    for rr in items:
        if not isinstance(rr, dict) or normalize_zone_name(str(rr.get("name", ""))) != apex:
            continue
        rtype = str(rr.get("type", "")).upper()
        if rtype == "SOA" and soa is None:
            soa = rr
        elif rtype == "NS":
            ns.extend(str(r.get("content", "")) for r in rr.get("records") or [] if isinstance(r, dict))
    return soa, ns


def soa_content_of(soa_rrset: Optional[dict]) -> Optional[str]:
    records = (soa_rrset or {}).get("records") or []
    if not records or not isinstance(records[0], dict):
        return None
    return str(records[0].get("content", ""))


def is_secondary_kind(kind: Any) -> bool:
    return str(kind or "").strip().lower() in SECONDARY_KINDS


def stored_ttl(rrset: Optional[dict]) -> int:
    """TTL eines RRsets wie gelesen (auch ``0``); nur wenn sie fehlt, ``DEFAULT_TTL``."""
    ttl = (rrset or {}).get("ttl")
    return int(ttl) if ttl is not None else DEFAULT_TTL


def rname_builder(apex: str, expected_rname: str, new_rname: str) -> fanout.RRsetBuilder:
    """Fan-out-Builder (Betriebsart B): je Server nur das RNAME des SOA ersetzen.

    - RNAME schon ``new_rname`` -> ``[]`` (``skipped (no changes needed)``)
    - RNAME == ``expected_rname`` -> REPLACE mit TTL, disabled-Flag und uebrigen Feldern wie gelesen
    - sonst (anderes RNAME, kein/unlesbarer SOA) -> ``None`` (``skipped (no matching content)``)
    - Sekundaerzone auf einem Peer -> ``None``: deren SOA kommt per AXFR vom Primary, ein Write wuerde beim naechsten
      Transfer ueberschrieben
    """
    want = name_key(new_rname)
    old = name_key(expected_rname)

    def build(server_name: str, zone_json: dict) -> Optional[list[dict]]:
        if isinstance(zone_json, dict) and is_secondary_kind(zone_json.get("kind")):
            return None
        soa, _ = apex_state(zone_json, apex)
        records = (soa or {}).get("records") or []
        if not records:
            return None
        updated = []
        changed = False
        for rec in records:
            parts = parse_soa(rec.get("content"))
            if parts is None:
                return None
            current = name_key(parts[1])
            if current == want:
                updated.append({"content": str(rec.get("content")), "disabled": bool(rec.get("disabled", False))})
                continue
            if current != old:
                return None
            updated.append({"content": replace_rname(rec["content"], new_rname),
                            "disabled": bool(rec.get("disabled", False))})
            changed = True
        if not changed:
            return []
        return [{"name": soa.get("name") or apex, "type": "SOA", "ttl": stored_ttl(soa),
                 "changetype": "REPLACE", "records": updated}]

    return build


# =============================================================================
# Konfigurierte Nameserver
# =============================================================================
def _fqdn_like(value: Any) -> Optional[str]:
    """Hostname mit mindestens einem Punkt (keine IP-Adresse, keine Leerzeichen) -> absolut; sonst ``None``."""
    s = str(value or "").strip()
    if not s or " " in s or "." not in s.rstrip("."):
        return None
    try:
        ipaddress.ip_address(s.strip("[]"))
        return None
    except ValueError:
        pass
    return abs_name(s)


def _template_nameservers(raw: Any) -> list[str]:
    data = raw
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except ValueError:
            return []
    if not isinstance(data, dict):
        return []
    return [str(n) for n in data.get("nameservers") or [] if str(n or "").strip()]


async def configured_nameservers(db: AsyncSession) -> set[str]:
    """Nameserver-Namen aus den Zonenvorlagen und FQDN-artige Namen/Anzeigenamen der PowerDNS-Server.

    Rueckgabe in Vergleichsform (``name_key``). DB-Fehler -> Warnung, der betroffene Teil entfaellt.
    """
    out: set[str] = set()
    try:
        rows = (await db.execute(select(ZoneTemplate))).scalars().all()
        for row in rows:
            for ns in _template_nameservers(getattr(row, "records", None)):
                key = name_key(ns)
                if key:
                    out.add(key)
    except Exception as exc:  # noqa: BLE001 - Erkennung laeuft ohne Vorlagen weiter
        logger.warning("SOA-Pruefung: Zonenvorlagen nicht lesbar: %s", type(exc).__name__)
    try:
        rows = (await db.execute(select(ServerConfig))).scalars().all()
        for row in rows:
            for value in (getattr(row, "name", None), getattr(row, "display_name", None)):
                fq = _fqdn_like(value)
                if fq:
                    out.add(name_key(fq))
    except Exception as exc:  # noqa: BLE001
        logger.warning("SOA-Pruefung: Server-Konfiguration nicht lesbar: %s", type(exc).__name__)
    return out


# =============================================================================
# Lesen am Server
# =============================================================================
def _client(server_name: str):
    if server_name in pdns_manager.clients:
        return pdns_manager.get_client(server_name)
    if server_name in (getattr(pdns_manager, "unloaded", {}) or {}):
        raise SoaRepairError(503, MSG_SERVER_NOT_LOADED.format(server=server_name), CODE_SERVER_NOT_LOADED)
    raise SoaRepairError(404, MSG_SERVER_UNKNOWN.format(server=server_name), CODE_SERVER_UNKNOWN)


def _pdns_read_error(exc: PowerDNSAPIError, server_name: str, zone_norm: str) -> SoaRepairError:
    if fanout.zone_not_found_for(exc):
        return SoaRepairError(404, MSG_ZONE_MISSING.format(zone=zone_norm, server=server_name), CODE_ZONE_MISSING)
    if exc.code == CODE_RECORD_UNREADABLE:  # bis 5.0 meldet PowerDNS dafuer 500, erreichbar ist es trotzdem
        return _pdns_failure(exc, 422, exc.code)
    if exc.status_code >= 500:
        return SoaRepairError(502, MSG_PDNS_UNAVAILABLE, CODE_PDNS)
    return _pdns_failure(exc)


async def read_apex(client, zone_id: str) -> tuple[Optional[dict], list[str]]:
    """SOA-RRset und NS-Ziele am Apex (ein gefilterter Lesezugriff, ``PowerDNSAPIError`` wird durchgereicht)."""
    zone_norm = normalize_zone_name(zone_id)
    rrsets = await client.get_rrsets(zone_id, zone_norm, None, timeout=READ_TIMEOUT)
    return apex_state(rrsets, zone_norm)


async def check_zone(db: AsyncSession, server_name: str, zone_id: str, *,
                     known: Optional[set[str]] = None) -> SoaAssessment:
    """Pruefung einer Zone auf dem Server ``server_name`` (Zonen-Metadaten + Apex, zwei Lesezugriffe)."""
    zone_norm = normalize_zone_name(zone_id)
    client = _client(server_name)
    try:
        meta = await client.get_zone_meta(zone_id, timeout=READ_TIMEOUT)
        soa, ns = await read_apex(client, zone_id)
    except PowerDNSAPIError as exc:
        raise _pdns_read_error(exc, server_name, zone_norm) from None
    if known is None:
        known = await configured_nameservers(db)
    result = assess_rname(zone_norm, soa_content_of(soa) if soa else None, ns_targets=ns,
                          configured_nameservers=known)
    if is_secondary_kind((meta or {}).get("kind")) and not result.ok:
        result.ok = True
        result.reason = REASON_SECONDARY
    return result


# =============================================================================
# Reparatur einer Zone
# =============================================================================
@dataclass
class RepairOutcome:
    zone: str
    server: str
    old_rname: str
    new_rname: str
    old_content: str
    new_content: str
    fanout: dict = field(default_factory=dict)
    audit_id: Optional[int] = None

    @property
    def message(self) -> str:
        return MSG_REPAIRED.format(zone=self.zone, old=self.old_rname, new=self.new_rname)


def _primary_failure(fan: fanout.FanoutResult, server_name: str, zone_norm: str, current: str) -> SoaRepairError:
    status_text = fan.primary_status
    if status_text == fanout.STATUS_NO_MATCH:
        return SoaRepairError(409, MSG_SOA_CHANGED.format(zone=zone_norm, rname=current), CODE_SOA_CHANGED)
    if status_text == fanout.STATUS_ZONE_MISSING:
        return SoaRepairError(404, MSG_ZONE_MISSING.format(zone=zone_norm, server=server_name), CODE_ZONE_MISSING)
    if fan.primary_error is not None:
        return _pdns_failure(fan.primary_error)
    return SoaRepairError(502, MSG_NO_TARGET, CODE_PDNS)


async def repair_zone(db: AsyncSession, user, server_name: str, zone_id: str, *,
                      expected_rname: Optional[str] = None, known: Optional[set[str]] = None) -> RepairOutcome:
    """Setzt das RNAME der Zone auf ``hostmaster.<zone>.`` (nur wenn die Pruefung es als falsch erkennt).

    Rechte prueft der Aufrufer (``assert_zone_access(..., write=True)``). ``expected_rname`` (optional) = das RNAME,
    das der Aufrufer gesehen hat; weicht der aktuelle Stand ab -> 409 ``soa_changed``. Nichts zu tun -> 409
    ``nothing_to_do``. Fehler nach dem Schreibversuch am Primary werden als Fehler-Audit protokolliert.
    """
    zone_norm = normalize_zone_name(zone_id)
    user_id = getattr(user, "id", None)
    assessment = await check_zone(db, server_name, zone_id, known=known)
    if assessment.reason == REASON_SECONDARY:
        raise SoaRepairError(400, MSG_SECONDARY.format(zone=zone_norm, server=server_name), CODE_SECONDARY)
    if assessment.reason in (REASON_SOA_MISSING, REASON_SOA_UNREADABLE):
        raise SoaRepairError(400, MSG_SOA_UNREADABLE.format(zone=zone_norm), assessment.reason)
    if assessment.ok:
        raise SoaRepairError(409, MSG_NOTHING_TO_DO.format(zone=zone_norm, rname=assessment.current_rname),
                             CODE_NOTHING_TO_DO)
    old_rname = str(assessment.current_rname)
    if expected_rname is not None and name_key(expected_rname) != name_key(old_rname):
        raise SoaRepairError(409, MSG_SOA_CHANGED.format(zone=zone_norm, rname=old_rname), CODE_SOA_CHANGED)
    new_rname = str(assessment.suggested_rname)

    targets, info = await fanout.writable_targets_for_zone(db, zone_id, server_name)
    if not targets:
        hint = info.get(server_name, "")
        if hint.startswith("not loaded"):
            raise SoaRepairError(503, MSG_SERVER_NOT_LOADED.format(server=server_name), CODE_SERVER_NOT_LOADED)
        raise SoaRepairError(403, str(fanout.read_only_error(server_name).detail), CODE_READ_ONLY)

    key = rr_key(zone_norm, "SOA")
    capture = PrimaryCapture(server_name, [key])
    fan = await fanout.apply_rrsets(
        db, server_name, zone_id, build=capture.wrap(rname_builder(zone_norm, old_rname, new_rname)),
        targets=targets, info=info, read_rrset=(zone_norm, "SOA"),
    )
    old_content = str(assessment.soa_content or "")
    payload = list(fan.per_server_rrsets.get(server_name) or [])
    new_content = str(((payload[0].get("records") or [{}])[0]).get("content", "")) if payload else old_content
    legacy = {"type": "SOA", "old": old_content, "new": new_content}
    extra = {"source": SOURCE, "reason": assessment.reason, "rname_before": old_rname, "rname_after": new_rname}
    change = await describe_change(fan, capture, dict(targets).get(server_name), zone_id, zone_norm,
                                   legacy=legacy, extra=extra)

    if not fan.primary_success:
        err = _primary_failure(fan, server_name, zone_norm, old_rname)
        await write_audit(db, "UPDATE", "record", zone_norm, user_id=user_id, details=change.details,
                          status="error", error_message=err.audit_text, server_name=server_name, zone_name=zone_norm)
        raise err
    if not payload:
        # Zwischen Pruefung und Schreiben bereits korrigiert (z. B. paralleler Aufruf): kein Write, kein Audit
        raise SoaRepairError(409, MSG_NOTHING_TO_DO.format(zone=zone_norm, rname=new_rname), CODE_NOTHING_TO_DO)

    audit = await write_audit(db, "UPDATE", "record", zone_norm, user_id=user_id, details=change.details,
                              server_name=server_name, zone_name=zone_norm)
    ttl = stored_ttl(payload[0])
    await webhook_outbox.enqueue_event(
        db, "record.updated", actor=user, zone=zone_norm, server=server_name,
        data={"server": server_name, "zone": zone_id, "name": zone_norm, "type": "SOA", "ttl": ttl,
              "old_content": old_content, "new_content": new_content, "source": SOURCE,
              **webhook_changes(change.changes), "fanout": fan.summary},
        audit_log_id=audit.id if audit else None,
    )
    logger.info("SOA-Hostmaster von %s auf %s korrigiert (%s -> %s)", zone_norm, server_name, old_rname, new_rname)
    return RepairOutcome(zone=zone_norm, server=server_name, old_rname=old_rname, new_rname=new_rname,
                         old_content=old_content, new_content=new_content, fanout=fan.caller_summary,
                         audit_id=getattr(audit, "id", None))


# =============================================================================
# Uebersicht aller Zonen (Admin)
# =============================================================================
def _zone_rank(server: str, kind: Any, writable: set[str]) -> int:
    """Vorrang eines Zoneneintrags in der Uebersicht (kleiner = besser).

    0 = keine Sekundaerzone auf einem schreibbaren Server, 1 = keine Sekundaerzone auf einem nur lesenden Server,
    2 = Sekundaerzone (wird nicht geprueft, die Korrektur gehoert auf den Primary).
    """
    if is_secondary_kind(kind):
        return 2
    return 0 if server in writable else 1


async def _zone_servers(db: AsyncSession, allowed_zones: Optional[set[str]]) -> tuple[dict, list[dict], set[str]]:
    """``{zone: (server, kind)}`` – je Zone der Server, auf dem sie geprueft wird.

    Bevorzugt wird je Zone der erste Eintrag, der keine Sekundaerzone ist, auf einem schreibbaren Server, danach
    einer auf einem nur lesenden Server; nur wenn alle Server die Zone als Sekundaerzone (Slave/Secondary/Consumer)
    fuehren, bleibt die Sekundaerzone stehen (``scan_zones`` laesst sie dann aus). Bei gleichem Rang gewinnt der
    erste Server in der Reihenfolge schreibbare Server, dann die uebrigen (je ``pdns_manager.list_servers()``).
    So wird eine Zone, die ein frueher gelisteter Server nur als Sekundaerzone haelt, trotzdem auf ihrem Primary
    geprueft.
    """
    writable = await fanout.writable_server_names(db)
    writable_set = set(writable)
    servers = list(writable) + [n for n in pdns_manager.list_servers() if n not in writable_set]
    found: dict[str, tuple[str, str]] = {}
    ranks: dict[str, int] = {}
    errors: list[dict] = []
    for server in servers:
        try:
            listing = await pdns_manager.get_client(server).list_zones(timeout=READ_TIMEOUT * 3)
        except (PowerDNSAPIError, ValueError) as exc:
            text = pdns_error_text(exc, caller=True) if isinstance(exc, PowerDNSAPIError) else str(exc)
            errors.append({"server": server, "zone": None, "message": text[:300]})
            continue
        for z in listing or []:
            if not isinstance(z, dict):
                continue
            name = normalize_zone_name(str(z.get("name") or z.get("id") or ""))
            if not name:
                continue
            if allowed_zones is not None and name not in allowed_zones:
                continue
            kind = str(z.get("kind") or "")
            rank = _zone_rank(server, kind, writable_set)
            if name in found and ranks[name] <= rank:
                continue
            found[name] = (server, kind)
            ranks[name] = rank
    return found, errors, writable_set


async def scan_zones(db: AsyncSession, *, allowed_zones: Optional[set[str]] = None,
                     limit: int = MAX_SCAN_ZONES) -> dict:
    """Alle (sichtbaren) Zonen pruefen; Rueckgabe wie ``schemas.soa_repair.SoaScanResponse``.

    Begrenzung: hoechstens ``limit`` Zonen (alphabetisch, ``truncated``), ``SCAN_CONCURRENCY`` parallele
    Lesezugriffe. Sekundaerzonen werden nicht geprueft (Korrektur gehoert auf den Primary).
    """
    found, errors, writable = await _zone_servers(db, allowed_zones)
    candidates = sorted((z, s, k) for z, (s, k) in found.items() if not is_secondary_kind(k))
    total = len(candidates)
    candidates = candidates[:max(0, int(limit))]
    known = await configured_nameservers(db)
    sem = asyncio.Semaphore(SCAN_CONCURRENCY)

    async def one(zone: str, server: str):
        async with sem:
            try:
                soa, ns = await read_apex(pdns_manager.get_client(server), zone)
            except (PowerDNSAPIError, ValueError) as exc:
                text = pdns_error_text(exc, caller=True) if isinstance(exc, PowerDNSAPIError) else str(exc)
                return None, {"server": server, "zone": zone, "message": text[:300]}
            return assess_rname(zone, soa_content_of(soa) if soa else None, ns_targets=ns,
                                configured_nameservers=known), None

    results = await asyncio.gather(*(one(z, s) for z, s, _ in candidates))
    issues = []
    for (zone, server, _), (assessment, error) in zip(candidates, results):
        if error is not None:
            errors.append(error)
            continue
        if assessment is not None and assessment.repairable:
            issues.append({"zone": zone, "server": server, "current_rname": assessment.current_rname,
                           "suggested_rname": assessment.suggested_rname, "reason": assessment.reason,
                           "mname": assessment.mname, "writable": server in writable})
    return {"zones": issues, "checked": len(candidates), "total": total, "truncated": total > len(candidates),
            "limit": int(limit), "errors": errors[:100]}
