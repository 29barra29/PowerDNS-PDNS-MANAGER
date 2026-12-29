"""Schreibweise von Record-Inhalten (``services/pdns_content.py``) gegen die Aufzeichnungen von 4.9, 5.0 und 5.1."""
import json
from pathlib import Path

import pytest

from fakes import pdns_content_rules as rules
from app.services.pdns_content import (
    TXT_CHUNK_MAX,
    _txt_strings,
    adapt_svcb_params,
    encode_content,
    lossy_name_escape,
    to_pdns_content,
    txt_key,
)
from app.services.rrsets import canonical_content, content_key, find_value

Z = "example.com."
ROUNDTRIP = json.loads((Path(__file__).parent / "fixtures" / "pdns_roundtrip_302.json").read_text("utf-8"))
VERSIONS = [tuple(int(x) for x in v.split(".")) for v in ROUNDTRIP["_meta"]["versions"]]
CASES = ROUNDTRIP["cases"]


# --------------------------------------------------------------------------- Kodierung
@pytest.mark.parametrize("rtype,content,expected", [
    ("TXT", '"Grüße"', '"Gr\\195\\188\\195\\159e"'),
    ("TXT", '"€ und 😀"', '"\\226\\130\\172 und \\240\\159\\152\\128"'),
    ("TXT", '"a\tb\nc\x7f"', '"a\\009b\\010c\\127"'),
    # vorhandene Maskierungen bleiben, wie sie sind
    ("TXT", '"B\\195\\188ro ü"', '"B\\195\\188ro \\195\\188"'),
    ("TXT", '"\\\\195 ü"', '"\\\\195 \\195\\188"'),          # maskierter Backslash vor Ziffern ist kein \DDD
    ("TXT", '"\\"ü\\""', '"\\"\\195\\188\\""'),
    ("TXT", '"x\\ü"', '"x\\195\\188"'),                      # unnoetig maskierter Umlaut
    ("SPF", '"v=spf1 ü"', '"v=spf1 \\195\\188"'),
    ("CAA", '0 iodef "mailto:büro@example.com"', '0 iodef "mailto:b\\195\\188ro@example.com"'),
    ("HINFO", '"ü" "x"', '"\\195\\188" "x"'),
    ("NAPTR", '100 10 "u" "E2U+sip" "!^.*$!sip:ü@example.com!" .',
     '100 10 "u" "E2U+sip" "!^.*$!sip:\\195\\188@example.com!" .'),
    # unveraendert: ASCII, LUA, Text ausserhalb von Quotes
    ("TXT", '"\\; \\195 x"', '"\\; \\195 x"'),
    ("LUA", 'TXT "return \'ü\'"', 'TXT "return \'ü\'"'),
    ("CNAME", "münchen.example.com.", "münchen.example.com."),
    ("TXT", '"offen ü', '"offen \\195\\188'),
])
def test_encode_content(rtype, content, expected):
    assert encode_content(rtype, content) == expected
    assert encode_content(rtype, expected) == expected  # wiederholtes Schreiben aendert nichts mehr


@pytest.mark.parametrize("text", ["ü" * 127, "ü" * 128, "ü" * 300, "a" + "ü" * 300, "😀" * 100, "x" * 254 + "ü"])
def test_encoded_chunks_stay_below_256_bytes(text):
    out = encode_content("TXT", f'"{text}"')
    assert max(len(s) for s in _txt_strings(out)) <= TXT_CHUNK_MAX
    assert b"".join(_txt_strings(out)) == text.encode()
    for piece in _txt_strings(out):
        piece.decode()  # nie mitten in einem Zeichen geteilt
    assert content_key("TXT", out, Z) == content_key("TXT", f'"{text}"', Z)


def test_ascii_chunks_are_not_resplit():
    long = '"' + "a" * 300 + '" "b"'
    assert encode_content("TXT", long) == long  # PowerDNS teilt selbst; hier aendert sich nichts


# 5.1 lehnt sie mit klarer Meldung ab: Klammer in einem Namen, ``\\300`` (kein Byte) in einer Zeichenkette
REFUSED_BY_51 = {"x-cname-paren", "x-txt-bs300"}


STORED_BY_49 = [c for c in CASES if c["result"]["4.9.21"]["status"] == 204 and c["type"] != "SOA"
                and c["id"] not in REFUSED_BY_51]


@pytest.mark.parametrize("case", STORED_BY_49, ids=lambda c: c["id"])
def test_recorded_values_survive_encoding(case):
    """Jeder Wert, den 4.9 gespeichert hat, laesst sich kodiert auf 5.1 zurueckschreiben – ausser maskierten Namen."""
    for stored in case["result"]["4.9.21"]["stored"]:
        rtype = case["type"]
        out = adapt_svcb_params(rtype, encode_content(rtype, stored), (5, 1, 8))
        if lossy_name_escape(rtype, out):
            continue
        if rules.ill_formed(rtype, stored):
            continue  # liefert 5.1 gar nicht aus (test_pdns5_servers.py)
        new = rules.store(rtype, out, (5, 1, 8))
        assert content_key(rtype, new, Z) == content_key(rtype, stored, Z)


