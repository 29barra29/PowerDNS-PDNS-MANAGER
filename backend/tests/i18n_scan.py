"""AST-Suche nach Meldungstexten, die nicht in ``M(...)`` stehen (3.0.2, benutzt von ``test_i18n_messages.py``).

Von Hand (z. B. waehrend der Umstellung einer Datei), aus ``backend/``:

    python tests/i18n_scan.py app/routers/zones.py      # offene Stellen dieser Datei
    python tests/i18n_scan.py --all                     # Uebersicht ueber alle Dateien

Gemeldet wird jeder Text (Literal, f-String, ``"..." + x``, ``"...".format()``, ``"..." % x``), der

- in einem **Meldungskontext** steht, auch wenn er nur aus einem Wort besteht: Argument einer Exception,
  ``detail=``/``message=``/``error=``/``hint=``/``warning=``/``reason=`` usw. (Schluesselwort oder Dict-Eintrag),
  Konstanten ``MSG_*``, ``*_DETAIL``, ``*_TEXT``, ``*_MESSAGE``, ``*_HINT``, ``*_ERROR``;
- oder **irgendwo sonst** wie ein Satz aussieht (Leerzeichen zwischen Woertern oder Umlaut).

Dazu Felder von Pydantic-Modellen, deren Name auf eine Meldung hindeutet (``message``, ``error``, ``warnings`` ...) und
die als ``str``/``dict``/``Any`` statt ``Text``/``Tree`` deklariert sind (Kontext ``Modellfeld``, Text
``Klasse.feld``): Dort ginge die Uebersetzung beim Serialisieren verloren. Aus demselben Grund wird jeder direkte
Aufruf von ``JSONResponse`` gemeldet (Text ``JSONResponse in <funktion>``) -> ``LocalizedJSONResponse``.

Kontext ``Verkettung``: ``M(...)`` oder eine Meldungskonstante (``MSG_*`` ...) steht in einem f-String, in ``a + b``, in
``"; ".join(...)`` oder vor ``.replace(...)``. Das Ergebnis ist ein normaler deutscher ``str`` und wird nie uebersetzt
-> ``N("{a}: {b}", a=..., b=...)``, ``M("... {a}", a=...)`` bzw. ``app.i18n.join``.

Bekannte Luecken: ein einzelnes Wort als Positionsargument einer eigenen Funktion (``_search(..., "Benutzersuche")``)
und Verkettungen von Variablen (``f"{text}: {detail}"``), denen man die Meldung nicht ansieht.

Nicht gemeldet werden Stellen, die keinen Benutzer erreichen koennen: Docstrings, Logger-Aufrufe, OpenAPI-Angaben
(``Field``/``Query``/Dekoratoren/``APIRouter``), SQL, regulaere Ausdruecke, Vergleiche, Dict-Schluessel, Metrik-HELP,
Typangaben. Maschinen-Codes (``zone_not_found``, ``BULK_UPDATE``) sind keine Texte. Alles andere, was deutsch bleiben
soll (Audit, Protokollwerte, interne Fehler), gehoert mit Begruendung in ``tests/i18n_rules/allow_*.json``.
"""
from __future__ import annotations

import ast
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional

BACKEND = Path(__file__).resolve().parents[1]
APP = BACKEND / "app"

WRAPPER = "M"
NEUTRAL_WRAPPER = "N"  # sprachneutrale Vorlage: nur die Parameter werden uebersetzt
LOG_METHODS = {"debug", "info", "warning", "error", "critical", "exception", "log"}
# Aufrufe, deren Texte nie an Benutzer gehen (OpenAPI, SQL, Metrik-HELP, Dateien, Ausgabeformate)
NEUTRAL_CALLS = {
    "Field", "Query", "Path", "Body", "Header", "Form", "Cookie", "File", "Security", "Depends", "APIRouter", "FastAPI",
    "text", "Counter", "Gauge", "Histogram", "Summary", "Enum", "Column", "mapped_column", "ForeignKey", "Index",
    "TypeError", "AssertionError", "NotImplementedError", "KeyError", "AttributeError", "Formatter", "FormatterClass",
    "getenv", "import_module", "getattr", "hasattr", "setattr", "strftime", "strptime", "namedtuple", "TypeVar",
    "startswith", "endswith", "split", "rsplit", "partition", "rpartition", "strip", "lstrip", "rstrip", "find",
    "index", "replace", "removeprefix", "removesuffix", "count", "maketrans", "encode", "decode", "SettingsConfigDict",
    "ConfigDict", "PlainSerializer",
}
NEUTRAL_BASES = {"re", "prom", "os", "op", "sa"}
# str-Methoden, deren Ergebnis noch derselbe Text ist: f"Fehler {x}".strip()
TEXT_METHODS = {"strip", "lstrip", "rstrip", "replace", "removeprefix", "removesuffix"}
# ... und die davon, nach denen Msg nur noch ein normaler str ist (strip() behaelt die Uebersetzung)
LOSSY_METHODS = TEXT_METHODS - {"strip"}
EXCEPTION_ARGS = re.compile(r"(Error|Exception|Required|Unavailable|Conflict|Failed|Rejected|Refused|Invalid)$")
MESSAGE_KEYS = re.compile(
    r"(^|_)(message|messages|msg|detail|error|errors|hint|hints|warning|warnings|reason|note|notes|text|description|"
    r"label|last_error|title|summary)$")
