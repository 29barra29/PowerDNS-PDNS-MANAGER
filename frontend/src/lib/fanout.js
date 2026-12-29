// Auswertung von Fan-out-Ergebnissen (F8 §6.3.7, Plan B.5 [D4]), ohne React/i18n.
// Backend-Vertrag je Server: 'saved', 'deleted', 'skipped (zone not present)', 'skipped (read-only)',
// 'skipped (no matching content)', 'skipped (no changes needed)', 'skipped (not loaded: <grund>)', 'error: <text>'.
// Die Map steht entweder direkt in details oder unter details.fanout.

import { recordContentKey } from './dnsText.js'

const NOT_LOADED_RE = /^skipped \(not loaded(?::\s*(.*))?\)\s*$/i

export function fanoutMap(details) {
    if (!details || typeof details !== 'object') return {}
    const map = details.fanout && typeof details.fanout === 'object' ? details.fanout : details
    return map && typeof map === 'object' && !Array.isArray(map) ? map : {}
}

// Fehler: Werte, die mit 'error:' beginnen -> [{ server, message }]
export function fanoutErrors(details) {
    const out = []
    for (const [server, status] of Object.entries(fanoutMap(details))) {
        if (typeof status === 'string' && status.startsWith('error:')) {
            out.push({ server, message: status.slice('error:'.length).trim() })
        }
    }
    return out
}

// Warnungen: konfigurierte, aber nicht geladene Server ('skipped (not loaded: ...)') -> [{ server, reason }]
export function fanoutWarnings(details) {
    const out = []
    for (const [server, status] of Object.entries(fanoutMap(details))) {
        if (typeof status !== 'string') continue
        const m = NOT_LOADED_RE.exec(status.trim())
        if (m) out.push({ server, reason: (m[1] || '').trim() })
    }
    return out
}

// Nichts geaendert, weil der bisherige Wert dort nicht steht ('skipped (no matching content)') -> [server]
export function fanoutNoMatch(details) {
    return Object.entries(fanoutMap(details))
        .filter(([, status]) => typeof status === 'string' && status.trim() === 'skipped (no matching content)')
        .map(([server]) => server)
}

export const formatFanoutErrors = (list) => list.map((e) => `${e.server}: ${e.message}`).join(' · ')

export const formatFanoutWarnings = (list) => list.map((w) => (w.reason ? `${w.server}: ${w.reason}` : w.server)).join(' · ')

// Zusammenfassung fuer Banner: Fehler (rot) und Warnungen (gelb) getrennt.
export function fanoutSummary(details) {
    const errors = fanoutErrors(details)
    const warnings = fanoutWarnings(details)
    return { errors, warnings, hasErrors: errors.length > 0, hasWarnings: warnings.length > 0 }
}

// Vergleichsschluessel eines Werts ueber PowerDNS-Versionen hinweg: 5.1 schreibt "a\;b" als "a;b", aeltere
// Versionen lassen es stehen; "\195\188" und "ü" sind derselbe Text. \" und \\ behalten ihre Bedeutung.
function comparableContent(type, content) {
    return recordContentKey(type, content).replace(/\\(\d{3}|[\s\S])/g, (m, x) => (x.length === 3 || x === '"' || x === '\\' ? m : x))
}

/** Steht das RRset (Name, Typ) auf beiden Seiten mit denselben Werten? Reihenfolge und Schreibweise egal. */
export function sameRrset(recordsA, recordsB, { name, type } = {}) {
    const key = String(name ?? '').trim().toLowerCase().replace(/\.$/, '')
    const values = (records) => (records || [])
        .filter((r) => r?.type === type && String(r.name ?? '').toLowerCase().replace(/\.$/, '') === key)
        .map((r) => `${r.disabled ? 1 : 0}|${comparableContent(type, r.content)}`)
        .sort()
    const a = values(recordsA)
    const b = values(recordsB)
    return a.length === b.length && a.every((v, i) => v === b[i])
}
