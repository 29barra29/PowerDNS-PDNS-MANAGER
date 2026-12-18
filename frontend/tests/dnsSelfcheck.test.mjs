// WS301-C: DNS-Selbsttest im Systemstatus (lib/dnsSelfcheck.js) und Captcha-Stoerungen beim Login
// (lib/captchaError.js) – reine Helfer plus Vertrag mit dem Backend (Codes) und den Locale-Texten.
// 3.0.1-Nacharbeit (ws301-fxf): Hinweise je Ursache (Neustart nur bei gestoertem Resolver), eigener Text fuer
// captcha_error.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import {
    DNS_DEFAULT_NS_KEY, DNS_ERROR_KEYS, DNS_HINT_KEY, DNS_HINT_NOT_FOUND_KEY, DNS_HINT_OTHER_KEY, DNS_SUMMARY_KEYS,
    dnsHints, dnsStatusRow, purposeLabel,
} from '../src/lib/dnsSelfcheck.js'
import { CAPTCHA_ERROR_KEYS, captchaErrorKey } from '../src/lib/captchaError.js'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const LANGS = ['de', 'en', 'bs', 'hr', 'hu', 'sr']

const status = (dns) => ({ ok: true, background: { enabled: false, tasks: {} }, dns })

test('dnsStatusRow: ohne dns-Feld (aelteres Backend) -> null', () => {
    assert.equal(dnsStatusRow(null), null)
    assert.equal(dnsStatusRow({}), null)
    assert.equal(dnsStatusRow(status(null)), null)
    assert.equal(dnsStatusRow(status('kaputt')), null)
})

test('dnsStatusRow: ok listet die geprueften Hosts, kein Hinweis', () => {
    const row = dnsStatusRow(status({
        status: 'ok', checked: [{ host: 'challenges.cloudflare.com', purposes: ['captcha'] },
            { host: 'smtp.example.com', purposes: ['smtp', 'ldap'] }], failed: [], checked_at: '2026-12-18T10:00:00+00:00',
        resolv_conf_default_ns: false,
    }))
    assert.deepEqual(row, {
        id: 'dns', state: 'ok', key: 'settings.monitoring.dns.ok',
        params: { list: 'challenges.cloudflare.com, smtp.example.com' }, tone: 'ok', failed: [], hints: [],
    })
})

test('dnsStatusRow: skipped ist neutral, unknown eine Warnung', () => {
    const skipped = dnsStatusRow(status({ status: 'skipped', checked: [], failed: [] }))
    assert.equal(skipped.key, 'settings.monitoring.dns.skipped')
    assert.equal(skipped.tone, 'info')
    assert.deepEqual(skipped.hints, [])
    const unknown = dnsStatusRow(status({ status: 'unknown' }))
    assert.equal(unknown.key, 'settings.monitoring.dns.unknown')
    assert.equal(unknown.tone, 'warn')
    // unbekannter Status -> unknown (nie verschlucken)
    assert.equal(dnsStatusRow(status({ status: 'seltsam' })).state, 'unknown')
    assert.equal(dnsStatusRow(status({ status: '__proto__' })).state, 'unknown')
})

const hintKeys = (row) => row.hints.map((h) => h.key)

test('dnsStatusRow: error nennt die Hosts mit uebersetztem Grund; Rohtext nur bei sonstigen Fehlern', () => {
    const row = dnsStatusRow(status({
        status: 'error',
        checked: [{ host: 'challenges.cloudflare.com', purposes: ['captcha'] }, { host: 'smtp.example.com', purposes: ['smtp'] }],
        failed: [
            { host: 'challenges.cloudflare.com', purposes: ['captcha'], code: 'temporary', error: 'Temporary failure in name resolution' },
            { host: 'dc1.example.com', purposes: ['ldap', 'smtp'], code: 'not_found', error: 'Name or service not known' },
            { host: 'idp.example.net', purposes: ['oidc'], code: 'timeout', error: 'keine Antwort innerhalb von 3 s' },
            { host: 'x.example.com', purposes: ['neu'], code: 'constructor', error: ' OSError: kaputt ' },
            { purposes: ['smtp'], code: 'temporary' }, // ohne Host -> ignoriert
        ],
        resolv_conf_default_ns: true,
    }))
    assert.equal(row.tone, 'error')
    assert.equal(row.key, 'settings.monitoring.dns.error')
    assert.equal(row.params.list, 'challenges.cloudflare.com, dc1.example.com, idp.example.net, x.example.com')
    assert.deepEqual(row.failed, [
        { host: 'challenges.cloudflare.com', purposes: 'Captcha', code: 'temporary', errorKey: DNS_ERROR_KEYS.temporary, detail: '' },
        { host: 'dc1.example.com', purposes: 'LDAP, SMTP', code: 'not_found', errorKey: DNS_ERROR_KEYS.not_found, detail: '' },
        { host: 'idp.example.net', purposes: 'OIDC', code: 'timeout', errorKey: DNS_ERROR_KEYS.timeout, detail: '' },
        { host: 'x.example.com', purposes: 'neu', code: 'error', errorKey: DNS_ERROR_KEYS.error, detail: 'OSError: kaputt' },
    ])
    // resolv.conf-Vermerk, Neustart-Hinweis (Resolver gestoert) und Hostnamen-Hinweis fuer den nicht gefundenen Namen
    assert.deepEqual(row.hints, [
        { key: DNS_DEFAULT_NS_KEY, tone: 'warn' },
        { key: DNS_HINT_KEY, tone: 'info' },
        { key: DNS_HINT_NOT_FOUND_KEY, params: { services: 'LDAP, SMTP' }, tone: 'info' },
    ])
    // resolv.conf-Vermerk nur zusammen mit einem Fehler
    assert.deepEqual(dnsStatusRow(status({ status: 'ok', checked: [], resolv_conf_default_ns: true })).hints, [])
})

