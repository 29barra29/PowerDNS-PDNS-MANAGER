"""DNS-Selbsttest (3.0.1, ``services/dns_selfcheck.py``): Ziele, Aufloesung, Cache, Status-Endpunkt, Gauge.

Der Resolver ist gemockt (``dns_selfcheck._lookup``); es gehen keine DNS-Anfragen nach draussen.
"""
from __future__ import annotations

import asyncio
import logging
import socket
import threading
import time

import httpx
import pytest

from app.core import metrics as prom
from app.core.secrets import SECRET_SETTING_KEYS
from app.services import dns_selfcheck as ds
from app.services import metrics_runtime as mr
from app.services.metrics_runtime import MetricsConfig

ALL_ON = {
    "captcha_provider": "turnstile", "captcha_site_key": "site-1",
    "smtp_enabled": "true", "smtp_host": "SMTP.Example.com.",
    "oidc_enabled": "true", "oidc_issuer": "https://idp.example.net/realms/firma",
    "ldap_enabled": "true", "ldap_server_urls": '["ldaps://dc1.example.com:636", "ldap://smtp.example.com"]',
}


PROXY_VARS = ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy", "HTTP_PROXY", "http_proxy", "NO_PROXY",
              "no_proxy")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for var in PROXY_VARS:  # Proxy-Variablen der Umgebung wuerden Captcha/OIDC-Ziele ausblenden
        monkeypatch.delenv(var, raising=False)
    ds.reset_for_tests()
    yield
    ds.reset_for_tests()


class Resolver:
    """Ersatz fuer ``_lookup``: Host -> Exception bzw. Wartezeit; zaehlt Aufrufe (thread-sicher genug)."""

    def __init__(self):
        self.errors: dict[str, BaseException] = {}
        self.delay: dict[str, float] = {}
        self.calls: list[str] = []
        self.release = threading.Event()

    def __call__(self, host):
        self.calls.append(host)
        if host in self.delay:
            self.release.wait(self.delay[host])
        if host in self.errors:
            raise self.errors[host]


@pytest.fixture
def resolver(monkeypatch):
    r = Resolver()
    monkeypatch.setattr(ds, "_lookup", r)
    yield r
    r.release.set()


@pytest.fixture
def clock(monkeypatch):
    state = {"t": 1000.0}
    monkeypatch.setattr(ds, "_now", lambda: state["t"])
    return state


def gai(errno, text):
    return socket.gaierror(errno, text)


# ---------------------------------------------------------------------------------------------------------------------
# Ziele
# ---------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("raw,host", [
    ("smtp.example.com", "smtp.example.com"), (" SMTP.Example.COM. ", "smtp.example.com"),
    ("mailserver", "mailserver"), ("münchen.example", "münchen.example"), ("_ldap.example.com", "_ldap.example.com"),
    ("192.0.2.10", None), ("2001:db8::1", None), ("[2001:db8::1]", None), ("", None), (None, None),
    ("smtp.example.com:587", None), ("bad host", None), ("-x.example.com", None), ("a" * 64 + ".example", None),
    ("x." * 130 + "example", None), ("http://smtp.example.com", None),
])
def test_normalize_host(raw, host):
    assert ds.normalize_host(raw) == host


def test_targets_none_configured():
    assert ds.targets_from_values({}) == []
    # Captcha ohne Site-Key, SMTP aus, OIDC/LDAP aus -> nichts zu pruefen
    assert ds.targets_from_values({
        "captcha_provider": "turnstile", "captcha_site_key": " ",
        "smtp_enabled": "false", "smtp_host": "smtp.example.com",
        "oidc_enabled": "false", "oidc_issuer": "https://idp.example.net", "ldap_enabled": "false",
        "ldap_server_urls": '["ldaps://dc1.example.com"]',
    }) == []
    assert ds.targets_from_values({"captcha_provider": "none", "captcha_site_key": "x"}) == []
    assert ds.targets_from_values({"smtp_enabled": "true", "smtp_host": "192.0.2.25"}) == []  # IP: kein DNS


