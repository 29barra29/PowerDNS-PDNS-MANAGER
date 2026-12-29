"""In-Memory-PowerDNS fuer Unit-Tests (F7 9.1, Plan B.12).

- ``FakePowerDNSClient`` erbt von ``PowerDNSClient`` und ersetzt nur ``_request`` – damit
  laufen die echten Client-Methoden (``get_zone``, ``update_records``, ``delete_record``,
  ``get_rrsets`` ...) gegen den Fake.
- Jeder Fake-Server hat einen **eigenen** Zonenstand (``self.zones``), damit sich getrennte
  Backends mit unterschiedlichen Peer-Werten nachstellen lassen [D1].
- Fehlerinjektion: ``fail_on_patch`` / ``fail_on_get`` (dauerhaft), ``timeout_after_patch``
  (PATCH wird angewendet, danach Transportfehler – einmalig) [D3], ``timeout_before_patch``
  (Transportfehler ohne Anwendung – einmalig), ``fail_reads`` (die naechsten n Lesezugriffe
  scheitern mit Transportfehler).
- PowerDNS-Semantik des PATCH: REPLACE ohne ``comments``-Key behaelt Kommentare, leere
  Records (ohne Kommentare) loeschen das RRset, DELETE entfernt Records und Kommentare;
  Name ausserhalb der Zone -> 422; alle RRsets eines PATCH atomar.

- ``version="4.9.21" | "5.0.11" | "5.1.8"`` schaltet das Verhalten der jeweiligen Version ein (``pdns_content_rules``,
  an echten Servern aufgezeichnet): 4.9 laesst im gefilterten Lesezugriff deaktivierte Werte weg; 5.1 schreibt Inhalte
  um, lehnt Nicht-ASCII ab, meldet mehrere Fehler in ``errors[]``, liefert eine Zone mit unlesbarem Record nicht aus und
  verlangt fuer LUA ``enable-lua-record-updates`` (``lua_updates=False`` = Standard von 5.1: abgelehnt). Ohne
  ``version`` bleibt der einfache Fake: Inhalte werden unveraendert gespeichert, gemeldet wird ``4.9.0``.

Fixtures (in Tests importieren: ``from fakes.pdns import fake_pdns, fake_db``):
``fake_pdns`` setzt ``pdns_manager.clients = {"ns1": Fake, "ns2": Fake}`` und leert
``pdns_manager.unloaded``; ``fake_db`` liefert eine ``FakeDB`` ohne ServerConfig-Zeilen
(alle Server gelten als env-only und damit schreibbar).
"""
from __future__ import annotations

import copy
import json
import re
from types import SimpleNamespace
from typing import Any, Callable, Iterable, Optional
from urllib.parse import unquote

import pytest

from app.services.pdns_client import PowerDNSAPIError, PowerDNSClient, pdns_manager
from fakes import pdns_content_rules as rules


def _norm(name: str) -> str:
    n = (name or "").strip().lower()
    if n and not n.endswith("."):
        n += "."
    return n


def make_zone(name: str, rrsets: Iterable[dict] = (), *, serial: int = 2026100501, kind: str = "Native",
              dnssec: bool = False) -> dict:
    """Zonen-JSON im PowerDNS-Format (``rrsets`` mit name/type/ttl/records/comments)."""
    z = _norm(name)
    out = []
    for rr in rrsets:
        r = {
            "name": _norm(rr["name"]),
            "type": str(rr["type"]).upper(),
            "ttl": int(rr.get("ttl", 3600)),
            "records": [
                {"content": rec["content"] if isinstance(rec, dict) else str(rec),
                 "disabled": bool(rec.get("disabled", False)) if isinstance(rec, dict) else False}
                for rec in rr.get("records", [])
            ],
            "comments": list(rr.get("comments", [])),
        }
        out.append(r)
    return {"id": z, "name": z, "kind": kind, "serial": serial, "edited_serial": serial,
            "dnssec": dnssec, "rrsets": out}


def rr(name: str, rtype: str, *contents: str, ttl: int = 3600, comments: Optional[list] = None,
       disabled: Iterable[str] = ()) -> dict:
    """Kurzform fuer ein RRset in ``make_zone``."""
    dis = set(disabled)
    return {"name": name, "type": rtype, "ttl": ttl,
            "records": [{"content": c, "disabled": c in dis} for c in contents],
            "comments": comments or []}


