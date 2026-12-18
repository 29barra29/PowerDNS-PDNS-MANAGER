"""JWT mit joserfc statt python-jose (3.0.1): Bestandstokens, Standardformat, Ablehnungen wie bisher.

``fixtures/jwt_python_jose_300.json`` enthaelt Tokens, die PDNS Manager 3.0.0 (python-jose 3.5.0) mit den echten
``create_*``-Funktionen ausgestellt hat – je Token-Art (Session, Passwort-Reset, 2FA-Pending, WebAuthn-Registrierung/
-Anmeldung, OIDC-State Login/Verknuepfung) fuer drei Test-Schluessel (lang/HS256, kurz ``testsecret``/HS256,
lang/HS512), Ablauf ~2100, dazu je ein abgelaufenes Session-Token. Erzeugt im 3.0.0-Testimage: ``timedelta`` in
``app.core.auth``/``app.services.sso_oidc`` auf 74 Jahre umgebogen, ``settings.JWT_SECRET_KEY``/``JWT_ALGORITHM``
je Satz gesetzt, Benutzer ``id=7`` mit ``hashed_password="fixture-password-hash-3.0.0"``. Nur Test-Geheimnisse.

Die Gegenrichtung (neue Tokens sind Standard-JWTs, also auch fuer 3.0.0 bei einem Downgrade lesbar) prueft
``test_new_tokens_are_standard_hmac_jwts`` ohne joserfc mit ``hmac``/``base64``/``json`` der Standardbibliothek.
"""
import base64
import hashlib
import hmac
import json
import logging
import re
import time
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from authfakes import FakeSession, make_user
from app.core import auth
from app.core.config import settings
from app.services import sso_oidc

BACKEND = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((BACKEND / "tests" / "fixtures" / "jwt_python_jose_300.json").read_text(encoding="utf-8"))
SETS = FIXTURE["sets"]
FIXTURE_HASH = FIXTURE["password_hash"]
LONG_SECRET = "unit-test-secret-for-joserfc-0123456789"


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_json(obj) -> str:
    return b64url(json.dumps(obj, separators=(",", ":")).encode("utf-8"))


def unb64(seg: str) -> bytes:
    return base64.urlsafe_b64decode(seg + "=" * (-len(seg) % 4))


_HASHES = {"HS256": hashlib.sha256, "HS384": hashlib.sha384, "HS512": hashlib.sha512}


def hand_signed(header, claims, secret: str = LONG_SECRET, alg: str = "HS256") -> str:
    """JWT ohne joserfc (beliebige Header/Claims, auch ungueltige) – Signatur mit ``secret``."""
    signing_input = (b64url_json(header) + "." + b64url_json(claims)).encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, _HASHES[alg]).digest()
    return signing_input.decode("ascii") + "." + b64url(sig)


def future(seconds: int = 3600) -> int:
    return int(time.time()) + seconds


@pytest.fixture
def jwt_cfg(monkeypatch):
    """Setzt Schluessel/Algorithmus fuer einen Test (Cache des Schluessels haengt am Wert)."""
    def apply(secret: str = LONG_SECRET, alg: str = "HS256"):
        monkeypatch.setattr(settings, "JWT_SECRET_KEY", secret)
        monkeypatch.setattr(settings, "JWT_ALGORITHM", alg)
    apply()
    return apply


@pytest.fixture(autouse=True)
def _clear_single_use_state():
    auth._WEBAUTHN_USED.clear()
    sso_oidc.reset_for_tests()
    yield
    auth._WEBAUTHN_USED.clear()
    sso_oidc.reset_for_tests()


def _request(path: str = "/api/v1/servers") -> Request:
    return Request({
        "type": "http", "method": "GET", "path": path, "root_path": "", "headers": [], "query_string": b"",
        "client": ("192.0.2.10", 12345), "server": ("testserver", 80), "scheme": "http",
    })


def _set_id(s: dict) -> str:
    return f"{s['algorithm']}-{len(s['secret'])}"


