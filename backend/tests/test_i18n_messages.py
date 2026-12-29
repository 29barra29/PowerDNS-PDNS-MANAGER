"""Statische Pruefung der uebersetzbaren Meldungen (3.0.2). Anleitung fuer Entwickler: Docstring von ``app.i18n``.

- Umgestellte Dateien enthalten keine Meldung ohne ``M(...)`` (Suche: ``i18n_scan.py``).
- Jede Vorlage steht im Katalog, in allen Sprachen, mit denselben Platzhaltern; der Katalog hat keine toten Eintraege.

Uebergang (Welle B): ``i18n_rules/pending_*.txt`` nennt die Dateien, die noch **nicht** umgestellt sind. Wer eine Datei
umstellt, loescht ihre Zeile – ab dann gelten alle Regeln. Neue Dateien sind sofort dabei. Ist eine Liste leer, die Datei
loeschen. Dauerhafte Ausnahmen stehen mit Begruendung in ``i18n_rules/allow_*.json`` (``{datei: {text: grund}}``).
"""
from __future__ import annotations

import json
import re
import string
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

import pytest

import i18n_scan
from app.i18n import LANGUAGES, core, http

RULES = Path(__file__).resolve().parent / "i18n_rules"
TARGETS = tuple(lang for lang in LANGUAGES if lang != "de")

# Ganze Dateien ohne Meldungen aus Anfragen (kein ``X-UI-Language``): Startabbruch und CLI sind zweisprachig (DE/EN),
# E-Mails haben eigene Texte je Sprache in ``services/email_templates.py``.
EXEMPT_FILES = {
    "app/cli/secrets.py": "CLI fuer den Betreiber",
    "app/core/config.py": "Startabbruch",
    "app/core/database.py": "Startabbruch",
    "app/core/secrets.py": "Startabbruch und Log",
    "app/services/email_templates.py": "E-Mail-Texte je Sprache",
    "app/services/password_reset_mail.py": "E-Mail-Texte je Sprache",
}
# Woerter, die in N("...") stehen duerfen (Protokollpraefixe und Eigennamen, in jeder Sprache gleich)
NEUTRAL_WORDS = {"error", "skipped", "failed", "HTTP", "PowerDNS", "JWKS", "NSEC3", "LDAP", "OIDC", "TTL", "SOA"}
# Praefixe, die Backend oder Oberflaeche auswerten: muessen in jeder Sprache gleich beginnen
PROTOCOL_PREFIXES = ("error: ", "skipped (", "failed: ")
ENTRY_FIELDS = {*LANGUAGES, "source", "api_only"}


# =====================================================================================================================
# Regeldateien und Suche
# =====================================================================================================================
@lru_cache(maxsize=None)
def _pending() -> dict[str, str]:
    """{datei: liste, in der sie steht}"""
    out: dict[str, str] = {}
    for path in sorted(RULES.glob("pending_*.txt")):
        for line in path.read_text(encoding="utf-8").splitlines():
            name = line.split("#", 1)[0].strip()
            if name:
                assert name not in out, f"{name} steht in {out.get(name)} und {path.name}"
                out[name] = path.name
    return out


@lru_cache(maxsize=None)
def _allowed() -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = defaultdict(dict)
    for path in sorted(RULES.glob("allow_*.json")):
        for name, texts in json.loads(path.read_text(encoding="utf-8")).items():
            out[name].update(texts)
    return out


@lru_cache(maxsize=None)
def _scans() -> dict[str, i18n_scan._Scanner]:
    return {p.relative_to(i18n_scan.BACKEND).as_posix(): i18n_scan.scan_file(p) for p in i18n_scan.app_files()}


def _open_points(name: str) -> list[i18n_scan.Finding]:
    allowed = _allowed().get(name, {})
    return [f for f in _scans()[name].findings if f.text not in allowed]


def _calls() -> list[i18n_scan.MCall]:
    return [c for scan in _scans().values() for c in scan.calls]


def _placeholders(template: str) -> list[tuple[str, str, str]]:
    """(Name, Konvertierung, Format) aller Platzhalter; ValueError bei kaputten Klammern."""
    return [(name, conv or "", spec or "")
            for _, name, spec, conv in string.Formatter().parse(template) if name is not None]


