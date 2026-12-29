/**
 * Record-Definitionen der Zonenansicht (Felder, build/parse je Typ) – ohne React/i18n-Import, damit sie per
 * `node --test` pruefbar sind (tests/recordTypes.test.mjs). zoneDetailModel.js ergaenzt die (uebersetzten)
 * Validatoren und Schnellvorlagen und reicht alles von hier weiter.
 *
 * Immer ueber getRecordDef(typ) nachschlagen – unbekannte Typen (z. B. CERT/URI aus einem Import) bekommen einen
 * RDATA-Texteditor (F8-F04). Felder koennen `default` (Startwert, defaultFieldSet) und `select` (Auswahl) haben.
 * LUA (F15): Ziel-Typ (Auswahl, Default A) + Lua-Code; `lua: true` markiert die Definition. Vorlagen, Syntax-Hilfe,
 * Warnbox und Zeichenzaehler liefert die Formular-Erweiterung form-extensions/lua.ext.jsx; die reine Logik liegt in
 * lib/luaRecord.js.
 */
import { CAA_TAGS, buildCaa, defaultFieldSet, parseCaa, withTrailingDot } from '../lib/recordContent.js'
import { buildTxtContent, decodeRecordContent, parseTxtContent } from '../lib/dnsText.js'
import { LUA_TARGET_TYPES, buildLuaContent, parseLuaContent } from '../lib/luaRecord.js'

const text = (v) => String(v ?? '').trim()
const words = (content) => text(content).split(/\s+/)

function rdataRecord(typeKey, labelKey, overrides = {}) {
    // placeholderKey ist dynamisch (zoneDetail.rdataPh<TYP>); gerendert mit defaultValue '' (F8-F04)
    return {
        labelKey,
        rdataTypeKey: typeKey,
        fields: [
            {
                id: 'raw',
                labelKey: 'zoneDetail.fieldRdata',
                textarea: true,
                placeholderKey: `zoneDetail.rdataPh${typeKey}`,
            },
        ],
        build: (f) => f.raw.trim(),
        // Umlaute in "…" (z. B. NAPTR) lesbar; das Backend schreibt sie wieder als \DDD
        parse: (c) => ({ raw: decodeRecordContent(typeKey, c) }),
        ...overrides,
    }
}

// Host-Ziel als RDATA (ALIAS, DNAME): Punkt am Ende ergaenzen wie bei CNAME
const HOST_RDATA = { build: (f) => withTrailingDot(f.raw) }

