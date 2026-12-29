// Fehlertexte nach Maschinencode (3.0.2)
import test from 'node:test'
import assert from 'node:assert/strict'
import {
    apiErrorText, errorCode, fanoutErrorText, fanoutStatusText, resultErrors, serverErrorLine, serverErrorText,
    unreadableRecordLabel, unreadableRecordOf, withServer,
} from '../src/lib/apiErrorText.js'
import { LUA_DENIED_MESSAGES } from '../src/lib/luaRecord.js'

const t = (key, params) => (params ? `${key}${JSON.stringify(params)}` : key)

// So baut api.js den Fehler: Error mit message/code/status und dem Antwort-Body in payload
function apiError(status, detail) {
    const err = new Error(typeof detail === 'string' ? detail : detail.message)
    return Object.assign(err, { status, code: detail?.code ?? null, payload: { detail } })
}

test('lua_updates_disabled: Text der Oberflaeche mit Servername', () => {
    const err = apiError(409, { message: 'Der Server …', code: 'lua_updates_disabled', server: 'ns1' })
    assert.equal(errorCode(err), 'lua_updates_disabled')
    assert.equal(apiErrorText(err, t), 'lua.updatesDisabledError{"server":"ns1"}')
    const noServer = apiError(409, { message: 'Der Server …', code: 'lua_updates_disabled' })
    assert.equal(apiErrorText(noServer, t), 'Der Server …', 'ohne Servernamen bleibt die Meldung des Backends')
})

test('zone_record_unreadable: mit und ohne Record', () => {
    const base = { message: 'x', code: 'zone_record_unreadable', server: 'ns1' }
    assert.equal(apiErrorText(apiError(502, { ...base, record: 'txt.example.com.' }), t),
        'zoneDetail.recordUnreadable{"server":"ns1","record":"txt.example.com"}')
    assert.equal(apiErrorText(apiError(422, { ...base, record: 'loc.example.com.', type: 'LOC' }), t),
        'zoneDetail.recordUnreadableOpenZone{"server":"ns1","record":"loc.example.com (LOC)"}', 'mit Typ: Loeschen in der Zonenansicht')
    assert.equal(apiErrorText(apiError(502, { ...base, record: null }), t), 'zoneDetail.zoneUnreadable{"server":"ns1"}')
    // Antworten wie vom Backend: der Grund von PowerDNS bleibt sichtbar (bis 5.0 der einzige Hinweis auf den Record)
    const reason = "while parsing IP address, expected digits at position 0 in 'kein-ip'"
    assert.equal(apiErrorText(apiError(422, { ...base, reason }), t), `zoneDetail.zoneUnreadable{"server":"ns1"}\nPowerDNS: ${reason}`)
    assert.equal(apiErrorText(apiError(422, { ...base, reason, record: 'www.example.com.', type: 'A' }), t),
        `zoneDetail.recordUnreadableOpenZone{"server":"ns1","record":"www.example.com (A)"}\nPowerDNS: ${reason}`)
})

test('unreadableRecordOf: nur mit Name und Typ laesst sich der Record loeschen', () => {
    const base = { message: 'x', code: 'zone_record_unreadable', server: 'ns1' }
    const target = unreadableRecordOf(apiError(422, { ...base, record: 'loc.example.com.', type: 'LOC' }))
    assert.deepEqual(target, { server: 'ns1', record: 'loc.example.com.', type: 'LOC' })
    const withReason = apiError(422, { ...base, record: 'loc.example.com.', type: 'LOC', reason: 'Grund' })
    assert.deepEqual(unreadableRecordOf(withReason), { server: 'ns1', record: 'loc.example.com.', type: 'LOC', reason: 'Grund' })
    assert.equal(unreadableRecordLabel(target), 'loc.example.com (LOC)')
    assert.equal(unreadableRecordOf(apiError(422, { ...base, record: 'loc.example.com.' })), null)
    assert.equal(unreadableRecordOf(apiError(422, base)), null)
    assert.equal(unreadableRecordOf(apiError(502, { message: 'x', code: 'other', record: 'a.', type: 'A' })), null)
    assert.equal(unreadableRecordOf(new Error('x')), null)
    assert.equal(unreadableRecordOf(null), null)
})

