"""PowerDNS API Client Service.

This service handles all communication with PowerDNS servers via their HTTP API.
Supports multiple PowerDNS servers (e.g., DE and FR).
"""
import codecs
import json
import logging
import re
import time
from typing import Any, Optional
from urllib.parse import quote, urlencode

import httpx

from fastapi import HTTPException

from app.core import metrics as prom
from app.core.config import settings
from app.core.request_context import caller_is_admin
from app.i18n import M, N
from app.services.pdns_content import (
    adapt_svcb_params,
    encode_content,
    encode_text,
    lossy_name_escape,
    needs_svcb_adaption,
)
from app.services.rrsets import find_value, merge_equal_values

logger = logging.getLogger(__name__)

# Kurze Timeouts nur für Status-/Listen-APIs (Dashboard, Einstellungen), damit die UI bei offline-Servern nicht Minuten wartet.
# Volle Operationen (Zonen anlegen, …) nutzen weiterhin den Default in _request (30s).
STATUS_PROBE_TIMEOUT = 8.0
ZONES_LIST_PROBE_TIMEOUT = 25.0
# Version des Servers (entscheidet ueber den gefilterten Lesezugriff und die Schreibweise von Inhalten)
VERSION_PROBE_TIMEOUT = 5.0
VERSION_CACHE_TTL = 300.0       # Sekunden; ein Verbindungsfehler verwirft den Eintrag sofort (moeglicher Neustart)
VERSION_UNKNOWN_TTL = 30.0      # Version nicht lesbar: bald wieder versuchen
FILTERED_READ_MIN = (5, 0, 0)   # erst ab 5.0 liefert ``?rrset_name=`` auch deaktivierte Werte (P1)
STRICT_CONTENT_MIN = (5, 1, 0)  # ab 5.1 schreibt PowerDNS Inhalte beim Speichern um

Version = tuple[int, int, int]


def _backslashes_before(data: bytes, pos: int) -> int:
    start = pos
    while start and data[start - 1] == 0x5C:
        start -= 1
    return pos - start


def _undecodable_byte(err: UnicodeError) -> tuple[str, int]:
    """Bytes, die kein UTF-8 sind (Latin-1 in alten Datenbanken, halbe Zeichen in 5.1-Fehlertexten).

    Im JSON-Text wird daraus ``\\\\DDD``, im Inhalt also die gueltige Schreibweise ``\\DDD`` desselben Bytes: der Wert
    bleibt beim Zurueckschreiben erhalten. Hinter ``\\x`` (``Invalid character \\x<Byte>``) steht der Hex-Wert, hinter
    einem maskierenden ``\\`` nur ``DDD`` – sonst wuerde aus ``\\<Byte>`` ein Backslash und die Ziffern.
    """
    if not isinstance(err, UnicodeDecodeError):
        raise err
    out = []
    for pos in range(err.start, err.end):
        byte = err.object[pos]
        if err.object[max(0, pos - 2):pos] == b"\\x":
            out.append(f"{byte:02x}")
        else:  # im JSON-Text steht jeder Backslash doppelt
            escaped = _backslashes_before(err.object, pos) // 2 % 2
            out.append(f"{byte:03d}" if escaped else f"\\\\{byte:03d}")
    return "".join(out), err.end


def _undecodable_text_byte(err: UnicodeError) -> tuple[str, int]:
    """Wie :func:`_undecodable_byte`, aber fuer Klartext-Antworten (Zonendatei): ``\\DDD`` ohne JSON-Maskierung."""
    if not isinstance(err, UnicodeDecodeError):
        raise err
    return "".join(
        f"{err.object[pos]:03d}" if _backslashes_before(err.object, pos) % 2 else f"\\{err.object[pos]:03d}"
        for pos in range(err.start, err.end)
    ), err.end


codecs.register_error("pdns_json", _undecodable_byte)
codecs.register_error("pdns_text", _undecodable_text_byte)


def _body_text(response: httpx.Response, *, is_json: bool) -> str:
    """Antworttext, ohne an ungueltigem UTF-8 zu scheitern (F14)."""
    return response.content.decode("utf-8", "pdns_json" if is_json else "pdns_text")


def _is_json_response(response: httpx.Response) -> bool:
    return response.headers.get("content-type", "").startswith("application/json")


