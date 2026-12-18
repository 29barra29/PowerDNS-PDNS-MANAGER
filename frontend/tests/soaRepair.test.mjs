// Tests fuer die reinen Helfer von 3.0.1 WS301-D: zoneDetail/soaRepairModel.js (SOA-Hostmaster-Reparatur) und
// zoneDetail/nsec3RecommendModel.js (NSEC3 nach RFC 9276). `t` ist ein Fake, der Key und Parameter sichtbar macht.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

import {
    SOA_BULK_CHUNK, SOA_REASON_KEYS, SOA_RESULT_TONES, apexSoaState, chunkList, hostmasterFor, mergeBulkResults,
    soaBulkItems, soaCheckKey, soaNameKey, soaNeedsRepair, soaReasonKey, soaResultKey,
} from '../src/zoneDetail/soaRepairModel.js'
import {
    NSEC3_LEGACY_APPLY_KEY, NSEC3_LEGACY_HINT, NSEC3_LEGACY_HINT_KEY, isNsec3LegacyHint, nsec3LegacyHintText,
    recommendedNsec3Body, recommendedNsec3Param,
} from '../src/zoneDetail/nsec3RecommendModel.js'
import { HINT_KEYS, sortedHints } from '../src/zoneDetail/dnssecModel.js'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const SRC = path.resolve(HERE, '..', 'src')
const t = (key, params) => (params ? `${key}|${JSON.stringify(params)}` : key)

const Z = 'example.com.'
const rec = (name, type, content) => ({ name, type, content })
const WRONG = 'ns1.example.com. ns2.example.com. 2026100501 10800 3600 604800 3600'
const OK = 'ns1.example.com. hostmaster.example.com. 2026100501 10800 3600 604800 3600'

// ---------------------------------------------------------------------------------------------
// SOA-Hostmaster

test('soaNameKey/hostmasterFor: wie Backend (klein, Punkt am Ende normalisiert)', () => {
    assert.equal(soaNameKey(' NS2.Example.COM. '), 'ns2.example.com')
    assert.equal(soaNameKey(null), '')
    assert.equal(hostmasterFor('Example.COM'), 'hostmaster.example.com.')
    assert.equal(hostmasterFor('example.com.'), 'hostmaster.example.com.')
    assert.equal(hostmasterFor(''), '')
})

test('apexSoaState: SOA-Felder und Apex-NS, andere Namen ignoriert', () => {
    const records = [
        rec('www.example.com.', 'NS', 'ns9.example.net.'),
        rec('Example.COM.', 'soa', WRONG),
        rec('example.com.', 'NS', 'NS2.example.com.'),
        rec('example.com.', 'NS', 'ns1.example.com.'),
        rec('example.com.', 'A', '192.0.2.1'),
    ]
    assert.deepEqual(apexSoaState(records, Z), {
        mname: 'ns1.example.com.', rname: 'ns2.example.com.', ns: ['ns1.example.com', 'ns2.example.com'],
    })
    assert.deepEqual(apexSoaState([rec(Z, 'SOA', 'kaputt')], Z), { mname: null, rname: null, ns: [] })
    assert.deepEqual(apexSoaState(null, Z), { mname: null, rname: null, ns: [] })
})

test('soaCheckKey: null bei korrektem Hostmaster oder ohne SOA, sonst stabil ohne Serial', () => {
    assert.equal(soaCheckKey([rec(Z, 'SOA', OK)], Z), null)
    assert.equal(soaCheckKey([rec(Z, 'SOA', OK.replace('hostmaster.example.com.', 'HOSTMASTER.example.com'))], Z), null)
    assert.equal(soaCheckKey([], Z), null)
    const a = soaCheckKey([rec(Z, 'SOA', WRONG), rec(Z, 'NS', 'ns1.example.com.')], Z)
    assert.ok(a)
    // Serial-Erhoehung durch eine andere Record-Aenderung -> keine neue Pruefung
    const b = soaCheckKey([rec(Z, 'SOA', WRONG.replace('2026100501', '2026100502')), rec(Z, 'NS', 'ns1.example.com.')], Z)
    assert.equal(a, b)
    // NS-Aenderung bzw. eigene Mailbox -> neue Pruefung
    assert.notEqual(soaCheckKey([rec(Z, 'SOA', WRONG), rec(Z, 'NS', 'ns3.example.com.')], Z), a)
    assert.ok(soaCheckKey([rec(Z, 'SOA', 'ns1.example.com. admin.example.org. 1 2 3 4 5')], Z))
})

