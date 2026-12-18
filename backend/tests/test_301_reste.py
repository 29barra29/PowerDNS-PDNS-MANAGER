"""3.0.1: Restpunkte aus der 3.0-Uebergabe.

- Globaler Handler fuer ``UnicodeEncodeError`` und MariaDB-Fehler 1366 (einzelne UTF-16-Surrogate in Anfragen):
  400 mit deutscher Meldung statt 500 bzw. Codec-Rohtext. Ohne DB ueber eine Mini-App mit den Handlern der App
  und ueber den echten Endpunkt ``PUT /auth/me`` (Session-Fake); mit MariaDB (``requires_db``) Ende-zu-Ende.
  Andere ``UnicodeEncodeError`` (Serverseite, z. B. API-Key mit unsichtbarem Zeichen im Header) -> 500 mit
  allgemeiner Meldung und ERROR-Log mit Codec, Grund und Ursprung, nie mit dem Wert.
- LDAP-Thread-Pool wird beim Herunterfahren beendet (lifespan), auch wenn er nie angelegt wurde.
- Eine Implementierung der oeffentlichen Basis-URL (``password_reset_mail.public_base_url``) fuer beide Aufrufer.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import DataError

from app import main
from app.core import secrets as secret_store
from app.core.config import settings
from app.services import background, metrics_runtime, password_reset_mail, sso_ldap, sso_settings
from dbutil import requires_db

SURROGATE = main.INVALID_SURROGATE_DETAIL
UNSTORABLE = main.UNSTORABLE_CHAR_DETAIL


def _surrogate_error(text: str = "x\ud800y") -> UnicodeEncodeError:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError as exc:
        return exc
    raise AssertionError("kein Surrogat im Text")


def _data_error(errno: int, msg: str) -> DataError:
    return DataError("UPDATE users SET display_name=%s", ("x",), SimpleNamespace(args=(errno, msg)))


DB_1366 = "Incorrect string value: '\\x80' for column `pdns`.`users`.`display_name` at row 1"


# =============================================================================================
# UnicodeEncodeError / DataError 1366 -> 400
# =============================================================================================
def _handler_for(exc):
    """Auswahl wie Starlette: erster Eintrag entlang der MRO der Exception."""
    handlers = main.app.exception_handlers
    return next((handlers[cls] for cls in type(exc).__mro__ if cls in handlers), None)


def test_handler_lookup_prefers_unicode_handler_over_value_error():
    assert _handler_for(_surrogate_error()) is main.unicode_encode_error_handler
    assert _handler_for(ValueError("x")) is main.value_error_handler
    assert _handler_for(_data_error(1366, DB_1366)) is main.db_data_error_handler


def _mini_app() -> FastAPI:
    """Eigene App mit genau den Exception-Handlern der echten App (Auswahl entlang der MRO wie dort)."""
    app = FastAPI()
    for exc_cls, handler in main.app.exception_handlers.items():
        app.add_exception_handler(exc_cls, handler)

    @app.post("/surrogate")
    async def surrogate():
        "x\udc80".encode("utf-8")

    @app.post("/ascii")
    async def ascii_only():
        "Grüße".encode("ascii")

    @app.post("/db1366")
    async def db1366():
        raise _data_error(1366, DB_1366)

    @app.post("/db1264")
    async def db1264():
        raise _data_error(1264, "Out of range value for column 'ttl' at row 1")

    @app.post("/value")
    async def value():
        raise ValueError("Server 'ns9' unbekannt")

    return app


def test_handlers_map_encoding_errors_to_400(caplog):
    client = TestClient(_mini_app(), raise_server_exceptions=False)
    with caplog.at_level("INFO", logger="app.main"):
        r = client.post("/surrogate")
    assert r.status_code == 400 and r.json() == {"detail": SURROGATE}
    assert "POST /surrogate" in caplog.text and "udc80" not in caplog.text   # nie der Wert
    (rec,) = [x for x in caplog.records if x.name == "app.main"]
    assert rec.levelname == "INFO" and "test_301_reste.py:" in rec.getMessage()
    r = client.post("/db1366")
    assert r.status_code == 400 and r.json() == {"detail": UNSTORABLE}
    # unveraendert: andere Datenfehler 500, ValueError 400 mit "error"
    r = client.post("/db1264")
    assert r.status_code == 500
    assert client.post("/value").json() == {"error": "Server 'ns9' unbekannt"}


def test_server_side_encoding_error_is_500_and_logged_without_value(caplog):
    """Kein Surrogat (hier: ASCII-Codec und "ü") = Fehler auf Serverseite: 500, ERROR-Log mit Ursprung."""
    client = TestClient(_mini_app(), raise_server_exceptions=False)
    with caplog.at_level("INFO", logger="app.main"):
        r = client.post("/ascii")
    assert r.status_code == 500 and r.json() == {"detail": main.ENCODING_INTERNAL_DETAIL}
    (rec,) = [x for x in caplog.records if x.name == "app.main"]
    msg = rec.getMessage()
    assert rec.levelname == "ERROR"
    assert "POST /ascii" in msg and "UnicodeEncodeError" in msg and "Codec ascii" in msg
    assert "ordinal not in range(128)" in msg and "Position 2-4" in msg   # "üß"
    assert "test_301_reste.py:" in msg and "(ascii_only)" in msg
    assert "Grüße" not in caplog.text and "ü" not in caplog.text and "xfc" not in caplog.text


def test_pdns_api_key_with_zero_width_space_is_500_with_origin(caplog):
    """Gespeicherter API-Key mit Zero-Width-Space: httpx kodiert den Header als ASCII. Frueher 400 "Die Anfrage
    enthaelt ein Zeichen ..." ohne Log-Eintrag; jetzt 500 und ERROR-Log mit httpx- und App-Frame, ohne den Key."""
    from app.services.pdns_client import PowerDNSClient

    pdns = PowerDNSClient("ns1", "http://192.0.2.10:8081", "Geheim\u200bSchluessel42")
    app = _mini_app()

    @app.get("/server-info")
    async def server_info():
        return await pdns._request("GET", "")

    client = TestClient(app, raise_server_exceptions=False)
    with caplog.at_level("INFO", logger="app.main"):
        r = client.get("/server-info")
    assert r.status_code == 500 and r.json() == {"detail": main.ENCODING_INTERNAL_DETAIL}
    (rec,) = [x for x in caplog.records if x.name == "app.main"]
    msg = rec.getMessage()
    assert rec.levelname == "ERROR" and "GET /server-info" in msg and "Codec ascii" in msg
    assert "httpx" in msg and "aufgerufen aus" in msg and "app/services/pdns_client.py:" in msg and "(_request)" in msg
    for secret in ("Geheim", "Schluessel42", "\u200b", "200b"):
        assert secret not in caplog.text