MESSAGE_CONST = re.compile(r"(^_?MSG_|(_|^)(DETAIL|DETAILS|TEXT|TEXTS|MESSAGE|MESSAGES|MSG|HINT|HINTS|ERROR|WARNING|REASON)S?$)")
SQL = re.compile(r"^\s*(SELECT|INSERT|UPDATE|DELETE|ALTER|CREATE|DROP|SHOW|SET|UTC|LOCK|REPLACE)\b")
CODE = re.compile(r"^([a-z0-9][a-z0-9_.:/-]*|[A-Z0-9][A-Z0-9_.-]*)$")
PLACEHOLDER = re.compile(r"\{[^{}]*\}")
MODEL_FIELD = re.compile(
    r"(^|_)(message|messages|error|errors|detail|details|warning|warnings|hint|hints|reason|reasons|note|notes|"
    r"fanout)$")


@dataclass(frozen=True)
class Finding:
    file: str  # relativ zu backend/, z. B. app/routers/zones.py
    line: int
    text: str  # Vorlage; f-String-Ausdruecke stehen als {ausdruck}
    context: str

    def __str__(self) -> str:
        return f"{self.file}:{self.line}: [{self.context}] {self.text}"


@dataclass(frozen=True)
class MCall:
    """Ein Aufruf ``M("...")`` oder ``N("...")`` mit allem, was die Regeln brauchen."""

    file: str
    line: int
    template: Optional[str]  # None: kein Literal
    keywords: tuple[str, ...]
    constant: bool  # auf Modul-/Klassenebene (Parameter duerfen spaeter ueber .format() kommen)
    formatted: bool  # direkt M("...").format(...)
    dynamic_keywords: bool  # M("...", **params)
    neutral: bool  # N(...) statt M(...)


def is_text_node(n: ast.AST) -> bool:
    if isinstance(n, ast.Constant):
        return isinstance(n.value, str)
    if isinstance(n, ast.JoinedStr):
        return True
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        return is_text_node(n.left) or is_text_node(n.right)
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mod):
        return is_text_node(n.left)
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "format":
        return is_text_node(n.func.value)
    return False


def template_of(n: ast.AST) -> str:
    """Lesbare Vorlage: Konstanten im Wortlaut, Ausdruecke als ``{quelltext}``."""
    if isinstance(n, ast.Constant):
        return n.value if isinstance(n.value, str) else repr(n.value)
    if isinstance(n, ast.JoinedStr):
        out = []
        for v in n.values:
            if isinstance(v, ast.Constant):
                out.append(v.value)
            else:
                conv = "" if v.conversion == -1 else "!" + chr(v.conversion)
                spec = ":" + template_of(v.format_spec) if v.format_spec else ""
                out.append("{" + ast.unparse(v.value) + conv + spec + "}")
        return "".join(out)
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        return "".join(template_of(x) if is_text_node(x) else "{" + ast.unparse(x) + "}" for x in (n.left, n.right))
    if isinstance(n, ast.BinOp):
        return template_of(n.left)
    if isinstance(n, ast.Call):
        return template_of(n.func.value)
    return ast.unparse(n)


def _call_name(call: ast.Call) -> tuple[str, str]:
    """(Basis, Name) eines Aufrufs: ``logger.info`` -> ("logger", "info"), ``M`` -> ("", "M")."""
    f = call.func
    if isinstance(f, ast.Name):
        return "", f.id
    if isinstance(f, ast.Attribute):
        base = f.value
        while isinstance(base, ast.Attribute):
            base = base.value
        return (base.id if isinstance(base, ast.Name) else ""), f.attr
    return "", ""


