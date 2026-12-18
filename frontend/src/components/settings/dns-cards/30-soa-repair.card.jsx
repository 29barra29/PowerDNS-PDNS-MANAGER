import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CheckCircle, Loader2, MailWarning, Search, Wrench, XCircle } from 'lucide-react'
import { Link } from 'react-router-dom'
import api from '../../../api'
import {
    SOA_RESULT_TONES, chunkList, mergeBulkResults, mergeDone, soaBulkItems, soaBulkOutcomeUnknown, soaErrorText,
    soaReasonKey, soaResultKey, splitByResult,
} from '../../../zoneDetail/soaRepairModel.js'

// eslint-disable-next-line react-refresh/only-export-components -- Slot-Metadaten (Plan B.14)
export const card = { id: 'soa-repair', order: 30 }

// Karte "SOA-Hostmaster pruefen" im Admin-Tab "DNS-Optionen" (3.0.1, WS301-D; Backend routers/soa_repair.py).
// PDNS Manager 2.2.0 bis 2.4.1 hat bei mehreren Nameservern den zweiten Nameserver als Hostmaster (SOA-RNAME)
// eingetragen. Die Karte prueft erst auf Knopfdruck (eine Abfrage je Zone auf den PowerDNS-Servern), listet betroffene
// Zonen und repariert sie sequenziell ("Alle reparieren", Bloecke zu SOA_BULK_CHUNK Zonen, Fortschritt "x von y").
//
// Nach einem Lauf:
// - Reparierte bzw. bereits korrekte Zonen zaehlen nicht mehr als offen (Anzahl und Knopf zeigen nur, was noch zu tun
//   ist; ein zweiter Klick sendet nur die offenen Zonen). Sie bleiben mit ihrem Ergebnis unter der Liste sichtbar.
// - Bricht ein Block ohne Antwort ab (Verbindung, Gateway 502/504/524, Zeitueberschreitung, 5xx), ist sein Ausgang
//   unbekannt: Die Karte meldet das, haelt an und prueft neu, statt die Zonen als fehlgeschlagen zu markieren.
// - Fehlermeldungen je Zone kommen uebersetzt ueber den Code des Backends (soaErrorText).
// Verschwindet der fokussierte Knopf (alles erledigt), geht der Fokus auf die Ergebnis- bzw. Fehlermeldung.
const TONE_CLASS = { success: 'text-success', neutral: 'text-text-secondary', danger: 'text-danger' }
const RESULT_KEYS = { repaired: 'soaRepair.resultRepaired', unchanged: 'soaRepair.resultUnchanged', error: 'soaRepair.resultError' }

// Anzeige ohne Doppelte (Server + Zone), erste Fundstelle gewinnt (offene Zonen stehen vorne)
function uniqueZones(list) {
    const seen = new Set()
    return list.filter((z) => {
        const key = soaResultKey(z.server, z.zone)
        if (seen.has(key)) return false
        seen.add(key)
        return true
    })
}

function zoneLink(issue) {
    return `/zones/${encodeURIComponent(issue.server)}/${encodeURIComponent(issue.zone)}`
}

