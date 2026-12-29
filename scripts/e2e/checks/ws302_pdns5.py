"""E2E-Checks fuer PowerDNS 4.9, 5.0 und 5.1 nebeneinander (3.0.2).

Jeder Schritt gilt fuer alle Versionen (``E2E_PDNS_VERSION``, gemischt mit ``E2E_PDNS1_VERSION``/``E2E_PDNS2_VERSION``);
wo sich PowerDNS unterscheidet, steht das im Schritt.

- Umlaute in TXT: anlegen, aendern, loeschen; gespeichert wird ``\\DDD``, angegeben werden darf beides.
- RRset mit Rohwert aus der Zeit vor 5.1: Aenderungen am RRset gehen wieder, der Rohwert wird dabei kodiert.
- Deaktivierte Werte ueberleben Anlegen, Aendern und Loeschen eines anderen Werts (gingen auf 4.9 verloren); aktiv
  angelegt wird ein deaktivierter Wert eingeschaltet.
- Suche: Umlaute finden Rohwerte und ``\\DDD``, Begriffe mit Leerzeichen finden etwas.
- Werte, die PowerDNS umschreibt (``\\;``, lange IPv6-Form), lassen sich mit dem gesendeten Wert wiederfinden – auch
  auf dem zweiten Server.
- Text-Editor (Bulk): HTTPS, LOC und Umlaute; die zweite Vorschau meldet keine Aenderung.
- Verlauf: Zuruecksetzen auf einen Rohwert, ein deaktivierter Wert bleibt.
- Import mit und ohne NS-Records in der Datei, ohne Erfolg -> Fehlerstatus und keine Zone.
- Ab 5.1: maskierter Punkt in einem Namen wird abgelehnt statt veraendert; ein unlesbarer Record sperrt die Zone,
  die Meldung nennt ihn und er laesst sich loeschen. Ohne den Namen gilt das auch fuer 4.9 und 5.0.
- E2E_PDNS_LUA_UPDATES=no: 409 ``lua_updates_disabled``, Hinweis in Bulk- und Import-Vorschau, Import scheitert.
- DNSSEC: Deaktivieren veroeffentlicht einen unveroeffentlichten Schluessel nicht.
- Doppelt gespeicherte Werte (Import an PDNS Manager vorbei) sperren ein RRset nicht; ein Doppel, das erst durch eine
  Aenderung entstuende, bleibt ein Fehler.
- Fehler: unbekannter Server 404, Zone nirgends angelegt ``zone_create_failed``, nicht erreichbarer Server
  ``pdns_unreachable`` – dessen Adresse sehen nur Admins; Suche neben einem unlesbaren Record nie 500.
- NOTIFY fuer eine Native-Zone, Zone mit Punycode-TLD.
"""
from __future__ import annotations

import secrets
from urllib.parse import quote

NS = "ns1.e2e.test."
SETTING = "enable-lua-record-updates"


def _z(zone: str) -> str:
    return quote(zone, safe=".")


def _at_least(ctx, srv: str, *version: int) -> bool:
    return tuple(int(x) for x in ctx.pdns.version(srv).split("-")[0].split(".")[:2]) >= version


def _track(ctx, prefix: str) -> str:
    """Eindeutiger Zonenname, der am Ende auf beiden Servern geloescht wird."""
    zone = ctx.unique_zone(prefix)

    def drop():
        ctx.api("DELETE", f"zones/ns1/{_z(zone)}")
        for srv in ctx.pdns.servers:
            ctx.pdns.delete_zone(srv, zone)

    ctx.cleanup(drop, f"Zone {zone} loeschen")
    return zone


def _zone(ctx, prefix: str) -> str:
    zone = _track(ctx, prefix)
    ctx.api("POST", "zones", json={"name": zone, "kind": "Native", "nameservers": [NS]}, expect=200)
    return zone


def _raw_zone(ctx, prefix: str, lines: str) -> str:
    """Zone an PDNS Manager vorbei aus Zonendatei-Text; PowerDNS uebernimmt Rohwerte dabei in jeder Version."""
    zone = _track(ctx, prefix)
    for srv in ctx.pdns.servers:
        ctx.pdns.request(srv, "POST", "/zones", {"name": zone, "kind": "Native", "nameservers": [NS], "zone": lines,
                                                 "soa_edit_api": "DEFAULT"}, expect=201)
    return zone


def _add(ctx, zone: str, label: str, rtype: str, content: str, *, disabled=False, expect=200):
    return ctx.api("POST", f"records/ns1/{_z(zone)}", expect=expect, json={
        "name": f"{label}.{zone}", "type": rtype, "ttl": 300, "records": [{"content": content, "disabled": disabled}]})


