/**
 * Gemeinsame Validatoren und Schnellvorlagen für die Zonendetail-Ansicht; die Record-Definitionen (RECORD_TYPES,
 * getRecordDef …) liegen in recordTypes.js und werden hier weitergereicht.
 *
 * Validatoren: FIELD_VALIDATORS[typ][feld](wert, set) -> '' | Warn-String | { error }. `set` ist das ganze Wert-Set
 * des Formulars (z. B. fuer Felder, deren Pruefung von einem anderen Feld abhaengt, F15 LUA).
 */
import i18n from '../i18n'
import { IPV4_RE, isValidIPv6 } from '../lib/ip.js'
import { analyzeTxt } from '../lib/dnsText.js'
import { toPunycode } from '../lib/dnsName.js'
import { CAA_COMMON_TAGS, CAA_TAGS, classifyHostname, defaultFieldSet } from '../lib/recordContent.js'
import { LUA_MAX_CONTENT_LENGTH, analyzeLuaCode } from '../lib/luaRecord.js'

export { defaultFieldSet }
export * from './recordTypes.js'

const _t = (key, vars) => i18n.t(key, vars)

const HEX_RE = /^[0-9a-fA-F]+$/

function validateIPv4(v) {
    const s = (v || '').trim()
    if (!s) return { error: _t('zoneDetail.enterIpv4') }
    if (!IPV4_RE.test(s)) return { error: _t('zoneDetail.invalidIpv4') }
    return ''
}

function validateIPv6(v) {
    const s = (v || '').trim()
    if (!s) return { error: _t('zoneDetail.enterIpv6') }
    if (!isValidIPv6(s)) return { error: _t('zoneDetail.invalidIpv6') }
    return ''
}

// Hostname-Ziel (F8-F10): '.' ist nur mit allowRoot erlaubt (Null-MX/SRV, RFC 7505/2782) und nur ein Hinweis;
// einlabelige Namen sind eine Warnung, kein Fehler; Punycode-TLDs sind gueltig.
function validateFqdn(v, { allowRoot = false } = {}) {
    switch (classifyHostname(v, { allowRoot })) {
        case 'root': return _t('zoneDetail.nullTargetHint')
        case 'empty': return { error: _t('zoneDetail.enterHostname') }
        case 'valid': return ''
        case 'singleLabel': return _t('zoneDetail.singleLabelHostWarning')
        case 'nonAscii': return { error: _t('zoneDetail.hostNonAscii', { suggestion: toPunycode(v) }) }
        default: return { error: _t('zoneDetail.invalidHostname') }
    }
}

function validateInt(v, { min, max } = {}) {
    const s = String(v ?? '').trim()
    if (!s) return { error: _t('zoneDetail.enterNumber') }
    if (!/^\d+$/.test(s)) return { error: _t('zoneDetail.onlyDigits') }
    const n = parseInt(s, 10)
    if (typeof min === 'number' && n < min) return { error: _t('zoneDetail.minValue', { min }) }
    if (typeof max === 'number' && n > max) return { error: _t('zoneDetail.maxValue', { max }) }
    return ''
}

function validateHex(v) {
    const s = (v || '').replace(/\s+/g, '')
    if (!s) return { error: _t('zoneDetail.enterHex') }
    if (!HEX_RE.test(s)) return { error: _t('zoneDetail.onlyHex') }
    if (s.length % 2 !== 0) return _t('zoneDetail.hexLengthEven')
    return ''
}

// TXT/SPF: gezaehlt wird in UTF-8-Bytes (ein Umlaut = 2); ab 256 Bytes teilt buildTxtContent den Text auf
function validateTxt(v) {
    const { bytes, parts, quoted, problem } = analyzeTxt(v)
    if (problem === 'empty') return { error: _t('zoneDetail.enterText') }
    if (problem === 'quotes') return { error: _t('zoneDetail.txtQuotesUnbalanced') }
    if (problem === 'lineBreak') return { error: _t('zoneDetail.txtLineBreak') }
    if (parts > 1 && !quoted) return _t('zoneDetail.txtTooLong', { bytes, count: parts })
    return ''
}

/** LUA-Code (F15 6.3): erster Fehler als { error }, sonst die erste Warnung als Text, sonst ''. */
export function luaCodeHint(rtype, code) {
    const { errors, warnings } = analyzeLuaCode(rtype, code)
    if (errors.length) return { error: _t(`lua.err.${errors[0]}`, { max: LUA_MAX_CONTENT_LENGTH }) }
    if (warnings.length) return _t(`lua.warn.${warnings[0]}`)
    return ''
}

function validateCaaTag(v) {
    if (!v) return { error: _t('zoneDetail.tagMissing') }
    if (!CAA_TAGS.includes(v)) return _t('zoneDetail.unusualCaaTag', { tag: v, common: CAA_COMMON_TAGS.join(', ') })
    return ''
}

