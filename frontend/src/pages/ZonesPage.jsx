import { useState, useEffect, useId, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router-dom'
import {
    Globe, Plus, Trash2, Loader2, Shield, AlertCircle, AlertTriangle, CheckCircle, ChevronDown, ChevronRight, X, FileUp
} from 'lucide-react'
import api from '../api'
import ModalErrorBanner from '../components/ModalErrorBanner'
import DnssecOptionsFields from '../components/dnssec/DnssecOptionsFields'
import ModalPortal from '../components/common/ModalPortal'
import { apiErrorText, errorCode, serverErrorText, withServer } from '../lib/apiErrorText.js'
import { toPunycode } from '../lib/dnsName.js'
import { useDialogFocus } from '../lib/useDialogFocus'
import {
    asciiZoneName, createOutcome, createProblemText, createTemplateRecords, importOutcome, importProblemText,
    normalizeNameservers, splitNameservers,
} from '../lib/zoneForms.js'
import {
    DEFAULT_DNSSEC_OPTIONS, NSEC3_MAX_ITERATIONS, buildDnssecPayload, dnssecServerOf, hasDnssecWarning,
    parseCreateResult, validateDnssecOptions,
} from '../zoneDetail/dnssecModel.js'

/* ============================================================================
 *  Helpers für die Zone-Erstellung
 * ========================================================================== */

/** Putzt typische Eingaben wie "https://www.example.com/path" → "example.com". */
function cleanupDomainInput(input) {
    let s = (input || '').trim().toLowerCase()
    if (!s) return ''
    s = s.replace(/^[a-z]+:\/\//, '')      // Protokoll
    s = s.split('/')[0]                    // Pfad
    s = s.split('?')[0]
    s = s.split('#')[0]
    s = s.split(':')[0]                    // Port
    s = s.replace(/^www\./, '')            // www-Prefix
    s = s.replace(/\.+$/, '')              // trailing dot(s)
    return s
}

// Labels mit Unterstrich, Punycode-TLDs (xn--p1ai) erlaubt (F8-G01); Pruefung immer auf kleingeschriebenem Namen
const DOMAIN_RE = /^([a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?\.)+([a-z]{2,63}|xn--[a-z0-9-]{1,59})$/i
const REVERSE_SUFFIX_RE = /\.(in-addr|ip6)\.arpa$/i

/** Liefert {error, hint, reverse} für eine eingegebene Domain. `t` ist die i18next-Translate-Funktion. */
function describeDomain(input, t) {
    const reverse = parseCidrToArpa(input)
    if (reverse) return { hint: t('zones.reverseZoneCreatedAs', { zone: reverse }), reverseZone: reverse }

    const cleaned = cleanupDomainInput(input)
    if (!cleaned) return { error: t('zones.enterDomainName') }
    if (REVERSE_SUFFIX_RE.test(cleaned)) {
        return { hint: t('zones.reverseZoneDetected') }
    }
    // Umlaut-Domain: angelegt wird die Punycode-Form, der Hinweis zeigt sie vorher an
    const ascii = asciiZoneName(cleaned)
    if (!DOMAIN_RE.test(ascii)) {
        return { error: t('zones.invalidDomainName', { name: cleaned }) }
    }
    return { hint: t('zones.willBeCreatedAs', { name: ascii }) }
}

/** "192.168.1.0/24" → "1.168.192.in-addr.arpa". Andere CIDRs → null. */
function parseCidrToArpa(input) {
    const s = (input || '').trim()
    const m = s.match(/^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})\/(\d{1,2})$/)
    if (!m) return null
    const [, a, b, c, , prefix] = m
    const p = parseInt(prefix, 10)
    if ([a, b, c].some(x => parseInt(x, 10) > 255)) return null
    if (p === 24) return `${m[3]}.${b}.${a}.in-addr.arpa`
    if (p === 16) return `${b}.${a}.in-addr.arpa`
    if (p === 8) return `${a}.in-addr.arpa`
    return null
}

/** Validiert einen einzelnen Nameserver-Eintrag. `t` ist die i18next-Translate-Funktion. */
function validateNameserver(ns, t) {
    if (!ns) return ''
    const s = ns.trim().toLowerCase().replace(/\.$/, '')
    const suggestion = toPunycode(s)
    if (suggestion) return t('zoneDetail.hostNonAscii', { suggestion })
    if (!DOMAIN_RE.test(s)) return t('zones.invalidNameserver')
    return ''
}

/* ============================================================================
 *  ZonesPage
 * ========================================================================== */

export default function ZonesPage() {
    const { t } = useTranslation()
    const navigate = useNavigate()
    const [zones, setZones] = useState([])
    const [_servers, setServers] = useState([])
    const [loading, setLoading] = useState(true)
    const [error, setError] = useState('')
    const [success, setSuccess] = useState('')
    const [showCreate, setShowCreate] = useState(false)
    const [createResult, setCreateResult] = useState(null)
    const defaultNS = (localStorage.getItem('defaultNameservers') || 'ns1.example.com.,ns2.example.com.').split(',').map(n => n.trim()).filter(Boolean)
    const [createForm, setCreateForm] = useState({
        name: '',
        kind: 'Native',
        soa_edit_api: 'DEFAULT',
        enable_dnssec: false,
    })
    /** Nameserver als Array – jede Zeile ein Eintrag. */
    const [nameservers, setNameservers] = useState(defaultNS.slice())
    // DNSSEC-Optionen beim Anlegen (F4 §2.10): zugeklappt = Standardwerte werden gesendet
    const [dnssecOpts, setDnssecOpts] = useState(() => ({ ...DEFAULT_DNSSEC_OPTIONS }))
    const [showDnssecOpts, setShowDnssecOpts] = useState(false)
    const [creating, setCreating] = useState(false)
    const [user, setUser] = useState(() => api.getUser())
    const isAdmin = user?.role === 'admin'
    const formRef = useRef(null)
    const [showImport, setShowImport] = useState(false)
    const [imName, setImName] = useState('')
    const [imKind, setImKind] = useState('Native')
    // leer lassen: Enthaelt die Datei NS-Records, gelten diese (3.0.2; frueher standen hier Beispielnamen)
    const [imNs, setImNs] = useState('')
    const [imContent, setImContent] = useState('')
    const [imPreview, setImPreview] = useState(null)
    const [imBusy, setImBusy] = useState(false)
    // Fehler der Dialoge erscheinen im Dialog, nicht hinter dem Overlay (F8-C03/C05, N1)
    const [imError, setImError] = useState('')
    // { title, message } oder null; ohne title steht die Zusammenfassung schon in der ersten Zeile der Meldung
    const [createError, setCreateErrorState] = useState(null)
    const setCreateError = (message, { title = t('zones.createError') } = {}) => setCreateErrorState(message ? { title, message } : null)
    // zaehlen die Versuche: Das Fehlerbanner rollt bei jedem Versuch ins Bild (ModalErrorBanner reveal)
    const [imSeq, setImSeq] = useState(1)
    const [createSeq, setCreateSeq] = useState(1)

    useEffect(() => {
        const u = api.getUser()
        // eslint-disable-next-line react-hooks/set-state-in-effect -- one-time mount sync from localStorage
        if (u) setUser(u)
    }, [])

    const [templates, setTemplates] = useState([])
    const [selectedTemplateId, setSelectedTemplateId] = useState('')

    useEffect(() => { loadZones(); loadTemplates() }, []) // eslint-disable-line react-hooks/exhaustive-deps -- run once on mount

    useEffect(() => {
        if (!success) return
        const timer = setTimeout(() => setSuccess(''), 4000)
        return () => clearTimeout(timer)
    }, [success])

    /** Dialoge "Neue Zone" und "Zone importieren": Fokus, Tab-Falle, ESC (nicht waehrend des Speicherns),
     *  Fokus-Rueckgabe und Strg/Cmd+Enter (nur im obersten Dialog) ueber lib/useDialogFocus (WS-W3-NACHARBEIT;
     *  vorher eigener ESC-Listener ohne role="dialog" – reagierte auch unter einem darueberliegenden Dialog). */
    const createTitleId = useId()
    const importTitleId = useId()
    const importNsHintId = useId()
    const createDialogRef = useDialogFocus({
        active: showCreate,
        onClose: () => closeCreateModal(),
        canClose: !creating,
        onSubmitShortcut: () => { if (formRef.current && !creating) formRef.current.requestSubmit() },
    })
    const importDialogRef = useDialogFocus({
        active: showImport && isAdmin,
        onClose: () => closeImportModal(),
        canClose: !imBusy,
    })

    async function loadTemplates() {
        try {
            const data = await api.getTemplates()
            const list = data.templates || []
            setTemplates(list)
            const def = list.find(tpl => tpl.is_default)
            if (def) {
                setSelectedTemplateId(String(def.id))
                applyTemplate(def)
            }
        } catch { /* optional: ohne Vorlagen bleibt die Auswahl leer, Zonen lassen sich trotzdem anlegen */ }
    }

    function applyTemplate(tpl) {
        if (!tpl) return
        setCreateForm(prev => ({
            ...prev,
            kind: tpl.kind || 'Native',
            soa_edit_api: tpl.soa_edit_api || 'DEFAULT',
            enable_dnssec: false,
        }))
        const ns = (tpl.nameservers || []).filter(Boolean)
        setNameservers(ns.length ? ns : defaultNS.slice())
    }

    function handleTemplateChange(e) {
        const id = e.target.value
        setSelectedTemplateId(id)
        if (id === '') {
            setCreateForm(prev => ({
                ...prev,
                kind: 'Native',
                soa_edit_api: 'DEFAULT',
            }))
            setNameservers(defaultNS.slice())
            return
        }
        const tpl = templates.find(tt => String(tt.id) === id)
        if (tpl) applyTemplate(tpl)
    }

    async function loadZones() {
        try {
            const sData = await api.getServers()
            const allServers = sData.servers || []
            setServers(allServers)
            const writableSet = new Set(allServers.filter(s => s.allow_writes !== false).map(s => s.name))
            const reachable = allServers.filter(s => s.is_reachable)
            const results = await Promise.all(reachable.map(async (s) => {
                try {
                    const zData = await api.listZones(s.name)
                    return (zData.zones || []).map(z => ({ ...z, _server: s.name }))
                } catch {
                    return []
                }
            }))
            const allZones = results.flat()
            // Merge zones with the same name (e.g. synchronized between ns1 and ns3).
            // The user sees one row per zone, with all servers it lives on. The
            // first server in `_servers` is preferred for click-through and is
            // always a writable one if any of the zone's servers can write.
            const merged = new Map()
            for (const z of allZones) {
                const key = z.name
                if (!merged.has(key)) {
                    merged.set(key, { ...z, _servers: [z._server] })
                } else {
                    const cur = merged.get(key)
                    if (!cur._servers.includes(z._server)) cur._servers.push(z._server)
                    if (z.dnssec && !cur.dnssec) cur.dnssec = true
                    if (z.serial && (!cur.serial || String(z.serial) > String(cur.serial))) {
                        cur.serial = z.serial
                    }
                }
            }
            // Sort each zone's _servers list: writable first, then by name.
            for (const z of merged.values()) {
                z._servers.sort((a, b) => {
                    const aw = writableSet.has(a) ? 0 : 1
                    const bw = writableSet.has(b) ? 0 : 1
                    if (aw !== bw) return aw - bw
                    return a.localeCompare(b)
                })
            }
            setZones(Array.from(merged.values()))
        } catch (err) {
            setError(apiErrorText(err, t))
        } finally {
            setLoading(false)
        }
    }

    /* ----- Submit -----------------------------------------------------------*/
    async function handleCreate(e) {
        e.preventDefault()
        if (creating) return
        setCreating(true)
        setCreateError('')
        setCreateSeq((n) => n + 1)
        setCreateResult(null)

        const rawInput = createForm.name.trim()
        const reverseFromCidr = parseCidrToArpa(rawInput)
        const cleaned = reverseFromCidr || asciiZoneName(cleanupDomainInput(rawInput))

        if (!cleaned) {
            setCreateError(t('zones.enterDomainName'))
            setCreating(false)
            return
        }
        if (!REVERSE_SUFFIX_RE.test(cleaned) && !DOMAIN_RE.test(cleaned)) {
            setCreateError(t('zones.invalidDomainName', { name: rawInput }))
            setCreating(false)
            return
        }

        // Nameserver: leere ignorieren, klein schreiben, Trailing-Dot anhängen
        const nsArray = normalizeNameservers(nameservers)

        // Validiere jeden NS einzeln
        for (const ns of nsArray) {
            const nsError = validateNameserver(ns, t)
            if (nsError) {
                setCreateError(`${t('zones.invalidNameserverNamed', { name: ns })} – ${nsError}`)
                setCreating(false)
                return
            }
        }

        if (createForm.enable_dnssec) {
            const dnssecErrors = validateDnssecOptions(dnssecOpts)
            const firstDnssecError = dnssecErrors.nsec3_iterations || dnssecErrors.nsec3_salt
            if (firstDnssecError) {
                setShowDnssecOpts(true)
                setCreateError(t(firstDnssecError, { max: NSEC3_MAX_ITERATIONS }))
                setCreating(false)
                return
            }
        }

        try {
            const payload = {
                ...createForm,
                name: cleaned,
                nameservers: nsArray.length ? nsArray : normalizeNameservers(defaultNS),
            }
            if (createForm.enable_dnssec) payload.dnssec_options = buildDnssecPayload(dnssecOpts)
            const res = await api.createZone(payload)
            const details = (res && res.details) ? res.details : {}
            const outcome = createOutcome(details)
            // DNSSEC-Warnung (created; dnssec-error|dnssec-skipped): Dialog bleibt offen, damit sie sichtbar ist
            const dnssecWarning = hasDnssecWarning(details)
            // Liste je Server nur mit DNSSEC-Hinweisen: Alles andere steht in der Erfolgs- bzw. Fehlermeldung
            setCreateResult(dnssecWarning ? res : null)

            // Template-Records, sobald die Zone auf mindestens einem Server neu ist. Kommt sie bei einem spaeteren Versuch
            // auf weiteren Servern dazu, verteilt derselbe Aufruf sie auch dorthin (vorhandene Werte bleiben einfach).
            const selectedTemplate = templates.find(tpl => String(tpl.id) === selectedTemplateId)
            let templateProblem = ''
            if (selectedTemplate && (selectedTemplate.records || []).length > 0 && outcome.created.length > 0) {
                const sData = await api.getServers()
                // Nur ein Server mit Schreibrecht, der die Zone hat, kommt in Frage (sonst 403 und stille Fehler).
                const present = [...outcome.created, ...outcome.existing]
                const srv = (sData.servers || []).find(s => s.is_reachable && s.allow_writes !== false && present.includes(s.name))
                const failedRecords = srv
                    ? await createTemplateRecords({
                        template: selectedTemplate, zone: cleaned, t,
                        create: (body) => api.createRecord(srv.name, `${cleaned}.`, body),
                    })
                    : [t('zones.serverReportedError')]
                if (failedRecords.length) {
                    templateProblem = [t('zones.templateRecordsFailed', { zone: cleaned }), ...failedRecords].join('\n')
                }
            }

            // Nur ein vollstaendiger Erfolg schliesst den Dialog. Hat ein Server abgelehnt oder gab es die Zone schon, bleiben
            // Dialog und Eingaben stehen (3.0.2, wie beim Import).
            if (!outcome.ok) {
                const problem = createProblemText(outcome, cleaned, t, { dnssec: createForm.enable_dnssec })
                setCreateError([problem, templateProblem].filter(Boolean).join('\n'), { title: '' })
                // DNSSEC richtet das Backend auf dem ersten Server ein, der die Zone neu anlegt. Beim naechsten Versuch waere
                // das ein anderer – mit anderen Schluesseln fuer dieselbe Zone. Deshalb hier abwaehlen.
                if (createForm.enable_dnssec && outcome.created.length > 0) setCreateForm(prev => ({ ...prev, enable_dnssec: false }))
                if (outcome.created.length > 0) loadZones()
            } else {
                // Der Dialog schliesst gleich (Zone ist angelegt) - deshalb Seiten-Banner
                if (templateProblem) setError(templateProblem)
                if (!dnssecWarning) setShowCreate(false)
                const defTemplate = templates.find(tpl => tpl.is_default)
                setCreateForm({
                    name: '',
                    kind: defTemplate?.kind || 'Native',
                    soa_edit_api: defTemplate?.soa_edit_api || 'DEFAULT',
                    enable_dnssec: false,
                })
                setNameservers(defTemplate?.nameservers?.length ? defTemplate.nameservers.slice() : defaultNS.slice())
                setDnssecOpts({ ...DEFAULT_DNSSEC_OPTIONS })
                setShowDnssecOpts(false)
                setSuccess(t('zones.createdSuccess', { zone: cleaned }))
                loadZones()
            }
        } catch (err) {
            setCreateError(apiErrorText(err, t), errorCode(err) === 'zone_create_failed' ? { title: '' } : undefined)
        } finally {
            setCreating(false)
        }
    }

    function closeCreateModal() {
        setShowCreate(false)
        setCreateError('')
        setCreateResult(null)
    }

    function openCreateModal() {
        setError('')
        setCreateError('')
        setCreateResult(null)
        const def = templates.find(tt => tt.is_default)
        setCreateForm({
            name: '',
            kind: def?.kind || 'Native',
            soa_edit_api: def?.soa_edit_api || 'DEFAULT',
            enable_dnssec: false,
        })
        setNameservers(def?.nameservers?.length ? def.nameservers.slice() : defaultNS.slice())
        setSelectedTemplateId(def ? String(def.id) : '')
        setDnssecOpts({ ...DEFAULT_DNSSEC_OPTIONS })
        setShowDnssecOpts(false)
        setShowCreate(true)
    }

    function _importPayload() {
        const name = asciiZoneName((imName || '').trim().toLowerCase())
        const content = (imContent || '').trim()
        const nameservers = splitNameservers(imNs)
        if (!name) throw new Error(t('zones.enterDomainName'))
        if (!content) throw new Error(t('zones.importContentMissing'))
        for (const ns of nameservers) {
            const nsError = validateNameserver(ns, t)
            if (nsError) throw new Error(`${t('zones.invalidNameserverNamed', { name: ns })} – ${nsError}`)
        }
        return { name, kind: imKind, nameservers, content }
    }

    async function runImportPreview() {
        setImBusy(true)
        setImPreview(null)
        setImError('')
        setImSeq((n) => n + 1)
        try {
            const p = _importPayload()
            const d = await api.previewZoneImport(p)
            setImPreview(d)
        } catch (e) {
            setImError(apiErrorText(e, t))
        } finally { setImBusy(false) }
    }

    function openImportModal() {
        setShowImport(true)
        setImPreview(null)
        setImError('')
        setError('')
    }

    function closeImportModal() {
        if (imBusy) return
        setShowImport(false)
        setImPreview(null)
        setImError('')
    }

    // Nur ein vollstaendiger Import schliesst den Dialog. Hat ein Server abgelehnt oder gab es die Zone schon, bleiben
    // Dialog und Text stehen, damit der Nutzer die Datei korrigieren und erneut starten kann (3.0.2).
    async function runImportExecute() {
        setImBusy(true)
        setImError('')
        setImSeq((n) => n + 1)
        try {
            const p = _importPayload()
            const res = await api.importZone(p)
            const outcome = importOutcome(res?.details)
            const zone = p.name.replace(/\.$/, '')
            if (outcome.ok) {
                setShowImport(false)
                setImPreview(null)
                setImContent('')
                setImName('')
                setImNs('')
                setSuccess([
                    t('zones.importedSuccess', { zone }),
                    outcome.existing.length ? `${outcome.existing.join(', ')}: ${t('zones.synced')}` : '',
                ].filter(Boolean).join(' '))
            } else {
                setImError(importProblemText(outcome, zone, t))
            }
            loadZones()
        } catch (e) {
            setImError(apiErrorText(e, t))
        } finally { setImBusy(false) }
    }

    async function handleDelete(servers, zone) {
        const targets = Array.isArray(servers) ? servers : [servers]
        const confirmKey = targets.length > 1 ? 'zones.deleteZoneAllServersConfirm' : 'zones.deleteZoneConfirm'
        if (!confirm(t(confirmKey, { zone, count: targets.length, servers: targets.join(', ') }))) return
        const errors = []
        for (const srv of targets) {
            try {
                await api.deleteZone(srv, zone)
            } catch (err) {
                errors.push(withServer(srv, apiErrorText(err, t)))
            }
        }
        if (errors.length) {
            setError(errors.join(' · '))
        } else {
            setSuccess(t('zones.deletedSuccess', { zone: zone.replace(/\.$/, '') }))
        }
        loadZones()
    }

    if (loading) return <div className="flex items-center justify-center h-64"><Loader2 className="w-8 h-8 text-accent animate-spin" /></div>

    /* ----- abgeleiteter Zustand fürs Modal ----------------------------------*/
    const domainInfo = describeDomain(createForm.name, t)
    const selectedTemplate = templates.find(tt => String(tt.id) === selectedTemplateId)

    return (
        <div className="space-y-6">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div>
                    <h1 className="text-2xl font-bold text-text-primary">{isAdmin ? t('zones.title') : t('zones.myZones')}</h1>
                    <p className="text-text-muted text-sm mt-1">{t('zones.zonesCount', { count: zones.length })}</p>
                </div>
                {isAdmin && (
                    <div className="flex flex-wrap gap-2 self-start sm:self-auto">
                        <button
                            type="button"
                            onClick={openImportModal}
                            className="flex items-center gap-2 px-4 py-2.5 border border-border bg-bg-secondary hover:bg-bg-hover text-text-primary rounded-lg font-medium text-sm transition-all"
                        >
                            <FileUp className="w-4 h-4" /> {t('zones.importZone')}
                        </button>
                        <button
                            type="button"
                            onClick={openCreateModal}
                            className="flex items-center gap-2 px-4 py-2.5 bg-gradient-to-r from-accent to-purple-600 hover:from-accent-hover hover:to-purple-700 text-white rounded-lg font-medium text-sm transition-all"
                        >
                            <Plus className="w-4 h-4" /> {t('zones.newZone')}
                        </button>
                    </div>
                )}
            </div>

            {error && (
                <div className="p-4 rounded-xl bg-danger/10 border border-danger/30 text-danger flex items-center gap-3" role="alert">
                    <AlertCircle className="w-5 h-5 shrink-0" />
                    <p className="text-sm break-words whitespace-pre-line min-w-0">{error}</p>
                    <button onClick={() => setError('')} className="ml-auto text-xs hover:underline" aria-label={t('common.closeMessage')}>{t('zones.close')}</button>
                </div>
            )}

            {success && (
                <div className="p-4 rounded-xl bg-success/10 border border-success/30 text-success flex items-center gap-3">
                    <CheckCircle className="w-5 h-5 shrink-0" />
                    <p className="text-sm flex-1">{success}</p>
                    <button onClick={() => setSuccess('')} className="text-xs hover:underline" aria-label={t('common.close')}>×</button>
                </div>
            )}

            {/* Zone table */}
            <div className="glass-card overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-sm min-w-[760px]">
                    <thead>
                        <tr className="border-b border-border">
                            <th className="text-left p-4 text-text-muted font-medium">{t('zones.zone')}</th>
                            <th className="text-left p-4 text-text-muted font-medium">{t('dashboard.type')}</th>
                            <th className="text-left p-4 text-text-muted font-medium">{t('zones.serial')}</th>
                            <th className="text-left p-4 text-text-muted font-medium">{t('zones.dnssec')}</th>
                            <th className="text-left p-4 text-text-muted font-medium">{t('audit.server')}</th>
                            <th className="text-right p-4 text-text-muted font-medium">{t('zones.actions')}</th>
                        </tr>
                    </thead>
                    <tbody>
                        {zones.map(z => {
                            const zoneServers = z._servers && z._servers.length ? z._servers : [z._server]
                            const primary = zoneServers[0]
                            return (
                            <tr
                                key={z.name}
                                className="border-b border-border/50 hover:bg-bg-hover/50 cursor-pointer transition-colors"
                                onClick={() => navigate(`/zones/${encodeURIComponent(primary)}/${encodeURIComponent(z.name)}`)}
                            >
                                <td className="p-4">
                                    <div className="flex items-center gap-2">
                                        <Globe className="w-4 h-4 text-accent-light" />
                                        <span className="font-medium text-text-primary">{z.name.replace(/\.$/, '')}</span>
                                    </div>
                                </td>
                                <td className="p-4 text-text-secondary">{z.kind}</td>
                                <td className="p-4 text-text-secondary font-mono text-xs">{z.serial}</td>
                                <td className="p-4">
                                    {z.dnssec
                                        ? <span className="inline-flex items-center gap-1 text-xs px-2 py-0.5 bg-success/10 text-success rounded-full border border-success/30"><Shield className="w-3 h-3" /> {t('zones.dnssecOn')}</span>
                                        : <span className="text-xs text-text-muted">{t('zones.dnssecOff')}</span>
                                    }
                                </td>
                                <td className="p-4 text-text-secondary">
                                    <div className="flex flex-wrap gap-1">
                                        {zoneServers.map(srv => (
                                            <span
                                                key={srv}
                                                className="text-xs px-2 py-0.5 rounded-full bg-bg-secondary border border-border text-text-secondary"
                                            >
                                                {srv}
                                            </span>
                                        ))}
                                    </div>
                                </td>
                                <td className="p-4 text-right">
                                    {isAdmin && (
                                        <button
                                            onClick={(e) => { e.stopPropagation(); handleDelete(zoneServers, z.name) }}
                                            className="p-1.5 rounded-lg text-text-muted hover:text-danger hover:bg-danger/10 transition-colors"
                                            title={t('zones.deleteZone')}
                                        >
                                            <Trash2 className="w-4 h-4" />
                                        </button>
                                    )}
                                </td>
                            </tr>
                            )
                        })}
                        {zones.length === 0 && (
                            <tr><td colSpan={6} className="p-12 text-center text-text-muted">
                                <Globe className="w-12 h-12 mx-auto mb-3 opacity-30" />
                                <p>{t('zones.noZonesYet')}</p>
                            </td></tr>
                        )}
                    </tbody>
                </table>
              </div>
            </div>

            {/* Create Zone Modal */}
            {showCreate && (
                <ModalPortal>
                    <div
                        className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4"
                        onClick={() => { if (!creating) closeCreateModal() }}
                    >
                        <div
                            ref={createDialogRef}
                            role="dialog"
                            aria-modal="true"
                            aria-labelledby={createTitleId}
                            className="glass-card p-6 w-full max-w-2xl max-h-[90vh] overflow-y-auto"
                            onClick={e => e.stopPropagation()}
                        >
                            <div className="flex items-start justify-between mb-4">
                                <h2 id={createTitleId} className="text-lg font-bold text-text-primary">{t('zones.createZone')}</h2>
                                <button
                                    type="button"
                                    onClick={() => { if (!creating) closeCreateModal() }}
                                    className="p-1 rounded hover:bg-bg-hover text-text-muted hover:text-text-primary transition-colors"
                                    title={t('common.close')}
                                    aria-label={t('common.close')}
                                >
                                    <X className="w-5 h-5" />
                                </button>
                            </div>

                            <ModalErrorBanner message={createError?.message} title={createError?.title} onClose={() => setCreateError('')} reveal={createSeq} />

                            {createResult?.details && Object.keys(createResult.details).length > 0 && (
                                <div className="mb-4 p-4 rounded-xl bg-bg-hover/50 border border-border">
                                    <p className="text-sm font-medium text-text-primary mb-2">{t('zones.resultPerServer')}</p>
                                    <ul className="space-y-1.5 text-sm">
                                        {Object.entries(createResult.details).map(([srv, status]) => {
                                            const result = parseCreateResult(status)
                                            const isError = result.kind === 'error'
                                            const isWarning = result.kind === 'dnssecError' || result.kind === 'dnssecSkipped'
                                            let text = String(status)
                                            if (result.kind === 'error') text = serverErrorText(srv, result.detail, t)
                                            else if (result.kind === 'created') text = t('zones.created')
                                            else if (result.kind === 'synced') text = t('zones.synced')
                                            else if (result.kind === 'dnssecError') text = t('zones.dnssecFailedOnServer', { detail: result.detail })
                                            else if (result.kind === 'dnssecSkipped') {
                                                text = t('zones.dnssecSkippedOnServer', { server: dnssecServerOf(createResult.details) || '—' })
                                            }
                                            return (
                                                <li key={srv} className="flex items-start gap-2">
                                                    {isError ? (
                                                        <AlertCircle className="w-4 h-4 text-danger shrink-0 mt-0.5" />
                                                    ) : isWarning ? (
                                                        <AlertTriangle className="w-4 h-4 text-warning shrink-0 mt-0.5" />
                                                    ) : (
                                                        <CheckCircle className="w-4 h-4 text-success shrink-0 mt-0.5" />
                                                    )}
                                                    <span className="text-text-secondary shrink-0">{srv}:</span>
                                                    <span className={`min-w-0 break-words ${isError ? 'text-danger' : isWarning ? 'text-warning' : 'text-text-primary'}`}>
                                                        {text}
                                                    </span>
                                                </li>
                                            )
                                        })}
                                    </ul>
                                    <button type="button" onClick={closeCreateModal} className="mt-3 text-xs text-accent-light hover:underline">{t('zones.doneClose')}</button>
                                </div>
                            )}

                            <form ref={formRef} onSubmit={handleCreate} className="space-y-4">
                                {/* Template Selector + Vorschau */}
                                {templates.length > 0 && (
                                    <div>
                                        <label className="block text-sm font-medium text-text-secondary mb-1">{t('zones.template')}</label>
                                        <select
                                            value={selectedTemplateId}
                                            onChange={handleTemplateChange}
                                            className="w-full px-3 py-2 text-sm"
                                        >
                                            <option value="">{t('zones.noTemplate')}</option>
                                            {templates.map(tt => (
                                                <option key={tt.id} value={tt.id}>
                                                    {tt.name} {tt.is_default ? '⭐' : ''} {(tt.records || []).length > 0 ? t('zones.templateRecordCount', { count: (tt.records || []).length }) : ''}
                                                </option>
                                            ))}
                                        </select>
                                        {selectedTemplate && (selectedTemplate.records || []).length > 0 && (
                                            <div className="mt-2 rounded-lg border border-accent/20 bg-accent/5 p-3">
                                                <p className="text-xs font-medium text-text-secondary mb-1.5">{t('zones.templatePreviewTitle')}</p>
                                                <ul className="space-y-1 text-xs font-mono">
                                                    {selectedTemplate.records.slice(0, 8).map((rec, i) => (
                                                        <li key={i} className="text-text-secondary">
                                                            <span className="inline-block min-w-[3.5rem] text-accent-light">{rec.type}</span>
                                                            <span className="text-text-primary">{rec.name === '@' ? '@' : `${rec.name}`}</span>
                                                            <span className="text-text-muted"> → </span>
                                                            <span>{rec.type === 'MX' && rec.prio != null ? `${rec.prio} ${rec.content}` : rec.content}</span>
                                                        </li>
                                                    ))}
                                                    {selectedTemplate.records.length > 8 && (
                                                        <li className="text-text-muted">…{t('zones.templateMoreRecords', { count: selectedTemplate.records.length - 8 })}</li>
                                                    )}
                                                </ul>
                                            </div>
                                        )}
                                        <p className="text-xs text-text-muted mt-1">
                                            {t('zones.templateHint')}{' '}
                                            <Link to="/settings" className="text-accent-light hover:underline">{t('zones.manageTemplates')}</Link>
                                        </p>
                                    </div>
                                )}

                                <div>
                                    <label className="block text-sm font-medium text-text-secondary mb-1">{t('zones.domain')}</label>
                                    <input
                                        type="text"
                                        value={createForm.name}
                                        onChange={(e) => setCreateForm({ ...createForm, name: e.target.value })}
                                        onBlur={(e) => {
                                            if (parseCidrToArpa(e.target.value)) return
                                            const cleaned = cleanupDomainInput(e.target.value)
                                            if (cleaned && cleaned !== e.target.value.trim().toLowerCase()) {
                                                setCreateForm(prev => ({ ...prev, name: cleaned }))
                                            }
                                        }}
                                        placeholder={t('zones.domainPlaceholder')}
                                        className="w-full px-3 py-2 text-sm"
                                        required
                                        data-autofocus
                                        autoComplete="off"
                                        spellCheck={false}
                                    />
                                    {createForm.name.trim() !== '' && (
                                        domainInfo.error
                                            ? <p className="mt-1 text-xs text-danger flex items-center gap-1"><AlertCircle className="w-3 h-3" /> {domainInfo.error}</p>
                                            : <p className="mt-1 text-xs text-success flex items-center gap-1"><CheckCircle className="w-3 h-3" /> {domainInfo.hint}</p>
                                    )}
                                    <p className="mt-1 text-xs text-text-muted">{t('zones.domainCleanupHint')}</p>
                                </div>

                                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                                    <div>
                                        <label className="block text-sm font-medium text-text-secondary mb-1">{t('dashboard.type')}</label>
                                        <select
                                            value={createForm.kind}
                                            onChange={(e) => setCreateForm({ ...createForm, kind: e.target.value })}
                                            className="w-full px-3 py-2 text-sm"
                                        >
                                            <option value="Native">{t('zones.nativeRecommended')}</option>
                                            <option value="Master">Master</option>
                                            <option value="Slave">Slave</option>
                                        </select>
                                        <p className="text-xs text-text-muted mt-1 leading-relaxed">
                                            <strong className="text-text-secondary">Native:</strong> {t('zones.typeHintNative')}<br/>
                                            <strong className="text-text-secondary">Master/Slave:</strong> {t('zones.typeHintMasterSlave')}
                                        </p>
                                    </div>
                                    <div>
                                        <label className="block text-sm font-medium text-text-secondary mb-1">SOA-EDIT-API</label>
                                        <select
                                            value={createForm.soa_edit_api}
                                            onChange={(e) => setCreateForm({ ...createForm, soa_edit_api: e.target.value })}
                                            className="w-full px-3 py-2 text-sm"
                                        >
                                            <option value="DEFAULT">DEFAULT</option>
                                            <option value="INCEPTION-INCREMENT">INCEPTION-INCREMENT</option>
                                            <option value="EPOCH">EPOCH</option>
                                        </select>
                                        <p className="text-xs text-text-muted mt-1 leading-relaxed">
                                            {t('zones.soaEditQuestion')}<br/>
                                            <strong className="text-text-secondary">DEFAULT:</strong> {t('zones.soaEditDefault')}<br/>
                                            <strong className="text-text-secondary">INCEPTION-INCREMENT:</strong> {t('zones.soaEditInception')}<br/>
                                            <strong className="text-text-secondary">EPOCH:</strong> {t('zones.soaEditEpoch')}
                                        </p>
                                    </div>
                                </div>

                                {/* Nameserver-Liste */}
                                <div>
                                    <div className="flex items-center justify-between mb-1">
                                        <label className="block text-sm font-medium text-text-secondary">{t('templates.nameservers')}</label>
                                        <button
                                            type="button"
                                            onClick={() => setNameservers(list => [...list, ''])}
                                            className="text-xs flex items-center gap-1 text-accent-light hover:underline"
                                        >
                                            <Plus className="w-3 h-3" /> {t('zones.addNameserver')}
                                        </button>
                                    </div>
                                    <div className="space-y-2">
                                        {nameservers.map((ns, idx) => {
                                            const err = validateNameserver(ns, t)
                                            return (
                                                <div key={idx}>
                                                    <div className="flex gap-2 items-start">
                                                        <input
                                                            type="text"
                                                            value={ns}
                                                            onChange={(e) => setNameservers(list => list.map((v, i) => i === idx ? e.target.value : v))}
                                                            placeholder={`ns${idx + 1}.example.com`}
                                                            className={`flex-1 px-3 py-2 text-sm ${ns.trim() && err ? 'border-danger/60' : ''}`}
                                                            autoComplete="off"
                                                            spellCheck={false}
                                                        />
                                                        {nameservers.length > 1 && (
                                                            <button
                                                                type="button"
                                                                onClick={() => setNameservers(list => list.filter((_, i) => i !== idx))}
                                                                className="p-2 rounded text-text-muted hover:text-danger hover:bg-danger/10 transition-colors"
                                                                title={t('zones.removeNameserver')}
                                                            >
                                                                <Trash2 className="w-4 h-4" />
                                                            </button>
                                                        )}
                                                    </div>
                                                    {ns.trim() && err && (
                                                        <p className="mt-1 text-xs text-danger flex items-center gap-1"><AlertCircle className="w-3 h-3" /> {err}</p>
                                                    )}
                                                </div>
                                            )
                                        })}
                                    </div>
                                    <p className="text-xs text-text-muted mt-1">
                                        {t('zones.nameserverListHint')}{' '}
                                        <Link to="/settings" className="text-accent-light hover:underline">{t('zones.defaultInSettings')}</Link>.
                                    </p>
                                </div>

                                <div>
                                    <label className="flex items-start gap-2 cursor-pointer">
                                        <input
                                            type="checkbox"
                                            checked={createForm.enable_dnssec}
                                            onChange={(e) => setCreateForm({ ...createForm, enable_dnssec: e.target.checked })}
                                            className="w-4 h-4 rounded mt-0.5"
                                        />
                                        <div>
                                            <span className="text-sm text-text-secondary">{t('zones.enableDnssec')}</span>
                                        </div>
                                    </label>
                                    {createForm.enable_dnssec && (
                                        <div className="mt-2 ml-6 space-y-2">
                                            <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-100">
                                                <p className="font-medium mb-1 flex items-center gap-1.5">
                                                    <Shield className="w-3.5 h-3.5" />
                                                    {t('zones.dnssecRegistrarTitle')}
                                                </p>
                                                <p className="text-amber-100/90 leading-snug">{t('zones.dnssecRegistrarBody')}</p>
                                            </div>
                                            <div className="rounded-lg border border-border bg-bg-secondary/30">
                                                <button
                                                    type="button"
                                                    onClick={() => setShowDnssecOpts(v => !v)}
                                                    aria-expanded={showDnssecOpts}
                                                    className="w-full flex items-center gap-2 px-3 py-2 text-sm text-text-secondary hover:text-text-primary"
                                                >
                                                    {showDnssecOpts ? <ChevronDown className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />}
                                                    {t('zones.dnssecOptions')}
                                                </button>
                                                {showDnssecOpts && (
                                                    <div className="px-3 pb-3">
                                                        <DnssecOptionsFields value={dnssecOpts} onChange={setDnssecOpts} disabled={creating} />
                                                    </div>
                                                )}
                                            </div>
                                        </div>
                                    )}
                                </div>

                                <div className="flex justify-between items-center gap-3 pt-2 border-t border-border">
                                    <p className="text-xs text-text-muted hidden sm:block">{t('zoneDetail.kbdHint')}</p>
                                    <div className="flex justify-end gap-3">
                                        <button type="button" onClick={closeCreateModal} className="px-4 py-2 text-sm text-text-secondary hover:text-text-primary transition-colors">
                                            {t('common.cancel')}
                                        </button>
                                        <button
                                            type="submit"
                                            disabled={creating || !!domainInfo.error}
                                            className="px-4 py-2 bg-gradient-to-r from-accent to-purple-600 text-white rounded-lg text-sm font-medium disabled:opacity-50 flex items-center gap-2"
                                        >
                                            {creating && <Loader2 className="w-4 h-4 animate-spin" />}
                                            {t('settings.create')}
                                        </button>
                                    </div>
                                </div>
                            </form>
                        </div>
                    </div>
                </ModalPortal>
            )}

            {showImport && isAdmin && (
                <ModalPortal>
                    <div
                        className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4"
                        onClick={closeImportModal}
                    >
                        <div
                            ref={importDialogRef}
                            role="dialog"
                            aria-modal="true"
                            aria-labelledby={importTitleId}
                            className="glass-card p-6 w-full max-w-3xl max-h-[90vh] overflow-y-auto"
                            onClick={(e) => e.stopPropagation()}
                        >
                            <div className="flex items-start justify-between mb-4">
                                <h2 id={importTitleId} className="text-lg font-bold text-text-primary">{t('zones.importTitle')}</h2>
                                <button type="button" onClick={closeImportModal} className="p-1 rounded hover:bg-bg-hover" title={t('common.close')} aria-label={t('common.close')}><X className="w-5 h-5" /></button>
                            </div>
                            <ModalErrorBanner message={imError} onClose={() => setImError('')} reveal={imSeq} />
                            <div className="space-y-3 text-sm">
                                <div>
                                    <label className="block text-text-muted text-xs mb-1">{t('zones.importName')}</label>
                                    <input value={imName} onChange={(e) => setImName(e.target.value)} className="w-full px-3 py-2" placeholder="example.com" data-autofocus />
                                </div>
                                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                                    <div>
                                        <label className="block text-text-muted text-xs mb-1">{t('zones.importKind')}</label>
                                        <select value={imKind} onChange={(e) => setImKind(e.target.value)} className="w-full px-3 py-2">
                                            <option value="Native">Native</option>
                                            <option value="Master">Master</option>
                                        </select>
                                    </div>
                                    <div>
                                        <label className="block text-text-muted text-xs mb-1">{t('zones.importNs')}</label>
                                        <input
                                            value={imNs}
                                            onChange={(e) => setImNs(e.target.value)}
                                            className="w-full px-3 py-2"
                                            placeholder="ns1.example.com, ns2.example.com"
                                            aria-describedby={importNsHintId}
                                            autoComplete="off"
                                            spellCheck={false}
                                        />
                                        <p id={importNsHintId} className="text-text-muted text-xs mt-1">{t('zones.importNsHint')}</p>
                                    </div>
                                </div>
                                <div>
                                    <label className="block text-text-muted text-xs mb-1">{t('zones.importContent')}</label>
                                    <textarea value={imContent} onChange={(e) => setImContent(e.target.value)} className="w-full min-h-[180px] font-mono text-xs px-3 py-2" spellCheck={false} />
                                </div>
                                {imPreview && (
                                    <div className="rounded-lg border border-border p-3 text-xs space-y-1 max-h-48 overflow-y-auto">
                                        {imPreview.parse_error && (
                                            <p className="text-danger">{t('zones.importParseError', { err: imPreview.parse_error })}</p>
                                        )}
                                        <p>{t('zones.importPreviewExists', { answer: imPreview.zone_exists ? t('common.yes') : t('common.no') })}</p>
                                        {imPreview.zone_exists && <p className="text-amber-200">{t('zones.importExistsNote')}</p>}
                                        <p>{t('zones.importPreviewCounts', { add: imPreview.would_add_total ?? 0, remove: imPreview.would_remove_total ?? 0 })}</p>
                                        {/* LUA in der Datei (F15 2.6/6.8): Anzahl, Hinweis, Auffaelligkeiten, Sperre bei Policy "disabled" */}
                                        {imPreview.lua_count > 0 && (
                                            <>
                                                <p className="text-amber-200">{t('lua.import.found', { count: imPreview.lua_count })}</p>
                                                <p className="text-text-muted">{t('lua.import.enableHint')}</p>
                                            </>
                                        )}
                                        {imPreview.lua_issues?.length > 0 && (
                                            <div className="text-amber-200">
                                                <p className="font-medium">{t('lua.import.issues')}</p>
                                                <ul className="list-disc pl-5">
                                                    {imPreview.lua_issues.map((issue) => (
                                                        <li key={`${issue.line}:${issue.message}`}>
                                                            {t('lua.import.issueLine', { line: issue.line, message: issue.message })}
                                                        </li>
                                                    ))}
                                                </ul>
                                            </div>
                                        )}
                                        {imPreview.lua_updates_blocked?.length > 0 && (
                                            <div className="text-danger" role="alert">
                                                <p className="font-medium">
                                                    {t('lua.import.updatesBlocked', { servers: imPreview.lua_updates_blocked.join(', ') })}
                                                </p>
                                                <p>{t('lua.settings.updatesHint')}</p>
                                            </div>
                                        )}
                                        {imPreview.lua_blocked && (
                                            <div className="text-danger" role="alert">
                                                <p className="font-medium">{t('lua.import.blocked')}</p>
                                                {imPreview.lua_blocked_lines?.length > 0 && (
                                                    <p>{t('lua.import.blockedLines', { lines: imPreview.lua_blocked_lines.join(', ') })}</p>
                                                )}
                                            </div>
                                        )}
                                    </div>
                                )}
                                <div className="flex flex-wrap justify-end gap-2 pt-2">
                                    <button type="button" disabled={imBusy} onClick={runImportPreview} className="px-3 py-2 rounded-lg bg-bg-secondary text-sm">
                                        {imBusy ? <Loader2 className="w-4 h-4 inline animate-spin" /> : null} {t('zones.importPreview')}
                                    </button>
                                    <button type="button" disabled={imBusy || !imPreview || !!imPreview.lua_blocked} onClick={runImportExecute} className="px-3 py-2 rounded-lg bg-gradient-to-r from-accent to-purple-600 text-white text-sm">
                                        {t('zones.importRun')}
                                    </button>
                                </div>
                            </div>
                        </div>
                    </div>
                </ModalPortal>
            )}
        </div>
    )
}