test('dnsStatusRow: nur "Name nicht gefunden" -> kein Neustart-Hinweis, sondern Hostnamen pruefen (mit Dienst)', () => {
    const row = dnsStatusRow(status({
        status: 'error',
        checked: [{ host: 'smtp.exmaple.com', purposes: ['smtp'] }, { host: 'challenges.cloudflare.com', purposes: ['captcha'] }],
        failed: [
            { host: 'smtp.exmaple.com', purposes: ['smtp'], code: 'not_found', error: 'Name or service not known' },
            { host: 'ldap.exmaple.com', purposes: ['ldap', 'smtp'], code: 'not_found', error: 'No address associated with hostname' },
        ],
        resolv_conf_default_ns: false,
    }))
    assert.deepEqual(hintKeys(row), [DNS_HINT_NOT_FOUND_KEY])
    assert.deepEqual(row.hints[0].params, { services: 'SMTP, LDAP' })
    assert.ok(!hintKeys(row).includes(DNS_HINT_KEY))
    assert.deepEqual(row.failed.map((f) => f.detail), ['', ''])
})

test('dnsStatusRow: Neustart-Hinweis bei temporaerem Fehler, Zeitueberschreitung oder Docker-Ersatz-Nameservern', () => {
    const one = (code, extra = {}) => dnsStatusRow(status({
        status: 'error', checked: [{ host: 'smtp.example.com', purposes: ['smtp'] }],
        failed: [{ host: 'smtp.example.com', purposes: ['smtp'], code, error: 'x' }], ...extra,
    }))
    assert.deepEqual(hintKeys(one('temporary')), [DNS_HINT_KEY])
    assert.deepEqual(hintKeys(one('timeout')), [DNS_HINT_KEY])
    // "Name nicht gefunden" unter Docker-Ersatz-Nameservern: Resolver-Problem wahrscheinlich -> beide Hinweise
    assert.deepEqual(hintKeys(one('not_found', { resolv_conf_default_ns: true })), [DNS_DEFAULT_NS_KEY, DNS_HINT_KEY, DNS_HINT_NOT_FOUND_KEY])
    // sonstiger Fehler: allgemeiner Hinweis + Rohtext als Detail, kein Neustart-Hinweis
    const other = one('error')
    assert.deepEqual(hintKeys(other), [DNS_HINT_OTHER_KEY])
    assert.equal(other.failed[0].detail, 'x')
    assert.deepEqual(hintKeys(one('error', { failed: [
        { host: 'a.example.com', purposes: ['smtp'], code: 'error', error: 'x' },
        { host: 'b.example.com', purposes: ['oidc'], code: 'temporary', error: 'y' },
    ] })), [DNS_HINT_KEY])
})

test('dnsHints: direkt aufrufbar, robust gegen Muell', () => {
    assert.deepEqual(dnsHints(null), [])
    assert.deepEqual(dnsHints([null, 'x']), [])
    assert.deepEqual(dnsHints([], true).map((h) => h.key), [DNS_DEFAULT_NS_KEY, DNS_HINT_KEY])
    assert.deepEqual(dnsHints([{ code: 'not_found', purposes: ['captcha'] }]), [
        { key: DNS_HINT_NOT_FOUND_KEY, params: { services: 'Captcha' }, tone: 'info' },
    ])
})

test('purposeLabel: Fachbegriffe, unbekannte Werte roh', () => {
    assert.equal(purposeLabel(['captcha', 'smtp', 'oidc', 'ldap']), 'Captcha, SMTP, OIDC, LDAP')
    assert.equal(purposeLabel(null), '')
    assert.equal(purposeLabel(['toString']), 'toString')
})