def _show(lines) -> str:
    return "\n  " + "\n  ".join(str(x) for x in lines)


# =====================================================================================================================
# Quelltext
# =====================================================================================================================
def test_migrated_files_have_no_unwrapped_messages():
    bad = [f for name in _scans() if name not in _pending() and name not in EXEMPT_FILES for f in _open_points(name)]
    assert not bad, (
        "Meldungen ohne M(...) – einpacken und im Katalog uebersetzen (Anleitung: Docstring von app/i18n/__init__.py) "
        "oder mit Begruendung in tests/i18n_rules/allow_*.json eintragen:" + _show(bad))


def test_pending_list_only_names_files_with_open_work():
    unknown = [n for n in _pending() if n not in _scans()]
    assert not unknown, f"pending_*.txt nennt Dateien, die es nicht gibt: {unknown}"
    done = [f"{n} ({lst})" for n, lst in _pending().items() if not _open_points(n)]
    assert not done, "Fertig umgestellt – Zeile in tests/i18n_rules/ loeschen:" + _show(done)


def test_rules_have_no_stale_exceptions():
    """Ausnahmen fuer umgestellte Dateien muessen noch zutreffen (bei offenen Dateien aendert sich der Text noch)."""
    stale = []
    for name, texts in _allowed().items():
        if name not in _scans():
            stale.append(f"{name}: Datei fehlt")
            continue
        assert all(reason.strip() for reason in texts.values()), f"{name}: Begruendung fehlt"
        if name not in _pending():
            found = {f.text for f in _scans()[name].findings}
            stale += [f"{name}: {t!r}" for t in texts if t not in found]
    stale += [f"{name}: Datei fehlt (EXEMPT_FILES)" for name in EXEMPT_FILES if name not in _scans()]
    assert not stale, "Ueberfluessige Ausnahmen loeschen:" + _show(stale)


def test_wrapper_calls_are_well_formed():
    problems = []
    for c in _calls():
        where = f"{c.file}:{c.line}"
        if c.template is None:
            problems.append(f"{where}: M()/N() braucht genau ein String-Literal (kein f-String, keine Verkettung)")
            continue
        if c.dynamic_keywords:
            problems.append(f"{where}: **parameter in M()/N() – Parameter einzeln nennen")
        try:
            fields = _placeholders(c.template)
        except ValueError as exc:
            problems.append(f"{where}: {exc}: {c.template!r}")
            continue
        names = {name for name, _, _ in fields}
        if any(not name.isidentifier() for name in names):
            problems.append(f"{where}: Platzhalter muessen einfache Namen sein: {c.template!r}")
        if set(c.keywords) - names:
            problems.append(f"{where}: Parameter ohne Platzhalter {sorted(set(c.keywords) - names)}: {c.template!r}")
        # Bei Konstanten und M("...").format(...) liefert erst format() den Rest.
        if names - set(c.keywords) and not (c.constant or c.formatted or c.dynamic_keywords):
            problems.append(f"{where}: Platzhalter ohne Parameter {sorted(names - set(c.keywords))} "
                            f"(woertliche Klammern als Parameter uebergeben): {c.template!r}")
        if not names and ("{{" in c.template or "}}" in c.template):
            problems.append(f"{where}: doppelte Klammern ohne Parameter erscheinen woertlich: {c.template!r}")
    assert not problems, _show(problems)


def _words_with_language(template: str) -> list[str]:
    """Woerter einer N(...)-Vorlage, die nicht in ``NEUTRAL_WORDS`` stehen (``NSEC3`` ist ein Wort, ``300`` keins)."""
    words = re.findall(r"[^\W_]{2,}", i18n_scan.PLACEHOLDER.sub(" ", template))
    return [w for w in words if not w.isdigit() and w not in NEUTRAL_WORDS]


def test_neutral_templates_contain_no_language():
    bad = [f"{c.file}:{c.line}: {w!r} in {c.template!r}" for c in _calls()
           if c.neutral and c.template is not None for w in _words_with_language(c.template)]
    assert not bad, "N(...) ist nur fuer Vorlagen ohne Sprache – sonst M(...) mit Katalogeintrag:" + _show(bad)