export const RECORD_TYPES = {
    A: { labelKey: 'zoneDetail.recordA', label: 'A – IPv4', fields: [{ id: 'ipv4', labelKey: 'zoneDetail.fieldIpv4', label: 'IPv4-Adresse', placeholder: '192.0.2.10' }], build: f => text(f.ipv4), parse: c => ({ ipv4: c }) },
    AAAA: { labelKey: 'zoneDetail.recordAAAA', label: 'AAAA – IPv6', fields: [{ id: 'ipv6', labelKey: 'zoneDetail.fieldIpv6', label: 'IPv6-Adresse', placeholder: '2001:db8::1' }], build: f => text(f.ipv6), parse: c => ({ ipv6: c }) },
    CNAME: { labelKey: 'zoneDetail.recordCNAME', label: 'CNAME – Weiterleitung', fields: [{ id: 'target', labelKey: 'zoneDetail.fieldTarget', label: 'Ziel-Domain', placeholder: 'example.com.' }], build: f => withTrailingDot(f.target), parse: c => ({ target: c }) },
    MX: {
        labelKey: 'zoneDetail.recordMX', label: 'MX – Mailserver', fields: [
            { id: 'priority', labelKey: 'zoneDetail.fieldPriority', label: 'Priorität', placeholder: '10', type: 'number' },
            { id: 'mailserver', labelKey: 'zoneDetail.fieldMailserver', label: 'Mail-Server', placeholder: 'mail.example.com.' },
        ], build: f => `${text(f.priority)} ${withTrailingDot(f.mailserver)}`,
        parse: c => { const s = words(c); return { priority: s[0], mailserver: s[1] } }
    },
    TXT: { labelKey: 'zoneDetail.recordTXT', label: 'TXT – Text', fields: [{ id: 'text', labelKey: 'zoneDetail.fieldText', label: 'Text', placeholder: 'v=spf1 ...', textarea: true }], build: f => buildTxtContent(f.text), parse: c => ({ text: parseTxtContent(c) }) },
    NS: { labelKey: 'zoneDetail.recordNS', label: 'NS – Nameserver', fields: [{ id: 'ns', labelKey: 'zoneDetail.fieldNs', label: 'Nameserver', placeholder: 'ns1.example.com.' }], build: f => withTrailingDot(f.ns), parse: c => ({ ns: c }) },
    SOA: {
        labelKey: 'zoneDetail.recordSOA', label: 'SOA – Start of Authority', fields: [
            { id: 'mname', labelKey: 'zoneDetail.fieldMname', label: 'Primary NS', placeholder: 'ns1.example.com.' },
            { id: 'rname', labelKey: 'zoneDetail.fieldRname', label: 'Hostmaster Email', placeholder: 'hostmaster.example.com.' },
            { id: 'serial', labelKey: 'zoneDetail.fieldSerial', label: 'Serial', type: 'number' },
            { id: 'refresh', labelKey: 'zoneDetail.fieldRefresh', label: 'Refresh', type: 'number' },
            { id: 'retry', labelKey: 'zoneDetail.fieldRetry', label: 'Retry', type: 'number' },
            { id: 'expire', labelKey: 'zoneDetail.fieldExpire', label: 'Expire', type: 'number' },
            { id: 'minimum', labelKey: 'zoneDetail.fieldMinimum', label: 'Minimum TTL', type: 'number' },
        ], build: f => `${withTrailingDot(f.mname)} ${withTrailingDot(f.rname)} ${f.serial} ${f.refresh} ${f.retry} ${f.expire} ${f.minimum}`,
        parse: c => { const s = words(c); return { mname: s[0], rname: s[1], serial: s[2], refresh: s[3], retry: s[4], expire: s[5], minimum: s[6] } }
    },
    SRV: {
        labelKey: 'zoneDetail.recordSRV', label: 'SRV – Dienst', fields: [
            { id: 'pri', labelKey: 'zoneDetail.fieldPri', label: 'Priorität', placeholder: '10', type: 'number' },
            { id: 'weight', labelKey: 'zoneDetail.fieldWeight', label: 'Gewicht', placeholder: '5', type: 'number' },
            { id: 'port', labelKey: 'zoneDetail.fieldPort', label: 'Port', placeholder: '443', type: 'number' },
            { id: 'target', labelKey: 'zoneDetail.fieldTarget', label: 'Ziel', placeholder: 'server.example.com.' },
        ], build: f => `${text(f.pri)} ${text(f.weight)} ${text(f.port)} ${withTrailingDot(f.target)}`,
        parse: c => { const s = words(c); return { pri: s[0], weight: s[1], port: s[2], target: s[3] } }
    },
    CAA: {
        labelKey: 'zoneDetail.recordCAA', label: 'CAA – Zertifikat', fields: [
            { id: 'flag', labelKey: 'zoneDetail.fieldFlag', label: 'Flag', placeholder: '0', type: 'number', default: '0' },
            { id: 'tag', labelKey: 'zoneDetail.fieldTag', label: 'Tag', placeholder: 'issue', select: [...CAA_TAGS], default: 'issue' },
            { id: 'val', labelKey: 'zoneDetail.fieldVal', label: 'Wert', placeholder: 'letsencrypt.org' },
        ],
        // Wert in Anfuehrungszeichen, " und \ escaped; parse ist das Gegenstueck (F8-F03, N19)
        build: f => buildCaa(f),
        parse: c => parseCaa(c),
    },
    PTR: { labelKey: 'zoneDetail.recordPTR', label: 'PTR – Reverse', fields: [{ id: 'host', labelKey: 'zoneDetail.fieldHost', label: 'Hostname', placeholder: 'host.example.com.' }], build: f => withTrailingDot(f.host), parse: c => ({ host: c }) },
    TLSA: {
        labelKey: 'zoneDetail.recordTLSA', label: 'TLSA – DANE', fields: [
            { id: 'usage', labelKey: 'zoneDetail.fieldUsage', label: 'Usage', placeholder: '3', type: 'number' },
            { id: 'sel', labelKey: 'zoneDetail.fieldSel', label: 'Selector', placeholder: '1', type: 'number' },
            { id: 'match', labelKey: 'zoneDetail.fieldMatch', label: 'Matching', placeholder: '1', type: 'number' },
            { id: 'hash', labelKey: 'zoneDetail.fieldHash', label: 'Hash', placeholder: 'abc123...' },
        ], build: f => `${text(f.usage)} ${text(f.sel)} ${text(f.match)} ${String(f.hash ?? '').replace(/\s+/g, '')}`,
        parse: c => { const s = words(c); return { usage: s[0], sel: s[1], match: s[2], hash: s.slice(3).join('') } }
    },
    SSHFP: {
        labelKey: 'zoneDetail.recordSSHFP', label: 'SSHFP – SSH', fields: [
            { id: 'algo', labelKey: 'zoneDetail.fieldAlgo', label: 'Algo', placeholder: '4', type: 'number' },
            { id: 'fptype', labelKey: 'zoneDetail.fieldFptype', label: 'Hash-Typ', placeholder: '2', type: 'number' },
            { id: 'fp', labelKey: 'zoneDetail.fieldFp', label: 'Fingerprint', placeholder: 'abc...' },
        ], build: f => `${text(f.algo)} ${text(f.fptype)} ${String(f.fp ?? '').replace(/\s+/g, '')}`,
        parse: c => { const s = words(c); return { algo: s[0], fptype: s[1], fp: s.slice(2).join('') } }
    },
    ALIAS: rdataRecord('ALIAS', 'zoneDetail.recordALIAS', HOST_RDATA),
    LUA: {
        labelKey: 'zoneDetail.recordLUA', label: 'LUA', lua: true,
        fields: [
            { id: 'rtype', labelKey: 'lua.fieldTargetType', label: 'Ziel-Typ', select: [...LUA_TARGET_TYPES], default: 'A' },
            { id: 'code', labelKey: 'lua.fieldCode', label: 'Lua-Code', textarea: true, placeholderKey: 'lua.codePlaceholder' },
        ],
        build: (f) => buildLuaContent(f.rtype || 'A', f.code || ''),
        parse: (c) => { const p = parseLuaContent(c); return { rtype: p.rtype, code: p.code } },
    },
    DNAME: rdataRecord('DNAME', 'zoneDetail.recordDNAME', HOST_RDATA),
    LOC: rdataRecord('LOC', 'zoneDetail.recordLOC'),
    NAPTR: rdataRecord('NAPTR', 'zoneDetail.recordNAPTR'),
    DS: rdataRecord('DS', 'zoneDetail.recordDS'),
    DNSKEY: rdataRecord('DNSKEY', 'zoneDetail.recordDNSKEY'),
    NSEC: rdataRecord('NSEC', 'zoneDetail.recordNSEC'),
    NSEC3: rdataRecord('NSEC3', 'zoneDetail.recordNSEC3'),
    NSEC3PARAM: rdataRecord('NSEC3PARAM', 'zoneDetail.recordNSEC3PARAM'),
    RRSIG: rdataRecord('RRSIG', 'zoneDetail.recordRRSIG'),
    // SPF hat dasselbe Format wie TXT: Anfuehrungszeichen ergaenzt das Panel
    SPF: rdataRecord('SPF', 'zoneDetail.recordSPF', {
        build: (f) => buildTxtContent(f.raw),
        parse: (c) => ({ raw: parseTxtContent(c) }),
    }),
    HTTPS: rdataRecord('HTTPS', 'zoneDetail.recordHTTPS'),
    SVCB: rdataRecord('SVCB', 'zoneDetail.recordSVCB'),
    OPENPGPKEY: rdataRecord('OPENPGPKEY', 'zoneDetail.recordOPENPGPKEY'),
}

