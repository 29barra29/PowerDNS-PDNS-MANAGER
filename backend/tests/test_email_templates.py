"""Mail-Texte (services/email_templates.py): Sprachwahl, alle sechs Sprachen, Platzhalter und HTML-Escaping."""
import json
import re
from datetime import datetime
from pathlib import Path

import pytest

from app.services import email_templates as et

LANGS = ("de", "en", "hr", "bs", "sr", "hu")
URL = "https://dns.example.com/reset-password?token=abc&x=1"
LOCALES = Path(__file__).resolve().parents[2] / "frontend" / "src" / "locales"
ASCII_UMLAUT = re.compile(r"\b(fuer|gueltig|zurueck\w*|Zurueck\w*|Gruesse|geaendert|pruefe)\b")


def _welcome(body, subject="Hallo", lang="de", **kw):
    values = {"username": "anna", "display_name": "Anna", "email": "anna@example.com",
              "app_name": "PDNS Manager", "login_url": "https://dns.example.com/login", **kw}
    return et.render_welcome_email(lang=lang, subject_template=subject, body_template=body, **values)


def _all_mails(lang):
    yield et.password_reset(lang, "Anna", URL)
    yield et.password_reset(lang, "Anna", URL, valid_hours=24, admin_initiated=True)
    yield et.test_email(lang)
    yield et.sso_settings_changed(lang, app_name="PDNS Manager", actor="root", changed_keys=["oidc_issuer"],
                                  when=datetime(2026, 10, 6, 12, 30))
    yield _welcome("", subject="", lang=lang)


# --- Sprachwahl ----------------------------------------------------------------------------------------------
def test_supported_languages_match_profile_languages():
    from app.routers.auth import PROFILE_LANGUAGES
    assert set(et.SUPPORTED_LANGS) == set(LANGS) == set(PROFILE_LANGUAGES)


@pytest.mark.parametrize("lang", LANGS)
def test_pick_language_accepts_all_six(lang):
    assert et.pick_language(lang, "de") == lang
    assert et.pick_language(f" {lang.upper()} ", "de") == lang
    assert et.pick_language(None, lang) == lang     # keine Profilsprache -> DEFAULT_LANGUAGE


@pytest.mark.parametrize("preferred,default,expected", [
    ("fr", "de", "en"),         # nicht unterstuetzt (z. B. Locale aus SSO) -> en, nicht DEFAULT_LANGUAGE
    ("de-AT", "en", "de"),
    ("en_US", "de", "en"),
    ("", "de", "de"),
    ("  ", "hu", "hu"),
    (None, "fr", "en"),
    (None, None, "en"),
    (None, "", "en"),
])
def test_pick_language_fallbacks(preferred, default, expected):
    assert et.pick_language(preferred, default) == expected


# --- alle Mails in allen Sprachen ----------------------------------------------------------------------------
def test_every_table_has_all_languages():
    for table in (et._HOURS, et._PASSWORD_RESET, et._TEST_EMAIL, et._SSO_CHANGED, et._WELCOME_DEFAULTS):
        assert set(table) == set(LANGS)
    for table in (et._PASSWORD_RESET, et._SSO_CHANGED):
        assert len({frozenset(texts) for texts in table.values()}) == 1


@pytest.mark.parametrize("lang", LANGS)
def test_mails_are_complete_and_in_their_own_language(lang):
    for i, (subject, body_html, body_text) in enumerate(_all_mails(lang)):
        assert subject and body_html and body_text
        for part in (subject, body_html, body_text):
            assert "{" not in part and "}" not in part, part      # kein Platzhalter uebrig
            assert not ASCII_UMLAUT.search(part), part
        for other in LANGS:
            if other != lang:
                # bs/sr/hr duerfen sich im Betreff gleichen, nicht aber im ganzen Text
                assert body_html != list(_all_mails(other))[i][1]


def test_unknown_language_falls_back_to_english():
    assert [m for m in _all_mails("fr")] == [m for m in _all_mails("en")]


@pytest.mark.parametrize("lang,one,few,many", [
    ("de", "1 Stunde", "24 Stunden", "12 Stunden"),
    ("en", "1 hour", "24 hours", "12 hours"),
    ("hr", "1 sat", "24 sata", "12 sati"),
    ("bs", "1 sat", "24 sata", "12 sati"),
    ("sr", "1 sat", "24 sata", "12 sati"),
    ("hu", "1 óráig", "24 óráig", "12 óráig"),
])
def test_validity_uses_the_right_plural(lang, one, few, many):
    for hours, expected in ((1, one), (24, few), (12, many)):
        _, body_html, body_text = et.password_reset(lang, "Anna", URL, valid_hours=hours, admin_initiated=True)
        assert re.search(re.escape(expected) + r"\b", body_html) and expected in body_text


