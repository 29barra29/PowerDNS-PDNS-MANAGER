import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CheckCircle, Loader2, MailWarning, Search, Wrench, XCircle } from 'lucide-react'
import { Link } from 'react-router-dom'
import api from '../../../api'
import {
    SOA_RESULT_TONES, chunkList, mergeBulkResults, soaBulkItems, soaReasonKey, soaResultKey,
} from '../../../zoneDetail/soaRepairModel.js'

// eslint-disable-next-line react-refresh/only-export-components -- Slot-Metadaten (Plan B.14)
export const card = { id: 'soa-repair', order: 30 }

// Karte "SOA-Hostmaster pruefen" im Admin-Tab "DNS-Optionen" (3.0.1, WS301-D; Backend routers/soa_repair.py).
// 2.4.1 hat bei mehreren Nameservern den zweiten Nameserver als Hostmaster (SOA-RNAME) eingetragen. Die Karte prueft
// erst auf Knopfdruck (eine Abfrage je Zone auf den PowerDNS-Servern), listet betroffene Zonen und repariert sie
// sequenziell ("Alle reparieren", Bloecke zu hoechstens 200 Zonen); das Ergebnis steht je Zone in der Liste.
// Erfolg und Fehler zeigt die Karte selbst an.
const TONE_CLASS = { success: 'text-success', neutral: 'text-text-secondary', danger: 'text-danger' }
const RESULT_KEYS = { repaired: 'soaRepair.resultRepaired', unchanged: 'soaRepair.resultUnchanged', error: 'soaRepair.resultError' }

function zoneLink(issue) {
    return `/zones/${encodeURIComponent(issue.server)}/${encodeURIComponent(issue.zone)}`
}

export default function SoaRepairCard() {
    const { t } = useTranslation()
    const [scan, setScan] = useState(null)
    const [scanning, setScanning] = useState(false)
    const [repairing, setRepairing] = useState(false)
    const [results, setResults] = useState(null)
    const [msg, setMsg] = useState('')
    const [err, setErr] = useState('')

    async function runScan() {
        if (scanning || repairing) return
        setScanning(true)
        setErr('')
        setMsg('')
        setResults(null)
        try {
            setScan(await api.scanSoaHostmaster())
        } catch (e) {
            setErr(e?.message || String(e))
        } finally {
            setScanning(false)
        }
    }

    async function repairAll() {
        const items = soaBulkItems(scan?.zones)
        if (!items.length || repairing || scanning) return
        if (!window.confirm(t('soaRepair.confirmRepairAll', { count: items.length }))) return
        setRepairing(true)
        setErr('')
        setMsg('')
        const responses = []
        try {
            for (const chunk of chunkList(items)) {
                responses.push(await api.repairSoaBulk(chunk))
                setResults(mergeBulkResults(responses))
            }
            const merged = mergeBulkResults(responses)
            setResults(merged)
            setMsg(t('soaRepair.bulkDone', { repaired: merged.repaired, unchanged: merged.unchanged, failed: merged.failed }))
        } catch (e) {
            setErr(e?.message || String(e))
        } finally {
            setRepairing(false)
        }
    }

    const zones = scan?.zones || []
    const writableCount = soaBulkItems(zones).length
    const busy = scanning || repairing

    return (
        <div className="glass-card p-6 space-y-4">
            <div className="flex items-start gap-3">
                <MailWarning className="w-5 h-5 text-accent-light shrink-0 mt-0.5" aria-hidden="true" />
                <div className="min-w-0">
                    <h3 className="text-lg font-semibold text-text-primary">{t('soaRepair.cardTitle')}</h3>
                    <p className="text-sm text-text-secondary mt-1 leading-relaxed">{t('soaRepair.cardIntro')}</p>
                </div>
            </div>

            <div className="flex flex-wrap gap-2">
                <button
                    type="button"
                    onClick={runScan}
                    disabled={busy}
                    className="inline-flex items-center gap-2 px-4 py-2 rounded-lg border border-border bg-bg-secondary hover:bg-bg-hover text-text-primary text-sm font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                >
                    {scanning ? <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> : <Search className="w-4 h-4" aria-hidden="true" />}
                    {t(scan ? 'soaRepair.rescanButton' : 'soaRepair.scanButton')}
                </button>
                {writableCount > 0 && (
                    <button
                        type="button"
                        onClick={repairAll}
                        disabled={busy}
                        className="inline-flex items-center gap-2 px-4 py-2 rounded-lg border border-accent/30 bg-accent/15 hover:bg-accent/25 text-accent-light text-sm font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                        {repairing ? <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> : <Wrench className="w-4 h-4" aria-hidden="true" />}
                        {t('soaRepair.repairAllButton', { count: writableCount })}
                    </button>
                )}
            </div>

            {err && <p className="text-sm text-danger" role="alert">{err}</p>}
            {msg && <p className="text-sm text-success" role="status">{msg}</p>}

            {scan && (
                <div className="space-y-3">
                    <p className="text-sm text-text-secondary">
                        {zones.length
                            ? t('soaRepair.scanFound', { count: zones.length, checked: scan.checked })
                            : t('soaRepair.scanNone', { checked: scan.checked })}
                    </p>
                    {scan.truncated && (
                        <p className="text-sm text-warning">{t('soaRepair.scanTruncated', { limit: scan.limit, total: scan.total })}</p>
                    )}
                    {scan.errors?.length > 0 && (
                        <details className="text-sm text-warning">
                            <summary className="cursor-pointer">{t('soaRepair.scanErrors', { count: scan.errors.length })}</summary>
                            <ul className="mt-2 space-y-1 font-mono text-xs break-all">
                                {scan.errors.map((e, i) => (
                                    <li key={`${e.server}-${e.zone || ''}-${i}`}>{[e.server, e.zone].filter(Boolean).join(' / ')}: {e.message}</li>
                                ))}
                            </ul>
                        </details>
                    )}
                    {zones.length > 0 && (
                        <ul className="divide-y divide-border rounded-lg border border-border">
                            {zones.map((issue) => {
                                const res = results?.byKey.get(soaResultKey(issue.server, issue.zone))
                                const tone = res ? SOA_RESULT_TONES[res.status] || 'danger' : null
                                return (
                                    <li key={soaResultKey(issue.server, issue.zone)} className="p-3 text-sm space-y-1">
                                        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                                            <Link to={zoneLink(issue)} className="font-mono text-accent-light hover:underline break-all">{issue.zone}</Link>
                                            <span className="text-text-muted">{issue.server}</span>
                                            {issue.writable === false && (
                                                <span className="text-xs text-warning">{t('soaRepair.serverReadOnly')}</span>
                                            )}
                                        </div>
                                        <div className="text-text-secondary">
                                            {t(soaReasonKey(issue.reason))}{' '}
                                            <span className="font-mono break-all">{issue.current_rname}</span>
                                            {' → '}
                                            <span className="font-mono break-all">{issue.suggested_rname}</span>
                                        </div>
                                        {res && (
                                            <div className={`flex items-start gap-1.5 ${TONE_CLASS[tone]}`}>
                                                {res.status === 'error'
                                                    ? <XCircle className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />
                                                    : <CheckCircle className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />}
                                                <span className="break-words">
                                                    {t(RESULT_KEYS[res.status] || 'soaRepair.resultError')}
                                                    {res.status === 'error' && res.message ? `: ${res.message}` : ''}
                                                </span>
                                            </div>
                                        )}
                                    </li>
                                )
                            })}
                        </ul>
                    )}
                </div>
            )}
        </div>
    )
}
