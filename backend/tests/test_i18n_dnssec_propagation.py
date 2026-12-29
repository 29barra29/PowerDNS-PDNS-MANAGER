"""Uebersetzte Meldungen von DNSSEC, Propagation, PTR, SOA-Reparatur und DNS-Selbsttest (3.0.2).

Jeder Fall laeuft an der echten App ohne ``X-UI-Language`` (deutscher Text wie in 3.0.1) und in allen sechs Sprachen.
Caches halten ``Msg``-Objekte: Zwei Sprachen nacheinander bekommen aus demselben Cache-Eintrag je ihren Text. Audit
und Datenbank bleiben deutsch, egal welche Sprache die Anfrage verlangt.
"""
from __future__ import annotations

import asyncio
import json
import os
import socket
from types import SimpleNamespace
from typing import Any, Callable, NamedTuple, Optional

os.environ.setdefault("JWT_SECRET_KEY", "testsecret")
os.environ.setdefault("DATABASE_URL", "mysql+aiomysql://x:y@127.0.0.1:3306/z")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from authfakes import FakeSession, make_user  # noqa: E402
from dbutil import requires_db  # noqa: E402
from dnssec_fakes import DetachedAudits, EventRecorder, FakePdnsClient, pdns_error  # noqa: E402
from fakes.pdns import FakePowerDNSClient, make_zone, rr  # noqa: E402
from app.core.auth import get_admin_session_user, get_admin_user, get_current_user  # noqa: E402
from app.core.database import get_db  # noqa: E402
from app.i18n import LANGUAGES, M, Msg, core, use_language  # noqa: E402
from app.main import app  # noqa: E402
from app.schemas.dns import MessageResponse  # noqa: E402
from app.schemas.dyndns import PtrLookupResponse  # noqa: E402
from app.services import audit as audit_service  # noqa: E402
from app.services import dns_selfcheck, dnssec_logic, dnssec_parent, dnssec_parse, dnssec_service  # noqa: E402
from app.services import propagation as prop  # noqa: E402
from app.services import ptr as ptr_service  # noqa: E402
from app.services import system_settings, webhook_outbox, zone_index  # noqa: E402
from app.services.pdns_client import PowerDNSAPIError, pdns_manager  # noqa: E402

Z = "example.com."
API = "/api/v1"
D = f"{API}/dnssec/srv1/{Z}"
P = f"{API}/zones/srv1/{Z}/propagation"
OTHERS = ("sr", "hr", "bs", "hu")
SOA_WRONG = "ns1.example.com. ns2.example.com. 2026100501 10800 3600 604800 3600"


def _keeps_msg(build: Callable[[], Any]) -> bool:
    with use_language("en"):
        return "Timed out" in build().model_dump_json()


# Antwortmodelle anderer Bereiche: solange dort noch ``str`` steht, geht die Uebersetzung beim Serialisieren verloren
needs_message_response = pytest.mark.skipif(
    not _keeps_msg(lambda: MessageResponse(message="x", details={"e": M("Zeitüberschreitung")}))
    or not _keeps_msg(lambda: MessageResponse(message=M("Zeitüberschreitung"))),
    reason="schemas/dns.MessageResponse ist noch nicht auf Text/Tree umgestellt")
needs_ptr_response = pytest.mark.skipif(
    not _keeps_msg(lambda: PtrLookupResponse(ip="192.0.2.1", ptr="x", status="error", detail=M("Zeitüberschreitung"))),
    reason="schemas/dyndns.PtrLookupResponse.detail ist noch nicht Text")


class Env:
    def __init__(self, mp):
        self.mp = mp
        self.pdns = FakePdnsClient("srv1")
        self.pdns.zones[Z]["rrsets"].append(rr("ns1.example.com.", "A", "192.0.2.53"))
        self.servers: dict[str, Any] = {"srv1": self.pdns}
        self.unloaded: dict[str, str] = {}
        mp.setattr(pdns_manager, "clients", self.servers)
        mp.setattr(pdns_manager, "unloaded", self.unloaded)
        self.detached = DetachedAudits()
        mp.setattr(audit_service, "write_audit_detached", self.detached)
        self.events = EventRecorder()
        mp.setattr(webhook_outbox, "enqueue_event", self.events)
        self.settings = prop.PropagationSettings()
        mp.setattr(prop, "load_settings", self.load_settings)
        mp.setattr(prop, "query_dns", self.query)
        mp.setattr(prop, "resolve_ns_addresses", self.resolve)
        self.answers: dict[tuple[str, str], prop.DnsAnswer] = {}
        self.session = FakeSession(user_row=make_user())
        self.client = TestClient(app, raise_server_exceptions=False)

    async def load_settings(self, _db):
        return self.settings

    async def query(self, name, rdtype, server, timeout=3.0, *, recursion=False, origin=None, port=53):
        default = prop.DnsAnswer(rcode="NOERROR", aa=True, values=[], key_tags=[] if rdtype == "DNSKEY" else None)
        return self.answers.get((server, rdtype), default)

    async def resolve(self, ns, *, ipv6, timeout):
        return [], "ns_unresolvable"

    def call(self, case: "Case", language: Optional[str]):
        headers = {} if language is None else {"X-UI-Language": language}
        return self.client.request(case.method, case.url, headers=headers, json=case.json, params=case.params)