class PowerDNSClient:
    """Client for interacting with a single PowerDNS server's API."""

    def __init__(self, name: str, url: str, api_key: str):
        self.name = name
        self.url = url
        self.api_key = api_key
        self.headers = {
            "X-API-Key": api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        self._version_state: Optional[tuple[Optional[Version], float]] = None  # (Version, monotonic)

    async def _request(
        self,
        method: str,
        endpoint: str,
        json_data: dict = None,
        params: dict = None,
        timeout: float = 30.0,
    ) -> dict | list | None:
        """Make an HTTP request to the PowerDNS API.

        Jeder Aufruf wird in ``pdnsmgr_pdns_api_requests_total`` (Server, Methode,
        Status-Klasse) gezaehlt. Transportfehler nach dem Verbindungsaufbau
        (ReadError, RemoteProtocolError, Timeouts, ...) werden zu
        ``PowerDNSAPIError`` mit ``transport_error=True`` – das Ergebnis eines
        schreibenden Aufrufs ist dann unklar (Fan-out prueft per Re-Read nach).
        """
        url = f"{self.url}/api/v1/servers/localhost{endpoint}"
        t0 = time.perf_counter()
        status_label = "error"
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                try:
                    response = await client.request(
                        method=method,
                        url=url,
                        headers=self.headers,
                        json=json_data,
                        params=params,
                    )
                    status_label = f"{response.status_code // 100}xx"

                    if response.status_code == 204:
                        return None

                    if response.status_code >= 400:
                        error_body = _body_text(response, is_json=_is_json_response(response))
                        logger.error(
                            f"[{self.name}] PowerDNS API error {response.status_code}: {error_body}"
                        )
                        raise PowerDNSAPIError(
                            status_code=response.status_code,
                            detail=error_body,
                            server=self.name,
                        )

                    if _is_json_response(response):
                        return json.loads(_body_text(response, is_json=True), strict=False)
                    return _body_text(response, is_json=False)

                except httpx.ConnectError as e:
                    status_label = "connect_error"
                    self._version_state = None
                    logger.error(f"[{self.name}] Connection to {self.url} failed: {e}")
                    raise PowerDNSAPIError(
                        status_code=503,
                        detail=M("Cannot connect to PowerDNS server '{server}'", server=self.name),
                        server=self.name,
                        code=CODE_UNREACHABLE,
                        internal=M("Cannot connect to PowerDNS server '{server}' at {url}",
                                   server=self.name, url=self.url),
                    )
                except httpx.TimeoutException as e:
                    status_label = "timeout"
                    self._version_state = None
                    logger.error(f"[{self.name}] Request timeout ({self.url}): {type(e).__name__} {e}")
                    raise PowerDNSAPIError(
                        status_code=504,
                        detail=M("Timeout connecting to PowerDNS server '{server}'", server=self.name),
                        server=self.name,
                        transport_error=True,
                        code=CODE_UNREACHABLE,
                    )
                except httpx.HTTPError as e:
                    # ReadError, RemoteProtocolError, UnsupportedProtocol, ProxyError, ... (nach
                    # ConnectError/TimeoutException, die beide Unterklassen von HTTPError sind)
                    status_label = "transport_error"
                    self._version_state = None
                    logger.error(f"[{self.name}] Transport error ({self.url}): {type(e).__name__}: {e}")
                    raise PowerDNSAPIError(
                        status_code=502,
                        detail=M(
                            "Verbindungsfehler zu PowerDNS-Server '{server}' ({kind}) "
                            "– Ergebnis unklar, bitte Zone neu laden.",
                            server=self.name, kind=type(e).__name__,
                        ),
                        server=self.name,
                        transport_error=True,
                        code=CODE_UNREACHABLE,
                    )
        finally:
            prom.observe_pdns_request(self.name, method, status_label, time.perf_counter() - t0)

    # ========================
    # Server Info
    # ========================
    async def get_server_info(self, timeout: float = 30.0) -> dict:
        """Get PowerDNS server information."""
        info = await self._request("GET", "", timeout=timeout)
        version = parse_version(info.get("version")) if isinstance(info, dict) else None
        self._version_state = (version, time.monotonic())
        return info

    async def get_version(self, *, timeout: float = VERSION_PROBE_TIMEOUT) -> Optional[Version]:
        """Version des Servers (gecacht); ``None`` = nicht ermittelbar.

        Ist der Server nicht erreichbar, wirft die Methode wie jeder andere Aufruf – ein zweiter Versuch mit dem
        eigentlichen Zugriff wuerde nur dessen Wartezeit verdoppeln.
        """
        state = getattr(self, "_version_state", None)
        if state is not None:
            ttl = VERSION_CACHE_TTL if state[0] is not None else VERSION_UNKNOWN_TTL
            if time.monotonic() - state[1] < ttl:
                return state[0]
        try:
            await self.get_server_info(timeout=min(timeout, VERSION_PROBE_TIMEOUT))
        except PowerDNSAPIError as exc:
            if exc.transport_error or exc.status_code == 503:
                raise
            logger.warning("[%s] PowerDNS-Version nicht ermittelbar (HTTP %s)", self.name, exc.status_code)
            self._version_state = (None, time.monotonic())
        state = self._version_state
        return state[0] if state is not None else None

    async def get_statistics(self) -> list:
        """Get PowerDNS server statistics."""
        return await self._request("GET", "/statistics")

    async def get_config(self, timeout: float = 30.0) -> list:
        """Get PowerDNS server configuration."""
        return await self._request("GET", "/config", timeout=timeout)

    # ========================
    # Zone Management
    # ========================
    async def list_zones(self, timeout: float = 30.0) -> list:
        """List all zones."""
        return await self._request("GET", "/zones", timeout=timeout)

    async def get_zone(self, zone_id: str, *, timeout: float = 30.0) -> dict:
        """Get a specific zone with all records."""
        return await self._request("GET", f"/zones/{zone_id}", timeout=timeout)

    async def get_zone_meta(self, zone_id: str, *, timeout: float = 30.0) -> dict:
        """Zonen-Metadaten ohne RRsets (``?rrsets=false``, PowerDNS >= 4.3).

        Aeltere PowerDNS-Versionen ignorieren den Parameter und liefern die volle Zone –
        funktional gleich, nur langsamer.
        """
        return await self._request("GET", f"/zones/{zone_id}", params={"rrsets": "false"}, timeout=timeout)

    async def _read_filtered(self, zone_id: str, params: dict, timeout: float, *, active_ok: bool = False) -> dict:
        """Zone lesen, bei PowerDNS >= 5.0 serverseitig auf ``params`` gefiltert (P1, P2).

        4.9 laesst in der gefilterten Antwort **deaktivierte** Werte weg; wer darauf ein REPLACE aufbaut, loescht sie.
        Dort (und bei unbekannter Version) wird deshalb die ganze Zone gelesen. Ab 5.0 bleibt der Filter: er ist in 5.1
        der einzige Weg an einer Zone vorbei, in der PowerDNS einen anderen Record nicht auswerten kann.
        ``active_ok``: ist die ganze Zone deshalb nicht lesbar, genuegen auch auf 4.9 die aktiven Werte.
        """
        version = await self.get_version(timeout=timeout)
        if version is not None and version >= FILTERED_READ_MIN:
            return await self._request("GET", f"/zones/{zone_id}", params=params, timeout=timeout)
        try:
            return await self.get_zone(zone_id, timeout=timeout)
        except PowerDNSAPIError as exc:
            # Unbekannte Version: nur die Meldung von 5.1 (nennt den Record) belegt, dass der Filter vollstaendig ist
            if (version is None and exc.unreadable_record) or (active_ok and exc.code == CODE_RECORD_UNREADABLE):
                return await self._request("GET", f"/zones/{zone_id}", params=params, timeout=timeout)
            raise

    async def get_zone_rrset(self, zone_id: str, name: str, rtype: str, *, timeout: float = 30.0,
                             active_only: bool = False) -> dict:
        """Zone mit (moeglichst) nur einem RRset (``rrset_name``/``rrset_type``).

        Je nach Version liefert PowerDNS die gefilterte oder die volle Zone (:meth:`_read_filtered`) – Aufrufer
        filtern deshalb IMMER lokal (``rrsets.rrset_snapshot``). ``active_only``: nur fuer Lesewege, die deaktivierte
        Werte ohnehin ausblenden (DNS-Pruefungen); sie fragen auch 4.9 gefiltert ab statt je RRset die ganze Zone.
        """
        params = {"rrset_name": _abs_name(name), "rrset_type": (rtype or "").upper()}
        if active_only:
            return await self._request("GET", f"/zones/{zone_id}", params=params, timeout=timeout)
        return await self._read_filtered(zone_id, params, timeout)

    async def get_rrsets(
        self, zone_id: str, name: str, rtype: str | None = None, *, timeout: float = 10.0, active_ok: bool = False
    ) -> list[dict]:
        """RRsets eines Namens (optional eines Typs), lokal gefiltert (case-insensitiv).

        ``active_ok``: siehe :meth:`_read_filtered`; nur fuer Aufrufer, die das RRset danach ganz ersetzen (DynDNS).
        """
        n = _abs_name(name)
        params = {"rrset_name": n}
        t = (rtype or "").upper() or None
        if t:
            params["rrset_type"] = t
        zone = await self._read_filtered(zone_id, params, timeout, active_ok=active_ok)
        return _select_rrsets(zone, n, t)

    async def get_rrsets_for_keys(
        self, zone_id: str, keys: list[tuple[str, Optional[str]]], *, timeout: float = 10.0
    ) -> list[dict]:
        """RRsets mehrerer ``(Name, Typ)`` (Typ ``None`` = alle): ab 5.0 einzeln gefiltert, sonst ein Lesezugriff auf
        die ganze Zone."""
        if len(keys) > 1:
            version = await self.get_version(timeout=timeout)
            if version is None or version < FILTERED_READ_MIN:
                try:
                    zone = await self.get_zone(zone_id, timeout=timeout)
                except PowerDNSAPIError as exc:
                    if version is not None or not exc.unreadable_record:
                        raise
                else:
                    return [rr for name, rtype in keys
                            for rr in _select_rrsets(zone, _abs_name(name), (rtype or "").upper() or None)]
        out: list[dict] = []
        for name, rtype in keys:
            out.extend(await self.get_rrsets(zone_id, name, rtype, timeout=timeout))
        return out

    async def find_unreadable_type(self, zone_id: str, name: str, *, timeout: float = 5.0) -> Optional[str]:
        """Typ des Records, den PowerDNS nicht auswerten kann (die Fehlermeldung nennt nur den Namen).

        Fragt die infrage kommenden Typen einzeln ab; nur im Fehlerfall gebraucht. Wirft nie.
        """
        for rtype in _UNREADABLE_CANDIDATES:
            params = {"rrset_name": _abs_name(name), "rrset_type": rtype}
            try:
                await self._request("GET", f"/zones/{zone_id}", params=params, timeout=timeout)
            except PowerDNSAPIError as exc:
                if exc.code == CODE_RECORD_UNREADABLE:
                    return rtype
                return None
        return None

    async def _prepare_rrsets(self, rrsets: list[dict], *, timeout: float) -> list[dict]:
        """Inhalte vor dem Senden in eine Schreibweise bringen, die jede PowerDNS-Version annimmt.

        Zentrale Stelle fuer alle schreibenden Wege, auch fuer Werte, die nur unveraendert mitgeschrieben werden:
        ``encode_content`` (P3), ``dohpath``/``key7`` (F4). Namen mit maskiertem Punkt schreibt 5.1 stillschweigend um;
        dort wird nichts gesendet (``NameEscapeError``, P6). Die uebergebenen RRsets bleiben unveraendert.
        """
        out: list[dict] = []
        version: Optional[Version] = None
        version_known = False
        for rrset in rrsets:
            records = rrset.get("records")
            if not records:
                out.append(rrset)
                continue
            rtype = str(rrset.get("type", "")).upper()
            new_records = []
            for rec in records:
                content = rec.get("content")
                if not isinstance(content, str):
                    new_records.append(rec)
                    continue
                encoded = encode_content(rtype, content)
                lossy = lossy_name_escape(rtype, encoded)
                if lossy or needs_svcb_adaption(rtype, encoded):
                    if not version_known:
                        version, version_known = await self.get_version(timeout=timeout), True
                    if lossy and version is not None and version >= STRICT_CONTENT_MIN:
                        raise NameEscapeError(self.name, str(rrset.get("name", "")), rtype, lossy)
                    encoded = adapt_svcb_params(rtype, encoded, version)
                new_records.append(rec if encoded == content else {**rec, "content": encoded})
            out.append({**rrset, "records": new_records})
        return out

    async def create_zone(self, zone_data: dict) -> dict:
        """Create a new zone.
        
        zone_data example:
        {
            "name": "example.com.",
            "kind": "Native",
            "nameservers": ["ns1.example.com.", "ns2.example.com."],
            "soa_edit_api": "DEFAULT",
        }
        """
        if zone_data.get("rrsets"):
            zone_data = {**zone_data, "rrsets": await self._prepare_rrsets(zone_data["rrsets"], timeout=30.0)}
        return await self._request("POST", "/zones", json_data=zone_data)

    async def update_zone(self, zone_id: str, zone_data: dict) -> None:
        """Update zone metadata (kind, masters, etc.)."""
        return await self._request("PUT", f"/zones/{zone_id}", json_data=zone_data)

    async def delete_zone(self, zone_id: str) -> None:
        """Delete a zone."""
        return await self._request("DELETE", f"/zones/{zone_id}")

    async def notify_zone(self, zone_id: str, *, timeout: float = 10.0) -> dict:
        """NOTIFY an alle Secondaries der Zone senden (PUT ``/zones/{id}/notify``).

        PowerDNS antwortet mit ``{"result": "Notification queued"}``; andere Antworten
        werden in ``{"result": <text>}`` verpackt, eine leere Antwort ergibt ``{}``.
        """
        result = await self._request("PUT", f"/zones/{zone_id}/notify", timeout=timeout)
        if isinstance(result, dict):
            return result
        if result:
            return {"result": str(result)}
        return {}

    async def get_zone_axfr(self, zone_id: str) -> str:
        """Export a zone in AXFR format (zonefile)."""
        return await self._request("GET", f"/zones/{zone_id}/export")

    async def rectify_zone(self, zone_id: str) -> None:
        """Rectify a zone (fix DNSSEC-related data)."""
        return await self._request("PUT", f"/zones/{zone_id}/rectify")

    # ========================
    # Record Management
    # ========================
    async def update_records(self, zone_id: str, rrsets: list[dict], *, timeout: float = 30.0) -> None:
        """Update records in a zone using RRsets.
        
        rrsets example:
        [
            {
                "name": "test.example.com.",
                "type": "A",
                "ttl": 3600,
                "changetype": "REPLACE",
                "records": [
                    {"content": "192.168.1.1", "disabled": False}
                ]
            }
        ]

        Inhalte gehen ueber ``_prepare_rrsets`` (Umlaute als ``\\DDD``, siehe ``services/pdns_content.py``).
        """
        prepared = await self._prepare_rrsets(rrsets, timeout=timeout)
        return await self._request(
            "PATCH",
            f"/zones/{zone_id}",
            json_data={"rrsets": prepared},
            timeout=timeout,
        )

    async def add_record(
        self,
        zone_id: str,
        name: str,
        record_type: str,
        content: list[str],
        ttl: int = 3600,
        disabled: bool = False,
    ) -> None:
        """Add or replace a record set."""
        rrsets = [
            {
                "name": name,
                "type": record_type,
                "ttl": ttl,
                "changetype": "REPLACE",
                "records": [
                    {"content": c, "disabled": disabled} for c in content
                ],
            }
        ]
        return await self.update_records(zone_id, rrsets)

    async def delete_record(
        self, zone_id: str, name: str, record_type: str, content: str | None = None
    ) -> None:
        """Delete a record set – or, with ``content``, only that single value.

        PowerDNS kennt nur RRset-weite DELETEs. Fuer einen Einzelwert holen wir das
        aktuelle RRset, entfernen den Wert und schreiben den Rest per REPLACE zurueck
        (TTL, disabled-Flags und Kommentare bleiben erhalten). Ist der Wert der letzte
        im RRset, wird das RRset per DELETE entfernt. Fehlt das RRset oder der Wert,
        wird RecordNotFoundError (404) geworfen. Ohne ``content`` bleibt DELETE idempotent.
        """
        if content is not None:
            zone = await self.get_zone(zone_id)
            for rrset in zone.get("rrsets", []):
                if (
                    str(rrset.get("name", "")).lower() == name.lower()
                    and str(rrset.get("type", "")).upper() == record_type.upper()
                ):
                    records = rrset.get("records", [])
                    hit = find_value(records, record_type, content, str(zone.get("name") or name))
                    remaining = [r for i, r in enumerate(records) if i != hit]
                    if hit is None:
                        raise RecordNotFoundError(
                            404, M("Wert '{content}' nicht im RRset {name} {type} vorhanden",
                                   content=content, name=name, type=record_type),
                            getattr(self, "name", getattr(self, "server_name", "unknown")),
                        )
                    if remaining:
                        replace = {
                            "name": name,
                            "type": record_type,
                            "ttl": rrset.get("ttl"),
                            "changetype": "REPLACE",
                            "records": [
                                {"content": r.get("content"), "disabled": bool(r.get("disabled", False))}
                                for r in merge_equal_values(record_type, remaining, name=name)
                            ],
                        }
                        if rrset.get("comments"):
                            replace["comments"] = rrset["comments"]
                        return await self.update_records(zone_id, [replace])
                    break
            else:
                raise RecordNotFoundError(
                    404, M("RRset {name} {type} nicht vorhanden", name=name, type=record_type),
                    getattr(self, "name", getattr(self, "server_name", "unknown")),
                )
        rrsets = [
            {
                "name": name,
                "type": record_type,
                "changetype": "DELETE",
            }
        ]
        return await self.update_records(zone_id, rrsets)

    # ========================
    # DNSSEC
    # ========================
    # Seit 3.0 (F4-B, Plan [F7]) ohne die Orchestrierung enable_dnssec/disable_dnssec/activate_cryptokey/
    # deactivate_cryptokey: Ein-/Ausschalten und Schluesselaenderungen laufen ueber services/dnssec_service.py
    # (Schutzregeln, Rollback, Audits); hier bleiben nur die einzelnen PowerDNS-Aufrufe.
    async def get_cryptokeys(self, zone_id: str, timeout: float = 30.0) -> list:
        """Get all DNSSEC keys for a zone."""
        return await self._request("GET", f"/zones/{zone_id}/cryptokeys", timeout=timeout)

    async def update_cryptokey(self, zone_id: str, key_id: int, data: dict) -> None:
        """Schluessel-Eigenschaften setzen (``active``/``published``), PUT ``/cryptokeys/{id}``."""
        return await self._request("PUT", f"/zones/{zone_id}/cryptokeys/{key_id}", json_data=data)

    async def set_nsec3(self, zone_id: str, nsec3param: str, narrow: bool) -> None:
        """NSEC3-Parameter setzen; leerer ``nsec3param`` schaltet auf NSEC zurueck."""
        return await self.update_zone(zone_id, {
            "nsec3param": nsec3param,
            "nsec3narrow": bool(narrow) if nsec3param else False,
            "api_rectify": True,
        })

    async def add_cryptokey(self, zone_id: str, key_data: dict) -> dict:
        """Add a DNSSEC key to a zone.
        
        key_data example:
        {
            "keytype": "ksk",
            "active": True,
            "algorithm": "ECDSAP256SHA256",
            "bits": 256,
        }
        """
        return await self._request(
            "POST", f"/zones/{zone_id}/cryptokeys", json_data=key_data
        )

    async def get_cryptokey(self, zone_id: str, key_id: int) -> dict:
        """Get a specific DNSSEC key."""
        return await self._request("GET", f"/zones/{zone_id}/cryptokeys/{key_id}")

    async def delete_cryptokey(self, zone_id: str, key_id: int) -> None:
        """Delete a DNSSEC key."""
        return await self._request(
            "DELETE", f"/zones/{zone_id}/cryptokeys/{key_id}"
        )

    # ========================
    # Metadata
    # ========================
    async def get_metadata(self, zone_id: str) -> list:
        """Get all metadata for a zone."""
        return await self._request("GET", f"/zones/{zone_id}/metadata")

    async def get_metadata_kind(self, zone_id: str, kind: str) -> dict:
        """Get specific metadata for a zone."""
        return await self._request("GET", f"/zones/{zone_id}/metadata/{kind}")

    async def set_metadata(self, zone_id: str, kind: str, value: list[str]) -> None:
        """Set metadata for a zone."""
        return await self._request(
            "PUT",
            f"/zones/{zone_id}/metadata/{kind}",
            json_data={"metadata": value},
        )

    # ========================
    # Search
    # ========================
    async def search(self, query: str, max_results: int = 100, object_type: str = "all") -> list:
        """Search for zones and/or records. Query is treated as substring: e.g. 'example' finds 'example.de'.

        PowerDNS vergleicht den gespeicherten Text. Umlaute stehen dort je nach Alter des Werts roh (bis 3.0.1) oder
        als ``\\DDD`` (ab 3.0.2) – ein Begriff mit Umlauten wird deshalb in beiden Schreibweisen gesucht.
        """
        q = (query or "").strip()
        # PowerDNS supports * (any chars) and ? (one char). Wrap in * so partial match works.
        if q and "*" not in q and "?" not in q:
            q = f"*{q}*"
        hits = await self._search_data(q, max_results, object_type)
        encoded = encode_text(q)
        if encoded != q and object_type in ("all", "record"):
            hits = list(hits or [])
            hits += [h for h in await self._search_data(encoded, max_results, object_type) or [] if h not in hits]
            hits = hits[:max_results]
        return hits

    async def _search_data(self, q: str, max_results: int, object_type: str) -> list:
        # Leerzeichen als %20: httpx schreibt in ``params`` ein "+", das PowerDNS nicht als Leerzeichen liest
        query = urlencode({"q": q, "max": max_results, "object_type": object_type}, quote_via=quote)
        return await self._request("GET", f"/search-data?{query}")


# Maschinenlesbare Codes fuer Fehler, zu denen es in der Oberflaeche einen eigenen Text gibt
CODE_LUA_UPDATES_DISABLED = "lua_updates_disabled"
CODE_RECORD_UNREADABLE = "zone_record_unreadable"
CODE_NAME_ESCAPE = "name_escape_unsupported"
CODE_UNREACHABLE = "pdns_unreachable"  # keine (vollstaendige) Antwort: Verbindungsfehler, Zeitueberschreitung

PDNS_MESSAGE_MAX = 500
PDNS_ERRORS_MAX = 5  # Eintraege aus ``errors[]`` (5.1), die in den Fehlertext uebernommen werden

# Typen, deren alte Inhalte 5.1 nicht mehr lesen kann (Zeichenketten zuerst: dort steht meist ein einzelnes ``\\``).
# A/AAAA: ein gescheiterter Import mit "A kein-ip" liess bis 3.0.1 eine unlesbare Zone zurueck.
_UNREADABLE_CANDIDATES = ("TXT", "NAPTR", "A", "AAAA", "SPF", "CAA", "HTTPS", "SVCB", "CNAME", "PTR", "SRV", "MX", "NS",
                          "ALIAS", "DNAME", "SOA", "LOC", "TLSA", "SSHFP", "DS", "DNSKEY", "OPENPGPKEY", "HINFO", "URI",
                          "RP")

_ILL_FORMED_RE = re.compile(r"ill-formed record contents found for (\S+?):?(?:\s|$)", re.I)  # ab 5.1 (422)
_PARSE_FAILED_RE = re.compile(r"parsing record content \(try 'pdnsutil", re.I)  # bis 5.0 (500, ohne Namen)
_LUA_REFUSED_TEXT = "update of lua records is not allowed"


PDNS_LOG_HINT = M("Den Grund nennt das Log von PowerDNS auf diesem Server.")
REMEDY_NAMED = M("Du kannst ihn mit allen seinen Werten löschen (in der Zonenansicht oder über die API des Panels: DELETE "
                 "ohne content) oder direkt auf dem Server korrigieren.")
REMEDY_UNNAMED = M("Du kannst ihn mit allen seinen Werten über die API des Panels löschen (DELETE ohne content) oder "
                   "direkt auf dem Server korrigieren.")


def _is_lua_refusal(message: str) -> bool:
    return message.lower().rstrip(". ").endswith(_LUA_REFUSED_TEXT)


def _pdns_error_messages(detail: Any) -> Optional[list[str]]:
    """``[error, *errors]`` aus dem JSON-Body eines PowerDNS-Fehlers, ohne Doppelte; kein solcher Body -> ``None``."""
    if not isinstance(detail, str) or not detail.lstrip().startswith("{"):
        return None
    try:
        data = json.loads(detail, strict=False)
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("error"), str):
        return None
    out = [data["error"].strip()]
    extra = data.get("errors")
    for item in extra if isinstance(extra, list) else []:
        text = item.strip() if isinstance(item, str) else ""
        if text and text not in out:
            out.append(text)
    return out


