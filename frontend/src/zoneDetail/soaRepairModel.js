// SOA-Hostmaster-Reparatur (3.0.1, WS301-D): reine Helfer ohne React/i18n-Import (per `node --test` ladbar,
// frontend/tests/soaRepair.test.mjs). Backend: routers/soa_repair.py (Pruefung/Reparatur, Admin-Uebersicht).
// Hintergrund: PDNS Manager 2.2.0 bis 2.4.1 hat beim Anlegen einer Zone mit mehreren Nameservern den zweiten als
// Hostmaster (SOA-RNAME) eingetragen; 3.0.0 korrigiert das nur fuer neue Zonen.
//
// Genutzt von zoneDetail/SoaHostmasterBanner.jsx (Banner im Records-Tab) und der Einstellungskarte
// components/settings/dns-cards/30-soa-repair.card.jsx (Admin: alle Zonen pruefen und reparieren).

import { apiErrorText } from '../lib/apiErrorText.js'

// reason-Codes des Backends -> i18n-Keys (statisch, damit der Locale-Check die Keys findet)
export const SOA_REASON_KEYS = Object.freeze({
    rname_is_mname: 'soaRepair.reasonMname',
    rname_is_zone_ns: 'soaRepair.reasonZoneNs',
    rname_is_configured_ns: 'soaRepair.reasonConfiguredNs',
})

// Zonen je Sammel-Request (Backend: MAX_BULK_ZONES = 25). Klein genug, dass ein Request auch bei langsamen
// PowerDNS-Servern unter den ueblichen Proxy-Timeouts bleibt; die Karte zeigt den Fortschritt je Block.
export const SOA_BULK_CHUNK = 25

// Fehlercodes des Backends (services/soa_repair.py, SoaRepairError.code bzw. results[].code) -> i18n-Keys.
// Parameter: zone, server. Unbekannte Codes zeigen die Meldung des Backends.
export const SOA_ERROR_KEYS = Object.freeze({
    nothing_to_do: 'soaRepair.errNothingToDo',
    soa_changed: 'soaRepair.errSoaChanged',
    secondary_zone: 'soaRepair.errSecondary',
    soa_missing: 'soaRepair.errSoaUnreadable',
    soa_unreadable: 'soaRepair.errSoaUnreadable',
    server_unknown: 'soaRepair.errServerUnknown',
    server_not_loaded: 'soaRepair.errServerNotLoaded',
    read_only: 'soaRepair.errReadOnly',
    zone_missing: 'soaRepair.errZoneMissing',
    pdns_error: 'soaRepair.errPdns',
})
// Codes, deren Backend-Meldung zusaetzliche Information traegt (Text von PowerDNS) -> als Detail anhaengen
const SOA_ERROR_WITH_DETAIL = new Set(['pdns_error'])
export const SOA_ERROR_INTERNAL_KEY = 'soaRepair.errInternal'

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

/**
 * Ergebnisse mehrerer Sammel-Antworten zusammenfuehren: { byKey: Map, repaired, unchanged, failed }. `prevByKey`
 * (optional) = Ergebnisse frueherer Laeufe, die in byKey erhalten bleiben (die Zaehler gelten nur fuer `responses`).
 */
export function mergeBulkResults(responses, prevByKey = null) {
    const byKey = new Map(prevByKey || [])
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

/**
 * Uebersetzte Fehlermeldung zu einem Fehler der Reparatur: `err` ist ein Fehler aus api.js ({ code, message,
 * status }) oder ein Eintrag aus results[] der Sammel-Antwort ({ code, message, status_code, zone, server }).
 * `ctx` = { zone, server } (Banner: Zone der Ansicht). Unbekannter Code -> Meldung des Backends; ohne Code mit
 * Status 500 -> interner Fehler.
 */
export function soaErrorText(err, t, ctx = {}) {
    const code = typeof err?.code === 'string' ? err.code : ''
    const message = typeof err?.message === 'string' ? err.message.trim() : ''
    const zone = String(err?.zone || ctx.zone || '').replace(/\.$/, '')
    const server = String(err?.server || ctx.server || '')
    if (Object.hasOwn(SOA_ERROR_KEYS, code)) {
        const text = t(SOA_ERROR_KEYS[code], { zone, server })
        return SOA_ERROR_WITH_DETAIL.has(code) && message ? `${text} (${message})` : text
    }
    const status = Number(err?.status_code ?? err?.status)
    if (!code && status === 500) return t(SOA_ERROR_INTERNAL_KEY)
    // Codes, die nicht zur Reparatur gehoeren (z. B. zone_record_unreadable beim Lesen der Zone)
    return message ? apiErrorText({ code, message, server, status, payload: err?.payload }, t) : message
}

/**
 * Ist der Ausgang eines Sammel-Requests unbekannt? Bei Verbindungsabbruch, Gateway-Fehler (502/504/524 …),
 * Zeitueberschreitung oder 5xx kann das Backend Zonen bereits repariert haben, auch ohne Antwort. Nur ein 4xx
 * (abgelehnt vor der Verarbeitung) gilt als "nichts geaendert".
 */
export function soaBulkOutcomeUnknown(err) {
    const status = Number(err?.status)
    return !(status >= 400 && status < 500)
}

/** Zonen nach Ergebnis trennen: erledigt (repariert/bereits korrekt) und offen (ohne Ergebnis oder Fehler). */
export function splitByResult(zones, byKey) {
    const open = []
    const done = []
    for (const z of zones || []) {
        const r = byKey?.get?.(soaResultKey(z.server, z.zone))
        if (r && (r.status === 'repaired' || r.status === 'unchanged')) done.push(z)
        else open.push(z)
    }
    return { open, done }
}

/**
 * Erledigte Zonen fuer die Anzeige zusammenfuehren (Ergebnis bleibt sichtbar): bisherige plus neue, ohne Doppelte
 * und ohne Zonen, die eine frische Pruefung (`openZones`) weiterhin als falsch meldet.
 */
export function mergeDone(prevDone, newDone, openZones = []) {
    const open = new Set((openZones || []).map((z) => soaResultKey(z.server, z.zone)))
    const out = []
    const seen = new Set()
    for (const z of [...(prevDone || []), ...(newDone || [])]) {
        const key = soaResultKey(z.server, z.zone)
        if (seen.has(key) || open.has(key)) continue
        seen.add(key)
        out.push(z)
    }
    return out
}
