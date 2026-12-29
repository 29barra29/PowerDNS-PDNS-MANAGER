"""Lokalisierte Texte fuer ausgehende E-Mails (Passwort-Reset, Test-Mail, SSO-Hinweis, Willkommens-Mail).

Alles was rausgeht laeuft ueber diese Stelle, damit wir nicht spaeter im Router wieder vergessen, welche Mails in
welcher Sprache sind. Neue Sprache: Code in ``SUPPORTED_LANGS`` aufnehmen und in jeder Tabelle unten einen Eintrag
ergaenzen (``tests/test_email_templates.py`` prueft, dass keiner fehlt).

Anrede wie in der Oberflaeche: de "du", hu "te", hr/bs/sr hoeflich ("vi").
"""

import html
import re
from datetime import datetime
from typing import Callable, Mapping, Optional, Sequence, Tuple

# Alle Sprachen der Oberflaeche (frontend/src/locales/*.json, PROFILE_LANGUAGES in routers/auth.py)
SUPPORTED_LANGS = ("de", "en", "hr", "bs", "sr", "hu")
_FALLBACK = "en"


def _supported(code: Optional[str]) -> Optional[str]:
    """Sprachcode ohne Region ("de-AT", "en_US" -> "de", "en"), None wenn leer oder nicht unterstuetzt."""
    norm = re.split(r"[-_]", (code or "").strip().lower(), maxsplit=1)[0]
    return norm if norm in SUPPORTED_LANGS else None


def pick_language(preferred: Optional[str], app_default: Optional[str]) -> str:
    """Sprache einer Mail:

    1. ``user.preferred_language``, wenn gesetzt; nicht unterstuetzt (z. B. Locale aus SSO) -> ``en``
    2. sonst ``DEFAULT_LANGUAGE`` aus der App-Config, wenn unterstuetzt
    3. sonst ``en``
    """
    if (preferred or "").strip():
        return _supported(preferred) or _FALLBACK
    return _supported(app_default) or _FALLBACK


# ----------------------------------------------------------------------------
# Platzhalter
# ----------------------------------------------------------------------------
def _fill(template: str, values: Mapping[str, str]) -> str:
    """Ersetzt ``{name}`` fuer die Namen in ``values``; alles andere bleibt stehen.

    Bewusst nicht ``str.format_map``: das scheitert an CSS (``p { color: red }``) und erlaubt Attributzugriffe. Ein
    Durchlauf, damit Klammern in eingesetzten Werten (Anzeigename) nicht noch einmal ersetzt werden.
    Bis 3.0.1 musste man CSS-Klammern verdoppeln: kommt ``{{`` vor, werden ``{{``/``}}`` weiter zu ``{``/``}``.
    """
    names = "|".join(re.escape(name) for name in values)
    escaped = r"\{\{|\}\}|" if "{{" in template else ""
    return re.sub(
        escaped + r"\{(" + names + r")\}",
        lambda m: str(values[m.group(1)]) if m.group(1) else m.group(0)[0],
        template,
    )


# ----------------------------------------------------------------------------
# Passwort-Reset
# ----------------------------------------------------------------------------
def _hours_two_forms(one: str, many: str) -> Callable[[int], str]:
    return lambda n: f"{n} {one if n == 1 else many}"


def _hours_slavic(one: str, few: str, many: str) -> Callable[[int], str]:
    """Plural fuer hr/bs/sr: 1, 21 -> one; 2-4, 22-24 -> few; sonst many (11-14 immer many)."""
    def text(n: int) -> str:
        if n % 10 == 1 and n % 100 != 11:
            return f"{n} {one}"
        if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
            return f"{n} {few}"
        return f"{n} {many}"
    return text


_HOURS: dict[str, Callable[[int], str]] = {
    "de": _hours_two_forms("Stunde", "Stunden"),
    "en": _hours_two_forms("hour", "hours"),
    "hr": _hours_slavic("sat", "sata", "sati"),
    "bs": _hours_slavic("sat", "sata", "sati"),
    "sr": _hours_slavic("sat", "sata", "sati"),
    "hu": _hours_two_forms("óráig", "óráig"),
}