@pytest.fixture
def env(monkeypatch):
    prop.reset_for_tests()
    dnssec_service.reset_version_cache()
    zone_index.invalidate()
    e = Env(monkeypatch)

    async def db():
        yield e.session

    for dep in (get_current_user, get_admin_user, get_admin_session_user):
        app.dependency_overrides[dep] = lambda: make_user()
    app.dependency_overrides[get_db] = db
    yield e
    app.dependency_overrides.clear()
    prop.reset_for_tests()
    zone_index.invalidate()


# =====================================================================================================================
# Faelle: Vorbereitung, Anfrage, Fundstelle, Text ohne Header, Englisch, Deutsch mit Header (nur falls anders)
# =====================================================================================================================
class Case(NamedTuple):
    name: str
    setup: Callable[[Env], None]
    method: str
    url: str
    status: int
    get: Callable[[dict], str]
    german: str
    english: str
    german_ui: Optional[str] = None
    json: Any = None
    params: Any = None


def _detail(body):
    return body["detail"]


def _message(body):
    return body["detail"]["message"]


def _validation(body):
    return body["detail"][0]["msg"]


def _nothing(_e):
    return None


def _presigned(e):
    e.pdns.zones[Z]["presigned"] = True


def _one_key(e):
    e.pdns.keys[Z].clear()
    e.pdns.add_key(Z, key_id=1)


def _two_keys(e):
    _one_key(e)
    e.pdns.add_key(Z, active=False, key_id=2)


def _reset(e):
    e.pdns.keys[Z].clear()
    e.pdns.fail_on.clear()
    e.pdns.op_counts.clear()


def _nsec_fails(e):
    _reset(e)
    e.pdns.fail_on["update_zone#1"] = pdns_error(422, "NSEC3 kaputt")


def _unreachable_and_rollback_fails(e):
    _reset(e)
    e.pdns.next_id = 1
    e.pdns.fail_on["add_cryptokey#2"] = PowerDNSAPIError(503, "Connection to http://192.0.2.9:8081 failed", "srv1")
    e.pdns.fail_on["delete_cryptokey"] = pdns_error(500, "delete kaputt")


def _delete_fails(e):
    _reset(e)
    _two_keys(e)
    e.pdns.fail_on["delete_cryptokey#2"] = pdns_error(500, "gesperrt")


def _first_delete_fails(e):
    _reset(e)
    _two_keys(e)
    e.pdns.fail_on["delete_cryptokey"] = pdns_error(500, "gesperrt")


def _rectify_timeout(e):
    _reset(e)
    _one_key(e)
    e.pdns.zones[Z].update(nsec3param="", api_rectify=False)
    e.pdns.fail_on["rectify_zone"] = PowerDNSAPIError(504, "timeout", "srv1")


def _old_version(e):
    _reset(e)
    e.pdns.version = None
    e.pdns.server_info.pop("version", None)
    dnssec_service.reset_version_cache()
    e.pdns.published_field = False
    _one_key(e)


def _parent_ds(e):
    prop.reset_for_tests()
    _one_key(e)
    e.settings = prop.PropagationSettings(enabled=True, resolvers=("1.1.1.1",))
    e.answers[("1.1.1.1", "DS")] = prop.DnsAnswer(rcode="NOERROR", aa=False,
                                                  values=[e.pdns.key(Z, 1)["ds"][1].lower()])


def _rate_limited(e):
    e.settings = prop.PropagationSettings(enabled=True, resolvers=("1.1.1.1",))

    def refuse(_uid):
        raise prop.PropagationRateLimited(17)

    e.mp.setattr(prop, "consume_rate", refuse)


def _reference_fails(status, *, transport=False):
    def setup(e):
        e.pdns.fail_on_get = PowerDNSAPIError(status, "weg", "srv1", transport_error=transport)
        prop.invalidate_caches()
        e.mp.setattr(e.pdns, "get_zone", _raise(e.pdns.fail_on_get))
        e.mp.setattr(e.pdns, "get_zone_rrset", _raise(e.pdns.fail_on_get))
    return setup


def _raise(exc):
    async def fail(*_a, **_k):
        raise exc
    return fail


def _not_loaded(e):
    e.unloaded["srv2"] = "api key unreadable"


def _soa(content, kind="Native"):
    def setup(e):
        zone = make_zone(Z, [rr(Z, "SOA", content), rr(Z, "NS", "ns1.example.com.", "ns2.example.com.")], kind=kind)
        e.servers["srv1"] = FakePowerDNSClient("srv1", [zone])
    return setup


SOA_CHECK = f"{API}/zones/srv1/{Z}/soa-check"
SOA_REPAIR = f"{API}/zones/srv1/{Z}/soa-repair"

