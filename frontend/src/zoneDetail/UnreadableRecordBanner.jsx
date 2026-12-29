import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AlertCircle, Loader2, Trash2 } from 'lucide-react'
import { pdnsReasonLine, unreadableRecordLabel } from '../lib/apiErrorText.js'
import { useZoneDetail } from './zoneDetailContext'

// Banner "PowerDNS gibt die Zone nicht aus, weil es einen gespeicherten Record nicht lesen kann" (3.0.2, Code
// zone_record_unreadable). Bearbeiten geht nicht, weil niemand den Wert liefern kann; der ganze Eintrag laesst sich aber
// ohne ihn loeschen (DELETE ohne content). Name und Typ kennt das Backend nur, wenn PowerDNS den Record nennt
// (ab 5.1) – sonst zeigt die Seite die Meldung im normalen Fehlerbanner.
// Gibt es weitere solche Records, erscheint nach dem Neuladen das Banner fuer den naechsten.
export default function UnreadableRecordBanner() {
    const { t } = useTranslation()
    const { unreadable, canEdit, deleteUnreadable, focusStatus } = useZoneDetail()
    const [busy, setBusy] = useState(false)
    if (!unreadable) return null

    async function remove() {
        if (busy) return
        setBusy(true)
        try {
            // Der Knopf verschwindet mit dem Banner: Fokus auf die Erfolgsmeldung
            if (await deleteUnreadable()) focusStatus?.()
        } finally {
            setBusy(false)
        }
    }

    return (
        <div className="p-4 rounded-xl bg-danger/10 border border-danger/30 text-danger flex items-start gap-3" role="alert">
            <AlertCircle className="w-5 h-5 shrink-0 mt-0.5" aria-hidden="true" />
            <div className="flex-1 min-w-0 text-sm space-y-2">
                <p className="font-medium break-words">
                    {t('zoneDetail.unreadableIntro', { server: unreadable.server, record: unreadableRecordLabel(unreadable) })}
                </p>
                {unreadable.reason && <p className="text-xs text-text-secondary break-words">{pdnsReasonLine(unreadable.reason)}</p>}
                {canEdit && (
                    <>
                        <p className="text-text-secondary">{t('zoneDetail.unreadableDeleteHint')}</p>
                        <button
                            type="button"
                            onClick={remove}
                            disabled={busy}
                            className="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg border border-danger/40 bg-danger/15 hover:bg-danger/25 text-danger font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                        >
                            {busy
                                ? <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
                                : <Trash2 className="w-4 h-4" aria-hidden="true" />}
                            {t('zoneDetail.unreadableDeleteButton')}
                        </button>
                    </>
                )}
            </div>
        </div>
    )
}
