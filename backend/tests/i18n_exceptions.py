"""Ausnahmen, die ``app/main.py`` selbst beantwortet, mit erwarteter Antwort (fuer ``test_i18n_http.py``)."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any, NamedTuple

from sqlalchemy.exc import DataError

from app.core.secrets import SecretsUnavailableError
from app.i18n import M
from app.services.pdns_client import PowerDNSAPIError


class Case(NamedTuple):
    name: str
    exc: Exception
    status: int
    german: dict[str, Any]
    english: dict[str, Any]


def _surrogate() -> UnicodeEncodeError:
    try:
        "x\ud800".encode("utf-8")
    except UnicodeEncodeError as exc:
        return exc
    raise AssertionError


def _ascii() -> UnicodeEncodeError:
    try:
        "ü".encode("ascii")
    except UnicodeEncodeError as exc:
        return exc
    raise AssertionError


_DB_1366 = "Incorrect string value: '\\x80' for column `pdns`.`users`.`display_name` at row 1"

CASES = [
    Case("pdns_502", PowerDNSAPIError(502, "ConnectError", "ns1"), 502,
         {"error": "PowerDNS API Error", "server": "ns1",
          "detail": "PowerDNS-Server ist derzeit nicht erreichbar. Bitte Server-Konfiguration und Erreichbarkeit prüfen."},
         {"error": "PowerDNS API Error", "server": "ns1",
          "detail": "The PowerDNS server is currently unreachable. Please check the server configuration and the "
                    "connection."}),
    Case("pdns_422_foreign_text", PowerDNSAPIError(422, "RRset invalid", "ns1"), 422,
         {"error": "PowerDNS API Error", "server": "ns1", "detail": "RRset invalid"},
         {"error": "PowerDNS API Error", "server": "ns1", "detail": "RRset invalid"}),
    Case("value_error", ValueError(M("Benutzer nicht gefunden")), 400,
         {"error": "Benutzer nicht gefunden"}, {"error": "User not found"}),
    Case("surrogate", _surrogate(), 400,
         {"detail": "Die Anfrage enthält ein ungültiges Zeichen (einzelnes UTF-16-Surrogat)."},
         {"detail": "The request contains an invalid character (a lone UTF-16 surrogate)."}),
    Case("encoding", _ascii(), 500,
         {"detail": "Interner Fehler: Ein Zeichen konnte nicht kodiert werden (z. B. in einer gespeicherten "
                    "Einstellung). Details im Server-Log."},
         {"detail": "Internal error: a character could not be encoded (e.g. in a stored setting). See the server log "
                    "for details."}),
    Case("db_1366", DataError("UPDATE users SET display_name=%s", ("x",), SimpleNamespace(args=(1366, _DB_1366))), 400,
         {"detail": "Die Anfrage enthält ein ungültiges Zeichen (z. B. ein einzelnes UTF-16-Surrogat), das nicht "
                    "gespeichert werden kann."},
         {"detail": "The request contains an invalid character (e.g. a lone UTF-16 surrogate) that cannot be stored."}),
    Case("secrets", SecretsUnavailableError("kein Schluessel"), 503,
         {"detail": "Verschlüsselung nicht verfügbar – Geheimnis wurde nicht gespeichert. Bitte Server-Log prüfen."},
         {"detail": "Encryption is not available – the secret was not saved. Please check the server log."}),
]
