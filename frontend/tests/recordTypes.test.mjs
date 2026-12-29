// Record-Definitionen (Formular <-> Wert) und Vorlagen-Records (3.0.2)
import test from 'node:test'
import assert from 'node:assert/strict'
import { ALL_RECORD_TYPE_KEYS, TEMPLATE_CONTENT_PLACEHOLDERS } from '../src/constants/dnsRecordTypes.js'
import {
    RECORD_TYPES, contentForSave, getRecordDef, parseRecordFields, relaxUnchangedHint, templateRecordContent,
    templateRecordFields,
} from '../src/zoneDetail/recordTypes.js'
import { encodeUtf8Escapes } from '../src/lib/dnsText.js'

const build = (type, fields) => getRecordDef(type).build(fields)

test('Formular -> Wert -> Formular: Werte aus PowerDNS bleiben bei allen Typen erhalten', () => {
    for (const [type, content] of [
        ['A', '192.0.2.1'], ['CNAME', 'www.example.com.'], ['MX', '10 mail.example.com.'], ['MX', '0 .'],
        ['SRV', '10 5 443 server.example.com.'], ['TXT', '"B\\195\\188ro"'], ['TXT', '"a=1" "b=2"'],
        ['SPF', '"v=spf1 -all"'], ['CAA', '0 issue "b\\195\\188cher.example"'], ['CAA', '0 issue "a\\"b\\\\c"'],
        ['CAA', '0 issue "x\\255"'], ['ALIAS', 'target.example.com.'], ['DNAME', 'other.example.'],
        ['SOA', 'ns1.example.com. max\\.muster.example.com. 1 10800 3600 604800 3600'],
        ['TLSA', '3 1 1 abcdef01'], ['SSHFP', '4 2 abcdef01'], ['HTTPS', '1 . alpn="h2,h3"'],
        ['LUA', 'A "ifportup(443, {\'192.0.2.1\'})"'],
    ]) assert.equal(encodeUtf8Escapes(build(type, parseRecordFields(type, content))), content, `${type} ${content}`)
})

test('Umlaute stehen in den Feldern lesbar', () => {
    assert.equal(parseRecordFields('TXT', '"B\\195\\188ro"').text, 'Büro')
    assert.equal(parseRecordFields('SPF', '"B\\195\\188ro"').raw, 'Büro')
    assert.equal(parseRecordFields('CAA', '0 issue "b\\195\\188cher.example"').val, 'bücher.example')
    // Typen mit einem Feld fuer den ganzen Wert, auch solche ohne eigene Definition
    const naptr = '100 10 "U" "E2U+sip" "!^.*$!sip:b\\195\\188ro@example.com!" .'
    assert.equal(parseRecordFields('NAPTR', naptr).raw, '100 10 "U" "E2U+sip" "!^.*$!sip:büro@example.com!" .')
    assert.equal(encodeUtf8Escapes(build('NAPTR', parseRecordFields('NAPTR', naptr))), naptr)
    assert.equal(parseRecordFields('HINFO', '"B\\195\\188ro" "x"').raw, '"Büro" "x"')
})

test('ALIAS und DNAME bekommen den Punkt am Ende, Hash-Felder verlieren Leerzeichen', () => {
    assert.equal(build('ALIAS', { raw: 'target.example.com' }), 'target.example.com.')
    assert.equal(build('DNAME', { raw: 'other.example' }), 'other.example.')
    assert.equal(build('TLSA', { usage: '3', sel: '1', match: '1', hash: 'ab cd\nef' }), '3 1 1 abcdef')
    assert.deepEqual(parseRecordFields('MX', '10  mail.example.com.'), { priority: '10', mailserver: 'mail.example.com.' })
})

test('contentForSave: nicht angefasste Werte gehen unveraendert zurueck', () => {
    const lua = 'A "ifport" "up(443, {\'192.0.2.1\'})"' // PowerDNS 5.x fuegt ohne Leerzeichen zusammen
    assert.equal(contentForSave('LUA', parseRecordFields('LUA', lua), lua), lua)
    assert.notEqual(build('LUA', parseRecordFields('LUA', lua)), lua, 'neu gebaut waere der Wert ein anderer')
    const txt = '"kurz" "auch kurz"'
    assert.equal(contentForSave('TXT', parseRecordFields('TXT', txt), txt), txt)
    assert.equal(contentForSave('TXT', { text: 'neu' }, txt), '"neu"')
    assert.equal(contentForSave('TXT', { text: 'neu' }, null), '"neu"')
})