def _join_messages(messages: list[str], limit: Optional[int] = None) -> str:
    """``Hauptmeldung: Grund 1; Grund 2`` (hoechstens ``PDNS_ERRORS_MAX`` Gruende)."""
    head, reasons = messages[0], messages[1:]
    shown = reasons[:PDNS_ERRORS_MAX]
    if limit is not None:
        head, shown = head[:limit], [r[:limit] for r in shown]
    if not shown:
        return head
    more = f" (+{len(reasons) - len(shown)})" if len(reasons) > len(shown) else ""
    return f"{head.rstrip(':')}: {'; '.join(shown)}{more}"


class PowerDNSAPIError(Exception):
    """Exception raised when PowerDNS API returns an error.

    ``transport_error`` ist True, wenn die Verbindung nach dem Senden abbrach bzw. in ein
    Timeout lief – das Ergebnis eines schreibenden Aufrufs ist dann unklar.

    ``detail`` ist immer lesbarer Text: steckt der Fehler in einem JSON-Body, steht hier dessen ``error`` samt den
    Gruenden aus ``errors[]``; der unveraenderte Body liegt in ``raw_detail``. Fuer HTTP-Antworten
    :func:`pdns_http_error` bzw. :attr:`user_message` verwenden.

    ``internal``: derselbe Text mit der internen Adresse des Servers. Alle anderen Texte der Ausnahme (auch ``str``)
    kommen ohne sie aus – sie landen in Webhooks, Zwischenspeichern und Antworten an Nutzer ohne Adminrechte. Die Adresse
    sehen nur Admins (:attr:`caller_message`) und das Audit-Log (:attr:`audit_message`).
    """

    def __init__(self, status_code: int, detail: str, server: str = "unknown", *, transport_error: bool = False,
                 code: Optional[str] = None, internal: Optional[str] = None):
        messages = _pdns_error_messages(detail)
        self.status_code = status_code
        self.raw_detail = detail
        self.messages: list[str] = messages or [str(detail).strip()]
        self.detail = _join_messages(messages) if messages else detail
        self.server = server
        self.transport_error = bool(transport_error)
        self._code = code
        self._internal = internal
        super().__init__(f"[{server}] PowerDNS API Error {status_code}: {self.detail}")

    @property
    def http_status(self) -> int:
        """Status fuer die eigene Antwort. 401/403 von PowerDNS (API-Key) werden 502: 401 hiesse fuer Browser und
        Skripte, die Anmeldung am Panel sei abgelaufen."""
        return 502 if self.status_code in (401, 403) else self.status_code or 502

    @property
    def pdns_message(self) -> str:
        """Lesbarer Fehlertext von PowerDNS (je Grund max. 500 Zeichen)."""
        return _join_messages(self.messages, PDNS_MESSAGE_MAX)

    @property
    def unreadable_record(self) -> Optional[str]:
        """Name des Records, den PowerDNS nicht auswerten kann; bis 5.0 nennt die Meldung ihn nicht (``None``)."""
        m = _ILL_FORMED_RE.match(self.messages[0]) if self.status_code == 422 else None
        return m.group(1) if m else None

    @property
    def parse_error(self) -> str:
        """Grund von PowerDNS ohne die festen Satzteile (englisch, meist mit dem Wert)."""
        return re.sub(r"^(?:ill-formed record contents found for \S+ )?parsing record content \(try [^)]*\): ", "",
                      self.pdns_message, flags=re.I)

    @property
    def unreadable_reason(self) -> str:
        """``Name (Grund)`` bzw. nur der Grund."""
        return f"{self.unreadable_record} ({self.parse_error})" if self.unreadable_record else self.parse_error

    @property
    def code(self) -> Optional[str]:
        """Maschinenlesbarer Code oder ``None`` (kein Fehler mit eigener Behandlung)."""
        if self._code is not None:
            return self._code
        if self.status_code == 422:
            if any(_is_lua_refusal(m) for m in self.messages):
                return CODE_LUA_UPDATES_DISABLED
        if self.unreadable_record or (self.status_code in (422, 500) and _PARSE_FAILED_RE.match(self.messages[0])):
            return CODE_RECORD_UNREADABLE
        return None

    @property
    def user_message(self) -> str:
        """Text fuer den Nutzer: bei bekannten Ursachen deutsch mit Abhilfe, sonst ``pdns_message``."""
        code = self.code
        if self.status_code == 401:  # PowerDNS schreibt nur "Unauthorized"
            return M("PowerDNS auf Server '{server}' hat den API-Key abgelehnt (HTTP {status}). Den Key unter "
                     "Einstellungen → DNS-Server mit api-key in der pdns.conf vergleichen.",
                     server=self.server, status=self.status_code)
        if self.status_code == 403:  # nicht von PowerDNS selbst: das trennt fremde Absender ohne Antwort
            return M("Der Zugriff auf PowerDNS (Server '{server}') wurde verweigert (HTTP {status}). Meist lehnt ein "
                     "Proxy oder eine Firewall vor PowerDNS die Adresse des Panels ab.",
                     server=self.server, status=self.status_code)
        if code == CODE_LUA_UPDATES_DISABLED:
            others = [m[:PDNS_MESSAGE_MAX] for m in self.messages[1:] if not _is_lua_refusal(m)][:PDNS_ERRORS_MAX]
            text = lua_updates_disabled_text(self.server)
            return M("{text} Weitere Meldungen: {others}", text=text, others="; ".join(others)) if others else text
        if code == CODE_RECORD_UNREADABLE:
            # Schreiben braucht den Bestand; nur das Loeschen des ganzen RRsets kommt ohne ihn aus (fanout, P2)
            return M(
                "PowerDNS auf Server '{server}' kann einen gespeicherten Record nicht auswerten: {reason}. Solange er "
                "so in der Datenbank steht, gibt PowerDNS die ganze Zone nicht aus. Werte dieses Records lassen sich "
                "im Panel weder ändern noch ergänzen. {remedy}",
                server=self.server, reason=self.unreadable_reason,
                # Der Knopf in der Zonenansicht braucht den Namen, den PowerDNS erst ab 5.1 nennt
                remedy=REMEDY_NAMED if self.unreadable_record else REMEDY_UNNAMED,
            )
        return self.pdns_message

    @property
    def audit_message(self) -> str:
        """Text fuer Log und Audit-Eintrag (nur fuer Admins sichtbar): bei Verbindungsfehlern mit der Adresse."""
        return self.user_message if self._internal is None else self._internal

    @property
    def caller_message(self) -> str:
        """Text fuer die Antwort auf die laufende Anfrage: die Adresse des Servers nur, wenn ein Admin fragt."""
        return self.audit_message if caller_is_admin() else self.user_message