# title: Betreff und Kopf der Text-Variante; *_self: "Passwort vergessen", *_admin: Link vom Administrator
_PASSWORD_RESET: dict[str, dict[str, str]] = {
    "de": {
        "title": "Passwort zurücksetzen",
        "greeting": "Hallo {name},",
        "intro_self": "du hast das Zurücksetzen deines Passworts angefordert.",
        "intro_admin": "ein Administrator hat für dein Konto das Zurücksetzen des Passworts angefordert.",
        "click": "Klicke auf den folgenden Link, um ein neues Passwort zu setzen (der Link ist {validity} gültig):",
        "once": "der Link ist {validity} gültig und nur einmal verwendbar",
        "ignore_self": "Falls du das nicht warst, kannst du diese E-Mail einfach ignorieren.",
        "ignore_admin": "Wenn du damit nicht gerechnet hast, wende dich an deinen Administrator.",
    },
    "en": {
        "title": "Reset your password",
        "greeting": "Hi {name},",
        "intro_self": "You requested a password reset.",
        "intro_admin": "An administrator requested a password reset for your account.",
        "click": "Click the following link to set a new password (the link is valid for {validity}):",
        "once": "the link is valid for {validity} and can be used once",
        "ignore_self": "If this wasn't you, you can simply ignore this email.",
        "ignore_admin": "If you did not expect this, please contact your administrator.",
    },
    "hr": {
        "title": "Ponovno postavljanje lozinke",
        "greeting": "Pozdrav {name},",
        "intro_self": "zatražili ste ponovno postavljanje lozinke.",
        "intro_admin": "administrator je zatražio ponovno postavljanje lozinke za vaš račun.",
        "click": "Kliknite sljedeću poveznicu kako biste postavili novu lozinku (poveznica vrijedi {validity}):",
        "once": "poveznica vrijedi {validity} i može se upotrijebiti samo jednom",
        "ignore_self": "Ako to niste bili vi, jednostavno zanemarite ovu poruku.",
        "ignore_admin": "Ako to niste očekivali, obratite se svojem administratoru.",
    },
    "bs": {
        "title": "Resetovanje lozinke",
        "greeting": "Zdravo {name},",
        "intro_self": "zatražili ste resetovanje lozinke.",
        "intro_admin": "administrator je zatražio resetovanje lozinke za vaš nalog.",
        "click": "Kliknite na sljedeći link da postavite novu lozinku (link važi {validity}):",
        "once": "link važi {validity} i može se iskoristiti samo jednom",
        "ignore_self": "Ako to niste bili vi, jednostavno zanemarite ovu poruku.",
        "ignore_admin": "Ako to niste očekivali, obratite se svom administratoru.",
    },
    "sr": {
        "title": "Resetovanje lozinke",
        "greeting": "Zdravo {name},",
        "intro_self": "zatražili ste resetovanje lozinke.",
        "intro_admin": "administrator je zatražio resetovanje lozinke za vaš nalog.",
        "click": "Kliknite na sledeći link da biste postavili novu lozinku (link važi {validity}):",
        "once": "link važi {validity} i može da se iskoristi samo jednom",
        "ignore_self": "Ako to niste bili vi, jednostavno zanemarite ovu poruku.",
        "ignore_admin": "Ako to niste očekivali, obratite se svom administratoru.",
    },
    "hu": {
        "title": "Jelszó visszaállítása",
        "greeting": "Szia {name}!",
        "intro_self": "Jelszó-visszaállítást kértél.",
        "intro_admin": "Egy rendszergazda jelszó-visszaállítást kért a fiókodhoz.",
        "click": "Kattints az alábbi linkre, és állíts be új jelszót (a link {validity} érvényes):",
        "once": "a link {validity} érvényes, és csak egyszer használható",
        "ignore_self": "Ha nem te kérted, nyugodtan hagyd figyelmen kívül ezt az e-mailt.",
        "ignore_admin": "Ha nem számítottál erre, fordulj a rendszergazdához.",
    },
}


