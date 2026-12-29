import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AlertCircle, AlertTriangle, Info, Loader2, Wand2 } from 'lucide-react'
import api from '../../api'
import { followUpMessages, hintText, sortedHints } from '../../zoneDetail/dnssecModel.js'
import {
    NSEC3_LEGACY_APPLY_KEY, isNsec3LegacyHint, nsec3LegacyHintText, recommendedNsec3Body,
} from '../../zoneDetail/nsec3RecommendModel.js'
import useZoneDnssec from '../../zoneDetail/useZoneDnssec'
import { useZoneDetail } from '../../zoneDetail/zoneDetailContext'
import { apiErrorText } from '../../lib/apiErrorText.js'

// Hinweis-Kaesten aus status.hints (F4 §2.1 Nr. 5): danger rot, warning amber, info neutral; Reihenfolge
// danger -> warning -> info. `exclude` = Codes, die hier nicht erscheinen (Standard: sha1_ds, nur im DS-Dialog).
// 3.0.1: Hinweis `nsec3_legacy_params` (RFC 9276) mit Ein-Klick-Umstellung auf 0 Iterationen/kein Salt – der Knopf
// erscheint nur mit `canManage` (Zonenansicht, Schreibrecht) und nutzt dann den Kontext der Zonenansicht.
// Fokus: Nach dem Erfolg verschwindet der Hinweis samt Knopf (Status neu geladen) -> der Fokus geht vorher auf die
// Erfolgsmeldung der Seite (ctx.focusStatus); nach einem Fehler zurueck auf den Knopf (er war waehrend der Anfrage
// deaktiviert und hat dabei den Fokus verloren).
// Props: { hints, exclude?, only?, nsec? (status.nsec), canManage? }
const STYLE = {
    danger: { box: 'bg-danger/10 border-danger/30 text-danger', Icon: AlertCircle },
    warning: { box: 'bg-warning/10 border-warning/30 text-warning', Icon: AlertTriangle },
    info: { box: 'bg-bg-secondary/60 border-border text-text-secondary', Icon: Info },
}

/** Ein-Klick: PUT …/nsec3 mit den empfohlenen Werten (Opt-out/Narrow bleiben), danach Status neu laden. */
function Nsec3RecommendButton({ nsec }) {
    const { t } = useTranslation()
    const { server, zoneId, setError, setSuccess, setWarning, loadZone, focusStatus } = useZoneDetail()
    const { reload } = useZoneDnssec()
    const [busy, setBusy] = useState(false)
    const buttonRef = useRef(null)
    const actedRef = useRef(false)

    useEffect(() => {
        if (busy || !actedRef.current) return
        actedRef.current = false
        const active = document.activeElement
        if (!active || active === document.body) buttonRef.current?.focus()
    }, [busy])

    async function apply() {
        if (busy) return
        actedRef.current = true
        setBusy(true)
        try {
            const res = await api.updateNsec3(server, zoneId, recommendedNsec3Body(nsec))
            const details = res?.details
            const f = followUpMessages(details, t)
            setSuccess([t(details?.unchanged ? 'dnssec.unchanged' : 'dnssec.nsecSavedOk'), ...f.info].join(' '))
            focusStatus?.()
            if (f.warnings.length) setWarning(f.warnings.join('\n'))
            await reload({ peers: false })
            // danach still die ganze Zone: Die SOA-Serial kann sich geaendert haben
            loadZone({ silent: true })
        } catch (err) {
            setError(apiErrorText(err, t))
        } finally {
            setBusy(false)
        }
    }

    return (
        <button
            ref={buttonRef}
            type="button"
            onClick={apply}
            disabled={busy}
            className="mt-2 inline-flex items-center gap-2 px-3 py-1.5 rounded-lg border border-accent/30 bg-accent/15 hover:bg-accent/25 text-accent-light text-sm font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
        >
            {busy
                ? <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
                : <Wand2 className="w-4 h-4" aria-hidden="true" />}
            {t(NSEC3_LEGACY_APPLY_KEY)}
        </button>
    )
}

export default function DnssecHints({ hints, exclude, only, nsec, canManage = false }) {
    const { t } = useTranslation()
    let list = sortedHints(hints, exclude ? { exclude } : undefined)
    if (only) list = (hints || []).filter((h) => only.includes(h.code))
    if (!list.length) return null
    return (
        <ul className="space-y-2" aria-label={t('dnssec.hintsTitle')}>
            {list.map((hint, i) => {
                const style = STYLE[hint.level] || STYLE.info
                const { Icon } = style
                const legacy = isNsec3LegacyHint(hint)
                return (
                    <li key={`${hint.code}-${i}`} className={`p-3 rounded-lg border text-sm flex items-start gap-2 ${style.box}`}>
                        <Icon className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />
                        <div className="min-w-0 break-words">
                            <span>{legacy ? nsec3LegacyHintText(hint, t, nsec) : hintText(hint, t)}</span>
                            {legacy && canManage && (
                                <div><Nsec3RecommendButton nsec={nsec} /></div>
                            )}
                        </div>
                    </li>
                )
            })}
        </ul>
    )
}
