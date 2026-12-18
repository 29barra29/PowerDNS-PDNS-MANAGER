"""Route-Policy WS301-D (3.0.1): SOA-Hostmaster pruefen/reparieren (``routers/soa_repair.py``).

Zonen-Routen wie der Record-Editor (``zone``: get_current_user + assert_zone_access, Panel-Tokens mit Scope);
Uebersicht und Sammel-Reparatur ``admin`` (Token nur mit ``allow_admin``), die Sammel-Reparatur prueft je Zone
zusaetzlich den Token-Scope (``assert_token_scope``, F14 5.6).
"""

A = "/api/v1"
ZP = "{server_name}/{zone_id:path}"

ROUTE_POLICY = {
    ("GET", f"{A}/zones/{ZP}/soa-check"): "zone",
    ("POST", f"{A}/zones/{ZP}/soa-repair"): "zone",
    ("GET", f"{A}/zones/maintenance/soa-check"): "admin",
    ("POST", f"{A}/zones/maintenance/soa-repair"): "admin",
}

TOKEN_SCOPE_REQUIRED = {
    ("POST", f"{A}/zones/maintenance/soa-repair"),
}
