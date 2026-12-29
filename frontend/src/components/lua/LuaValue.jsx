import { luaChunkCount, parseLuaContent } from '../../lib/luaRecord.js'

// Wert eines LUA-Records in der Tabelle (F15 6.5-4): Ziel-Typ als kleines Badge, daneben der Lua-Code ohne die
// umschliessenden Anfuehrungszeichen. Unparsebarer Inhalt und Werte aus mehreren "…"-Teilen (extern angelegt; ob
// PowerDNS sie mit oder ohne Leerzeichen verbindet, haengt von der Version ab) erscheinen unveraendert.
export default function LuaValue({ content }) {
    const p = parseLuaContent(content)
    if (!p.parsed || luaChunkCount(content) > 1) return <>{content}</>
    return (
        <span className="inline-flex items-start gap-0">
            <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-bg-secondary border border-border mr-2 shrink-0 font-sans">
                {p.rtype}
            </span>
            <code className="font-mono text-xs whitespace-pre-wrap break-all">{p.code}</code>
        </span>
    )
}
