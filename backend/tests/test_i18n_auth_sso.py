"""Anmeldung, Benutzer, SSO und Einrichtung mit ``X-UI-Language``: jede Sprache bekommt ihren Text, ohne Header bleibt
die Antwort unveraendert deutsch (3.0.2, Kataloge ``auth.json`` und ``sso.json``).

Laeuft an der echten App (Middleware, Fehlerbehandlung, uebersetzende Router) mit der SQLite-Datenbank aus ``f10fakes``.
"""
from __future__ import annotations

import hashlib
import json

import httpx
import pytest
from ldap3.core import exceptions as lexc
from pwdlib import PasswordHash
from pwdlib.hashers.bcrypt import BcryptHasher

import f10fakes
import test_sso_ldap as ldap_tests
import test_sso_oidc as oidc_tests
from f10fakes import F10Env, session_headers
from app import main
from app.core import auth as core_auth
from app.core import login_rate_limit as lrl
from app.core import secrets as secret_store
from app.core.config import settings
from app.core.database import get_db
from app.i18n import LANGUAGES, core
from app.models.models import PanelToken
from app.routers import auth as auth_router
from app.routers import settings_sso
from app.routers import sso as sso_router
from app.services import sso_ldap, sso_oidc
from app.services.sso_ldap import LdapIdentity
from app.services.sso_oidc import OidcError
from app.services.sso_provisioning import ExternalProfile

PW = "Passwort-123"
ISS = "https://idp.example.com/realms/firma"
OIDC_ON = {"app_base_url": "https://dns.example.com", "oidc_enabled": True, "oidc_issuer": ISS,
           "oidc_client_id": "pdns", "oidc_client_secret": "client-secret-1"}
LDAP_ON = {"ldap_enabled": True, "ldap_server_urls": '["ldaps://dc1.example.com"]',
           "ldap_user_base_dn": "DC=example,DC=com"}
ALL = (None, *LANGUAGES)
FOREIGN = [lang for lang in LANGUAGES if lang != "de"]


def _reset():
    lrl.reset_for_tests()
    sso_oidc.reset_for_tests()
    sso_router.reset_for_tests()
    core_auth._TOTP_USED.clear()
    auth_router._RESET_LINK_LAST.clear()


@pytest.fixture
def detached(monkeypatch):
    from app.services import audit

    calls = []

    async def fake(action, *a, **kw):
        calls.append((action, kw))

    monkeypatch.setattr(audit, "write_audit_detached", fake)
    monkeypatch.setattr(sso_router, "write_audit_detached", fake)
    return calls


@pytest.fixture
def env(detached, monkeypatch):
    _reset()
    secret_store.configure_for_tests()
    # viele Anmeldungen je Test: bcrypt mit der kleinsten Stufe (4) statt der echten
    monkeypatch.setattr(core_auth, "password_hash", PasswordHash((BcryptHasher(rounds=4),)))
    monkeypatch.setattr(f10fakes, "_HASH_CACHE", {})
    monkeypatch.setattr(auth_router, "_DUMMY_HASH", None)
    e = F10Env()
    main.app.dependency_overrides[get_db] = e.app.dependency_overrides[get_db]
    e.app = main.app
    yield e
    main.app.dependency_overrides.pop(get_db, None)
    e.close()
    _reset()


def text(template: str, language, **params) -> str:
    """Erwarteter Text; Parameter duerfen selbst Vorlagen sein (``("Benutzersuche",)`` = uebersetzen)."""
    params = {k: text(v[0], language) if isinstance(v, tuple) else v for k, v in params.items()}
    entry = core.CATALOG[template]
    found = template if language is None else entry.get(language, template if language == "de" else None)
    assert found, f"keine Uebersetzung ({language}): {template}"
    return found.format(**params) if params else found


def ask(env, method: str, path: str, *, status: int, headers=None, **kw) -> dict:
    """Dieselbe Anfrage ohne Header und in allen Sprachen; Rueckgabe {Sprache: JSON}. Zaehler je Anfrage neu."""
    out = {}
    for language in ALL:
        _reset()
        h = {**(headers or {}), **({"X-UI-Language": language} if language else {})}
        r = env.client().request(method, "/api/v1" + path, headers=h, **kw)
        assert r.status_code == status, (language, r.status_code, r.text)
        out[language] = r.json()
    return out


