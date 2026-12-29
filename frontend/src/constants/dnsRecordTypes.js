/**
 * Alle Record-Typen, die das Backend (PowerDNS) erlaubt – für Dropdowns (Zone, Vorlagen).
 * Reihenfolge: häufig zuerst, dann alphabetisch / DNSSEC / Spezial.
 * Muss zu `ALLOWED_RECORD_TYPES` in backend/app/schemas/dns.py passen (Sync-Test: tests/luaRecord.test.mjs und
 * backend/tests/test_lua_records.py). LUA (F15) steht direkt nach ALIAS.
 */
export const ALL_RECORD_TYPE_KEYS = [
    'SOA',
    'NS',
    'A',
    'AAAA',
    'CNAME',
    'ALIAS',
    'LUA',
    'DNAME',
    'MX',
    'TXT',
    'SPF',
    'SRV',
    'HTTPS',
    'SVCB',
    'CAA',
    'PTR',
    'TLSA',
    'SSHFP',
    'LOC',
    'NAPTR',
    'DS',
    'DNSKEY',
    'NSEC',
    'NSEC3',
    'NSEC3PARAM',
    'RRSIG',
    'OPENPGPKEY',
]

// Erkennbar ausgedachte Werte in gueltiger Laenge (SHA-256 als Hex, Base32hex, Base64)
const HEX_SHA256 = '0123456789abcdef'.repeat(4)
const BASE64_KEY = 'AwEAAaz/tAm8yTn4Mfeh5eyI96WSVexTBAvkMgJzkKTOiW1vkIbzxeF3'

/**
 * Platzhalter der Vorlagen-Zeile (Ziel-Feld). Jeder Wert ist ein vollstaendiges Beispiel, das PowerDNS so annimmt
 * (3.0.2 an 4.9 und 5.1 geprueft); MX ohne Prioritaet, dafuer gibt es ein eigenes Feld.
 */
export const TEMPLATE_CONTENT_PLACEHOLDERS = {
    A: '192.0.2.10',
    AAAA: '2001:db8::1',
    CNAME: 'example.com.',
    ALIAS: 'target.example.com.',
    LUA: 'A "ifportup(443, {\'192.0.2.1\', \'192.0.2.2\'})"',
    DNAME: 'other.example.',
    MX: 'mail.example.com.',
    TXT: 'v=spf1 include:_spf.example.com ~all',
    SPF: 'v=spf1 a mx ~all',
    NS: 'ns1.example.com.',
    SRV: '10 5 443 server.example.com.',
    HTTPS: '1 pool.example.net. alpn=h2',
    SVCB: '1 pool.example.net. port=443',
    CAA: '0 issue "letsencrypt.org"',
    PTR: 'host.example.com.',
    TLSA: `3 1 1 ${HEX_SHA256}`,
    SSHFP: `4 2 ${HEX_SHA256}`,
    LOC: '50 7 30.000 N 8 40 50.000 E 10.00m 1.00m 10000.00m 10.00m',
    NAPTR: '100 10 "S" "SIP+D2U" "" _sip._udp.example.com.',
    DS: `12345 13 2 ${HEX_SHA256}`,
    DNSKEY: `257 3 13 ${BASE64_KEY}`,
    NSEC: 'next.example.com. A RRSIG NSEC',
    NSEC3: '1 0 0 - 0123456789abcdefghijklmnopqrstuv A RRSIG',
    NSEC3PARAM: '1 0 0 -',
    RRSIG: `A 13 2 3600 20300101000000 20291201000000 12345 example.com. ${BASE64_KEY}`,
    OPENPGPKEY: 'mQENBFVHm5sBCADQ',
    SOA: 'ns1.example.com. hostmaster.example.com. 1 10800 3600 604800 3600',
}
