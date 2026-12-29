// Zonen: Fehler beim Anlegen und Laden (3.0.2). Scheitert das Anlegen auf einem oder allen Servern, bleiben Dialog und
// Eingaben stehen, ein zweiter Versuch gelingt; DNSSEC wird dabei nicht auf einem zweiten Server eingerichtet. Kann
// PowerDNS einen Record nicht lesen, bietet die Zonenansicht das Loeschen an; "nicht erreichbar" ist uebersetzt.
// Die Fehlerantworten kommen aus page.route (sie brauchen einen gestoerten Server), Anlegen und Loeschen laufen echt.
// Ein Test legt den nicht lesbaren Record wirklich in PowerDNS an (ab 5.1 moeglich) und nutzt die echten Antworten.
const { test, expect } = require('../fixtures/test')
const { PanelApi, uniqueZone } = require('../fixtures/api')
const { t, exact } = require('../fixtures/i18n')
const { PDNS } = require('../fixtures/env')
const { field, dialog, zonePath, acceptNextConfirm } = require('../fixtures/ui')

const bare = (zone) => zone.replace(/\.$/, '')
const ZONES = '**/api/v1/zones'

/** Laden der Zone (Records und Zonendaten) beantwortet der Test, solange respond() etwas liefert. */
function answerLoad(page, respond) {
  return page.route(/\/api\/v1\/(records\/ns1\/[^/?]+|zones\/ns1\/[^/?]+\/detail)$/, (route) => {
    const response = route.request().method() === 'GET' ? respond() : null
    return response ? route.fulfill(response) : route.fallback()
  })
}

async function openCreate(page, zone) {
  await page.goto('/zones')
  await page.getByRole('button', { name: t('zones.newZone') }).click()
  const dlg = dialog(page, t('zones.createZone'))
  await field(dlg, t('zones.domain')).fill(bare(zone))
  await dlg.locator('input[placeholder="ns1.example.com"]').fill('ns1.e2e.test')
  return dlg
}

const submit = (dlg) => dlg.getByRole('button', { name: exact(t('settings.create')) })

/** Naechste POST /zones beantwortet der Test, danach wieder das Backend. */
function answerCreate(page, response) {
  let open = true
  return page.route(ZONES, (route) => {
    if (!open || route.request().method() !== 'POST') return route.fallback()
    open = false
    return route.fulfill(response)
  })
}

test.describe('Zone anlegen: Fehler je Server', () => {
  const zones = []
  test.afterAll(async ({ adminApi }) => {
    for (const z of zones) await adminApi.deleteZone(z)
  })

  test('auf keinem Server angelegt: Gruende im Dialog, Eingaben bleiben, zweiter Versuch gelingt', async ({ page, guard }) => {
    guard.allow(/status of 502/)
    const zone = uniqueZone('ui-createerr')
    zones.push(zone)
    const dlg = await openCreate(page, zone)
    await answerCreate(page, {
      status: 502,
      json: { detail: {
        message: 'nirgends angelegt', code: 'zone_create_failed',
        results: { ns1: 'error: Nameserver is not canonical', ns2: 'skipped (read-only)' },
      } },
    })
    await submit(dlg).click()
    const banner = dlg.getByRole('alert')
    await expect(banner).toContainText(t('zones.createFailed'))
    await expect(banner).toBeFocused()
    await expect(banner).toContainText('ns1: Nameserver is not canonical')
    await expect(banner).not.toContainText('ns2')
    await expect(field(dlg, t('zones.domain'))).toHaveValue(bare(zone))
    await expect(dlg.locator('input[placeholder="ns1.example.com"]')).toHaveValue('ns1.e2e.test')

    await submit(dlg).click()
    await expect(page.getByText(t('zones.createdSuccess', { zone: bare(zone) }))).toBeVisible()
    await expect(dlg).toBeHidden()

    // dieselbe Zone noch einmal: kein Erfolg melden, wo nichts passiert ist
    const again = await openCreate(page, zone)
    await submit(again).click()
    await expect(again.getByRole('alert')).toContainText(t('zones.createNothing', { zone: bare(zone), servers: 'ns1, ns2' }))
    await expect(field(again, t('zones.domain'))).toHaveValue(bare(zone))
    await expect(page.getByText(t('zones.createdSuccess', { zone: bare(zone) }))).toHaveCount(0)
  })

  test('Teilerfolg mit DNSSEC: Dialog bleibt, DNSSEC ist fuer den naechsten Versuch abgewaehlt', async ({ page }) => {
    const zone = uniqueZone('ui-createpart')
    const dlg = await openCreate(page, zone)
    const dnssec = dlg.locator('label').filter({ hasText: t('zones.enableDnssec') }).locator('input[type="checkbox"]')
    await dnssec.check()
    await answerCreate(page, { json: { message: 'created', details: { ns1: 'created', ns2: 'error: boom' } } })
    await submit(dlg).click()
    const banner = dlg.getByRole('alert')
    await expect(banner).toContainText(t('zones.createPartial', { servers: 'ns1' }))
    await expect(banner).toContainText('ns2: boom')
    await expect(banner).toContainText(t('zones.createPartialDnssec', { server: 'ns1' }))
    await expect(dnssec).not.toBeChecked()
    await expect(field(dlg, t('zones.domain'))).toHaveValue(bare(zone))
    await expect(page.getByText(t('zones.createdSuccess', { zone: bare(zone) }))).toHaveCount(0)
  })
})

