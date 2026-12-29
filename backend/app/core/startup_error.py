"""Startabbruch mit klarer Log-Meldung: erst der deutsche Block, darunter derselbe Inhalt englisch.

Basis fuer ``SecretsStartupError`` (core/secrets.py) und ``SchemaStartupError`` (core/database.py). Der Code in
Klammern ist in beiden Kopfzeilen gleich und bleibt stabil (INSTALL.md, Website); ``main.py`` loggt ``log_lines()``.
"""
from __future__ import annotations

from typing import ClassVar, Optional, Sequence


class StartupError(RuntimeError):
    """``title``/``lines`` deutsch, ``title_en``/``lines_en`` englisch; nie Schluesselwerte im Text."""

    docs_url: ClassVar[Optional[str]] = None
    docs_url_en: ClassVar[Optional[str]] = None

    def __init__(self, code: str, title: str, lines: Sequence[str], *,
                 title_en: Optional[str] = None, lines_en: Sequence[str] = ()):
        self.code = code
        self.title = title
        self.lines = list(lines)
        self.title_en = title_en
        self.lines_en = list(lines_en)
        reason = f"{title} / {title_en}" if title_en else title
        super().__init__(f"{reason} ({code})")

    def __str__(self) -> str:
        """Kurzfassung plus der ganze Block: uvicorn haengt an den Startabbruch einen langen Traceback, dessen Ende
        dieser Text ist. So steht die Meldung auch in ``docker compose logs --tail=60`` (update.sh)."""
        return "\n".join([str(self.args[0]), *self.log_lines()])

    def log_lines(self) -> list[str]:
        out = [f"==== PDNS Manager: Start abgebrochen – {self.title} ({self.code}) ====", *self.lines]
        if self.docs_url:
            out.append(f"Doku: {self.docs_url}")
        reason = f" – {self.title_en}" if self.title_en else ""
        out += [f"==== PDNS Manager: Start aborted{reason} ({self.code}) ====", *self.lines_en]
        if self.docs_url_en:
            out.append(f"Docs: {self.docs_url_en}")
        return out
