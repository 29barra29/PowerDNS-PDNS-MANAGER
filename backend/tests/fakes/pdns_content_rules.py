"""Wie PowerDNS 4.9, 5.0 und 5.1 Record-Inhalte beim Schreiben pruefen und ablegen (Nachbau fuer ``fakes.pdns``).

Kein vollstaendiger Parser: nachgebildet ist, was in den Aufzeichnungen (``fixtures/pdns_roundtrip_302.json``) zwischen
den Versionen verschieden ist oder was das Panel frueher falsch geschrieben hat. ``test_pdns5_fake.py`` prueft den
Nachbau gegen jede Aufzeichnung.
"""
from __future__ import annotations

import ipaddress
import re

Version = tuple[int, int, int]
NAME_ONLY = {"CNAME", "NS", "PTR", "DNAME", "ALIAS"}
NAME_LAST = {"MX", "SRV"}
_CHUNKS = re.compile(r'"(?:[^"\\]|\\.)*"(?: "(?:[^"\\]|\\.)*")*', re.S)


class Refused(ValueError):
    """422 von PowerDNS; ``str(exc)`` ist die Meldung."""


def _txt_escape(chunk: str) -> str:
    out = []
    for c in chunk:
        o = ord(c)
        out.append(f"\\{o:03d}" if o < 0x20 or o >= 0x7F else ("\\" + c if c in '"\\' else c))
    return "".join(out)


def _char_string(s: str, pos: int) -> tuple[int, str]:
    """``parseRFC1035CharStringRelaxed``: ``(Ende, Text)``; ``Ende == pos`` = nichts gelesen."""
    quoted = s[pos] == '"'
    i = pos + 1 if quoted else pos
    buf: list[str] = []
    while i < len(s):
        c = s[i]
        if c == '"':
            if quoted:
                return i + 1, "".join(buf)
            break
        if c == "\\":
            digits = re.match(r"[0-2][0-9]{0,2}", s[i + 1:i + 4])
            if digits and len(digits.group(0)) == 3:
                buf.append(chr(int(digits.group(0))))
                i += 4
                continue
            if s[i + 1:i + 2].isdigit():  # ungueltig: bis zum unpassenden Zeichen gelesen, dann Schluss
                return i + 1 + (len(digits.group(0)) if digits else 0), "".join(buf)
            buf.append(s[i + 1:i + 2])
            i += 2
            continue
        if ord(c) >= 0x7F or (ord(c) < 0x20 and not (quoted and c == "\t")):
            break
        if not quoted and c in " ();":
            break
        buf.append(c)
        i += 1
    return i, "".join(buf)


def normalize_51(content: str) -> str:
    """``normalizeJsonString`` aus ``ws-auth.cc`` 5.1.8 (fuer alle Typen ausser LUA)."""
    s = content.strip()
    out: list[str] = []
    pos = 0
    while pos < len(s):
        quote = s[pos] == '"'
        end, chunk = _char_string(s, pos)
        if end == pos:
            if ord(s[pos]) < 0x20 or ord(s[pos]) >= 0x7F:
                raise Refused(f"Invalid character \\x{s[pos].encode('utf-8')[0]:02x} in record content '{content}'")
            raise Refused(f"Invalid character '{s[pos]}' in record content '{content}'")
        text = _txt_escape(chunk)
        out.append(f'"{text}"' if quote else text)
        pos = end
        if pos < len(s) and s[pos].isspace():
            while pos < len(s) and s[pos].isspace():
                pos += 1
            out.append(" ")
    return "".join(out)


def _expected_format(rtype: str, content: str, version: Version) -> None:
    """Der kleine Teil der Formatpruefung, den die Tests brauchen (``Not in expected format`` u. a.)."""
    def refuse(reason: str = "Not in expected format") -> None:
        raise Refused(f"Record x./{rtype} '{content}': {reason}")

    outside = re.sub(r'"(?:[^"\\]|\\.)*"', '""', content)
    if outside != " ".join(outside.split()):
        refuse()
    if rtype in ("TXT", "SPF"):
        if not _CHUNKS.fullmatch(content) and not (content == "" and version < (5, 1, 0)):
            refuse()
    elif rtype in NAME_ONLY | NAME_LAST:
        name = content.split(" ")[-1]
        if not name.endswith("."):
            refuse(f"Not in expected format (parsed as '{content}.')")
        if rtype in NAME_ONLY and " " in content:
            refuse(f"When parsing {rtype} trailing data was not parsed: '{content[content.index(' '):]}'")
        if not content.isascii():
            refuse("Label contains invalid characters")
        if re.search(r"\\046|\\[^0-9.\\ ]", name):  # verlangt die kuerzeste Schreibweise
            refuse()
        if rtype in ("MX", "NS") and "\\" in name:
            raise Refused(f"RRset x. IN {rtype}: non-hostname content {name}")
    elif rtype in ("HTTPS", "SVCB"):
        if re.search(r' (?:alpn|port|mandatory|ipv4hint|ipv6hint)="', content):
            refuse()
        if version >= (5, 1, 0) and " key7=" in content:
            refuse()
        if version < (5, 1, 0) and " dohpath=" in content:
            refuse("SvcParam 'dohpath' is not recognized or in keyNNNN format")
    elif rtype == "LOC" and len(re.findall(r"\d\.\d\dm", content)) != 4:
        refuse()
    elif rtype == "NAPTR" and len(re.findall(r'"(?:[^"\\]|\\.)*"', content)) != 3:
        refuse("When parsing NAPTR trailing data was not parsed")


def store(rtype: str, content: str, version: Version) -> str:
    """Inhalt, wie ihn der Server nach dem Schreiben zurueckgibt; :class:`Refused`, wenn er ihn ablehnt."""
    if rtype == "LUA":
        return content
    if version >= (5, 1, 0):
        content = normalize_51(content)
    if rtype == "AAAA":
        try:
            return str(ipaddress.IPv6Address(content))
        except ValueError as exc:
            raise Refused(f"Record x./AAAA '{content}': Invalid IPv6 address") from exc
    _expected_format(rtype, content, version)
    return content


def ill_formed(rtype: str, content: str) -> bool:
    """Kann 5.1 den gespeicherten Inhalt nicht auswerten? (``\\`` mit weniger als drei Ziffern in Zeichenketten)"""
    if rtype == "LUA":
        return False
    chunks = re.findall(r'"((?:[^"\\]|\\.)*)"', content)
    return any(re.search(r"(?<!\\)(?:\\\\)*\\(?![0-9]{3})[0-9]", c) for c in chunks)


def unreadable(rtype: str, content: str, version: Version) -> str:
    """Grund, warum PowerDNS den gespeicherten Inhalt nicht auswerten kann (``""`` = lesbar)."""
    if rtype == "A":
        try:
            ipaddress.IPv4Address(content)
        except ValueError:
            return f"while parsing IP address, expected digits at position 0 in '{content}'"
    if version >= (5, 1, 0) and ill_formed(rtype, content):
        return f"Data field in DNS contains an invalid escape at position 5 of '{content}'"
    return ""