test('pdns_unreachable: Servername immer, die Adresse nur, wenn das Backend sie nennt (Admins)', () => {
    const err = (message, server = 'ns1') => apiError(503, { message, code: 'pdns_unreachable', server })
    assert.equal(apiErrorText(err("Cannot connect to PowerDNS server 'ns1'"), t), 'apiErrors.pdnsUnreachable{"server":"ns1"}')
    assert.equal(apiErrorText(err("Cannot connect to PowerDNS server 'ns1' at http://192.0.2.53:8081"), t),
        'apiErrors.pdnsUnreachableAt{"server":"ns1","url":"http://192.0.2.53:8081"}')
    assert.equal(apiErrorText(err('Keine Verbindung (https://ns1.example.com:8081/).'), t),
        'apiErrors.pdnsUnreachableAt{"server":"ns1","url":"https://ns1.example.com:8081/"}')
    assert.equal(apiErrorText(err('Grund', ''), t), 'Grund', 'ohne Servernamen bleibt die Meldung des Backends')
    // Antwort des allgemeinen Handlers (main.py): code und server stehen neben detail
    const plain = Object.assign(new Error('PowerDNS ist nicht erreichbar'), {
        status: 503, code: 'pdns_unreachable',
        payload: { error: 'PowerDNS API Error', server: 'ns2', detail: 'PowerDNS ist nicht erreichbar', code: 'pdns_unreachable' },
    })
    assert.equal(apiErrorText(plain, t), 'apiErrors.pdnsUnreachable{"server":"ns2"}')
})

test('pdns_unreachable mit 502/504: der Hinweis auf den offenen Ausgang bleibt stehen', () => {
    // Texte wie vom Backend (pdns_client._request, dnssec_service.public_pdns_error)
    const aborted = 'Verbindungsfehler zu PowerDNS-Server „ns1“ (ReadError) – Ergebnis unklar, bitte Zone neu laden.'
    const timeout = 'PowerDNS (ns1): Zeitüberschreitung – Ergebnis unklar, bitte neu laden.'
    const detail = { code: 'pdns_unreachable', server: 'ns1' }
    assert.equal(apiErrorText(apiError(502, { ...detail, message: aborted }), t), aborted)
    assert.equal(apiErrorText(apiError(504, { ...detail, message: timeout }), t), timeout)
    assert.equal(apiErrorText(apiError(503, { ...detail, message: 'x' }), t), 'apiErrors.pdnsUnreachable{"server":"ns1"}')
})

test('zone_create_failed: Grund je Server, uebersprungene Server nicht als Fehler', () => {
    const failed = (results) => apiErrorText(apiError(502, { message: 'x', code: 'zone_create_failed', results }), t)
    assert.equal(failed({ ns1: 'error: boom', ns2: 'skipped (read-only)', ns3: 'error: enable-lua-record-updates' }),
        'zones.createFailed\nns1: boom\nlua.updatesDisabledError{"server":"ns3"}')
    assert.equal(failed({ ns2: 'skipped (read-only)' }), 'zones.createFailed\nns2: skipped (read-only)')
    assert.equal(failed(undefined), 'zones.createFailed')
})

test('name_escape_unsupported: eigener Text mit Servername', () => {
    assert.equal(apiErrorText(apiError(422, { message: 'x', code: 'name_escape_unsupported', server: 'ns1' }), t),
        'zoneDetail.nameEscapeUnsupported{"server":"ns1"}')
    assert.equal(apiErrorText(apiError(422, { message: 'Grund', code: 'name_escape_unsupported' }), t), 'Grund')
})