def test_error_origin_without_traceback():
    assert main._error_origin(UnicodeEncodeError("ascii", "x", 0, 1, "kaputt")) == "unbekannt"


def test_other_data_errors_still_propagate():
    with pytest.raises(DataError):
        TestClient(_mini_app()).post("/db1264")


class _RaisingSession:
    """Session-Ersatz: ``flush`` scheitert wie aiomysql/MariaDB an einem einzelnen Surrogat."""

    def __init__(self, exc):
        self.exc = exc
        self.rollbacks = 0

    async def execute(self, *a, **k):
        return SimpleNamespace(scalar_one_or_none=lambda: None)

    async def flush(self):
        raise self.exc

    async def commit(self):
        raise AssertionError("darf nach dem Fehler nicht committen")

    async def rollback(self):
        self.rollbacks += 1

    async def close(self):
        pass


@pytest.mark.parametrize("exc,detail", [
    (_surrogate_error("x\ud800"), SURROGATE),            # pymysql: UnicodeEncodeError
    (_data_error(1366, DB_1366), UNSTORABLE),            # \udc80-\udcff: surrogateescape -> MariaDB 1366
], ids=["UnicodeEncodeError", "MariaDB-1366"])
def test_profile_update_with_lone_surrogate_returns_400(exc, detail, monkeypatch):
    from app.core.auth import get_session_user
    from app.core.database import get_db
    from app.models.models import User

    user = User(id=7, username="alice", role="user", is_active=True, hashed_password="x", auth_source="local")
    session = _RaisingSession(exc)

    async def fake_db():
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise

    main.app.dependency_overrides[get_db] = fake_db
    main.app.dependency_overrides[get_session_user] = lambda: user
    try:
        client = TestClient(main.app, raise_server_exceptions=False)
        r = client.put("/api/v1/auth/me", content=json.dumps({"display_name": "Alice \ud800"}),
                       headers={"Content-Type": "application/json"})
    finally:
        main.app.dependency_overrides.pop(get_db, None)
        main.app.dependency_overrides.pop(get_session_user, None)
    assert r.status_code == 400, r.text
    assert r.json() == {"detail": detail}
    assert session.rollbacks == 1