class NameEscapeError(PowerDNSAPIError):
    """Nicht gesendet: PowerDNS >= 5.1 wuerde die Maskierung in einem Namen verlieren und den Wert veraendern (P6)."""

    def __init__(self, server: str, rrset_name: str, rtype: str, value: str):
        super().__init__(
            422,
            M("{name} {type}: '{value}' enthält einen maskierten Punkt oder ein maskiertes Leerzeichen. PowerDNS auf "
              "Server '{server}' (ab Version 5.1) entfernt die Maskierung beim Speichern und würde den Namen damit "
              "verändern. Es wurde nichts geschrieben.",
              name=rrset_name, type=rtype, value=value, server=server),
            server,
            code=CODE_NAME_ESCAPE,
        )


def lua_updates_disabled_text(server: str) -> str:
    """Hinweis zu ``enable-lua-record-updates`` (Einstellung ab PowerDNS 5.1, Standard ``no``)."""
    return M(
        "PowerDNS auf Server '{server}' lehnt Änderungen an LUA-Records ab. Trage dort in der pdns.conf "
        "enable-lua-record-updates=yes ein (nur ab PowerDNS 5.1, ältere Versionen starten mit dieser Zeile nicht) und "
        "starte PowerDNS neu.",
        server=server,
    )


def pdns_error_text(exc: PowerDNSAPIError, *, caller: bool = False, audit: bool = False) -> str:
    """Einheitlicher Fehlertext: ``PowerDNS (<server>): <meldung>``, ohne die Adresse des Servers.

    ``caller``: Text fuer die laufende Anfrage (Admins sehen die Adresse). ``audit``: immer mit Adresse.
    """
    if exc.code is not None or exc.status_code in (401, 403):  # der Text nennt den Server selbst
        return exc.audit_message if audit else exc.caller_message if caller else exc.user_message
    return N("PowerDNS ({server}): {message}", server=getattr(exc, "server", "unknown"), message=exc.pdns_message)