def check(answers: dict, template: str, pick=lambda body: body["detail"], **params) -> None:
    for language, body in answers.items():
        assert pick(body) == text(template, language, **params), language
    # jede Fremdsprache wirklich uebersetzt
    assert all(pick(answers[lang]) != pick(answers[None]) for lang in FOREIGN)


# ---------------------------------------------------------------------------------------------------------- Anmeldung
def test_login_text_is_the_same_for_unknown_user_and_wrong_password(env):
    env.add_user("bob")
    env.add_user("ext", auth_source="ldap", issuer="ldap", ext_id="g-1")
    answers = [ask(env, "POST", "/auth/login", status=401, data={"username": name, "password": "falsch-1"})
               for name in ("bob", "niemand", "ext")]
    assert answers[0] == answers[1] == answers[2]
    check(answers[0], "Falscher Benutzername oder Passwort")


@pytest.mark.parametrize("error, template", [
    (sso_ldap.LdapUnavailable("weg"), "Der Anmeldedienst (LDAP) ist nicht erreichbar. Bitte später erneut versuchen."),
    (sso_ldap.LdapConfigError("bind"),
     "Die LDAP-Anmeldung ist fehlerhaft konfiguriert – bitte den Administrator informieren."),
])
def test_login_text_with_broken_ldap_does_not_reveal_local_accounts(env, monkeypatch, error, template):
    async def authenticate(*_a, **_k):
        raise error

    monkeypatch.setattr(sso_ldap, "authenticate", authenticate)
    env.set_settings(**LDAP_ON)
    env.add_user("bob")
    known, unknown = (ask(env, "POST", "/auth/login", status=503, data={"username": n, "password": "falsch-1"})
                      for n in ("bob", "niemand"))
    assert known == unknown
    check(known, template)


def test_login_refusals(env):
    env.add_user("aus", is_active=False)
    env.add_user("nurlokal")
    totp = env.add_user("zwei", totp_enabled=True, totp_secret="JBSWY3DPEHPK3PXP")
    check(ask(env, "POST", "/auth/login", status=403, data={"username": "aus", "password": PW}),
          "Konto ist deaktiviert")
    check(ask(env, "POST", "/auth/login", status=401, data={"username": "zwei", "password": PW, "totp_code": "abc"}),
          "Falscher TOTP-Code")
    pending = core_auth.create_two_factor_pending_token(totp.id, method="password")
    check(ask(env, "POST", "/auth/login/2fa", status=401, json={"two_factor_token": pending, "totp_code": "abcd"}),
          "Falscher TOTP-Code")
    gone = core_auth.create_two_factor_pending_token(4711, method="password")
    check(ask(env, "POST", "/auth/login/2fa", status=401, json={"two_factor_token": gone, "totp_code": "abcd"}),
          "Nicht anmeldbar")
    check(ask(env, "POST", "/auth/login/2fa", status=401, json={"totp_code": "123456"}),
          "Ungültiger oder abgelaufener Zweitschritt-Token")
    env.set_settings(sso_local_login_enabled=False)
    check(ask(env, "POST", "/auth/login", status=403, data={"username": "nurlokal", "password": PW}),
          "Die Anmeldung mit lokalem Konto ist deaktiviert – bitte über SSO anmelden.")


def test_login_rate_limit_and_wrong_jwt_algorithm(env, monkeypatch):
    env.add_user("bob")
    limited = {}
    for language in ALL:
        _reset()
        for _ in range(20):
            lrl.record_failed_login("198.51.100.10", "bob")
        r = env.client().post("/api/v1/auth/login", data={"username": "bob", "password": PW},
                              headers={"X-UI-Language": language} if language else {})
        assert r.status_code == 429
        limited[language] = r.json()
    check(limited, "Zu viele fehlgeschlagene Anmeldeversuche. Bitte später erneut versuchen.")
    # Fehlkonfiguration: der Betreiber sieht den Grund direkt in der Anmeldung
    monkeypatch.setattr(settings, "JWT_ALGORITHM", "RS256")
    answers = ask(env, "POST", "/auth/login", status=400, data={"username": "bob", "password": PW})
    check(answers, "JWT_ALGORITHM {alg} wird nicht unterstuetzt (erlaubt: {allowed})", pick=lambda b: b["error"],
          alg="'RS256'", allowed="HS256, HS384, HS512")
    assert answers[None] == {"error": "JWT_ALGORITHM 'RS256' wird nicht unterstuetzt (erlaubt: HS256, HS384, HS512)"}
    assert "unterstützt" in answers["de"]["error"]