def _put(ctx, zone: str, label: str, rtype: str, old: str, new: str, expect=200, *, disabled=False):
    return ctx.api("PUT", f"records/ns1/{_z(zone)}", expect=expect, json={
        "name": f"{label}.{zone}", "type": rtype, "ttl": 300, "old_content": old, "new_content": new,
        "disabled": disabled})


def _del(ctx, zone: str, label: str, rtype: str, content: str | None = None, expect=200):
    return ctx.api("DELETE", f"records/ns1/{_z(zone)}/delete", expect=expect,
                   json={"name": f"{label}.{zone}", "type": rtype, "content": content})


def _done_everywhere(ctx, resp, what: str) -> None:
    """Jeder Server meldet ``saved``/``deleted`` (nicht ``skipped``, ``error: ...``)."""
    details = resp.json()["details"]
    got = {s: v for s, v in details.get("fanout", details).items() if s in ctx.pdns.servers}
    ctx.check(set(got) == set(ctx.pdns.servers) and set(got.values()) <= {"saved", "deleted"}, f"{what}: {got}")


def _stored(ctx, srv: str, zone: str, label: str, rtype: str) -> list[tuple[str, bool]]:
    rr = ctx.pdns.rrset(srv, zone, f"{label}.{zone}", rtype) or {}
    return sorted((r["content"], r["disabled"]) for r in rr.get("records", []))


def _all_stored(ctx, zone: str, label: str, rtype: str, expected: list, what: str) -> None:
    want = sorted(x if isinstance(x, tuple) else (x, False) for x in expected)
    for srv in ctx.pdns.servers:
        ctx.eq(_stored(ctx, srv, zone, label, rtype), want, f"{what} ({srv})")


def _no_json(ctx, text: str) -> None:
    ctx.check('{"' not in text, f"rohes JSON in der Meldung: {text}")


# --------------------------------------------------------------------------- Records
def _check_umlauts(ctx, zone: str) -> None:
    with ctx.step("TXT mit Umlauten anlegen, aendern, loeschen"):
        _done_everywhere(ctx, _add(ctx, zone, "txt", "TXT", '"Grüße aus Köln €"'), "Anlegen")
        first = '"Gr\\195\\188\\195\\159e aus K\\195\\182ln \\226\\130\\172"'
        _all_stored(ctx, zone, "txt", "TXT", [first], "kodiert gespeichert")
        # der alte Wert darf in beiden Schreibweisen kommen
        _done_everywhere(ctx, _put(ctx, zone, "txt", "TXT", '"Grüße aus Köln €"', '"Tschüß\t1"'), "Aendern")
        _all_stored(ctx, zone, "txt", "TXT", ['"Tsch\\195\\188\\195\\159\\0091"'], "geaendert")
        _done_everywhere(ctx, _del(ctx, zone, "txt", "TXT", '"Tschüß\\0091"'), "Loeschen")
        _all_stored(ctx, zone, "txt", "TXT", [], "geloescht")

    with ctx.step("Langer TXT-Wert mit Umlauten: Zeichenketten bleiben unter 256 Bytes"):
        _done_everywhere(ctx, _add(ctx, zone, "lang", "TXT", '"' + "ü" * 300 + '"'), "Anlegen")
        for srv in ctx.pdns.servers:
            (content, _), = _stored(ctx, srv, zone, "lang", "TXT")
            chunks = content.strip('"').split('" "')
            ctx.eq([c.count("\\") for c in chunks], [254, 254, 92], f"Bytes je Zeichenkette ({srv})")


def _check_raw_value(ctx) -> None:
    zone = _raw_zone(ctx, "ws302-roh", 't 300 IN TXT "Büro"\nt 300 IN TXT "zwei"\n')
    with ctx.step("RRset mit Rohwert: neuer Wert, Rohwert wird kodiert, Suche und Loeschen in beiden Schreibweisen"):
        _done_everywhere(ctx, _add(ctx, zone, "t", "TXT", '"drei"'), "Wert ergaenzen")
        _all_stored(ctx, zone, "t", "TXT", ['"B\\195\\188ro"', '"zwei"', '"drei"'], "Rohwert repariert")
        zone2 = _raw_zone(ctx, "ws302-roh", f't 300 IN TXT "Büro 7 {zone}"\n')
        _add(ctx, zone, "s", "TXT", f'"Büro 7 {zone}"')
        for srv in ctx.pdns.servers:
            for q in (f"Büro 7 {zone}", f"7 {zone}"):  # roh in zone2, kodiert in zone
                hits = ctx.api("GET", f"search/{srv}?q={quote(q)}", expect=200).json()["results"]
                ctx.eq(sorted(h["name"] for h in hits), sorted([f"s.{zone}", f"t.{zone2}"]), f"Suche {q!r} ({srv})")
        _done_everywhere(ctx, _del(ctx, zone, "t", "TXT", '"Büro"'), "Rohwert loeschen")
        _all_stored(ctx, zone, "t", "TXT", ['"zwei"', '"drei"'], "nur der Wert ist weg")


