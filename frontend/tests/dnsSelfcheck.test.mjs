// WS301-C: DNS-Selbsttest im Systemstatus (lib/dnsSelfcheck.js) und Captcha-Stoerungen beim Login
// (lib/captchaError.js) – reine Helfer plus Vertrag mit dem Backend (Codes) und den Locale-Texten.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import {
    DNS_DEFAULT_NS_KEY, DNS_ERROR_KEYS, DNS_HINT_KEY, DNS_SUMMARY_KEYS, dnsStatusRow, purposeLabel,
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
        params: { list: 'challenges.cloudflare.com, smtp.example.com' }, tone: 'ok', failed: [], showHint: false,
        defaultNameservers: false,
    })
})

test('dnsStatusRow: skipped ist neutral, unknown eine Warnung', () => {
    const skipped = dnsStatusRow(status({ status: 'skipped', checked: [], failed: [] }))
    assert.equal(skipped.key, 'settings.monitoring.dns.skipped')
    assert.equal(skipped.tone, 'info')
    assert.equal(skipped.showHint, false)
    const unknown = dnsStatusRow(status({ status: 'unknown' }))
    assert.equal(unknown.key, 'settings.monitoring.dns.unknown')
    assert.equal(unknown.tone, 'warn')
    // unbekannter Status -> unknown (nie verschlucken)
    assert.equal(dnsStatusRow(status({ status: 'seltsam' })).state, 'unknown')
    assert.equal(dnsStatusRow(status({ status: '__proto__' })).state, 'unknown')
})

test('dnsStatusRow: error nennt die fehlgeschlagenen Hosts mit Grund, Hinweis und resolv.conf-Vermerk', () => {
    const row = dnsStatusRow(status({
        status: 'error',
        checked: [{ host: 'challenges.cloudflare.com', purposes: ['captcha'] }, { host: 'smtp.example.com', purposes: ['smtp'] }],
        failed: [
            { host: 'challenges.cloudflare.com', purposes: ['captcha'], code: 'temporary', error: 'Temporary failure in name resolution' },
            { host: 'dc1.example.com', purposes: ['ldap', 'smtp'], code: 'not_found', error: 'Name or service not known' },
            { host: 'idp.example.net', purposes: ['oidc'], code: 'timeout', error: '' },
            { host: 'x.example.com', purposes: ['neu'], code: 'constructor' },
            { purposes: ['smtp'], code: 'temporary' }, // ohne Host -> ignoriert
        ],
        resolv_conf_default_ns: true,
    }))
    assert.equal(row.tone, 'error')
    assert.equal(row.key, 'settings.monitoring.dns.error')
    assert.equal(row.params.list, 'challenges.cloudflare.com, dc1.example.com, idp.example.net, x.example.com')
    assert.deepEqual(row.failed, [
        { host: 'challenges.cloudflare.com', purposes: 'Captcha', errorKey: DNS_ERROR_KEYS.temporary,
            error: 'Temporary failure in name resolution' },
        { host: 'dc1.example.com', purposes: 'LDAP, SMTP', errorKey: DNS_ERROR_KEYS.not_found, error: 'Name or service not known' },
        { host: 'idp.example.net', purposes: 'OIDC', errorKey: DNS_ERROR_KEYS.timeout, error: '' },
        { host: 'x.example.com', purposes: 'neu', errorKey: DNS_ERROR_KEYS.error, error: '' },
    ])
    assert.equal(row.showHint, true)
    assert.equal(row.defaultNameservers, true)
    // resolv.conf-Vermerk nur zusammen mit einem Fehler
    assert.equal(dnsStatusRow(status({ status: 'ok', checked: [], resolv_conf_default_ns: true })).defaultNameservers, false)
})

test('purposeLabel: Fachbegriffe, unbekannte Werte roh', () => {
    assert.equal(purposeLabel(['captcha', 'smtp', 'oidc', 'ldap']), 'Captcha, SMTP, OIDC, LDAP')
    assert.equal(purposeLabel(null), '')
    assert.equal(purposeLabel(['toString']), 'toString')
})

test('captchaErrorKey: nur Stoerungs-Codes des Backends, sonst null', () => {
    assert.equal(captchaErrorKey({ code: 'captcha_unreachable' }), 'auth.captchaUnreachable')
    assert.equal(captchaErrorKey({ code: 'captcha_timeout' }), 'auth.captchaUnreachableTimeout')
    for (const code of ['captcha_provider_error', 'captcha_invalid_response', 'captcha_error']) {
        assert.equal(captchaErrorKey({ code }), 'auth.captchaUnreachableError')
    }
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

test('Locales: alle verwendeten Keys existieren in allen Sprachen (Locale-Datei oder Fragment ws301-c)', () => {
    const keys = [
        ...Object.values(DNS_SUMMARY_KEYS), ...Object.values(DNS_ERROR_KEYS), DNS_HINT_KEY, DNS_DEFAULT_NS_KEY,
        ...Object.values(CAPTCHA_ERROR_KEYS),
    ]
    const get = (obj, key) => key.split('.').reduce((o, k) => (o && typeof o === 'object' ? o[k] : undefined), obj)
    for (const lang of LANGS) {
        const base = JSON.parse(fs.readFileSync(path.join(HERE, `../src/locales/${lang}.json`), 'utf-8'))
        const fragPath = path.join(HERE, `../src/locales/fragments/ws301-c.${lang}.json`)
        const frag = fs.existsSync(fragPath) ? JSON.parse(fs.readFileSync(fragPath, 'utf-8')).set || {} : {}
        for (const key of keys) {
            const value = Object.hasOwn(frag, key) ? frag[key] : get(base, key)
            assert.equal(typeof value, 'string', `${lang}: ${key} fehlt`)
            assert.ok(value.trim().length > 0, `${lang}: ${key} leer`)
        }
    }
})