def test_session_and_register_messages(env, monkeypatch):
    check(ask(env, "GET", "/auth/me", status=401), "Nicht angemeldet")
    env.set_settings(registration_enabled=True)
    env.add_user("bob", email="bob@example.com")
    body = {"username": "bob", "password": "Neues-Passwort-1", "display_name": "Bob"}
    check(ask(env, "POST", "/auth/register", status=400, json=body), "Benutzername existiert bereits")
    env.set_settings(registration_enabled=False)
    check(ask(env, "POST", "/auth/register", status=403, json=body), "Registrierung ist deaktiviert")
    # Erstinstallation: ein Admin ist schon da
    monkeypatch.setattr(settings, "ENABLE_REGISTRATION", True)
    setup = {"username": "root", "email": "root@example.com", "password": "Neues-Passwort-1", "display_name": "Root"}
    check(ask(env, "POST", "/setup/register", status=403, json=setup),
          "Registrierung nicht mehr möglich – Admin existiert bereits")


# ---------------------------------------------------------------------------------------------- Konto und Benutzer
def test_own_account_messages(env):
    bob = env.add_user("bob")
    ext = env.add_user("ext", auth_source="ldap", issuer="ldap", ext_id="g-1")
    h = session_headers(bob)
    wrong = ask(env, "PUT", "/auth/me/password", status=400, headers=h,
                json={"current_password": "falsch-1", "new_password": "Neues-Passwort-1"})
    check(wrong, "Aktuelles Passwort ist falsch")
    assert {b["code"] for b in wrong.values()} == {"current_password_wrong"}      # Maschinencode bleibt gleich
    same = ask(env, "PUT", "/auth/me/password", status=400, headers=h,
               json={"current_password": PW, "new_password": PW})
    assert {b["code"] for b in same.values()} == {"password_unchanged"}
    assert len({b["detail"] for b in same.values()}) == 6                          # None und "de" gleich
    check(ask(env, "PUT", "/auth/me", status=200, headers=h, json={"display_name": "Bob"}), "Profil aktualisiert",
          pick=lambda b: b["message"])
    check(ask(env, "PUT", "/auth/me", status=400, headers=session_headers(ext), json={"username": "neu"}),
          "Der Benutzername wird beim Anmeldedienst verwaltet und kann nicht geändert werden")


def test_user_administration_messages(env):
    root = env.add_user("root", role="admin")
    env.add_user("bob", email="bob@example.com")
    h = session_headers(root)
    check(ask(env, "PUT", "/auth/users/4711", status=404, headers=h, json={"display_name": "x"}),
          "Benutzer nicht gefunden")
    check(ask(env, "PUT", f"/auth/users/{root.id}/reset-password", status=400, headers=h),
          "Das eigene Passwort bitte unter Einstellungen ändern")
    taken = {"username": "neu", "password": "Neues-Passwort-1", "email": "bob@example.com"}
    check(ask(env, "POST", "/auth/users", status=409, headers=h, json=taken), "E-Mail wird bereits verwendet")
    bob = env.user_by_name("bob")
    check(ask(env, "GET", "/auth/users", status=403, headers=session_headers(bob)),
          "Nur Administratoren haben Zugriff")
    # Erfolgstext mit Parameter; Audit und Datenbank bleiben deutsch bzw. sprachfrei
    done = ask(env, "PUT", f"/auth/users/{bob.id}/reset-password", status=200, headers=h)
    check(done, "Passwort für '{user}' wurde zurückgesetzt.", pick=lambda b: b["message"], user="bob")
    check(done, "Bitte unverzüglich an den Nutzer weitergeben – das Passwort wird nicht erneut angezeigt.",
          pick=lambda b: b["hint"])
    details = [a.details for a in env.audits("USER_PASSWORD_RESET")]
    assert len(details) == len(ALL) and all(d == details[0] for d in details)


