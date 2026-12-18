// SOA-Hostmaster-Reparatur (3.0.1, WS301-D): reine Helfer ohne React/i18n-Import (per `node --test` ladbar,
// frontend/tests/soaRepair.test.mjs). Backend: routers/soa_repair.py (Pruefung/Reparatur, Admin-Uebersicht).
//
// Genutzt von zoneDetail/SoaHostmasterBanner.jsx (Banner im Records-Tab) und der Einstellungskarte
// components/settings/dns-cards/30-soa-repair.card.jsx (Admin: alle Zonen pruefen und reparieren).

// reason-Codes des Backends -> i18n-Keys (statisch, damit der Locale-Check die Keys findet)
export const SOA_REASON_KEYS = Object.freeze({
    rname_is_mname: 'soaRepair.reasonMname',
    rname_is_zone_ns: 'soaRepair.reasonZoneNs',
    rname_is_configured_ns: 'soaRepair.reasonConfiguredNs',
})

// Obergrenze je Sammel-Request (Backend: MAX_BULK_ZONES)
export const SOA_BULK_CHUNK = 200

export const SOA_RESULT_TONES = Object.freeze({ repaired: 'success', unchanged: 'neutral', error: 'danger' })

/** i18n-Key zum Grund; unbekannte Gruende -> allgemeiner Text. */
export function soaReasonKey(reason) {
    return SOA_REASON_KEYS[reason] || 'soaRepair.reasonGeneric'
}

/** DNS-Name zum Vergleichen: getrimmt, klein, ohne Punkte am Ende. */
export function soaNameKey(name) {
    return String(name ?? '').trim().toLowerCase().replace(/\.+$/, '')
}

/** Vorschlag wie im Backend (routers/zones.hostmaster_rname): hostmaster.<zone>. */
export function hostmasterFor(zone) {
    const z = soaNameKey(zone)
    return z ? `hostmaster.${z}.` : ''
}

/** SOA-Felder und Apex-NS aus den Records der Zonenansicht ({ name, type, content }). */
export function apexSoaState(records, zoneKey) {
    const apex = soaNameKey(zoneKey)
    let mname = null
    let rname = null
    const ns = []
    for (const r of records || []) {
        if (!r || soaNameKey(r.name) !== apex) continue
        const type = String(r.type || '').toUpperCase()
        if (type === 'SOA' && rname === null) {
            const parts = String(r.content || '').trim().split(/\s+/)
            if (parts.length === 7) {
                mname = parts[0]
                rname = parts[1]
            }
        } else if (type === 'NS') {
            ns.push(soaNameKey(r.content))
        }
    }
    return { mname, rname, ns: ns.sort() }
}

/**
 * Schluessel fuer die Pruefung im Banner: aendert er sich (MNAME, RNAME, Apex-NS), wird neu geprueft. Der Serial geht
 * bewusst nicht ein (jede Record-Aenderung erhoeht ihn). `null` = keine Pruefung noetig: das RNAME ist bereits
 * hostmaster.<zone>. (das Backend meldet dann immer ok) bzw. kein lesbarer SOA in den Records.
 */
export function soaCheckKey(records, zoneKey) {
    const { mname, rname, ns } = apexSoaState(records, zoneKey)
    if (!rname) return null
    if (soaNameKey(rname) === soaNameKey(hostmasterFor(zoneKey))) return null
    return JSON.stringify([soaNameKey(mname), soaNameKey(rname), ns])
}

/** Zeigt die Antwort von GET …/soa-check einen reparierbaren Fehler? */
export function soaNeedsRepair(check) {
    return !!check && check.ok === false && !!check.suggested_rname && Object.hasOwn(SOA_REASON_KEYS, check.reason)
}

/** Body-Eintraege fuer POST /zones/maintenance/soa-repair: nur schreibbare Treffer, mit dem gesehenen RNAME. */
export function soaBulkItems(issues) {
    return (issues || [])
        .filter((i) => i && i.writable !== false && i.server && i.zone)
        .map((i) => ({ server: String(i.server), zone: String(i.zone), expected_rname: i.current_rname || undefined }))
}

/** Liste in Bloecke zu hoechstens `size` Eintraegen (sequenzielle Sammel-Requests). */
export function chunkList(list, size = SOA_BULK_CHUNK) {
    const out = []
    const n = Math.max(1, Number(size) || SOA_BULK_CHUNK)
    for (let i = 0; i < (list || []).length; i += n) out.push(list.slice(i, i + n))
    return out
}

export function soaResultKey(server, zone) {
    return `${server}\n${soaNameKey(zone)}`
}

/** Ergebnisse mehrerer Sammel-Antworten zusammenfuehren: { byKey: Map, repaired, unchanged, failed }. */
export function mergeBulkResults(responses) {
    const byKey = new Map()
    let repaired = 0
    let unchanged = 0
    let failed = 0
    for (const res of responses || []) {
        for (const r of res?.results || []) {
            byKey.set(soaResultKey(r.server, r.zone), r)
            if (r.status === 'repaired') repaired += 1
            else if (r.status === 'unchanged') unchanged += 1
            else failed += 1
        }
    }
    return { byKey, repaired, unchanged, failed }
}
