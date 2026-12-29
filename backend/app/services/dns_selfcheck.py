"""DNS-Selbsttest des Backends (3.0.1): loest die externen Hostnamen auf, von denen das Panel abhaengt.

Hintergrund: Startet Docker die Container beim Booten, bevor der DHCP-Client des Hosts ``/etc/resolv.conf``
geschrieben hat, bekommt der Container Ersatz-Nameserver, unter denen nichts antwortet – bis zum naechsten
Neustart des Containers. Dann scheitern Captcha-Pruefung (jede Anmeldung), SMTP, Webhooks an Hostnamen und OIDC,
waehrend ``/health`` gesund meldet. Dieser Selbsttest macht das unter Einstellungen -> Monitoring -> Systemstatus
(``GET /settings/monitoring/status``, Feld ``dns``) und optional als Gauge ``pdnsmgr_dns_resolution_ok`` sichtbar.

- Ziele nur aus der gespeicherten Konfiguration, nie aus Nutzereingaben: Verify-Host des Captcha-Anbieters
  (Provider + Site-Key gesetzt), SMTP-Server (SMTP aktiv), Host der OIDC-Issuer-URL (OIDC aktiv), Hosts der
  LDAP-Server-URLs (LDAP aktiv). IP-Adressen und ungueltige Namen werden nicht aufgeloest. Gelesen werden nur nicht
  geheime Schluessel (kein Entschluesseln, keine Secrets im Log). Ohne Ziel: ``status="skipped"``.
- Captcha und OIDC laufen ueber httpx mit ``trust_env`` (Firmen-Proxy): greift fuer den Host ein HTTPS-Proxy aus
  der Umgebung (``HTTPS_PROXY``/``ALL_PROXY``, nicht in ``NO_PROXY``), loest der Proxy den Namen auf – dann wird
  der Host nicht lokal geprueft.
- Aufloesung per ``getaddrinfo`` in Daemon-Threads mit ``HOST_TIMEOUT`` je Host (alle Hosts parallel, damit
  insgesamt begrenzt). Je Host laeuft hoechstens ein Lookup, insgesamt hoechstens ``MAX_INFLIGHT``: ein haengender
  Resolver belegt keine weiteren Threads und haelt das Beenden des Prozesses nicht auf.
- Ergebnis je Host ``CACHE_TTL`` Sekunden im Speicher (prozesslokal, auch Fehler).
- ``/etc/resolv.conf`` des Containers wird nur gelesen, um den Docker-Vermerk ``# Used default nameservers.`` als
  Hinweis anzuzeigen (``resolv_conf_default_ns``); er allein gilt nicht als Fehler.
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import socket
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional
from urllib.parse import urlsplit
from urllib.request import getproxies_environment, proxy_bypass_environment

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timeutil import iso_utc, utcnow
from app.i18n import M

logger = logging.getLogger(__name__)

HOST_TIMEOUT = 3.0
CACHE_TTL = 60.0
MAX_HOSTS = 8
MAX_INFLIGHT = 16
RESOLV_CONF_PATH = "/etc/resolv.conf"
DOCKER_DEFAULT_NS_MARK = "# Used default nameservers."

PURPOSE_CAPTCHA = "captcha"
PURPOSE_SMTP = "smtp"
PURPOSE_OIDC = "oidc"
PURPOSE_LDAP = "ldap"
PURPOSES = (PURPOSE_CAPTCHA, PURPOSE_SMTP, PURPOSE_OIDC, PURPOSE_LDAP)

STATUS_OK = "ok"
STATUS_ERROR = "error"
STATUS_SKIPPED = "skipped"
STATUS_UNKNOWN = "unknown"   # Einstellungen nicht lesbar (z. B. Datenbank weg)

ERR_TEMPORARY = "temporary"   # Resolver nicht erreichbar / voruebergehender Fehler (EAI_AGAIN)
ERR_NOT_FOUND = "not_found"   # Name existiert nicht bzw. ohne Adresse (EAI_NONAME, EAI_NODATA)
ERR_TIMEOUT = "timeout"       # keine Antwort innerhalb von HOST_TIMEOUT
ERR_OTHER = "error"

# Nicht geheime Einstellungen, aus denen die Ziele stammen (Secrets werden bewusst nicht gelesen)
KEY_SMTP_HOST = "smtp_host"
KEY_SMTP_ENABLED = "smtp_enabled"
_SSO_KEYS = ("oidc_enabled", "oidc_issuer", "ldap_enabled", "ldap_server_urls")

# Log-Hinweis (auch fuer services/captcha.py): typische Ursache und Abhilfe
DNS_LOG_HINT = (
    "Namensaufloesung im Backend-Container pruefen (docker exec <Backend-Container> cat /etc/resolv.conf; Abhilfe "
    "meist: Backend-Container neu starten). Siehe INSTALL.md, Troubleshooting \"Captcha/E-Mail/Webhooks scheitern "
    "nach einem Neustart (DNS im Container)\"."
)

_LABEL_RE = re.compile(r"^(?!-)[A-Za-z0-9_-]{1,63}(?<!-)$")
_RESOLUTION_MARKERS = (
    "name resolution", "name or service not known", "nodename nor servname", "no address associated",
    "getaddrinfo failed",
)


@dataclass(frozen=True)
class Target:
    host: str
    purposes: tuple[str, ...]


@dataclass(frozen=True)
class HostResult:
    host: str
    ok: bool
    code: Optional[str] = None
    error: Optional[str] = None
    checked_at: datetime = field(default_factory=utcnow)    # naive UTC (fuer checked_at)
    checked_mono: float = 0.0   # _now() der Pruefung (fuer den Cache)


_cache: dict[str, HostResult] = {}
_inflight: dict[str, Future] = {}


# ---------------------------------------------------------------------------------------------------------------------
# Hilfen
# ---------------------------------------------------------------------------------------------------------------------
def _now() -> float:
    return time.monotonic()


def is_name_resolution_error(exc: BaseException) -> bool:
    """True, wenn ``exc`` (oder eine Ursache darunter) eine gescheiterte Namensaufloesung ist.

    httpx/httpcore verpacken ``socket.gaierror`` in ``ConnectError``; geprueft werden Typ und Text der Kette.
    """
    cur: Optional[BaseException] = exc
    seen = 0
    while cur is not None and seen < 8:
        if isinstance(cur, socket.gaierror):
            return True
        text = str(cur).lower()
        if any(marker in text for marker in _RESOLUTION_MARKERS):
            return True
        cur = cur.__cause__ or cur.__context__
        seen += 1
    return False


def normalize_host(raw: object) -> Optional[str]:
    """Hostname fuer den Selbsttest oder None (leer, IP-Adresse, ungueltig).

    IP-Adressen brauchen keine Namensaufloesung und werden deshalb uebersprungen.
    """
    host = str(raw or "").strip().rstrip(".").lower()
    if not host or len(host) > 253:
        return None
    try:
        ipaddress.ip_address(host.strip("[]"))
        return None
    except ValueError:
        pass
    try:
        ascii_host = host.encode("idna").decode("ascii")
    except UnicodeError:
        return None
    if len(ascii_host) > 253 or not all(_LABEL_RE.match(label) for label in ascii_host.split(".")):
        return None
    return host


def _url_host(url: object) -> Optional[str]:
    try:
        return urlsplit(str(url or "").strip()).hostname
    except ValueError:
        return None


def https_via_proxy(host: str) -> bool:
    """True, wenn httpx (``trust_env``) HTTPS-Anfragen an ``host`` ueber einen Proxy aus der Umgebung schickt."""
    try:
        proxies = getproxies_environment()
        if not (proxies.get("https") or proxies.get("all")):
            return False
        return not proxy_bypass_environment(host, proxies)
    except Exception:  # noqa: BLE001 - kaputte Proxy-Variablen: lokal pruefen
        return False


def targets_from_values(values: dict) -> list[Target]:
    """Ziele aus den Rohwerten der Einstellungen (``get_settings``-Ergebnis); Reihenfolge stabil, Hosts dedupliziert."""
    from app.services import captcha, sso_settings

    found: dict[str, list[str]] = {}

    def add(raw_host: object, purpose: str) -> None:
        host = normalize_host(raw_host)
        if host is None:
            return
        if purpose in (PURPOSE_CAPTCHA, PURPOSE_OIDC) and https_via_proxy(host):
            return
        purposes = found.setdefault(host, [])
        if purpose not in purposes:
            purposes.append(purpose)

    provider = (values.get(captcha.KEY_PROVIDER) or captcha.PROVIDER_NONE).strip().lower()
    if provider != captcha.PROVIDER_NONE and (values.get(captcha.KEY_SITE_KEY) or "").strip():
        add(captcha.verify_host(provider), PURPOSE_CAPTCHA)

    if (values.get(KEY_SMTP_ENABLED) or "false") == "true":   # gleiche Auslegung wie email_service
        add(values.get(KEY_SMTP_HOST), PURPOSE_SMTP)

    cfg = sso_settings.config_from_values({k: values[k] for k in _SSO_KEYS if k in values})
    if cfg.oidc.enabled and cfg.oidc.issuer:
        add(_url_host(cfg.oidc.issuer), PURPOSE_OIDC)
    if cfg.ldap.enabled:
        for url in cfg.ldap.server_urls:
            add(_url_host(url), PURPOSE_LDAP)

    return [Target(host, tuple(purposes)) for host, purposes in list(found.items())[:MAX_HOSTS]]


async def load_targets(db: AsyncSession) -> list[Target]:
    """Liest die noetigen Einstellungen in einer Abfrage (ueber ``services/system_settings``)."""
    from app.services import captcha, system_settings

    keys = (captcha.KEY_PROVIDER, captcha.KEY_SITE_KEY, KEY_SMTP_HOST, KEY_SMTP_ENABLED, *_SSO_KEYS)
    return targets_from_values(await system_settings.get_settings(db, keys))


def _lookup(host: str) -> None:
    """Blockierender Lookup (im Thread). Wirft ``socket.gaierror`` bzw. ``OSError``."""
    socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)


def _classify(exc: BaseException) -> tuple[str, str]:
    if isinstance(exc, socket.gaierror):
        errno = exc.errno
        text = exc.strerror or str(exc)
        if errno == socket.EAI_AGAIN:
            return ERR_TEMPORARY, text
        if errno in (socket.EAI_NONAME, getattr(socket, "EAI_NODATA", None)):
            return ERR_NOT_FOUND, text
        return ERR_OTHER, text
    return ERR_OTHER, f"{type(exc).__name__}: {exc}"[:200]


def _release(host: str, fut: Future) -> None:
    if _inflight.get(host) is fut:
        _inflight.pop(host, None)


def _start_lookup(host: str) -> Future:
    """Lookup in einem Daemon-Thread starten (kein Pool: ein haengender Lookup blockiert weder Pool noch Shutdown)."""
    fut: Future = Future()

    def run() -> None:
        if not fut.set_running_or_notify_cancel():
            return
        try:
            _lookup(host)
        except BaseException as exc:  # noqa: BLE001 - an den Aufrufer weiterreichen
            fut.set_exception(exc)
        else:
            fut.set_result(None)

    _inflight[host] = fut
    fut.add_done_callback(lambda f, h=host: _release(h, f))
    threading.Thread(target=run, name="dns-selfcheck", daemon=True).start()
    return fut


async def _resolve(host: str) -> HostResult:
    fut = _inflight.get(host)
    if fut is None or fut.done():
        if len(_inflight) >= MAX_INFLIGHT:
            return HostResult(host, False, ERR_TIMEOUT, M("zu viele haengende Abfragen"), checked_mono=_now())
        fut = _start_lookup(host)
    try:
        await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(fut)), timeout=HOST_TIMEOUT)
    except asyncio.TimeoutError:
        code, error = ERR_TIMEOUT, M("keine Antwort innerhalb von {seconds:g} s", seconds=HOST_TIMEOUT)
    except Exception as exc:  # noqa: BLE001 - gaierror, OSError, UnicodeError ...
        code, error = _classify(exc)
    else:
        return HostResult(host, True, checked_mono=_now())
    return HostResult(host, False, code, error, checked_mono=_now())


def _cached(host: str, now: float) -> Optional[HostResult]:
    hit = _cache.get(host)
    if hit is not None and now - hit.checked_mono < CACHE_TTL:
        return hit
    return None


def resolv_conf_uses_default_ns(path: Optional[str] = None) -> bool:
    """True, wenn ``/etc/resolv.conf`` den Docker-Vermerk ``# Used default nameservers.`` enthaelt."""
    try:
        with open(path or RESOLV_CONF_PATH, encoding="utf-8", errors="replace") as fh:
            return DOCKER_DEFAULT_NS_MARK in fh.read(8192)
    except OSError:
        return False