test('zone_import_failed: Grund je Server, bekannte Ursachen uebersetzt', () => {
    const err = apiError(502, {
        message: 'Import fehlgeschlagen', code: 'zone_import_failed',
        results: { ns1: 'error: Nameserver is not canonical', ns2: 'LUA … enable-lua-record-updates …' },
    })
    assert.equal(apiErrorText(err, t), 'zones.importFailed\nns1: Nameserver is not canonical\nlua.updatesDisabledError{"server":"ns2"}')
    assert.equal(apiErrorText(apiError(502, { message: 'x', code: 'zone_import_failed' }), t), 'zones.importFailed')
})

test('ohne bekannten Code gilt die Meldung des Backends', () => {
    assert.equal(apiErrorText(apiError(422, 'Ungültiger Wert'), t), 'Ungültiger Wert')
    assert.equal(apiErrorText(apiError(409, { message: 'Konflikt', code: 'rollback_conflict' }), t), 'Konflikt')
    assert.equal(apiErrorText(new Error('Netzwerk'), t), 'Netzwerk')
    assert.equal(apiErrorText(null, t), '')
    // LUA-Policy (403) kommt weiter als Text
    assert.equal(apiErrorText(apiError(403, LUA_DENIED_MESSAGES.disabled), t), 'lua.notAllowedDisabled')
})

test('Peers: Fehler im Fan-out mit enable-lua-record-updates werden uebersetzt, andere bleiben', () => {
    assert.equal(serverErrorText('ns2', 'Zeitüberschreitung', t), 'Zeitüberschreitung')
    assert.equal(serverErrorLine({ server: 'ns2', message: 'boom' }, t), 'ns2: boom')
    assert.equal(fanoutErrorText([
        { server: 'ns2', message: 'needs enable-lua-record-updates=yes' }, { server: 'ns3', message: 'boom' },
    ], t), 'lua.updatesDisabledError{"server":"ns2"} · ns3: boom')
    assert.deepEqual(resultErrors({ ns1: 'imported', ns2: 'error: boom', ns3: null }), [{ server: 'ns2', message: 'boom' }])
    assert.deepEqual(resultErrors(undefined), [])
})

test('fanoutStatusText: alle festen Statustexte des Backends, sonst der Text selbst', () => {
    for (const [status, key] of [
        ['saved', 'saved'], ['deleted', 'deleted'], ['skipped (read-only)', 'readOnly'],
        ['skipped (zone not present)', 'zoneMissing'], ['skipped (no matching content)', 'noMatch'],
        ['skipped (no changes needed)', 'noChanges'], ['error: unklar – bitte Zone neu laden', 'unclear'],
        ['error: PowerDNS-Fehler', 'pdnsError'], ['skipped (not loaded)', 'notLoaded'],
    ]) assert.equal(fanoutStatusText('ns2', status, t), `history.fanoutStatus.${key}`)
    assert.equal(fanoutStatusText('ns2', 'skipped (not loaded: Schlüssel fehlt)', t), 'history.fanoutStatus.notLoaded: Schlüssel fehlt')
    assert.equal(fanoutStatusText('ns2', 'error: RRset conflict', t), 'RRset conflict')
    assert.equal(fanoutStatusText('ns2', 'error: enable-lua-record-updates', t), 'lua.updatesDisabledError{"server":"ns2"}')
    assert.equal(fanoutStatusText('ns2', 'neuer Status', t), 'neuer Status')
    assert.equal(fanoutStatusText('ns2', 'constructor', t), 'constructor')
})

test('withServer: Servername davor, ausser der Text nennt ihn schon', () => {
    assert.equal(withServer('ns1', 'Zeitüberschreitung'), 'ns1: Zeitüberschreitung')
    assert.equal(withServer('ns1', 'ns1 antwortet nicht.'), 'ns1 antwortet nicht.')
    assert.equal(withServer('ns1', 'PowerDNS auf Server „ns1“ lehnt ab'), 'PowerDNS auf Server „ns1“ lehnt ab')
    assert.equal(withServer('ns1', 'Zone ns1.example.com fehlt'), 'ns1: Zone ns1.example.com fehlt')
})