def _is_wrapper(call: ast.Call) -> bool:
    return _call_name(call) in (("", WRAPPER), ("", NEUTRAL_WRAPPER))


def _has_message(n: ast.AST) -> bool:
    """Enthaelt der Ausdruck ``M(...)``/``N(...)`` oder eine Meldungskonstante?"""
    for node in ast.walk(n):
        if isinstance(node, ast.Call) and _is_wrapper(node):
            return True
        name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ""
        if name.isupper() and MESSAGE_CONST.search(name):
            return True
    return False


def _operands(n: ast.AST) -> list[ast.AST]:
    """``a + b + c`` -> [a, b, c]"""
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        return [*_operands(n.left), *_operands(n.right)]
    return [n]


def _is_logger_call(base: str, name: str) -> bool:
    return name in LOG_METHODS and "log" in base.lower()


def _has_words(template: str) -> bool:
    plain = PLACEHOLDER.sub("", template).strip()
    return bool(re.search(r"[A-Za-zÄÖÜäöüß]{2}", plain)) and (
        bool(re.search(r"[A-Za-zÄÖÜäöüß0-9.,:;)'\"]\s+[A-Za-zÄÖÜäöüß(]", plain)) or bool(re.search(r"[ÄÖÜäöüß]", plain))
        # "Schluessel {id}", "{name}: Fehler": ein Wort und mindestens ein Platzhalter mit Abstand
        or bool(PLACEHOLDER.search(template) and re.search(r"[A-Za-z]{3,}", plain) and re.search(r"\s", template.strip())))


def _is_single_word_text(template: str) -> bool:
    plain = PLACEHOLDER.sub("", template).strip()
    return bool(re.search(r"[A-Za-zÄÖÜäöüß]{2}", plain)) and not CODE.match(plain)


def _loses_message(annotation: ast.AST) -> bool:
    """``str``, ``dict`` oder ``Any`` ohne ``Text``/``Tree`` (auch in ``Optional[...]``, ``list[...]``, ``x | None``)."""
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        annotation = ast.parse(annotation.value, mode="eval").body
    if isinstance(annotation, ast.Subscript):
        base = annotation.value.id if isinstance(annotation.value, ast.Name) else getattr(annotation.value, "attr", "")
        if base in ("Tree", "Literal"):
            return False
        args = annotation.slice.elts if isinstance(annotation.slice, ast.Tuple) else [annotation.slice]
        if base in ("dict", "Dict", "Mapping"):  # der Schluessel ist nie eine Meldung
            args = args[1:]
        return any(_loses_message(a) for a in args)
    if isinstance(annotation, ast.BinOp):
        return _loses_message(annotation.left) or _loses_message(annotation.right)
    return isinstance(annotation, ast.Name) and annotation.id in ("str", "dict", "Dict", "Any", "list", "List")