test('soaNeedsRepair und soaReasonKey', () => {
    const base = { ok: false, current_rname: 'ns2.example.com.', suggested_rname: 'hostmaster.example.com.' }
    for (const reason of Object.keys(SOA_REASON_KEYS)) assert.equal(soaNeedsRepair({ ...base, reason }), true)
    assert.equal(soaNeedsRepair({ ...base, ok: true, reason: null }), false)
    assert.equal(soaNeedsRepair({ ...base, reason: 'secondary_zone' }), false)
    assert.equal(soaNeedsRepair({ ...base, reason: 'rname_is_zone_ns', suggested_rname: null }), false)
    assert.equal(soaNeedsRepair(null), false)
    assert.equal(soaReasonKey('rname_is_mname'), 'soaRepair.reasonMname')
    assert.equal(soaReasonKey('unbekannt'), 'soaRepair.reasonGeneric')
})

test('soaBulkItems: nur schreibbare Treffer, mit gesehenem RNAME', () => {
    const items = soaBulkItems([
        { zone: 'a.example.', server: 'ns1', current_rname: 'ns2.example.com.', writable: true },
        { zone: 'b.example.', server: 'ns1', current_rname: 'ns1.example.com.', writable: false },
        { zone: 'c.example.', server: 'ns2', current_rname: '' },
        { zone: '', server: 'ns1' },
        null,
    ])
    assert.deepEqual(items, [
        { server: 'ns1', zone: 'a.example.', expected_rname: 'ns2.example.com.' },
        { server: 'ns2', zone: 'c.example.', expected_rname: undefined },
    ])
    // JSON ohne expected_rname, wenn unbekannt
    assert.equal(JSON.stringify(items[1]), '{"server":"ns2","zone":"c.example."}')
})

test('chunkList: Bloecke zu hoechstens 200 (Backend MAX_BULK_ZONES)', () => {
    assert.equal(SOA_BULK_CHUNK, 200)
    const list = Array.from({ length: 401 }, (_, i) => i)
    assert.deepEqual(chunkList(list).map((c) => c.length), [200, 200, 1])
    assert.deepEqual(chunkList([1, 2, 3], 2), [[1, 2], [3]])
    assert.deepEqual(chunkList([], 2), [])
    assert.deepEqual(chunkList([1, 2], 0), [[1, 2]])
})

test('mergeBulkResults: Zaehler und Zuordnung je Server/Zone', () => {
    const merged = mergeBulkResults([
        { results: [{ server: 'ns1', zone: 'a.example.', status: 'repaired' }, { server: 'ns1', zone: 'b.example.', status: 'error', message: 'x' }] },
        { results: [{ server: 'ns2', zone: 'C.example', status: 'unchanged' }, { server: 'ns2', zone: 'd.example.', status: 'komisch' }] },
        null,
    ])
    assert.equal(merged.repaired, 1)
    assert.equal(merged.unchanged, 1)
    assert.equal(merged.failed, 2)
    assert.equal(merged.byKey.get(soaResultKey('ns2', 'c.example.')).status, 'unchanged')
    assert.equal(merged.byKey.get(soaResultKey('ns1', 'b.example')).message, 'x')
    assert.deepEqual(Object.keys(SOA_RESULT_TONES), ['repaired', 'unchanged', 'error'])
})

// ---------------------------------------------------------------------------------------------
// NSEC3 nach RFC 9276

test('recommendedNsec3Body: 0 Iterationen, kein Salt, Opt-out/Narrow bleiben', () => {
    assert.deepEqual(recommendedNsec3Body({ mode: 'nsec3', iterations: 1, salt: 'ab', opt_out: false, narrow: false }), {
        nsec_mode: 'nsec3', nsec3_iterations: 0, nsec3_salt: '-', nsec3_optout: false, nsec3narrow: false,
    })
    const body = recommendedNsec3Body({ mode: 'nsec3', iterations: 5, salt: 'cafe', opt_out: true, narrow: true })
    assert.equal(body.nsec3_optout, true)
    assert.equal(body.nsec3narrow, true)
    assert.equal('bump_serial' in body, false) // Backend-Standard: Master/Producer Serial + NOTIFY
    assert.equal(recommendedNsec3Body(null).nsec3_optout, false)
    // Nsec3Update (Backend) hat extra="forbid": nur bekannte Felder
    const allowed = new Set(['nsec_mode', 'nsec3_iterations', 'nsec3_salt', 'nsec3_optout', 'nsec3narrow', 'bump_serial'])
    for (const k of Object.keys(body)) assert.ok(allowed.has(k), k)
})