def test_reset_link_names_the_real_menu_path(env):
    root = env.add_user("root", role="admin")
    bob = env.add_user("bob", email="bob@example.com")
    link = lambda: ask(env, "POST", f"/auth/users/{bob.id}/send-reset-link", status=400,  # noqa: E731
                       headers=session_headers(root))
    answers = link()
    check(answers, "Keine öffentliche Basis-URL konfiguriert (Einstellungen → Profil → Öffentliche Basis-URL)")
    assert "(Settings → Profile → Public base URL)" in answers["en"]["detail"]
    env.set_settings(app_base_url="https://dns.example.com")
    check(link(), "E-Mail-Versand ist nicht eingerichtet (Einstellungen → SMTP)")


def test_panel_token_messages(env):
    bob = env.add_user("bob")
    plain = "dnsmgr_usr_" + "B" * 43
    env.session.add(PanelToken(user_id=bob.id, name="ci", token_hash=hashlib.sha256(plain.encode()).hexdigest(),
                               token_prefix=plain[:16], is_active=True, permission="read"))
    env.session.commit()
    bad = {"Authorization": "Bearer dnsmgr_usr_" + "C" * 43}
    check(ask(env, "GET", "/auth/me", status=401, headers=bad), "Ungültiger API-Token")
    check(ask(env, "PUT", "/auth/me", status=403, headers={"Authorization": f"Bearer {plain}"}, json={}),
          "Dieser API-Token hat nur Leserechte")


# ------------------------------------------------------------------------------------------------- SSO-Einstellungen
def test_step_up_and_consistency(env):
    h = session_headers(env.add_user("root", role="admin"))
    url = "/settings/sso"
    answers = ask(env, "PUT", url, status=403, headers=h, json={"oidc": {"issuer": ISS}})
    check(answers, "Bitte zur Bestätigung das aktuelle Passwort eingeben", pick=lambda b: b["detail"]["message"])
    assert {b["detail"]["code"] for b in answers.values()} == {"stepup_required"}
    answers = ask(env, "PUT", url, status=403, headers=h,
                  json={"oidc": {"issuer": ISS}, "step_up": {"current_password": "falsch-1"}})
    check(answers, "Bestätigung fehlgeschlagen – Passwort oder 2FA-Code ist falsch",
          pick=lambda b: b["detail"]["message"])
    step = {"step_up": {"current_password": PW}}
    check(ask(env, "PUT", url, status=400, headers=h, json={"oidc": {"enabled": True}, **step}),
          "Für OIDC müssen Issuer-URL und Client-ID gesetzt sein")
    check(ask(env, "PUT", url, status=400, headers=h, json={
        "oidc": {"enabled": True, "issuer": ISS, "client_id": "pdns", "client_secret": "s-1"}, **step}),
        "Für OIDC muss zuerst die öffentliche Basis-URL gesetzt werden (Einstellungen → Profil)")
    env.set_settings(app_base_url="https://dns.example.com")
    answers = ask(env, "PUT", url, status=400, headers=h, json={
        "oidc": {"enabled": True, "issuer": ISS, "client_id": "pdns", "client_secret": "s-1", "admin_groups": ["a"],
                 "role_mode": "sync", "groups_claim": ""}, **step})
    template = "Für die Rollen-Zuordnung müssen Gruppen ermittelt werden (Gruppen-Claim bzw. Gruppenmodus)"
    check(answers, template)
    assert answers[None]["detail"] == template and "„Gruppen ermitteln“" in answers["de"]["detail"]
    check(ask(env, "PUT", url, status=200, headers=h, json={"oidc": {"display_name": "Firma"}}),
          "SSO-Einstellungen gespeichert", pick=lambda b: b["message"])
    assert "gespeichert" not in json.dumps([a.details for a in env.audits()])


