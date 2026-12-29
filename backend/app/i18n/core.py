"""Meldungstyp ``Msg``, Sprache der Anfrage und Katalog. Anleitung: Docstring von ``app.i18n``."""
from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Annotated, Any, Iterable, Iterator, Mapping, Optional, TypeVar

from pydantic import PlainSerializer, WrapValidator

logger = logging.getLogger(__name__)

HEADER = "X-UI-Language"
LANGUAGES: tuple[str, ...] = ("de", "en", "sr", "hr", "bs", "hu")
SOURCE_LANGUAGE = "de"
FALLBACK_LANGUAGE = "en"
CATALOG_DIR = Path(__file__).resolve().parent / "catalog"
PYDANTIC_CATALOG = "pydantic.json"

# Sprache der laufenden Anfrage; None = keine verlangt -> Antwort unveraendert (deutscher Quelltext).
_language: ContextVar[Optional[str]] = ContextVar("pdnsmgr_ui_language", default=None)


# =====================================================================================================================
# Sprache der Anfrage
# =====================================================================================================================
def parse_language(value: Optional[str]) -> Optional[str]:
    """Header-Wert -> unterstuetzter Sprachcode; Regionen werden ignoriert (``en-US`` -> ``en``), sonst None."""
    code = (value or "").strip().lower().replace("_", "-").split("-", 1)[0]
    return code if code in LANGUAGES else None


def current_language() -> Optional[str]:
    return _language.get()


@contextmanager
def use_language(language: Optional[str]) -> Iterator[None]:
    """Sprache fuer einen Block setzen (Middleware, Tests)."""
    token = _language.set(language)
    try:
        yield
    finally:
        _language.reset(token)


def untranslated():
    """``with untranslated():`` – Serialisierung fuer Audit/Datenbank/Webhook bleibt beim deutschen Quelltext."""
    return use_language(None)


# =====================================================================================================================
# Katalog
# =====================================================================================================================
def load_catalog(directory: Path = CATALOG_DIR) -> dict[str, dict[str, Any]]:
    """Alle Meldungskataloge (ohne ``pydantic.json``) zu ``{quelltext: eintrag}`` zusammenfuehren.

    Derselbe Quelltext darf in mehreren Dateien stehen, wenn der Eintrag gleich ist (prueft der Test).
    """
    merged: dict[str, dict[str, Any]] = {}
    for path in sorted(directory.glob("*.json")):
        if path.name == PYDANTIC_CATALOG:
            continue
        for template, entry in json.loads(path.read_text(encoding="utf-8")).items():
            merged.setdefault(template, entry)
    return merged


CATALOG: Mapping[str, dict[str, Any]] = load_catalog()


def _lookup(template: str, language: str) -> Optional[str]:
    """Vorlage in der Sprache, sonst Englisch; None = nur der deutsche Quelltext ist da."""
    entry = CATALOG.get(template, {})
    found = entry.get(language)
    if found is not None:
        return found
    if language == SOURCE_LANGUAGE:
        return template
    english = entry.get(FALLBACK_LANGUAGE)
    if english is None and entry.get("source") == FALLBACK_LANGUAGE:
        return template
    return english


# =====================================================================================================================
# Meldungen
# =====================================================================================================================
def _fill(template: str, params: Mapping[str, Any]) -> str:
    """``str.format``; fehlt ein Parameter (Konstante, deren Rest erst ``.format()`` liefert), bleibt die Vorlage."""
    if not params:
        return template
    try:
        return template.format(**params)
    except (KeyError, IndexError):
        return template