@pytest.mark.parametrize("template, words", [
    ("NSEC3: {error}", []),
    ("HTTP {code}: {text}", []),
    ("{n} / 300", []),
    ("NSEC4: {error}", ["NSEC4"]),
    ("error: Zone {zone}", ["Zone"]),
])
def test_neutral_words_with_digits(template, words):
    assert _words_with_language(template) == words


# =====================================================================================================================
# Katalog
# =====================================================================================================================
def _no_duplicate_keys(pairs):
    keys = [k for k, _ in pairs]
    double = {k for k in keys if keys.count(k) > 1}
    assert not double, f"doppelte Schluessel: {double}"
    return dict(pairs)


@lru_cache(maxsize=None)
def _catalogs() -> dict[str, dict]:
    return {p.name: json.loads(p.read_text(encoding="utf-8"), object_pairs_hook=_no_duplicate_keys)
            for p in sorted(core.CATALOG_DIR.glob("*.json"))}


def _message_entries():
    for name, entries in _catalogs().items():
        if name != core.PYDANTIC_CATALOG:
            for template, entry in entries.items():
                yield name, template, entry


def _required_languages(entry: dict) -> set[str]:
    needed = {"en"} if entry.get("api_only") else set(TARGETS)
    if entry.get("source") == "en":
        needed = (needed - {"en"}) | {"de"}
    return needed


def test_every_message_has_a_catalog_entry():
    missing = [f"{c.file}:{c.line}: {c.template!r}" for c in _calls()
               if c.template is not None and not c.neutral and c.template not in core.CATALOG]
    assert not missing, "Vorlagen ohne Eintrag in app/i18n/catalog/*.json:" + _show(missing)


def test_catalog_entries_are_complete():
    problems = []
    seen: dict[str, tuple[str, dict]] = {}
    for file, template, entry in _message_entries():
        where = f"{file}: {template!r}"
        if template in seen and seen[template][1] != entry:
            problems.append(f"{where}: abweichender Eintrag in {seen[template][0]}")
        seen.setdefault(template, (file, entry))
        unknown = set(entry) - ENTRY_FIELDS
        if unknown or entry.get("source", "en") != "en" or entry.get("api_only", True) is not True:
            problems.append(f"{where}: unbekannte Angaben {sorted(unknown) or entry}")
        missing = [lang for lang in _required_languages(entry) if not str(entry.get(lang) or "").strip()]
        if missing:
            problems.append(f"{where}: fehlt in {sorted(missing)}")
    assert not problems, _show(problems)


def _text_problems(source: str, language: str, text: str) -> list[str]:
    out = []
    try:
        if set(_placeholders(text)) != set(_placeholders(source)):
            out.append("andere Platzhalter als der Quelltext")
    except ValueError as exc:
        out.append(str(exc))
    if text != text.strip() and source == source.strip():
        out.append("Leerzeichen am Rand")
    # extractErrorCode() (frontend/src/api.js) hielte so einen Text fuer einen Maschinen-Code
    if re.fullmatch(r"[a-z][a-z0-9_]*", text):
        out.append("sieht aus wie ein Maschinen-Code")
    for prefix in PROTOCOL_PREFIXES:
        if source.startswith(prefix) and not text.startswith(prefix):
            out.append(f"Praefix {prefix!r} muss bleiben")
    foreign = {"en": "ÄÖÜäöüß", "sr": "ÄÖÜäöüß", "hr": "ÄÖÜäöüß", "bs": "ÄÖÜäöüß", "hu": "Ääß"}.get(language, "")
    if any(ch in foreign and ch not in source for ch in text) or re.search(r"[\u0400-\u04FF]", text):
        out.append("falscher Zeichensatz (Umlaute bzw. Kyrillisch)")
    if language not in ("de", "en") and text == source:
        out.append("nicht uebersetzt")
    return out


def test_translations_fit_their_source():
    problems = []
    for file, template, entry in _message_entries():
        for language in LANGUAGES:
            if language in entry:
                problems += [f"{file}: {language}: {p}: {entry[language]!r}"
                             for p in _text_problems(template, language, entry[language])]
    assert not problems, _show(problems)