// LUA (F15 12.1-12): ein LUA-RRset darf mehrere Werte mit unterschiedlichen Ziel-Typen haben (z. B. A + AAAA)
export const MULTI_VALUE_OK = new Set(['A', 'AAAA', 'NS', 'TXT', 'MX', 'CAA', 'SRV', 'LUA'])

/**
 * Editor fuer Typen ohne eigenen Eintrag in RECORD_TYPES (z. B. CERT, URI, SMIMEA aus einem Import): RDATA als Text.
 * `unknown: true` -> Hinweis im Dialog, kein Klonen (das Backend nimmt beim Anlegen nur die Allowlist an).
 */
export function genericRecordDef(type) {
    const base = rdataRecord(type, null)
    return {
        ...base,
        label: type,
        unknown: true,
        fields: [{ id: 'raw', labelKey: 'zoneDetail.fieldRdata', textarea: true }],
    }
}

/** Record-Definition fuer einen Typ; nie undefined (unbekannte Typen -> genericRecordDef). */
export function getRecordDef(type) {
    return RECORD_TYPES[type] || genericRecordDef(String(type || ''))
}

/** Feldwerte eines bestehenden Werts (Startwerte + parse); nicht lesbarer Inhalt -> nur Startwerte. */
export function parseRecordFields(type, content) {
    const def = getRecordDef(type)
    try {
        return { ...defaultFieldSet(def), ...(def.parse ? def.parse(String(content ?? '')) : {}) }
    } catch (e) {
        console.warn('Could not parse record content:', e)
        return defaultFieldSet(def)
    }
}

