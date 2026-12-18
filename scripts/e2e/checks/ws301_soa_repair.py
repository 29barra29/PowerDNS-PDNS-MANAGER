"""E2E-Checks fuer die SOA-Hostmaster-Reparatur (3.0.1, ``routers/soa_repair.py``).

Die Versionen 2.2.0 bis 2.4.1 setzten beim Anlegen einer Zone mit mindestens zwei Nameservern den zweiten
Nameserver als SOA-RNAME. 3.0.1 findet solche Zonen (``GET /zones/maintenance/soa-check``, Admin) und setzt
nur das RNAME auf ``hostmaster.<zone>.`` (``POST /zones/maintenance/soa-repair`` bzw. je Zone
``POST /zones/{server}/{zone}/soa-repair``), auf allen schreibbaren Servern.

- Upgrade: ``seed_241.py`` legt ``soa-legacy.e2e-seed.test.`` ueber den Zonen-Endpunkt des Altstands an
  (``ctx.seed["soa_legacy"]``). Nach dem Upgrade listet die Uebersicht die Zone, die Sammel-Reparatur korrigiert
  sie auf ns1 und ns2 (nur das RNAME), danach meldet die Pruefung ok; nach dem zweiten Start bleibt es dabei.
- Neuinstallation: eine mit dem aktuellen Stand angelegte Zone ist nicht betroffen; nach einem von Hand (direkt
  in PowerDNS) gesetzten Alt-RNAME findet die Pruefung sie, die Einzel-Reparatur korrigiert sie. Sammelanfragen
  mit mehr als 25 Zonen lehnt die API ab (422).
"""
from __future__ import annotations

import json
from urllib.parse import quote

MAX_BULK_ZONES = 25
WRONG_REASONS = ("rname_is_mname", "rname_is_zone_ns", "rname_is_configured_ns")


def _z(zone: str) -> str:
    return quote(zone, safe=".")


def _key(name) -> str:
    return str(name or "").strip().lower().rstrip(".")


def _soa(ctx, srv: str, zone: str) -> tuple[str, int]:
    rr = ctx.pdns.rrset(srv, zone, zone, "SOA")
    ctx.check(rr and rr.get("records"), f"kein SOA fuer {zone} auf {srv}")
    return rr["records"][0]["content"], rr.get("ttl")


def _scan(ctx, **kw) -> dict:
    res = ctx.api("GET", "zones/maintenance/soa-check", expect=200, **kw).json()
    ctx.check(isinstance(res.get("zones"), list), f"Antwort ohne zones: {res}")
    return res


def _issue(res: dict, zone: str):
    return next((z for z in res["zones"] if _key(z.get("zone")) == _key(zone)), None)


def _check_only_rname_changed(ctx, before: dict, zone: str, new_rname: str) -> dict:
    """SOA je Server: RNAME neu, MNAME/Timer/TTL wie vorher, Serial nicht kleiner. Rueckgabe: SOA je Server."""
    after = {}
    for srv in ctx.pdns.servers:
        content, ttl = _soa(ctx, srv, zone)
        old, new = before[srv][0].split(), content.split()
        ctx.eq(_key(new[1]), _key(new_rname), f"RNAME auf {srv}")
        ctx.eq((new[0], new[3:]), (old[0], old[3:]), f"MNAME und Timer auf {srv}")
        ctx.check(int(new[2]) >= int(old[2]), f"Serial auf {srv} kleiner geworden: {old[2]} -> {new[2]}")
        ctx.eq(ttl, before[srv][1], f"TTL des SOA auf {srv}")
        after[srv] = content
    return after


def _check_audit(ctx, zone: str, old_rname: str, new_rname: str) -> None:
    rows = ctx.db("SELECT details, status FROM audit_logs WHERE zone_name = %s AND action = 'UPDATE' "
                  "AND resource_type = 'record' ORDER BY id DESC LIMIT 5", (zone,))
    found = []
    for row in rows:
        details = row["details"]
        if isinstance(details, (bytes, str)):
            details = json.loads(details)
        if (details or {}).get("source") == "soa_repair":
            found.append((row["status"], details))
    ctx.check(found, f"kein Audit-Eintrag mit source soa_repair fuer {zone}: {rows}")
    status, details = found[0]
    ctx.eq(status, "success", "Audit-Status")
    ctx.eq((_key(details.get("rname_before")), _key(details.get("rname_after"))),
           (_key(old_rname), _key(new_rname)), "Audit rname_before/rname_after")