test('relaxUnchangedHint: ein nicht angefasster Wert sperrt das Speichern nicht', () => {
    const error = { error: 'Ungültiger Hostname' }
    const stored = '0/25.2.0.192.in-addr.arpa.' // klassenlose Delegation (RFC 2317), PowerDNS nimmt sie an
    const fields = parseRecordFields('DNAME', stored)
    assert.equal(relaxUnchangedHint(error, 'DNAME', fields, stored), error.error, 'als Hinweis, nicht als Fehler')
    assert.equal(relaxUnchangedHint(error, 'DNAME', { raw: 'neu ziel' }, stored), error, 'geaendert: bleibt Fehler')
    assert.equal(relaxUnchangedHint(error, 'DNAME', fields, ''), error, 'neuer Record: bleibt Fehler')
    // Wird ein anderes Feld geaendert, entsteht der Wert neu: dann gilt die Pruefung wieder
    const mx = '10 mail_1.example.com.'
    assert.equal(relaxUnchangedHint(error, 'MX', { ...parseRecordFields('MX', mx), priority: '20' }, mx), error)
    assert.equal(relaxUnchangedHint('nur ein Hinweis', 'DNAME', { raw: 'x' }, stored), 'nur ein Hinweis')
    assert.equal(relaxUnchangedHint('', 'DNAME', fields, stored), '')
})

test('templateRecordContent: gleicher Weg wie im Record-Dialog', () => {
    const zone = 'neu.example.org'
    const value = (type, content, extra = {}) => templateRecordContent({ name: '@', type, content, ...extra }, zone)
    assert.equal(value('TXT', 'v=spf1 mx ~all'), '"v=spf1 mx ~all"')
    assert.equal(value('TXT', '"v=spf1 mx ~all"'), '"v=spf1 mx ~all"')
    assert.equal(value('TXT', 'Büro'), '"Büro"')
    assert.equal(value('SPF', 'v=spf1 -all'), '"v=spf1 -all"')
    assert.equal(value('CAA', '0 issue letsencrypt.org'), '0 issue "letsencrypt.org"')
    assert.equal(value('CNAME', 'www.example.com'), 'www.example.com.')
    assert.equal(value('CNAME', '@'), 'neu.example.org.')
    assert.equal(value('CNAME', 'www'), 'www.neu.example.org.')
    assert.equal(value('MX', 'mail.example.com', { prio: 20 }), '20 mail.example.com.')
    assert.equal(value('MX', 'mail', { prio: 0 }), '0 mail.neu.example.org.')
    assert.equal(value('MX', 'mail.example.com.'), '10 mail.example.com.')
    assert.equal(value('MX', '30 mail.example.com.', { prio: null }), '30 mail.example.com.')
    assert.equal(value('MX', '.', { prio: 0 }), '0 .')
    assert.equal(value('SRV', '10 5 443 sip'), '10 5 443 sip.neu.example.org.')
    assert.equal(value('A', ' 192.0.2.1 '), '192.0.2.1')
    assert.equal(value('LUA', 'A "pickrandom({\'192.0.2.1\'})"'), 'A "pickrandom({\'192.0.2.1\'})"')
    assert.deepEqual(templateRecordFields({ type: 'MX', content: 'mail' }, `${zone}.`),
        { priority: '10', mailserver: 'mail.neu.example.org.' })
})

// An PowerDNS 4.9 und 5.1 angenommen (REPLACE je Wert); der Test haelt die Form fest, an der es vorher scheiterte.
test('Vorlagen-Platzhalter: jeder Typ hat ein vollstaendiges, gueltiges Beispiel', () => {
    for (const type of ALL_RECORD_TYPE_KEYS) {
        const example = TEMPLATE_CONTENT_PLACEHOLDERS[type]
        assert.ok(example, type)
        assert.doesNotMatch(example, /\.\.\.|…/, `${type}: abgekuerztes Beispiel`)
        const content = templateRecordContent({ type, content: example }, 'example.com')
        assert.equal(templateRecordContent({ type, content }, 'example.com'), content, type)
    }
    for (const type of ['HTTPS', 'SVCB']) {
        assert.match(TEMPLATE_CONTENT_PLACEHOLDERS[type], /^[1-9]/, 'Prioritaet 0 (Alias) erlaubt keine Parameter')
    }
    assert.match(TEMPLATE_CONTENT_PLACEHOLDERS.LOC, /^(\d+ \d+ \d+\.\d{3} [NSEW] ){2}(\d+\.\d{2}m ?){4}$/)
    assert.equal(TEMPLATE_CONTENT_PLACEHOLDERS.NAPTR.match(/"[^"]*"/g).length, 3)
    assert.match(TEMPLATE_CONTENT_PLACEHOLDERS.NAPTR, / \S+\.$/, 'replacement fehlt')
    for (const type of ['TLSA', 'SSHFP', 'DS']) assert.match(TEMPLATE_CONTENT_PLACEHOLDERS[type], / [0-9a-f]{64}$/, type)
})

test('keine erfundenen Host-Beispiele ohne Punkt am Ende', () => {
    for (const [type, def] of Object.entries(RECORD_TYPES)) {
        for (const f of def.fields) {
            if (['target', 'mailserver', 'ns', 'host', 'mname', 'rname'].includes(f.id)) assert.match(f.placeholder, /\.$/, `${type}.${f.id}`)
        }
    }
})