class _Scanner:
    def __init__(self, path: Path, source: str) -> None:
        self.rel = path.relative_to(BACKEND).as_posix()
        self.tree = ast.parse(source)
        self.findings: list[Finding] = []
        self.calls: list[MCall] = []
        self.function = "<modul>"

    def run(self) -> "_Scanner":
        self._body(self.tree, constant=True)
        return self

    # -- Struktur -------------------------------------------------------------------------------------------------
    def _body(self, node: ast.AST, *, constant: bool) -> None:
        for stmt in node.body:
            self._stmt(stmt, constant=constant)

    def _stmt(self, stmt: ast.AST, *, constant: bool) -> None:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for default in [*stmt.args.defaults, *[d for d in stmt.args.kw_defaults if d is not None]]:
                self._expr(default, None, constant=True)
            outer, self.function = self.function, stmt.name
            for inner in stmt.body:
                self._stmt(inner, constant=False)
            self.function = outer
            return
        if isinstance(stmt, ast.ClassDef):
            if stmt.bases:
                self._model_fields(stmt)
            self._body(stmt, constant=constant)
            return
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
            return  # Docstring
        if isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            if stmt.value is None:
                return
            targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
            self._expr(stmt.value, self._target_context(targets), constant=constant)
            return
        if isinstance(stmt, (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal, ast.Assert)):
            return
        for name, value in ast.iter_fields(stmt):
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, ast.stmt):
                    self._stmt(child, constant=constant)
                elif isinstance(child, ast.excepthandler):
                    for inner in child.body:
                        self._stmt(inner, constant=constant)
                elif isinstance(child, ast.match_case):
                    for inner in child.body:
                        self._stmt(inner, constant=constant)
                elif isinstance(child, ast.withitem):
                    self._expr(child.context_expr, None, constant=constant)
                elif isinstance(child, ast.expr):
                    self._expr(child, None, constant=constant)

    def _model_fields(self, cls: ast.ClassDef) -> None:
        for item in cls.body:
            if not (isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)):
                continue
            if MODEL_FIELD.search(item.target.id) and _loses_message(item.annotation):
                self.findings.append(Finding(self.rel, item.lineno, f"{cls.name}.{item.target.id}", "Modellfeld"))

    @staticmethod
    def _target_context(targets: list[ast.AST]) -> Optional[str]:
        for t in targets:
            name = t.id if isinstance(t, ast.Name) else t.attr if isinstance(t, ast.Attribute) else ""
            if isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Constant) and isinstance(t.slice.value, str):
                name = t.slice.value
            if name and (MESSAGE_CONST.search(name) or MESSAGE_KEYS.search(name)):
                return f"= {name}"
            if name in ("__all__", "__slots__"):
                return "neutral"
        return None

    # -- Ausdruecke -----------------------------------------------------------------------------------------------
    def _expr(self, n: ast.AST, ctx: Optional[str], *, constant: bool) -> None:
        """``ctx``: Name des Meldungskontexts, None (nur Saetze melden) oder "neutral" (nichts melden)."""
        if n is None:
            return
        if is_text_node(n):
            self._text(n, ctx, constant=constant)
            return
        if isinstance(n, ast.Call):
            self._call(n, ctx, constant=constant)
        elif isinstance(n, ast.Dict):
            for key, value in zip(n.keys, n.values):
                self._expr(value, self._key_context(key, ctx), constant=constant)
        elif isinstance(n, ast.Compare):
            return
        elif isinstance(n, ast.Subscript):
            self._expr(n.value, ctx, constant=constant)
        elif isinstance(n, ast.IfExp):
            self._expr(n.test, None, constant=constant)
            self._expr(n.body, ctx, constant=constant)
            self._expr(n.orelse, ctx, constant=constant)
        elif isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add) and ctx != "neutral" and _has_message(n):
            self._chained(n)
            for part in _operands(n):
                self._expr(part, None, constant=constant)
        elif isinstance(n, ast.Lambda):
            self._expr(n.body, ctx, constant=False)
        elif isinstance(n, (ast.List, ast.Tuple, ast.Set, ast.BoolOp, ast.Await, ast.Starred, ast.NamedExpr, ast.BinOp,
                            ast.Attribute, ast.UnaryOp, ast.FormattedValue, ast.Yield, ast.YieldFrom)):
            for child in ast.iter_child_nodes(n):
                if isinstance(child, ast.expr):
                    self._expr(child, ctx, constant=constant)
        elif isinstance(n, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            for part in ([n.key, n.value] if isinstance(n, ast.DictComp) else [n.elt]):
                self._expr(part, ctx, constant=constant)
            for gen in n.generators:
                self._expr(gen.iter, None, constant=constant)

    @staticmethod
    def _key_context(key: Optional[ast.AST], ctx: Optional[str]) -> Optional[str]:
        if ctx == "neutral":
            return ctx
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            if MESSAGE_KEYS.search(key.value):
                return f"[{key.value}]"
            # {"error": ..., "server": name}: andere Schluessel erben den Kontext nicht. Nachschlagetabellen
            # MSG_TEXTS = {"code": "Text"} dagegen schon.
            return ctx if ctx and ctx.startswith("= ") else None
        return ctx

    def _call(self, n: ast.Call, ctx: Optional[str], *, constant: bool) -> None:
        base, name = _call_name(n)
        if name == "JSONResponse":
            self.findings.append(Finding(self.rel, n.lineno, f"JSONResponse in {self.function}", "Antwortklasse"))
        if _is_wrapper(n):
            self._wrapped(n, constant=constant, formatted=False)
            return
        if (_is_logger_call(base, name) or name in NEUTRAL_CALLS or base in NEUTRAL_BASES) and name != "Path":
            # M(...) kann auch hier stehen (z. B. Field(default=M("..."))); nur die Texte sind neutral.
            for child in [*n.args, *[k.value for k in n.keywords]]:
                self._expr(child, "neutral", constant=constant)
            if name == "getattr" and len(n.args) == 3:  # getattr(exc, "detail", "Text, falls es fehlt")
                self._expr(n.args[2], ctx, constant=constant)
            elif isinstance(n.func, ast.Attribute) and name in TEXT_METHODS:
                self._expr(n.func.value, ctx, constant=constant)
                if name in LOSSY_METHODS and ctx != "neutral" and _has_message(n.func.value):
                    self._chained(n)
            return
        if name == "join" and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Constant) \
                and ctx != "neutral" and any(_has_message(a) for a in n.args):
            self._chained(n)
        if isinstance(n.func, ast.Attribute):
            inner = n.func.value
            if n.func.attr == "format" and isinstance(inner, ast.Call) and _is_wrapper(inner):
                self._wrapped(inner, constant=constant, formatted=True)
            else:
                self._expr(inner, ctx if n.func.attr in ("join", "strip") else None, constant=constant)
        arg_ctx = "neutral" if ctx == "neutral" else None
        if arg_ctx is None and EXCEPTION_ARGS.search(name):
            arg_ctx = f"{name}()"
        elif arg_ctx is None and re.search(r"(Response|Result|Issue|Outcome)$", name):
            arg_ctx = None  # nur Schluesselwoerter/Dict-Eintraege mit Meldungsnamen
        for arg in n.args:
            self._expr(arg, arg_ctx, constant=constant)
        for kw in n.keywords:
            kw_ctx = arg_ctx
            if ctx != "neutral" and kw.arg and MESSAGE_KEYS.search(kw.arg):
                kw_ctx = f"{kw.arg}="
            elif ctx != "neutral" and kw.arg:
                kw_ctx = f"Parameter {kw.arg}" if name == "format" else None
            self._expr(kw.value, kw_ctx, constant=constant)

    def _wrapped(self, n: ast.Call, *, constant: bool, formatted: bool) -> None:
        first = n.args[0] if n.args else None
        literal = first.value if isinstance(first, ast.Constant) and isinstance(first.value, str) else None
        self.calls.append(MCall(
            file=self.rel, line=n.lineno, template=literal if len(n.args) == 1 else None,
            keywords=tuple(k.arg for k in n.keywords if k.arg), constant=constant, formatted=formatted,
            dynamic_keywords=any(k.arg is None for k in n.keywords), neutral=_call_name(n)[1] == NEUTRAL_WRAPPER))
        for kw in n.keywords:  # M("{grund}", grund="unbekannter Fehler") -> der Parameter braucht selbst M
            self._expr(kw.value, f"Parameter {kw.arg}", constant=constant)

    def _chained(self, n: ast.AST) -> None:
        self.findings.append(Finding(self.rel, n.lineno, ast.unparse(n), "Verkettung"))

    def _text(self, n: ast.AST, ctx: Optional[str], *, constant: bool) -> None:
        # Verschachteltes in f-Strings/Verkettungen: M(...) mitzaehlen, eigene Literale dort pruefen
        if isinstance(n, ast.JoinedStr):
            for v in n.values:
                if isinstance(v, ast.FormattedValue):
                    self._expr(v.value, "neutral" if ctx == "neutral" else None, constant=constant)
        elif isinstance(n, ast.BinOp):
            for side in (n.left, n.right):
                if not is_text_node(side):
                    self._expr(side, "neutral" if ctx == "neutral" else None, constant=constant)
        elif isinstance(n, ast.Call):
            for child in [*n.args, *[k.value for k in n.keywords]]:
                self._expr(child, "neutral" if ctx == "neutral" else None, constant=constant)
        if ctx == "neutral":
            return
        template = template_of(n)
        if SQL.match(template):
            return
        if _has_words(template) or (ctx is not None and _is_single_word_text(template)):
            self.findings.append(Finding(self.rel, n.lineno, template, ctx or "Text"))
        elif not isinstance(n, ast.Constant) and _has_message(n):
            self.findings.append(Finding(self.rel, n.lineno, template, "Verkettung"))


def scan_source(source: str, path: Path) -> _Scanner:
    return _Scanner(path, source).run()


def scan_file(path: Path) -> _Scanner:
    return scan_source(path.read_text(encoding="utf-8"), path)


def app_files() -> Iterator[Path]:
    """Alle Python-Dateien unter ``app/``."""
    yield from sorted(p for p in APP.rglob("*.py") if "__pycache__" not in p.parts)


def main(argv: list[str]) -> int:
    if argv == ["--all"]:
        for path in app_files():
            found = scan_file(path).findings
            if found:
                print(f"{len(found):4d}  {path.relative_to(BACKEND).as_posix()}")
        return 0
    if not argv:
        print(__doc__)
        return 2
    total = 0
    for name in argv:
        for f in scan_file((BACKEND / name).resolve()).findings:
            print(f)
            total += 1
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
