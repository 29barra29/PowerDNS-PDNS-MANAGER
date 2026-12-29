// Texte in Record-Werten (3.0.2): \DDD <-> Umlaute, Zerlegen langer TXT-Werte nach UTF-8-Bytes.
import test from 'node:test'
import assert from 'node:assert/strict'
import {
    TXT_STRING_MAX_BYTES, analyzeTxt, buildTxtContent, chunkTxt, decodeRecordContent, decodeUtf8Escapes,
    encodeUtf8Escapes, hasNonAscii, parseTxtContent, recordContentKey, splitQuotedStrings, utf8Length,
} from '../src/lib/dnsText.js'

/** Laenge eines "…"-Teils in Bytes, so wie PowerDNS zaehlt (\DDD und \x sind je ein Byte) */
const wireLength = (part) => utf8Length(part.replace(/\\\d{3}/g, '.').replace(/\\[\s\S]/g, '.'))

test('decodeUtf8Escapes/encodeUtf8Escapes: UTF-8-Folgen werden lesbar, Rundlauf', () => {
    for (const [wire, shown] of [
        ['B\\195\\188ro', 'Büro'],
        ['\\226\\130\\172 5', '€ 5'],
        ['\\240\\159\\152\\128', '😀'],
        ['\\195\\182\\195\\164', 'öä'],
        ['nur ascii', 'nur ascii'],
    ]) {
        assert.equal(decodeUtf8Escapes(wire), shown)
        assert.equal(encodeUtf8Escapes(shown), wire)
    }
    assert.equal(hasNonAscii('Büro'), true)
    assert.equal(hasNonAscii('Buero'), false)
    assert.equal(utf8Length('ü€😀'), 9)
})

test('decodeUtf8Escapes: was kein sichtbares Zeichen ergibt, bleibt als \\DDD stehen', () => {
    for (const s of [
        '\\255\\254',               // kein UTF-8
        '\\195',                    // Folge bricht ab
        '\\195x\\188',              // unterbrochene Folge
        '\\226\\128\\139',          // Zero Width Space
        '\\194\\160',               // geschuetztes Leerzeichen
        '\\239\\187\\191',          // BOM
        '\\010\\000',               // Steuerzeichen
        '\\065',                    // ASCII als \DDD
        '\\\\195\\\\188',           // escapeter Backslash, dahinter Ziffern
        '\\999',                    // keine gueltige Byte-Angabe
    ]) assert.equal(decodeUtf8Escapes(s), s, s)
    assert.equal(decodeUtf8Escapes('\\255\\195\\188'), '\\255ü')
    assert.equal(decodeUtf8Escapes(null), '')
})

test('decodeRecordContent: nur innerhalb von "…", nie in LUA', () => {
    assert.equal(decodeRecordContent('TXT', '"B\\195\\188ro" "M\\195\\188hle"'), '"Büro" "Mühle"')
    assert.equal(decodeRecordContent('CAA', '0 issue "b\\195\\188cher.example"'), '0 issue "bücher.example"')
    assert.equal(decodeRecordContent('CNAME', 'b\\195\\188cher.example.'), 'b\\195\\188cher.example.')
    assert.equal(decodeRecordContent('LUA', 'TXT "\'B\\195\\188ro\'"'), 'TXT "\'B\\195\\188ro\'"')
    assert.equal(decodeRecordContent('TXT', '"a\\"b\\195\\188"'), '"a\\"bü"')
    assert.equal(decodeRecordContent('A', undefined), '')
})

test('recordContentKey: beide Schreibweisen sind derselbe Wert, LUA bleibt woertlich', () => {
    assert.equal(recordContentKey('TXT', '"Büro"'), recordContentKey('TXT', '"B\\195\\188ro"'))
    assert.notEqual(recordContentKey('TXT', '"Büro"'), recordContentKey('TXT', '"Buero"'))
    assert.notEqual(recordContentKey('LUA', 'TXT "ü"'), recordContentKey('LUA', 'TXT "\\195\\188"'))
})

test('chunkTxt: hoechstens 255 Bytes je Teil, Umlaute und Escapes werden nicht getrennt', () => {
    assert.equal(TXT_STRING_MAX_BYTES, 255)
    assert.deepEqual(chunkTxt(''), [''])
    assert.deepEqual(chunkTxt('x'.repeat(255)), ['x'.repeat(255)])
    assert.deepEqual(chunkTxt('x'.repeat(256)).map((p) => p.length), [255, 1])
    // 200 Umlaute = 400 Bytes: nach Zeichen gezaehlt passte das in einen Teil (Fehler bis 3.0.1)
    assert.deepEqual(chunkTxt('ü'.repeat(200)).map(utf8Length), [254, 146])
    for (const text of ['ü'.repeat(300), `x${'€'.repeat(200)}`, '\\195\\188'.repeat(200), `${'a'.repeat(254)}\\"b`, '😀'.repeat(100)]) {
        const parts = chunkTxt(text)
        assert.equal(parts.join(''), text)
        for (const part of parts) {
            assert.ok(wireLength(part) <= 255, `${wireLength(part)} Bytes`)
            assert.doesNotMatch(part, /\uFFFD/)
            assert.equal(decodeUtf8Escapes(part).includes('\\195'), false, 'kein halbes Zeichen')
            assert.doesNotMatch(part, /(^|[^\\])(\\\\)*\\$/, 'kein halbes Escape am Ende')
        }
    }
})

