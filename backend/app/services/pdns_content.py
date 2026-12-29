"""Schreibweise von Record-Inhalten gegenueber PowerDNS (3.0.2, PowerDNS 4.9 bis 5.1).

Reine Zeichenketten-Funktionen ohne I/O und ohne App-Importe; ``pdns_client`` wendet sie zentral auf jeden
schreibenden Aufruf an (Einzel-Endpunkte, Bulk, Text-Editor, Rollback, PTR, DynDNS, ACME, SOA, Zone anlegen).

Hintergrund (gemessen mit 4.9.21, 5.0.11 und 5.1.8, siehe ``tests/fixtures/pdns_roundtrip_302.json``):

- **Bytes ausserhalb 0x20-0x7e** lehnt 5.1 im Inhalt ab (422 ``Invalid character ...``), auch in Werten, die schon
  so gespeichert sind und nur mit zurueckgeschrieben werden. ``\\DDD`` je UTF-8-Byte (RFC 1035) nehmen alle Versionen,
  die DNS-Antwort ist dieselbe -> :func:`encode_content`. LUA bleibt unveraendert (PowerDNS prueft es nicht so).
- **Maskierte Punkte/Leerzeichen in Namen** (``a\\.b.example.com.``) verlieren in 5.1 beim Schreiben die Maskierung
  und damit ihre Bedeutung -> :func:`lossy_name_escape`; der Client schreibt solche Werte dort nicht.
- **HTTPS/SVCB** verlangt ``alpn=h2,h3 port=443`` ohne Anfuehrungszeichen, **LOC** immer alle Groessenangaben, lange
  Hex-/Base64-Werte keine Leerzeichen -> :func:`to_pdns_content` fuer Werte aus dnspython.
- ``dohpath="..."`` kennt erst 5.1, davor heisst der Parameter ``key7="..."`` -> :func:`adapt_svcb_params`.
"""
from __future__ import annotations

import re
from typing import Optional

TXT_TYPES = frozenset({"TXT", "SPF"})
SVCB_TYPES = frozenset({"HTTPS", "SVCB"})
# Typen mit Domainnamen im Inhalt (nur dort haben maskierte Punkte ausserhalb von Quotes eine Bedeutung)
_NAME_TYPES = frozenset({"CNAME", "NS", "PTR", "DNAME", "ALIAS", "MX", "SRV", "SOA", "RP", "AFSDB", "KX", "NAPTR",
                         "HTTPS", "SVCB"})
TXT_CHUNK_MAX = 255  # Bytes je Zeichenkette (RFC 1035)

_DDD_RE = re.compile(r"\\([0-9]{3})")
_NEEDS_ENCODING_RE = re.compile(r"[^\x20-\x7e]")


def _is_ddd(s: str, i: int) -> bool:
    """Steht an ``s[i]`` (dem Backslash) eine gueltige ``\\DDD``-Angabe (000-255)?"""
    m = _DDD_RE.match(s, i)
    return bool(m) and int(m.group(1)) <= 255


def _char_bytes(c: str) -> bytes:
    return c.encode("utf-8", "surrogatepass")


def _ddd(data: bytes) -> str:
    return "".join(f"\\{b:03d}" for b in data)


def encode_text(text: str) -> str:
    """Freitext (Suchbegriff) in der Schreibweise gespeicherter Inhalte: ``Büro`` -> ``B\\195\\188ro``."""
    return _NEEDS_ENCODING_RE.sub(lambda m: _ddd(_char_bytes(m.group(0))), text)