@pytest.mark.parametrize("lang", LANGS)
def test_password_reset_escapes_name_and_url(lang):
    _, body_html, body_text = et.password_reset(lang, "<b>{validity}</b>", URL, valid_hours=24)
    assert "&lt;b&gt;{validity}&lt;/b&gt;" in body_html and "<b>" not in body_html
    assert 'href="https://dns.example.com/reset-password?token=abc&amp;x=1"' in body_html
    assert URL in body_text


# --- SSO-Hinweis ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("lang,stamp", [
    ("de", "06.10.2026 12:30"), ("en", "2026-10-06 12:30"), ("hr", "06.10.2026. u 12:30"),
    ("bs", "06.10.2026. u 12:30"), ("sr", "06.10.2026. u 12:30"), ("hu", "2026.10.06. 12:30"),
])
def test_sso_mail_names_actor_time_and_keys(lang, stamp):
    keys = [f"key_{i}" for i in range(41)]
    subject, body_html, body_text = et.sso_settings_changed(
        lang, app_name="DNS & Co", actor="<i>{when}", changed_keys=keys, when=datetime(2026, 10, 6, 12, 30))
    assert "DNS & Co" in subject
    assert f"{stamp} UTC" in body_text and f"{stamp} UTC" in body_html
    assert "<i>{when}" in body_text and "<strong>&lt;i&gt;{when}</strong>" in body_html and "<i>" not in body_html
    assert "key_39 …" in body_text and "key_40" not in body_text


@pytest.mark.skipif(not LOCALES.is_dir(), reason="Frontend nicht im Testverzeichnis")
@pytest.mark.parametrize("lang", LANGS)
def test_sso_mail_uses_the_labels_of_the_ui(lang):
    ui = json.loads((LOCALES / f"{lang}.json").read_text(encoding="utf-8"))
    check = et._SSO_CHANGED[lang]["check"]
    assert f"{ui['settings']['title']} → {ui['settings']['sso']['tab']}" in check
    assert ui["layout"]["audit"].lower() in check.lower()


# --- Willkommens-Mail: Platzhalter ---------------------------------------------------------------------------
def test_welcome_mail_keeps_css_braces():
    body = ("<html><head><style>p { color: red } @media (max-width:600px){.a{margin:0}}</style></head>"
            "<body><p>{display_name} – {login_url}</p></body></html>")
    _, body_html, body_text = _welcome(body)
    expected = body.replace("{display_name}", "Anna").replace("{login_url}", "https://dns.example.com/login")
    assert body_html == body_text == expected


def test_welcome_mail_still_accepts_doubled_braces():
    """Bis 3.0.1 ging CSS nur mit verdoppelten Klammern; gespeicherte Vorlagen sehen danach unveraendert aus."""
    _, body_html, _ = _welcome("<style>p {{ color: red }}</style><p>{username}</p>")
    assert body_html == "<style>p { color: red }</style><p>anna</p>"


def test_welcome_mail_unknown_placeholders_and_attribute_access_stay():
    subject, _, body_text = _welcome("{username} {unknown} {} {0} {username.__class__} {username!r}", subject="{nix}")
    assert body_text == "anna {unknown} {} {0} {username.__class__} {username!r}" and subject == "{nix}"


def test_welcome_mail_values_are_not_expanded_again_and_escaped():
    _, body_html, body_text = _welcome("Hallo {display_name}\n{email}", display_name="{email}<script>")
    assert body_text == "Hallo {email}<script>\nanna@example.com"
    assert body_html == "<p>Hallo {email}&lt;script&gt;<br>anna@example.com</p>"


def test_welcome_mail_plain_text_becomes_paragraphs():
    subject, body_html, _ = _welcome("", subject="", lang="de")
    assert subject == "Willkommen bei PDNS Manager, Anna!"
    assert body_html.startswith("<p>Hallo Anna,</p><p>dein Konto") and "<p>Viele Grüße<br>Dein PDNS Manager-Team</p>" in body_html


# --- Kopfzeilen beim Versand ---------------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["PDNS Manager", "Büro Müller", "Müller, Hans", "Meier, Hans", "ДНС управа", "Főnök"])
def test_sender_address_stays_readable_for_every_name(monkeypatch, name):
    """Umlaut im Absendernamen: die Adresse wurde mitkodiert, der Absender war ungueltig."""
    import email
    import smtplib
    from email import policy

    from app.services import email_service

    sent = []

    class Smtp:
        def __init__(self, *args, **kwargs):
            pass

        def send_message(self, msg, to_addrs=None):
            sent.append(msg.as_bytes())

        def quit(self):
            pass

    monkeypatch.setattr(smtplib, "SMTP", Smtp)
    email_service.send_email({"enabled": True, "host": "mail.example.com", "port": 25, "encryption": "none",
                              "from_name": name, "from_email": "noreply@example.com"},
                             "anna@example.com", "Betreff", "<p>x</p>", "x")
    (address,) = email.message_from_bytes(sent[0], policy=policy.default)["From"].addresses
    assert (address.display_name, address.addr_spec) == (name, "noreply@example.com")