@pytest.mark.parametrize("body, template, params", [
    ({"oidc": {"issuer": "http://idp.example.com"}}, "Die Issuer-URL muss mit https:// beginnen", {}),
    ({"oidc": {"scopes": "openid ä"}}, "Ungültiger Scope: {scope}", {"scope": "ä"}),
    ({"ldap": {"server_urls": ["http://dc1.example.com"]}}, "Ungültige LDAP-Server-URL: {url}",
     {"url": "http://dc1.example.com"}),
    ({"ldap": {"user_filter": "uid=x"}},
     "Der Benutzerfilter muss mit ( beginnen, {username} enthalten und ausgeglichene Klammern haben", {}),
    ({"ldap": {"allowed_groups": ["pdns"]}},
     "Ungültiger Gruppen-DN: {dn} – bitte den vollständigen DN angeben, z. B. "
     "CN=pdns-admins,OU=Groups,DC=example,DC=com", {"dn": "pdns"}),
])
def test_field_errors(env, body, template, params):
    h = session_headers(env.add_user("root", role="admin"))
    answers = ask(env, "PUT", "/settings/sso", status=422, headers=h, json=body)
    for language, answer in answers.items():
        msg, wanted = answer["detail"][0]["msg"], text(template, language, **params)
        # ohne Header der Pydantic-Wortlaut von 3.0.1
        assert msg == (f"Value error, {wanted}" if language is None else wanted)
    assert len({a["detail"][0]["msg"] for a in answers.values()}) >= 5


def test_issuer_change_warning_has_no_plural_forms(env, monkeypatch):
    async def quiet(**_kw):
        return 0

    monkeypatch.setattr(settings_sso, "notify_local_admins", quiet)
    h = session_headers(env.add_user("root", role="admin"))
    env.add_user("x", auth_source="oidc", issuer=ISS, ext_id="s")
    answers = {}
    for language in ALL:
        _reset()
        env.set_settings(**OIDC_ON)
        r = env.client().put("/api/v1/settings/sso", headers={**h, **({"X-UI-Language": language} if language else {})},
                             json={"oidc": {"issuer": "https://neu.example.com", "client_secret": "neu-1"},
                                   "step_up": {"current_password": PW}})
        assert r.status_code == 200, r.text
        answers[language] = r.json()
    template = ("{n} bestehende OIDC-Konten sind an den bisherigen Issuer gebunden und werden nicht übernommen – diese "
                "Personen erhalten bei der nächsten Anmeldung neue Konten.")
    for language, body in answers.items():
        assert text(template, language, n=1) in body["warnings"]


# --------------------------------------------------------------------------------------------------- Verbindungstest
def _ldap_test(env, monkeypatch, status=200, factory=None, user=None, password=None, **ldap):
    real = sso_ldap.test_connection

    async def with_factory(cfg, name, pw, **_kw):
        return await real(cfg, name, pw, _conn_factory=factory)

    monkeypatch.setattr(sso_ldap, "test_connection", with_factory)
    admin = env.user_by_name("root") or env.add_user("root", role="admin")
    body = {"target": "ldap", "test_username": user, "test_password": password, "ldap": {
        "server_urls": ["ldaps://dc1.example.com"], "security": "ldaps", "bind_dn": ldap_tests.SVC_DN,
        "bind_password": "svc-pw", "user_base_dn": "DC=example,DC=com", **ldap}}
    out = ask(env, "POST", "/settings/sso/test", status=status, headers=session_headers(admin), json=body)
    monkeypatch.setattr(sso_ldap, "test_connection", real)
    return out


def _error(body):
    return body["error"]


def test_ldap_connection_test_texts(env, monkeypatch, detached):
    directory = ldap_tests.Directory()
    run = lambda **kw: _ldap_test(env, monkeypatch, factory=directory.factory, **kw)  # noqa: E731
    check(run(), "Verbindung und Bind des Dienstkontos erfolgreich", pick=lambda b: b["message"])
    check(run(user="jdoe", password="user-pw"), "Benutzer gefunden", pick=lambda b: b["message"])
    check(run(user="jdoe", password="falsch"), "Passwort des Testbenutzers falsch", pick=_error)
    check(run(user="niemand"), "Benutzer nicht gefunden", pick=_error)
    check(run(user="jdoe", unique_id_attr="entryUUID"), "Attribut {attr} fehlt beim Benutzer", pick=_error,
          attr="entryUUID")
    groups = run(user="jdoe", group_mode="none", allowed_groups=[ldap_tests.ADMINS])
    template = "Gruppenmodus „keine Gruppen“ – erlaubte Gruppen und Rollen-Zuordnung greifen nicht"
    for language, body in groups.items():
        assert text(template, language) in body["warnings"]
    # im Audit steht immer der deutsche Text
    assert {a.error_message for a in env.audits("SSO_SETTINGS_TEST")} == {None}
    assert {kw["error_message"] for _a, kw in detached} == {"SSO-Test fehlgeschlagen"}