def _check_duplicates(ctx) -> None:
    # doppelte Leerzeichen gehen beim Import verloren: danach steht zweimal woertlich dasselbe da
    zone = _raw_zone(ctx, "ws302-doppelt", 'a 300 IN TXT "abc"  "d"\na 300 IN TXT "abc" "d"\na 300 IN TXT "x"\n'
                     'b 300 IN TXT "Büro"\nb 300 IN TXT "B\\195\\188ro"\nc 300 IN TXT "a\\;b"\nc 300 IN TXT "a;b"\n')
    with ctx.step("Doppelt gespeicherte Werte: jede Aenderung geht, der Wert steht danach einmal da"):
        _done_everywhere(ctx, _add(ctx, zone, "a", "TXT", '"neu"'), "Anlegen neben woertlichem Doppel")
        _all_stored(ctx, zone, "a", "TXT", ['"abc" "d"', '"neu"', '"x"'], "zusammengefasst")
        _done_everywhere(ctx, _add(ctx, zone, "b", "TXT", '"neu"'), "Anlegen neben Roh- und \\DDD-Wert")
        _all_stored(ctx, zone, "b", "TXT", ['"B\\195\\188ro"', '"neu"'], "zusammengefasst")
        _done_everywhere(ctx, _put(ctx, zone, "c", "TXT", '"a;b"', '"a;b"', disabled=True), "Deaktivieren")
        _all_stored(ctx, zone, "c", "TXT", [('"a;b"', True)], "alle Exemplare deaktiviert")
    with ctx.step("Aendern in einen Wert, den es schon gibt, bleibt ein Fehler"):
        d = _put(ctx, zone, "a", "TXT", '"x"', '"abc" "d"', expect=422).json()["detail"]
        _no_json(ctx, d if isinstance(d, str) else d["message"])
        _all_stored(ctx, zone, "a", "TXT", ['"abc" "d"', '"neu"', '"x"'], "nichts geschrieben")


def _check_rollback(ctx) -> None:
    zone = _raw_zone(ctx, "ws302-verlauf", 't 300 IN TXT "Büro"\nt 300 IN TXT "zwei"\n')
    with ctx.step("Verlauf: Zuruecksetzen auf einen Rohwert, deaktivierter Wert bleibt"):
        ctx.api("POST", f"records/ns1/{_z(zone)}/bulk", expect=200, json={
            "set_disabled": [{"name": f"t.{zone}", "type": "TXT", "content": '"zwei"', "disabled": True}]})
        _put(ctx, zone, "t", "TXT", '"Büro"', '"neu"')
        _all_stored(ctx, zone, "t", "TXT", ['"neu"', ('"zwei"', True)], "vor dem Zuruecksetzen")
        entries = ctx.api("GET", f"zones/ns1/{_z(zone)}/history", expect=200).json()["entries"]
        update = next(e for e in entries if e["action"] == "UPDATE" and e["resource_type"] == "record")
        path = f"zones/ns1/{_z(zone)}/history/{update['id']}"
        prev = ctx.api("GET", f"{path}/rollback-preview", expect=200).json()
        ctx.check(prev["rollbackable"] is True and prev["has_conflicts"] is False, f"Vorschau: {prev}")
        ctx.api("POST", f"{path}/rollback", json={}, expect=200)
        _all_stored(ctx, zone, "t", "TXT", ['"B\\195\\188ro"', ('"zwei"', True)], "nach dem Zuruecksetzen")


