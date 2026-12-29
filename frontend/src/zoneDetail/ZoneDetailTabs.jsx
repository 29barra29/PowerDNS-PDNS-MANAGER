import { useTranslation } from 'react-i18next'
import TabList from '../components/common/TabList'

// Tab-Leiste der Zonenansicht (F12 §6.2, Plan B.14). tabs: [{ id, labelKey, icon }].
// `t` optional (sonst aus useTranslation). Pfeiltasten/Pos1/Ende wechseln den Tab (WAI-ARIA Tabs).
export default function ZoneDetailTabs({ tabs, active, onChange, t: tProp }) {
    const { t: tHook } = useTranslation()
    const t = tProp || tHook
    return (
        <TabList
            tabs={(Array.isArray(tabs) ? tabs : []).map((tab) => ({ id: tab.id, label: t(tab.labelKey), icon: tab.icon }))}
            active={active}
            onChange={onChange}
            tabId={(id) => `zone-tab-${id}`}
            variant="underline"
            automatic
        />
    )
}
