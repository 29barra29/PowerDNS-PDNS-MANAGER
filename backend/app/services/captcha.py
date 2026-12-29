"""Captcha-Service: serverseitige Verifikation fuer Turnstile, hCaptcha und reCAPTCHA v2.

Architektur:
- Provider + Keys liegen in der ``system_settings``-Tabelle (gleicher Key-Value-Store wie SMTP).
- Frontend bekommt Provider + ``site_key`` ueber ``/api/app-info`` (public, read-only)
  und rendert das passende Widget. Das ``secret_key`` verlaesst nie das Backend.
- Auth-Endpunkte (login/register/forgot-password) verifizieren das vom Browser
  zurueckgegebene Token gegen die Provider-API, bevor sie die Aktion ausfuehren.

Hinzufuegen weiterer Provider: ``PROVIDERS`` erweitern und ``_VERIFY_URLS`` ergaenzen.

Geheimnis (F5): ``captcha_secret_key`` liegt verschluesselt in der DB (Zugriff nur ueber
``services/system_settings.py``). Ist es nicht entschluesselbar, liefert ``get_captcha_settings``
``secret_unreadable=True`` und ein leeres ``secret_key``. Die Login-Pruefung ist dann bewusst
**fail-open** (sonst waeren alle Nutzer ausgesperrt; das Login-Rate-Limit bleibt aktiv) und meldet
das gedrosselt als ERROR; Admins sehen es im Banner/Status.

Fehlerklassen der Provider-Pruefung (3.0.1, ``check_captcha_token``): Anbieter nicht erreichbar (Verbindungs-
bzw. DNS-Fehler), Zeitueberschreitung, HTTP-Fehlerstatus, ungueltige Antwort, Token abgelehnt. Alle Fehler sind
**fail-closed** – ein nicht erreichbarer Anbieter laesst nie eine Anmeldung durch. Die Auth-Routen antworten bei
Stoerungen auf Serverseite mit 503 und ``detail={"message", "code"}`` (``captcha_unreachable``,
``captcha_timeout``, ``captcha_provider_error``, ``captcha_invalid_response``, ``captcha_error``), bei abgelehnten
oder fehlenden Tokens wie bisher mit 400 und Text. Das Log nennt bei Namensaufloesungs-Fehlern die typische
Ursache (DNS im Container nach einem Host-Neustart, INSTALL.md).
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, Optional, Tuple
from urllib.parse import urlsplit

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.secrets import is_unreadable
from app.i18n import M, N, join
from app.services.system_settings import get_settings, set_settings

logger = logging.getLogger(__name__)

# ----------------------------------------------------------------------------
# Konstanten
# ----------------------------------------------------------------------------
PROVIDER_NONE = "none"
PROVIDER_TURNSTILE = "turnstile"
PROVIDER_HCAPTCHA = "hcaptcha"
PROVIDER_RECAPTCHA = "recaptcha"

PROVIDERS = {PROVIDER_NONE, PROVIDER_TURNSTILE, PROVIDER_HCAPTCHA, PROVIDER_RECAPTCHA}

# Provider-spezifische Verify-Endpunkte (alle akzeptieren application/x-www-form-urlencoded)
_VERIFY_URLS = {
    PROVIDER_TURNSTILE: "https://challenges.cloudflare.com/turnstile/v0/siteverify",
    PROVIDER_HCAPTCHA: "https://api.hcaptcha.com/siteverify",
    PROVIDER_RECAPTCHA: "https://www.google.com/recaptcha/api/siteverify",
}

# Settings-Keys in der DB
KEY_PROVIDER = "captcha_provider"
KEY_SITE_KEY = "captcha_site_key"
KEY_SECRET_KEY = "captcha_secret_key"
ALL_KEYS = (KEY_PROVIDER, KEY_SITE_KEY, KEY_SECRET_KEY)

# Timeout fuer den HTTPS-Call zum Provider (typisch <500ms; 5s sind grosszuegig)
_VERIFY_TIMEOUT = 5.0

# Nur fuer Tests: httpx-Transport (z. B. ``httpx.MockTransport``), siehe ``set_transport_for_tests``
_transport: Optional[httpx.AsyncBaseTransport] = None

# Fehlercodes der Provider-Pruefung. Die ersten fuenf sind Stoerungen auf Serverseite (503 in ``verify_or_raise``).
CODE_UNREACHABLE = "captcha_unreachable"          # Verbindungs-/DNS-Fehler zum Anbieter
CODE_TIMEOUT = "captcha_timeout"                  # Anbieter antwortet nicht rechtzeitig
CODE_PROVIDER_ERROR = "captcha_provider_error"    # HTTP-Fehlerstatus vom Anbieter
CODE_INVALID_RESPONSE = "captcha_invalid_response"  # Antwort ist kein JSON-Objekt
CODE_ERROR = "captcha_error"                      # unerwarteter Fehler beim Pruefen
CODE_REJECTED = "captcha_rejected"                # Anbieter lehnt das Token ab
CODE_EXPIRED = "captcha_expired"                  # Token abgelaufen/ungueltig/doppelt
CODE_MISSING_TOKEN = "captcha_missing_token"
CODE_CONFIG = "captcha_config"                    # unbekannter Provider bzw. Secret fehlt
UNAVAILABLE_CODES = frozenset({CODE_UNREACHABLE, CODE_TIMEOUT, CODE_PROVIDER_ERROR, CODE_INVALID_RESPONSE, CODE_ERROR})

MSG_UNREACHABLE = M(
    "Captcha-Dienst nicht erreichbar: Der Server kann den Captcha-Anbieter nicht erreichen "
    "(Netzwerk/DNS des Servers pruefen)."
)
MSG_TIMEOUT = M(
    "Captcha-Dienst antwortet nicht: Der Captcha-Anbieter hat nicht rechtzeitig geantwortet "
    "(Netzwerk/DNS des Servers pruefen)."
)
MSG_PROVIDER_ERROR = M("Captcha-Dienst gestoert: Der Captcha-Anbieter hat mit HTTP {status} geantwortet.")
MSG_INVALID_RESPONSE = M("Captcha-Dienst gestoert: Der Captcha-Anbieter hat keine gueltige Antwort geliefert.")
MSG_ERROR = M("Captcha konnte nicht geprueft werden (unerwarteter Fehler).")
MSG_EXPIRED = M("Captcha ist abgelaufen oder ungueltig - bitte nochmal probieren")
MSG_REJECTED = M("Captcha-Pruefung fehlgeschlagen")
MSG_MISSING_TOKEN = M("Captcha-Token fehlt")
MSG_MISSING_SECRET = M("Captcha-Secret fehlt in den Einstellungen")

# Zusatz fuer Nutzer (Login, Registrierung, Passwort vergessen) bei Stoerungen auf Serverseite
_HINT_ADMIN = M("Bitte den Administrator informieren.")
_HINT_RETRY = M("Bitte spaeter erneut versuchen oder den Administrator informieren.")
_USER_HINTS = {
    CODE_UNREACHABLE: _HINT_ADMIN,
    CODE_ERROR: _HINT_ADMIN,
    CODE_TIMEOUT: _HINT_RETRY,
    CODE_PROVIDER_ERROR: _HINT_RETRY,
    CODE_INVALID_RESPONSE: _HINT_RETRY,
}

# Drosselung der Stoerungs-Logs (eine Zeile je Fehlercode und Minute statt einer je Anmeldeversuch)
_FAILURE_LOG_INTERVAL = 60.0
_failure_log_state: dict[str, dict[str, float]] = {}

# Drosselung der ERROR-Meldung "Secret nicht lesbar" (sonst eine Zeile je Login-Versuch)
_UNREADABLE_LOG_INTERVAL = 600.0
_unreadable_log_state: dict[str, float] = {}


# ----------------------------------------------------------------------------
# Settings I/O
# ----------------------------------------------------------------------------
async def get_captcha_settings(db: AsyncSession) -> dict:
    """Liest Captcha-Settings. ``secret_key`` wird mit zurueckgegeben - nur
    intern verwenden, NIE im API-Response an Nicht-Admins durchreichen.

    ``secret_unreadable``: das gespeicherte Secret ist nicht entschluesselbar (``secret_key`` ist dann "").
    """
    rows = await get_settings(db, ALL_KEYS)
    provider = (rows.get(KEY_PROVIDER) or PROVIDER_NONE).strip().lower()
    if provider not in PROVIDERS:
        provider = PROVIDER_NONE
    raw_secret = rows.get(KEY_SECRET_KEY)
    return {
        "provider": provider,
        "site_key": (rows.get(KEY_SITE_KEY) or "").strip(),
        "secret_key": (raw_secret or "").strip(),
        "secret_unreadable": is_unreadable(raw_secret),
    }


async def save_captcha_settings(
    db: AsyncSession,
    *,
    provider: str,
    site_key: Optional[str],
    secret_key: Optional[str],
) -> None:
    """Speichert die Captcha-Settings in der DB (nur flush, Commit macht die Request-Dependency).

    ``secret_key=None`` bedeutet *unveraendert lassen* (Pattern wie bei den
    PowerDNS-API-Keys; auch ein nicht entschluesselbares Secret bleibt dann unangetastet).
    ``secret_key=""`` bedeutet *loeschen*. Das Secret wird verschluesselt gespeichert.
    """
    provider = (provider or PROVIDER_NONE).strip().lower()
    if provider not in PROVIDERS:
        raise ValueError(M("Unbekannter Captcha-Provider: {provider!r}", provider=provider))

    pairs = {
        KEY_PROVIDER: provider,
        KEY_SITE_KEY: (site_key or "").strip(),
    }
    if secret_key is not None:
        pairs[KEY_SECRET_KEY] = secret_key.strip()

    await set_settings(db, pairs)


async def is_captcha_required(db: AsyncSession) -> bool:
    """True wenn ein Captcha konfiguriert ist (Provider != none + beide Keys gesetzt)."""
    s = await get_captcha_settings(db)
    return (
        s["provider"] != PROVIDER_NONE
        and bool(s["site_key"])
        and bool(s["secret_key"])
    )


def _log_unreadable_secret() -> None:
    """ERROR-Meldung fuer ein unlesbares Captcha-Secret, hoechstens alle 10 Minuten."""
    now = time.monotonic()
    last = _unreadable_log_state.get("last")
    if last is not None and now - last < _UNREADABLE_LOG_INTERVAL:
        _unreadable_log_state["suppressed"] = _unreadable_log_state.get("suppressed", 0) + 1
        return
    suppressed = int(_unreadable_log_state.pop("suppressed", 0))
    _unreadable_log_state["last"] = now
    logger.error(
        "Captcha-Secret kann nicht entschluesselt werden – Captcha-Pruefung beim Login ist bis zur "
        "Neueingabe (Einstellungen -> Sicherheit) ausgesetzt.%s",
        f" ({suppressed} gleiche Meldungen unterdrueckt)" if suppressed else "",
    )


# ----------------------------------------------------------------------------
# Token-Verifikation
# ----------------------------------------------------------------------------
@dataclass(frozen=True)
class CaptchaCheck:
    """Ergebnis von ``check_captcha_token``.

    ``message`` ist die Kernmeldung (``Msg``), ``code`` einer der ``CODE_*``-Werte, ``detail`` eine technische
    Zusatzinfo fuer Admins und Logs (Host, Resolver- bzw. HTTP-Fehler) – nie Secret oder Token.
    """

    ok: bool
    message: Optional[str] = None
    code: Optional[str] = None
    detail: Optional[str] = None

    @property
    def unavailable(self) -> bool:
        """Stoerung auf Serverseite (Anbieter nicht erreichbar/gestoert) statt abgelehntem Token."""
        return self.code in UNAVAILABLE_CODES

    @property
    def user_message(self) -> Optional[str]:
        """Meldung fuer Login/Registrierung/Passwort vergessen (ohne technische Details)."""
        if self.ok:
            return None
        base = self.message or MSG_REJECTED
        hint = _USER_HINTS.get(self.code or "")
        return join(" ", [base, hint]) if hint else base

    @property
    def admin_message(self) -> Optional[str]:
        """Meldung fuer den Admin-Test unter Einstellungen -> Sicherheit (mit technischem Detail)."""
        if self.ok:
            return None
        base = self.message or MSG_REJECTED
        return M("{meldung} Details: {detail}", meldung=base, detail=self.detail) if self.detail else base


def set_transport_for_tests(transport: Optional[httpx.AsyncBaseTransport]) -> None:
    global _transport
    _transport = transport


def verify_host(provider: Optional[str]) -> Optional[str]:
    """Hostname des Verify-Endpunkts eines Providers (fuer DNS-Selbsttest und Logs), sonst None."""
    url = _VERIFY_URLS.get((provider or "").strip().lower())
    return urlsplit(url).hostname if url else None


def _http_client() -> httpx.AsyncClient:
    kwargs: dict[str, Any] = {"timeout": _VERIFY_TIMEOUT}
    if _transport is not None:
        kwargs["transport"] = _transport
    return httpx.AsyncClient(**kwargs)


def _short(text: object, limit: int = 200) -> str:
    """Einzeiliger, gekuerzter Text fuer Detail und Log."""
    out = " ".join(str(text or "").split())
    return out if len(out) <= limit else out[: limit - 1] + "…"


def _exc_text(exc: BaseException) -> str:
    """Fehlertext einer Exception; bei leerem Text die tiefste Ursache, sonst der Klassenname."""
    cur: Optional[BaseException] = exc
    for _ in range(6):
        if cur is None:
            break
        text = _short(cur)
        if text:
            return text
        cur = cur.__cause__ or cur.__context__
    return type(exc).__name__


def _log_failure(code: str, level: int, msg: str, *args: object) -> None:
    """Stoerungs-Log hoechstens einmal je Fehlercode und Minute (mit Zahl der unterdrueckten Meldungen)."""
    now = time.monotonic()
    state = _failure_log_state.setdefault(code, {})
    last = state.get("last")
    if last is not None and now - last < _FAILURE_LOG_INTERVAL:
        state["suppressed"] = state.get("suppressed", 0) + 1
        return
    suppressed = int(state.pop("suppressed", 0))
    state["last"] = now
    if suppressed:
        msg += " (%d gleiche Meldungen in der letzten Minute unterdrueckt)"
        args = (*args, suppressed)
    logger.log(level, msg, *args)


def _unreachable(provider: str, host: str, exc: BaseException) -> CaptchaCheck:
    """Verbindungsfehler einordnen; bei gescheiterter Namensaufloesung mit konkretem Hinweis loggen."""
    from app.services.dns_selfcheck import DNS_LOG_HINT, is_name_resolution_error

    text = _exc_text(exc)
    if is_name_resolution_error(exc):
        # typisch: Docker startete den Container vor dem Netzwerk des Hosts (Ersatz-Nameserver ohne Antwort)
        _log_failure(CODE_UNREACHABLE, logging.ERROR,
                     "Captcha-Anbieter %s nicht erreichbar (provider=%s): %s – Namensaufloesung gescheitert. %s",
                     host, provider, text, DNS_LOG_HINT)
        return CaptchaCheck(False, MSG_UNREACHABLE, CODE_UNREACHABLE,
                            M("{host}: Namensaufloesung fehlgeschlagen ({fehler})", host=host, fehler=text))
    _log_failure(CODE_UNREACHABLE, logging.ERROR,
                 "Captcha-Anbieter %s nicht erreichbar (provider=%s): %s – Netzwerk, Firewall bzw. Proxy des Servers "
                 "pruefen (Hinweise: INSTALL.md, Troubleshooting \"DNS im Container\").", host, provider, text)
    return CaptchaCheck(False, MSG_UNREACHABLE, CODE_UNREACHABLE, N("{host}: {fehler}", host=host, fehler=text))


async def check_captcha_token(
    provider: str,
    secret_key: str,
    token: Optional[str],
    remote_ip: Optional[str] = None,
) -> CaptchaCheck:
    """Verifiziert ein vom Browser geliefertes Captcha-Token serverseitig und ordnet Fehler ein.

    Fail-closed: jede Stoerung (Verbindung/DNS, Zeitueberschreitung, HTTP-Fehler, ungueltige Antwort, unerwarteter
    Fehler) liefert ``ok=False``. Erfolg nur bei ``"success": true`` in einem JSON-Objekt.
    """
    provider = (provider or PROVIDER_NONE).strip().lower()
    if provider == PROVIDER_NONE:
        return CaptchaCheck(True)
    if provider not in _VERIFY_URLS:
        return CaptchaCheck(False, M("Unbekannter Captcha-Provider: {provider}", provider=provider), CODE_CONFIG)
    if not secret_key:
        return CaptchaCheck(False, MSG_MISSING_SECRET, CODE_CONFIG)
    if not token:
        return CaptchaCheck(False, MSG_MISSING_TOKEN, CODE_MISSING_TOKEN)

    payload = {"secret": secret_key, "response": token}
    if remote_ip:
        payload["remoteip"] = remote_ip

    url = _VERIFY_URLS[provider]
    host = verify_host(provider) or provider
    try:
        async with _http_client() as client:
            response = await client.post(url, data=payload)
    except httpx.TimeoutException as exc:
        # ConnectTimeout umfasst auch eine haengende Namensaufloesung
        _log_failure(CODE_TIMEOUT, logging.WARNING, "Captcha-Verify Timeout (provider=%s, host=%s, %s) – %s",
                     provider, host, type(exc).__name__, "Netzwerk/DNS des Servers pruefen")
        return CaptchaCheck(False, MSG_TIMEOUT, CODE_TIMEOUT,
                            M("{host}: keine Antwort innerhalb von {sekunden:g} s ({typ})", host=host,
                              sekunden=_VERIFY_TIMEOUT, typ=type(exc).__name__))
    except httpx.TransportError as exc:
        return _unreachable(provider, host, exc)
    except Exception as exc:  # noqa: BLE001 - fail-closed, mit Log
        _log_failure(CODE_ERROR, logging.ERROR, "Captcha-Verify Fehler (provider=%s, host=%s): %s: %s",
                     provider, host, type(exc).__name__, _exc_text(exc))
        return CaptchaCheck(False, MSG_ERROR, CODE_ERROR, N("{host}: {typ}", host=host, typ=type(exc).__name__))

    if not response.is_success:  # 3xx/4xx/5xx (Redirects werden nicht verfolgt)
        _log_failure(CODE_PROVIDER_ERROR, logging.WARNING, "Captcha-Anbieter %s antwortet mit HTTP %s (provider=%s)",
                     host, response.status_code, provider)
        return CaptchaCheck(False, MSG_PROVIDER_ERROR.format(status=response.status_code), CODE_PROVIDER_ERROR,
                            N("{host}: HTTP {status}", host=host, status=response.status_code))
    try:
        data = response.json()
    except ValueError:  # json.JSONDecodeError und Decodierfehler
        data = None
    if not isinstance(data, dict):
        ctype = (response.headers.get("content-type") or "-").split(";")[0].strip()
        _log_failure(CODE_INVALID_RESPONSE, logging.WARNING,
                     "Captcha-Anbieter %s liefert keine gueltige JSON-Antwort (provider=%s, HTTP %s, %s)",
                     host, provider, response.status_code, ctype)
        return CaptchaCheck(False, MSG_INVALID_RESPONSE, CODE_INVALID_RESPONSE,
                            M("{host}: HTTP {status}, Antwort ist kein JSON-Objekt ({typ})", host=host,
                              status=response.status_code, typ=_short(ctype, 60)))

    if data.get("success") is True:
        return CaptchaCheck(True)

    # Provider-spezifische Fehler-Codes ausgeben (hilft beim Debugging in den Logs).
    error_codes = data.get("error-codes") or data.get("errorCodes") or []
    if not isinstance(error_codes, list):
        error_codes = [error_codes]
    logger.info("Captcha verify rejected (provider=%s, codes=%s)", provider, error_codes)
    if any(c in ("invalid-input-response", "missing-input-response", "timeout-or-duplicate")
           for c in error_codes):
        return CaptchaCheck(False, MSG_EXPIRED, CODE_EXPIRED)
    codes = ", ".join(_short(c, 60) for c in error_codes[:5])
    return CaptchaCheck(False, MSG_REJECTED, CODE_REJECTED,
                        M("Fehlercodes des Anbieters: {codes}", codes=codes) if codes else None)


async def verify_captcha_token(
    provider: str,
    secret_key: str,
    token: Optional[str],
    remote_ip: Optional[str] = None,
) -> Tuple[bool, Optional[str]]:
    """Verifiziert ein vom Browser geliefertes Captcha-Token serverseitig (Admin-Test unter Einstellungen).

    Liefert ``(success, error_message)``. ``error_message`` ist nur bei Misserfolg gesetzt und enthaelt bei
    Stoerungen das technische Detail (Host, Resolver-/HTTP-Fehler) – fuer Admins gedacht. Die Auth-Routen nutzen
    ``verify_or_raise`` (Meldung ohne Detail).
    """
    check = await check_captcha_token(provider, secret_key, token, remote_ip)
    return check.ok, check.admin_message


async def verify_or_raise(
    db: AsyncSession,
    token: Optional[str],
    remote_ip: Optional[str] = None,
) -> None:
    """Komfort-Wrapper fuer die Auth-Routes: lese aktuelle Settings, verify, raise HTTPException.

    Macht nichts, wenn kein Captcha konfiguriert ist. Sonst (fail-closed):
    - Stoerung auf Serverseite (Anbieter nicht erreichbar, Zeitueberschreitung, HTTP-Fehler, ungueltige Antwort):
      503 mit ``detail={"message": <Text>, "code": <CODE_*>}`` (das Frontend uebersetzt den Code),
    - abgelehntes, abgelaufenes oder fehlendes Token: 400 mit Text (wie bisher).
    """
    from fastapi import HTTPException

    s = await get_captcha_settings(db)
    if s["provider"] == PROVIDER_NONE:
        return  # Captcha nicht konfiguriert, alles erlaubt
    if s["secret_unreadable"]:
        # Bewusst fail-open (F5 §12 Nr. 8): ein unlesbares Secret darf nicht alle Nutzer aussperren.
        _log_unreadable_secret()
        return
    if not s["secret_key"]:
        return  # Captcha nicht konfiguriert, alles erlaubt

    check = await check_captcha_token(
        provider=s["provider"],
        secret_key=s["secret_key"],
        token=token,
        remote_ip=remote_ip,
    )
    if check.ok:
        return
    if check.unavailable:
        raise HTTPException(status_code=503, detail={"message": check.user_message, "code": check.code})
    raise HTTPException(status_code=400, detail=check.user_message or MSG_REJECTED)