def _check_disabled(ctx, zone: str) -> None:
    with ctx.step("Deaktivierter Wert ueberlebt Anlegen, Aendern und Loeschen"):
        off = ("192.0.2.66", True)
        _add(ctx, zone, "aus", "A", "192.0.2.66", disabled=True)
        _add(ctx, zone, "aus", "A", "192.0.2.1")
        _all_stored(ctx, zone, "aus", "A", ["192.0.2.1", off], "nach dem Anlegen")
        _put(ctx, zone, "aus", "A", "192.0.2.1", "192.0.2.2")
        _all_stored(ctx, zone, "aus", "A", ["192.0.2.2", off], "nach dem Aendern")
        _del(ctx, zone, "aus", "A", "192.0.2.2")
        _all_stored(ctx, zone, "aus", "A", [off], "nach dem Loeschen")
        _done_everywhere(ctx, _add(ctx, zone, "aus", "A", "192.0.2.66"), "aktiv anlegen")
        _all_stored(ctx, zone, "aus", "A", ["192.0.2.66"], "eingeschaltet statt nur gespeichert gemeldet")
        _add(ctx, zone, "aus", "A", "192.0.2.67", disabled=True)
        _del(ctx, zone, "aus", "A", "192.0.2.67")
        _del(ctx, zone, "aus", "A", "192.0.2.66")
        _all_stored(ctx, zone, "aus", "A", [], "auch der deaktivierte Wert laesst sich loeschen")


def _check_rewritten(ctx, zone: str) -> None:
    with ctx.step("Umgeschriebene Werte: finden, nicht doppelt anlegen, loeschen"):
        sent = '"v=DMARC1\\; p=none"'  # 5.1 speichert ohne Backslash
        for _ in range(2):
            _done_everywhere(ctx, _add(ctx, zone, "_dmarc", "TXT", sent), "TXT")
            _done_everywhere(ctx, _add(ctx, zone, "v6", "AAAA", "2001:0DB8:0:0::1"), "AAAA")
        _all_stored(ctx, zone, "v6", "AAAA", ["2001:db8::1"], "eine Adresse")
        for srv in ctx.pdns.servers:
            ctx.eq(len(_stored(ctx, srv, zone, "_dmarc", "TXT")), 1, f"ein TXT-Wert ({srv})")
        _done_everywhere(ctx, _put(ctx, zone, "_dmarc", "TXT", sent, '"v=DMARC1\\; p=reject"'), "TXT aendern")
        for srv in ctx.pdns.servers:
            (content, _), = _stored(ctx, srv, zone, "_dmarc", "TXT")
            ctx.eq(content.replace("\\", ""), '"v=DMARC1; p=reject"', f"TXT auf {srv}")
        # Schreibweise des Primary wie in der Oberflaeche, der zweite Server kann eine andere haben
        shown = _stored(ctx, "ns1", zone, "_dmarc", "TXT")[0][0]
        _done_everywhere(ctx, _del(ctx, zone, "_dmarc", "TXT", shown), "TXT loeschen")
        _all_stored(ctx, zone, "_dmarc", "TXT", [], "TXT geloescht")
        _done_everywhere(ctx, _del(ctx, zone, "v6", "AAAA", "2001:DB8::1"), "AAAA loeschen")
        _all_stored(ctx, zone, "v6", "AAAA", [], "AAAA geloescht")


def _check_text_editor(ctx, zone: str) -> None:
    url = f"records/ns1/{_z(zone)}/bulk"
    lines = ['web 300 IN HTTPS 1 . alpn="h2,h3" port=443', "ort 300 IN LOC 50 7 30 N 8 40 50 E 10m",
             'info 300 IN TXT "Büro" "1. Stock"', "tls 300 IN TLSA 3 1 1 " + "ab" * 32]
    body = {"text": {"content": "\n".join(lines), "mode": "merge"}}
    with ctx.step("Text-Editor: HTTPS, LOC, TLSA und Umlaute; zweite Vorschau ohne Aenderung"):
        p = ctx.api("POST", f"{url}/preview", json=body, expect=200).json()
        ctx.eq((p["blocking"], p["issues"], len(p["changes"])), (False, [], 4), "Vorschau")
        _done_everywhere(ctx, ctx.api("POST", url, json=p["ops"], expect=200), "Anwenden")
        _all_stored(ctx, zone, "web", "HTTPS", ["1 . alpn=h2,h3 port=443"], "HTTPS")
        _all_stored(ctx, zone, "info", "TXT", ['"B\\195\\188ro" "1. Stock"'], "TXT")
        ctx.eq(len(_stored(ctx, "ns2", zone, "ort", "LOC")), 1, "LOC")
        p = ctx.api("POST", f"{url}/preview", json=body, expect=200).json()
        ctx.eq(p["changes"], [], "nichts zu tun")


