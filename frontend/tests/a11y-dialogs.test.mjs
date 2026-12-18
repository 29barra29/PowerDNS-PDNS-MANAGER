// Fokus-Management modaler Dialoge (WS-W1-NACHARBEIT, Review-Funde L11/L12):
// 1. Statische Pruefung: Jede Komponente mit role="dialog" nutzt den gemeinsamen Hook `lib/useDialogFocus.js`
//    (initialer Fokus, Tab-Falle, ESC, Fokus-Rueckgabe) und haengt dessen Ref an. Ausnahmen stehen mit Grund in
//    PENDING; sie gehoeren anderen Workstreams und werden dort umgestellt (Antrag in der Integrationsnotiz).
// 2. Die reinen Helfer des Hooks (ohne DOM, mit kleinen Fake-Elementen).
// 3. Seit 3.0.1: Jedes Vollbild-Overlay (`fixed inset-0`) gehoert zu einem Dialog mit role="dialog" – sonst fiele ein
//    Overlay ohne Rolle (wie bis 3.0.0 "Benutzer anlegen", "Zonen zuweisen", ACME- und Vorlagen-Dialog) durch
//    Pruefung 1. Jedes Dialog-Element hat aria-modal, einen Titel (aria-labelledby -> vorhandene id) und den eigenen
//    Ref aus useDialogFocus.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

import {
    OPENER_GRACE_MS, belongsToOtherModal, getFocusableElements, isFocusable, isSubmitShortcut, isTopDialog,
    nextTrapTarget, openDialogCount, pickInitialFocus, pushDialog, resolveOpener, shouldDeferRestore,
    shouldRestoreFocus,
} from '../src/lib/useDialogFocus.js'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const SRC = path.resolve(HERE, '..', 'src')
const HOOK_FILE = 'lib/useDialogFocus.js'

// Dialoge, die (noch) nicht auf den Hook umgestellt sind – Pfad relativ zu src/, mit Grund.
// Seit WS-W2-NACHARBEIT (Welle 3) leer: alle Dialoge nutzen den Hook. Neue Dialoge kommen nicht auf diese Liste.
const PENDING = Object.freeze({})

// Mindestens diese Dialoge nutzen den Hook: WS-W1-NACHARBEIT (Welle 2) und WS-W2-NACHARBEIT (Welle 3,
// die frueheren PENDING-Eintraege).
const REQUIRED = [
    'components/zoneHistory/RollbackModal.jsx',
    'components/audit/AuditRetentionModal.jsx',
    'components/webhooks/WebhookFormModal.jsx',
    'components/webhooks/WebhookDeliveriesDrawer.jsx',
    'components/OneTimeSecretModal.jsx',
    'components/userSecurity/UserSecurityModal.jsx',
    'pages/AuditLogPage.jsx',
    'components/dialogs/10-stepup.dialog.jsx',
    'components/panelTokens/PanelTokenFormModal.jsx',
    'components/dyndns/DyndnsTokenModal.jsx',
    'components/dnssec/DnssecDialog.jsx',
    'components/bulk/BulkEditorModal.jsx',
    'components/bulk/BulkTtlDialog.jsx',
    // WS-W3-NACHARBEIT (W2-NACHARBEIT 4.3, F15-Antrag): Anlege- und Import-Dialog der Zonenliste
    'pages/ZonesPage.jsx',
    // 3.0.1: die letzten Overlays ohne role="dialog" (Benutzerverwaltung, ACME-Token, Zonen-Vorlagen) und der
    // Server-Dialog (seit WS-W1 umgestellt, bisher nur ueber die allgemeine Pruefung abgedeckt)
    'pages/UsersPage.jsx',
    'components/settings/tabs/acme.tab.jsx',
    'components/settings/tabs/templates.tab.jsx',
    'components/settings/tabs/servers.tab.jsx',
]