# ---------------------------------------------------------------------------------------------------------------------
# Selbsttest
# ---------------------------------------------------------------------------------------------------------------------
async def check_targets(targets: list[Target]) -> dict:
    """Loest die Ziele auf (Cache ``CACHE_TTL``) und liefert das Ergebnis fuer ``MonitoringStatus.dns``."""
    if not targets:
        return {"status": STATUS_SKIPPED, "checked": [], "failed": [], "checked_at": None,
                "resolv_conf_default_ns": False}
    now = _now()
    for host in [h for h, r in _cache.items() if now - r.checked_mono >= CACHE_TTL]:
        _cache.pop(host, None)
    results: dict[str, HostResult] = {}
    todo: list[str] = []
    for t in targets:
        hit = _cached(t.host, now)
        if hit is not None:
            results[t.host] = hit
        else:
            todo.append(t.host)
    if todo:
        fresh = await asyncio.gather(*(_resolve(h) for h in todo))
        purposes = {t.host: t.purposes for t in targets}
        for res in fresh:
            _cache[res.host] = res
            results[res.host] = res
            if not res.ok:
                logger.warning("DNS-Selbsttest: %s (%s) nicht aufloesbar: %s – %s", res.host,
                               ", ".join(purposes.get(res.host, ())), res.error, DNS_LOG_HINT)
    checked = [{"host": t.host, "purposes": list(t.purposes)} for t in targets]
    failed = [
        {"host": t.host, "purposes": list(t.purposes), "code": results[t.host].code or ERR_OTHER,
         "error": results[t.host].error or ""}
        for t in targets if not results[t.host].ok
    ]
    oldest = min(results[t.host].checked_at for t in targets)
    return {
        "status": STATUS_ERROR if failed else STATUS_OK,
        "checked": checked,
        "failed": failed,
        "checked_at": iso_utc(oldest),
        "resolv_conf_default_ns": bool(failed) and resolv_conf_uses_default_ns(),
    }


async def run_selfcheck(db: AsyncSession) -> dict:
    """Ziele aus den Einstellungen lesen und pruefen. Einstellungen nicht lesbar -> ``status="unknown"``."""
    try:
        targets = await load_targets(db)
    except Exception as exc:  # noqa: BLE001 - Status-Endpunkt und Scrape duerfen daran nicht scheitern
        logger.warning("DNS-Selbsttest: Einstellungen nicht lesbar (%s)", type(exc).__name__)
        try:
            await db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return {"status": STATUS_UNKNOWN, "checked": [], "failed": [], "checked_at": None,
                "resolv_conf_default_ns": False}
    return await check_targets(targets)


def purpose_states(result: dict) -> dict[str, bool]:
    """Je Zweck: alle zugehoerigen Hosts aufloesbar (fuer die Gauge). Leer bei ``skipped``/``unknown``."""
    failed_hosts = {f["host"] for f in result.get("failed") or []}
    states: dict[str, bool] = {}
    for entry in result.get("checked") or []:
        for purpose in entry.get("purposes") or []:
            states[purpose] = states.get(purpose, True) and entry["host"] not in failed_hosts
    return states


def reset_for_tests() -> None:
    _cache.clear()
    _inflight.clear()