class FakePowerDNSClient(PowerDNSClient):
    """Fake-Server mit eigenem Zonenstand (siehe Modul-Docstring)."""

    def __init__(self, name: str, zones: Iterable[dict] = (), *, url: str = "http://fake-pdns",
                 api_key: str = "fake-key", filter_rrsets: bool = True,
                 normalize_content: Optional[Callable[[str, str], str]] = None,
                 version: Optional[str] = None, lua_updates: bool = True):
        super().__init__(name, url, api_key)
        self.strict: Optional[rules.Version] = tuple(int(x) for x in version.split(".")) if version else None
        self.zones: dict[str, dict] = {}
        for z in zones:
            self.add_zone(z)
        self.calls: list[tuple[str, str, Any, Any, float]] = []
        self.patches: list[list[dict]] = []
        self.filter_rrsets = filter_rrsets  # False = alte PowerDNS (ignoriert rrset_name/rrset_type)
        self.normalize_content = normalize_content
        self.fail_on_patch: Optional[PowerDNSAPIError] = None
        self.fail_on_get: Optional[PowerDNSAPIError] = None
        self.timeout_after_patch: bool = False
        self.timeout_before_patch: bool = False
        self.timeout_status: int = 504
        self.fail_reads: int = 0
        self.server_info = {"type": "Server", "id": "localhost", "daemon_type": "authoritative",
                            "version": version or "4.9.0"}
        self.config: list[dict] = [{"name": "enable-lua-records", "type": "ConfigSetting", "value": "no"}]
        if self.is_51:
            self.config.append({"name": "enable-lua-record-updates", "type": "ConfigSetting",
                                "value": "yes" if lua_updates else "no"})

    # ------------------------------------------------------------------ Hilfen
    @property
    def is_51(self) -> bool:
        return self.strict is not None and self.strict >= (5, 1, 0)

    @property
    def lua_updates(self) -> bool:
        return not self.is_51 or not any(c["name"] == "enable-lua-record-updates" and c["value"] == "no"
                                         for c in self.config)

    def _refuse(self, message: str, *errors: str) -> PowerDNSAPIError:
        body: dict[str, Any] = {"error": message}
        if errors:
            body["errors"] = list(errors)
        return PowerDNSAPIError(422, json.dumps(body), self.name)

    def add_zone(self, zone: dict) -> None:
        self.zones[_norm(zone.get("id") or zone["name"])] = copy.deepcopy(zone)

    def zone(self, zone_id: str) -> dict:
        return self.zones[_norm(zone_id)]

    def rrset(self, zone_id: str, name: str, rtype: str) -> Optional[dict]:
        for r in self.zone(zone_id)["rrsets"]:
            if _norm(r["name"]) == _norm(name) and r["type"].upper() == rtype.upper():
                return r
        return None

    def values(self, zone_id: str, name: str, rtype: str) -> list[str]:
        r = self.rrset(zone_id, name, rtype)
        return sorted(rec["content"] for rec in (r or {}).get("records", []))

    def count(self, method: str, prefix: str = "/zones") -> int:
        return sum(1 for m, ep, *_ in self.calls if m == method and ep.startswith(prefix))

    def _transport_error(self) -> PowerDNSAPIError:
        if self.timeout_status == 502:
            return PowerDNSAPIError(
                502, f"Verbindungsfehler zu PowerDNS-Server '{self.name}' (ReadError) – Ergebnis unklar, "
                     "bitte Zone neu laden.", self.name, transport_error=True)
        return PowerDNSAPIError(self.timeout_status, f"Timeout connecting to PowerDNS server '{self.name}'",
                                self.name, transport_error=True)

    def _not_found(self, zone_id: str) -> PowerDNSAPIError:
        if self.strict is not None:  # 4.9/5.0: Klartext, 5.1: JSON
            return PowerDNSAPIError(404, '{"error": "Not Found"}' if self.is_51 else "Not Found", self.name)
        return PowerDNSAPIError(404, json.dumps({"error": f"Could not find domain '{zone_id}'"}), self.name)

    # ------------------------------------------------------------------ _request
    async def _request(self, method, endpoint, json_data=None, params=None, timeout=30.0):
        self.calls.append((method, endpoint, copy.deepcopy(json_data), dict(params or {}), timeout))
        if endpoint == "" and method == "GET":
            return copy.deepcopy(self.server_info)
        if endpoint == "/config" and method == "GET":
            return copy.deepcopy(self.config)
        if endpoint == "/zones" and method == "GET":
            return [{"id": z["id"], "name": z["name"], "kind": z.get("kind", "Native"),
                     "serial": z.get("serial", 0), "dnssec": z.get("dnssec", False)} for z in self.zones.values()]
        if endpoint == "/zones" and method == "POST":
            z = make_zone(json_data["name"], json_data.get("rrsets", []), kind=json_data.get("kind", "Native"))
            if _norm(z["name"]) in self.zones:
                raise PowerDNSAPIError(409, json.dumps({"error": "Domain already exists"}), self.name)
            if self.strict is not None:
                self._check_create(json_data, z)
                z["rrsets"] += self._zone_file_strings(str(json_data.get("zone") or ""), z["name"])
            self.add_zone(z)
            if self.strict is not None:
                self._read_strict(copy.deepcopy(z), {})  # Fehler erst nach dem Anlegen: die Zone bleibt stehen
            return copy.deepcopy(z)
        if not endpoint.startswith("/zones/"):
            raise PowerDNSAPIError(404, json.dumps({"error": "Not Found"}), self.name)

        rest = endpoint[len("/zones/"):]
        zone_part, _, sub = rest.partition("/")
        zid = _norm(unquote(zone_part))
        zone = self.zones.get(zid)

        if method == "GET" and self.fail_reads > 0:
            self.fail_reads -= 1
            raise self._transport_error()
        if method == "GET" and self.fail_on_get is not None:
            raise self.fail_on_get
        if zone is None:
            raise self._not_found(zone_part)

        if sub == "notify" and method == "PUT":
            return {"result": "Notification queued"}
        if sub == "cryptokeys" and method == "GET":
            return copy.deepcopy(zone.get("cryptokeys", []))
        if sub == "export" and method == "GET" and self.strict is not None:
            self._read_strict(copy.deepcopy(zone), {})
            return "".join(f"{r['name']}\t{r['ttl']}\tIN\t{r['type']}\t{rec['content']}\n"
                           for r in zone["rrsets"] for rec in r["records"] if not rec["disabled"])
        if sub == "rectify" and method == "PUT":
            return {"result": "Rectified"}
        if sub:
            raise PowerDNSAPIError(404, json.dumps({"error": "Not Found"}), self.name)

        if method == "GET":
            out = copy.deepcopy(zone)
            p = params or {}
            if self.strict is not None and str(p.get("rrsets", "")).lower() != "false":
                self._read_strict(out, p)
            if str(p.get("rrsets", "")).lower() == "false":
                out.pop("rrsets", None)
            elif self.filter_rrsets and p.get("rrset_name"):
                n = _norm(p["rrset_name"])
                t = (p.get("rrset_type") or "").upper()
                out["rrsets"] = [r for r in out["rrsets"] if _norm(r["name"]) == n and (not t or r["type"] == t)]
            return out
        if method == "PATCH":
            return self._patch(zid, zone, (json_data or {}).get("rrsets", []))
        if method == "PUT":
            for k, v in (json_data or {}).items():
                if k != "rrsets":
                    zone[k] = v
            return None
        if method == "DELETE":
            del self.zones[zid]
            return None
        raise PowerDNSAPIError(405, json.dumps({"error": "Method not allowed"}), self.name)

    def _read_strict(self, out: dict, params: dict) -> None:
        """Eigenheiten beim Lesen: 4.9 filtert deaktivierte Werte weg, unlesbare Inhalte sind ein Fehler."""
        n = _norm(params.get("rrset_name") or "")
        t = (params.get("rrset_type") or "").upper()
        selected = [r for r in out["rrsets"] if not n or (_norm(r["name"]) == n and (not t or r["type"] == t))]
        if n and self.strict < (5, 0, 0):
            for r in selected:
                r["records"] = [rec for rec in r["records"] if not rec["disabled"]]
            out["rrsets"] = [r for r in out["rrsets"] if r["records"]]
        for r in selected:
            for rec in r["records"]:
                reason = rules.unreadable(r["type"], rec["content"], self.strict)
                if reason and self.is_51:
                    raise self._refuse(f"Ill-formed record contents found for {r['name']}: Parsing record content "
                                       f"(try 'pdnsutil zone check'): {reason}")
                if reason:
                    raise PowerDNSAPIError(500, json.dumps(
                        {"error": f"Parsing record content (try 'pdnsutil check-zone'): {reason}"}), self.name)

    def _check_records(self, rrsets: Iterable[dict]) -> None:
        """Inhalte pruefen und in die gespeicherte Schreibweise bringen (aendert ``rrsets``), wie ``gatherRecords``."""
        lua: list[str] = []
        for r in rrsets:
            rtype = str(r["type"]).upper()
            seen: set[str] = set()
            for rec in r.get("records") or []:
                try:
                    rec["content"] = rules.store(rtype, rec["content"], self.strict)
                except rules.Refused as exc:
                    raise self._refuse(str(exc)) from exc
                if rec["content"] in seen:
                    raise self._refuse(
                        f"RRset {r['name']} IN {rtype}: duplicate record with content \"{rec['content']}\"")
                seen.add(rec["content"])
                if rtype == "LUA" and not self.lua_updates:
                    lua.append(f"RRset {r['name']} IN LUA: update of Lua records is not allowed")
        if len(lua) == 1:
            raise self._refuse(lua[0])
        if lua:
            raise self._refuse("Multiple errors found in RRset", *lua)

    @staticmethod
    def _zone_file_strings(text: str, zone: str) -> list[dict]:
        """A/TXT/NAPTR-Zeilen einer Zonendatei (``name [ttl] [IN] TYP inhalt``); ein Import prueft die Inhalte nicht."""
        rows = re.findall(r"^(\S+)\s+(?:\d+\s+)?(?:IN\s+)?(A|TXT|NAPTR)\s+(.+)$", text, re.M)
        return [rr(f"{name}.{zone}", rtype, content.strip(), ttl=3600) for name, rtype, content in rows]

    def _check_create(self, body: dict, zone: dict) -> None:
        """``POST /zones``: Nameserver-Regeln und Inhalte; eine Zonendatei wird nur grob gelesen (NS, LUA)."""
        for ns in body.get("nameservers") or []:
            if not ns.endswith("."):
                raise self._refuse(f"Nameserver is not canonical: '{ns}'")
        text = str(body.get("zone") or "")
        apex = "|".join(("@", re.escape(zone["name"])))
        if body.get("nameservers") and re.search(rf"^(?:{apex})\s+(?:\d+\s+)?(?:IN\s+)?NS\s", text, re.M):
            raise self._refuse("Nameservers list MUST NOT be mixed with zone-level NS in rrsets")
        if not self.lua_updates:
            for m in re.finditer(r"^(\S+)\s+(?:\d+\s+)?(?:IN\s+)?LUA\s", text, re.M):
                raise self._refuse(f"RRset {m.group(1)}.{zone['name']} IN LUA: update of Lua records is not allowed")
        self._check_records(zone["rrsets"])

    def _patch(self, zid: str, zone: dict, rrsets: list[dict]):
        if self.timeout_before_patch:
            self.timeout_before_patch = False
            raise self._transport_error()
        if self.fail_on_patch is not None:
            raise self.fail_on_patch
        # Validierung vor der Anwendung (PATCH ist atomar)
        for r in rrsets:
            n = _norm(r.get("name", ""))
            if not (n == zid or n.endswith("." + zid)):
                raise PowerDNSAPIError(
                    422, json.dumps({"error": f"RRset {r.get('name')} IN {r.get('type')}: Name is out of zone"}), self.name)
            ct = str(r.get("changetype", "")).upper()
            if ct not in ("REPLACE", "DELETE"):
                raise PowerDNSAPIError(422, json.dumps({"error": "Changetype not understood"}), self.name)
            if ct == "REPLACE" and r.get("records") and r.get("ttl") is None:
                raise PowerDNSAPIError(422, json.dumps({"error": "Key 'ttl' not present or not an Integer"}), self.name)
        self.patches.append(copy.deepcopy(rrsets))
        if self.strict is not None:
            rrsets = copy.deepcopy(rrsets)
            self._check_records(r for r in rrsets if str(r["changetype"]).upper() == "REPLACE")
            if not self.lua_updates and any(str(r["type"]).upper() == "LUA" and str(r["changetype"]).upper() == "DELETE"
                                            for r in rrsets):
                raise self._refuse("Update of Lua records is not allowed")
        for r in rrsets:
            n = _norm(r["name"])
            t = str(r["type"]).upper()
            ct = str(r["changetype"]).upper()
            idx = next((i for i, x in enumerate(zone["rrsets"]) if _norm(x["name"]) == n and x["type"] == t), None)
            existing = zone["rrsets"][idx] if idx is not None else None
            if ct == "DELETE":
                if idx is not None:
                    zone["rrsets"].pop(idx)
                continue
            records = [
                {"content": self._normalize(t, rec["content"]), "disabled": bool(rec.get("disabled", False))}
                for rec in (r.get("records") or [])
            ]
            comments = list(r["comments"]) if "comments" in r else list((existing or {}).get("comments", []))
            if not records and not comments:
                if idx is not None:
                    zone["rrsets"].pop(idx)
                continue
            new = {"name": n, "type": t, "ttl": int(r.get("ttl") or (existing or {}).get("ttl") or 0),
                   "records": records, "comments": comments}
            if idx is None:
                zone["rrsets"].append(new)
            else:
                zone["rrsets"][idx] = new
        zone["serial"] = int(zone.get("serial", 0)) + 1
        zone["edited_serial"] = zone["serial"]
        if self.timeout_after_patch:
            self.timeout_after_patch = False
            raise self._transport_error()
        return None

    def _normalize(self, rtype: str, content: str) -> str:
        return self.normalize_content(rtype, content) if self.normalize_content else content