class PdnsHTTPException(HTTPException):
    """Antwort zu einem PowerDNS-Fehler; ``audit_text`` ist der Text fuer das Audit-Log (:func:`audit_error_text`)."""

    def __init__(self, status_code: int, detail: Any, audit_text: str):
        super().__init__(status_code=status_code, detail=detail)
        self.audit_text = audit_text


def pdns_http_error(exc: PowerDNSAPIError, **extra: Any) -> HTTPException:
    """PowerDNS-Fehler als HTTP-Antwort: lesbarer Text, bei bekannten Ursachen ein Objekt mit ``code``.

    ``lua_updates_disabled`` -> 409, unlesbarer Record -> 422 (bis 5.0 meldet PowerDNS dafuer 500), sonst der Status von
    PowerDNS (:attr:`PowerDNSAPIError.http_status`). ``extra`` ergaenzt das Objekt. Die Adresse des Servers steht nur
    in Antworten an Admins.
    """
    code = exc.code
    status = exc.http_status
    if code is None:
        return PdnsHTTPException(status, exc.caller_message, exc.audit_message)
    detail: dict[str, Any] = {"message": exc.caller_message, "code": code, "server": exc.server}
    if code == CODE_LUA_UPDATES_DISABLED:
        status = 409
    elif code == CODE_RECORD_UNREADABLE:
        status = 422
        detail["reason"] = exc.parse_error  # die Oberflaeche zeigt ihren eigenen Satz und haengt den Grund an
    if exc.unreadable_record:
        detail["record"] = exc.unreadable_record
    detail.update({k: v for k, v in extra.items() if v is not None})
    return PdnsHTTPException(status, detail, exc.audit_message)