def test_targets_all_configured_dedup_and_order():
    targets = ds.targets_from_values(ALL_ON)
    assert targets == [
        ds.Target("challenges.cloudflare.com", ("captcha",)),
        ds.Target("smtp.example.com", ("smtp", "ldap")),
        ds.Target("idp.example.net", ("oidc",)),
        ds.Target("dc1.example.com", ("ldap",)),
    ]
    assert [t.host for t in ds.targets_from_values({"captcha_provider": "hcaptcha", "captcha_site_key": "s"})] == [
        "api.hcaptcha.com"]
    assert [t.host for t in ds.targets_from_values({"captcha_provider": "recaptcha", "captcha_site_key": "s"})] == [
        "www.google.com"]


def test_targets_are_bounded_and_ignore_broken_values():
    urls = "[" + ", ".join(f'"ldaps://dc{i}.example.com"' for i in range(12)) + "]"
    assert len(ds.targets_from_values({"ldap_enabled": "true", "ldap_server_urls": urls})) == ds.MAX_HOSTS
    assert ds.targets_from_values({"ldap_enabled": "true", "ldap_server_urls": "kaputt"}) == []
    assert ds.targets_from_values({"oidc_enabled": "true", "oidc_issuer": "keine-url"}) == []
    assert ds.targets_from_values({"captcha_provider": "altavista", "captcha_site_key": "s"}) == []