def _encode_quoted(body: str) -> list[tuple[str, int]]:
    """Inhalt einer Zeichenkette (ohne Quotes) -> Einheiten ``(Schreibweise, Anzahl Bytes)``.

    Vorhandene Maskierungen bleiben, wie sie sind (``\\195``, ``\\"``, ``\\\\`` gefolgt von Ziffern); nur
    Steuerzeichen und Nicht-ASCII werden zu ``\\DDD`` je UTF-8-Byte.
    """
    units: list[tuple[str, int]] = []
    i, n = 0, len(body)
    while i < n:
        c = body[i]
        if c == "\\" and i + 1 < n:
            if _is_ddd(body, i):
                units.append((body[i:i + 4], 1))
                i += 4
                continue
            nxt = body[i + 1]
            if _NEEDS_ENCODING_RE.match(nxt):
                raw = _char_bytes(nxt)
                units.append((_ddd(raw), len(raw)))
            else:
                units.append((c + nxt, 1))
            i += 2
            continue
        if _NEEDS_ENCODING_RE.match(c):
            raw = _char_bytes(c)
            units.append((_ddd(raw), len(raw)))
        else:
            units.append((c, 1))
        i += 1
    return units


def _split_units(units: list[tuple[str, int]]) -> list[str]:
    """Einheiten auf Zeichenketten zu hoechstens 255 Bytes verteilen (nie mitten in einem Zeichen)."""
    out: list[str] = []
    cur: list[str] = []
    size = 0
    for text, length in units:
        if cur and size + length > TXT_CHUNK_MAX:
            out.append("".join(cur))
            cur, size = [], 0
        cur.append(text)
        size += length
    out.append("".join(cur))
    return out


def encode_content(rtype: str, content: str) -> str:
    """Inhalt so schreiben, dass ihn PowerDNS 4.9 bis 5.1 annimmt (Steuerzeichen und Nicht-ASCII -> ``\\DDD``).

    Nur Text **innerhalb** von Anfuehrungszeichen wird geaendert: ein Tab zwischen zwei Feldern ist Leerraum, und ein
    Name mit Umlauten gehoert als Punycode geschrieben (PowerDNS lehnt ihn in jeder Version ab). Zeichenketten, die
    dadurch entstehen, bleiben bei TXT/SPF unter 256 Bytes. LUA und reine ASCII-Inhalte bleiben unveraendert.
    """
    c = content if isinstance(content, str) else str(content or "")
    t = (rtype or "").strip().upper()
    if t == "LUA" or not _NEEDS_ENCODING_RE.search(c):
        return c
    out: list[str] = []
    i, n = 0, len(c)
    while i < n:
        ch = c[i]
        if ch == "\\":  # Maskierung ausserhalb von Quotes (auch \") unveraendert uebernehmen
            out.append(c[i:i + 2])
            i += 2
            continue
        if ch != '"':
            out.append(ch)
            i += 1
            continue
        j = i + 1
        while j < n and c[j] != '"':
            j += 2 if c[j] == "\\" else 1
        closed = j < n
        body = c[i + 1:j]
        if _NEEDS_ENCODING_RE.search(body):
            units = _encode_quoted(body)
            parts = _split_units(units) if t in TXT_TYPES and closed else ["".join(u for u, _ in units)]
        else:
            parts = [body]
        out.append('" "'.join(parts).join(('"', '"' if closed else "")))
        i = j + 1
    return "".join(out)


def _txt_strings(content: str) -> list[bytes]:
    """TXT-Inhalt in seine Zeichenketten zerlegen (Bytes); ``ValueError`` bei ungueltiger Schreibweise."""
    out: list[bytes] = []
    i, n = 0, len(content)
    while True:
        while i < n and content[i] in " \t\r\n":
            i += 1
        if i >= n:
            return out
        quoted = content[i] == '"'
        if quoted:
            i += 1
        buf = bytearray()
        closed = not quoted
        while i < n:
            c = content[i]
            if quoted and c == '"':
                closed = True
                i += 1
                break
            if not quoted and c in ' \t\r\n"':
                break
            if c == "\\":
                if i + 1 >= n:
                    raise ValueError("Maskierung am Ende")
                if content[i + 1].isdigit():
                    if not _is_ddd(content, i):
                        raise ValueError("ungueltige \\DDD-Angabe")
                    buf.append(int(content[i + 1:i + 4]))
                    i += 4
                    continue
                buf += _char_bytes(content[i + 1])
                i += 2
                continue
            buf += _char_bytes(c)
            i += 1
        if not closed:
            raise ValueError("Anfuehrungszeichen nicht geschlossen")
        out.append(bytes(buf))