class Msg(str):
    """Deutscher Text, der Vorlage und Parameter kennt. Nicht direkt erzeugen, sondern mit ``M``, ``N``, ``join``."""

    __slots__ = ("template", "params")
    template: str
    params: dict[str, Any]

    def __new__(cls, template: str, params: Optional[Mapping[str, Any]] = None) -> "Msg":
        # Exceptions nur als Text halten: str(exc) liefert die Msg der Ausnahme und kein Traceback haengt an Caches.
        values = {k: str(v) if isinstance(v, BaseException) else v for k, v in (params or {}).items()}
        self = super().__new__(cls, _fill(template, values))
        self.template = template
        self.params = values
        return self

    def render(self, language: Optional[str]) -> str:
        """Text in der Sprache; None oder keine Uebersetzung -> deutscher Quelltext."""
        template = self._template_for(language) if language else None
        if template is None:
            return str.__str__(self)
        params = {k: v.render(language) if isinstance(v, Msg) else v for k, v in self.params.items()}
        try:
            return template.format(**params) if params else template
        except (KeyError, IndexError, ValueError):  # Katalogfehler: lieber Deutsch als ein 500
            logger.error("i18n: Vorlage nicht verwendbar (%s): %r", language, self.template)
            return str.__str__(self)

    def _template_for(self, language: str) -> Optional[str]:
        return _lookup(self.template, language)

    # -- Verhalten wie str, ohne die Vorlage zu verlieren ------------------------------------------------------------
    def __str__(self) -> str:
        return self

    def format(self, *args: Any, **params: Any) -> str:
        if args:
            return str.format(self, *args, **params)
        return type(self)(self.template, {**self.params, **params})

    def __getitem__(self, key: Any) -> str:
        part = str.__getitem__(self, key)
        return self if isinstance(key, slice) and part == str.__str__(self) else part

    def strip(self, *args: Any) -> str:
        part = str.strip(self, *args)
        return self if len(part) == len(self) else part

    def __reduce__(self):
        return type(self), (self.template, self.params)


class _Neutral(Msg):
    """Vorlage ohne eigene Sprache (``error: {detail}``): nur die Parameter werden uebersetzt."""

    __slots__ = ()

    def _template_for(self, language: str) -> Optional[str]:
        return self.template


class _Joined(Msg):
    """``join(", ", [Msg, ...])``: Teile einzeln uebersetzen, Trenner bleibt."""

    __slots__ = ()

    def __new__(cls, separator: str, parts: Iterable[Any]) -> "_Joined":
        items = [p if isinstance(p, str) else str(p) for p in parts]
        self = str.__new__(cls, separator.join(items))
        self.template = separator
        self.params = {"parts": items}
        return self

    def render(self, language: Optional[str]) -> str:
        return self.template.join(p.render(language) if isinstance(p, Msg) else p for p in self.params["parts"])

    def format(self, *args: Any, **params: Any) -> str:
        return str.format(self, *args, **params)

    def __reduce__(self):
        return type(self), (self.template, self.params["parts"])


def M(template: str, /, **params: Any) -> Msg:
    """Uebersetzbare Meldung; ``template`` ist der deutsche Quelltext und der Schluessel im Katalog."""
    return Msg(template, params)


def N(template: str, /, **params: Any) -> Msg:
    """Sprachneutrale Vorlage ohne Katalogeintrag (Praefixe, ``PowerDNS ({server}): {msg}``)."""
    return _Neutral(template, params)


def join(separator: str, parts: Iterable[Any]) -> Msg:
    """Wie ``separator.join(parts)``, die Teile bleiben uebersetzbar."""
    return _Joined(separator, parts)


# =====================================================================================================================
# Ausgabe
# =====================================================================================================================
def _walk(value: Any, language: str) -> Any:
    if isinstance(value, str):
        return value.render(language) if isinstance(value, Msg) else value
    if isinstance(value, dict):
        return {k: _walk(v, language) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_walk(v, language) for v in value]
    return value


def localize(value: Any, language: Optional[str] = None) -> Any:
    """``Msg`` in Dicts/Listen durch Text der Sprache ersetzen (Default: Sprache der Anfrage; keine -> unveraendert)."""
    language = language or _language.get()
    return value if language is None else _walk(value, language)


def _keep_msg(value: Any, handler: Any) -> str:
    return value if isinstance(value, Msg) else handler(value)


def _localize_field(value):  # ohne Rueckgabetyp: sonst ersetzt Pydantic das OpenAPI-Schema des Feldes durch "Any"
    return localize(value)


_T = TypeVar("_T")
# Textfeld in Antwortmodellen: nimmt Msg unveraendert an und uebersetzt beim Schreiben von JSON.
Text = Annotated[str, WrapValidator(_keep_msg), PlainSerializer(_localize_field, return_type=str, when_used="json")]
# Freie Struktur in Antwortmodellen: Tree[dict[str, Any]], Tree[Optional[list[Any]]] ...
Tree = Annotated[_T, PlainSerializer(_localize_field, when_used="json")]