test('recommendedNsec3Param und Hinweistext', () => {
    assert.equal(recommendedNsec3Param({ opt_out: false }), '1 0 0 -')
    assert.equal(recommendedNsec3Param({ opt_out: true }), '1 1 0 -')
    const hint = { code: NSEC3_LEGACY_HINT, level: 'info', params: { nsec3param: '1 0 1 ab', iterations: 1, salt: 'ab', recommended: '1 0 0 -' } }
    assert.equal(isNsec3LegacyHint(hint), true)
    assert.equal(isNsec3LegacyHint({ code: 'nsec3_salt' }), false)
    assert.equal(nsec3LegacyHintText(hint, t), `${NSEC3_LEGACY_HINT_KEY}|{"nsec3param":"1 0 1 ab","recommended":"1 0 0 -"}`)
    // Fallback aus dem Status, falls params fehlen
    assert.equal(
        nsec3LegacyHintText({ code: NSEC3_LEGACY_HINT }, t, { nsec3param: '1 1 3 ff', opt_out: true }),
        `${NSEC3_LEGACY_HINT_KEY}|{"nsec3param":"1 1 3 ff","recommended":"1 1 0 -"}`,
    )
    // im bestehenden Hinweis-Namensraum, HINT_KEYS bleibt unveraendert
    assert.ok(NSEC3_LEGACY_HINT_KEY.startsWith('dnssec.hint.'))
    assert.ok(NSEC3_LEGACY_APPLY_KEY.startsWith('dnssec.hint.'))
    assert.equal(Object.hasOwn(HINT_KEYS, NSEC3_LEGACY_HINT), false)
    // info-Stufe: nach Warnungen sortiert
    const sorted = sortedHints([hint, { code: 'nsec3_iterations_nonzero', level: 'warning', params: {} }])
    assert.deepEqual(sorted.map((h) => h.code), ['nsec3_iterations_nonzero', NSEC3_LEGACY_HINT])
})

// ---------------------------------------------------------------------------------------------
// Verdrahtung und Texte

const read = (rel) => fs.readFileSync(path.join(SRC, rel), 'utf8')

test('Banner im Records-Tab, Karte im DNS-Tab, Knopf nur mit canManage', () => {
    const tab = read('zoneDetail/tabs/10-records.tab.jsx')
    assert.match(tab, /import SoaHostmasterBanner from '\.\.\/SoaHostmasterBanner'/)
    assert.match(tab, /<SoaHostmasterBanner \/>/)
    const banner = read('zoneDetail/SoaHostmasterBanner.jsx')
    assert.match(banner, /canEdit \?/)
    assert.match(banner, /expectedRname: current\.current_rname/)
    const card = read('components/settings/dns-cards/30-soa-repair.card.jsx')
    assert.match(card, /export const card = \{ id: 'soa-repair', order: 30 \}/)
    const zoneCard = read('components/dnssec/ZoneDnssecCard.jsx')
    assert.match(zoneCard, /<DnssecHints hints=\{status\.hints\} nsec=\{status\.nsec\} canManage=\{canManage\} \/>/)
    const hints = read('components/dnssec/DnssecHints.jsx')
    assert.match(hints, /legacy && canManage/)
    assert.match(hints, /api\.updateNsec3\(server, zoneId, recommendedNsec3Body\(nsec\)\)/)
    assert.match(hints, /reload\(\{ peers: false \}\)/)
})

test('API-Modul: Pfade wie routers/soa_repair.py', () => {
    const src = read('api/soaRepair.js')
    for (const p of ['/soa-check`', '/soa-repair`', "'/zones/maintenance/soa-check'", "'/zones/maintenance/soa-repair'"]) {
        assert.ok(src.includes(p), p)
    }
    assert.match(src, /encodeURIComponent/)
})

test('Locale-Fragmente: alle Sprachen, gleiche Basis-Keys, Platzhalter wie en', () => {
    const dir = path.join(SRC, 'locales', 'fragments')
    const load = (lang) => {
        const file = path.join(dir, `ws301-d.${lang}.json`)
        // nach dem Merge durch den Integrator sind die Fragmente weg -> dann in der Locale-Datei pruefen
        if (!fs.existsSync(file)) return null
        return JSON.parse(fs.readFileSync(file, 'utf8')).set
    }
    const en = load('en')
    if (!en) return
    const base = (k) => k.replace(/_(one|few|other)$/, '')
    const vars = (v) => [...String(v).matchAll(/\{\{(\w+)\}\}/g)].map((m) => m[1]).filter((x) => x !== 'count').sort()
    const enBase = new Set(Object.keys(en).map(base))
    for (const k of Object.keys(en)) assert.ok(k.startsWith('soaRepair.') || k.startsWith('dnssec.hint.'), k)
    for (const lang of ['de', 'bs', 'hr', 'hu', 'sr']) {
        const set = load(lang)
        assert.ok(set, lang)
        assert.deepEqual(new Set(Object.keys(set).map(base)), enBase, lang)
        for (const [k, v] of Object.entries(set)) {
            const enKey = Object.hasOwn(en, k) ? k : `${base(k)}_other`
            assert.deepEqual(vars(v), vars(en[enKey]), `${lang} ${k}`)
            if (lang !== 'de') assert.notEqual(v, en[k], `${lang} ${k} nicht uebersetzt`)
        }
    }
    // Keys, die der Code nutzt, existieren
    for (const key of [...Object.values(SOA_REASON_KEYS), 'soaRepair.reasonGeneric', NSEC3_LEGACY_HINT_KEY, NSEC3_LEGACY_APPLY_KEY]) {
        assert.ok(enBase.has(key), key)
    }
})