export const FIELD_VALIDATORS = {
    A: { ipv4: validateIPv4 },
    AAAA: { ipv6: validateIPv6 },
    CNAME: { target: (v) => validateFqdn(v) },
    NS: { ns: (v) => validateFqdn(v) },
    PTR: { host: (v) => validateFqdn(v) },
    MX: {
        priority: (v) => validateInt(v, { min: 0, max: 65535 }),
        mailserver: (v) => validateFqdn(v, { allowRoot: true }),
    },
    SRV: {
        pri: (v) => validateInt(v, { min: 0, max: 65535 }),
        weight: (v) => validateInt(v, { min: 0, max: 65535 }),
        port: (v) => validateInt(v, { min: 1, max: 65535 }),
        target: (v) => validateFqdn(v, { allowRoot: true }),
    },
    TXT: { text: validateTxt },
    SPF: { raw: validateTxt },
    ALIAS: { raw: (v) => validateFqdn(v) },
    DNAME: { raw: (v) => validateFqdn(v) },
    CAA: {
        flag: (v) => validateInt(v, { min: 0, max: 255 }),
        tag: validateCaaTag,
    },
    TLSA: {
        usage: (v) => validateInt(v, { min: 0, max: 3 }),
        sel: (v) => validateInt(v, { min: 0, max: 1 }),
        match: (v) => validateInt(v, { min: 0, max: 2 }),
        hash: validateHex,
    },
    LUA: {
        // Ziel-Typ-Fehler meldet das Code-Feld mit (analyzeLuaCode prueft beides)
        code: (v, set) => luaCodeHint(set?.rtype || 'A', v),
    },
    SSHFP: {
        algo: (v) => validateInt(v, { min: 1, max: 6 }),
        fptype: (v) => validateInt(v, { min: 1, max: 2 }),
        fp: validateHex,
    },
    SOA: {
        mname: (v) => validateFqdn(v),
        // Punkt im Postfachnamen steht als \. (z. B. max\.muster.example.com.)
        rname: (v) => validateFqdn(String(v ?? '').replace(/\\\./g, '-')),
        serial: (v) => validateInt(v, { min: 0 }),
        refresh: (v) => validateInt(v, { min: 0 }),
        retry: (v) => validateInt(v, { min: 0 }),
        expire: (v) => validateInt(v, { min: 0 }),
        minimum: (v) => validateInt(v, { min: 0 }),
    },
}

const APEX_FORBIDDEN = {
    CNAME: () => _t('zoneDetail.apexCnameForbidden'),
    DS: () => _t('zoneDetail.apexDsForbidden'),
    DNAME: () => _t('zoneDetail.apexDnameWarning'),
}

export function getApexWarning(name, type) {
    if (name !== '@') return null
    const msg = APEX_FORBIDDEN[type]
    if (msg) return { kind: 'error', text: msg() }
    if (type === 'PTR') return { kind: 'warn', text: _t('zoneDetail.apexPtrWarning') }
    return null
}

export function buildQuickTemplates(zoneName) {
    return [
        {
            id: 'spf',
            label: _t('zoneDetail.quickSpfLabel'),
            type: 'TXT',
            name: '@',
            ttl: '3600',
            fields: { text: 'v=spf1 mx -all' },
            note: _t('zoneDetail.quickSpfNote'),
        },
        {
            id: 'dmarc',
            label: _t('zoneDetail.quickDmarcLabel'),
            type: 'TXT',
            name: '_dmarc',
            ttl: '3600',
            fields: { text: `v=DMARC1; p=quarantine; rua=mailto:postmaster@${zoneName}` },
            note: _t('zoneDetail.quickDmarcNote'),
        },
        {
            id: 'dkim',
            label: _t('zoneDetail.quickDkimLabel'),
            type: 'TXT',
            name: 'default._domainkey',
            ttl: '3600',
            fields: { text: 'v=DKIM1; k=rsa; p=YOUR_BASE64_PUBLIC_KEY' },
            note: _t('zoneDetail.quickDkimNote'),
        },
        {
            id: 'mta-sts',
            label: _t('zoneDetail.quickMtaStsLabel'),
            type: 'TXT',
            name: '_mta-sts',
            ttl: '3600',
            fields: { text: 'v=STSv1; id=20240101000000Z' },
            note: _t('zoneDetail.quickMtaStsNote'),
        },
        {
            id: 'tls-rpt',
            label: _t('zoneDetail.quickTlsRptLabel'),
            type: 'TXT',
            name: '_smtp._tls',
            ttl: '3600',
            fields: { text: `v=TLSRPTv1; rua=mailto:postmaster@${zoneName}` },
            note: '',
        },
        {
            id: 'caa',
            label: _t('zoneDetail.quickCaaLabel'),
            type: 'CAA',
            name: '@',
            ttl: '3600',
            fields: { flag: '0', tag: 'issue', val: 'letsencrypt.org' },
            note: '',
        },
        {
            id: 'tlsa-mail',
            label: _t('zoneDetail.quickTlsaMailLabel'),
            type: 'TLSA',
            name: '_25._tcp.mail',
            ttl: '3600',
            fields: { usage: '3', sel: '1', match: '1', hash: 'YOUR_SHA256_FINGERPRINT' },
            note: _t('zoneDetail.quickTlsaMailNote'),
        },
    ]
}