test.describe('Zone nicht lesbar', () => {
  const zones = []
  test.afterAll(async ({ adminApi }) => {
    for (const z of zones) await adminApi.deleteZone(z)
  })

  const unreadable = (record) => ({
    status: 422,
    json: { detail: { message: 'nicht lesbar', code: 'zone_record_unreadable', server: 'ns1', ...record } },
  })

  test('Banner nennt den Eintrag und loescht ihn samt aller Werte auf allen Servern', async ({ page, adminApi, guard }) => {
    guard.allow(/status of 422/)
    const zone = uniqueZone('ui-unreadable')
    zones.push(zone)
    await adminApi.createZone(zone)
    const name = `kaputt.${zone}`
    await adminApi.addRecord('ns1', zone, { name, type: 'A', contents: ['192.0.2.44', '192.0.2.45'] })
    // PowerDNS gibt die Zone erst wieder aus, wenn der Record weg ist
    let gone = false
    const sent = []
    page.on('request', (req) => { if (req.method() === 'DELETE') sent.push(req.postDataJSON()) })
    page.on('response', (res) => { if (res.request().method() === 'DELETE' && res.ok()) gone = true })
    await answerLoad(page, () => (gone ? null : unreadable({ record: name, type: 'A' })))
    await page.goto(zonePath(zone))

    const banner = page.getByRole('alert')
    await expect(banner).toContainText(t('zoneDetail.unreadableIntro', { server: 'ns1', record: `${bare(name)} (A)` }))
    await expect(page.getByText(t('zoneDetail.noRecordsTitle'))).toHaveCount(0)
    await expect(page.getByText(t('dnssec.loading')), 'DNSSEC-Karte wartet nicht endlos').toHaveCount(0)
    await expect(page.getByText(t('zoneDetail.recordsCount', { server: 'ns1', count: 0 }))).toHaveCount(0)

    const confirm = acceptNextConfirm(page)
    await banner.getByRole('button', { name: t('zoneDetail.unreadableDeleteButton') }).click()
    expect(await confirm).toBe(t('zoneDetail.unreadableDeleteConfirm', { name: bare(name), type: 'A', servers: 'ns1, ns2' }))
    const ok = page.getByText(t('zoneDetail.recordDeleted', { type: 'A', name: bare(name) }))
    await expect(ok).toBeVisible()
    await expect(banner).toHaveCount(0)
    expect(sent).toEqual([{ name, type: 'A', manage_ptr: false }])
    for (const srv of ['ns1', 'ns2']) expect(await adminApi.rrsetContents(srv, zone, name, 'A')).toEqual([])
    await expect(page.getByText('ns1.e2e.test.').first()).toBeVisible()
  })

  test('echter nicht lesbarer Record: PowerDNS verweigert die Zone, nach dem Loeschen ist sie wieder da', async ({ page, request, adminApi, guard }) => {
    guard.allow(/status of 422/)
    const zone = uniqueZone('ui-broken')
    zones.push(zone)
    // PowerDNS 5.1 legt die Zone an und meldet erst beim Zuruecklesen 422 – so entsteht der Zustand nach einem Upgrade
    const made = await request.post(`${PDNS.ns1.url}/api/v1/servers/localhost/zones`, {
      headers: { 'X-API-Key': PDNS.ns1.key },
      data: {
        name: zone, kind: 'Native', nameservers: ['ns1.e2e.test.'],
        zone: 'gut 300 IN TXT "ok"\nsip 300 IN NAPTR 100 10 "u" "E2U+sip" "!^(.*)$!sip:\\1@e2e.test!" .\n',
      },
    })
    test.skip(made.ok(), 'PowerDNS vor 5.1 gibt die Zone trotzdem aus')
    await page.goto(zonePath(zone))
    const banner = page.getByRole('alert')
    await expect(banner).toContainText(t('zoneDetail.unreadableIntro', { server: 'ns1', record: `sip.${bare(zone)} (NAPTR)` }))
    const confirm = acceptNextConfirm(page)
    await banner.getByRole('button', { name: t('zoneDetail.unreadableDeleteButton') }).click()
    await confirm
    await expect(page.getByText(t('zoneDetail.recordDeleted', { type: 'NAPTR', name: `sip.${bare(zone)}` }))).toBeVisible()
    await expect(banner).toHaveCount(0)
    await expect(page.getByText(`gut.${bare(zone)}`).first()).toBeVisible()
    expect(await adminApi.rrsetContents('ns1', zone, `gut.${zone}`, 'TXT')).toEqual(['"ok"'])
  })

  test('ohne Namen des Eintrags bzw. ohne Schreibrecht gibt es keinen Knopf', async ({ page, adminApi, openAs, guard }) => {
    guard.allow(/status of 422/)
    const zone = uniqueZone('ui-unreadable2')
    zones.push(zone)
    await adminApi.createZone(zone)
    await answerLoad(page, () => unreadable({}))
    await page.goto(zonePath(zone))
    await expect(page.getByRole('alert')).toContainText(t('zoneDetail.zoneUnreadable', { server: 'ns1' }))
    await expect(page.getByRole('button', { name: t('zoneDetail.unreadableDeleteButton') })).toHaveCount(0)

    const user = await adminApi.createUser()
    const api = await PanelApi.login(user.username, user.password)
    try {
      await adminApi.setUserZones(user.id, { [zone]: 'read' })
      const reader = await openAs(api)
      await answerLoad(reader, () => unreadable({ record: `kaputt.${zone}`, type: 'LOC' }))
      await reader.goto(zonePath(zone))
      await expect(reader.getByRole('alert')).toContainText(t('zoneDetail.unreadableIntro', { server: 'ns1', record: `kaputt.${bare(zone)} (LOC)` }))
      await expect(reader.getByRole('button', { name: t('zoneDetail.unreadableDeleteButton') })).toHaveCount(0)
    } finally {
      await api.dispose()
      await adminApi.deleteUser(user.id)
    }
  })

  test('Server antwortet nicht: uebersetzter Text, Adresse nur wenn das Backend sie nennt', async ({ page, adminApi, guard }) => {
    guard.allow(/status of 503/)
    const zone = uniqueZone('ui-unreachable')
    zones.push(zone)
    await adminApi.createZone(zone)
    let message = "Cannot connect to PowerDNS server 'ns1' at http://192.0.2.53:8081"
    await answerLoad(page, () => ({ status: 503, json: { detail: { message, code: 'pdns_unreachable', server: 'ns1' } } }))
    await page.goto(zonePath(zone))
    await expect(page.getByRole('alert')).toContainText(t('apiErrors.pdnsUnreachableAt', { server: 'ns1', url: 'http://192.0.2.53:8081' }))
    message = "Cannot connect to PowerDNS server 'ns1'"
    await page.reload()
    await expect(page.getByRole('alert')).toContainText(t('apiErrors.pdnsUnreachable', { server: 'ns1' }))
  })
})