# ---------------------------------------------------------------------------------------------
# Neuinstallation
# ---------------------------------------------------------------------------------------------
def check_fresh(ctx) -> None:
    zone = ctx.unique_zone("soa")
    ns = ["ns1.e2e.test.", "ns2.e2e.test."]
    hostmaster = f"hostmaster.{zone}"

    def _drop():
        for srv in ctx.pdns.servers:
            ctx.api("DELETE", f"zones/{srv}/{_z(zone)}")
            if ctx.pdns.zone(srv, zone) is not None:
                ctx.pdns.delete_zone(srv, zone)

    ctx.cleanup(_drop, f"Zone {zone} entfernen")

    with ctx.step("Zone mit zwei Nameservern (aktueller Stand) ist nicht betroffen"):
        ctx.api("POST", "zones", json={"name": zone, "kind": "Native", "nameservers": ns}, expect=200)
        for srv in ctx.pdns.servers:
            ctx.eq(_key(_soa(ctx, srv, zone)[0].split()[1]), _key(hostmaster), f"RNAME nach dem Anlegen auf {srv}")
        res = ctx.api("GET", f"zones/ns1/{_z(zone)}/soa-check", expect=200).json()
        ctx.eq((res["ok"], res["reason"], _key(res["suggested_rname"])), (True, None, _key(hostmaster)), "soa-check")
        ctx.check(_issue(_scan(ctx), zone) is None, "neue Zone in der Uebersicht gelistet")

    with ctx.step("Alt-RNAME wie aus 2.2.0 bis 2.4.1 (direkt in PowerDNS) wird erkannt"):
        before = {}
        for srv in ctx.pdns.servers:
            content, ttl = _soa(ctx, srv, zone)
            parts = content.split()
            parts[1] = ns[1]
            ctx.pdns.request(srv, "PATCH", f"/zones/{_z(zone)}", {"rrsets": [{
                "name": zone, "type": "SOA", "ttl": ttl, "changetype": "REPLACE",
                "records": [{"content": " ".join(parts), "disabled": False}]}]}, expect=(200, 204))
            before[srv] = _soa(ctx, srv, zone)
            ctx.eq(_key(before[srv][0].split()[1]), _key(ns[1]), f"Alt-RNAME auf {srv}")
        res = ctx.api("GET", f"zones/ns1/{_z(zone)}/soa-check", expect=200).json()
        ctx.eq((res["ok"], res["reason"], _key(res["current_rname"])), (False, "rname_is_zone_ns", _key(ns[1])),
               "soa-check mit Alt-RNAME")
        issue = _issue(_scan(ctx), zone)
        ctx.check(issue is not None, "Zone fehlt in der Uebersicht")
        ctx.check(issue["server"] in ctx.pdns.servers and issue["writable"] is True, f"Eintrag: {issue}")

    with ctx.step("Sammelanfrage mit mehr als 25 Zonen -> 422"):
        items = [{"server": "ns1", "zone": f"z{i}.{zone}"} for i in range(MAX_BULK_ZONES + 1)]
        ctx.api("POST", "zones/maintenance/soa-repair", json={"zones": items}, expect=422)
        ctx.eq(_key(_soa(ctx, "ns1", zone)[0].split()[1]), _key(ns[1]), "nichts geschrieben")

    with ctx.step("Reparatur der Zone: falsches expected_rname -> 409, danach nur RNAME korrigiert"):
        r = ctx.api("POST", f"zones/ns1/{_z(zone)}/soa-repair", json={"expected_rname": "ns9.e2e.test."},
                    expect=409).json()
        ctx.eq(r["detail"]["code"], "soa_changed", "Code bei abweichendem expected_rname")
        res = ctx.api("POST", f"zones/ns1/{_z(zone)}/soa-repair", json={"expected_rname": ns[1]}, expect=200).json()
        ctx.eq((res["status"], _key(res["old_rname"]), _key(res["new_rname"])),
               ("repaired", _key(ns[1]), _key(hostmaster)), "Ergebnis")
        ctx.eq(res["fanout"], {srv: "saved" for srv in ctx.pdns.servers}, "fanout")
        _check_only_rname_changed(ctx, before, zone, hostmaster)
        _check_audit(ctx, zone, ns[1], hostmaster)

    with ctx.step("Zweite Pruefung: ok, erneute Reparatur 409 nothing_to_do"):
        res = ctx.api("GET", f"zones/ns1/{_z(zone)}/soa-check", expect=200).json()
        ctx.eq((res["ok"], res["reason"]), (True, None), "soa-check nach der Reparatur")
        ctx.check(_issue(_scan(ctx), zone) is None, "Zone nach der Reparatur noch gelistet")
        r = ctx.api("POST", f"zones/ns1/{_z(zone)}/soa-repair", json={}, expect=409).json()
        ctx.eq(r["detail"]["code"], "nothing_to_do", "Code bei erneuter Reparatur")


# ---------------------------------------------------------------------------------------------
# Upgrade 2.4.1 -> aktueller Stand
# ---------------------------------------------------------------------------------------------
def _legacy(ctx) -> dict:
    legacy = ctx.seed.get("soa_legacy") or {}
    if not legacy.get("zone"):
        ctx.fail("Seed ohne soa_legacy (seed_241.py legt die Zone ueber den Zonen-Endpunkt des Altstands an)")
    return legacy


