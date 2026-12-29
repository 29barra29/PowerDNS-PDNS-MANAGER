"""Uebersetzte Backend-Meldungen (ab 3.0.2) – Anleitung fuer Entwickler.

Grundsatz
---------
Jede Meldung, die einen Benutzer oder API-Client erreichen kann, wird mit ``M("deutscher Text")`` erzeugt. Das Ergebnis
(``Msg``) **ist** ein ``str`` mit dem fertigen deutschen Text und merkt sich zusaetzlich Vorlage und Parameter. Log,
Audit, Datenbank, Webhooks, Vergleiche und Tests sehen also immer Deutsch. Erst die JSON-Antwort wird uebersetzt – und
nur, wenn der Aufrufer den Header ``X-UI-Language`` (``de en sr hr bs hu``) mitschickt. Ohne diesen Header (oder mit
unbekanntem Wert) ist jede Antwort Byte fuer Byte dieselbe wie vor 3.0.2. ``Accept-Language`` wird bewusst ignoriert:
Browser und HTTP-Bibliotheken senden es von selbst, bestehende API-Clients bekaemen ploetzlich andere Texte.

Fehlt eine Uebersetzung: gewuenschte Sprache -> ``en`` -> deutscher Quelltext.

Texte einpacken
---------------
::

    from app.i18n import M, N, Text, Tree, join

    raise HTTPException(404, detail=M("Benutzer nicht gefunden"))              # Literal
    M("Zone '{zone}' existiert auf Server '{server}' nicht", zone=z, server=s)  # frueher f"Zone '{z}' ..."
    MSG_LIMIT = M("Maximal {n} Tokens pro Benutzer")                           # Konstante ...
    raise ValueError(MSG_LIMIT.format(n=5))                                    # ... Aufrufstelle bleibt unveraendert
    M("Test fehlgeschlagen: {grund}", grund=d.last_error or M("unbekannter Fehler"))  # verschachtelt
    M("Ungültige Adresse: {fehler}", fehler=exc)                               # Exception: es zaehlt str(exc)
    N("error: {detail}", detail=exc.detail)                                    # sprachneutral, nur Parameter uebersetzen
    join("; ", fehlerliste)                                                    # statt "; ".join(fehlerliste)

- ``M`` bekommt immer **ein** String-Literal (mehrzeilig mit Klammern ist in Ordnung), nie einen f-String oder eine
  Verkettung. Platzhalter sind einfache Namen, optional mit ``!r`` oder Format (``{n:g}``); ``{obj.attr}`` ist nicht
  erlaubt -> Wert als Parameter uebergeben. Woertliche Klammern im Text als Parameter: ``M("... {username} ...",
  username="{username}")``.
- ``str(exc)``, ``MSG.format(...)``, ``text[:500]`` und ``text.strip()`` erhalten die Uebersetzbarkeit, wenn nichts
  abgeschnitten wird. Alles andere (``a + b``, laengere f-Strings, ``"; ".join``, ``.replace()``) ergibt einen normalen
  deutschen ``str``: nicht uebersetzt, aber nie falsch. Dafuer gibt es Parameter, ``N`` und ``join``; Verkettungen mit
  ``M(...)`` oder ``MSG_*`` meldet der statische Test.
- ``raise ValueError(M(...))`` in Validatoren funktioniert: Der Handler fuer 422 nimmt die Meldung des Validators.
- Statuscodes, Maschinen-Codes und der deutsche Wortlaut bleiben unveraendert (API-Vertrag). Fuer die Oberflaeche
  schoenerer deutscher Text (``ungültig`` statt ``ungueltig``): Eintrag ``"de"`` im Katalog. Er gilt nur, wenn
  ausdruecklich Deutsch verlangt wird.

Antworten
---------
- Endpunkt ohne ``response_model`` (Dict-Rueckgabe): nichts zu tun, ``localize_router`` setzt die Antwortklasse.
- Endpunkt mit ``response_model``: Pydantic wandelt ``str``-Felder in einfache Strings um, die Uebersetzung ginge
  verloren. Felder mit Meldungen deshalb als ``Text`` deklarieren (``message: Text``, ``Optional[Text]``,
  ``list[Text]``, ``dict[str, Text]``), freie Strukturen als ``Tree[...]`` (``details: Tree[Optional[dict[str, Any]]]``).
  Im OpenAPI-Schema aendert sich nichts.
- ``-> dict`` oder ``response_model=dict[...]`` an einem Endpunkt ist nicht erlaubt (gleiches Problem, aber ohne Feld,
  das man umstellen koennte): Rueckgabetyp weglassen oder ein Modell angeben.
- Direktes ``JSONResponse(...)`` mit Text -> ``LocalizedJSONResponse(...)``.
- Wer eine Antwort selbst serialisiert und **speichert** (``model_dump(mode="json")``, ``jsonable_encoder(modell)`` fuer
  Audit, Webhook, Datenbank), macht das in ``with untranslated():``. ``model_dump()`` ohne ``mode="json"`` und
  ``jsonable_encoder`` auf Dicts sind unkritisch (``Msg`` bleibt erhalten).

Katalog
-------
``catalog/<bereich>.json``: Schluessel = deutscher Quelltext, Wert = Uebersetzungen::

    "Zone '{zone}' nicht gefunden": {"en": "...", "sr": "...", "hr": "...", "bs": "...", "hu": "..."}

- ``"de"``: optional, siehe oben. ``"source": "en"``: Der Quelltext ist (aus Altgruenden) englisch, dann ist ``"de"``
  Pflicht und ``"en"`` ueberfluessig.
- ``"api_only": true``: erscheint in keiner Seite der Oberflaeche, dann genuegt ``"en"``.
- Texte, die mehrere Bereiche benutzen, stehen in ``common.json``. ``pydantic.json`` enthaelt die eingebauten
  Validierungsmeldungen (Schluessel = Fehlertyp).
- Anrede: sr/hr/bs mit „vi“, hu mit „te“; Begriffe wie in ``frontend/src/locales/<sprache>.json``. Zahlen moeglichst so
  einbauen, dass keine Pluralform noetig ist (``Najveći broj zona po tokenu: {n}``).

Bleibt deutsch
--------------
Audit-Eintraege, Log, Datenbank (auch gespeicherte Webhook-Fehler), Webhook-Inhalte, Startabbruch und CLI,
Protokollwerte mit ausgewertetem Praefix (``error: ``, ``skipped (``: Praefix bleibt, nur der Rest wird uebersetzt),
Texte fremder Server (PowerDNS, SMTP, LDAP) als Parameter.

``tests/test_i18n_messages.py`` prueft das alles. Beim Umstellen einer Datei: ihre Zeile in
``tests/i18n_rules/pending_*.txt`` loeschen, ``python tests/i18n_scan.py app/routers/<datei>.py`` zeigt die offenen
Stellen, Ausnahmen kommen mit Begruendung nach ``tests/i18n_rules/allow_*.json``.
"""
from app.i18n.core import (
    HEADER, LANGUAGES, M, Msg, N, Text, Tree, current_language, join, localize, parse_language, untranslated,
    use_language,
)
from app.i18n.http import (
    LocalizedJSONResponse, UILanguageMiddleware, install_exception_handlers, localize_router,
)

__all__ = [
    "HEADER", "LANGUAGES", "LocalizedJSONResponse", "M", "Msg", "N", "Text", "Tree", "UILanguageMiddleware",
    "current_language", "install_exception_handlers", "join", "localize", "localize_router", "parse_language",
    "untranslated", "use_language",
]