def _cut(data: bytes) -> list[bytes]:
    """Bytes in Stuecke zu hoechstens 255 teilen, wie :func:`_split_units` nie mitten in einem UTF-8-Zeichen."""
    out = []
    while len(data) > TXT_CHUNK_MAX:
        end = TXT_CHUNK_MAX
        for back in range(4):
            if data[end - back] & 0xC0 != 0x80:  # kein Folgebyte: hier beginnt ein Zeichen
                end -= back
                break
        out.append(data[:end])
        data = data[end:]
    out.append(data)
    return out


def txt_key(content: str) -> str:
    """Vergleichsschluessel fuer TXT/SPF im dnspython-Format, auch fuer Zeichenketten ueber 255 Bytes.

    PowerDNS nimmt laengere Zeichenketten an und teilt sie in der DNS-Antwort; dnspython weist sie ab.
    """
    strings = _txt_strings(content)
    if not strings:
        raise ValueError("leer")

    return " ".join(_quote(piece) for s in strings for piece in _cut(s))


def _quote(data: bytes) -> str:
    """Bytes als Zeichenkette mit der kuerzesten Maskierung (``"``, ``\\`` und alles ausserhalb 0x20-0x7e)."""
    def esc(b: int) -> str:
        if b in (0x22, 0x5C):
            return "\\" + chr(b)
        return chr(b) if 0x20 <= b < 0x7F else f"\\{b:03d}"

    return "".join(esc(b) for b in data).join(('"', '"'))


_QUOTED_RE = re.compile(r'\\.|"(?:[^"\\]|\\.)*"', re.S)


def value_key(rtype: str, content: str) -> str:
    """Schluessel fuer Werte, die PowerDNS 5.1 im selben RRset als doppelt abweist (gemessen, 3.0.2).

    Gleich sind ``"Büro"`` und ``"B\\195\\188ro"``, ``"a\\;b"`` und ``"a;b"``, ``"a\\098c"`` und ``"abc"``. Enger als
    ``rrsets.content_key``: eine andere Aufteilung in Zeichenketten und Gross-/Kleinschreibung in Namen bleiben
    verschieden, PowerDNS speichert solche Werte nebeneinander. LUA und HTTPS/SVCB zaehlen nur woertlich.
    """
    t = (rtype or "").strip().upper()
    encoded = encode_content(t, content)
    if t == "LUA" or t in SVCB_TYPES or "\\" not in encoded:
        return encoded

    def norm(m: re.Match) -> str:
        if m.group(0)[0] != '"':
            return m.group(0)
        try:
            return _quote(_txt_strings(m.group(0))[0])
        except ValueError:
            return m.group(0)

    return _QUOTED_RE.sub(norm, encoded)


# --------------------------------------------------------------------------- maskierte Zeichen in Namen (5.1)
def lossy_name_escape(rtype: str, content: str) -> Optional[str]:
    """Name im Inhalt, dessen maskierter Punkt (``\\.``, ``\\046``) oder maskiertes Leerzeichen (``\\032``) in
    PowerDNS 5.1 beim Schreiben verloren geht; ``None``, wenn keiner vorkommt."""
    t = (rtype or "").strip().upper()
    c = content if isinstance(content, str) else str(content or "")
    if t not in _NAME_TYPES or "\\" not in c:
        return None
    token: list[str] = []
    lossy = False
    i, n = 0, len(c)

    def result() -> Optional[str]:
        text = "".join(token)
        return text if lossy and not (t in SVCB_TYPES and "=" in text) else None

    while i < n:
        ch = c[i]
        if ch == '"':  # Zeichenketten (NAPTR, SvcParams) sind keine Namen
            i += 1
            while i < n and c[i] != '"':
                i += 2 if c[i] == "\\" else 1
            i += 1
            continue
        if ch in " \t\r\n":
            found = result()
            if found:
                return found
            token, lossy = [], False
            i += 1
            continue
        if ch == "\\":
            if _is_ddd(c, i):
                lossy = lossy or int(c[i + 1:i + 4]) in (0x20, 0x2E)
                token.append(c[i:i + 4])
                i += 4
                continue
            lossy = lossy or c[i + 1:i + 2] in (".", " ")
            token.append(c[i:i + 2])
            i += 2
            continue
        token.append(ch)
        i += 1
    return result()