export default function SoaRepairCard() {
    const { t } = useTranslation()
    const [scan, setScan] = useState(null)       // letzte Pruefung; zones = offene Zonen
    const [done, setDone] = useState([])         // in diesem Durchgang erledigte Zonen (mit Ergebnis)
    const [scanning, setScanning] = useState(false)
    const [repairing, setRepairing] = useState(false)
    const [progress, setProgress] = useState(null)
    const [results, setResults] = useState(null)
    const [msg, setMsg] = useState('')
    const [errs, setErrs] = useState([])
    const [focusSeq, setFocusSeq] = useState(0)
    const msgRef = useRef(null)
    const errRef = useRef(null)

    // Nach einem Lauf: Fokus auf die Meldung, falls der Knopf verschwunden ist bzw. der Fokus auf <body> liegt
    useEffect(() => {
        if (!focusSeq) return
        const active = document.activeElement
        if (active && active !== document.body) return
        const target = errRef.current || msgRef.current
        target?.focus()
    }, [focusSeq])

    async function runScan() {
        if (scanning || repairing) return
        setScanning(true)
        setErrs([])
        setMsg('')
        setResults(null)
        setDone([])
        try {
            setScan(await api.scanSoaHostmaster())
        } catch (e) {
            setErrs([e?.message || String(e)])
        } finally {
            setScanning(false)
        }
    }

    // Erneute Pruefung nach einem abgebrochenen Lauf; Ergebnisse und erledigte Zonen bleiben sichtbar. Scheitert sie,
    // bleibt der lokale Stand (offen = ohne Ergebnis bzw. mit Fehler).
    async function rescanAfterAbort() {
        setScanning(true)
        try {
            const fresh = await api.scanSoaHostmaster()
            setScan(fresh)
            setDone((prev) => mergeDone(prev, [], fresh?.zones))
        } catch (e) {
            setErrs((prev) => [...prev, t('soaRepair.rescanFailed', { message: e?.message || String(e) })])
        } finally {
            setScanning(false)
        }
    }

    async function repairAll() {
        const openZones = scan?.zones || []
        const items = soaBulkItems(openZones)
        if (!items.length || repairing || scanning) return
        if (!window.confirm(t('soaRepair.confirmRepairAll', { count: items.length }))) return
        setRepairing(true)
        setErrs([])
        setMsg('')
        const prevByKey = results?.byKey || null
        const responses = []
        let processed = 0
        let failure = null
        setProgress({ done: 0, total: items.length })
        for (const chunk of chunkList(items)) {
            try {
                responses.push(await api.repairSoaBulk(chunk))
            } catch (e) {
                failure = { error: e, count: chunk.length }
                break
            }
            processed += chunk.length
            setResults(mergeBulkResults(responses, prevByKey))
            setProgress({ done: processed, total: items.length })
        }
        const merged = mergeBulkResults(responses, prevByKey)
        const split = splitByResult(openZones, merged.byKey)
        const counts = { repaired: merged.repaired, unchanged: merged.unchanged, failed: merged.failed }
        setResults(merged)
        setScan((prev) => (prev ? { ...prev, zones: split.open } : prev))
        setDone((prev) => mergeDone(prev, split.done, split.open))
        setProgress(null)
        setRepairing(false)
        if (!failure) {
            setMsg(t('soaRepair.bulkDone', counts))
        } else {
            if (responses.length) setMsg(t('soaRepair.bulkPartial', counts))
            if (soaBulkOutcomeUnknown(failure.error)) {
                setErrs([t('soaRepair.bulkUnknown', { count: failure.count })])
                await rescanAfterAbort()
            } else {
                // 4xx: der Block wurde abgelehnt, bevor etwas geaendert wurde -> der lokale Stand stimmt
                setErrs([t('soaRepair.bulkRejected', { message: failure.error?.message || String(failure.error) })])
            }
        }
        setFocusSeq((n) => n + 1)
    }

    const zones = scan?.zones || []
    const writableCount = soaBulkItems(zones).length
    const busy = scanning || repairing
    const listed = uniqueZones([...zones, ...done])

    function summary() {
        if (results) {
            return zones.length ? t('soaRepair.scanRemaining', { count: zones.length }) : t('soaRepair.scanRemainingNone')
        }
        const checked = t('soaRepair.zonesChecked', { count: Number(scan.checked) || 0 })
        return zones.length ? t('soaRepair.scanFound', { count: zones.length, checked }) : t('soaRepair.scanNone', { checked })
    }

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

            {progress && (
                <p className="text-sm text-text-secondary" role="status">
                    {t('soaRepair.bulkProgress', { done: progress.done, count: progress.total })}
                </p>
            )}
            {errs.length > 0 && (
                <div ref={errRef} tabIndex={-1} className="space-y-1 text-sm text-danger outline-none" role="alert">
                    {errs.map((e, i) => <p key={i} className="break-words">{e}</p>)}
                </div>
            )}
            {msg && <p ref={msgRef} tabIndex={-1} className="text-sm text-success outline-none" role="status">{msg}</p>}

            {scan && (
                <div className="space-y-3">
                    <p className="text-sm text-text-secondary">{summary()}</p>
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
                    {listed.length > 0 && (
                        <ul className="divide-y divide-border rounded-lg border border-border">
                            {listed.map((issue) => {
                                const res = results?.byKey.get(soaResultKey(issue.server, issue.zone))
                                const tone = res ? SOA_RESULT_TONES[res.status] || 'danger' : null
                                const failed = res && res.status !== 'repaired' && res.status !== 'unchanged'
                                const detail = failed ? soaErrorText(res, t) : ''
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
                                                {failed
                                                    ? <XCircle className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />
                                                    : <CheckCircle className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />}
                                                <span className="break-words">
                                                    {t(RESULT_KEYS[res.status] || 'soaRepair.resultError')}
                                                    {detail ? `: ${detail}` : ''}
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
