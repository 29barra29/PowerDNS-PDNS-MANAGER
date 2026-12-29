// Texte in Record-Werten (3.0.2), ohne React/i18n, per `node --test` pruefbar (tests/dnsText.test.mjs).
//
// PowerDNS liefert Texte in Praesentationsform: Bytes ab 128 als \DDD ("B\195\188ro" = "Büro"), \" und \\ als
// Escape, lange Texte als mehrere "…"-Teile mit hoechstens 255 Bytes. Ab PowerDNS 5.1 nimmt die API Umlaute nur
// noch in dieser Form an; das Backend wandelt beim Schreiben um (alle Typen ausser LUA). Hier geht es um die
// Gegenrichtung (Anzeige und Formulare) und um das Zerlegen langer Texte.
// Grundregel: nur UTF-8-Folgen, die ein sichtbares Zeichen ergeben, werden zu Zeichen. Alles andere (ungueltige
// Bytes, Steuer- und unsichtbare Zeichen, ASCII-Escapes) bleibt als \DDD stehen, damit nichts verloren geht.

/** Hoechstlaenge eines "…"-Teils in Bytes (RFC 1035) */
export const TXT_STRING_MAX_BYTES = 255

const encoder = new TextEncoder()
const NON_ASCII_RE = /[^\x00-\x7f]/ // eslint-disable-line no-control-regex
const NON_ASCII_ALL_RE = /[^\x00-\x7f]+/g // eslint-disable-line no-control-regex
const DDD_RE = /^\d{3}$/
// Steuer-, Format- und nicht zugewiesene Zeichen sowie alle Leerzeichen ausser dem normalen
const INVISIBLE_RE = /[\p{C}\p{Z}]/u
// ein "…"-Teil; Escapes zaehlen als Paar
const QUOTED = '"(?:[^"\\\\]|\\\\[\\s\\S])*"'
const QUOTED_LIST_RE = new RegExp(`^\\s*${QUOTED}(?:\\s*${QUOTED})*\\s*$`)
const QUOTED_RE = new RegExp(QUOTED, 'g')

/** Laenge in UTF-8-Bytes */
export function utf8Length(text) {
    return encoder.encode(String(text ?? '')).length
}

export function hasNonAscii(text) {
    return NON_ASCII_RE.test(String(text ?? ''))
}

const dddOf = (byte) => `\\${String(byte).padStart(3, '0')}`

/**
 * Text in Einheiten zerlegen: { raw, bytes, byte }.
 * \DDD (<= 255) -> byte = Wert, 1 Byte; \X -> Paar mit der Laenge von X; einzelner \ am Ende -> byte null, lone true.
 */
function tokenize(text) {
    const s = String(text ?? '')
    const out = []
    let i = 0
    while (i < s.length) {
        if (s[i] === '\\') {
            const digits = s.slice(i + 1, i + 4)
            if (DDD_RE.test(digits) && Number(digits) <= 255) {
                out.push({ raw: s.slice(i, i + 4), bytes: 1, byte: Number(digits) })
                i += 4
                continue
            }
            if (i + 1 >= s.length) {
                out.push({ raw: '\\', bytes: 1, byte: null, lone: true })
                break
            }
            const next = String.fromCodePoint(s.codePointAt(i + 1))
            out.push({ raw: `\\${next}`, bytes: utf8Length(next), byte: null })
            i += 1 + next.length
            continue
        }
        const ch = String.fromCodePoint(s.codePointAt(i))
        out.push({ raw: ch, bytes: utf8Length(ch), byte: null })
        i += ch.length
    }
    return out
}

function utf8SequenceLength(lead) {
    if (lead >= 0xc2 && lead <= 0xdf) return 2
    if (lead >= 0xe0 && lead <= 0xef) return 3
    if (lead >= 0xf0 && lead <= 0xf4) return 4
    return 0
}

/** UTF-8-Zeichen aus \DDD-Einheiten ab Position `at`: { char, length } oder null (keine gueltige Folge) */
function utf8At(tokens, at) {
    const lead = tokens[at]?.byte
    const length = lead === null || lead === undefined ? 0 : utf8SequenceLength(lead)
    if (!length) return null
    const bytes = tokens.slice(at, at + length).map((x) => x.byte)
    if (bytes.length < length || bytes.some((b) => b === null || b === undefined)) return null
    try {
        // ignoreBOM: ein BOM soll als (unsichtbares) Zeichen ankommen, sonst wuerde es hier verschluckt
        return { char: new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(new Uint8Array(bytes)), length }
    } catch {
        return null
    }
}

/** \DDD-Folgen, die ein sichtbares UTF-8-Zeichen ergeben, in das Zeichen wandeln; der Rest bleibt unveraendert. */
export function decodeUtf8Escapes(text) {
    const s = String(text ?? '')
    if (!s.includes('\\')) return s
    const tokens = tokenize(s)
    let out = ''
    for (let i = 0; i < tokens.length;) {
        const hit = utf8At(tokens, i)
        if (hit && !INVISIBLE_RE.test(hit.char)) {
            out += hit.char
            i += hit.length
        } else {
            out += tokens[i].raw
            i += 1
        }
    }
    return out
}

/** Gegenrichtung: jedes Zeichen ausserhalb von ASCII als \DDD je UTF-8-Byte (wie das Backend beim Schreiben). */
export function encodeUtf8Escapes(text) {
    return String(text ?? '').replace(NON_ASCII_ALL_RE, (run) => Array.from(encoder.encode(run), dddOf).join(''))
}