def password_reset(
    lang: str,
    display_name: str,
    reset_url: str,
    *,
    valid_hours: int = 1,
    admin_initiated: bool = False,
) -> Tuple[str, str, str]:
    """Liefert ``(subject, body_html, body_text)`` fuer die Passwort-Reset-Mail.

    ``valid_hours``: Gueltigkeit des Links (Self-Service 1 h, Admin-Reset-Link 24 h, F3 E9).
    ``admin_initiated``: Ein Administrator hat den Link angefordert (andere Einleitung, Hinweis an den Admin
    statt "einfach ignorieren").
    """
    code = _supported(lang) or _FALLBACK
    t = _PASSWORD_RESET[code]
    who = "admin" if admin_initiated else "self"
    valid_hours = max(1, int(valid_hours or 1))
    validity = _HOURS[code](valid_hours)
    intro, ignore = t[f"intro_{who}"], t[f"ignore_{who}"]
    safe_url = html.escape(reset_url, quote=True)

    subject = f"{t['title']} - PDNS Manager"
    body_html = (
        f"<p>{_fill(t['greeting'], {'name': html.escape(display_name or '')})}</p>"
        f"<p>{intro}</p>"
        f"<p>{_fill(t['click'], {'validity': validity})}</p>"
        f'<p><a href="{safe_url}">{safe_url}</a></p>'
        f"<p>{ignore}</p>"
    )
    if valid_hours == 1 and not admin_initiated:
        body_text = f"{t['title']}: {reset_url}"
    else:
        body_text = (
            f"{_fill(t['greeting'], {'name': display_name or ''})}\n\n"
            f"{intro}\n\n"
            f"{t['title']} ({_fill(t['once'], {'validity': validity})}):\n"
            f"{reset_url}\n\n"
            f"{ignore}"
        )
    return subject, body_html, body_text


# ----------------------------------------------------------------------------
# Test-Mail (Einstellungen -> E-Mail (SMTP))
# ----------------------------------------------------------------------------
# Betreff, Ueberschrift, Absender-Satz, SMTP-Satz
_TEST_EMAIL: dict[str, Tuple[str, str, str, str]] = {
    "de": ("PDNS Manager - Test-E-Mail", "Test erfolgreich!",
           "Diese E-Mail wurde vom PDNS Manager gesendet.", "Dein SMTP-Versand ist korrekt eingerichtet."),
    "en": ("PDNS Manager - Test email", "Test successful!",
           "This email was sent by PDNS Manager.", "Your SMTP settings are correct."),
    "hr": ("PDNS Manager - Testni e-mail", "Test je uspio!",
           "Ovaj je e-mail poslao PDNS Manager.", "Vaše SMTP postavke su ispravne."),
    "bs": ("PDNS Manager - Testni e-mail", "Test je uspio!",
           "Ovaj e-mail je poslao PDNS Manager.", "Vaše SMTP postavke su ispravne."),
    "sr": ("PDNS Manager - Probni e-mail", "Test je uspeo!",
           "Ovaj e-mail je poslao PDNS Manager.", "Vaša SMTP podešavanja su ispravna."),
    "hu": ("PDNS Manager - Teszt e-mail", "Sikeres teszt!",
           "Ezt az e-mailt a PDNS Manager küldte.", "Az SMTP-beállításaid helyesek."),
}


def test_email(lang: str) -> Tuple[str, str, str]:
    """Liefert ``(subject, body_html, body_text)`` fuer die Admin-Test-Mail."""
    subject, title, sender, smtp_ok = _TEST_EMAIL[_supported(lang) or _FALLBACK]
    return (
        subject,
        f"<h2>{title}</h2><p>{sender}</p><p>{smtp_ok}</p>",
        f"{title} {sender} {smtp_ok}",
    )


