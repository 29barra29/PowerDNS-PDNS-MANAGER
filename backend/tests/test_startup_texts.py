"""Startabbruch und CLI ``app.cli.secrets``: Texte erst deutsch, darunter englisch; Codes und Maschinenausgabe gleich."""
import json
import logging
import re
import traceback
from pathlib import Path

import pytest

from app.cli import secrets as cli
from app.core import secrets as secret_store
from app.core.database import SchemaStartupError
from app.core.secrets import FileKeyState, KeyConfig, SecretsStartupError
from app.core.startup_error import StartupError

KEY_A = "dGVzdC1rZXktZm9yLXBkbnMtbWFuYWdlci0zMmJ5dGU="
P = Path("/app/data/.secret_key")
ASCII_UMLAUT = re.compile(r"schluess|\bfuer\b|zurueck|geaend|ungueltig|naechst|loes(ch|ung)|verfueg|beschaed|laesst",
                          re.IGNORECASE)
GERMAN = re.compile(r"\b(der|die|das|ist|nicht|Schlüssel|Werte|Besitzer|Lösung)\b")

ABORTS = [
    ("KEY_INVALID", KeyConfig("kaputt", (), P, False), FileKeyState("missing", None, None, True), 0),
    ("KEY_CONFIG", KeyConfig("", (KEY_A,), P, False), FileKeyState("missing", None, None, True), 0),
    ("KEY_FILE_MISSING", KeyConfig("", (), P, True), FileKeyState("missing", None, None, True), 0),
    ("KEY_FILE_INVALID", KeyConfig("", (), P, True), FileKeyState("invalid", None, "Datei ist leer", True,
                                                                  "file is empty"), 0),
    ("KEY_FILE_UNREADABLE", KeyConfig("", (), P, False), FileKeyState("unreadable", None, "Permission denied", True), 3),
    ("KEY_FILE_INVALID", KeyConfig("", (), P, False), FileKeyState("invalid", None, "Datei ist leer", True,
                                                                   "file is empty"), 3),
    ("KEY_MISSING", KeyConfig("", (), P, False), FileKeyState("missing", None, None, True), 3),
]


def _blocks(exc: StartupError) -> tuple[list[str], list[str]]:
    log = exc.log_lines()
    heads = [i for i, line in enumerate(log) if line.startswith("==== PDNS Manager: ")]
    assert len(heads) == 2 and heads[0] == 0
    return log[:heads[1]], log[heads[1]:]


@pytest.mark.parametrize("code,cfg,state,encrypted", ABORTS, ids=[f"{i}-{a[0]}" for i, a in enumerate(ABORTS)])
def test_startup_abort_is_german_then_english(code, cfg, state, encrypted):
    with pytest.raises(SecretsStartupError) as ei:
        secret_store._decide(cfg, state, encrypted)
    de, en = _blocks(ei.value)
    assert de[0].startswith("==== PDNS Manager: Start abgebrochen – ") and de[0].endswith(f"({code}) ====")
    assert en[0].startswith("==== PDNS Manager: startup aborted – ") and en[0].endswith(f"({code}) ====")
    assert not ASCII_UMLAUT.search("\n".join(de[:-1])), de       # letzte Zeile: Doku-Link
    assert not GERMAN.search("\n".join(en)) and "Datei ist leer" not in "\n".join(en), en
    # beide Bloecke sind fuer sich vollstaendig: gleich viele Zeilen, dieselben Befehle
    assert len(de) == len(en)
    assert [x for x in de if x.startswith("  docker")] == [x for x in en if x.startswith("  docker")]
    assert de[-1] == f"Doku: {secret_store.DOCS_URL}" and en[-1] == f"Docs: {secret_store.DOCS_URL_EN}"


def test_startup_error_without_english_text_still_names_the_code():
    exc = SchemaStartupError("SCHEMA_INCOMPLETE", "Datenbankschema unvollständig", ["Spalte x.y fehlt"])
    assert exc.log_lines() == [
        "==== PDNS Manager: Start abgebrochen – Datenbankschema unvollständig (SCHEMA_INCOMPLETE) ====",
        "Spalte x.y fehlt",
        "==== PDNS Manager: startup aborted (SCHEMA_INCOMPLETE) ====",
    ]