# =============================================================================================
# LDAP-Thread-Pool beim Herunterfahren
# =============================================================================================
@pytest.fixture
def fresh_ldap_pool():
    sso_ldap.shutdown_for_tests()
    yield
    sso_ldap.shutdown_for_tests()


def test_ldap_shutdown_without_pool_is_noop(fresh_ldap_pool):
    assert sso_ldap._executor is None
    sso_ldap.shutdown_executor()
    sso_ldap.shutdown_executor()
    assert sso_ldap._executor is None


def test_ldap_shutdown_stops_pool_and_new_calls_create_a_new_one(fresh_ldap_pool):
    pool = sso_ldap._get_executor()
    assert pool.submit(lambda: 41 + 1).result(timeout=5) == 42
    sso_ldap.shutdown_executor()
    assert sso_ldap._executor is None
    with pytest.raises(RuntimeError):
        pool.submit(lambda: None)     # beendeter Pool nimmt nichts mehr an
    assert asyncio.run(sso_ldap.run_limited(lambda: "ok", timeout=5)) == "ok"
    assert sso_ldap._executor is not None and sso_ldap._executor is not pool


@pytest.fixture
def lifespan_steps(monkeypatch, fresh_ldap_pool):
    """Alle Startschritte als Aufzeichner (wie test_lifespan_order.py), dazu der LDAP-Shutdown."""
    calls: list[str] = []

    def rec(name):
        async def _a(*a, **k):
            calls.append(name)

        return _a

    class _Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def commit(self):
            calls.append("commit")

    real_shutdown = sso_ldap.shutdown_executor

    def shutdown():
        calls.append("ldap_shutdown")
        real_shutdown()

    monkeypatch.setattr(main, "init_db", rec("init_db"))
    monkeypatch.setattr(secret_store, "init_secrets", rec("init_secrets"))
    monkeypatch.setattr(main, "async_session", lambda: _Session())
    monkeypatch.setattr(main, "create_initial_admin", rec("create_initial_admin"))
    monkeypatch.setattr(main, "_warn_missing_base_url", rec("base_url_hint"))
    monkeypatch.setattr(main, "_load_pdns_servers", rec("load_servers"))
    monkeypatch.setattr(metrics_runtime, "log_env_token_state", lambda: None)
    monkeypatch.setattr(background, "start_all", lambda: calls.append("background_start"))
    monkeypatch.setattr(background, "stop_all", rec("background_stop"))
    monkeypatch.setattr(sso_ldap, "shutdown_executor", shutdown)
    monkeypatch.setattr(settings, "BACKGROUND_WORKERS_ENABLED", True)
    return calls


async def test_lifespan_shuts_down_ldap_pool_after_background(lifespan_steps):
    async with main.lifespan(main.app):
        await sso_ldap.run_limited(lambda: None, timeout=5)     # Pool existiert waehrend des Betriebs
        assert sso_ldap._executor is not None
    assert lifespan_steps[-2:] == ["background_stop", "ldap_shutdown"]
    assert sso_ldap._executor is None


async def test_lifespan_ldap_shutdown_without_pool_and_after_failing_background_stop(lifespan_steps, monkeypatch):
    async with main.lifespan(main.app):
        pass
    assert lifespan_steps[-1] == "ldap_shutdown" and sso_ldap._executor is None

    async def broken_stop():
        lifespan_steps.append("background_stop_failed")
        raise RuntimeError("Worker haengt")

    monkeypatch.setattr(background, "stop_all", broken_stop)
    sso_ldap._get_executor()
    with pytest.raises(RuntimeError):
        async with main.lifespan(main.app):
            pass
    assert lifespan_steps[-2:] == ["background_stop_failed", "ldap_shutdown"]
    assert sso_ldap._executor is None


