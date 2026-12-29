"""Hilfen zum Parsen von DS- und DNSKEY-Daten (PowerDNS API / Registrar-Formulare).

Reine Funktionen ohne I/O. Ab 3.0 zusaetzlich ``compute_key_tag`` (Key-Tag aus dem DNSKEY, RFC 4034
Anhang B, ueber dnspython) und ``normalize_dnskey`` (Vergleich von Schluesselmengen zwischen Servern).
"""
from __future__ import annotations

import re
from typing import Any, Optional

import dns.dnssec
import dns.rdata
import dns.rdataclass
import dns.rdatatype

from app.i18n import M

# IANA DNSSEC algorithm numbers (DNSKEY) — subset + „rest“
_ALGORITHM_NAMES: dict[int, str] = {
    1: M("RSAMD5 (deprecated)"),
    3: "DSA/SHA-1",
    5: "RSASHA-1",
    6: "DSA-NSEC3-SHA1",
    7: "RSASHA1-NSEC3-SHA1",
    8: "RSASHA-256",
    10: "RSASHA-512",
    12: "ECC-GOST",
    13: "ECDSAP256SHA256",
    14: "ECDSAP384SHA384",
    15: "ED25519",
    16: "ED448",
}

# Digest types (DS record) — englische Kurztexte, uebersetzt ueber den Katalog
_DIGEST_NAMES: dict[int, str] = {
    1: "SHA-1",
    2: M("SHA-256 (most registrars)"),
    3: M("GOST (rare)"),
    4: "SHA-384",
}


def _algorithm_name(n: int) -> str:
    return _ALGORITHM_NAMES.get(n) or M("Algorithm {number}", number=n)


def _digest_type_name(n: int) -> str:
    return _DIGEST_NAMES.get(n) or M("Digest-Typ {number}", number=n)


def parse_ds_line(ds: str) -> dict[str, Any]:
    """Parst eine DS-Zeile: „KeyTag Algo DigestType HexDigest“.

    Liefert u. a. ``recommended: True`` für Digest-Typ 2 (SHA-256) — das wählen
    die meisten Registrare.
    """
    s = (ds or "").strip()
    if not s:
        return {"error": "empty", "raw": s}
    parts = s.split()
    if len(parts) < 4:
        return {"error": "format", "raw": s, "parts": parts}

    try:
        key_tag = int(parts[0])
        algorithm = int(parts[1])
        digest_type = int(parts[2])
    except ValueError:
        return {"error": "numeric", "raw": s}

    digest_hex = parts[3]
    if len(parts) > 4:
        digest_hex = " ".join(parts[3:])  # falls Leerzeichen im Hex (unüblich)

    return {
        "key_tag": key_tag,
        "algorithm": algorithm,
        "algorithm_name": _algorithm_name(algorithm),
        "digest_type": digest_type,
        "digest_type_name": _digest_type_name(digest_type),
        "digest_hex": digest_hex.replace(" ", "").lower(),
        "recommended": digest_type == 2,
        "raw": s,
    }


def parse_dnskey_rdata(dnskey: Optional[str]) -> Optional[dict[str, Any]]:
    """Parst PowerDNS ``dnskey``-String: „Flags Protokoll Algorithmus Base64...“

    Häufige Flags: 256 = ZSK, 257 = KSK (SEP-Bit + Zone-Key-Bit).
    """
    s = (dnskey or "").strip()
    if not s:
        return None

    m = re.match(r"^\s*(\d+)\s+(\d+)\s+(\d+)\s+(.+)$", s, re.DOTALL)
    if not m:
        return {"raw": s, "error": "unparseable"}

    flags = int(m.group(1))
    protocol = int(m.group(2))
    algorithm = int(m.group(3))
    public_b64 = m.group(4).strip()

    if flags == 257:
        role = "KSK (257)"
    elif flags == 256:
        role = "ZSK (256)"
    else:
        role = f"Flags {flags}"

    return {
        "flags": flags,
        "flags_role": role,
        "protocol": protocol,
        "algorithm": algorithm,
        "algorithm_name": _algorithm_name(algorithm),
        "public_key_base64": public_b64,
        "raw": s,
    }


def compute_key_tag(dnskey: Optional[str]) -> Optional[int]:
    """Key-Tag eines DNSKEY-RDATA-Strings („Flags Protokoll Algorithmus Base64“), sonst ``None``.

    ``dns.dnssec.key_id`` rechnet nur ueber die Wire-Form – ohne Krypto-Backend. Leere oder
    unlesbare Eingaben liefern ``None`` (nie eine Exception).
    """
    s = normalize_dnskey(dnskey)  # Zeilenumbrueche beendeten sonst den Text fuer den Tokenizer
    if not s:
        return None
    try:
        rdata = dns.rdata.from_text(dns.rdataclass.IN, dns.rdatatype.DNSKEY, s)
        return int(dns.dnssec.key_id(rdata))
    except Exception:  # noqa: BLE001 - Muell aus der API darf den Status nicht brechen
        return None


def normalize_dnskey(dnskey: Optional[str]) -> str:
    """Whitespace auf ein Leerzeichen reduzieren und trimmen (Peer-Vergleich von DNSKEY-Mengen)."""
    return " ".join((dnskey or "").split())
