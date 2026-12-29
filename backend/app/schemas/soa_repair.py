"""Schemas der SOA-Hostmaster-Reparatur (3.0.1, ``routers/soa_repair.py``, Logik in ``services/soa_repair.py``).

``reason``-Codes: ``rname_is_mname``, ``rname_is_zone_ns``, ``rname_is_configured_ns`` (falsch, reparierbar) sowie
``soa_missing``, ``soa_unreadable``, ``secondary_zone`` (nicht automatisch reparierbar, ``ok=True``) oder ``None``.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.i18n import Text
from app.services.soa_repair import MAX_BULK_ZONES

NAME_MAX = 255


class SoaCheckResponse(BaseModel):
    """``GET /zones/{server}/{zone}/soa-check``: ``ok=False`` = Hostmaster zeigt auf einen Nameserver."""

    zone: str
    server: str
    ok: bool
    current_rname: Optional[str] = None
    suggested_rname: Optional[str] = None
    reason: Optional[str] = None
    mname: Optional[str] = None


class SoaRepairRequest(BaseModel):
    """Body von ``POST /zones/{server}/{zone}/soa-repair`` (optional).

    ``expected_rname``: das RNAME, das der Aufrufer gesehen hat; weicht der aktuelle Stand ab -> 409.
    """

    model_config = ConfigDict(extra="forbid")

    expected_rname: Optional[str] = Field(default=None, max_length=NAME_MAX)


class SoaRepairResult(BaseModel):
    """Ergebnis je Zone (Einzel-Endpunkt: immer ``repaired``; Sammel-Endpunkt: auch ``unchanged``/``error``)."""

    zone: str
    server: str
    status: Literal["repaired", "unchanged", "error"]
    message: Text
    old_rname: Optional[str] = None
    new_rname: Optional[str] = None
    fanout: dict[str, Text] = Field(default_factory=dict)
    code: Optional[str] = None
    status_code: Optional[int] = None


class SoaIssue(BaseModel):
    """Eine Zone mit falschem Hostmaster in der Admin-Uebersicht."""

    zone: str
    server: str
    current_rname: Optional[str] = None
    suggested_rname: Optional[str] = None
    reason: Optional[str] = None
    mname: Optional[str] = None
    writable: bool = True


class SoaScanError(BaseModel):
    server: str
    zone: Optional[str] = None
    message: Text


class SoaScanResponse(BaseModel):
    """``GET /zones/maintenance/soa-check``: betroffene Zonen (hoechstens ``limit`` geprueft)."""

    zones: list[SoaIssue] = Field(default_factory=list)
    checked: int = 0
    total: int = 0
    truncated: bool = False
    limit: int = 0
    errors: list[SoaScanError] = Field(default_factory=list)


class SoaBulkItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    server: str = Field(..., min_length=1, max_length=100)
    zone: str = Field(..., min_length=1, max_length=NAME_MAX)
    expected_rname: Optional[str] = Field(default=None, max_length=NAME_MAX)


class SoaBulkRequest(BaseModel):
    """Body von ``POST /zones/maintenance/soa-repair``: Liste der zu reparierenden Zonen (sequenziell).

    Hoechstens ``MAX_BULK_ZONES`` (25) Eintraege je Anfrage, mehr -> 422; groessere Mengen in Bloecken senden.
    """

    model_config = ConfigDict(extra="forbid")

    zones: list[SoaBulkItem] = Field(..., min_length=1, max_length=MAX_BULK_ZONES)


class SoaBulkResponse(BaseModel):
    results: list[SoaRepairResult] = Field(default_factory=list)
    repaired: int = 0
    unchanged: int = 0
    failed: int = 0