def _check_escaped_dot(ctx, zone: str) -> None:
    value = "a\\.b.e2e.test."
    strict = [s for s in ctx.pdns.servers if _at_least(ctx, s, 5, 1)]
    with ctx.step("Maskierter Punkt in einem Namen: ab 5.1 abgelehnt statt veraendert"):
        r = _add(ctx, zone, "punkt", "CNAME", value, expect=422 if "ns1" in strict else 200)
        if "ns1" in strict:
            ctx.eq(r.json()["detail"]["code"], "name_escape_unsupported", "Code")
        else:
            ctx.check(all("Maskierung" in r.json()["details"][s] for s in strict), f"Fan-out: {r.text}")
        for srv in ctx.pdns.servers:
            want = [] if srv in strict or "ns1" in strict else [(value, False)]
            ctx.eq(_stored(ctx, srv, zone, "punkt", "CNAME"), want, f"gespeichert auf {srv}")
        p = ctx.api("POST", f"records/ns1/{_z(zone)}/bulk/preview", expect=200, json={"ops": {"create": [{
            "name": f"punkt2.{zone}", "type": "CNAME", "ttl": 300, "records": [{"content": value}]}]}}).json()
        ctx.eq([i["params"]["server"] for i in p["issues"] if i["code"] == "name_escape_unsupported"], strict,
               "Bulk-Vorschau")


def _check_unreadable_any(ctx) -> None:
    zone = _track(ctx, "ws302-kaputt")
    ctx.pdns.request("ns1", "POST", "/zones", {"name": zone, "kind": "Native", "nameservers": [NS],
                                               "zone": "x 300 IN A kein-ip\nwww 300 IN A 192.0.2.1\n"})
    with ctx.step("Unlesbarer A-Record: gleicher Fehler in jeder Version, auch beim Export; Loeschen behebt es"):
        named = _at_least(ctx, "ns1", 5, 1)  # erst 5.1 nennt den Record
        for path in (f"records/ns1/{_z(zone)}", f"zones/ns1/{_z(zone)}/export"):
            d = ctx.api("GET", path, expect=422).json()["detail"]
            ctx.eq((d["code"], d.get("record"), d.get("type"), d["server"]),
                   ("zone_record_unreadable", *((f"x.{zone}", "A") if named else (None, None)), "ns1"), path)
            _no_json(ctx, d["message"])
        _del(ctx, zone, "x", "A")
        ctx.check(f"www.{zone}" in ctx.api("GET", f"zones/ns1/{_z(zone)}/export", expect=200).text, "Export")


def _check_unreadable(ctx) -> None:
    if not _at_least(ctx, "ns1", 5, 1):
        return
    zone = _track(ctx, "ws302-kaputt")
    # PowerDNS 5.1 legt die Zone an und meldet erst beim Zuruecklesen 422 – so entsteht der Zustand nach einem Upgrade
    body = {"name": zone, "kind": "Native", "nameservers": [NS], "zone": 'gut 300 IN TXT "ok"\n'
            'sip 300 IN NAPTR 100 10 "u" "E2U+sip" "!^(.*)$!sip:\\1@e2e.test!" .\n'}
    ctx.pdns.request("ns1", "POST", "/zones", body, expect=422)
    with ctx.step("Unlesbarer Record: Meldung nennt ihn, andere bleiben aenderbar, er laesst sich loeschen"):
        for path in (f"records/ns1/{_z(zone)}", f"zones/ns1/{_z(zone)}/detail"):
            d = ctx.api("GET", path, expect=422).json()["detail"]
            ctx.eq((d["code"], d["record"], d["type"], d["server"]),
                   ("zone_record_unreadable", f"sip.{zone}", "NAPTR", "ns1"), path)
            _no_json(ctx, d["message"])
        d = ctx.api("POST", "zones/import/preview", json={"name": zone, "content": "$TTL 60\na IN A 192.0.2.1\n"},
                    expect=422).json()["detail"]
        ctx.eq(d["code"], "zone_record_unreadable", "Import-Vorschau")
        _put(ctx, zone, "gut", "TXT", '"ok"', '"geändert"')
        _del(ctx, zone, "sip", "NAPTR")
        ctx.api("GET", f"records/ns1/{_z(zone)}", expect=200)
        ctx.eq(_stored(ctx, "ns1", zone, "gut", "TXT"), [('"ge\\195\\164ndert"', False)], "anderer Record")