# --------------------------------------------------------------------------- dnspython-Text -> PowerDNS-Schreibweise
_SVCB_UNQUOTED_KEYS = ("mandatory", "alpn", "port", "ipv4hint", "ipv6hint")
_SVCB_PARAM_RE = re.compile(r'(?<=\s)(' + "|".join(_SVCB_UNQUOTED_KEYS) + r')="([^"\s;()]*)"(?=\s|$)')
_LOC_ALT_RE = re.compile(r"^(.*\s[NSns]\s.*\s[EWew])\s+(\S.*)$", re.S)
_LOC_DEFAULTS = ("1.00m", "10000.00m", "10.00m")  # Groesse, horizontale, vertikale Genauigkeit (RFC 1876)
# Anzahl Felder vor dem Hex-/Base64-Block: dnspython teilt ihn in Gruppen, PowerDNS will ihn am Stueck
_BLOB_FIELDS = {"TLSA": 3, "SMIMEA": 3, "SSHFP": 2, "DS": 3, "CDS": 3, "DNSKEY": 3, "CDNSKEY": 3, "CERT": 3,
                "OPENPGPKEY": 0}


def to_pdns_content(rtype: str, content: str) -> str:
    """dnspython-Darstellung (``rdata.to_text()``) in die Schreibweise bringen, die PowerDNS verlangt (F4).

    Ohne die Umschreibung lehnt PowerDNS in jeder Version ab (``Not in expected format``): HTTPS/SVCB-Parameter mit
    Anfuehrungszeichen, LOC ohne Groessenangaben, gruppierte Hex-/Base64-Bloecke. Andere Typen bleiben unveraendert.
    """
    t = (rtype or "").strip().upper()
    if t in SVCB_TYPES:
        return _SVCB_PARAM_RE.sub(lambda m: f"{m.group(1)}={m.group(2)}", content)
    if t == "LOC":
        m = _LOC_ALT_RE.match(content.strip())
        if not m:
            return content
        sizes = m.group(2).split()
        sizes += _LOC_DEFAULTS[len(sizes) - 1:]
        return f"{m.group(1)} {' '.join(sizes)}"
    if t in _BLOB_FIELDS:
        n = _BLOB_FIELDS[t]
        fields = content.split()
        if len(fields) > n + 1:
            return " ".join([*fields[:n], "".join(fields[n:])])
    return content


_KEY7_RE = re.compile(r'(?<=\s)key7(?==)')
_DOHPATH_RE = re.compile(r'(?<=\s)dohpath(?==)')


def needs_svcb_adaption(rtype: str, content: str) -> bool:
    return (rtype or "").strip().upper() in SVCB_TYPES and ("dohpath=" in content or "key7=" in content)


def adapt_svcb_params(rtype: str, content: str, version: Optional[tuple[int, int, int]]) -> str:
    """``dohpath``/``key7`` an die Server-Version anpassen (5.1 nimmt nur ``dohpath``, 4.9/5.0 nur ``key7``)."""
    if version is None or not needs_svcb_adaption(rtype, content):
        return content
    if version >= (5, 1, 0):
        return _KEY7_RE.sub("dohpath", content)
    return _DOHPATH_RE.sub("key7", content)