# =============================================================================================
# Oeffentliche Basis-URL: eine Implementierung fuer Reset-Mail/DynDNS und SSO
# =============================================================================================
BASE_URL_CASES = [
    # (app_base_url, WEBAUTHN_ORIGIN, erwartet)
    (None, "", ""),
    ("", "", ""),
    ("   ", "", ""),
    (" https://dns.example.com/ ", "https://origin.example", "https://dns.example.com"),
    ("https://dns.example.com/panel/", "", "https://dns.example.com/panel"),
    (None, "https://origin.example/, https://b.example", "https://origin.example"),
    ("", " https://origin.example ", "https://origin.example"),
    (None, None, ""),
]


@pytest.mark.parametrize("stored,origin,expected", BASE_URL_CASES)
def test_public_base_url(stored, origin, expected, monkeypatch):
    monkeypatch.setattr(settings, "WEBAUTHN_ORIGIN", origin)
    assert password_reset_mail.public_base_url(stored) == expected


@pytest.mark.parametrize("stored,origin,expected", BASE_URL_CASES)
def test_both_call_sites_use_the_same_resolution(stored, origin, expected, monkeypatch):
    monkeypatch.setattr(settings, "WEBAUTHN_ORIGIN", origin)

    async def get_setting(db, key):
        assert key == "app_base_url"
        return stored

    monkeypatch.setattr(password_reset_mail.system_settings, "get_setting", get_setting)
    assert asyncio.run(password_reset_mail.resolve_public_base_url(object())) == expected
    values = {} if stored is None else {sso_settings.BASE_URL_KEY: stored}
    assert sso_settings.config_from_values(values).base_url == expected


def test_sso_settings_has_no_own_base_url_logic():
    assert sso_settings.public_base_url is password_reset_mail.public_base_url
    assert not hasattr(sso_settings, "_resolve_base_url")


# =============================================================================================
# MariaDB: echte Endpunkte mit einzelnen Surrogaten (requires_db)
# =============================================================================================
@pytest.fixture
def db_env(fresh_db):
    from app.core.auth import create_access_token, hash_password
    from app.core.database import async_session
    from app.models.models import User

    secret_store.configure_for_tests()

    async def make():
        async with async_session() as s:
            admin = User(username="w301_" + uuid.uuid4().hex[:6], hashed_password=hash_password("x-passwort-1"),
                         role="admin", is_active=True, display_name="Vorher")
            s.add(admin)
            await s.commit()
            await s.refresh(admin)
            return admin

    admin = asyncio.run(make())
    token = create_access_token(data={"sub": str(admin.id)}, user=admin)
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    return TestClient(main.app, raise_server_exceptions=False), headers, admin


async def _display_name(user_id: int):
    from sqlalchemy import select

    from app.core.database import async_session
    from app.models.models import User

    async with async_session() as s:
        return (await s.execute(select(User.display_name).where(User.id == user_id))).scalar_one()


@requires_db
@pytest.mark.parametrize("char,detail", [("\ud800", SURROGATE), ("\udfff", SURROGATE), ("\udc80", UNSTORABLE)],
                         ids=["ud800", "udfff", "udc80"])
def test_db_profile_update_with_lone_surrogate(db_env, char, detail):
    """Vor 3.0.1: \\ud800/\\udfff -> 400 mit englischem Codec-Text, \\udc80 -> 500 (MariaDB 1366)."""
    client, headers, admin = db_env
    r = client.put("/api/v1/auth/me", content=json.dumps({"display_name": "Neu " + char}), headers=headers)
    assert r.status_code == 400, r.text
    assert r.json() == {"detail": detail}
    assert asyncio.run(_display_name(admin.id)) == "Vorher"
    r = client.put("/api/v1/auth/me", content=json.dumps({"display_name": "Neu ✓"}), headers=headers)
    assert r.status_code == 200, r.text
    assert asyncio.run(_display_name(admin.id)) == "Neu ✓"


@requires_db
@pytest.mark.parametrize("char", ["\ud800", "\udc80"], ids=["ud800", "udc80"])
def test_db_template_create_with_lone_surrogate(db_env, char):
    client, headers, _admin = db_env
    body = {"name": "w301-" + uuid.uuid4().hex[:6] + char, "nameservers": ["ns1.example.com."], "records": []}
    r = client.post("/api/v1/templates", content=json.dumps(body), headers=headers)
    assert r.status_code == 400, r.text
    assert r.json()["detail"] in (SURROGATE, UNSTORABLE)
