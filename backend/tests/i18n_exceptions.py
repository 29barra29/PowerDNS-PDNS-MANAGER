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

_LUA_REFUSED = '{"error": "Failed", "errors": ["update of lua records is not allowed"]}'
_PARSING = "Parsing record content (try 'pdnsutil check-zone'): kaputt"
_UNREADABLE = f'{{"error": "Ill-formed record contents found for www.example.com.: {_PARSING}"}}'


def _unreadable(reason: str, **extra: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Antwort auf einen unlesbaren Record (deutsch, englisch); auf die Zonenansicht verweist sie nur mit Namen."""
    remedy = (
        ("Du kannst ihn mit allen seinen Werten löschen (in der Zonenansicht oder über die API des Panels: DELETE ohne "
         "content) oder direkt auf dem Server korrigieren.",
         "You can delete it with all its values (in the zone view or through the panel's API: DELETE without content) "
         "or correct it directly on the server.") if "record" in extra else
        ("Du kannst ihn mit allen seinen Werten über die API des Panels löschen (DELETE ohne content) oder direkt auf "
         "dem Server korrigieren.",
         "You can delete it with all its values through the panel's API (DELETE without content) or correct it "
         "directly on the server."))
    texts = (
        f"PowerDNS auf Server 'ns1' kann einen gespeicherten Record nicht auswerten: {reason}. Solange er so in der "
        "Datenbank steht, gibt PowerDNS die ganze Zone nicht aus. Werte dieses Records lassen sich im Panel weder "
        f"ändern noch ergänzen. {remedy[0]}",
        f"PowerDNS on server “ns1” cannot read a stored record: {reason}. As long as the record is in the database "
        "like this, PowerDNS does not return the zone at all. In the panel, values of this record can be neither "
        f"changed nor added. {remedy[1]}")
    german, english = ({"error": "PowerDNS API Error", "server": "ns1", "detail": {
        "message": text, "code": "zone_record_unreadable", "server": "ns1", "reason": "kaputt", **extra}} for text in texts)
    return german, english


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
    # bekannte Ursachen: Status und Objekt wie von den Endpunkten (pdns_http_error)
    Case("pdns_lua_updates_disabled", PowerDNSAPIError(422, _LUA_REFUSED, "ns1"), 409,
         {"error": "PowerDNS API Error", "server": "ns1", "detail": {
             "message": "PowerDNS auf Server 'ns1' lehnt Änderungen an LUA-Records ab. Trage dort in der pdns.conf "
                        "enable-lua-record-updates=yes ein (nur ab PowerDNS 5.1, ältere Versionen starten mit dieser "
                        "Zeile nicht) und starte PowerDNS neu.",
             "code": "lua_updates_disabled", "server": "ns1"}},
         {"error": "PowerDNS API Error", "server": "ns1", "detail": {
             "message": "PowerDNS on server “ns1” refuses changes to LUA records. Add enable-lua-record-updates=yes to "
                        "pdns.conf there (PowerDNS 5.1 or later only; older versions fail to start if this line is "
                        "present) and restart PowerDNS.",
             "code": "lua_updates_disabled", "server": "ns1"}}),
    Case("pdns_record_unreadable", PowerDNSAPIError(422, _UNREADABLE, "ns1"), 422,
         *_unreadable("www.example.com. (kaputt)", record="www.example.com.")),
    # bis PowerDNS 5.0 mit Status 500 und ohne Namen
    Case("pdns_record_unreadable_500", PowerDNSAPIError(500, _PARSING, "ns1"), 422, *_unreadable("kaputt")),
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
