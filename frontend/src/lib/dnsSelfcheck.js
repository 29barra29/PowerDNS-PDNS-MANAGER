// Anzeige des DNS-Selbsttests im Systemstatus (3.0.1; Backend: services/dns_selfcheck.py, Feld `dns` von
// GET /settings/monitoring/status). Rein (kein React, kein i18n-Import), getestet in tests/dnsSelfcheck.test.mjs.
//
// dns = { status: 'ok'|'error'|'skipped'|'unknown', checked: [{ host, purposes }],
//         failed: [{ host, purposes, code: 'temporary'|'not_found'|'timeout'|'error', error }],
//         checked_at, resolv_conf_default_ns }
//
// Hinweise je Ursache (nicht jeder Fehler ist der Boot-Wettlauf von Docker):
// - Resolver gestoert (temporary/timeout bzw. resolv.conf mit Docker-Ersatz-Nameservern): Neustart des
//   Backend-Containers hilft (DNS_HINT_KEY, mit Verweis auf INSTALL.md).
// - Name existiert nicht (not_found, EAI_NONAME/EAI_NODATA): Hostnamen in den Einstellungen des Dienstes pruefen –
//   ein Neustart hilft hier nicht (DNS_HINT_NOT_FOUND_KEY).
// - sonstiger Fehler: Fehlermeldung des Backends als Detail und allgemeiner Hinweis (DNS_HINT_OTHER_KEY).
// Den rohen Fehlertext des Backends zeigt die Zeile nur, wenn er mehr sagt als der uebersetzte Grund (Code `error`).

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
export const DNS_HINT_NOT_FOUND_KEY = 'settings.monitoring.dns.hintNotFound'
export const DNS_HINT_OTHER_KEY = 'settings.monitoring.dns.hintOther'
export const DNS_DEFAULT_NS_KEY = 'settings.monitoring.dns.defaultNameservers'

// Codes, bei denen der Resolver selbst gestoert ist (Neustart des Containers hilft typischerweise)
const RESOLVER_CODES = new Set(['temporary', 'timeout'])

// Fachbegriffe, in allen Sprachen gleich (keine Uebersetzung noetig)
const PURPOSE_LABELS = Object.freeze({ captcha: 'Captcha', smtp: 'SMTP', oidc: 'OIDC', ldap: 'LDAP' })
const TONES = Object.freeze({ ok: 'ok', error: 'error', skipped: 'info', unknown: 'warn' })

const own = (obj, key) => typeof key === 'string' && Object.hasOwn(obj, key)
const list = (v) => (Array.isArray(v) ? v : [])

export function purposeLabel(purposes) {
    return list(purposes).map((p) => (own(PURPOSE_LABELS, p) ? PURPOSE_LABELS[p] : String(p))).join(', ')
}

// Dienste mehrerer Hosts ohne Doppelte, in der Reihenfolge des ersten Auftretens (purposes = Rohwerte des Backends)
function servicesOf(entries) {
    const seen = []
    for (const e of entries) for (const p of list(e.purposes)) if (!seen.includes(p)) seen.push(p)
    return purposeLabel(seen)
}

/**
 * Hinweise zur Abhilfe: [{ key, params?, tone }] in fester Reihenfolge (resolv.conf-Vermerk, Resolver gestoert,
 * Name nicht gefunden, sonstiger Fehler). `failed` = Eintraege des Backends ({ code, purposes }).
 */
export function dnsHints(failed, defaultNameservers = false) {
    const hints = []
    const entries = list(failed).filter((f) => f && typeof f === 'object')
    if (!entries.length && !defaultNameservers) return hints
    const resolver = defaultNameservers || entries.some((f) => RESOLVER_CODES.has(f.code))
    if (defaultNameservers) hints.push({ key: DNS_DEFAULT_NS_KEY, tone: 'warn' })
    if (resolver) hints.push({ key: DNS_HINT_KEY, tone: 'info' })
    const notFound = entries.filter((f) => f.code === 'not_found')
    if (notFound.length) hints.push({ key: DNS_HINT_NOT_FOUND_KEY, params: { services: servicesOf(notFound) }, tone: 'info' })
    if (!resolver && entries.some((f) => !own(DNS_ERROR_KEYS, f.code) || f.code === 'error')) {
        hints.push({ key: DNS_HINT_OTHER_KEY, tone: 'info' })
    }
    return hints
}

// Zeile fuer die Statuskarte: { id, state, key, params, tone, failed: [{ host, purposes, code, errorKey, detail }],
// hints: [{ key, params?, tone }] } oder null (aeltere Backends ohne `dns`).
export function dnsStatusRow(status) {
    const dns = status?.dns
    if (!dns || typeof dns !== 'object') return null
    const state = own(DNS_SUMMARY_KEYS, dns.status) ? dns.status : 'unknown'
    const checked = list(dns.checked).filter((h) => h && typeof h.host === 'string')
    const raw = state === 'error'
        ? list(dns.failed)
            .filter((f) => f && typeof f.host === 'string')
            .map((f) => ({ ...f, code: own(DNS_ERROR_KEYS, f.code) ? f.code : 'error' }))
        : []
    const failed = raw.map((f) => ({
        host: f.host,
        purposes: purposeLabel(f.purposes),
        code: f.code,
        errorKey: DNS_ERROR_KEYS[f.code],
        // Rohtext nur, wenn der uebersetzte Grund nichts Genaueres sagt (strerror bzw. Timeout-Text sind redundant)
        detail: f.code === 'error' && typeof f.error === 'string' ? f.error.trim() : '',
    }))
    const defaultNameservers = state === 'error' && dns.resolv_conf_default_ns === true
    const hosts = (state === 'error' ? failed : checked).map((h) => h.host)
    return {
        id: 'dns',
        state,
        key: DNS_SUMMARY_KEYS[state],
        params: { list: hosts.join(', ') },
        tone: TONES[state],
        failed,
        hints: state === 'error' ? dnsHints(raw, defaultNameservers) : [],
    }
}