CASES = [
    # --- DNSSEC -------------------------------------------------------------------------------------------------------
    Case("presigned", _presigned, "POST", f"{D}/enable", 409, _detail,
         "Die Zone 'example.com.' ist vorsigniert (PRESIGNED). DNSSEC-Schlüssel werden für solche Zonen nicht im Panel "
         "verwaltet.",
         "Zone “example.com.” is presigned (PRESIGNED). DNSSEC keys of such zones are not managed in the panel.",
         json={}),
    Case("key_not_found", _one_key, "PUT", f"{D}/keys/9", 404, _detail,
         "Schlüssel 9 existiert in der Zone 'example.com.' auf 'srv1' nicht.",
         "Key 9 does not exist in zone “example.com.” on “srv1”.", json={"active": False}),
    Case("protection", _one_key, "PUT", f"{D}/keys/1", 409, _message,
         "Schlüssel 1 ist der letzte aktive Schlüssel der Zone. Ohne aktiven Schlüssel ist die Zone nicht mehr signiert "
         "– solange beim Registrar ein DS steht, liefern validierende Resolver SERVFAIL. Zum Abschalten „DNSSEC "
         "deaktivieren“ verwenden (DS vorher beim Registrar entfernen) oder mit force=true erzwingen.",
         "Key 1 is the last active key of the zone. Without an active key the zone is no longer signed – as long as a DS "
         "exists at the registrar, validating resolvers return SERVFAIL. To switch off, use “Disable DNSSEC” (remove "
         "the DS at the registrar first) or force it with force=true.", json={"active": False}),
    Case("inactive_keys_only", lambda e: (_reset(e), e.pdns.add_key(Z, active=False)), "POST", f"{D}/enable", 409,
         _detail,
         "Für die Zone 'example.com.' existieren bereits 1 Schlüssel, aber keiner ist aktiv. Aktiviere einen "
         "vorhandenen Schlüssel oder lösche die Schlüssel, bevor du DNSSEC neu einrichtest.",
         "Zone “example.com.” already has keys (1), but none of them is active. Activate an existing key, or delete "
         "the keys before you set up DNSSEC again.",
         "Die Zone „example.com.“ hat bereits Schlüssel (1), aber keiner ist aktiv. Aktiviere einen vorhandenen "
         "Schlüssel oder lösche die Schlüssel, bevor du DNSSEC neu einrichtest.", json={}),
    Case("enable_step_rolled_back", _nsec_fails, "POST", f"{D}/enable", 422, _detail,
         "DNSSEC konnte nicht aktiviert werden (NSEC/NSEC3 setzen): PowerDNS (srv1): NSEC3 kaputt. Bereits angelegte "
         "Schlüssel wurden wieder entfernt.",
         "DNSSEC could not be enabled (set NSEC/NSEC3). Keys already created have been removed again. Error: PowerDNS "
         "(srv1): NSEC3 kaputt",
         "DNSSEC konnte nicht aktiviert werden (NSEC/NSEC3 setzen). Bereits angelegte Schlüssel wurden wieder entfernt. "
         "Fehler: PowerDNS (srv1): NSEC3 kaputt", json={}),
    Case("enable_step_rollback_failed", _unreachable_and_rollback_fails, "POST", f"{D}/enable", 503, _detail,
         "DNSSEC konnte nicht aktiviert werden (Schlüssel anlegen (ZSK)): PowerDNS (srv1): Verbindung zum Server "
         "fehlgeschlagen.. Aufräumen fehlgeschlagen (failed: Schlüssel 1: PowerDNS (srv1): delete kaputt) – bitte die "
         "Schlüssel der Zone prüfen.",
         "DNSSEC could not be enabled (create ZSK key), and the cleanup failed as well – please check the keys of the "
         "zone. Error: PowerDNS (srv1): connection to the server failed. / Cleanup: Key 1: PowerDNS (srv1): delete "
         "kaputt",
         "DNSSEC konnte nicht aktiviert werden (ZSK-Schlüssel anlegen), und auch das Aufräumen ist fehlgeschlagen – "
         "bitte die Schlüssel der Zone prüfen. Fehler: PowerDNS (srv1): Verbindung zum Server fehlgeschlagen. / "
         "Aufräumen: Schlüssel 1: PowerDNS (srv1): delete kaputt", json={"key_model": "ksk_zsk"}),
    Case("disable_partial", _delete_fails, "POST", f"{D}/disable", 500, _detail,
         "DNSSEC nur teilweise deaktiviert: Schlüssel 2 gelöscht, Schlüssel 1 fehlgeschlagen: PowerDNS (srv1): "
         "gesperrt. Bitte erneut versuchen.",
         "DNSSEC was only partially disabled: deleted keys: 2; key 1 could not be deleted. Please try again. Error: "
         "PowerDNS (srv1): gesperrt",
         "DNSSEC nur teilweise deaktiviert: gelöschte Schlüssel: 2; Schlüssel 1 konnte nicht gelöscht werden. Bitte "
         "erneut versuchen. Fehler: PowerDNS (srv1): gesperrt", json={}),
    Case("disable_nothing_deleted", _first_delete_fails, "POST", f"{D}/disable", 500, _detail,
         "DNSSEC nur teilweise deaktiviert: Schlüssel keine gelöscht, Schlüssel 2 fehlgeschlagen: PowerDNS (srv1): "
         "gesperrt. Bitte erneut versuchen.",
         "DNSSEC was not fully disabled: key 2 could not be deleted, no key has been removed yet. Please try again. "
         "Error: PowerDNS (srv1): gesperrt",
         "DNSSEC wurde nicht vollständig deaktiviert: Schlüssel 2 konnte nicht gelöscht werden, bisher wurde kein "
         "Schlüssel entfernt. Bitte erneut versuchen. Fehler: PowerDNS (srv1): gesperrt", json={}),
    Case("disable_parent_ds", _parent_ds, "POST", f"{D}/disable", 409, _message,
         "Die Elternzone veröffentlicht laut Cloudflare (1.1.1.1) noch DS-Records für 'example.com.'. Entferne sie "
         "zuerst beim Registrar und warte die TTL ab – oder erzwinge mit force=true.",
         "According to Cloudflare (1.1.1.1), the parent zone still publishes DS records for “example.com.”. Remove "
         "them at the registrar first and wait for the TTL – or force it with force=true.", json={}),
    Case("rectify_failed", _rectify_timeout, "PUT", f"{D}/nsec3", 504, _detail,
         "NSEC/NSEC3-Einstellung gespeichert, aber Rectify fehlgeschlagen: PowerDNS (srv1): Zeitüberschreitung – "
         "Ergebnis unklar, bitte neu laden.. Bitte erneut speichern oder 'pdnsutil rectify-zone example.com.' "
         "ausführen (ab PowerDNS 5.0 auch: 'pdnsutil zone rectify example.com.').",
         "NSEC/NSEC3 setting saved, but rectify failed. Please save again or run “pdnsutil rectify-zone example.com.” "
         "(from PowerDNS 5.0 also: “pdnsutil zone rectify example.com.”). Error: PowerDNS (srv1): timed out – the "
         "result is unclear, please reload.",
         "NSEC/NSEC3-Einstellung gespeichert, aber Rectify ist fehlgeschlagen. Bitte erneut speichern oder „pdnsutil "
         "rectify-zone example.com.“ ausführen (ab PowerDNS 5.0 auch: „pdnsutil zone rectify example.com.“). Fehler: "
         "PowerDNS (srv1): Zeitüberschreitung – Ergebnis unklar, bitte neu laden.", json={"nsec_mode": "nsec3"}),
    Case("published_unknown_version", _old_version, "PUT", f"{D}/keys/1", 422, _detail,
         "Das Flag „published“ erfordert PowerDNS Authoritative 4.3 oder neuer (Server 'srv1' meldet eine unbekannte "
         "Version).",
         "The “published” flag requires PowerDNS Authoritative 4.3 or later (server “srv1” reports an unknown version).",
         "Das Flag „veröffentlicht“ erfordert PowerDNS Authoritative 4.3 oder neuer (Server „srv1“ meldet eine "
         "unbekannte Version).", json={"published": False}),
    Case("rate_limit", _rate_limited, "GET", f"{D}/parent-ds", 429, _detail,
         "Zu viele DNS-Prüfungen – bitte in 17 Sekunden erneut versuchen.",
         "Too many DNS checks – please try again in 17 s.",
         "Zu viele DNS-Prüfungen – bitte in 17 s erneut versuchen."),
    Case("key_tag", _nothing, "GET", f"{D}/dnskey-check", 422, _detail,
         "key_tag: höchstens 12 Werte zwischen 0 und 65535.", "key_tag: at most 12 values between 0 and 65535.",
         params={"key_tag": 70000}),
    Case("validator_algorithm", _nothing, "POST", f"{D}/enable", 422, _validation,
         "Value error, Algorithmus 'RSASHA1' wird nicht unterstützt. Erlaubt: ECDSAP256SHA256, ECDSAP384SHA384, "
         "ED25519, ED448, RSASHA256, RSASHA512.",
         "Algorithm “RSASHA1” is not supported. Allowed: ECDSAP256SHA256, ECDSAP384SHA384, ED25519, ED448, RSASHA256, "
         "RSASHA512.",
         "Algorithmus 'RSASHA1' wird nicht unterstützt. Erlaubt: ECDSAP256SHA256, ECDSAP384SHA384, ED25519, ED448, "
         "RSASHA256, RSASHA512.", json={"algorithm": "RSASHA1"}),
    Case("validator_key_update", _nothing, "PUT", f"{D}/keys/1", 422, _validation,
         "Value error, Bitte active und/oder published angeben.", "Please specify active and/or published.",
         "Bitte active und/oder published angeben.", json={}),
    # --- Propagations-Check -------------------------------------------------------------------------------------------
    Case("name_and_type", _nothing, "GET", P, 422, _detail,
         "Bei einem Record-Vergleich sind Name und Typ erforderlich.", "A record comparison requires both name and type.",
         params={"name": "www"}),
    Case("name_outside_zone", _nothing, "GET", P, 422, _detail,
         "Der Name www.example.org. liegt nicht in der Zone example.com.",
         "The name www.example.org. is not in the zone example.com.", params={"name": "www.example.org.", "type": "A"}),
    Case("type_not_comparable", _nothing, "GET", P, 422, _detail,
         "Der Typ LUA kann nicht verglichen werden.", "Type LUA cannot be compared.",
         params={"name": "www", "type": "LUA"}),
    Case("server_unknown", _nothing, "GET", P.replace("srv1", "srv9"), 404, _detail,
         "Server 'srv9' ist nicht konfiguriert.", "Server “srv9” is not configured."),
    Case("server_not_loaded", _not_loaded, "GET", P.replace("srv1", "srv2"), 503, _detail,
         "Referenz-Server srv2 ist nicht geladen (API-Key fehlt oder ist nicht lesbar).",
         "Reference server srv2 is not loaded (API key missing or unreadable)."),
    Case("reference_unreachable", _reference_fails(503, transport=True), "GET", P, 503, _detail,
         "Referenz-Server srv1 ist nicht erreichbar.", "Reference server srv1 is unreachable."),
    Case("reference_error_admin", _reference_fails(500), "GET", P, 502, _detail,
         "Referenz-Server srv1 meldet einen Fehler: weg", "Reference server srv1 reports an error: weg"),
    Case("resolver_blocked", _nothing, "PUT", f"{API}/settings/propagation", 422, _detail,
         "Loopback-, Multicast-, Link-Local- und unspezifische Adressen sind als Resolver nicht erlaubt: 127.0.0.1",
         "Loopback, multicast, link-local and unspecified addresses are not allowed as resolvers: 127.0.0.1",
         json={"resolvers": ["127.0.0.1"]}),
    # --- PTR, SOA-Reparatur -------------------------------------------------------------------------------------------
    Case("ptr_invalid_ip", _nothing, "GET", f"{API}/ptr/lookup", 422, _detail,
         "Ungueltige IP-Adresse", "Invalid IP address", "Ungültige IP-Adresse", params={"ip": "1.2.3"}),
    Case("soa_server_unknown", _nothing, "GET", SOA_CHECK.replace("srv1", "srv9"), 404, _message,
         "Server 'srv9' ist nicht konfiguriert.", "Server “srv9” is not configured."),
    Case("soa_zone_missing", _nothing, "GET", SOA_CHECK.replace(Z, "missing.example."), 404, _message,
         "Zone 'missing.example.' existiert auf Server 'srv1' nicht",
         "Zone “missing.example.” does not exist on server “srv1”"),
    Case("soa_nothing_to_do", _soa(SOA_WRONG.replace("ns2", "hostmaster")), "POST", SOA_REPAIR, 409, _message,
         "Nichts zu tun: Der SOA-Hostmaster der Zone example.com. ist bereits korrekt (hostmaster.example.com.).",
         "Nothing to do: the SOA hostmaster of zone example.com. is already correct (hostmaster.example.com.)."),
    Case("soa_secondary", _soa(SOA_WRONG, "Slave"), "POST", SOA_REPAIR, 400, _message,
         "Die Zone example.com. ist auf Server srv1 eine Sekundärzone – den SOA bitte auf dem Primary korrigieren.",
         "Zone example.com. is a secondary zone on server srv1 – please correct the SOA on the primary.",
         "Die Zone example.com. ist auf Server srv1 eine Secondary-Zone – den SOA bitte auf dem Primary korrigieren."),
    Case("soa_repaired", _soa(SOA_WRONG), "POST", SOA_REPAIR, 200, lambda b: b["message"],
         "SOA-Hostmaster der Zone example.com. von ns2.example.com. auf hostmaster.example.com. korrigiert.",
         "SOA hostmaster of zone example.com. corrected: ns2.example.com. → hostmaster.example.com."),
    Case("soa_bulk_error", _nothing, "POST", f"{API}/zones/maintenance/soa-repair", 200,
         lambda b: b["results"][0]["message"],
         "Server 'srv9' ist nicht konfiguriert.", "Server “srv9” is not configured.",
         json={"zones": [{"server": "srv9", "zone": Z}]}),
]