# --------------------------------------------------------------------------- Import
def _check_import(ctx) -> None:
    soa = "@ 3600 IN SOA ns1.e2e.test. hostmaster.e2e.test. 1 10800 3600 604800 3600\n"
    with_ns = soa + "@ 3600 IN NS ns1.e2e.test.\nwww 300 IN A 192.0.2.1\n"
    without_ns = 'www 300 IN A 192.0.2.1\nt 300 IN TXT "Büro\\; 1"\n'
    for label, content, nameservers in (("mit NS in der Datei", with_ns, ["ns1.e2e.test"]),
                                        ("mit NS in der Datei, ohne Liste", with_ns, []),
                                        ("ohne NS in der Datei", without_ns, ["ns1.e2e.test"]),
                                        ("ohne NS und ohne Liste", without_ns, [])):
        zone = _track(ctx, "ws302-imp")
        with ctx.step(f"Import {label}"):
            r = ctx.api("POST", "zones/import", expect=200,
                        json={"name": zone.rstrip("."), "content": content, "nameservers": nameservers})
            ctx.eq(set(r.json()["details"].values()) <= {"imported"}, True, f"details: {r.text}")
            for srv in ctx.pdns.servers:
                ctx.eq(ctx.pdns.contents(srv, zone, f"www.{zone}", "A"), ["192.0.2.1"], f"A auf {srv}")
                ns = [NS] if "NS " in content or nameservers else []
                ctx.eq(ctx.pdns.contents(srv, zone, zone, "NS"), ns, f"NS auf {srv}")
            p = ctx.api("POST", "zones/import/preview", json={"name": zone, "content": "$TTL 300\n" + content},
                        expect=200).json()
            ctx.eq((p["zone_exists"], p["would_add_total"], p["lua_updates_blocked"]), (True, 0, []), f"Vorschau: {p}")

    zone = _track(ctx, "ws302-imp")
    with ctx.step("Import ohne Erfolg: Fehlerstatus, Grund je Server, keine Zone"):
        # PowerDNS legt die Zone in jeder Version an und scheitert dann beim Zuruecklesen; das Panel raeumt auf
        d = ctx.api("POST", "zones/import", json={"name": zone, "content": "www 300 IN A kein-ip\n"},
                    expect=422).json()["detail"]
        ctx.check("kein-ip" in d["message"], f"Grund fehlt: {d}")
        ctx.eq((d["code"], sorted(d["results"])), ("zone_import_failed", ["ns1", "ns2"]), f"Fehlerobjekt: {d}")
        ctx.check(all(v.startswith("error: ") for v in d["results"].values()), f"results: {d}")
        _no_json(ctx, d["message"])
        for srv in ctx.pdns.servers:
            ctx.check(ctx.pdns.request(srv, "GET", f"/zones/{_z(zone)}?rrsets=false").status == 404, f"Zone auf {srv}")

    zone = _track(ctx, "ws302-imp")
    with ctx.step("Import mit unlesbarem Record laesst auf 5.1 keine kaputte Zone zurueck"):
        strict = [s for s in ctx.pdns.servers if _at_least(ctx, s, 5, 1)]
        content = without_ns + 'x 300 IN TXT "re \\1 x"\n'
        r = ctx.api("POST", "zones/import", json={"name": zone, "content": content},
                    expect=422 if len(strict) == len(ctx.pdns.servers) else 200)
        for srv in ctx.pdns.servers:
            status = ctx.pdns.request(srv, "GET", f"/zones/{_z(zone)}?rrsets=false").status
            ctx.eq(status, 404 if srv in strict else 200, f"Zone auf {srv}")
        ctx.check(not strict or f"x.{zone}" in r.text, f"Meldung nennt den Record nicht: {r.text}")


# --------------------------------------------------------------------------- Fehlerantworten
def _user(ctx, zone: str):
    """Eigener Nicht-Admin mit Schreibrecht auf ``zone``."""
    name, password = ctx.unique("ws302-user"), "Ws302-" + secrets.token_urlsafe(12)
    created = ctx.admin_session.post("auth/users", expect=(200, 201), json={
        "username": name, "password": password, "role": "user", "must_change_password": False}).json()
    uid = created.get("id") or created["user"]["id"]
    ctx.cleanup(lambda: ctx.admin_session.delete(f"auth/users/{uid}"), f"Benutzer {name} loeschen")
    ctx.set_user_zones(uid, {zone: "manage"})
    return ctx.session(name, password)


def _check_unknown_server(ctx, zone: str, user) -> None:
    rec = {"name": f"www.{zone}", "type": "A"}
    writes = (("POST", "", {**rec, "ttl": 300, "records": [{"content": "192.0.2.1"}]}),
              ("PUT", "", {**rec, "ttl": 300, "old_content": "192.0.2.1", "new_content": "192.0.2.2"}),
              ("DELETE", "/delete", rec))
    with ctx.step("Schreiben auf einen unbekannten Server: 404; ohne Zonenrecht 403 wie bei jedem Server"):
        for method, path, body in writes:
            r = user.request(method, f"records/gibtsnicht/{_z(zone)}{path}", json_body=body, expect=404)
            ctx.check("gibtsnicht" in r.json()["detail"], r.text)
            answers = {user.request(method, f"records/{srv}/fremd.e2e.test.{path}", expect=403, json_body={
                **body, "name": "www.fremd.e2e.test."}).text for srv in ("ns1", "gibtsnicht")}
            ctx.eq(len(answers), 1, f"gleiche Antwort: {answers}")


