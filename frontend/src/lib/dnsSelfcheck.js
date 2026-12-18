// Anzeige des DNS-Selbsttests im Systemstatus (3.0.1; Backend: services/dns_selfcheck.py, Feld `dns` von
// GET /settings/monitoring/status). Rein (kein React, kein i18n-Import), getestet in tests/dnsSelfcheck.test.mjs.
//
// dns = { status: 'ok'|'error'|'skipped'|'unknown', checked: [{ host, purposes }],
//         failed: [{ host, purposes, code: 'temporary'|'not_found'|'timeout'|'error', error }],
//         checked_at, resolv_conf_default_ns }

export const DNS_SUMMARY_KEYS = Object.freeze({
    ok: 'settings.monitoring.dns.ok',
    error: 'settings.monitoring.dns.error',
    skipped: 'settings.monitoring.dns.skipped',
    unknown: 'settings.monitoring.dns.unknown',
})

export const DNS_ERROR_KEYS = Object.freeze({
    temporary: 'settings.monitoring.dns.errTemporary',
    not_found: 'settings.monitoring.dns.errNotFound',
    timeout: 'settings.monitoring.dns.errTimeout',
    error: 'settings.monitoring.dns.errOther',
})

export const DNS_HINT_KEY = 'settings.monitoring.dns.hint'
export const DNS_DEFAULT_NS_KEY = 'settings.monitoring.dns.defaultNameservers'

// Fachbegriffe, in allen Sprachen gleich (keine Uebersetzung noetig)
const PURPOSE_LABELS = Object.freeze({ captcha: 'Captcha', smtp: 'SMTP', oidc: 'OIDC', ldap: 'LDAP' })
const TONES = Object.freeze({ ok: 'ok', error: 'error', skipped: 'info', unknown: 'warn' })

const own = (obj, key) => typeof key === 'string' && Object.hasOwn(obj, key)
const list = (v) => (Array.isArray(v) ? v : [])

export function purposeLabel(purposes) {
    return list(purposes).map((p) => (own(PURPOSE_LABELS, p) ? PURPOSE_LABELS[p] : String(p))).join(', ')
}

// Zeile fuer die Statuskarte: { id, state, key, params, tone, failed: [{ host, purposes, errorKey, error }],
// showHint, defaultNameservers } oder null (aeltere Backends ohne `dns`).
export function dnsStatusRow(status) {
    const dns = status?.dns
    if (!dns || typeof dns !== 'object') return null
    const state = own(DNS_SUMMARY_KEYS, dns.status) ? dns.status : 'unknown'
    const checked = list(dns.checked).filter((h) => h && typeof h.host === 'string')
    const failed = list(dns.failed)
        .filter((f) => f && typeof f.host === 'string')
        .map((f) => ({
            host: f.host,
            purposes: purposeLabel(f.purposes),
            errorKey: own(DNS_ERROR_KEYS, f.code) ? DNS_ERROR_KEYS[f.code] : DNS_ERROR_KEYS.error,
            error: typeof f.error === 'string' ? f.error : '',
        }))
    const hosts = (state === 'error' ? failed : checked).map((h) => h.host)
    return {
        id: 'dns',
        state,
        key: DNS_SUMMARY_KEYS[state],
        params: { list: hosts.join(', ') },
        tone: TONES[state],
        failed: state === 'error' ? failed : [],
        showHint: state === 'error',
        defaultNameservers: state === 'error' && dns.resolv_conf_default_ns === true,
    }
}
