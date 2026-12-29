// Rechenteil der Tab-Leiste (components/common/TabList.jsx), ohne DOM: per node --test pruefbar.

/** Zielindex fuer Pfeiltasten (mit Umlauf), Pos1 und Ende; null = Taste gehoert nicht der Leiste */
export function nextTabIndex(key, index, count) {
    if (count < 1) return null
    if (key === 'ArrowRight') return (index + 1) % count
    if (key === 'ArrowLeft') return (index - 1 + count) % count
    if (key === 'Home') return 0
    if (key === 'End') return count - 1
    return null
}

/**
 * Braucht die Leiste Pfeilknoepfe, und in welche Richtung geht es weiter? `needed` gegen `available` (Leiste ohne Knoepfe):
 * Gegen den Scrollbereich gemessen wuerden die Knoepfe sich selbst ein- und ausschalten. 1 px Toleranz fuer Bruchteile.
 */
export function scrollEdges({ needed, available, scrollLeft, scrollWidth, clientWidth }) {
    const overflow = needed > available + 1
    return {
        overflow,
        left: overflow && scrollLeft > 1,
        right: overflow && scrollLeft + clientWidth < scrollWidth - 1,
    }
}

/** scrollLeft, bei dem ein Tab in der Mitte steht (der Browser begrenzt nach oben selbst) */
export function scrollLeftFor({ offset, width, clientWidth }) {
    return Math.max(0, Math.round(offset - (clientWidth - width) / 2))
}