def _check_create_failed(ctx) -> None:
    zone = _track(ctx, "ws302-neu")
    with ctx.step("Zone, die kein Server anlegt: Fehlerstatus und Grund je Server"):
        d = ctx.api("POST", "zones", json={"name": zone, "kind": "Slave", "masters": ["kein-ip"]},
                    expect=422).json()["detail"]
        ctx.eq((d["code"], sorted(d["results"])), ("zone_create_failed", ["ns1", "ns2"]), f"Fehlerobjekt: {d}")
        ctx.check(all(v.startswith("error: ") and "kein-ip" in v for v in d["results"].values()), f"results: {d}")
        ctx.check(zone in d["message"] and "ns2: " in d["message"], f"Meldung: {d['message']}")
        _no_json(ctx, d["message"])
        for srv in ctx.pdns.servers:
            ctx.check(ctx.pdns.zone(srv, zone) is None, f"Zone auf {srv}")

    zone = f"{ctx.unique('ws302')}.xn--p1ai."
    ctx.cleanup(lambda: [ctx.pdns.delete_zone(srv, zone) for srv in ctx.pdns.servers], f"Zone {zone} loeschen")
    with ctx.step("Zone mit Punycode-TLD; NOTIFY nimmt PowerDNS auch fuer Native an"):
        r = ctx.api("POST", "zones", json={"name": zone, "kind": "Native", "nameservers": [NS]}, expect=200)
        ctx.eq(r.json()["details"], {srv: "created" for srv in ctx.pdns.servers}, "details")
        ctx.api("POST", f"zones/ns1/{_z(zone)}/notify", json={}, expect=200)
        ctx.api("DELETE", f"zones/ns1/{_z(zone)}", expect=200)


def _check_search_unreadable(ctx, user) -> None:
    zone = _track(ctx, "ws302-suche")
    ctx.pdns.request("ns1", "POST", "/zones", {"name": zone, "kind": "Native", "nameservers": [NS],
                                               "zone": "geheim 300 IN A kein-ip\n"})
    with ctx.step("Suche trifft einen unlesbaren Record: kein 500, Nicht-Admins erfahren nicht, welcher es ist"):
        path = f"search/ns1?q={quote('*' + zone.split('.')[0] + '*')}"
        r = user.request("GET", path, expect=422)
        ctx.check(zone not in r.text and "kein-ip" not in r.text, f"Antwort nennt die fremde Zone: {r.text}")
        ctx.eq(ctx.api("GET", path, expect=422).json()["detail"]["code"], "zone_record_unreadable", "Admin")
        r = user.request("GET", path.replace("/ns1", ""), expect=200).json()["servers"]["ns1"]
        ctx.check(r["error"] and zone not in r["error"], f"Suche ueber alle Server: {r}")


def _check_unreachable(ctx, zone: str, user) -> None:
    name, host = ctx.unique("ws302-weg"), "pdns-intern.e2e.test"
    sid = ctx.admin_session.post("settings/servers", expect=201, json={
        "name": name, "url": f"http://{host}:8081", "api_key": "x", "allow_writes": False}).json()["id"]
    ctx.cleanup(lambda: ctx.admin_session.delete(f"settings/servers/{sid}"), "Testserver loeschen")
    with ctx.step("Nicht erreichbarer Server: 503 mit Code, seine Adresse nur fuer Admins"):
        for path in (f"servers/{name}", f"zones/{name}", f"records/{name}/{_z(zone)}", f"zones/{name}/{_z(zone)}/detail",
                     f"zones/{name}/{_z(zone)}/export", f"dnssec/{name}/{_z(zone)}/ds", f"search/{name}?q=x"):
            r = user.request("GET", path, expect=503)
            ctx.eq(r.json()["detail"]["code"], "pdns_unreachable", path)
            ctx.check(host not in r.text and name in r.json()["detail"]["message"], f"{path}: {r.text}")
        for path in ("servers", "search?q=x", f"zones/ns1/{_z(zone)}/propagation", f"dnssec/ns1/{_z(zone)}/status"):
            r = user.request("GET", path, expect=200)
            ctx.check(host not in r.text, f"{path}: {r.text}")
        r = ctx.admin_session.request("GET", f"records/{name}/{_z(zone)}", expect=503)
        ctx.check(f"http://{host}:8081" in r.json()["detail"]["message"], f"Admin: {r.text}")
        ctx.admin_session.delete(f"settings/servers/{sid}", expect=200)


