// Fehlertexte nach Maschinencode (3.0.2), ohne React/i18n-Import, per `node --test` pruefbar
// (tests/apiErrorText.test.mjs). `t` kommt vom Aufrufer.
//
// Das Backend liefert bei bekannten Ursachen `detail: { message, code, … }`. Die Oberflaeche zeigt dafuer ihren
// eigenen, uebersetzten Text; ohne bekannten Code gilt die Meldung des Backends (err.message).
import { formatFanoutErrors } from './fanout.js'
import { translateLuaDenied } from './luaRecord.js'

const isObj = (v) => v !== null && typeof v === 'object' && !Array.isArray(v)

/** detail-Objekt der Antwort ({} wenn keines da ist) */
export function errorDetail(err) {
    const detail = err?.payload?.detail
    return isObj(detail) ? detail : {}
}

export function errorCode(err) {
    return err?.code || errorDetail(err).code || null
}

// Peers im Fan-out melden nur Text: Der Name der Einstellung verraet die Ursache
const LUA_UPDATES_SETTING = 'enable-lua-record-updates'

/** Fehlertext eines Servers aus dem Fan-out (ohne "error:"); bekannte Ursachen uebersetzt. */
export function serverErrorText(server, message, t) {
    if (String(message ?? '').includes(LUA_UPDATES_SETTING)) return t('lua.updatesDisabledError', { server })
    return String(message ?? '')
}

/** Liste [{ server, message }] mit uebersetzten Texten (fuer formatFanoutErrors) */
export function translateServerErrors(list, t) {
    return (list || []).map((e) => ({ ...e, message: serverErrorText(e.server, e.message, t) }))
}

/** results/details einer Zonenaktion -> Fehler je Server [{ server, message }] (Werte mit "error:") */
export function resultErrors(results) {
    if (!isObj(results)) return []
    return Object.entries(results)
        .filter(([, v]) => typeof v === 'string' && v.startsWith('error:'))
        .map(([server, v]) => ({ server, message: v.slice('error:'.length).trim() }))
}

/** Anzeige einer Fehlermeldung (Error aus api.js oder Text). */
export function apiErrorText(err, t) {
    if (err === null || err === undefined) return ''
    if (typeof err === 'string') return translateLuaDenied(err, t)
    const detail = errorDetail(err)
    const fallback = err.message || String(err)
    const server = detail.server || err.payload?.server || err.server || ''
    switch (errorCode(err)) {
        case 'lua_updates_disabled':
            return server ? t('lua.updatesDisabledError', { server }) : fallback
        case 'zone_record_unreadable':
            if (!server) return fallback
            return detail.record
                ? t('zoneDetail.recordUnreadable', { server, record: String(detail.record).replace(/\.$/, '') })
                : t('zoneDetail.zoneUnreadable', { server })
        case 'zone_import_failed': {
            // je Server der Grund; der Text kommt ohne "error:" oder mit
            const results = isObj(detail.results) ? detail.results : {}
            const list = Object.entries(results).map(([name, v]) => ({
                server: name, message: String(v ?? '').replace(/^error:\s*/, ''),
            }))
            const title = t('zones.importFailed')
            return list.length ? `${title}\n${translateServerErrors(list, t).map((e) => `${e.server}: ${e.message}`).join('\n')}` : title
        }
        default:
            return translateLuaDenied(fallback, t)
    }
}

// Feste Statustexte des Backends (services/fanout.py, services/audit.PUBLIC_ERROR_TEXT) -> i18n-Key
const FANOUT_STATUS_KEYS = Object.freeze({
    saved: 'history.fanoutStatus.saved',
    deleted: 'history.fanoutStatus.deleted',
    'skipped (read-only)': 'history.fanoutStatus.readOnly',
    'skipped (zone not present)': 'history.fanoutStatus.zoneMissing',
    'skipped (no matching content)': 'history.fanoutStatus.noMatch',
    'skipped (no changes needed)': 'history.fanoutStatus.noChanges',
    'error: unklar – bitte Zone neu laden': 'history.fanoutStatus.unclear',
    'error: PowerDNS-Fehler': 'history.fanoutStatus.pdnsError',
})
const NOT_LOADED_STATUS_RE = /^skipped \(not loaded(?::\s*(.*))?\)$/i

/** Statustext eines Servers aus dem Protokoll; unbekannte Texte (z. B. Meldungen von PowerDNS) bleiben stehen. */
export function fanoutStatusText(server, status, t) {
    const s = String(status ?? '').trim()
    if (Object.hasOwn(FANOUT_STATUS_KEYS, s)) return t(FANOUT_STATUS_KEYS[s])
    const m = NOT_LOADED_STATUS_RE.exec(s)
    if (m) return m[1] ? `${t('history.fanoutStatus.notLoaded')}: ${m[1]}` : t('history.fanoutStatus.notLoaded')
    if (s.startsWith('error:')) return serverErrorText(server, s.slice('error:'.length).trim(), t)
    return s
}

/** Fehler eines Fan-outs als eine Zeile: "ns2: … · ns3: …" */
export function fanoutErrorText(errors, t) {
    return formatFanoutErrors(translateServerErrors(errors, t))
}