# ---------------------------------------------------------------------------------------------
# Bestandstokens aus 3.0.0 (python-jose) bleiben gueltig – kein Zwangs-Logout beim Update
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("fx", SETS, ids=_set_id)
def test_python_jose_tokens_from_300_still_valid(jwt_cfg, fx):
    jwt_cfg(fx["secret"], fx["algorithm"])
    t = fx["tokens"]
    pwv = auth.password_version(FIXTURE_HASH)

    access = auth.decode_token(t["access"])
    assert access is not None
    assert access["sub"] == "7" and access["typ"] == "access" and access["role"] == "admin" and access["pwv"] == pwv
    assert isinstance(access["iat"], int) and isinstance(access["exp"], int)

    assert auth.decode_password_reset_token(t["password_reset"]) == 7
    assert auth.decode_password_reset_payload(t["password_reset"])["pwv"] == pwv

    pending = auth.decode_two_factor_pending_payload(t["2fa_pending"])
    assert pending["sub"] == 7 and pending["m"] == "ldap"
    assert auth.decode_two_factor_pending_token(t["2fa_pending"]) == 7

    reg = auth.decode_webauthn_challenge_token(t["webauthn_reg"], purpose=auth.TOKEN_TYPE_WEBAUTHN_REG)
    assert reg["chal"] == "cmVnLWNoYWxsZW5nZQ" and reg["sub"] == "7"
    authn = auth.decode_webauthn_challenge_token(t["webauthn_auth"], purpose=auth.TOKEN_TYPE_WEBAUTHN_AUTH)
    assert authn["chal"] == "YXV0aC1jaGFsbGVuZ2U" and "sub" not in authn

    login = auth.decode_oidc_state_token(t["oidc_state_login"])
    assert (login["st"], login["n"], login["cv"], login["it"]) == ("st-login", "n-login", "cv-login", "login")
    assert login["iss"] == "https://idp.example.com" and isinstance(login["iat"], int)
    link = sso_oidc.decode_oidc_state_token(t["oidc_state_link"])
    assert link["it"] == "link" and link["uid"] == 7 and link["pwv"] == pwv

    # Typ-Trennung bleibt: Reset-/Pending-Token sind keine Sessions, Session ist kein Reset-Link
    assert auth.decode_password_reset_token(t["access"]) is None
    assert auth.decode_two_factor_pending_payload(t["access"]) is None
    assert auth.decode_webauthn_challenge_token(t["webauthn_reg"], purpose=auth.TOKEN_TYPE_WEBAUTHN_AUTH) is None

    # abgelaufen bleibt abgelaufen
    assert auth.decode_token(t["access_expired"]) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("fx", SETS, ids=_set_id)
async def test_python_jose_session_from_300_authenticates(jwt_cfg, fx):
    """Die 3.0.0-Session laeuft durch ``get_current_user`` (pwv, iat -> auth_time) wie vorher."""
    jwt_cfg(fx["secret"], fx["algorithm"])
    user = make_user(role="admin", uid=7, username="alt")
    user.hashed_password = FIXTURE_HASH
    req = _request()
    assert await auth.get_current_user(req, db=FakeSession(user_row=user), token=fx["tokens"]["access"]) is user
    assert req.state.auth_via == "session"
    assert req.state.auth_time == auth.decode_token(fx["tokens"]["access"])["iat"]
    # Passwortwechsel beendet die Altsitzung weiterhin
    user.hashed_password = "anderer-hash"
    with pytest.raises(HTTPException) as exc:
        await auth.get_current_user(_request(), db=FakeSession(user_row=user), token=fx["tokens"]["access"])
    assert exc.value.status_code == 401 and exc.value.detail == auth.SESSION_EXPIRED_DETAIL


def test_python_jose_tokens_bound_to_secret_and_algorithm(jwt_cfg):
    long256, short256, long512 = SETS
    jwt_cfg(long256["secret"], "HS256")
    assert auth.decode_token(short256["tokens"]["access"]) is None          # anderer Schluessel
    jwt_cfg(long512["secret"], "HS256")
    assert auth.decode_token(long512["tokens"]["access"]) is None           # HS512-Token, HS256 konfiguriert
    jwt_cfg(long256["secret"], "HS512")
    assert auth.decode_token(long256["tokens"]["access"]) is None           # HS256-Token, HS512 konfiguriert


