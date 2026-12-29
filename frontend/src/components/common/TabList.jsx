import { useEffect, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { nextTabIndex, scrollEdges, scrollLeftFor } from '../../lib/tabScroll.js'

// Tab-Leiste (WAI-ARIA Tabs) fuer Einstellungen und Zonenansicht. tabs: [{ id, label, icon?, badge? }].
// - Passt sie nicht ins Fenster, scrollt sie waagerecht und zeigt links und rechts Pfeilknoepfe (3.0.2; vorher war nicht
//   zu sehen, dass es weitere Tabs gibt). Mit `wrap` bricht sie ab 1024 px stattdessen um. Der aktive Tab ist immer im
//   Bild. Die Knoepfe sind fuer Maus und Finger; mit der Tastatur scrollt der Fokus.
// - Tastatur: ein Tabstopp, Pfeiltasten/Pos1/Ende. `automatic` wechselt dabei sofort den Tab; sonst wandert nur der Fokus
//   und Enter/Leertaste oeffnet (Einstellungen: jeder geoeffnete Tab laedt seine Daten).
const VARIANTS = {
    pill: {
        bar: 'p-1 bg-bg-secondary rounded-xl border border-border',
        tab: 'px-4 py-2.5 rounded-lg transition-all',
        on: 'bg-accent/20 text-accent-light',
        off: 'text-text-muted hover:text-text-primary hover:bg-bg-hover',
    },
    underline: {
        bar: 'border-b border-border',
        list: '-mb-px',
        tab: 'px-3 sm:px-4 py-2 border-b-2 transition-colors',
        on: 'border-accent text-text-primary',
        off: 'border-transparent text-text-muted hover:text-text-primary',
    },
}

function ScrollButton({ side, disabled, onClick }) {
    const Icon = side === 'left' ? ChevronLeft : ChevronRight
    return (
        <button
            type="button"
            aria-hidden="true"
            tabIndex={-1}
            data-tab-scroll={side}
            disabled={disabled}
            onClick={onClick}
            className="shrink-0 w-8 flex items-center justify-center rounded-lg text-text-primary bg-bg-hover hover:bg-accent/30 transition-colors disabled:opacity-30 disabled:hover:bg-bg-hover"
        >
            <Icon className="w-4 h-4" />
        </button>
    )
}

export default function TabList({
    tabs, active, onChange, label, tabId, panelId, variant = 'pill', wrap = false, automatic = false,
}) {
    const style = VARIANTS[variant]
    const barRef = useRef(null)
    const listRef = useRef(null)
    const refs = useRef({})
    const [edges, setEdges] = useState({ overflow: false, left: false, right: false })
    const [focusId, setFocusId] = useState(null)
    const list = Array.isArray(tabs) ? tabs : []
    const ids = list.map((tab) => tab.id).join(' ')
    const stopId = list.some((tab) => tab.id === focusId) ? focusId : active

    // Breite der Tabs gegen die der ganzen Leiste (nicht des Scrollbereichs: der wird mit den Knoepfen schmaler)
    useEffect(() => {
        const bar = barRef.current
        const el = listRef.current
        if (!bar || !el) return undefined
        const measure = () => {
            const next = scrollEdges({
                needed: Math.max(0, ...[...el.children].map((c) => c.offsetLeft + c.offsetWidth)),
                available: bar.clientWidth - parseFloat(getComputedStyle(bar).paddingLeft) * 2,
                scrollLeft: el.scrollLeft, scrollWidth: el.scrollWidth, clientWidth: el.clientWidth,
            })
            setEdges((prev) => (['overflow', 'left', 'right'].every((k) => prev[k] === next[k]) ? prev : next))
        }
        const observer = new ResizeObserver(measure)
        for (const node of [bar, el, ...el.children]) observer.observe(node)
        el.addEventListener('scroll', measure, { passive: true })
        return () => { observer.disconnect(); el.removeEventListener('scroll', measure) }
    }, [ids])

    // Aktiven Tab in die Mitte holen; nur die Leiste scrollt, nicht die Seite
    useEffect(() => {
        const el = listRef.current
        const tab = refs.current[active]
        if (!el || !tab || el.scrollWidth <= el.clientWidth) return
        el.scrollLeft = scrollLeftFor({ offset: tab.offsetLeft, width: tab.offsetWidth, clientWidth: el.clientWidth })
    }, [active, edges.overflow])

    function page(direction) {
        const el = listRef.current
        el?.scrollBy({ left: direction * Math.max(120, el.clientWidth * 0.7), behavior: 'smooth' })
    }

    function onKeyDown(e, index) {
        const next = nextTabIndex(e.key, index, list.length)
        if (next === null) return
        e.preventDefault()
        const { id } = list[next]
        setFocusId(id)
        refs.current[id]?.focus()
        if (automatic) onChange(id)
    }

    return (
        <div ref={barRef} className={`flex gap-1 ${style.bar}`}>
            {edges.overflow && <ScrollButton side="left" disabled={!edges.left} onClick={() => page(-1)} />}
            <div
                ref={listRef}
                role="tablist"
                aria-label={label}
                className={`relative flex gap-1 flex-1 min-w-0 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden ${style.list || ''} ${wrap ? 'lg:flex-wrap' : ''}`}
            >
                {list.map((tab, index) => {
                    const selected = tab.id === active
                    return (
                        <button
                            key={tab.id}
                            ref={(el) => { refs.current[tab.id] = el }}
                            type="button"
                            role="tab"
                            id={tabId?.(tab.id)}
                            aria-selected={selected}
                            aria-controls={selected ? panelId?.(tab.id) : undefined}
                            tabIndex={tab.id === stopId ? 0 : -1}
                            onClick={() => { setFocusId(null); onChange(tab.id) }}
                            onBlur={() => setFocusId(null)}
                            onKeyDown={(e) => onKeyDown(e, index)}
                            className={`flex items-center gap-2 text-sm font-medium whitespace-nowrap shrink-0 focus-visible:-outline-offset-2 ${style.tab} ${selected ? style.on : style.off}`}
                        >
                            {tab.icon && <tab.icon className="w-4 h-4 shrink-0" aria-hidden="true" />}
                            {tab.label}
                            {tab.badge}
                        </button>
                    )
                })}
            </div>
            {edges.overflow && <ScrollButton side="right" disabled={!edges.right} onClick={() => page(1)} />}
        </div>
    )
}