async def zone_read_error(client: PowerDNSClient, zone_id: str, exc: PowerDNSAPIError) -> HTTPException:
    """Wie :func:`pdns_http_error` fuer das Lesen einer Zone; nennt beim unlesbaren Record auch dessen Typ."""
    if exc.code != CODE_RECORD_UNREADABLE or not exc.unreadable_record:
        return pdns_http_error(exc)
    return pdns_http_error(exc, type=await client.find_unreadable_type(zone_id, exc.unreadable_record))


def http_detail_text(detail: Any) -> str:
    """Lesbarer Text eines ``HTTPException.detail`` (Text oder Objekt mit ``message``)."""
    if isinstance(detail, dict):
        return str(detail.get("message") or detail.get("code") or detail)
    return str(detail)


def audit_error_text(exc: HTTPException) -> str:
    """Fehlertext fuer das Audit-Log: wie :func:`http_detail_text`, bei Verbindungsfehlern mit der Adresse."""
    return getattr(exc, "audit_text", None) or http_detail_text(exc.detail)


def parse_version(value: Any) -> Optional[Version]:
    """``"5.1.8"``, ``"4.9.4-1+deb12"`` -> Tupel; nicht erkennbar (Eigenbau, ``None``) -> ``None``."""
    m = re.match(r"\s*(\d+)\.(\d+)(?:\.(\d+))?", str(value or ""))
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)) if m else None


