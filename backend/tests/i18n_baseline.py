"""Anfragen an die echte App, deren Antworten ohne ``X-UI-Language`` byte-gleich bleiben muessen (3.0.2).

``tests/fixtures/i18n/no_header_responses.json`` wurde mit dem Stand **vor** der Uebersetzung der Meldungen erzeugt
(Commit c2a91cf, 3.0.1) und wird von ``test_i18n_http.py`` verglichen. Neu erzeugen nur, wenn sich eine Antwort
absichtlich aendert (dann im Commit begruenden), aus ``backend/``:

    python tests/i18n_baseline.py

Nur Anfragen ohne Datenbank und ohne wechselnde Inhalte (Version). Die festen Security-Header (CSP usw.) und die
Ablaufzeit des geloeschten Cookies stehen nicht in der Datei.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "i18n" / "no_header_responses.json"
JSON = {"Content-Type": "application/json"}
FORM = {"Content-Type": "application/x-www-form-urlencoded"}
SECURITY_HEADERS = {
    "content-security-policy", "cross-origin-opener-policy", "cross-origin-resource-policy", "permissions-policy",
    "referrer-policy", "strict-transport-security", "x-content-type-options", "x-frame-options",
}

REQUESTS: dict[str, tuple[str, str, dict, str | None]] = {
    "csrf_403": ("POST", "/api/v1/auth/logout", {"Sec-Fetch-Site": "cross-site"}, None),
    "accept_language_only": ("POST", "/api/v1/auth/logout",
                             {"Sec-Fetch-Site": "cross-site", "Accept-Language": "en-US,en;q=0.9"}, None),
    "not_authenticated": ("GET", "/api/v1/auth/me", {}, None),
    "not_authenticated_admin": ("GET", "/api/v1/settings/smtp", {}, None),
    "unknown_api_path": ("GET", "/api/v1/gibt-es-nicht", {}, None),
    "method_not_allowed": ("PATCH", "/api/v1/setup/status", {}, None),
    "logout_message": ("POST", "/api/v1/auth/logout", {}, None),
    "login_form_missing": ("POST", "/api/v1/auth/login", FORM, ""),
    "setup_json_invalid": ("POST", "/api/v1/setup/register", JSON, "{\"username\": "),
    "setup_missing": ("POST", "/api/v1/setup/register", JSON, "{}"),
    "setup_no_body": ("POST", "/api/v1/setup/register", JSON, None),
    "setup_wrong_types": ("POST", "/api/v1/setup/register", JSON,
                          json.dumps({"username": 5, "email": "kein-at", "password": "kurz", "display_name": []})),
    "setup_patterns": ("POST", "/api/v1/setup/register", JSON,
                       json.dumps({"username": "x y", "email": "a@example.com", "password": "p" * 200})),
    "register_validator": ("POST", "/api/v1/auth/register", JSON,
                           json.dumps({"username": "neu", "email": "ungueltig", "password": "12345678"})),
}


def collect(client, extra_headers: dict | None = None) -> dict:
    out = {}
    for name, (method, path, headers, body) in REQUESTS.items():
        r = client.request(method, path, headers={**headers, **(extra_headers or {})}, content=body)
        found = sorted((k, re.sub(r"expires=[^;]*", "expires=*", v)) for k, v in r.headers.multi_items()
                       if k not in SECURITY_HEADERS)
        out[name] = {"status": r.status_code, "headers": [f"{k}: {v}" for k, v in found], "body": r.text}
    return out


def make_client():
    os.environ.setdefault("JWT_SECRET_KEY", "testsecret")
    os.environ.setdefault("DATABASE_URL", "mysql+aiomysql://x:y@127.0.0.1:3306/z")
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app, raise_server_exceptions=False)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    FIXTURE.write_text(json.dumps(collect(make_client()), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(FIXTURE)