def _straight(text):
    """Die Oberflaeche zeigt eingesetzte Werte in „…“, die API ohne Sprachangabe wie bisher in '…'."""
    return text.replace("„", "'").replace("“", "'")


@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_message_in_every_language(env, case):
    texts = {}
    for language in (None, *LANGUAGES):
        case.setup(env)
        r = env.call(case, language)
        assert r.status_code == case.status, r.text
        texts[language] = case.get(r.json())
    assert texts[None] == case.german
    assert _straight(texts["de"]) == _straight(case.german_ui or case.german)
    assert texts["en"] == case.english
    for language in OTHERS:
        assert texts[language] not in (texts[None], texts["de"], texts["en"]), language
    # auch eingesetzte Texte (Schritt, PowerDNS-Fehler) sind uebersetzt, kein deutscher Rest im Satz
    assert not [t for lang, t in texts.items() if lang not in (None, "de") and "Schlüssel" in t]


# =====================================================================================================================
# Antwortfelder
# =====================================================================================================================
def _get(env, url, language, **params):
    r = env.client.get(url, headers={"X-UI-Language": language} if language else {}, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_ds_records_names(env):
    env.pdns.add_key(Z)
    plain = _get(env, f"{D}/ds", None)
    names = {r["parsed"]["digest_type"]: r["parsed"]["digest_type_name"] for r in plain["ds_records"]}
    assert names == {1: "SHA-1", 2: "SHA-256 (most registrars)", 4: "SHA-384"}
    assert plain["info"].startswith("Trage beim Registrar den DS mit Digest-Typ 2")
    assert plain["signing_keys"][0]["dnskey_parsed"]["flags_role"] == "KSK (257)"
    expected = {"de": "SHA-256 (die meisten Registrare)", "en": "SHA-256 (most registrars)",
                "sr": "SHA-256 (većina registrara)", "hu": "SHA-256 (a legtöbb regisztrátor)"}
    for language, name in expected.items():
        body = _get(env, f"{D}/ds", language)
        assert {r["parsed"]["digest_type"]: r["parsed"]["digest_type_name"] for r in body["ds_records"]}[2] == name
        # dieselbe Angabe im Status (Antwortmodell)
        lines = _get(env, f"{D}/status", language)["keys"][0]["ds"]
        assert [x["parsed"]["digest_type_name"] for x in lines if x["digest_type"] == 2] == [name]
    assert _get(env, f"{D}/ds", "en")["info"].startswith("At your registrar, enter the DS")


def test_status_hint_params_keep_messages(env):
    label = dnssec_logic.algorithm_label
    with use_language("hu"):
        assert dnssec_logic.build_hints(
            keys=[dnssec_logic.KeyView(1, "csk", 257, True, True, 5)], meta={}, nsec={}, supports_published=True,
            version="4.9.4", server="srv1", server_writable=True, peers=None, rollover={},
        )[0]["params"] == {"algorithm": "RSASHA1 (5)"}
    assert label(13) == "ECDSAP256SHA256 (13)" and label(200, "NEU") == "NEU (200)"
    unknown = label(200)
    assert unknown == "Algorithmus (200)" and unknown.render("sr") == "Algoritam (200)"
    assert dnssec_parse._algorithm_name(200).render("de") == "Algorithmus 200"
    assert dnssec_parse._digest_type_name(9).render("hu") == "Digest-típus: 9"
    # Zuordnung ueber den ersten Teil des Namens funktioniert weiter
    assert dnssec_logic.algorithm_number("RSAMD5") == 1


def test_parent_ds_and_dnskey_rows(env):
    env.pdns.add_key(Z)
    env.settings = prop.PropagationSettings(enabled=True, resolvers=("1.1.1.1", "8.8.8.8", "9.9.9.9", "2001:db8::53"))
    env.answers[("1.1.1.1", "DS")] = prop.DnsAnswer(error_code="timeout")
    env.answers[("8.8.8.8", "DS")] = prop.DnsAnswer(rcode="REFUSED")
    env.answers[("9.9.9.9", "DS")] = prop.DnsAnswer(rcode="SERVFAIL")
    env.answers[("192.0.2.53", "DNSKEY")] = prop.DnsAnswer(rcode="REFUSED")
    want = {
        None: ["Zeitüberschreitung", "Antwort REFUSED", "Serverfehler (SERVFAIL)", "IPv6-Abfragen deaktiviert",
               "Anfrage abgelehnt (REFUSED) – Server ist für die Zone nicht zuständig"],
        "en": ["Timed out", "Response REFUSED", "Server failure (SERVFAIL)", "IPv6 queries disabled",
               "Query refused (REFUSED) – server is not responsible for the zone"],
        "sr": ["Isteklo vreme", "Odgovor REFUSED", "Greška servera (SERVFAIL)", "IPv6 upiti su isključeni",
               "Upit odbijen (REFUSED) – server nije nadležan za zonu"],
        "hr": ["Isteklo vrijeme", "Odgovor REFUSED", "Pogreška poslužitelja (SERVFAIL)", "IPv6 upiti su isključeni",
               "Upit odbijen (REFUSED) – poslužitelj nije nadležan za zonu"],
    }
    for language, texts in want.items():
        prop.reset_for_tests()
        rows = _get(env, f"{D}/parent-ds", language)["resolvers"]
        ns = _get(env, f"{D}/dnskey-check", language)["nameservers"]["ns1.example.com."]
        assert [r["error"] for r in rows] + [ns["error"]] == texts
        assert ns["addresses"][0]["error"] == ns["error"]


async def test_dnskey_check_marks_skipped_nameservers():
    zone = {"rrsets": [rr(Z, "NS", *(f"ns{i}.example.com." for i in range(dnssec_parent.MAX_NS_NAMES + 1)))]
            + [rr(f"ns{i}.example.com.", "A", "127.0.0.1") for i in range(dnssec_parent.MAX_NS_NAMES + 1)]}
    rows, truncated = await dnssec_parent.check_dnskey_on_ns(Z, zone, [1], prop.PropagationSettings(enabled=True))
    assert truncated is True
    skipped = [r["error"] for r in rows.values() if r["error"] is dnssec_parent.MSG_TOO_MANY_NS_NAMES]
    assert len(skipped) == 1 and skipped[0].render("hu") == "Nincs ellenőrizve (túl sok névszerver)"


# =====================================================================================================================
# Caches: Msg statt fertigem Text
# =====================================================================================================================
def test_propagation_cache_serves_two_languages(env):
    env.servers["srv2"] = FakePowerDNSClient("srv2", [])
    env.servers["srv3"] = FakePowerDNSClient("srv3", [make_zone(Z)])
    env.servers["srv3"].fail_on_get = PowerDNSAPIError(500, json.dumps({"error": "Backend: kaputt"}), "srv3")
    want = {
        "hu": ("A zóna nincs meg ezen a szerveren", "PowerDNS API-hiba: Backend: kaputt"),
        "sr": ("Zona ne postoji na ovom serveru", "Greška PowerDNS API-ja: Backend: kaputt"),
        None: ("Zone auf diesem Server nicht vorhanden", "PowerDNS-API-Fehler: Backend: kaputt"),
        "en": ("Zone not present on this server", "PowerDNS API error: Backend: kaputt"),
        "hr": ("Zona ne postoji na ovom poslužitelju", "Pogreška PowerDNS API-ja: Backend: kaputt"),
    }
    for i, (language, texts) in enumerate(want.items()):
        body = _get(env, P, language)
        assert body["cached"] is (i > 0)  # die erste Anfrage (ungarisch) fuellt den Cache
        rows = {s["source"]: s for s in body["sources"]}
        assert (rows["srv2"]["error"], rows["srv3"]["error"]) == texts
        # Oberflaeche: Text aus propagation.err_api_error + Rest nach dem ersten ": " (propagationModel.errorText)
        assert rows["srv3"]["error"].split(": ", 1)[1] == "Backend: kaputt"
    (_, cached), = prop._cache.values()
    assert all(isinstance(s.error, Msg) for s in cached.sources if s.error)


def test_api_error_prefix_has_no_separator():
    """``propagationModel.errorText`` schneidet am ersten ``": "`` ab: die Uebersetzung darf selbst keins enthalten."""
    entry = core.CATALOG[prop.ERROR_TEXTS["api_error"].template]
    assert not [lang for lang in LANGUAGES if ": " in entry.get(lang, "")]


def test_error_texts_match_the_frontend():
    """Dieselben Fehlercodes stehen im Propagations-Dialog (Locale) und roh in der DNSKEY-Pruefung (Backend)."""
    from pathlib import Path

    locales = Path(__file__).resolve().parents[2] / "frontend" / "src" / "locales"
    if not locales.is_dir():
        pytest.skip("Frontend-Quellen nicht vorhanden")
    for language in LANGUAGES:
        texts = json.loads((locales / f"{language}.json").read_text(encoding="utf-8"))["propagation"]
        assert {c: m.render(language) for c, m in prop.ERROR_TEXTS.items()} == \
            {c: texts[f"err_{c}"] for c in prop.ERROR_TEXTS}, language


def test_selfcheck_cache_serves_two_languages(env, monkeypatch):
    calls = []

    def lookup(host):
        calls.append(host)
        if host == "smtp.example.com":
            raise socket.gaierror(socket.EAI_AGAIN, "Temporary failure in name resolution")

    async def get_settings(_db, keys):
        store = {"smtp_enabled": "true", "smtp_host": "smtp.example.com"}
        return {k: store[k] for k in keys if k in store}

    monkeypatch.setattr(system_settings, "get_settings", get_settings)
    monkeypatch.setattr(dns_selfcheck, "_lookup", lookup)
    dns_selfcheck.reset_for_tests()
    try:
        url = f"{API}/settings/monitoring/status"
        # Text des Betriebssystems: in jeder Sprache wie geliefert
        for language in ("hu", None):
            assert _get(env, url, language)["dns"]["failed"][0]["error"] == "Temporary failure in name resolution"
        for text, hu, en, de in (
            (M("keine Antwort innerhalb von {seconds:g} s", seconds=3.0), "nem érkezett válasz 3 mp-en belül",
             "no response within 3 s", "keine Antwort innerhalb von 3 s"),
            (M("zu viele haengende Abfragen"), "túl sok függőben lévő lekérdezés", "too many pending queries",
             "zu viele hängende Abfragen"),
        ):
            hit = dns_selfcheck._cache["smtp.example.com"]
            dns_selfcheck._cache["smtp.example.com"] = dns_selfcheck.HostResult(
                hit.host, False, dns_selfcheck.ERR_TIMEOUT, text, checked_mono=hit.checked_mono)
            for language, expected in (("hu", hu), ("en", en), ("de", de), (None, str.__str__(text))):
                assert _get(env, url, language)["dns"]["failed"][0]["error"] == expected
        assert calls == ["smtp.example.com"]
    finally:
        dns_selfcheck.reset_for_tests()


async def test_selfcheck_stores_messages(monkeypatch):
    dns_selfcheck.reset_for_tests()
    monkeypatch.setattr(dns_selfcheck, "MAX_INFLIGHT", 0)
    try:
        with use_language("hu"):
            result = await dns_selfcheck.check_targets([dns_selfcheck.Target("smtp.example.com", ("smtp",))])
        error = dns_selfcheck._cache["smtp.example.com"].error
        assert isinstance(error, Msg) and error == "zu viele haengende Abfragen"
        assert result["failed"][0]["error"] is error
    finally:
        dns_selfcheck.reset_for_tests()


# =====================================================================================================================
# Audit und Ereignisse bleiben deutsch
# =====================================================================================================================
def test_audit_stays_german(env):
    _unreachable_and_rollback_fails(env)
    r = env.client.post(f"{D}/enable", json={"key_model": "ksk_zsk"}, headers={"X-UI-Language": "hu"})
    assert r.json()["detail"].startswith("A DNSSEC engedélyezése nem sikerült (ZSK kulcs létrehozása)")
    (entry,) = env.detached.entries
    assert entry.details["step"] == "Schlüssel anlegen (ZSK)"
    assert entry.details["rollback"] == "failed: Schlüssel 1: PowerDNS (srv1): delete kaputt"
    assert json.loads(json.dumps(entry.details, ensure_ascii=False))["step"] == "Schlüssel anlegen (ZSK)"


async def test_zone_create_error_is_translatable(env):
    """``created; dnssec-error: <text>``: Schritt und Fehler einzeln uebersetzt, im Audit deutsch."""
    env.pdns.fail_on["add_cryptokey"] = PowerDNSAPIError(422, json.dumps({"error": "nein"}), "srv1")
    from app.schemas.dnssec import DNSSECEnable

    text = await dnssec_service.enable_dnssec_on_new_zone(env.session, env.pdns, "srv1", Z, DNSSECEnable(), make_user())
    assert text == "Schlüssel anlegen (CSK): PowerDNS (srv1): nein"
    assert text.render("en") == "create CSK key: PowerDNS (srv1): nein"
    assert env.detached.entries[0].details["step"] == "Schlüssel anlegen (CSK)"


# =====================================================================================================================
# Texte in Antwortmodellen anderer Bereiche
# =====================================================================================================================
@needs_message_response
@pytest.mark.parametrize("language, enabled, unchanged, info", [
    (None, "DNSSEC für Zone 'example.com.' auf 'srv1' aktiviert", "Schlüssel 1: keine Änderung", "Trage den DS-Record"),
    ("de", "DNSSEC für Zone „example.com.“ auf „srv1“ aktiviert", "Schlüssel 1: keine Änderung", "Trage den DS-Record"),
    ("en", "DNSSEC enabled for zone “example.com.” on “srv1”", "Key 1: no change", "Enter the DS record"),
    ("sr", "DNSSEC je omogućen za zonu „example.com.“ na „srv1“", "Ključ 1: bez izmene", "Unesite DS zapis"),
    ("hr", "DNSSEC je omogućen za zonu „example.com.” na „srv1”", "Ključ 1: bez promjene", "Unesite DS zapis"),
    ("bs", "DNSSEC je omogućen za zonu „example.com.“ na „srv1“", "Ključ 1: bez izmjene", "Unesite DS zapis"),
    ("hu", "DNSSEC engedélyezve ennél a zónánál: „example.com.” (szerver: „srv1”)", "1. kulcs: nincs változás",
     "Add meg a DS-rekordot"),
])
def test_success_messages(env, language, enabled, unchanged, info):
    headers = {"X-UI-Language": language} if language else {}
    body = env.client.post(f"{D}/enable", json={}, headers=headers).json()
    assert body["message"] == enabled and body["details"]["info"].startswith(info)
    assert env.client.put(f"{D}/keys/1", json={"active": True}, headers=headers).json()["message"] == unchanged


@needs_message_response
def test_follow_up_errors_in_details(env):
    env.pdns.zones[Z]["kind"] = "Master"
    env.pdns.zones[Z]["rrsets"] = [r for r in env.pdns.zones[Z]["rrsets"] if r["type"] != "SOA"]
    for language, expected in ((None, "Kein SOA-Record in der Zone gefunden."), ("en", "No SOA record found in the zone."),
                               ("hu", "A zónában nem található SOA-rekord.")):
        _one_key(env)
        env.pdns.add_key(Z, active=False, key_id=2)
        r = env.client.put(f"{D}/keys/2", json={"active": True}, headers={"X-UI-Language": language} if language else {})
        assert r.status_code == 200, r.text
        assert r.json()["details"]["serial_error"] == expected
        assert env.detached.entries[-1].error_message == "Kein SOA-Record in der Zone gefunden."


@needs_ptr_response
def test_ptr_lookup_detail(env, monkeypatch):
    rev = "2.0.192.in-addr.arpa."
    env.servers["srv1"] = FakePowerDNSClient("srv1", [make_zone(rev)])

    async def access(_db, _user, _zone, *, write=False):
        return not write

    monkeypatch.setattr(ptr_service, "has_zone_access", access)
    want = {None: "Kein Schreibrecht auf die Reverse-Zone 2.0.192.in-addr.arpa.",
            "en": "No write access to reverse zone 2.0.192.in-addr.arpa.",
            "hu": "Nincs írási jog a(z) 2.0.192.in-addr.arpa. reverse zónához"}
    for language, text in want.items():
        assert _get(env, f"{API}/ptr/lookup", language, ip="192.0.2.10")["detail"] == text


# =====================================================================================================================
# Echte Datenbank
# =====================================================================================================================
@requires_db
def test_audit_row_is_german_in_database(fresh_db, monkeypatch):
    from sqlalchemy import select

    from app.core import secrets as secret_store
    from app.core.auth import create_access_token, hash_password
    from app.core.database import async_session
    from app.models.models import AuditLog, User

    secret_store.configure_for_tests()
    pdns = FakePdnsClient("srv1", fail_on={"update_zone#1": pdns_error(422, "NSEC3 kaputt"),
                                           "delete_cryptokey": pdns_error(500, "delete kaputt")})
    monkeypatch.setattr(pdns_manager, "clients", {"srv1": pdns})
    monkeypatch.setattr(pdns_manager, "unloaded", {})
    dnssec_service.reset_version_cache()

    async def admin():
        async with async_session() as s:
            user = User(username="i18n_wp3_adm", hashed_password=hash_password("x-passwort-1"), role="admin",
                        is_active=True, display_name="A")
            s.add(user)
            await s.commit()
            await s.refresh(user)
            return user

    async def rows():
        async with async_session() as s:
            q = select(AuditLog).where(AuditLog.action == "DNSSEC_ENABLE").order_by(AuditLog.id.desc()).limit(1)
            return (await s.execute(q)).scalar_one()

    user = asyncio.run(admin())
    headers = {"Authorization": f"Bearer {create_access_token(data={'sub': str(user.id)}, user=user)}",
               "X-UI-Language": "bs"}
    r = TestClient(app, raise_server_exceptions=False).post(f"{D}/enable", json={}, headers=headers)
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == (
        "DNSSEC nije moguće omogućiti (podešavanje NSEC/NSEC3), a ni čišćenje nije uspjelo – provjerite ključeve zone. "
        "Greška: PowerDNS (srv1): NSEC3 kaputt / Čišćenje: Ključ 1: PowerDNS (srv1): delete kaputt")
    row = asyncio.run(rows())
    assert row.status == "error" and row.error_message == "PowerDNS (srv1): NSEC3 kaputt"
    assert row.details["step"] == "NSEC/NSEC3 setzen"
    assert row.details["rollback"] == "failed: Schlüssel 1: PowerDNS (srv1): delete kaputt"
    assert SimpleNamespace(**row.details).zone == Z