# ---------------------------------------------------------------------- Fake-DB
class FakeResult:
    def __init__(self, rows: Iterable[Any] = ()):
        self._rows = list(rows)

    def scalars(self):
        return self

    def all(self):
        return list(self._rows)

    def first(self):
        return self._rows[0] if self._rows else None

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None

    def scalar(self):
        return self._rows[0] if self._rows else None


class _Nested:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeDB:
    """Minimal-Session: ``execute`` liefert die ServerConfig-Zeilen (oder ``execute_handler``)."""

    def __init__(self, server_configs: Iterable[Any] = (), objects: Optional[dict] = None,
                 execute_handler: Optional[Callable[[Any], Any]] = None):
        self.server_configs = list(server_configs)
        self.objects = dict(objects or {})
        self.execute_handler = execute_handler
        self.fail_execute: Optional[BaseException] = None
        self.executed: list[Any] = []
        self.added: list[Any] = []
        self.flushes = 0
        self.commits = 0
        self.rollbacks = 0

    async def execute(self, stmt, *args, **kwargs):
        self.executed.append(stmt)
        if self.fail_execute is not None:
            raise self.fail_execute
        if self.execute_handler is not None:
            return self.execute_handler(stmt)
        return FakeResult(self.server_configs)

    async def get(self, model, ident):
        return self.objects.get((model, ident)) or self.objects.get((getattr(model, "__name__", model), ident))

    def add(self, obj):
        self.added.append(obj)

    async def flush(self):
        self.flushes += 1

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1

    def begin_nested(self):
        return _Nested()


def server_config(name: str, *, allow_writes: bool = True, is_active: bool = True,
                  url: str = "http://fake-pdns", api_key: str = "fake-key") -> SimpleNamespace:
    """ServerConfig-aehnliche Zeile fuer ``FakeDB``."""
    return SimpleNamespace(name=name, allow_writes=allow_writes, is_active=is_active, url=url, api_key=api_key)


# ---------------------------------------------------------------------- Fixtures
@pytest.fixture
def fake_pdns(monkeypatch):
    """Zwei Fake-Server ``ns1``/``ns2`` mit getrennten Zonenstaenden im globalen ``pdns_manager``."""
    ns1 = FakePowerDNSClient("ns1")
    ns2 = FakePowerDNSClient("ns2")
    monkeypatch.setattr(pdns_manager, "clients", {"ns1": ns1, "ns2": ns2})
    monkeypatch.setattr(pdns_manager, "unloaded", {})
    return SimpleNamespace(ns1=ns1, ns2=ns2, manager=pdns_manager)


@pytest.fixture
def fake_db():
    """FakeDB ohne ServerConfig-Zeilen (alle Server env-only = schreibbar)."""
    return FakeDB()