const ROLE_DIALOG = /role\s*=\s*(?:"dialog"|'dialog'|\{\s*["']dialog["']\s*\})/

function walk(dir, out = []) {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
        const full = path.join(dir, entry.name)
        if (entry.isDirectory()) walk(full, out)
        else if (/\.(jsx?|tsx?)$/.test(entry.name)) out.push(full)
    }
    return out
}

function rel(file) {
    return path.relative(SRC, file).split(path.sep).join('/')
}

function dialogFiles() {
    return walk(SRC)
        .filter((f) => rel(f) !== HOOK_FILE)
        .filter((f) => ROLE_DIALOG.test(fs.readFileSync(f, 'utf8')))
        .map(rel)
        .sort()
}

// Problembeschreibung oder null, wenn die Datei den Hook korrekt nutzt.
export function hookUsageProblem(src) {
    if (!/import\s*\{[^}]*\buseDialogFocus\b[^}]*\}\s*from\s*['"][./]*(?:\.\.\/)*lib\/useDialogFocus(?:\.js)?['"]/.test(src)
        && !/import\s+useDialogFocus\s+from\s*['"][./]*lib\/useDialogFocus(?:\.js)?['"]/.test(src)) {
        return 'importiert useDialogFocus nicht aus lib/useDialogFocus'
    }
    const refs = [...src.matchAll(/const\s+(\w+)\s*=\s*useDialogFocus\(/g)].map((m) => m[1])
    if (refs.length === 0) return 'ruft useDialogFocus(...) nicht auf'
    if (!refs.some((name) => new RegExp(`ref=\\{\\s*${name}\\s*\\}`).test(src))) {
        return `haengt den Ref (${refs.join(', ')}) nicht an ein Element`
    }
    // eigene ESC-Behandlung neben dem Hook schliesst doppelt (bzw. ignoriert canClose)
    if (/['"]Escape['"]/.test(src)) return 'behandelt ESC zusaetzlich selbst (macht der Hook)'
    return null
}

test('a11y: jede Komponente mit role="dialog" nutzt useDialogFocus (oder steht begruendet in PENDING)', () => {
    const problems = []
    for (const file of dialogFiles()) {
        if (Object.hasOwn(PENDING, file)) continue
        const problem = hookUsageProblem(fs.readFileSync(path.join(SRC, file), 'utf8'))
        if (problem) problems.push(`${file}: ${problem}`)
    }
    assert.deepEqual(problems, [], 'Dialoge ohne gemeinsamen Fokus-Hook:\n' + problems.join('\n'))
})

test('a11y: die Dialoge von WS-W1-/WS-W2-NACHARBEIT, WS-W3-NACHARBEIT und 3.0.1 sind umgestellt, PENDING ist leer', () => {
    const files = dialogFiles()
    for (const file of REQUIRED) {
        assert.ok(files.includes(file), `${file}: role="dialog" fehlt`)
        assert.equal(hookUsageProblem(fs.readFileSync(path.join(SRC, file), 'utf8')), null, file)
        assert.equal(Object.hasOwn(PENDING, file), false, `${file} darf nicht in PENDING stehen`)
    }
    assert.deepEqual(Object.keys(PENDING), [], 'PENDING muss leer bleiben – neue Dialoge nutzen useDialogFocus')
})

test('a11y: die statische Pruefung erkennt fehlende Nutzung', () => {
    const ok = "import { useDialogFocus } from '../../lib/useDialogFocus'\nconst dialogRef = useDialogFocus({ onClose })\n<div ref={dialogRef} role=\"dialog\">"
    assert.equal(hookUsageProblem(ok), null)
    assert.match(hookUsageProblem('<div role="dialog">'), /importiert/)
    assert.match(hookUsageProblem("import { useDialogFocus } from '../lib/useDialogFocus.js'\n<div role=\"dialog\">"), /ruft/)
    assert.match(hookUsageProblem("import { useDialogFocus } from '../lib/useDialogFocus'\nconst r = useDialogFocus()\n<div role=\"dialog\">"), /Ref/)
    assert.match(hookUsageProblem(ok + "\nif (e.key === 'Escape') onClose()"), /ESC/)
})

// ------------------------------------------------------------------ Helfer mit Fake-Elementen
function el(name, { disabled = false, tabindex = null, hidden = false, inert = false, children = [] } = {}) {
    const node = {
        name,
        disabled,
        isConnected: true,
        focused: 0,
        children,
        focus() { this.focused++ },
        getAttribute(attr) { return attr === 'tabindex' ? tabindex : null },
        getClientRects() { return hidden ? [] : [{}] },
        closest(sel) {
            if (inert && sel.includes('[inert]')) return this
            if (sel === '[aria-modal="true"]') return this.modalParent || null
            return null
        },
        querySelectorAll() { return this.children },
        querySelector(sel) { return sel === '[data-autofocus]' ? (this.children.find((c) => c.autofocus) || null) : null },
        contains(other) { return other === this || this.children.includes(other) },
    }
    return node
}

test('isFocusable / getFocusableElements: deaktiviert, tabindex=-1, unsichtbar und inert fallen weg', () => {
    const a = el('a')
    const b = el('b', { disabled: true })
    const c = el('c', { tabindex: '-1' })
    const d = el('d', { hidden: true })
    const e = el('e', { inert: true })
    const f = el('f', { tabindex: '0' })
    assert.equal(isFocusable(null), false)
    assert.equal(isFocusable({}), false)
    const box = el('box', { children: [a, b, c, d, e, f] })
    assert.deepEqual(getFocusableElements(box).map((x) => x.name), ['a', 'f'])
    assert.deepEqual(getFocusableElements(null), [])
})

test('nextTrapTarget: Tab am Ende -> Anfang, Umschalt+Tab am Anfang -> Ende, von aussen hinein', () => {
    const [a, b, c] = [el('a'), el('b'), el('c')]
    const items = [a, b, c]
    assert.equal(nextTrapTarget(items, c), a)
    assert.equal(nextTrapTarget(items, a, { shiftKey: true }), c)
    assert.equal(nextTrapTarget(items, b), null)
    assert.equal(nextTrapTarget(items, b, { shiftKey: true }), null)
    assert.equal(nextTrapTarget(items, el('aussen')), a)
    assert.equal(nextTrapTarget(items, el('aussen'), { shiftKey: true }), c)
    assert.equal(nextTrapTarget([a], a), a)
    assert.equal(nextTrapTarget([], a), null)
})

test('pickInitialFocus: Ref vor data-autofocus vor erstem Element vor Dialog', () => {
    const first = el('first')
    const marked = el('marked')
    marked.autofocus = true
    const box = el('box', { children: [first, marked] })
    const preferred = el('preferred')
    assert.equal(pickInitialFocus(box, preferred), preferred)
    assert.equal(pickInitialFocus(box, el('weg', { disabled: true })), marked)
    assert.equal(pickInitialFocus(box, null), marked)
    marked.autofocus = false
    assert.equal(pickInitialFocus(box, null), first)
    const empty = el('empty')
    assert.equal(pickInitialFocus(empty, null), empty)
})

test('belongsToOtherModal: Tasten aus einem fremden Modal (z. B. Einmal-Secret darueber) werden ignoriert', () => {
    const mine = el('mine')
    const other = el('other')
    const target = el('btn')
    assert.equal(belongsToOtherModal(target, mine), false)
    target.modalParent = mine
    assert.equal(belongsToOtherModal(target, mine), false)
    target.modalParent = other
    assert.equal(belongsToOtherModal(target, mine), true)
    mine.children.push(other)  // fremdes Modal im eigenen Dialog verschachtelt
    assert.equal(belongsToOtherModal(target, mine), false)
    assert.equal(belongsToOtherModal(null, mine), false)
})

test('shouldRestoreFocus: zurueck nur, wenn der Ausloeser noch existiert und der Fokus nicht anderswo liegt', () => {
    const body = el('body')
    const dialog = el('dialog')
    const trigger = el('trigger')
    assert.equal(shouldRestoreFocus(trigger, body, dialog, body), true)
    assert.equal(shouldRestoreFocus(trigger, null, dialog, body), true)
    const inside = el('inside')
    dialog.children.push(inside)
    assert.equal(shouldRestoreFocus(trigger, inside, dialog, body), true)
    assert.equal(shouldRestoreFocus(trigger, el('neuerDialog'), dialog, body), false)
    trigger.isConnected = false
    assert.equal(shouldRestoreFocus(trigger, body, dialog, body), false)
    assert.equal(shouldRestoreFocus(body, body, dialog, body), false)
    assert.equal(shouldRestoreFocus(null, body, dialog, body), false)
})

test('Dialog-Stapel: nur der zuletzt geoeffnete Dialog reagiert', () => {
    const before = openDialogCount()
    const a = {}
    const b = {}
    const popA = pushDialog(a)
    assert.equal(isTopDialog(a), true)
    const popB = pushDialog(b)
    assert.equal(isTopDialog(a), false)
    assert.equal(isTopDialog(b), true)
    popB()
    assert.equal(isTopDialog(a), true)
    popA()
    popA()  // doppeltes Schliessen ist harmlos
    assert.equal(isTopDialog(a), false)
    assert.equal(openDialogCount(), before)
})

test('resolveOpener: fokussiertes Element, sonst nur ein gerade deaktivierter, kurz vorher verlassener Ausloeser (UI-SMOKE-3)', () => {
    const body = el('body')
    const btn = el('btn')
    const now = 1_000_000
    assert.equal(resolveOpener(btn, body, { el: el('alt'), blurredAt: now }, now), btn)
    // nichts fokussiert, Ausloeser deaktiviert und eben verlassen -> Ausloeser
    const disabled = el('save', { disabled: true })
    assert.equal(resolveOpener(body, body, { el: disabled, blurredAt: now - 200 }, now), disabled)
    // zu alt, nicht deaktiviert, nicht mehr im Dokument oder nie verlassen -> bisheriges Verhalten (body)
    assert.equal(resolveOpener(body, body, { el: disabled, blurredAt: now - OPENER_GRACE_MS - 1 }, now), body)
    assert.equal(resolveOpener(body, body, { el: el('aktiv'), blurredAt: now }, now), body)
    const gone = el('weg', { disabled: true })
    gone.isConnected = false
    assert.equal(resolveOpener(body, body, { el: gone, blurredAt: now }, now), body)
    assert.equal(resolveOpener(body, body, { el: disabled, blurredAt: null }, now), body)
    assert.equal(resolveOpener(null, body, { el: null, blurredAt: null }, now), null)
    assert.equal(resolveOpener(body, body, null, now), body)
})

test('shouldDeferRestore: warten nur bei einem deaktivierten Ausloeser im Dokument', () => {
    assert.equal(shouldDeferRestore(el('a')), false)
    assert.equal(shouldDeferRestore(el('b', { disabled: true })), true)
    const gone = el('c', { disabled: true })
    gone.isConnected = false
    assert.equal(shouldDeferRestore(gone), false)
    assert.equal(shouldDeferRestore(null), false)
})

// ------------------------------------------------------------------ WS-W3-NACHARBEIT (W2-NACHARBEIT 4.3/4.4)
const GLOBAL_KEYDOWN = /(?:window|document)\.addEventListener\(\s*['"]keydown['"]/

test('a11y: Dialoge haengen keine eigenen keydown-Listener an window/document (Strg/Cmd+Enter ueber den Hook)', () => {
    // Globale Listener reagierten auch, wenn ein anderer Dialog (Step-up, Einmal-Anzeige) darueber lag
    const problems = dialogFiles().filter((file) => GLOBAL_KEYDOWN.test(fs.readFileSync(path.join(SRC, file), 'utf8')))
    assert.deepEqual(problems, [], 'Dialoge mit globalem keydown-Listener:\n' + problems.join('\n'))
})

test('a11y: Mobile-Seitenleiste ist als Dialog ueber den Hook versorgt, Sprachliste nutzt den Dialog-Stapel', () => {
    const layout = fs.readFileSync(path.join(SRC, 'components/Layout.jsx'), 'utf8')
    assert.match(layout, /useDialogFocus\(\{\s*active:\s*sidebarOpen/)
    assert.match(layout, /ref=\{sidebarRef\}/)
    assert.match(layout, /role=\{sidebarOpen \? 'dialog' : undefined\}/)
    assert.equal(/['"]Escape['"]/.test(layout), false, 'Layout behandelt ESC nicht mehr selbst')
    assert.equal(GLOBAL_KEYDOWN.test(layout), false)
    const dropdown = fs.readFileSync(path.join(SRC, 'components/LanguageDropdown.jsx'), 'utf8')
    assert.match(dropdown, /pushDialog\(token\)/)
    assert.match(dropdown, /isTopDialog\(token\)/)
})

test('isSubmitShortcut: Strg/Cmd+Enter ohne Alt und ohne IME-Eingabe', () => {
    assert.equal(isSubmitShortcut({ key: 'Enter', ctrlKey: true }), true)
    assert.equal(isSubmitShortcut({ key: 'Enter', metaKey: true }), true)
    assert.equal(isSubmitShortcut({ key: 'Enter' }), false)
    assert.equal(isSubmitShortcut({ key: 'Enter', ctrlKey: true, altKey: true }), false)
    assert.equal(isSubmitShortcut({ key: 'Enter', ctrlKey: true, isComposing: true }), false)
    assert.equal(isSubmitShortcut({ key: 'a', ctrlKey: true }), false)
    assert.equal(isSubmitShortcut(null), false)
})

// ------------------------------------------------------------------ 3.0.1: Overlays und Dialog-Elemente
// Vollbild-Overlays ohne eigenes role="dialog" (Pfad relativ zu src/, mit Grund). Neue Overlays kommen nicht hierher.
const OVERLAY_EXCEPTIONS = Object.freeze({
    // Abdunklung hinter der Mobile-Seitenleiste; die Leiste selbst ist der Dialog (role nur im geoeffneten Zustand,
    // eigene Pruefung oben)
    'components/Layout.jsx': 'Seitenleiste mit bedingter Rolle, eigener Test',
})

// Kommentare entfernen, damit Erwaehnungen wie `fixed inset-0` oder role="dialog" in Erklaerungen nicht zaehlen.
// Blockkommentare nur nach Leerraum oder `{` (JSX), damit Zeichenketten wie '*/*' nichts verschlucken.
export function stripComments(src) {
    return String(src)
        .replace(/(^|[\s{])\/\*[\s\S]*?\*\//g, '$1')
        .replace(/^\s*\/\/.*$/gm, '')
}

// Oeffnendes JSX-Tag ab `start` (Position von `<`) bis zum passenden `>` – Klammern und Zeichenketten zaehlen mit,
// damit `=>` in `onClick={(e) => ...}` das Tag nicht vorzeitig beendet.
export function openingTagAt(src, start) {
    let depth = 0
    let quote = null
    for (let i = start + 1; i < src.length; i += 1) {
        const c = src[i]
        if (quote) {
            if (c === quote) quote = null
            continue
        }
        if (c === '"' || c === "'" || c === '`') quote = c
        else if (c === '{') depth += 1
        else if (c === '}') depth -= 1
        else if (c === '>' && depth === 0) return src.slice(start, i + 1)
    }
    return null
}

const ROLE_DIALOG_G = new RegExp(ROLE_DIALOG.source, 'g')

/** Oeffnende Tags aller Elemente mit statischem role="dialog" (ohne Kommentare). */
export function dialogTags(src) {
    const code = stripComments(src)
    const tags = []
    for (const m of code.matchAll(ROLE_DIALOG_G)) {
        const start = code.lastIndexOf('<', m.index)
        tags.push(start >= 0 ? openingTagAt(code, start) : null)
    }
    return tags
}

/** Anzahl der Vollbild-Overlays (`fixed inset-0`) im Code (ohne Kommentare). */
export function overlayCount(src) {
    return (stripComments(src).match(/\bfixed\s+inset-0\b/g) || []).length
}

const ARIA_MODAL_TRUE = /\baria-modal\s*=\s*(?:"true"|'true'|\{\s*true\s*\}|\{\s*["']true["']\s*\})/
const ARIA_LABELLEDBY = /\baria-labelledby\s*=\s*(?:"([^"]*)"|'([^']*)'|\{\s*([A-Za-z_$][\w$]*)\s*\}|(\{))/
const ARIA_LABEL = /\baria-label\s*=/
const REF_ATTR = /\bref\s*=\s*\{\s*([A-Za-z_$][\w$]*)\s*\}/

function escapeRe(text) {
    return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

// Probleme der Dialog-Elemente einer Datei (leere Liste = in Ordnung).
export function dialogElementProblems(src) {
    const code = stripComments(src)
    const hookRefs = new Set([...code.matchAll(/const\s+(\w+)\s*=\s*useDialogFocus\(/g)].map((m) => m[1]))
    const problems = []
    const usedRefs = new Map()
    dialogTags(src).forEach((tag, idx) => {
        const label = `Dialog ${idx + 1}`
        if (!tag) {
            problems.push(`${label}: Tag nicht lesbar`)
            return
        }
        if (!ARIA_MODAL_TRUE.test(tag)) problems.push(`${label}: aria-modal="true" fehlt`)
        const lb = tag.match(ARIA_LABELLEDBY)
        if (lb) {
            if (lb[4]) {
                problems.push(`${label}: aria-labelledby ist kein Bezeichner/keine Zeichenkette (nicht pruefbar)`)
            } else if (lb[3]) {
                if (!new RegExp(`\\bid=\\{\\s*${escapeRe(lb[3])}\\s*\\}`).test(code)) {
                    problems.push(`${label}: aria-labelledby={${lb[3]}}, aber kein Element mit id={${lb[3]}}`)
                }
            } else {
                const ids = (lb[1] ?? lb[2] ?? '').split(/\s+/).filter(Boolean)
                if (ids.length === 0) problems.push(`${label}: aria-labelledby ist leer`)
                for (const id of ids) {
                    if (!new RegExp(`\\bid=(?:"${escapeRe(id)}"|'${escapeRe(id)}')`).test(code)) {
                        problems.push(`${label}: aria-labelledby="${id}", aber kein Element mit dieser id`)
                    }
                }
            }
        } else if (!ARIA_LABEL.test(tag)) {
            problems.push(`${label}: weder aria-labelledby noch aria-label`)
        }
        const ref = tag.match(REF_ATTR)
        if (!ref) {
            problems.push(`${label}: kein ref`)
        } else if (!hookRefs.has(ref[1])) {
            problems.push(`${label}: ref={${ref[1]}} stammt nicht aus useDialogFocus`)
        } else if (usedRefs.has(ref[1])) {
            problems.push(`${label}: teilt den Ref ${ref[1]} mit Dialog ${usedRefs.get(ref[1])} (je Dialog ein Hook)`)
        } else {
            usedRefs.set(ref[1], idx + 1)
        }
    })
    return problems
}

function sourceFiles() {
    return walk(SRC).map(rel).filter((f) => f !== HOOK_FILE).sort()
}

test('a11y (3.0.1): jedes Vollbild-Overlay gehoert zu einem Dialog mit role="dialog" (oder steht in OVERLAY_EXCEPTIONS)', () => {
    const problems = []
    let overlays = 0
    for (const file of sourceFiles()) {
        const src = fs.readFileSync(path.join(SRC, file), 'utf8')
        const count = overlayCount(src)
        overlays += count
        if (count === 0 || Object.hasOwn(OVERLAY_EXCEPTIONS, file)) continue
        const dialogs = dialogTags(src).length
        if (dialogs < count) problems.push(`${file}: ${count} Overlay(s), aber nur ${dialogs} Element(e) mit role="dialog"`)
    }
    assert.ok(overlays >= REQUIRED.length, 'zu wenige Overlays gefunden – Suchmuster pruefen')
    assert.deepEqual(problems, [], 'Overlays ohne Dialog-Rolle:\n' + problems.join('\n'))
    for (const file of Object.keys(OVERLAY_EXCEPTIONS)) {
        assert.ok(fs.existsSync(path.join(SRC, file)), `${file}: Ausnahme ohne Datei – Eintrag entfernen`)
    }
})

test('a11y (3.0.1): jedes Dialog-Element hat aria-modal, einen Titel und seinen eigenen useDialogFocus-Ref', () => {
    const problems = []
    for (const file of dialogFiles()) {
        if (Object.hasOwn(PENDING, file)) continue
        for (const problem of dialogElementProblems(fs.readFileSync(path.join(SRC, file), 'utf8'))) {
            problems.push(`${file}: ${problem}`)
        }
    }
    assert.deepEqual(problems, [], 'Dialog-Elemente mit Maengeln:\n' + problems.join('\n'))
})

test('a11y (3.0.1): Benutzer-, ACME- und Vorlagen-Dialoge – je Overlay ein Dialog, ESC gesperrt waehrend des Speicherns', () => {
    // Datei -> erwartete Dialoge: aktiv-Zustand und Busy-Flag des Hooks (canClose: !busy)
    const expected = {
        'pages/UsersPage.jsx': [['showCreate', 'saving'], ['!!editZonesUser', 'saving']],
        'components/settings/tabs/acme.tab.jsx': [['acmeShowForm', 'savingAcmeToken']],
        'components/settings/tabs/templates.tab.jsx': [['showTemplateForm', 'savingTemplate']],
    }
    for (const [file, dialogs] of Object.entries(expected)) {
        const src = fs.readFileSync(path.join(SRC, file), 'utf8')
        assert.equal(dialogTags(src).length, dialogs.length, `${file}: Anzahl role="dialog"`)
        assert.equal(overlayCount(src), dialogs.length, `${file}: Anzahl Overlays`)
        assert.deepEqual(dialogElementProblems(src), [], file)
        assert.equal(hookUsageProblem(src), null, file)
        const calls = [...stripComments(src).matchAll(/useDialogFocus\(\{([^}]*)\}\)/g)].map((m) => m[1])
        assert.equal(calls.length, dialogs.length, `${file}: Anzahl useDialogFocus-Aufrufe`)
        dialogs.forEach(([activeExpr, busy], i) => {
            assert.match(calls[i], new RegExp(`\\bactive:\\s*${escapeRe(activeExpr)}\\s*[,}]?`), `${file}: Dialog ${i + 1} active`)
            assert.match(calls[i], new RegExp(`\\bcanClose:\\s*!${escapeRe(busy)}\\b`), `${file}: Dialog ${i + 1} canClose`)
            assert.match(calls[i], /\bonClose:\s*\w+/, `${file}: Dialog ${i + 1} onClose`)
        })
        // Fokus beim Oeffnen auf das erste sinnvolle Feld statt auf den Schliessen-Knopf
        assert.ok((src.match(/\bdata-autofocus\b/g) || []).length >= dialogs.length, `${file}: data-autofocus`)
    }
})

test('a11y (3.0.1): die Overlay- und Element-Pruefung erkennt Maengel', () => {
    const hookImport = "import { useDialogFocus } from '../lib/useDialogFocus'\n"
    const good = hookImport
        + 'const ref = useDialogFocus({ onClose })\nconst titleId = useId()\n'
        + '<div className="fixed inset-0 z-50" onClick={() => close()}>\n'
        + '  <div ref={ref} role="dialog" aria-modal="true" aria-labelledby={titleId} onClick={(e) => e.stopPropagation()}>\n'
        + '    <h2 id={titleId}>Titel</h2>\n  </div>\n</div>'
    assert.equal(overlayCount(good), 1)
    assert.equal(dialogTags(good).length, 1)
    assert.deepEqual(dialogElementProblems(good), [])
    // Overlay ohne Rolle (Zustand bis 3.0.0) und Erwaehnungen in Kommentaren
    const bare = '<div className="fixed inset-0 z-50">\n  <div className="glass-card">x</div>\n</div>'
    assert.equal(overlayCount(bare), 1)
    assert.equal(dialogTags(bare).length, 0)
    assert.equal(overlayCount('// Overlay `fixed inset-0` im Kommentar\n{/* role="dialog" fixed inset-0 */}'), 0)
    assert.equal(dialogTags('/* <div role="dialog"> */').length, 0)
    assert.equal(stripComments("const accept = '*/*'\nconst x = 1"), "const accept = '*/*'\nconst x = 1")
    // Tag endet nicht an `=>` innerhalb von Klammern
    assert.match(openingTagAt('<div onClick={(e) => e.x} role="dialog">rest', 0), /role="dialog">$/)
    // fehlende Attribute, falsche id, fremder oder geteilter Ref
    assert.match(dialogElementProblems(good.replace(' aria-modal="true"', '')).join('\n'), /aria-modal/)
    assert.match(dialogElementProblems(good.replace('id={titleId}', 'id="x"')).join('\n'), /kein Element mit id=\{titleId\}/)
    assert.match(dialogElementProblems(good.replace(' aria-labelledby={titleId}', '')).join('\n'), /weder aria-labelledby/)
    assert.deepEqual(dialogElementProblems(good.replace(' aria-labelledby={titleId}', ' aria-label="Titel"')), [])
    assert.deepEqual(dialogElementProblems(good.replace('aria-labelledby={titleId}', 'aria-labelledby="t1"').replace('id={titleId}', 'id="t1"')), [])
    assert.match(dialogElementProblems(good.replace('aria-labelledby={titleId}', 'aria-labelledby="t2"')).join('\n'), /"t2"/)
    assert.match(dialogElementProblems(good.replace('ref={ref}', 'ref={otherRef}')).join('\n'), /stammt nicht aus useDialogFocus/)
    assert.match(dialogElementProblems(good.replace('ref={ref} ', '')).join('\n'), /kein ref/)
    const twice = good + '\n<div ref={ref} role="dialog" aria-modal="true" aria-label="Zwei">y</div>'
    assert.match(dialogElementProblems(twice).join('\n'), /teilt den Ref ref/)
})

test('a11y (3.0.1): Vorlagen laden nach dem Speichern ohne Spinner nach (Fokus-Rueckgabe an "Bearbeiten" der Zeile)', () => {
    // Der Spinner ersetzte die Liste: der Ausloeser (Stift der Zeile) war beim Schliessen nicht mehr im Dokument,
    // useDialogFocus konnte den Fokus nicht zurueckgeben
    const src = stripComments(fs.readFileSync(path.join(SRC, 'components/settings/tabs/templates.tab.jsx'), 'utf8'))
    assert.match(src, /async function loadTemplates\(\{\s*quiet\s*=\s*false\s*\}\s*=\s*\{\}\)\s*\{\s*if\s*\(!quiet\)\s*setLoadingTemplates\(true\)/)
    assert.match(src, /closeTemplateModal\(\)\s*loadTemplates\(\{\s*quiet:\s*true\s*\}\)/)
})