# ----------------------------------------------------------------------------
# Hinweis an die lokalen Administratoren: SSO-Einstellungen geaendert
# ----------------------------------------------------------------------------
# Menuepfad und Protokoll heissen wie in der Oberflaeche (settings.title, settings.sso.tab, layout.audit).
_SSO_CHANGED: dict[str, dict[str, str]] = {
    "de": {
        "subject": "{app_name}: SSO-Einstellungen geändert",
        "changed": "SSO-Einstellungen geändert von {actor} am {when} UTC.",
        "when": "%d.%m.%Y %H:%M",
        "keys": "Geänderte Einstellungen: {keys}",
        "check": "War das nicht beabsichtigt, prüfe bitte sofort Einstellungen → Anmeldung / SSO und das Protokoll.",
    },
    "en": {
        "subject": "{app_name}: SSO settings changed",
        "changed": "SSO settings changed by {actor} on {when} UTC.",
        "when": "%Y-%m-%d %H:%M",
        "keys": "Changed settings: {keys}",
        "check": "If this was not intended, please check Settings → Sign-in / SSO and the audit log immediately.",
    },
    "hr": {
        "subject": "{app_name}: SSO postavke promijenjene",
        "changed": "Korisnik {actor} promijenio je SSO postavke {when} UTC.",
        "when": "%d.%m.%Y. u %H:%M",
        "keys": "Promijenjene postavke: {keys}",
        "check": "Ako to nije bilo namjerno, odmah provjerite Postavke → Prijava / SSO i zapisnik revizije.",
    },
    "bs": {
        "subject": "{app_name}: SSO postavke promijenjene",
        "changed": "Korisnik {actor} je promijenio SSO postavke {when} UTC.",
        "when": "%d.%m.%Y. u %H:%M",
        "keys": "Promijenjene postavke: {keys}",
        "check": "Ako to nije bilo namjerno, odmah provjerite Postavke → Prijava / SSO i dnevnik revizije.",
    },
    "sr": {
        "subject": "{app_name}: SSO podešavanja promenjena",
        "changed": "Korisnik {actor} je promenio SSO podešavanja {when} UTC.",
        "when": "%d.%m.%Y. u %H:%M",
        "keys": "Promenjena podešavanja: {keys}",
        "check": "Ako to nije bilo namerno, odmah proverite Podešavanja → Prijava / SSO i dnevnik revizije.",
    },
    "hu": {
        "subject": "{app_name}: módosultak az SSO-beállítások",
        "changed": "{actor} módosította az SSO-beállításokat ({when} UTC).",
        "when": "%Y.%m.%d. %H:%M",
        "keys": "Módosított beállítások: {keys}",
        "check": "Ha ez nem volt szándékos, azonnal ellenőrizd a Beállítások → Bejelentkezés / SSO oldalt "
                 "és az eseménynaplót.",
    },
}
_SSO_MAX_KEYS = 40


def sso_settings_changed(
    lang: str, *, app_name: str, actor: str, changed_keys: Sequence[str], when: datetime,
) -> Tuple[str, str, str]:
    """Liefert ``(subject, body_html, body_text)`` fuer die Sicherheits-Mail nach Aenderung der SSO-Einstellungen.

    ``changed_keys``: nur Namen der Einstellungen, nie Werte; ``when`` in UTC.
    """
    t = _SSO_CHANGED[_supported(lang) or _FALLBACK]
    keys = ", ".join(changed_keys[:_SSO_MAX_KEYS]) + (" …" if len(changed_keys) > _SSO_MAX_KEYS else "")
    stamp = when.strftime(t["when"])
    body_text = (
        f"{_fill(t['changed'], {'actor': actor, 'when': stamp})}\n\n"
        f"{_fill(t['keys'], {'keys': keys})}\n\n"
        f"{t['check']}\n"
    )
    strong = f"<strong>{html.escape(actor)}</strong>"
    body_html = (
        f"<p>{_fill(t['changed'], {'actor': strong, 'when': html.escape(stamp)})}</p>"
        f"<p>{_fill(t['keys'], {'keys': html.escape(keys)})}</p>"
        f"<p>{t['check']}</p>"
    )
    return _fill(t["subject"], {"app_name": app_name}), body_html, body_text