# ---------------------------------------------------------------------------------------------
# Neue Tokens: Standard-JWT (HMAC), ganzzahlige Zeitstempel
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("alg", ["HS256", "HS384", "HS512"])
def test_new_tokens_are_standard_hmac_jwts(jwt_cfg, alg):
    jwt_cfg(LONG_SECRET, alg)
    user = SimpleNamespace(id=7, hashed_password="h")
    tokens = [
        auth.create_access_token({"sub": "7", "role": "user"}, user=user),
        auth.create_password_reset_token(7, "h"),
        auth.create_two_factor_pending_token(7, method="oidc"),
        auth.create_webauthn_challenge_token("Y2g", purpose=auth.TOKEN_TYPE_WEBAUTHN_REG, user_id=7),
        sso_oidc.create_oidc_state_token(state="s", nonce="n", code_verifier="v", issuer="https://idp.example.com",
                                         intent="link", user_id=7, pwv="p"),
    ]
    for tok in tokens:
        h, p, s = tok.split(".")
        assert json.loads(unb64(h)) == {"typ": "JWT", "alg": alg}
        expected = hmac.new(LONG_SECRET.encode(), f"{h}.{p}".encode("ascii"), _HASHES[alg]).digest()
        assert hmac.compare_digest(unb64(s), expected)
        claims = json.loads(unb64(p))
        for k in ("exp", "iat", "nbf"):
            if k in claims:
                assert type(claims[k]) is int, (k, claims[k])
        assert claims["exp"] > time.time()
    access = json.loads(unb64(tokens[0].split(".")[1]))
    assert access["exp"] - access["iat"] == settings.JWT_EXPIRE_MINUTES * 60
    assert access["sub"] == "7" and access["typ"] == "access" and access["pwv"] == auth.password_version("h")


