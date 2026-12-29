"""Der Versions-Nachbau in ``fakes.pdns`` gegen die Aufzeichnungen echter PowerDNS-Server (3.0.2)."""
import json
from pathlib import Path

import pytest

from fakes import pdns_content_rules as rules

ROUNDTRIP = json.loads((Path(__file__).parent / "fixtures" / "pdns_roundtrip_302.json").read_text("utf-8"))
VERSIONS = ROUNDTRIP["_meta"]["versions"]
CASES = {c["id"]: c for c in ROUNDTRIP["cases"]}


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("case_id", sorted(CASES))
def test_rules_match_recordings(case_id, version):
    case = CASES[case_id]
    recorded = case["result"][version]
    v = tuple(int(x) for x in version.split("."))
    contents = [c.replace("{serial}", "1") for c in case["send"]]
    try:
        stored = sorted({rules.store(case["type"], c, v) for c in contents})
        ok = len(stored) == len(contents)  # Doppelte lehnt PowerDNS ab
    except rules.Refused:
        stored, ok = None, False
    assert ok is (recorded["status"] == 204), recorded
    if ok and case["type"] != "SOA":  # Serial vergibt der Server
        assert stored == sorted(recorded["stored"])
    if ok and case["type"] == "SOA":
        assert [c.split()[:2] for c in stored] == [c.split()[:2] for c in recorded["stored"]]


def test_ill_formed_records_match_recordings():
    for text in ROUNDTRIP["ill_formed"].values():
        content = text.split(" of '", 1)[1][:-1]
        rtype = "NAPTR" if content.startswith("100 ") else "TXT"
        assert rules.ill_formed(rtype, content)
    assert not rules.ill_formed("TXT", r'"B\195\188ro \; \" \\1"') and not rules.ill_formed("LUA", r'A "\1"')