test('captchaErrorKey: nur Stoerungs-Codes des Backends, sonst null', () => {
    assert.equal(captchaErrorKey({ code: 'captcha_unreachable' }), 'auth.captchaUnreachable')
    assert.equal(captchaErrorKey({ code: 'captcha_timeout' }), 'auth.captchaUnreachableTimeout')
    for (const code of ['captcha_provider_error', 'captcha_invalid_response']) {
        assert.equal(captchaErrorKey({ code }), 'auth.captchaUnreachableError')
    }
    // unerwarteter Fehler bei der Pruefung im Backend: keine Stoerung des Anbieters -> eigener Text
    assert.equal(captchaErrorKey({ code: 'captcha_error' }), 'auth.captchaCheckFailed')
    assert.equal(captchaErrorKey(new Error('Captcha-Token fehlt')), null)
    assert.equal(captchaErrorKey({ code: 'reauth_required' }), null)
    assert.equal(captchaErrorKey({ code: 'constructor' }), null)
    assert.equal(captchaErrorKey(null), null)
})

test('Vertrag: jeder Stoerungs-Code aus services/captcha.py und jeder DNS-Fehlercode hat einen Text', () => {
    const captchaPy = fs.readFileSync(path.join(HERE, '../../backend/app/services/captcha.py'), 'utf-8')
    const block = captchaPy.slice(captchaPy.indexOf('UNAVAILABLE_CODES = frozenset('))
    const names = [...block.slice(0, block.indexOf('\n')).matchAll(/CODE_[A-Z_]+/g)].map((m) => m[0])
    assert.ok(names.length >= 5, `UNAVAILABLE_CODES nicht gefunden: ${names}`)
    for (const name of names) {
        const m = captchaPy.match(new RegExp(`^${name} = "([a-z_]+)"`, 'm'))
        assert.ok(m, `${name} nicht gefunden`)
        assert.ok(Object.hasOwn(CAPTCHA_ERROR_KEYS, m[1]), `kein Text fuer ${m[1]}`)
    }
    const dnsPy = fs.readFileSync(path.join(HERE, '../../backend/app/services/dns_selfcheck.py'), 'utf-8')
    const errCodes = [...dnsPy.matchAll(/^ERR_[A-Z_]+ = "([a-z_]+)"/gm)].map((m) => m[1])
    assert.deepEqual(errCodes.sort(), Object.keys(DNS_ERROR_KEYS).sort())
    const states = [...dnsPy.matchAll(/^STATUS_[A-Z_]+ = "([a-z_]+)"/gm)].map((m) => m[1])
    assert.deepEqual(states.sort(), Object.keys(DNS_SUMMARY_KEYS).sort())
})

// Wert eines Keys nach dem Merge: Fragmente (ws301-fxf vor ws301-c) vor der Locale-Datei
const FRAGMENTS = ['ws301-fxf', 'ws301-c']
const get = (obj, key) => key.split('.').reduce((o, k) => (o && typeof o === 'object' ? o[k] : undefined), obj)
function localeValue(lang, key) {
    for (const id of FRAGMENTS) {
        const fragPath = path.join(HERE, `../src/locales/fragments/${id}.${lang}.json`)
        const frag = fs.existsSync(fragPath) ? JSON.parse(fs.readFileSync(fragPath, 'utf-8')).set || {} : {}
        if (Object.hasOwn(frag, key)) return frag[key]
    }
    return get(JSON.parse(fs.readFileSync(path.join(HERE, `../src/locales/${lang}.json`), 'utf-8')), key)
}

test('Locales: alle verwendeten Keys existieren in allen Sprachen (Locale-Datei oder Fragment)', () => {
    const keys = [
        ...Object.values(DNS_SUMMARY_KEYS), ...Object.values(DNS_ERROR_KEYS), DNS_HINT_KEY, DNS_DEFAULT_NS_KEY,
        DNS_HINT_NOT_FOUND_KEY, DNS_HINT_OTHER_KEY, ...Object.values(CAPTCHA_ERROR_KEYS),
    ]
    for (const lang of LANGS) {
        for (const key of keys) {
            const value = localeValue(lang, key)
            assert.equal(typeof value, 'string', `${lang}: ${key} fehlt`)
            assert.ok(value.trim().length > 0, `${lang}: ${key} leer`)
        }
        // Hostnamen-Hinweis nennt den Dienst, der Neustart-Hinweis den Container-Befehl
        assert.match(localeValue(lang, DNS_HINT_NOT_FOUND_KEY), /\{\{services\}\}/, lang)
        assert.match(localeValue(lang, DNS_HINT_KEY), /docker restart/, lang)
        assert.doesNotMatch(localeValue(lang, DNS_HINT_NOT_FOUND_KEY), /docker restart/, lang)
        // captcha_error hat einen eigenen Text, nicht den der Anbieter-Stoerung
        assert.notEqual(localeValue(lang, 'auth.captchaCheckFailed'), localeValue(lang, 'auth.captchaUnreachableError'), lang)
    }
})