test('buildTxtContent: Anfuehrungszeichen, Escapes, eigene Aufteilung bleibt', () => {
    assert.equal(buildTxtContent('v=spf1 ~all'), '"v=spf1 ~all"')
    assert.equal(buildTxtContent('Büro'), '"Büro"')
    assert.equal(buildTxtContent('sagt "hallo"'), '"sagt \\"hallo\\""')
    assert.equal(buildTxtContent('schon \\"escaped\\"'), '"schon \\"escaped\\""')
    assert.equal(buildTxtContent('Ende\\'), '"Ende\\\\"')
    assert.equal(buildTxtContent('"a=1" "b=2"'), '"a=1" "b=2"')
    assert.equal(buildTxtContent('\nv=spf1 ~all\r\n'), '"v=spf1 ~all"')
    assert.equal(buildTxtContent('x'.repeat(300)), `"${'x'.repeat(255)}" "${'x'.repeat(45)}"`)
    assert.equal(buildTxtContent(`"${'x'.repeat(300)}"`), `"${'x'.repeat(255)}" "${'x'.repeat(45)}"`)
})

test('parseTxtContent: Rundlauf ergibt denselben Wert wie in PowerDNS', () => {
    for (const [wire, field] of [
        ['"v=spf1 ~all"', 'v=spf1 ~all'],
        ['"B\\195\\188ro"', 'Büro'],
        ['"sagt \\"hallo\\""', 'sagt "hallo"'],
        ['"a=1" "b=2"', '"a=1" "b=2"'],
        ['"gr\\195\\188n" "blau"', '"grün" "blau"'],
        [`"${'x'.repeat(255)}" "yy"`, `${'x'.repeat(255)}yy`],
        [`"${'\\195\\188'.repeat(127)}" "${'\\195\\188'.repeat(3)}"`, 'ü'.repeat(130)],
        ['"k\\\\x"', 'k\\\\x'],
        ['"\\"hi\\""', '\\"hi\\"'],
        ['"\\"hi\\" sagt er"', '\\"hi\\" sagt er'],
        ['"\\""', '\\"'],
        ['"\\255 roh"', '\\255 roh'],
        ['""', ''],
    ]) {
        assert.equal(parseTxtContent(wire), field, wire)
        assert.equal(encodeUtf8Escapes(buildTxtContent(field)), wire, `Rundlauf ${wire}`)
        // Ein Wert aus PowerDNS darf die Pruefung im Formular nicht ausloesen, sonst liesse sich nicht einmal die TTL aendern
        if (field) assert.equal(analyzeTxt(field).problem, null, wire)
    }
    assert.equal(parseTxtContent('ohne Anfuehrungszeichen'), 'ohne Anfuehrungszeichen')
})

test('analyzeTxt: Bytes, Teile und Probleme', () => {
    assert.deepEqual(analyzeTxt('  '), { bytes: 0, parts: 0, quoted: false, problem: 'empty' })
    assert.deepEqual(analyzeTxt('Büro'), { bytes: 5, parts: 1, quoted: false, problem: null })
    assert.deepEqual(analyzeTxt('ü'.repeat(200)), { bytes: 400, parts: 2, quoted: false, problem: null })
    assert.deepEqual(analyzeTxt('"a" "b"'), { bytes: 2, parts: 2, quoted: true, problem: null })
    assert.equal(analyzeTxt('"a" "b').problem, 'quotes')
    assert.equal(analyzeTxt('"a').problem, 'quotes')
    assert.equal(analyzeTxt('a\nb').problem, 'lineBreak')
    assert.equal(analyzeTxt('"a\nb"').problem, 'lineBreak')
    assert.equal(analyzeTxt('a\n').problem, null, 'Umbruch am Ende stammt vom Einfuegen')
    assert.equal(analyzeTxt('sagt "ja"').problem, null)
})

test('splitQuotedStrings: nur reine Folgen aus "…"', () => {
    assert.deepEqual(splitQuotedStrings('"a" "b\\"c"'), ['a', 'b\\"c'])
    assert.equal(splitQuotedStrings('a "b"'), null)
    assert.equal(splitQuotedStrings('"a" b'), null)
    assert.equal(splitQuotedStrings(''), null)
})