@pytest.mark.parametrize("mode, what", [("attr", "Benutzersuche"), ("search", "Gruppensuche")])
def test_ldap_search_names_are_translated_inside_the_message(env, monkeypatch, mode, what):
    directory = ldap_tests.Directory()

    def factory(server, **kw):
        conn = directory.factory(server, **kw)
        real = conn.search

        def search(base, flt, *a, **k):
            found = real(base, flt, *a, **k)
            if base.startswith("OU=Fehlt"):
                conn.result = {"result": 32, "description": "noSuchObject"}
            return found

        conn.search = search
        return conn

    extra = {"user_base_dn": "OU=Fehlt,DC=example,DC=com"} if mode == "attr" else {
        "group_mode": "search", "group_base_dn": "OU=Fehlt,DC=example,DC=com"}
    answers = _ldap_test(env, monkeypatch, factory=factory, user="jdoe", **extra)
    check(answers, "{what}: Suchbasis nicht gefunden", pick=_error, what=(what,))
    assert answers[None]["error"] == f"{what}: Suchbasis nicht gefunden"


def test_ldap_unreachable_starttls_and_queue(env, monkeypatch):
    dead = lambda exc: lambda _s, **_k: ldap_tests._DeadConn(exc)  # noqa: E731
    answers = _ldap_test(env, monkeypatch, factory=dead(lexc.LDAPSocketOpenError("socket connection error")))
    check(answers, "Verbindung zu {url} fehlgeschlagen: {reason}", pick=_error, url="ldaps://dc1.example.com",
          reason="LDAPSocketOpenError: socket connection error")
    directory = ldap_tests.Directory()

    class Refused(ldap_tests._StartTlsConn):
        def start_tls(self):
            return False

    answers = _ldap_test(env, monkeypatch, factory=lambda s, **k: Refused(directory.factory(s, **k)),
                         security="starttls", server_urls=["ldap://dc1.example.com"])
    assert answers[None]["error"].endswith("LDAPStartTLSError: StartTLS abgelehnt")
    for language in LANGUAGES:
        assert answers[language]["error"].endswith("LDAPStartTLSError: " + text("StartTLS abgelehnt", language))

    async def slow(*_a, **_k):
        raise sso_ldap.LdapUnavailable(sso_ldap.M("Zeitueberschreitung"))

    monkeypatch.setattr(sso_ldap, "run_limited", slow)
    answers = _ldap_test(env, monkeypatch, factory=directory.factory)
    check(answers, "LDAP nicht erreichbar: {reason}", pick=_error, reason=("Zeitueberschreitung",))
    assert answers[None]["error"] == "LDAP nicht erreichbar: Zeitueberschreitung"
    assert answers["de"]["error"] == "LDAP nicht erreichbar: Zeitüberschreitung"


