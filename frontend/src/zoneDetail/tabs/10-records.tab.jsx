import { List } from 'lucide-react'
import ZoneDnssecSection from '../ZoneDnssecSection'
import RecordsTable from '../RecordsTable'
import SoaHostmasterBanner from '../SoaHostmasterBanner'
import { useZoneDetail } from '../zoneDetailContext'

// Tab "Records" (Standard-Tab, URL ohne ?tab=): DNSSEC-Karte, Leer-Zustand und Record-Tabellen wie 2.4.1.
// eslint-disable-next-line react-refresh/only-export-components -- Slot-Metadaten (Plan B.14)
export const tab = { id: 'records', order: 10, labelKey: 'zoneDetail.tabRecords', icon: List }

export default function RecordsTab() {
    const { zoneLoadSeq } = useZoneDetail()
    // Zone konnte nicht geladen werden: Den Grund nennt das Banner der Seite. Eine leere Liste ("Noch keine Eintraege")
    // waere falsch, und die DNSSEC-Karte wartete endlos auf ihren Status.
    if (zoneLoadSeq === 0) return null
    return (
        <div className="space-y-6">
            <SoaHostmasterBanner />
            <ZoneDnssecSection />
            <RecordsTable />
        </div>
    )
}