def _select_rrsets(zone: Any, name: str, rtype: Optional[str]) -> list[dict]:
    """RRsets von ``name`` (und ``rtype``) aus einer Zonenantwort, Gross-/Kleinschreibung egal."""
    rrsets = (zone.get("rrsets") or []) if isinstance(zone, dict) else []
    return [
        rr for rr in rrsets
        if _abs_name(str(rr.get("name", ""))) == name and (rtype is None or str(rr.get("type", "")).upper() == rtype)
    ]


def _abs_name(name: str) -> str:
    """RR-Name fuer PowerDNS-Filter: lower + Trailing-Dot (PowerDNS erwartet absolute Namen)."""
    n = (name or "").strip().lower()
    if n and not n.endswith("."):
        n += "."
    return n


class RecordNotFoundError(PowerDNSAPIError):
    """Der zu loeschende Wert bzw. das RRset existiert nicht (Zone selbst ist vorhanden).

    Eigene Klasse, damit die Fan-out-Handler das nicht mit "Zone fehlt auf diesem Server"
    verwechseln und dem Nutzer ein sauberes 404 statt 502 liefern.
    """


# Gruende, aus denen ein Server nicht geladen ist. Die englischen Texte sind Teil der API (``/health``, Fan-out-Status
# ``skipped (not loaded: …)``); ``mark_unloaded`` macht sie fuer die Oberflaeche uebersetzbar.
REASON_KEY_UNREADABLE = M("api key unreadable")
REASON_KEY_EMPTY = M("api key empty")
REASON_UNKNOWN = M("unknown")
_UNLOADED_REASONS = {str(r): r for r in (REASON_KEY_UNREADABLE, REASON_KEY_EMPTY, REASON_UNKNOWN)}


