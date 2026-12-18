import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Loader2, MailWarning, Wrench } from 'lucide-react'
import api from '../api'
import { soaCheckKey, soaNeedsRepair, soaReasonKey } from './soaRepairModel.js'
import { useZoneDetail } from './zoneDetailContext'

// Banner "SOA-Hostmaster zeigt auf einen Nameserver" im Records-Tab (3.0.1, WS301-D; Backend routers/soa_repair.py).
// Hintergrund: 2.4.1 hat bei mehreren Nameservern den zweiten als Hostmaster (SOA-RNAME) eingetragen.
//
// - Geprueft wird nur, wenn das RNAME in den geladenen Records nicht schon hostmaster.<zone>. ist (soaCheckKey) und
//   erneut, sobald sich MNAME/RNAME/Apex-NS aendern; Fehler der Pruefung bleiben still (kein Banner).
// - "Reparieren" nur mit Schreibrecht auf Zone und Server (ctx.canEdit); das Backend prueft dasselbe (403).
// - Nach der Reparatur: Erfolg + Fan-out-Ergebnis, Records still neu laden (neuer SOA, Banner verschwindet).
export default function SoaHostmasterBanner() {
    const { t } = useTranslation()
    const { server, zoneId, zoneKey, records, canEdit, setError, setSuccess, reportFanout, loadZone } = useZoneDetail()
    const checkKey = useMemo(() => soaCheckKey(records, zoneKey), [records, zoneKey])
    const [result, setResult] = useState({ key: null, check: null })
    const [nonce, setNonce] = useState(0)
    const [busy, setBusy] = useState(false)

    useEffect(() => {
        if (!checkKey) return undefined
        const ctrl = new AbortController()
        const key = `${server}\n${zoneId}\n${checkKey}`
        api.getSoaCheck(server, zoneId, { signal: ctrl.signal })
            .then((check) => { if (!ctrl.signal.aborted) setResult({ key, check }) })
            .catch(() => { if (!ctrl.signal.aborted) setResult({ key, check: null }) })
        return () => ctrl.abort()
    }, [server, zoneId, checkKey, nonce])

    const current = checkKey && result.key === `${server}\n${zoneId}\n${checkKey}` ? result.check : null
    if (!soaNeedsRepair(current)) return null

    async function repair() {
        if (busy) return
        if (!window.confirm(t('soaRepair.confirmRepair', { current: current.current_rname, suggested: current.suggested_rname }))) return
        setBusy(true)
        try {
            const res = await api.repairSoa(server, zoneId, { expectedRname: current.current_rname })
            setSuccess(t('soaRepair.repairedOk', { old: res.old_rname, new: res.new_rname }))
            reportFanout({ fanout: res.fanout })
            await loadZone({ silent: true })
        } catch (err) {
            setError(err?.message || String(err))
            // 409 (bereits korrekt bzw. SOA geaendert): Records und Pruefung auffrischen
            if (err?.status === 409) {
                await loadZone({ silent: true })
                setNonce((n) => n + 1)
            }
        } finally {
            setBusy(false)
        }
    }

    return (
        <div className="p-4 rounded-xl bg-warning/10 border border-warning/30 text-warning flex items-start gap-3" role="status">
            <MailWarning className="w-5 h-5 shrink-0 mt-0.5" aria-hidden="true" />
            <div className="flex-1 min-w-0 text-sm space-y-2">
                <p className="font-medium">{t('soaRepair.bannerTitle')}</p>
                <p className="text-text-secondary">{t(soaReasonKey(current.reason))} {t('soaRepair.bannerExplain')}</p>
                <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-text-primary">
                    <dt className="text-text-secondary">{t('soaRepair.currentValue')}</dt>
                    <dd className="font-mono break-all">{current.current_rname}</dd>
                    <dt className="text-text-secondary">{t('soaRepair.suggestedValue')}</dt>
                    <dd className="font-mono break-all">{current.suggested_rname}</dd>
                </dl>
                {canEdit ? (
                    <button
                        type="button"
                        onClick={repair}
                        disabled={busy}
                        className="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg border border-warning/40 bg-warning/15 hover:bg-warning/25 text-warning font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                        {busy
                            ? <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
                            : <Wrench className="w-4 h-4" aria-hidden="true" />}
                        {t('soaRepair.repairButton')}
                    </button>
                ) : (
                    <p className="text-text-secondary">{t('soaRepair.noWriteAccess')}</p>
                )}
            </div>
        </div>
    )
}
