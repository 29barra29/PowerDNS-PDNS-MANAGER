// Kleine Helfer der Oberflaeche (3.0.2): Tab-Leiste, Links auf die Doku, Art des Dienstes
import test from 'node:test'
import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { daemonTypeLabel } from '../src/lib/daemonType.js'
import { installDocUrl } from '../src/lib/docLinks.js'
import { nextTabIndex, scrollEdges, scrollLeftFor } from '../src/lib/tabScroll.js'

test('Tab-Leiste: Pfeiltasten laufen um, Pos1/Ende springen, andere Tasten nicht', () => {
    assert.equal(nextTabIndex('ArrowRight', 12, 13), 0)
    assert.equal(nextTabIndex('ArrowLeft', 0, 13), 12)
    assert.equal(nextTabIndex('Home', 5, 13), 0)
    assert.equal(nextTabIndex('End', 5, 13), 12)
    assert.equal(nextTabIndex('Tab', 5, 13), null)
    assert.equal(nextTabIndex('ArrowRight', 0, 0), null)
})

test('Tab-Leiste: Knoepfe nur bei Ueberbreite und nur in moegliche Richtungen', () => {
    const at = (scrollLeft, needed = 900) => scrollEdges({ needed, available: 400, scrollLeft, scrollWidth: needed, clientWidth: 330 })
    assert.deepEqual(at(0), { overflow: true, left: false, right: true })
    assert.deepEqual(at(200), { overflow: true, left: true, right: true })
    assert.deepEqual(at(569.6), { overflow: true, left: true, right: false }, 'Ende mit Bruchteil eines Pixels')
    // 380 passen in die Leiste, aber nicht neben die Knoepfe: Sie duerfen sich nicht selbst einschalten
    assert.deepEqual(at(0, 380), { overflow: false, left: false, right: false })
})

test('Tab-Leiste: aktiver Tab in der Mitte, nie negativ', () => {
    assert.equal(scrollLeftFor({ offset: 600, width: 100, clientWidth: 300 }), 500)
    assert.equal(scrollLeftFor({ offset: 10, width: 100, clientWidth: 300 }), 0)
})

test('Installationsanleitung: deutsche Fassung nur fuer Deutsch, beide Dateien gibt es', () => {
    for (const lang of ['de', 'de-AT']) assert.match(installDocUrl(lang), /\/INSTALL\.md$/)
    for (const lang of ['en', 'sr', 'hr', 'bs', 'hu', undefined]) assert.match(installDocUrl(lang), /\/INSTALL\.en\.md$/)
    for (const lang of ['de', 'en']) assert.ok(existsSync(new URL(`../../${installDocUrl(lang).split('/main/')[1]}`, import.meta.url)))
})

test('Texte nennen die Doku in der Sprache, in der es sie gibt', () => {
    for (const lang of ['de', 'en', 'sr', 'hr', 'bs', 'hu']) {
        const text = readFileSync(new URL(`../src/locales/${lang}.json`, import.meta.url), 'utf8')
        const files = [...new Set(text.match(/docs\/[A-Z-]+(?:\.en)?\.md/g))]
        assert.deepEqual(files, [lang === 'de' ? 'docs/PANEL-API.md' : 'docs/PANEL-API.en.md'], lang)
        assert.ok(existsSync(new URL(`../../${files[0]}`, import.meta.url)))
    }
})

test('Beispieladressen in den Texten stammen aus den Dokumentationsbereichen', () => {
    // 192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24 (RFC 5737), private Netze, Resolver-Beispiele und Versionen (v3.0.1)
    const allowed = /^(192\.0\.2|198\.51\.100|203\.0\.113|10|127|192\.168|172\.(1[6-9]|2\d|3[01]))\./
    const resolvers = new Set(['1.1.1.1', '8.8.8.8', '9.9.9.9', '0.0.0.0'])
    for (const lang of ['de', 'en', 'sr', 'hr', 'bs', 'hu']) {
        const text = readFileSync(new URL(`../src/locales/${lang}.json`, import.meta.url), 'utf8')
        const bad = (text.match(/\b\d{1,3}(?:\.\d{1,3}){3}\b/g) || []).filter((ip) => !allowed.test(ip) && !resolvers.has(ip))
        assert.deepEqual([...new Set(bad)], [], lang)
    }
})

test('Art des Dienstes: "authoritative" uebersetzt, anderes wie gemeldet', () => {
    const t = (key) => `t:${key}`
    assert.equal(daemonTypeLabel('authoritative', t), 't:dashboard.daemonAuthoritative')
    assert.equal(daemonTypeLabel('recursor', t), 'recursor')
    assert.equal(daemonTypeLabel(undefined, t), '')
})