class PowerDNSManager:
    """Manages multiple PowerDNS server connections.

    Supports loading servers from:
    1. Database (ServerConfig table) - primary source
    2. Environment variables (PDNS_SERVERS) - fallback for initial setup
    """

    def __init__(self):
        self.clients: dict[str, PowerDNSClient] = {}
        # Konfigurierte, aber nicht geladene Server (Name -> Grund, z. B. "api key unreadable").
        # Fan-out, Zonen-Index und Propagation melden sie als "skipped (not loaded: <grund>)".
        self.unloaded: dict[str, str] = {}
        self._load_from_env()

    def _load_from_env(self):
        """Load PowerDNS servers from environment (initial/fallback)."""
        for server in settings.get_pdns_servers():
            self.clients[server["name"]] = PowerDNSClient(
                name=server["name"],
                url=server["url"],
                api_key=server["api_key"],
            )
        if self.clients:
            logger.info(f"Loaded {len(self.clients)} PowerDNS servers from env: {list(self.clients.keys())}")
        else:
            logger.info("No PowerDNS servers in env. Configure them via the admin panel.")

    def load_from_db_configs(self, configs: list) -> list[str]:
        """Load servers from database ServerConfig objects.
        Called during app startup after DB is available.

        Liefert die Namen der wegen unlesbarem/leerem API-Key NICHT geladenen Server; sie
        stehen danach in ``self.unloaded`` (Name -> Grund). Die DB ist fuehrend, auch
        gegenueber einem PDNS_SERVERS-Env-Client gleichen Namens.
        """
        from app.core.secrets import is_unreadable  # lazy (Plan B.11), F5-Kern aus W0-SECRETS

        db_count = 0
        skipped: list[str] = []
        for cfg in configs:
            if not cfg.is_active:
                continue
            key = cfg.api_key
            if is_unreadable(key) or not (key or "").strip():
                reason = REASON_KEY_UNREADABLE if is_unreadable(key) else REASON_KEY_EMPTY
                self.mark_unloaded(cfg.name, reason)
                logger.error(
                    "PowerDNS-Server '%s' nicht geladen: API-Key %s – bitte unter Einstellungen -> Server neu eintragen.",
                    cfg.name, "nicht entschluesselbar" if is_unreadable(key) else "leer",
                )
                skipped.append(cfg.name)
                continue
            self.clients[cfg.name] = PowerDNSClient(
                name=cfg.name,
                url=cfg.url,
                api_key=key,
            )
            self.unloaded.pop(cfg.name, None)
            db_count += 1
        if db_count:
            logger.info(f"Loaded {db_count} PowerDNS servers from database")
        return skipped

    def mark_unloaded(self, name: str, reason: str) -> None:
        """Server als konfiguriert, aber nicht geladen markieren (entfernt einen evtl. vorhandenen Client)."""
        self.clients.pop(name, None)
        text = str(reason or REASON_UNKNOWN)
        self.unloaded[name] = _UNLOADED_REASONS.get(text, text)

    def add_server(self, name: str, url: str, api_key: str):
        """Dynamically add a server connection."""
        self.clients[name] = PowerDNSClient(name=name, url=url, api_key=api_key)
        self.unloaded.pop(name, None)
        logger.info(f"Added PowerDNS server '{name}' ({url})")

    def remove_server(self, name: str):
        """Remove a server connection (auch eine evtl. Markierung als nicht geladen)."""
        self.unloaded.pop(name, None)
        if name in self.clients:
            del self.clients[name]
            logger.info(f"Removed PowerDNS server '{name}'")

    def update_server(self, name: str, url: str, api_key: str):
        """Update an existing server connection."""
        self.clients[name] = PowerDNSClient(name=name, url=url, api_key=api_key)
        self.unloaded.pop(name, None)
        logger.info(f"Updated PowerDNS server '{name}' ({url})")

    def get_client(self, server_name: str) -> PowerDNSClient:
        """Get a specific PowerDNS client by server name."""
        if server_name not in self.clients:
            raise ValueError(M("Server '{server}' not found. Available servers: {available}",
                               server=server_name, available=list(self.clients.keys())))
        return self.clients[server_name]

    def get_all_clients(self) -> dict[str, PowerDNSClient]:
        """Get all PowerDNS clients."""
        return self.clients

    def list_servers(self) -> list[str]:
        """List all configured server names."""
        return list(self.clients.keys())


# Global instance
pdns_manager = PowerDNSManager()