def test_encode_token_datetime_claims_and_no_mutation(jwt_cfg):
    exp = datetime(2099, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    claims = {"sub": "1", "exp": exp, "iat": exp - timedelta(hours=1), "nbf": datetime(2020, 1, 1, tzinfo=timezone.utc)}
    tok = auth.encode_token(claims)
    assert claims["exp"] is exp                                           # Eingabe unveraendert
    payload = auth.decode_token(tok)
    assert payload["exp"] == int(exp.timestamp()) and payload["iat"] == int(exp.timestamp()) - 3600
    assert payload["nbf"] == 1577836800


# ---------------------------------------------------------------------------------------------
# Ablehnungen (decode_token -> None, nie eine Ausnahme). Wie mit python-jose, ausser den bewusst strengeren
# Faellen exp_missing/exp_null (exp ist Pflicht), exp_string/nbf_string (python-jose wandelte Text per int()),
# unknown_crit_header (python-jose ignorierte crit).
# ---------------------------------------------------------------------------------------------
REJECTED = {
    "alg_none": lambda: (b64url_json({"alg": "none", "typ": "JWT"}) + "."
                         + b64url_json({"sub": "1", "exp": future()}) + "."),
    "alg_none_with_sig": lambda: hand_signed({"alg": "none"}, {"sub": "1", "exp": future()}),
    "other_hmac_alg": lambda: hand_signed({"alg": "HS512", "typ": "JWT"}, {"sub": "1", "exp": future()}, alg="HS512"),
    "rs256_header": lambda: hand_signed({"alg": "RS256", "typ": "JWT"}, {"sub": "1", "exp": future()}),
    "wrong_secret": lambda: hand_signed({"alg": "HS256"}, {"sub": "1", "exp": future()},
                                        secret="anderes-geheimnis-123"),
    "expired": lambda: hand_signed({"alg": "HS256"}, {"sub": "1", "exp": int(time.time()) - 5}),
    "exp_missing": lambda: hand_signed({"alg": "HS256"}, {"sub": "1", "typ": "access"}),
    "exp_null": lambda: hand_signed({"alg": "HS256"}, {"sub": "1", "exp": None}),
    "exp_string": lambda: hand_signed({"alg": "HS256"}, {"sub": "1", "exp": str(future())}),
    "exp_bool": lambda: hand_signed({"alg": "HS256"}, {"sub": "1", "exp": True}),
    "nbf_future": lambda: hand_signed({"alg": "HS256"}, {"sub": "1", "exp": future(), "nbf": future(600)}),
    "nbf_string": lambda: hand_signed({"alg": "HS256"}, {"sub": "1", "exp": future(), "nbf": "0"}),
    "iat_string": lambda: hand_signed({"alg": "HS256"}, {"sub": "1", "exp": future(), "iat": "jetzt"}),
    "iat_bool": lambda: hand_signed({"alg": "HS256"}, {"sub": "1", "exp": future(), "iat": False}),
    "sub_int": lambda: hand_signed({"alg": "HS256"}, {"sub": 1, "exp": future()}),
    "jti_int": lambda: hand_signed({"alg": "HS256"}, {"sub": "1", "exp": future(), "jti": 5}),
    "aud_string": lambda: hand_signed({"alg": "HS256"}, {"sub": "1", "exp": future(), "aud": "pdns-manager"}),
    "aud_list": lambda: hand_signed({"alg": "HS256"}, {"sub": "1", "exp": future(), "aud": ["a", "b"]}),
    "payload_list": lambda: hand_signed({"alg": "HS256"}, ["sub", "exp"]),
    "payload_string": lambda: hand_signed({"alg": "HS256"}, "kein-objekt"),
    "header_list": lambda: hand_signed(["alg"], {"sub": "1", "exp": future()}),
    "header_without_alg": lambda: hand_signed({"typ": "JWT"}, {"sub": "1", "exp": future()}),
    "unknown_crit_header": lambda: hand_signed({"alg": "HS256", "crit": ["x"], "x": 1}, {"sub": "1", "exp": future()}),
    "tampered_payload": lambda: (lambda t: t.split(".")[0] + "." + b64url_json({"sub": "1", "role": "admin",
                                                                            "exp": future()}) + "." + t.split(".")[2])(
        hand_signed({"alg": "HS256"}, {"sub": "1", "role": "user", "exp": future()})),
    "two_segments": lambda: "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0",
    "four_segments": lambda: hand_signed({"alg": "HS256"}, {"sub": "1", "exp": future()}) + ".x",
    "empty": lambda: "",
    "dots": lambda: "...",
    "garbage": lambda: "nicht-mal-ein-jwt",
    "bad_base64": lambda: "%%%.***.@@@",
    "non_ascii": lambda: "äöü.ß.€",
    "header_not_json": lambda: b64url(b"{kein json") + "." + b64url_json({"sub": "1"}) + ".c2ln",
    "huge": lambda: "a" * 200_000 + "." + "b" * 10 + ".c",
}


@pytest.mark.parametrize("name", sorted(REJECTED))
def test_invalid_tokens_rejected(jwt_cfg, name):
    tok = REJECTED[name]()
    assert auth.decode_token(tok) is None
    assert auth.decode_password_reset_token(tok) is None
    assert auth.decode_oidc_state_token(tok) is None


@pytest.mark.parametrize("value", [None, 123, b"abc", ["a.b.c"]])
def test_decode_token_non_string_input(jwt_cfg, value):
    assert auth.decode_token(value) is None


def test_python_jose_compatible_claim_rules(jwt_cfg):
    """Was python-jose akzeptierte, bleibt gueltig (nbf in der Vergangenheit, iat in der Zukunft, iss/jti als Text)."""
    ok = hand_signed({"alg": "HS256", "typ": "JWT"}, {
        "sub": "1", "exp": future(), "nbf": int(time.time()) - 10, "iat": future(120), "jti": "id-1",
        "iss": "https://idp.example.com", "typ": "access", "custom": {"x": [1, 2]},
    })
    payload = auth.decode_token(ok)
    assert payload is not None and payload["custom"] == {"x": [1, 2]}
    # Float-Zeitstempel (NumericDate) sind erlaubt
    assert auth.decode_token(hand_signed({"alg": "HS256"}, {"exp": future() + 0.5, "iat": time.time()})) is not None
    # ohne "typ"-Header (python-jose setzte ihn immer, Pflicht war er nie)
    assert auth.decode_token(hand_signed({"alg": "HS256"}, {"sub": "1", "exp": future()})) is not None


# ---------------------------------------------------------------------------------------------
# Konfiguration: Schluessel und Algorithmus
# ---------------------------------------------------------------------------------------------
def test_short_secret_works_with_one_log_warning(jwt_cfg, caplog):
    """Kurze Schluessel (Bestand, z. B. Tests mit JWT_SECRET_KEY=test) funktionieren; keine SecurityWarning,
    stattdessen genau eine Log-Warnung je Schluessel."""
    from joserfc.errors import SecurityWarning

    jwt_cfg("kurz-" + str(time.time_ns())[-6:])           # 11 Zeichen, eindeutig -> frischer Cache-Eintrag
    with warnings.catch_warnings(record=True) as rec, caplog.at_level(logging.WARNING, logger="app.core.auth"):
        warnings.simplefilter("always")
        tok = auth.create_access_token({"sub": "1"})
        assert auth.decode_token(tok)["sub"] == "1"
        assert auth.decode_token(auth.create_password_reset_token(1, "h"))["typ"] == "password_reset"
    assert not [w for w in rec if issubclass(w.category, SecurityWarning)]
    msgs = [r.getMessage() for r in caplog.records if "JWT_SECRET_KEY" in r.getMessage()]
    assert len(msgs) == 1 and "openssl rand -hex 64" in msgs[0]


def test_long_secret_no_warning(jwt_cfg, caplog):
    jwt_cfg("lang-genug-" + str(time.time_ns()))
    with caplog.at_level(logging.WARNING, logger="app.core.auth"):
        assert auth.decode_token(auth.create_access_token({"sub": "1"})) is not None
    assert not [r for r in caplog.records if "JWT_SECRET_KEY" in r.getMessage()]


def test_ci_secret_length_has_no_warning():
    # CI nutzt JWT_SECRET_KEY=test-secret-key (15 Byte) – oberhalb der joserfc-Grenze von 112 Bit
    assert len("test-secret-key".encode()) >= auth.JWT_MIN_SECRET_BYTES == 14


def test_empty_secret_rejected(jwt_cfg):
    tok = auth.create_access_token({"sub": "1"})
    jwt_cfg("")
    with pytest.raises(ValueError):
        auth.create_access_token({"sub": "1"})
    assert auth.decode_token(tok) is None
    # ein mit leerem Schluessel signiertes Token (unter python-jose moeglich) wird nie akzeptiert
    assert auth.decode_token(hand_signed({"alg": "HS256"}, {"sub": "1", "exp": future()}, secret="")) is None


def test_public_key_as_secret_rejected(jwt_cfg):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    pem = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    jwt_cfg(pem)
    with pytest.raises(ValueError):
        auth.create_access_token({"sub": "1"})
    assert auth.decode_token(hand_signed({"alg": "HS256"}, {"sub": "1", "exp": future()}, secret=pem)) is None


@pytest.mark.parametrize("alg", ["none", "RS256", "ES256", "hs256", ""])
def test_non_hmac_algorithm_setting_refused(jwt_cfg, alg):
    good = auth.create_access_token({"sub": "1"})
    jwt_cfg(LONG_SECRET, alg)
    with pytest.raises(ValueError):
        auth.create_access_token({"sub": "1"})
    assert auth.decode_token(good) is None
    unsigned = b64url_json({"alg": "none"}) + "." + b64url_json({"sub": "1", "exp": future()}) + "."
    assert auth.decode_token(unsigned) is None


def test_key_cache_follows_secret_change(jwt_cfg):
    tok = auth.create_access_token({"sub": "1"})
    assert auth.decode_token(tok) is not None
    jwt_cfg("ein-ganz-anderer-schluessel-fuer-den-test")
    assert auth.decode_token(tok) is None
    jwt_cfg(LONG_SECRET)
    assert auth.decode_token(tok) is not None


# ---------------------------------------------------------------------------------------------
# python-jose ist entfernt (PYSEC-2026-4298, ecdsa/Minerva ohne Fix)
# ---------------------------------------------------------------------------------------------
def test_no_python_jose_imports_left():
    pattern = re.compile(r"^\s*(from\s+jose(\.\w+)*\s+import|import\s+jose\b)", re.MULTILINE)
    hits = [str(p.relative_to(BACKEND)) for d in ("app", "tests", "alembic") if (BACKEND / d).is_dir()
            for p in (BACKEND / d).rglob("*.py") if pattern.search(p.read_text(encoding="utf-8"))]
    assert hits == []


def test_lock_without_python_jose_and_its_dependencies():
    lock = (BACKEND / "requirements.lock").read_text(encoding="utf-8")
    pins = {m.group(1).lower(): m.group(2) for m in re.finditer(r"^([A-Za-z0-9_.\-]+)==(\S+)", lock, re.MULTILINE)}
    for gone in ("python-jose", "ecdsa", "rsa"):
        assert gone not in pins, gone
    req = (BACKEND / "requirements.txt").read_text(encoding="utf-8").lower()
    assert "python-jose" not in req