def test_oidc_connection_test_texts(env):
    env.set_settings(app_base_url="https://dns.example.com")
    h = session_headers(env.add_user("root", role="admin"))
    idp = oidc_tests.FakeIdP()

    def run():
        answers = {}
        for language in ALL:
            _reset()
            sso_oidc.set_transport_for_tests(httpx.MockTransport(idp.handler))
            r = env.client().post("/api/v1/settings/sso/test", json={
                "target": "oidc", "oidc": {"issuer": ISS, "client_id": "pdns"}},
                headers={**h, **({"X-UI-Language": language} if language else {})})
            assert r.status_code == 200, r.text
            answers[language] = r.json()
        return answers

    ok = run()
    check(ok, "Discovery und Schlüssel erfolgreich geladen", pick=lambda b: b["message"])
    check(ok, "Client-ID und Secret werden erst bei der ersten Anmeldung geprüft", pick=lambda b: b["warnings"][0])
    idp.meta = oidc_tests.metadata(jwks_uri="http://idp.example.com/certs")
    insecure = run()
    for language, body in insecure.items():       # Vorlage in Vorlage: "{what} nutzt kein HTTPS" / "Endpunkt {name}"
        assert body["error"] == text("{what} nutzt kein HTTPS", language,
                                     what=text("Endpunkt {name}", language, name="jwks_uri"))
    assert insecure[None]["error"] == "Endpunkt jwks_uri nutzt kein HTTPS"
    idp.meta = oidc_tests.metadata()
    real, idp.jwks = idp.jwks, lambda: {"keys": "nein"}
    keys = run()
    check(keys, "JWKS konnte nicht geladen werden: {reason}", pick=_error, reason=("kein Schlüsselsatz",))
    assert keys[None]["error"] == "JWKS konnte nicht geladen werden: kein Schlüsselsatz"
    idp.jwks = real
    idp.fail["/realms/firma/.well-known/openid-configuration"] = httpx.ConnectError("down")
    check(run(), "Discovery fehlgeschlagen: {reason}", pick=_error, reason="ConnectError")


# ------------------------------------------------------------------------------------------------------ Verknuepfung
def test_link_messages(env, monkeypatch, detached):
    state = {"error": None, "identity": None}

    async def authenticate(*_a, **_k):
        if state["error"]:
            raise state["error"]
        return state["identity"]

    async def discovery(*_a, **_k):
        raise OidcError("discovery", "Issuer passt nicht zur Konfiguration")

    monkeypatch.setattr(sso_ldap, "authenticate", authenticate)
    monkeypatch.setattr(sso_oidc, "get_provider_metadata", discovery)
    env.set_settings(**LDAP_ON, **OIDC_ON)
    env.add_user("root", role="admin")
    h = session_headers(env.add_user("bob"))
    env.add_user("vergeben", auth_source="ldap", issuer="ldap", ext_id="guid-1")
    url = "/auth/me/sso/ldap/link"
    body = {"current_password": PW, "ldap_username": "b.dir", "ldap_password": "x-pw-1"}
    link = lambda status: ask(env, "POST", url, status=status, headers=h, json=body)  # noqa: E731
    check(link(400), "LDAP-Anmeldung fehlgeschlagen – Benutzername oder Passwort falsch")
    state["identity"] = LdapIdentity(dn="CN=b.dir,DC=example,DC=com", profile=ExternalProfile(
        source="ldap", issuer="ldap", subject="guid-1", username_hint="b.dir", email=None, email_verified=None,
        display_name=None, groups=None))
    check(link(409), "Dieses Verzeichnis-Konto ist bereits mit einem anderen Panel-Konto verknüpft")
    assert {kw["error_message"] for _a, kw in detached} == {"link_conflict"}
    # der Grund aus dem Dienst steht nur im Log, die Antwort nennt ihn in keiner Sprache
    check(ask(env, "POST", "/auth/me/sso/oidc/link", status=502, headers=h, json={"current_password": PW}),
          "Der Anmeldedienst ist nicht erreichbar – bitte später erneut versuchen")
    env.set_settings(ldap_allow_linking=False)
    check(link(400), "Die Verknüpfung mit LDAP ist nicht aktiviert")


# -------------------------------------------------------------------------------------------------- Audit und Kataloge
def test_failed_login_audit_is_independent_of_the_language(env, detached):
    env.add_user("bob")
    ask(env, "POST", "/auth/login", status=401, data={"username": "bob", "password": "falsch-1"})
    rows = [(r.action, r.status, r.error_message, r.details) for r in env.audits("LOGIN_FAILED")]
    rows += [(action, kw.get("status"), kw.get("error_message"), kw.get("details")) for action, kw in detached]
    assert len(rows) == len(ALL) and all(row == rows[0] for row in rows)


def test_catalogues_are_complete_for_the_ui():
    """Jede Vorlage aus ``auth.json``/``sso.json`` in allen Sprachen (auch die seltenen: kein englischer Rueckfall)."""
    for name in ("auth.json", "sso.json"):
        entries = json.loads((core.CATALOG_DIR / name).read_text(encoding="utf-8"))
        assert entries
        for template, entry in entries.items():
            assert not [lang for lang in FOREIGN if not entry.get(lang)], (name, template)
