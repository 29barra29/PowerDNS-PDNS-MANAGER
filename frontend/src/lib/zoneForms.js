// Hilfen fuer die Dialoge "Neue Zone" und "Zone importieren" (3.0.2), ohne React/i18n-Import, per `node --test`
// pruefbar (tests/zoneForms.test.mjs). `t` kommt vom Aufrufer.
import { apiErrorText, resultErrors, serverErrorText } from './apiErrorText.js'
import { normalizeRecordName, toPunycode } from './dnsName.js'
import { fanoutErrors } from './fanout.js'
import { NAME_ERROR_KEYS } from './recordContent.js'
import { templateRecordContent } from '../zoneDetail/recordTypes.js'

/** Nameserver fuer die API: getrimmt, klein, mit Punkt am Ende; leere Eintraege entfallen (F8-G01). */
export function normalizeNameservers(list) {
    return (list || [])
        .map((n) => String(n || '').trim().toLowerCase())
        .filter(Boolean)
        .map((n) => (n.endsWith('.') ? n : `${n}.`))
}

/** Eingabefeld "Nameserver (kommagetrennt)" -> Liste fuer die API; leer ist erlaubt (NS-Records in der Datei). */
export function splitNameservers(text) {
    return normalizeNameservers(String(text ?? '').split(/[\s,;]+/))
}

/** Zonenname mit Umlauten als Punycode, sonst unveraendert ("müller.example" -> "xn--mller-kva.example"). */
export function asciiZoneName(name) {
    return toPunycode(name) || name
}

/**
 * Antwort von POST /zones/import auswerten: { imported, existing, failed, ok }
 *   imported: Server mit neu angelegter Zone; existing: Server, die sie schon hatten; failed: [{ server, message }]
 *   ok: mindestens ein Server hat importiert und keiner ist gescheitert. Der Zusatz "(rectify fehlgeschlagen)" zaehlt
 *   nicht als Fehler (aeltere PowerDNS-Versionen lehnen rectify bei unsignierten Zonen ab).
 */
export function importOutcome(details) {
    const entries = Object.entries(details && typeof details === 'object' ? details : {})
    const startsWith = (prefix) => entries.filter(([, v]) => String(v).startsWith(prefix)).map(([server]) => server)
    const imported = startsWith('imported')
    const failed = resultErrors(details)
    return { imported, existing: startsWith('synced'), failed, ok: imported.length > 0 && failed.length === 0 }
}

/** Meldung, wenn der Import nicht vollstaendig geklappt hat ('' = alles in Ordnung). */
export function importProblemText(outcome, zone, t) {
    if (outcome.ok) return ''
    if (!outcome.failed.length) return t('zones.importNothing', { zone })
    const lines = outcome.failed.map((e) => `${e.server}: ${serverErrorText(e.server, e.message, t)}`)
    const done = [...outcome.imported, ...outcome.existing]
    const title = done.length ? t('zones.importPartial', { servers: done.join(', ') }) : t('zones.importFailed')
    return [title, ...lines].join('\n')
}

/**
 * Vorlagen-Eintraege einer neuen Zone anlegen. `create(body)` legt einen Eintrag an (POST /records/…).
 * Liefert die Eintraege, die fehlen, mit Grund: ["www A: …", "@ TXT (ns2): …"].
 */
export async function createTemplateRecords({ template, zone, create, t }) {
    const failed = []
    for (const rec of template?.records || []) {
        const label = `${rec.name || '@'} ${rec.type}`
        const name = normalizeRecordName(rec.name, zone)
        if (name.error) {
            failed.push(`${label}: ${t(NAME_ERROR_KEYS[name.error], { zone, suggestion: name.suggestion })}`)
            continue
        }
        try {
            const res = await create({
                name: name.fqdn,
                type: rec.type,
                ttl: rec.ttl || template.default_ttl || 3600,
                records: [{ content: templateRecordContent(rec, zone), disabled: false }],
            })
            for (const e of fanoutErrors(res?.details)) {
                failed.push(`${label} (${e.server}): ${serverErrorText(e.server, e.message, t)}`)
            }
        } catch (err) {
            failed.push(`${label}: ${apiErrorText(err, t)}`)
        }
    }
    return failed
}