def test_traceback_ends_with_the_whole_message():
    """update.sh zeigt nur die letzten 60 Zeilen; der Traceback davor ist deutlich laenger."""
    with pytest.raises(SecretsStartupError) as ei:
        secret_store.parse_key("kaputt", source_name="SECRET_ENCRYPTION_KEY")
    tail = "".join(traceback.format_exception(ei.value)).rstrip().splitlines()[-7:]
    assert tail[0] == "app.core.secrets.SecretsStartupError: Schlüssel ungültig / invalid key (KEY_INVALID)"
    assert tail[1:] == ei.value.log_lines()


def test_key_file_errors_have_english_texts(tmp_path):
    for content, de, en in ((b"", "Datei ist leer", "file is empty"),
                            (b"kaputt", "kein gültiger Fernet-Schlüssel", "not a valid Fernet key"),
                            (b"\xff\xfe", "kein gültiger Schlüssel (Binärdaten)", "not a valid key (binary data)")):
        f = tmp_path / "key"
        f.write_bytes(content)
        state = secret_store.read_key_file(f)
        assert (state.status, state.error, state.error_en) == ("invalid", de, en)


def test_new_key_is_announced_in_both_languages(tmp_path, caplog):
    with caplog.at_level(logging.WARNING, logger="app.core.secrets"):
        key = secret_store.write_new_key_file(tmp_path / "key")
    de, en = [r.getMessage() for r in caplog.records]
    assert de.startswith("Neuer Schlüssel für gespeicherte Geheimnisse erzeugt: ")
    assert en.startswith("New key for the stored secrets generated: ")
    for msg in (de, en):
        assert secret_store.key_fingerprint(key) in msg and key.decode() not in msg


# --- CLI -----------------------------------------------------------------------------------------------------
@pytest.fixture
def cfg(monkeypatch, tmp_path):
    state = {"cfg": KeyConfig(KEY_A, (), tmp_path / ".secret_key", False)}
    monkeypatch.setattr(KeyConfig, "from_settings", classmethod(lambda cls, s=None: state["cfg"]))
    return state


@pytest.fixture
def values(monkeypatch):
    out: list = []

    async def fake_run_sync(fn, *args, write=False, **kwargs):
        if isinstance(out and out[0], Exception):
            raise out[0]
        return list(out)

    monkeypatch.setattr(cli, "_run_sync", fake_run_sync)
    return out


def _item(field, name, raw="enc:v1:unlesbar", kind="server", owner=None):
    return secret_store.StoredSecret(field=field, kind=kind, row_id=1, raw=raw, name=name, owner=owner)