def test_https_proxy_skips_captcha_and_oidc(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example.com:3128")
    assert [(t.host, t.purposes) for t in ds.targets_from_values(ALL_ON)] == [
        ("smtp.example.com", ("smtp", "ldap")), ("dc1.example.com", ("ldap",))]
    monkeypatch.setenv("NO_PROXY", "challenges.cloudflare.com,.example.net")
    assert [t.host for t in ds.targets_from_values(ALL_ON)] == [
        "challenges.cloudflare.com", "smtp.example.com", "idp.example.net", "dc1.example.com"]
    monkeypatch.delenv("NO_PROXY")
    monkeypatch.delenv("HTTPS_PROXY")
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.example.com:3128")  # nur http -> HTTPS geht direkt
    assert len(ds.targets_from_values(ALL_ON)) == 4


async def test_load_targets_reads_only_non_secret_keys(monkeypatch):
    from app.services import system_settings

    seen = []

    async def get_settings(db, keys):
        seen.extend(keys)
        return dict(ALL_ON)

    monkeypatch.setattr(system_settings, "get_settings", get_settings)
    assert len(await ds.load_targets(object())) == 4
    assert seen and not set(seen) & set(SECRET_SETTING_KEYS)
    assert {"captcha_provider", "captcha_site_key", "smtp_host", "smtp_enabled", "oidc_enabled", "oidc_issuer",
            "ldap_enabled", "ldap_server_urls"} == set(seen)


# ---------------------------------------------------------------------------------------------------------------------
# Pruefung, Fehlerklassen, Cache
# ---------------------------------------------------------------------------------------------------------------------
async def test_skipped_without_targets(resolver):
    assert await ds.check_targets([]) == {"status": "skipped", "checked": [], "failed": [], "checked_at": None,
                                          "resolv_conf_default_ns": False}
    assert resolver.calls == []


async def test_ok(resolver, clock):
    res = await ds.check_targets(ds.targets_from_values(ALL_ON))
    assert res["status"] == "ok" and res["failed"] == [] and res["resolv_conf_default_ns"] is False
    assert res["checked"][1] == {"host": "smtp.example.com", "purposes": ["smtp", "ldap"]}
    assert res["checked_at"].endswith("+00:00")
    assert sorted(resolver.calls) == sorted(["challenges.cloudflare.com", "smtp.example.com", "idp.example.net",
                                             "dc1.example.com"])


async def test_errors_are_classified_and_logged(resolver, clock, caplog, tmp_path, monkeypatch):
    resolver.errors = {
        "challenges.cloudflare.com": gai(socket.EAI_AGAIN, "Temporary failure in name resolution"),
        "idp.example.net": gai(socket.EAI_NONAME, "Name or service not known"),
        "dc1.example.com": OSError("komisch"),
    }
    rc = tmp_path / "resolv.conf"
    rc.write_text("# Generated by Docker Engine.\nnameserver 127.0.0.11\n# Used default nameservers.\n")
    monkeypatch.setattr(ds, "RESOLV_CONF_PATH", str(rc))
    with caplog.at_level(logging.WARNING, logger="app.services.dns_selfcheck"):
        res = await ds.check_targets(ds.targets_from_values(ALL_ON))
    assert res["status"] == "error" and res["resolv_conf_default_ns"] is True
    assert res["failed"] == [
        {"host": "challenges.cloudflare.com", "purposes": ["captcha"], "code": "temporary",
         "error": "Temporary failure in name resolution"},
        {"host": "idp.example.net", "purposes": ["oidc"], "code": "not_found", "error": "Name or service not known"},
        {"host": "dc1.example.com", "purposes": ["ldap"], "code": "error", "error": "OSError: komisch"},
    ]
    warnings = [r.getMessage() for r in caplog.records]
    assert len(warnings) == 3 and all("INSTALL.md" in w for w in warnings)
    assert "challenges.cloudflare.com (captcha) nicht aufloesbar: Temporary failure" in warnings[0]


async def test_resolv_conf_hint_only_on_error(resolver, clock, tmp_path, monkeypatch):
    rc = tmp_path / "resolv.conf"
    rc.write_text("# Used default nameservers.\n")
    monkeypatch.setattr(ds, "RESOLV_CONF_PATH", str(rc))
    res = await ds.check_targets([ds.Target("smtp.example.com", ("smtp",))])
    assert res["status"] == "ok" and res["resolv_conf_default_ns"] is False
    assert ds.resolv_conf_uses_default_ns(str(rc)) is True
    assert ds.resolv_conf_uses_default_ns(str(tmp_path / "fehlt")) is False
    rc.write_text("nameserver 127.0.0.11\n# ExtServers: [host(192.0.2.53)]\n")
    assert ds.resolv_conf_uses_default_ns(str(rc)) is False


async def test_timeout_and_single_inflight_lookup(resolver, monkeypatch):
    monkeypatch.setattr(ds, "HOST_TIMEOUT", 0.05)
    resolver.delay["hang.example.com"] = 5.0
    target = [ds.Target("hang.example.com", ("smtp",))]
    t0 = time.monotonic()
    res = await ds.check_targets(target)
    assert time.monotonic() - t0 < 2.0
    assert res["status"] == "error" and res["failed"][0]["code"] == "timeout"
    assert res["failed"][0]["error"] == "keine Antwort innerhalb von 0.05 s"
    ds._cache.clear()  # Cache leeren, Lookup haengt weiter
    res = await ds.check_targets(target)
    assert res["failed"][0]["code"] == "timeout"
    assert resolver.calls == ["hang.example.com"]  # kein zweiter Thread fuer denselben Host
    resolver.release.set()
    for _ in range(100):
        if "hang.example.com" not in ds._inflight:
            break
        await asyncio.sleep(0.01)
    assert "hang.example.com" not in ds._inflight


async def test_inflight_lookups_are_capped(resolver, monkeypatch):
    monkeypatch.setattr(ds, "HOST_TIMEOUT", 0.05)
    monkeypatch.setattr(ds, "MAX_INFLIGHT", 1)
    resolver.delay["hang.example.com"] = 5.0
    await ds.check_targets([ds.Target("hang.example.com", ("smtp",))])
    res = await ds.check_targets([ds.Target("other.example.com", ("ldap",))])
    assert res["failed"] == [{"host": "other.example.com", "purposes": ["ldap"], "code": "timeout",
                              "error": "zu viele haengende Abfragen"}]
    assert resolver.calls == ["hang.example.com"]


async def test_results_are_cached(resolver, clock):
    target = [ds.Target("smtp.example.com", ("smtp",))]
    resolver.errors["smtp.example.com"] = gai(socket.EAI_AGAIN, "Temporary failure in name resolution")
    first = await ds.check_targets(target)
    resolver.errors.clear()
    clock["t"] += ds.CACHE_TTL - 1
    assert await ds.check_targets(target) == first  # noch im Cache (auch Fehler)
    assert resolver.calls == ["smtp.example.com"]
    clock["t"] += 2
    again = await ds.check_targets(target)
    assert again["status"] == "ok" and resolver.calls == ["smtp.example.com", "smtp.example.com"]


async def test_concurrent_checks_share_lookup(resolver):
    resolver.delay["slow.example.com"] = 0.2
    target = [ds.Target("slow.example.com", ("ldap",))]
    a, b = await asyncio.gather(ds.check_targets(target), ds.check_targets(target))
    assert a["status"] == b["status"] == "ok"
    assert resolver.calls == ["slow.example.com"]


async def test_real_lookup_function_uses_getaddrinfo(monkeypatch):
    seen = []

    def fake_getaddrinfo(host, port, *a, **kw):
        seen.append((host, port))
        raise gai(socket.EAI_AGAIN, "Temporary failure in name resolution")

    monkeypatch.setattr(ds.socket, "getaddrinfo", fake_getaddrinfo)
    res = await ds.check_targets([ds.Target("smtp.example.com", ("smtp",))])
    assert seen == [("smtp.example.com", None)] and res["failed"][0]["code"] == "temporary"


async def test_run_selfcheck_unknown_when_settings_unreadable(monkeypatch):
    from app.services import system_settings

    class Db:
        rollbacks = 0

        async def rollback(self):
            Db.rollbacks += 1

    async def broken(db, keys):
        raise RuntimeError("DB weg")

    monkeypatch.setattr(system_settings, "get_settings", broken)
    res = await ds.run_selfcheck(Db())
    assert res["status"] == "unknown" and res["checked"] == [] and Db.rollbacks == 1


def test_purpose_states():
    res = {"status": "error",
           "checked": [{"host": "a.example.com", "purposes": ["smtp", "ldap"]},
                       {"host": "b.example.com", "purposes": ["ldap"]},
                       {"host": "c.example.com", "purposes": ["captcha"]}],
           "failed": [{"host": "b.example.com", "purposes": ["ldap"], "code": "temporary", "error": "x"}]}
    assert ds.purpose_states(res) == {"smtp": True, "ldap": False, "captcha": True}
    assert ds.purpose_states({"status": "skipped", "checked": [], "failed": []}) == {}


def test_is_name_resolution_error():
    req = httpx.Request("POST", "https://challenges.cloudflare.com/")
    try:
        try:
            raise gai(socket.EAI_AGAIN, "Temporary failure in name resolution")
        except socket.gaierror as inner:
            raise httpx.ConnectError("verpackt", request=req) from inner
    except httpx.ConnectError as exc:
        assert ds.is_name_resolution_error(exc) is True
    assert ds.is_name_resolution_error(httpx.ConnectError("[Errno -2] Name or service not known")) is True
    assert ds.is_name_resolution_error(httpx.ConnectError("[Errno 111] Connection refused")) is False
    assert ds.is_name_resolution_error(OSError("Network is unreachable")) is False


# ---------------------------------------------------------------------------------------------------------------------
# GET /settings/monitoring/status
# ---------------------------------------------------------------------------------------------------------------------
@pytest.fixture
def status_api(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main
    from app.core import database
    from app.core import secrets as secret_store
    from app.core.auth import get_admin_session_user
    from app.core.database import get_db
    from app.services import pdns_client, system_settings
    from authfakes import FakeSession, make_user

    store: dict[str, str] = {}

    async def get_settings(db, keys):
        if "__broken__" in store:
            raise RuntimeError("DB weg")
        return {k: store[k] for k in keys if k in store}

    async def admin_dep():
        return make_user(role="admin")

    async def db_dep():
        yield FakeSession()

    monkeypatch.setattr(system_settings, "get_settings", get_settings)
    monkeypatch.setattr(pdns_client.pdns_manager, "unloaded", {})
    monkeypatch.setattr(database, "MIGRATION_ERRORS", [])
    secret_store.configure_for_tests()
    main.app.dependency_overrides[get_admin_session_user] = admin_dep
    main.app.dependency_overrides[get_db] = db_dep
    yield {"client": TestClient(main.app, raise_server_exceptions=False), "store": store}
    main.app.dependency_overrides.pop(get_admin_session_user, None)
    main.app.dependency_overrides.pop(get_db, None)


def test_status_endpoint_dns_field(status_api, resolver):
    c, store = status_api["client"], status_api["store"]
    data = c.get("/api/v1/settings/monitoring/status").json()
    assert data["ok"] is True
    assert data["dns"] == {"status": "skipped", "checked": [], "failed": [], "checked_at": None,
                           "resolv_conf_default_ns": False}

    store.update({"smtp_enabled": "true", "smtp_host": "smtp.example.com",
                  "captcha_provider": "turnstile", "captcha_site_key": "site-1"})
    data = c.get("/api/v1/settings/monitoring/status").json()
    assert data["ok"] is True and data["dns"]["status"] == "ok"
    assert [h["host"] for h in data["dns"]["checked"]] == ["challenges.cloudflare.com", "smtp.example.com"]

    ds.reset_for_tests()
    resolver.errors["challenges.cloudflare.com"] = gai(socket.EAI_AGAIN, "Temporary failure in name resolution")
    data = c.get("/api/v1/settings/monitoring/status").json()
    assert data["ok"] is False and data["dns"]["status"] == "error"
    assert data["dns"]["failed"] == [{"host": "challenges.cloudflare.com", "purposes": ["captcha"],
                                      "code": "temporary", "error": "Temporary failure in name resolution"}]
    # Migrationen, Server, Geheimnisse unveraendert in Ordnung
    assert data["migration_errors"] == 0 and data["servers_not_loaded"] == {}
    assert data["secrets"]["mode"] == "encrypted"

    store["__broken__"] = "1"
    data = c.get("/api/v1/settings/monitoring/status").json()
    assert data["dns"]["status"] == "unknown" and data["ok"] is True


# ---------------------------------------------------------------------------------------------------------------------
# Gauge pdnsmgr_dns_resolution_ok
# ---------------------------------------------------------------------------------------------------------------------
async def test_dns_gauge(monkeypatch):
    from app.services import pdns_client

    mr.reset_for_tests()
    state = {"t": 1000.0, "db": True, "states": {"captcha": True, "ldap": False}, "probes": 0}

    async def db_probe():
        return state["db"], 0

    async def dns_probe():
        state["probes"] += 1
        return state["states"]

    monkeypatch.setattr(mr, "_db_probe", db_probe)
    monkeypatch.setattr(mr, "_dns_probe", dns_probe)
    monkeypatch.setattr(mr, "_now", lambda: state["t"])
    monkeypatch.setattr(pdns_client.pdns_manager, "clients", {})
    cfg = MetricsConfig(True, "t" * 40, "db", True, False)
    g = prom.REGISTRY.get_sample_value
    try:
        await mr.refresh_runtime_gauges(cfg)
        assert g("pdnsmgr_dns_resolution_ok", {"purpose": "captcha"}) == 1
        assert g("pdnsmgr_dns_resolution_ok", {"purpose": "ldap"}) == 0
        state["states"] = {"captcha": False}
        state["t"] += 30
        await mr.refresh_runtime_gauges(cfg)  # innerhalb DNS_TTL: kein neuer Selbsttest
        assert state["probes"] == 1 and g("pdnsmgr_dns_resolution_ok", {"purpose": "captcha"}) == 1
        state["t"] += 31
        await mr.refresh_runtime_gauges(cfg)
        assert state["probes"] == 2 and g("pdnsmgr_dns_resolution_ok", {"purpose": "captcha"}) == 0
        assert g("pdnsmgr_dns_resolution_ok", {"purpose": "ldap"}) is None  # alte Serie entfernt
        state["states"] = None  # nicht pruefbar -> letzte Werte bleiben
        state["t"] += 61
        await mr.refresh_runtime_gauges(cfg)
        assert g("pdnsmgr_dns_resolution_ok", {"purpose": "captcha"}) == 0
        state["db"] = False  # DB weg -> kein Selbsttest
        state["t"] += 61
        await mr.refresh_runtime_gauges(cfg)
        assert state["probes"] == 3
    finally:
        prom.DNS_RESOLUTION_OK.clear()
        mr.reset_for_tests()


async def test_dns_probe_uses_selfcheck(monkeypatch):
    from contextlib import asynccontextmanager

    from app.core import database

    @asynccontextmanager
    async def fake_session():
        yield object()

    async def run(db):
        return {"status": "error", "checked": [{"host": "smtp.example.com", "purposes": ["smtp"]}],
                "failed": [{"host": "smtp.example.com", "purposes": ["smtp"], "code": "temporary", "error": "x"}]}

    monkeypatch.setattr(database, "async_session", fake_session)
    monkeypatch.setattr(ds, "run_selfcheck", run)
    assert await mr._dns_probe() == {"smtp": False}

    async def unknown(db):
        return {"status": "unknown", "checked": [], "failed": []}

    monkeypatch.setattr(ds, "run_selfcheck", unknown)
    assert await mr._dns_probe() is None

    async def boom(db):
        raise RuntimeError("weg")

    monkeypatch.setattr(ds, "run_selfcheck", boom)
    assert await mr._dns_probe() is None