def test_catalog_has_no_unused_entries():
    """Benutzt heisst: in einem ``M(...)`` – oder als Klartext in einer Datei, die noch umgestellt wird."""
    used = {c.template for c in _calls() if not c.neutral}
    used |= {f.text for name in _pending() for f in _scans()[name].findings}
    unused = [f"{file}: {template!r}" for file, template, _ in _message_entries() if template not in used]
    assert not unused, "Eintraege ohne Verwendung loeschen:" + _show(unused)


def test_pydantic_catalog():
    from pydantic_core import _pydantic_core

    known = {e["type"]: set((e.get("example_context") or {})) for e in _pydantic_core.list_all_errors()}
    known[http.EMAIL_KEY] = {"reason"}
    problems = []
    for kind, entry in _catalogs()[core.PYDANTIC_CATALOG].items():
        if kind not in known:
            problems.append(f"{kind}: kein Fehlertyp von Pydantic")
            continue
        if set(entry) != set(LANGUAGES):
            problems.append(f"{kind}: Sprachen {sorted(entry)}")
            continue
        for language, text in entry.items():
            if set(_placeholders(text)) != set(_placeholders(entry["de"])):
                problems.append(f"{kind}: {language}: andere Platzhalter als Deutsch: {text!r}")
            if {name for name, _, _ in _placeholders(text)} - known[kind]:
                problems.append(f"{kind}: {language}: Pydantic liefert nur {sorted(known[kind])}: {text!r}")
            problems += [f"{kind}: {language}: {p}: {text!r}" for p in _text_problems(text, language, text)
                         if p != "nicht uebersetzt"]
    assert not problems, _show(problems)


# =====================================================================================================================
# Die Suche selbst (sonst waere ein gruener Test wertlos)
# =====================================================================================================================
def _find(source: str) -> list[str]:
    return [f.text for f in i18n_scan.scan_source(source, i18n_scan.APP / "beispiel.py").findings]


@pytest.mark.parametrize("source, expected", [
    ('def f():\n    raise HTTPException(404, detail="Benutzer nicht gefunden")', ["Benutzer nicht gefunden"]),
    ('def f():\n    raise HTTPException(404, "Verboten")', ["Verboten"]),
    ('def f(z):\n    raise ValueError(f"Zone {z} fehlt")', ["Zone {z} fehlt"]),
    ('def f(e):\n    return {"message": "Gespeichert", "code": "saved"}', ["Gespeichert"]),
    ('def f(e):\n    return {"error": "Fehler: " + str(e)}', ["Fehler: {str(e)}"]),
    ('def f(e):\n    return {"error": "Fehler {}".format(e)}', ["Fehler {}"]),
    ('MSG_X = "Abgelehnt"', ["Abgelehnt"]),
    ('TEXTS = {"a": "Ein Satz mit Worten"}', ["Ein Satz mit Worten"]),
    ('def f(ok):\n    d["hint"] = "Pruefen" if ok else None', ["Pruefen"]),
    ('def f(r):\n    return Result(ok=False, error=r or "Unbekannt")', ["Unbekannt"]),
    ('def f(r):\n    raise HTTPException(400, detail=M("Fehler: {r}", r=r or "ein Text"))', ["ein Text"]),
    ('def f(r):\n    raise HTTPException(400, detail=f"{M(\'Fehler\')}: Grund {r}")', ["{M('Fehler')}: Grund {r}"]),
    ('def f():\n    return JSONResponse({"detail": M("x y")})', ["JSONResponse in f"]),
    ('class A(BaseModel):\n    message: str\n    code: str', ["A.message"]),
    ('class A(BaseModel):\n    details: Optional[dict[str, Any]] = None\n    warnings: list[str]',
     ["A.details", "A.warnings"]),
    ('class A(BaseModel):\n    fanout: dict[str, str]', ["A.fanout"]),
    # der Text steckt in einem Aufruf bzw. Parameter
    ('def f(e):\n    raise HTTPException(400, detail=f"Fehler war {e}".strip())', ["Fehler war {e}"]),
    ('def f(e):\n    raise HTTPException(400, detail=getattr(e, "detail", "Verboten"))', ["Verboten"]),
    ('def f(e):\n    raise HTTPException(400, detail=M("Fehler: {r}", r=e or "Unbekannt"))', ["Unbekannt"]),
    ('def f(e):\n    raise ValueError(MSG_X.format(r=e or "Unbekannt"))', ["Unbekannt"]),
    # M(...) ist da, geht aber durch die Verkettung verloren -> bliebe in jeder Sprache deutsch
    ('def f(r):\n    raise HTTPException(400, detail=f"{M(\'Fehler\')}: {r}")', ["{M('Fehler')}: {r}"]),
    ('def f(e):\n    return f"{e.text or MSG_REJECTED}{_HINTS.get(e.code)}"',
     ["{e.text or MSG_REJECTED}{_HINTS.get(e.code)}"]),
    ('def f(x):\n    raise ValueError(x + M("Fehler") + x)', ["x + M('Fehler') + x"]),
    ('def f(x):\n    return ": " + MSG_X', [": {MSG_X}"]),
    ('def f(x):\n    raise ValueError("; ".join([M("Fehler"), x]))', ["'; '.join([M('Fehler'), x])"]),
    ('def f(x):\n    raise ValueError(M("Fehler").replace("a", x))', ["M('Fehler').replace('a', x)"]),
    # in Ordnung
    ('def f():\n    raise HTTPException(404, detail=M("Benutzer nicht gefunden"))', []),
    ('def f(z):\n    raise ValueError(MSG_X.format(z=z))', []),
    ('def f(e):\n    return {"message": M("Gespeichert"), "code": "zone_not_found", "error": exc.detail}', []),
    ('def f():\n    """Ein Satz im Docstring."""\n    logger.warning("Ein Satz im Log: %s", x)', []),
    ('@router.get("/x", summary="Ein Satz", responses={404: {"description": "Nicht da"}})\ndef f():\n    pass', []),
    ('class A(BaseModel):\n    message: Text\n    details: Tree[Optional[dict]] = None\n    error: Optional[Text]\n'
     '    reason: Literal["a"]\n    errors: int', []),
    ('X = Field(default=None, description="Ein Satz fuer OpenAPI")', []),
    ('def f(x):\n    y = join("; ", [M("Fehler"), x])\n    return N("error: {y}", y=y), M("Fehler").strip()', []),
    ('def f(x):\n    logger.info(f"{MSG_X}: {x}")\n    return {MSG_X: 1}, x + 1, getattr(x, "a", "b")', []),
    ('def f(db):\n    db.execute(text("SELECT a FROM b WHERE c"))\n    return x == "zwei Worte"', []),
])
def test_scanner(source, expected):
    assert _find(source) == expected