/** Stehen in den Feldern noch genau die Werte aus dem gespeicherten Inhalt `original`? */
function isUnchanged(type, fields, original) {
    if (original === undefined || original === null || original === '') return false
    const before = parseRecordFields(type, original)
    const keys = new Set([...Object.keys(before), ...Object.keys(fields || {})])
    return [...keys].every((k) => String(before[k] ?? '') === String(fields?.[k] ?? ''))
}

/**
 * Wert zum Speichern. Hat der Nutzer die Felder gegenueber dem bestehenden Wert nicht angefasst (nur TTL, Name oder
 * "deaktiviert" geaendert), geht der Wert Zeichen fuer Zeichen unveraendert zurueck – sonst wuerde z. B. ein
 * LUA-Record aus mehreren "…"-Teilen beim Speichern zusammengefuegt.
 */
export function contentForSave(type, fields, original) {
    if (isUnchanged(type, fields, original)) return String(original)
    return getRecordDef(type).build(fields || {})
}

/**
 * Pruefergebnis eines Felds beim Bearbeiten: Hat der Nutzer das Wert-Set nicht angefasst, sperrt ein Fehler nicht, er
 * bleibt als Hinweis stehen. Der gespeicherte Wert geht dann unveraendert zurueck (contentForSave), und TTL oder
 * "deaktiviert" muessen sich aendern lassen (z. B. DNAME-Ziel 0/25.2.0.192.in-addr.arpa.).
 */
export function relaxUnchangedHint(hint, type, fields, original) {
    return hint?.error && isUnchanged(type, fields, original) ? hint.error : hint
}

// Typen, deren letztes Wort ein Host-Ziel ist
const HOST_TARGET_TYPES = new Set(['CNAME', 'NS', 'PTR', 'MX', 'SRV', 'ALIAS', 'DNAME'])
export const TEMPLATE_DEFAULT_MX_PRIO = 10

/** Host-Ziel einer Vorlage: '@' = neue Zone, ein Name ohne Punkt (z. B. mail) gehoert zur neuen Zone. */
function templateHost(host, zoneName) {
    const zone = withTrailingDot(zoneName)
    if (host === '@') return zone
    return host.includes('.') ? withTrailingDot(host) : `${host}.${zone}`
}

/** Feldwerte eines Vorlagen-Records fuer die Zone `zoneName` (MX ohne Prioritaet bekommt 10). */
export function templateRecordFields(rec, zoneName) {
    const type = String(rec?.type ?? '').toUpperCase()
    let content = text(rec?.content)
    if (HOST_TARGET_TYPES.has(type)) {
        const parts = words(content)
        parts.push(templateHost(parts.pop(), zoneName))
        if (type === 'MX' && parts.length === 1) parts.unshift(String(rec.prio ?? TEMPLATE_DEFAULT_MX_PRIO))
        if (type === 'SRV' && parts.length === 3 && rec.prio != null) parts.unshift(String(rec.prio))
        content = parts.join(' ')
    }
    return parseRecordFields(type, content)
}

/**
 * Wert eines Vorlagen-Records fuer die Zone `zoneName`: gleicher Weg wie im Record-Dialog (parse + build), also mit
 * Anfuehrungszeichen bei TXT/SPF/CAA und Punkt am Ende von Host-Zielen.
 */
export function templateRecordContent(rec, zoneName) {
    return getRecordDef(String(rec?.type ?? '').toUpperCase()).build(templateRecordFields(rec, zoneName))
}