# --------------------------------------------------------------------------- Vergleich
@pytest.mark.parametrize("rtype,a,b", [
    ("TXT", '"Büro"', '"B\\195\\188ro"'),
    ("TXT", '"a\\;b"', '"a;b"'),
    ("TXT", '"\\097"', '"a"'),
    ("TXT", '"a\tb"', '"a\\009b"'),
    ("AAAA", "2001:DB8:0:0:0:0:0:1", "2001:db8::1"),
    ("HTTPS", '1 . alpn="h2,h3" port="443"', "1 . alpn=h2,h3 port=443"),
    ("SVCB", '1 a.example.com. alpn=h2 key7="/q{?dns}"', '1 a.example.com. alpn=h2 dohpath="/q{?dns}"'),
    ("CAA", '0 iodef "mailto:ü@example.com"', '0 iodef "mailto:\\195\\188@example.com"'),
    ("TXT", '"' + "a" * 300 + '"', '"' + "a" * 255 + '" "' + "a" * 45 + '"'),
])
def test_content_key_joins_spellings(rtype, a, b):
    assert content_key(rtype, a, Z) == content_key(rtype, b, Z)
    assert find_value([{"content": b}], rtype, a, Z) == 0


def test_content_key_keeps_real_differences():
    assert content_key("TXT", '"a" "b"', Z) != content_key("TXT", '"a b"', Z)
    assert content_key("TXT", '"ü"', Z) != content_key("TXT", '"ue"', Z)
    assert content_key("CNAME", "a\\.b.example.com.", Z) != content_key("CNAME", "a.b.example.com.", Z)


def test_find_value_prefers_exact_spelling():
    records = [{"content": '"a\\;b"'}, {"content": '"a;b"'}]
    assert find_value(records, "TXT", '"a;b"', Z) == 1
    assert find_value(records, "TXT", '"x"', Z) is None


# --------------------------------------------------------------------------- Namen, HTTPS/SVCB, LOC, Hex-Bloecke
@pytest.mark.parametrize("rtype,content,expected", [
    ("CNAME", "a\\.b.example.com.", "a\\.b.example.com."),
    ("SOA", "ns1.example.com. max\\.muster.example.com. 1 2 3 4 5", "max\\.muster.example.com."),
    ("PTR", "Drucker\\032Flur._ipp._tcp.example.com.", "Drucker\\032Flur._ipp._tcp.example.com."),
    ("MX", "10 a\\046b.example.com.", "a\\046b.example.com."),
    ("CNAME", "a\\_b.example.com.", None),
    ("CNAME", "a.b.example.com.", None),
    ("TXT", '"a\\.b"', None),
    ("NAPTR", '100 10 "u" "E2U" "!^\\.$!x!" .', None),
    ("NAPTR", '100 10 "" "" "" a\\.b.example.com.', "a\\.b.example.com."),
])
def test_lossy_name_escape(rtype, content, expected):
    assert lossy_name_escape(rtype, content) == expected


@pytest.mark.parametrize("rtype,content,expected", [
    ("HTTPS", "1 . alpn=h2,h3 port=443 ipv4hint=192.0.2.1", "1 . alpn=h2,h3 port=443 ipv4hint=192.0.2.1"),
    ("LOC", "50 7 30.0 N 8 40 50.0 E 10m", "50 7 30.000 N 8 40 50.000 E 10.00m 1.00m 10000.00m 10.00m"),
    ("TLSA", "3 1 1 " + "ab" * 32, "3 1 1 " + "ab" * 32),
    ("SSHFP", "4 2 " + "AB" * 32, "4 2 " + "ab" * 32),
])
def test_text_editor_values_in_powerdns_spelling(rtype, content, expected):
    out = to_pdns_content(rtype, canonical_content(rtype, content, Z))
    assert out == expected
    for v in VERSIONS:
        assert rules.store(rtype, out, v)


def test_adapt_svcb_params():
    new, old = '1 a. alpn=h2 dohpath="/q"', '1 a. alpn=h2 key7="/q"'
    assert adapt_svcb_params("SVCB", new, (4, 9, 21)) == old and adapt_svcb_params("SVCB", old, (5, 1, 8)) == new
    assert adapt_svcb_params("SVCB", new, None) == new and adapt_svcb_params("TXT", '"dohpath=x"', (4, 9, 0)) == '"dohpath=x"'


def test_txt_key_rejects_broken_values():
    for bad in ('"\\300"', '"\\1b"', '"offen', ""):
        with pytest.raises(ValueError):
            txt_key(bad)