async def test_cli_plan_is_german_then_english(cfg, values, capsys):
    values += [_item("server_configs.api_key", "ns1"),
               _item("webhooks.url", "chat", kind="webhook", owner="anna"),
               _item("users.totp_secret", "bob", kind="user_totp"),
               _item("system_settings.smtp_password", "smtp_password", kind="setting")]
    assert await cli.main(["reset-unreadable"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert not ASCII_UMLAUT.search(out), out
    lines = out.splitlines()
    de, en = lines.index("Nicht lesbare Werte: 4"), lines.index("Unreadable values: 4")
    dry_de = next(i for i, x in enumerate(lines) if x.startswith("Trockenlauf – nichts geändert."))
    dry_en = next(i for i, x in enumerate(lines) if x.startswith("Dry run – nothing was changed."))
    assert de < en < dry_de < dry_en
    assert en - de == dry_de - 1 - en          # jede Zeile gibt es in beiden Sprachen (davor eine Leerzeile)
    assert not GERMAN.search("\n".join(lines[en:dry_de]))
    for name in ("ns1", "chat", "bob", "smtp_password", "anna"):
        assert out.count(name) == 2 * out.split("Unreadable values")[0].count(name)

    assert await cli.main(["decrypt-all"]) == cli.EXIT_UNREADABLE
    captured = capsys.readouterr()
    assert "FEHLER: 4 Werte sind nicht lesbar." in captured.err
    assert "ERROR: 4 values are unreadable." in captured.err
    assert "2FA-Geheimnis: bob" in captured.out and "2FA secret: bob" in captured.out


async def test_cli_errors_and_warnings_in_both_languages(cfg, values, capsys, tmp_path):
    cfg["cfg"] = KeyConfig("kaputt", ("auch-kaputt",), tmp_path, False)     # Verzeichnis statt Datei -> nicht lesbar
    assert await cli.main(["reset-unreadable"]) == cli.EXIT_ERROR
    err = capsys.readouterr().err.splitlines()
    assert [x.split(":")[0] for x in err] == ["WARNUNG"] * 3 + ["WARNING"] * 3 + ["FEHLER", "ERROR"]
    assert "(Eintrag 1)" in err[1] and "(entry 1)" in err[4]
    assert f"Schlüsseldatei {tmp_path} ist nicht lesbar" in err[2] and f"Key file {tmp_path} is not readable" in err[5]
    assert "kaputt" not in "\n".join(err)

    values.append(RuntimeError("geheim"))
    cfg["cfg"] = KeyConfig(KEY_A, (), tmp_path / "k", False)
    assert await cli.main(["status"]) == cli.EXIT_ERROR
    err = capsys.readouterr().err.splitlines()
    assert err == ["FEHLER: Datenbank nicht lesbar (RuntimeError). DATABASE_URL und DB-Container prüfen.",
                   "ERROR: cannot read the database (RuntimeError). Check DATABASE_URL and the DB container."]


async def test_cli_machine_output_unchanged(cfg, values, capsys, tmp_path):
    """update.sh liest key-info als name=wert; generate-key und status --json bleiben ohne Text."""
    assert await cli.main(["key-info"]) == cli.EXIT_OK
    captured = capsys.readouterr()
    assert [x.split("=", 1)[0] for x in captured.out.splitlines()] == [
        "source", "key_file", "key_file_explicit", "key_file_exists", "key_file_status", "fingerprint"]
    assert captured.err == ""
    assert await cli.main(["generate-key"]) == cli.EXIT_OK
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}=\n", capsys.readouterr().out)
    assert await cli.main(["status", "--json"]) == cli.EXIT_OK
    assert "columns" in json.loads(capsys.readouterr().out)
    assert await cli.main(["status"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "Schlüsselquelle / key source:" in out and "encrypted" in out and "verschl." in out


def test_cli_help_has_both_languages(capsys):
    with pytest.raises(SystemExit) as ei:
        cli.build_parser().parse_args(["--help"])
    out = capsys.readouterr().out
    assert ei.value.code == 0 and "Gespeicherte Geheimnisse verwalten" in out and "Manage stored secrets" in out
    assert not ASCII_UMLAUT.search(out)


# --- core/config.py ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("writable", [True, False])
def test_missing_jwt_key_is_reported_in_both_languages(writable, monkeypatch, tmp_path, caplog):
    import importlib.util

    from app.core import config

    target = tmp_path / "data" / ".jwt_secret"
    if not writable:
        (tmp_path / "data").write_text("Datei statt Verzeichnis")
    monkeypatch.setenv("JWT_SECRET_FILE", str(target))
    monkeypatch.setenv("JWT_SECRET_KEY", "")
    # eigenes Modulobjekt: app.core.config bleibt fuer die uebrigen Tests unveraendert
    spec = importlib.util.spec_from_file_location("config_ohne_jwt", config.__file__)
    module = importlib.util.module_from_spec(spec)
    with caplog.at_level(logging.WARNING):
        spec.loader.exec_module(module)
    assert len(module.settings.JWT_SECRET_KEY) == 64
    de, en = [r.getMessage() for r in caplog.records if "JWT_SECRET_KEY" in r.getMessage()]
    assert de.startswith("JWT_SECRET_KEY ist nicht" if writable else "JWT_SECRET_KEY nicht gesetzt")
    assert en.startswith("JWT_SECRET_KEY is not set") and str(target) in de and str(target) in en
    assert not ASCII_UMLAUT.search(de) and module.settings.JWT_SECRET_KEY not in de + en
