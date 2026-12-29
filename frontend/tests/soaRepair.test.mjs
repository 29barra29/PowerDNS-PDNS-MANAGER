// Tests fuer die reinen Helfer von 3.0.1 WS301-D: zoneDetail/soaRepairModel.js (SOA-Hostmaster-Reparatur) und
// zoneDetail/nsec3RecommendModel.js (NSEC3 nach RFC 9276). `t` ist ein Fake, der Key und Parameter sichtbar macht.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

import {
    SOA_BULK_CHUNK, SOA_ERROR_INTERNAL_KEY, SOA_ERROR_KEYS, SOA_REASON_KEYS, SOA_RESULT_TONES, apexSoaState, chunkList,
    hostmasterFor, mergeBulkResults, mergeDone, soaBulkItems, soaBulkOutcomeUnknown, soaCheckKey, soaErrorText,
    soaNameKey, soaNeedsRepair, soaReasonKey, soaResultKey, splitByResult,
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

test('chunkList: Bloecke zu hoechstens 25 (Backend MAX_BULK_ZONES)', () => {
    assert.equal(SOA_BULK_CHUNK, 25)
    const list = Array.from({ length: 51 }, (_, i) => i)
    assert.deepEqual(chunkList(list).map((c) => c.length), [25, 25, 1])
    assert.deepEqual(chunkList([1, 2, 3], 2), [[1, 2], [3]])
    assert.deepEqual(chunkList([], 2), [])
    assert.deepEqual(chunkList([1, 2], 0), [[1, 2]])
})

test('Vertrag: SOA_BULK_CHUNK passt zu MAX_BULK_ZONES im Backend', () => {
    const svc = fs.readFileSync(path.join(SRC, '..', '..', 'backend', 'app', 'services', 'soa_repair.py'), 'utf8')
    const max = Number((svc.match(/^MAX_BULK_ZONES = (\d+)/m) || [])[1])
    assert.ok(max > 0, 'MAX_BULK_ZONES nicht gefunden')
    assert.ok(SOA_BULK_CHUNK <= max, `SOA_BULK_CHUNK ${SOA_BULK_CHUNK} > MAX_BULK_ZONES ${max}`)
})

test('mergeBulkResults: fruehere Ergebnisse bleiben in byKey, Zaehler nur fuer die neuen Antworten', () => {
    const first = mergeBulkResults([{ results: [{ server: 'ns1', zone: 'a.example.', status: 'repaired' }] }])
    const second = mergeBulkResults([{ results: [{ server: 'ns1', zone: 'b.example.', status: 'error', code: 'pdns_error' }] }], first.byKey)
    assert.equal(second.byKey.size, 2)
    assert.deepEqual([second.repaired, second.unchanged, second.failed], [0, 0, 1])
    assert.equal(first.byKey.size, 1) // Eingabe bleibt unveraendert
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

test('soaErrorText: Codes des Backends uebersetzt, Zone ohne Punkt, unbekannte Codes mit Backend-Text', () => {
    const ctx = { zone: 'example.com.', server: 'ns1' }
    assert.equal(soaErrorText({ code: 'soa_changed', message: 'Der SOA ... (deutsch)', status: 409 }, t, ctx),
        'soaRepair.errSoaChanged|{"zone":"example.com","server":"ns1"}')
    assert.equal(soaErrorText({ code: 'nothing_to_do', message: 'x' }, t, ctx), 'soaRepair.errNothingToDo|{"zone":"example.com","server":"ns1"}')
    // Sammel-Ergebnis: Zone/Server aus dem Eintrag
    assert.equal(soaErrorText({ zone: 'b.example.', server: 'ns2', status: 'error', code: 'secondary_zone', message: 'x', status_code: 400 }, t),
        'soaRepair.errSecondary|{"zone":"b.example","server":"ns2"}')
    assert.equal(soaErrorText({ code: 'soa_missing' }, t, ctx), soaErrorText({ code: 'soa_unreadable' }, t, ctx))
    // pdns_error: uebersetzter Satz plus Text von PowerDNS als Detail
    assert.equal(soaErrorText({ code: 'pdns_error', message: 'Zone not found' }, t, ctx),
        'soaRepair.errPdns|{"zone":"example.com","server":"ns1"} (Zone not found)')
    assert.equal(soaErrorText({ code: 'pdns_error', message: '' }, t, ctx), 'soaRepair.errPdns|{"zone":"example.com","server":"ns1"}')
    // ohne bekannten Code: Backend-Text; interner Fehler (500 ohne Code) uebersetzt
    assert.equal(soaErrorText({ code: 'neu_im_backend', message: 'Neue Meldung' }, t, ctx), 'Neue Meldung')
    // Code anderer Herkunft: Zone laesst sich nicht lesen (3.0.2)
    assert.equal(soaErrorText({ code: 'zone_record_unreadable', message: 'x', status: 502 }, t, ctx), 'zoneDetail.zoneUnreadable|{"server":"ns1"}')
    assert.equal(soaErrorText({ code: 'pdns_unreachable', message: 'Ergebnis unklar', status: 502 }, t, ctx), 'Ergebnis unklar')
    assert.equal(soaErrorText({ message: 'Keine Berechtigung', status: 403 }, t, ctx), 'Keine Berechtigung')
    assert.equal(soaErrorText({ message: 'Interner Fehler …', status_code: 500 }, t), SOA_ERROR_INTERNAL_KEY)
    assert.equal(soaErrorText({ code: 'constructor', message: 'm' }, t, ctx), 'm')
    assert.equal(soaErrorText(null, t), '')
})

test('Vertrag: jeder Fehlercode aus services/soa_repair.py hat einen Text', () => {
    const svc = fs.readFileSync(path.join(SRC, '..', '..', 'backend', 'app', 'services', 'soa_repair.py'), 'utf8')
    const codes = [...svc.matchAll(/^CODE_[A-Z_]+ = "([a-z_]+)"/gm)].map((m) => m[1])
    assert.ok(codes.length >= 8, `CODE_* nicht gefunden: ${codes}`)
    // SOA fehlt/unlesbar: repair_zone nutzt den reason-Code als Fehlercode
    for (const name of ['REASON_SOA_MISSING', 'REASON_SOA_UNREADABLE']) {
        const m = svc.match(new RegExp(`^${name} = "([a-z_]+)"`, 'm'))
        assert.ok(m, name)
        codes.push(m[1])
    }
    for (const code of codes) assert.ok(Object.hasOwn(SOA_ERROR_KEYS, code), `kein Text fuer ${code}`)
})

test('soaBulkOutcomeUnknown: Verbindung, Gateway, Timeout und 5xx = Ausgang unbekannt; 4xx = abgelehnt', () => {
    for (const err of [{ status: 0, network: true }, { status: 502 }, { status: 504 }, { status: 524 }, { status: 500 },
        { name: 'TimeoutError' }, new Error('x'), null]) {
        assert.equal(soaBulkOutcomeUnknown(err), true, JSON.stringify(err))
    }
    for (const status of [400, 401, 403, 408, 422, 429]) assert.equal(soaBulkOutcomeUnknown({ status }), false, String(status))
})

test('splitByResult/mergeDone: erledigte Zonen zaehlen nicht mehr, bleiben aber sichtbar', () => {
    const zones = [
        { server: 'ns1', zone: 'a.example.' }, { server: 'ns1', zone: 'b.example.' },
        { server: 'ns1', zone: 'c.example.' }, { server: 'ns2', zone: 'd.example.' },
    ]
    const { byKey } = mergeBulkResults([{ results: [
        { server: 'ns1', zone: 'a.example.', status: 'repaired' },
        { server: 'ns1', zone: 'b.example', status: 'unchanged' },
        { server: 'ns1', zone: 'c.example.', status: 'error', code: 'pdns_error' },
    ] }])
    const split = splitByResult(zones, byKey)
    assert.deepEqual(split.done.map((z) => z.zone), ['a.example.', 'b.example.'])
    assert.deepEqual(split.open.map((z) => z.zone), ['c.example.', 'd.example.']) // Fehler und ohne Ergebnis bleiben offen
    assert.deepEqual(splitByResult(zones, null).open.length, 4)
    // zweiter Lauf: keine Doppelten; eine frische Pruefung, die eine Zone weiter als falsch meldet, gewinnt
    const prev = [{ server: 'ns1', zone: 'a.example.' }]
    assert.deepEqual(mergeDone(prev, split.done).map((z) => z.zone), ['a.example.', 'b.example.'])
    assert.deepEqual(mergeDone(prev, split.done, [{ server: 'ns1', zone: 'B.example' }]).map((z) => z.zone), ['a.example.'])
    assert.deepEqual(mergeDone(null, null), [])
    // Sammel-Eintraege fuer den zweiten Klick: nur offene, schreibbare Zonen
    assert.deepEqual(soaBulkItems(split.open.map((z) => ({ ...z, current_rname: 'ns2.example.' }))).map((i) => i.zone),
        ['c.example.', 'd.example.'])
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
    assert.match(banner, /soaErrorText\(err, t, \{ zone: zoneKey, server \}\)/)
    assert.match(banner, /focusStatus\?\.\(\)/)
    const card = read('components/settings/dns-cards/30-soa-repair.card.jsx')
    assert.match(card, /export const card = \{ id: 'soa-repair', order: 30 \}/)
    assert.match(card, /soaErrorText\(res, t\)/)
    assert.match(card, /splitByResult\(openZones, merged\.byKey\)/)
    assert.match(card, /soaBulkOutcomeUnknown\(failure\.error\)/)
    assert.match(card, /t\('soaRepair\.bulkProgress'/)
    assert.match(card, /t\('soaRepair\.zonesChecked', \{ count:/)
    // Erfolgsmeldung der Zonenansicht: role="status" und Fokusziel
    const page = read('pages/ZoneDetailPage.jsx')
    assert.match(page, /ref=\{successRef\}\s+role="status"\s+tabIndex=\{-1\}/)
    assert.match(page, /focusStatus, statusFocusSeq/)
    const zoneCard = read('components/dnssec/ZoneDnssecCard.jsx')
    assert.match(zoneCard, /<DnssecHints hints=\{status\.hints\} nsec=\{status\.nsec\} canManage=\{canManage\} \/>/)
    const hints = read('components/dnssec/DnssecHints.jsx')
    assert.match(hints, /legacy && canManage/)
    assert.match(hints, /api\.updateNsec3\(server, zoneId, recommendedNsec3Body\(nsec\)\)/)
    assert.match(hints, /reload\(\{ peers: false \}\)/)
    assert.match(hints, /focusStatus\?\.\(\)/)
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

test('Locales (ws301-fxf): Fehler-, Fortschritts- und Plural-Texte in allen Sprachen, Version 2.2.0 bis 2.4.1', () => {
    const LANGS = ['de', 'en', 'bs', 'hr', 'hu', 'sr']
    const get = (obj, key) => key.split('.').reduce((o, k) => (o && typeof o === 'object' ? o[k] : undefined), obj)
    const value = (lang, key) => {
        for (const id of ['ws301-fxf', 'ws301-d']) {
            const file = path.join(SRC, 'locales', 'fragments', `${id}.${lang}.json`)
            const set = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, 'utf8')).set || {} : {}
            if (Object.hasOwn(set, key)) return set[key]
        }
        return get(JSON.parse(fs.readFileSync(path.join(SRC, 'locales', `${lang}.json`), 'utf8')), key)
    }
    const plural = { de: ['one', 'other'], en: ['one', 'other'], hu: ['one', 'other'], bs: ['one', 'few', 'other'], hr: ['one', 'few', 'other'], sr: ['one', 'few', 'other'] }
    const single = [...new Set(Object.values(SOA_ERROR_KEYS)), SOA_ERROR_INTERNAL_KEY, 'soaRepair.scanNone', 'soaRepair.scanRemainingNone',
        'soaRepair.bulkPartial', 'soaRepair.bulkRejected', 'soaRepair.rescanFailed', 'soaRepair.cardIntro', 'soaRepair.bannerExplain']
    const plurals = ['soaRepair.zonesChecked', 'soaRepair.scanFound', 'soaRepair.scanRemaining', 'soaRepair.bulkProgress', 'soaRepair.bulkUnknown']
    for (const lang of LANGS) {
        for (const key of single) assert.equal(typeof value(lang, key), 'string', `${lang}: ${key}`)
        for (const key of plurals) {
            for (const cat of plural[lang]) assert.equal(typeof value(lang, `${key}_${cat}`), 'string', `${lang}: ${key}_${cat}`)
        }
        // betroffene Versionen 2.2.0 bis 2.4.1 (nicht nur 2.4.1)
        assert.match(value(lang, 'soaRepair.cardIntro'), /2\.2\.0/, lang)
        assert.match(value(lang, 'soaRepair.bannerExplain'), /2\.2\.0/, lang)
        // "(N Zonen geprueft)" kommt als eigener Plural-Text in {{checked}}, nicht als Zahl
        assert.match(value(lang, 'soaRepair.scanFound_other'), /\(\{\{checked\}\}\)/, lang)
        assert.match(value(lang, 'soaRepair.zonesChecked_other'), /\{\{count\}\}/, lang)
        // Fortschritt "x von y"
        assert.match(value(lang, 'soaRepair.bulkProgress_other'), /\{\{done\}\}.*\{\{count\}\}/, lang)
    }
    assert.equal(value('de', 'soaRepair.zonesChecked_one'), '{{count}} Zone geprüft')
    assert.equal(value('en', 'soaRepair.zonesChecked_one'), '{{count}} zone checked')
    // bs/sr: Anfuehrungszeichen „…“ wie im Rest der Datei (kein ” als Schluss)
    for (const lang of ['bs', 'sr']) {
        for (const key of ['soaRepair.bannerExplain', ...Object.values(SOA_ERROR_KEYS)]) {
            assert.ok(!value(lang, key).includes('\u201d'), `${lang}: ${key} mit ”`)
        }
    }
})