/**
 * Wert fuer die Anzeige: Umlaute innerhalb von "…" lesbar machen. Ausserhalb der Anfuehrungszeichen stehen Namen und
 * Zahlen – dort bleiben Escapes stehen (ein Umlaut waere in einem DNS-Namen falsch). LUA-Code bleibt unveraendert:
 * Dort ist \DDD ein Lua-Escape.
 */
export function decodeRecordContent(type, content) {
    const s = String(content ?? '')
    if (type === 'LUA' || !s.includes('\\')) return s
    return s.replace(QUOTED_RE, (part) => `"${decodeUtf8Escapes(part.slice(1, -1))}"`)
}

/** Vergleichsschluessel: "Büro" und "B\195\188ro" sind derselbe Wert (LUA: Text unveraendert). */
export function recordContentKey(type, content) {
    const s = String(content ?? '')
    return type === 'LUA' ? s : encodeUtf8Escapes(s)
}

/** Teile einer reinen Folge "a" "b" … (ohne Anfuehrungszeichen, Escapes unveraendert) oder null. */
export function splitQuotedStrings(text) {
    const s = String(text ?? '')
    if (!QUOTED_LIST_RE.test(s)) return null
    return s.match(QUOTED_RE).map((part) => part.slice(1, -1))
}

/**
 * Text in Teile mit hoechstens `max` UTF-8-Bytes zerlegen. Zeichen, Escapes und \DDD-Folgen eines Zeichens bleiben
 * zusammen. Leerer Text -> [''].
 */
export function chunkTxt(text, max = TXT_STRING_MAX_BYTES) {
    const tokens = tokenize(text)
    const parts = []
    let current = ''
    let size = 0
    for (let i = 0; i < tokens.length;) {
        const length = utf8At(tokens, i)?.length || 1
        const unit = tokens.slice(i, i + length)
        const bytes = unit.reduce((sum, x) => sum + x.bytes, 0)
        if (size && size + bytes > max) {
            parts.push(current)
            current = ''
            size = 0
        }
        current += unit.map((x) => x.raw).join('')
        size += bytes
        i += length
    }
    parts.push(current)
    return parts
}

/** Anfuehrungszeichen und einen einzelnen \ am Ende escapen; vorhandene Escapes (\", \\, \DDD) bleiben. */
function escapeTxt(text) {
    return tokenize(text).map((x) => {
        if (x.lone) return '\\\\'
        return x.raw === '"' ? '\\"' : x.raw
    }).join('')
}

// Zeilenumbrueche am Anfang/Ende entstehen beim Einfuegen und gehoeren nie zum Wert
const stripOuterBreaks = (text) => String(text ?? '').replace(/^[\r\n]+|[\r\n]+$/g, '')

function txtStrings(text) {
    const s = stripOuterBreaks(text)
    const quoted = splitQuotedStrings(s)
    const source = quoted || [escapeTxt(s)]
    return { quoted: !!quoted, parts: source.flatMap((part) => chunkTxt(part)) }
}

/**
 * TXT/SPF-Wert bauen: "…", ab 255 Bytes mehrere Teile "…" "…". Eingaben, die schon aus "…"-Teilen bestehen, behalten
 * ihre Aufteilung (nur zu lange Teile werden zerlegt).
 */
export function buildTxtContent(text) {
    return txtStrings(text).parts.map((part) => `"${part}"`).join(' ')
}

/**
 * Pruefung im Formular: { bytes, parts, quoted, problem }
 * problem: 'empty' | 'lineBreak' (Umbruch im Text) | 'quotes' (beginnt mit ", ist aber keine Folge aus "…"-Teilen).
 */
export function analyzeTxt(text) {
    const s = stripOuterBreaks(text)
    if (!s.trim()) return { bytes: 0, parts: 0, quoted: false, problem: 'empty' }
    const { quoted, parts } = txtStrings(s)
    const bytes = parts.reduce((sum, part) => sum + tokenize(part).reduce((n, x) => n + x.bytes, 0), 0)
    let problem = null
    if (!quoted && s.trimStart().startsWith('"')) problem = 'quotes'
    else if (quoted ? parts.some((part) => /[\r\n]/.test(part)) : /[\r\n]/.test(s)) problem = 'lineBreak'
    return { bytes, parts: parts.length, quoted, problem }
}

/**
 * TXT/SPF-Wert fuer das Eingabefeld: ohne Anfuehrungszeichen, Umlaute lesbar, lange Texte in einem Stueck.
 * Ergibt die kurze Form beim Speichern nicht wieder denselben Wert (eigene Aufteilung, z. B. DNS-SD "a=1" "b=2"),
 * bleibt die Schreibweise mit Anfuehrungszeichen stehen.
 */
export function parseTxtContent(content) {
    const s = String(content ?? '')
    const strings = splitQuotedStrings(s)
    if (!strings) return s
    const target = strings.map((part) => `"${encodeUtf8Escapes(part)}"`).join(' ')
    const joined = decodeUtf8Escapes(strings.join(''))
    const plain = tokenize(joined).map((x) => (x.raw === '\\"' ? '"' : x.raw)).join('')
    const rebuilds = (value) => encodeUtf8Escapes(buildTxtContent(value)) === target
    // Beginnt der Text selbst mit ", bleibt \" stehen: Die kurze Form saehe aus wie ein Wert mit Anfuehrungszeichen
    // und die Pruefung (analyzeTxt: quotes) sperrte das Speichern
    if (!plain.trimStart().startsWith('"') && rebuilds(plain)) return plain
    if (rebuilds(joined)) return joined
    return strings.map((part) => `"${decodeUtf8Escapes(part)}"`).join(' ')
}
