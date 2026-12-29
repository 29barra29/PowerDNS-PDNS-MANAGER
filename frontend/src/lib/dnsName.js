// Namen im DNS: Umlaute (Punycode) und Normalisierung relativ zu einer Zone, ohne React/i18n.

const IDN_NAME_RE = /^[\p{L}\p{M}\p{N}._-]+$/u
const ASCII_NAME_RE = /^[a-z0-9._-]+$/

/**
 * Name mit Umlauten als Punycode ("müller.example" -> "xn--mller-kva.example"); Punkt am Ende bleibt.
 * null, wenn der Name nur aus ASCII besteht oder sich nicht umwandeln laesst. Nutzt den URL-Parser des Browsers
 * (IDNA/UTS 46), dadurch ohne eigene Bibliothek.
 */
export function toPunycode(name) {
    const full = String(name ?? '').trim()
    const wildcard = full.startsWith('*.') ? '*.' : ''
    const s = full.slice(wildcard.length)
    if (!/[^a-z0-9._-]/i.test(s) || !IDN_NAME_RE.test(s)) return null
    try {
        const host = new URL(`http://${s}/`).hostname
        return ASCII_NAME_RE.test(host) && host.includes('xn--') ? `${wildcard}${host}` : null
    } catch {
        return null
    }
}

// Normalisierung von Record-Namen relativ zu einer Zone (F8 §6.3.7).
// Rueckgabe: { fqdn } (immer mit abschliessendem Punkt, klein geschrieben) oder
// { error: 'whitespace' | 'nonAscii' (dazu suggestion) | 'emptyLabel' | 'labelTooLong' | 'tooLong' | 'outsideZone' }.
export function normalizeRecordName(input, zoneName) {
    const zone = String(zoneName ?? '').trim().toLowerCase().replace(/\.$/, '')
    let n = String(input ?? '').trim()
    if (n === '' || n === '@') return { fqdn: `${zone}.` }
    if (/\s/.test(n)) return { error: 'whitespace' }
    // Umlaute: PowerDNS nimmt nur ASCII an; der Vorschlag steht im Hinweis (3.0.2)
    const suggestion = toPunycode(n)
    if (suggestion) return { error: 'nonAscii', suggestion }
    const absolute = n.endsWith('.')
    n = n.replace(/\.$/, '').toLowerCase()
    let fqdn
    if (n === zone || n.endsWith(`.${zone}`)) fqdn = n
    else if (absolute) return { error: 'outsideZone' }
    else fqdn = `${n}.${zone}`
    const labels = fqdn.split('.')
    if (labels.some((l) => l === '')) return { error: 'emptyLabel' }
    if (labels.some((l) => l.length > 63)) return { error: 'labelTooLong' }
    if (fqdn.length > 253) return { error: 'tooLong' }
    return { fqdn: `${fqdn}.` }
}

// Relativer Anzeigename: Apex -> '@', sonst der Teil vor der Zone (ohne Punkt am Ende).
export function relativeRecordName(fqdn, zoneName) {
    const zone = String(zoneName ?? '').trim().toLowerCase().replace(/\.$/, '')
    const name = String(fqdn ?? '').trim().toLowerCase().replace(/\.$/, '')
    if (name === zone) return '@'
    if (zone && name.endsWith(`.${zone}`)) return name.slice(0, -(zone.length + 1))
    return name
}