# ----------------------------------------------------------------------------
# Welcome-Mail (nach erfolgreicher Registrierung; Admin kann den Text anpassen)
# ----------------------------------------------------------------------------
# Default-Templates pro Sprache - werden geladen, wenn Admin keine eigenen
# Texte gesetzt hat. Platzhalter (in geschweiften Klammern) werden in
# ``render_welcome_email`` ersetzt.
_WELCOME_DEFAULTS = {
    "de": (
        "Willkommen bei {app_name}, {display_name}!",
        (
            "Hallo {display_name},\n\n"
            "dein Konto bei {app_name} wurde erfolgreich erstellt.\n\n"
            "Benutzername: {username}\n"
            "Du kannst dich jetzt anmelden: {login_url}\n\n"
            "Viele Grüße\n"
            "Dein {app_name}-Team"
        ),
    ),
    "en": (
        "Welcome to {app_name}, {display_name}!",
        (
            "Hi {display_name},\n\n"
            "Your account on {app_name} has been created successfully.\n\n"
            "Username: {username}\n"
            "Sign in here: {login_url}\n\n"
            "Cheers,\n"
            "The {app_name} team"
        ),
    ),
    # SR/HR/BS sind sprachlich sehr nah - bewusst eigene Defaults, damit die
    # Anrede jeweils natuerlich klingt.
    "sr": (
        "Dobrodošli u {app_name}, {display_name}!",
        (
            "Zdravo {display_name},\n\n"
            "vaš nalog na {app_name} je uspešno kreiran.\n\n"
            "Korisničko ime: {username}\n"
            "Prijavite se ovde: {login_url}\n\n"
            "Pozdrav,\n"
            "{app_name} tim"
        ),
    ),
    "hr": (
        "Dobrodošli u {app_name}, {display_name}!",
        (
            "Pozdrav {display_name},\n\n"
            "vaš račun na {app_name} uspješno je kreiran.\n\n"
            "Korisničko ime: {username}\n"
            "Prijavite se ovdje: {login_url}\n\n"
            "Lijepi pozdrav,\n"
            "{app_name} tim"
        ),
    ),
    "bs": (
        "Dobrodošli u {app_name}, {display_name}!",
        (
            "Zdravo {display_name},\n\n"
            "vaš nalog na {app_name} je uspješno kreiran.\n\n"
            "Korisničko ime: {username}\n"
            "Prijavite se ovdje: {login_url}\n\n"
            "Pozdrav,\n"
            "{app_name} tim"
        ),
    ),
    # Ohne Artikel vor {app_name}: "a"/"az" haengt vom Namen ab
    "hu": (
        "Üdvözlünk, {display_name}! – {app_name}",
        (
            "Szia {display_name}!\n\n"
            "Sikeresen létrejött a fiókod itt: {app_name}.\n\n"
            "Felhasználónév: {username}\n"
            "Bejelentkezés: {login_url}\n\n"
            "Üdvözlettel,\n"
            "{app_name} csapata"
        ),
    ),
}


def welcome_email_default(lang: str) -> Tuple[str, str]:
    """Liefert ``(subject, body)`` als Default-Template fuer die Welcome-Mail (nicht unterstuetzt -> Englisch)."""
    return _WELCOME_DEFAULTS[_supported(lang) or _FALLBACK]


def render_welcome_email(
    *,
    lang: str,
    subject_template: Optional[str],
    body_template: Optional[str],
    username: str,
    display_name: Optional[str],
    email: Optional[str],
    app_name: str,
    login_url: str,
) -> Tuple[str, str, str]:
    """Rendert Subject + HTML/Text-Body fuer die Welcome-Mail.

    - Wenn der Admin keine Templates gesetzt hat (leere Strings), greifen die
      sprachbasierten Defaults aus ``_WELCOME_DEFAULTS``.
    - Platzhalter ersetzt ``_fill``; unbekannte Platzhalter und CSS-Klammern bleiben stehen.
    """
    subject_t = (subject_template or "").strip()
    body_t = body_template or ""
    if not subject_t or not body_t.strip():
        d_subject, d_body = welcome_email_default(lang)
        if not subject_t:
            subject_t = d_subject
        if not body_t.strip():
            body_t = d_body

    values = {
        "username": username,
        "display_name": display_name or username,
        "email": email or "",
        "app_name": app_name,
        "login_url": login_url,
    }
    subject = _fill(subject_t, values)
    body_text = _fill(body_t, values)

    # Fuer die HTML-Variante alle Platzhalter escapen: username/display_name/email
    # sind vom Nutzer frei waehlbar und duerfen kein eigenes HTML in die Mail bringen.
    body_html_src = _fill(body_t, {k: html.escape(str(v), quote=True) for k, v in values.items()})

    # Plain-Text-Body in einen einfachen HTML-Block wickeln, falls der Admin
    # keinen <html>-Tag selbst geschrieben hat. So sehen Mails in Gmail/Outlook
    # ordentlich aus, ohne dass der Admin HTML lernen muss.
    stripped = body_html_src.lstrip()
    if stripped.startswith("<") and ">" in stripped[:80]:
        body_html = body_html_src
    else:
        # Zeilenumbrueche -> <br>; doppelte -> Absatz-Trenner
        paragraphs = [p.strip() for p in body_html_src.split("\n\n") if p.strip()]
        body_html = "".join(
            "<p>" + p.replace("\n", "<br>") + "</p>" for p in paragraphs
        ) or f"<p>{body_html_src}</p>"

    return subject, body_html, body_text