# --------------------------------------------------------------------------- LUA-Sperre
def _check_lua_off(ctx, zone: str, locked: list[str]) -> None:
    lua = "A \"pickrandom({'192.0.2.50'})\""
    with ctx.step(f"LUA gesperrt auf {', '.join(locked)}: Bulk-Vorschau und Bulk"):
        ops = {"create": [{"name": f"geo{i}.{zone}", "type": "LUA", "ttl": 60, "records": [{"content": lua}]}
                          for i in (1, 2)]}
        p = ctx.api("POST", f"records/ns1/{_z(zone)}/bulk/preview", json={"ops": ops}, expect=200).json()
        issues = [i for i in p["issues"] if i["code"] == "lua_updates_disabled"]
        ctx.eq([(i["severity"], i["params"]) for i in issues], [("error", {"server": s}) for s in locked], "Hinweise")
        ctx.eq(p["blocking"], True, "Vorschau blockiert")
        r = ctx.api("POST", f"records/ns1/{_z(zone)}/bulk", json=ops, expect=409 if "ns1" in locked else 200).json()
        if "ns1" in locked:
            ctx.eq((r["detail"]["code"], r["detail"]["server"]), ("lua_updates_disabled", "ns1"), "409-Objekt")
            texts = [r["detail"]["message"]]
        else:
            texts = [r["details"]["fanout"][srv] for srv in locked]
        for text in texts:
            ctx.check(SETTING in text, f"Meldung nennt {SETTING} nicht: {text}")
            _no_json(ctx, text)
        for srv in locked:
            ctx.eq(_stored(ctx, srv, zone, "geo1", "LUA"), [], f"nichts gespeichert auf {srv}")

    imp = _track(ctx, "ws302-lua")
    with ctx.step("LUA gesperrt: Import-Vorschau nennt die Server, der Import scheitert dort"):
        content = f"$TTL 300\nwww IN A 192.0.2.1\ngeo 60 IN LUA {lua}\n"
        p = ctx.api("POST", "zones/import/preview", json={"name": imp, "content": content}, expect=200).json()
        ctx.eq(p["lua_updates_blocked"], locked, "lua_updates_blocked")
        r = ctx.api("POST", "zones/import", json={"name": imp, "content": content},
                    expect=422 if len(locked) == len(ctx.pdns.servers) else 200)
        ctx.check(SETTING in r.text, f"Meldung nennt {SETTING} nicht: {r.text}")
        for srv in ctx.pdns.servers:
            ctx.eq(ctx.pdns.zone(srv, imp) is None, srv in locked, f"Zone auf {srv}")


# --------------------------------------------------------------------------- DNSSEC
def _check_key_publication(ctx, zone: str) -> None:
    base = f"dnssec/ns1/{_z(zone)}"
    with ctx.step("Schluessel deaktivieren veroeffentlicht ihn nicht"):
        ctx.api("POST", f"{base}/enable", json={}, expect=200)
        key = ctx.api("POST", f"{base}/keys", json={"keytype": "csk", "active": True, "published": False},
                      expect=200).json()["details"]["key"]
        d = ctx.api("PUT", f"{base}/keys/{key['id']}", json={"active": False}, expect=200).json()["details"]
        ctx.eq(d["serial_auto"], _at_least(ctx, "ns1", 5, 0), "serial_auto (ab 5.0 erhoeht PowerDNS selbst)")
        got = ctx.pdns.request("ns1", "GET", f"/zones/{_z(zone)}/cryptokeys/{key['id']}", expect=200).json()
        ctx.eq((got["active"], got["published"]), (False, False), "Schluessel in PowerDNS")


def check_fresh(ctx) -> None:
    ctx.log("PowerDNS " + ", ".join(f"{s} {ctx.pdns.version(s)}" for s in ctx.pdns.servers))
    zone = _zone(ctx, "ws302")
    _check_umlauts(ctx, zone)
    _check_raw_value(ctx)
    _check_disabled(ctx, zone)
    _check_rewritten(ctx, zone)
    _check_text_editor(ctx, zone)
    _check_duplicates(ctx)
    _check_rollback(ctx)
    _check_escaped_dot(ctx, zone)
    _check_unreadable_any(ctx)
    _check_unreadable(ctx)
    _check_import(ctx)
    user = _user(ctx, zone)
    _check_unknown_server(ctx, zone, user)
    _check_create_failed(ctx)
    _check_search_unreadable(ctx, user)
    _check_unreachable(ctx, zone, user)
    locked = [s for s in ctx.pdns.servers if not ctx.pdns.lua_updates(s)]
    if locked:
        _check_lua_off(ctx, zone, locked)
    _check_key_publication(ctx, zone)
