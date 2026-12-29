// Dialoge "Neue Zone" und "Zone importieren" (3.0.2)
import test from 'node:test'
import assert from 'node:assert/strict'
import {
    asciiZoneName, createOutcome, createProblemText, createTemplateRecords, importOutcome, importProblemText, normalizeNameservers, splitNameservers,
} from '../src/lib/zoneForms.js'

const t = (key, params) => (params ? `${key}${JSON.stringify(params)}` : key)

test('splitNameservers: leer bleibt leer, sonst mit Punkt am Ende', () => {
    assert.deepEqual(splitNameservers(''), [])
    assert.deepEqual(splitNameservers(' , \n'), [])
    // bis 3.0.1 schnitt der Import den Punkt ab; PowerDNS antwortete 422 "Nameserver is not canonical"
    assert.deepEqual(splitNameservers('NS1.example.com., ns2.example.com\nns3.example.com'),
        ['ns1.example.com.', 'ns2.example.com.', 'ns3.example.com.'])
    assert.deepEqual(normalizeNameservers([' ', null, 'ns1.example.com']), ['ns1.example.com.'])
})

test('asciiZoneName: Umlaut-Domain als Punycode, alles andere unveraendert', () => {
    assert.equal(asciiZoneName('müller.example'), 'xn--mller-kva.example')
    assert.equal(asciiZoneName('example.com'), 'example.com')
    assert.equal(asciiZoneName('2.0.192.in-addr.arpa'), '2.0.192.in-addr.arpa')
    assert.equal(asciiZoneName('ungültig!.example'), 'ungültig!.example')
})

test('importOutcome: nur ein vollstaendiger Import ist ok', () => {
    assert.deepEqual(importOutcome({ ns1: 'imported', ns2: 'synced' }),
        { imported: ['ns1'], existing: ['ns2'], failed: [], ok: true })
    assert.equal(importOutcome({ ns1: 'imported (rectify fehlgeschlagen)' }).ok, true)
    assert.equal(importOutcome({ ns1: 'synced', ns2: 'synced' }).ok, false, 'es wurde nichts importiert')
    const partial = importOutcome({ ns1: 'imported', ns2: 'error: RRset conflict' })
    assert.equal(partial.ok, false)
    assert.deepEqual(partial.failed, [{ server: 'ns2', message: 'RRset conflict' }])
    assert.equal(importOutcome(undefined).ok, false)
})

test('importProblemText: Teilerfolg, Fehlschlag (altes Backend antwortet 200) und vorhandene Zone', () => {
    const text = (details) => importProblemText(importOutcome(details), 'example.com', t)
    assert.equal(text({ ns1: 'imported' }), '')
    assert.equal(text({ ns1: 'imported', ns2: 'error: boom', ns3: 'synced' }), 'zones.importPartial{"servers":"ns1, ns3"}\nns2: boom')
    assert.equal(text({ ns1: 'error: boom', ns2: 'error: enable-lua-record-updates' }),
        'zones.importFailed\nns1: boom\nlua.updatesDisabledError{"server":"ns2"}')
    assert.equal(text({ ns1: 'synced' }), 'zones.importNothing{"zone":"example.com"}')
})

test('createOutcome: neu angelegt, schon vorhanden, gescheitert und der Server mit DNSSEC', () => {
    assert.deepEqual(createOutcome({ ns1: 'created', ns2: 'synced', ns3: 'skipped (read-only)' }),
        { created: ['ns1'], existing: ['ns2'], failed: [], dnssecServer: 'ns1', ok: true })
    // DNSSEC-Hinweise sind kein Fehlschlag: Die Zone ist da
    const dnssec = createOutcome({ ns1: 'created; dnssec-error: boom', ns2: 'created; dnssec-skipped' })
    assert.deepEqual([dnssec.created, dnssec.dnssecServer, dnssec.ok], [['ns1', 'ns2'], 'ns1', true])
    const partial = createOutcome({ ns1: 'error: boom', ns2: 'created' })
    assert.deepEqual([partial.failed, partial.dnssecServer, partial.ok], [[{ server: 'ns1', message: 'boom' }], 'ns2', false])
    assert.equal(createOutcome({ ns1: 'synced', ns2: 'synced' }).ok, false, 'es wurde nichts angelegt')
    assert.equal(createOutcome(undefined).ok, false)
})