def check_upgrade(ctx) -> None:
    legacy = _legacy(ctx)
    zone, ns = legacy["zone"], legacy["nameservers"]
    hostmaster = f"hostmaster.{zone}"
    source = ctx.seed.get("source_version")

    with ctx.step("Seed: Zone des Altstands unveraendert in PowerDNS"):
        before = {}
        for srv in ctx.pdns.servers:
            before[srv] = _soa(ctx, srv, zone)
            ctx.eq(before[srv][0], legacy["soa"][srv], f"SOA auf {srv} wie nach dem Seed")

    if not legacy.get("rname_is_second_ns"):
        with ctx.step(f"Altstand {source} setzt kein falsches RNAME: Zone nicht gelistet"):
            ctx.check(_issue(_scan(ctx), zone) is None, "Zone gelistet, obwohl der Altstand korrekt anlegte")
        ctx.skip(f"Altstand {source} ohne den RNAME-Fehler (RNAME {legacy.get('rname')}) – keine Reparatur noetig")

    with ctx.step("Uebersicht (Admin) listet die Zone, Seed-Zonen ohne Fehler nicht"):
        res = _scan(ctx)
        issue = _issue(res, zone)
        ctx.check(issue is not None, f"Zone {zone} fehlt in der Uebersicht: {res}")
        ctx.eq((_key(issue["current_rname"]), _key(issue["suggested_rname"])), (_key(ns[1]), _key(hostmaster)),
               "current/suggested")
        ctx.check(issue["reason"] in WRONG_REASONS, f"reason: {issue}")
        ctx.check(issue["server"] in ctx.pdns.servers and issue["writable"] is True, f"Eintrag: {issue}")
        for key, other in (ctx.seed.get("zones") or {}).items():
            ctx.check(_issue(res, other) is None, f"Seed-Zone {key} ({other}) faelschlich gelistet")
        ctx.eq(res["errors"], [], "Fehler der Uebersicht")
        ctx.check(res["checked"] >= 4 and res["truncated"] is False, f"checked/truncated: {res}")

    with ctx.step("Benutzerin ohne Admin-Recht: Uebersicht 403"):
        ctx.api("GET", "zones/maintenance/soa-check", token=ctx.user_token, expect=403)

    with ctx.step("Einzelpruefung meldet das falsche RNAME"):
        res = ctx.api("GET", f"zones/{issue['server']}/{_z(zone)}/soa-check", expect=200).json()
        ctx.eq((res["ok"], _key(res["current_rname"])), (False, _key(ns[1])), "soa-check")

    with ctx.step("Sammel-Reparatur korrigiert nur das RNAME auf allen Servern"):
        res = ctx.api("POST", "zones/maintenance/soa-repair", expect=200, json={"zones": [
            {"server": issue["server"], "zone": zone, "expected_rname": issue["current_rname"]}]}).json()
        ctx.eq((res["repaired"], res["unchanged"], res["failed"]), (1, 0, 0), f"Zaehler: {res}")
        (item,) = res["results"]
        ctx.eq((item["status"], _key(item["old_rname"]), _key(item["new_rname"])),
               ("repaired", _key(ns[1]), _key(hostmaster)), "Ergebnis")
        ctx.eq(item["fanout"], {srv: "saved" for srv in ctx.pdns.servers}, "fanout")
        after = _check_only_rname_changed(ctx, before, zone, hostmaster)
        _check_audit(ctx, zone, ns[1], hostmaster)

    with ctx.step("Zweite Pruefung meldet ok"):
        ctx.check(_issue(_scan(ctx), zone) is None, "Zone nach der Reparatur noch gelistet")
        res = ctx.api("GET", f"zones/{issue['server']}/{_z(zone)}/soa-check", expect=200).json()
        ctx.eq((res["ok"], res["reason"], _key(res["current_rname"])), (True, None, _key(hostmaster)), "soa-check")
        r = ctx.api("POST", f"zones/{issue['server']}/{_z(zone)}/soa-repair", json={}, expect=409).json()
        ctx.eq(r["detail"]["code"], "nothing_to_do", "erneute Reparatur")

    ctx.state["ws301_soa_repair"] = {"zone": zone, "soa": after}


def check_upgrade_restart(ctx) -> None:
    info = ctx.state.get("ws301_soa_repair")
    if not info:
        ctx.skip("keine Reparatur aus check_upgrade (Altstand ohne Fehler oder Modul dort fehlgeschlagen)")
    zone = info["zone"]
    with ctx.step("Nach dem zweiten Start: SOA unveraendert korrigiert, Zone nicht gelistet"):
        for srv in ctx.pdns.servers:
            ctx.eq(_soa(ctx, srv, zone)[0], info["soa"][srv], f"SOA auf {srv}")
        ctx.check(_issue(_scan(ctx), zone) is None, "Zone nach dem Neustart wieder gelistet")