def test_scanner_reports_wrapper_calls():
    calls = i18n_scan.scan_source(
        'A = M("Rest {n}")\ndef f(x):\n    M(f"x {x}")\n    M("a {b}", b=x)\n    M("c {d}").format(d=x)\n'
        '    N("error: {e}", **x)\n    x(M("Nested {m}", m=M("unbekannt")))',
        i18n_scan.APP / "beispiel.py").calls
    assert [(c.template, c.keywords, c.constant, c.formatted, c.neutral, c.dynamic_keywords) for c in calls] == [
        ("Rest {n}", (), True, False, False, False),
        (None, (), False, False, False, False),
        ("a {b}", ("b",), False, False, False, False),
        ("c {d}", (), False, True, False, False),
        ("error: {e}", (), False, False, True, True),
        ("Nested {m}", ("m",), False, False, False, False),
        ("unbekannt", (), False, False, False, False),
    ]


@pytest.mark.parametrize("source, language, text, problem", [
    ("Zone '{zone}' fehlt", "en", "Zone is missing", "Platzhalter"),
    ("Zone '{zone}' fehlt", "en", "Zone '{name}' is missing", "Platzhalter"),
    ("Dauer {t:g} s", "en", "Duration {t} s", "Platzhalter"),
    ("Unbekannt", "en", "unknown", "Maschinen-Code"),
    ("error: Zone fehlt", "en", "Error: zone is missing", "Praefix"),
    ("Ungültig", "sr", "Неисправно", "Zeichensatz"),
    ("Ungültig", "hr", "Ungültig", "nicht uebersetzt"),
    ("Pflichtfeld {a", "en", "Required {a", "expected '}'"),
])
def test_translation_rules_catch_mistakes(source, language, text, problem):
    assert any(problem in p for p in _text_problems(source, language, text))