test('createProblemText: Teilerfolg, Fehlschlag, vorhandene Zone und DNSSEC beim naechsten Versuch', () => {
    const text = (details, opts) => createProblemText(createOutcome(details), 'example.com', t, opts)
    assert.equal(text({ ns1: 'created', ns2: 'synced' }), '')
    assert.equal(text({ ns1: 'created', ns2: 'error: boom', ns3: 'synced' }), 'zones.createPartial{"servers":"ns1, ns3"}\nns2: boom')
    assert.equal(text({ ns1: 'created', ns2: 'error: boom' }, { dnssec: true }),
        'zones.createPartial{"servers":"ns1"}\nns2: boom\nzones.createPartialDnssec{"server":"ns1"}')
    assert.equal(text({ ns1: 'synced', ns2: 'error: boom' }, { dnssec: true }),
        'zones.createPartial{"servers":"ns1"}\nns2: boom', 'nichts neu angelegt, also auch kein DNSSEC')
    assert.equal(text({ ns1: 'error: boom', ns2: 'error: enable-lua-record-updates' }),
        'zones.createFailed\nns1: boom\nlua.updatesDisabledError{"server":"ns2"}')
    assert.equal(text({ ns1: 'synced', ns2: 'synced' }), 'zones.createNothing{"zone":"example.com","servers":"ns1, ns2"}')
})

test('createTemplateRecords: Werte wie im Record-Dialog, fehlende Eintraege mit Grund', async () => {
    const sent = []
    const failed = await createTemplateRecords({
        zone: 'neu.example', t,
        template: {
            default_ttl: 7200,
            records: [
                { name: '@', type: 'TXT', content: 'v=spf1 mx ~all', ttl: 300 },
                { name: '@', type: 'MX', content: 'mail', prio: 5 },
                { name: 'www', type: 'CNAME', content: 'www.example.com' },
                { name: 'b\u00fcro', type: 'A', content: '192.0.2.1' },
                { name: 'lua', type: 'LUA', content: 'A "pickrandom({\'192.0.2.1\'})"' },
                { name: 'zwei', type: 'A', content: '192.0.2.2' },
            ],
        },
        create: async (body) => {
            sent.push(body)
            if (body.type === 'LUA') {
                throw Object.assign(new Error('x'), {
                    code: 'lua_updates_disabled', payload: { detail: { code: 'lua_updates_disabled', server: 'ns1' } },
                })
            }
            if (body.name.startsWith('zwei')) return { details: { ns1: 'saved', ns2: 'error: boom' } }
            return { details: { ns1: 'saved' } }
        },
    })
    assert.deepEqual(sent.slice(0, 3), [
        { name: 'neu.example.', type: 'TXT', ttl: 300, records: [{ content: '"v=spf1 mx ~all"', disabled: false }] },
        { name: 'neu.example.', type: 'MX', ttl: 7200, records: [{ content: '5 mail.neu.example.', disabled: false }] },
        { name: 'www.neu.example.', type: 'CNAME', ttl: 7200, records: [{ content: 'www.example.com.', disabled: false }] },
    ])
    assert.equal(sent.length, 5, 'ungueltige Namen werden nicht gesendet')
    assert.deepEqual(failed, [
        'büro A: zoneDetail.nameNonAscii{"zone":"neu.example","suggestion":"xn--bro-hoa"}',
        'lua LUA: lua.updatesDisabledError{"server":"ns1"}',
        'zwei A (ns2): boom',
    ])
    assert.deepEqual(await createTemplateRecords({ template: null, zone: 'neu.example', t, create: async () => ({}) }), [])
})
