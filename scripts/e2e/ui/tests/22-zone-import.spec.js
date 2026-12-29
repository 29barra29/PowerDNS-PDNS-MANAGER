// Import-Dialog (3.0.2): keine Beispiel-Nameserver, Import mit NS-Records aus der Datei, bei Fehler, Teilerfolg oder
// schon vorhandener Zone bleiben Dialog und Text stehen, Hinweis auf Server ohne LUA-Aenderungen (PowerDNS 5.1).
// Antworten, die nur das Backend ab 3.0.2 bzw. ein gesperrter Server liefert, kommen aus page.route.
const { test, expect } = require('../fixtures/test')
const { uniqueZone } = require('../fixtures/api')
const { t, exact } = require('../fixtures/i18n')
const { field, dialog } = require('../fixtures/ui')

const bare = (zone) => zone.replace(/\.$/, '')
const IMPORT = '**/api/v1/zones/import'
const PREVIEW = '**/api/v1/zones/import/preview'

const zoneFile = (zone) => [
  `$ORIGIN ${zone}`,
  '$TTL 3600',
  '@ IN SOA ns1.e2e.test. hostmaster.e2e.test. 1 10800 3600 604800 3600',
  '@ IN NS ns1.e2e.test.',
  '@ IN NS ns2.e2e.test.',
  'www IN A 192.0.2.80',
].join('\n')

async function openImport(page, zone, content = zoneFile(zone)) {
  await page.goto('/zones')
  await page.getByRole('button', { name: t('zones.importZone') }).click()
  const dlg = dialog(page, t('zones.importTitle'))
  await expect(dlg).toBeVisible()
  await field(dlg, t('zones.importName')).fill(bare(zone))
  await field(dlg, t('zones.importContent')).fill(content)
  return dlg
}

const run = (dlg) => dlg.getByRole('button', { name: exact(t('zones.importRun')) })
const preview = (dlg) => dlg.getByRole('button', { name: t('zones.importPreview') })

test.describe('Zone importieren', () => {
  const zones = []
  test.afterAll(async ({ adminApi }) => {
    for (const z of zones) await adminApi.deleteZone(z)
  })

  test('Import mit NS-Records aus der Datei, danach ist die Zone schon vorhanden', async ({ page, adminApi }) => {
    const zone = uniqueZone('ui-import')
    zones.push(zone)
    let dlg = await openImport(page, zone)
    await expect(field(dlg, t('zones.importNs'))).toHaveValue('')
    await expect(dlg.getByText(t('zones.importNsHint'))).toBeVisible()
    await expect(run(dlg)).toBeDisabled()
    await preview(dlg).click()
    await expect(run(dlg)).toBeEnabled()
    await run(dlg).click()
    await expect(page.getByText(t('zones.importedSuccess', { zone: bare(zone) }))).toBeVisible()
    await expect(dlg).toBeHidden()
    for (const srv of ['ns1', 'ns2']) {
      expect(await adminApi.rrsetContents(srv, zone, zone, 'NS')).toEqual(['ns1.e2e.test.', 'ns2.e2e.test.'])
      expect(await adminApi.rrsetContents(srv, zone, `www.${zone}`, 'A')).toEqual(['192.0.2.80'])
    }

    dlg = await openImport(page, zone)
    await preview(dlg).click()
    await expect(dlg.getByText(t('zones.importExistsNote'))).toBeVisible()
    await run(dlg).click()
    await expect(dlg.getByRole('alert')).toContainText(t('zones.importNothing', { zone: bare(zone) }))
    await expect(field(dlg, t('zones.importContent'))).toHaveValue(zoneFile(zone))
  })

  test('Fehler und Teilerfolg: Dialog und Text bleiben, Grund je Server uebersetzt', async ({ page, guard }) => {
    guard.allow(/status of 502/)
    const zone = uniqueZone('ui-importerr')
    const dlg = await openImport(page, zone)
    await preview(dlg).click()
    await expect(run(dlg)).toBeEnabled()

    await page.route(IMPORT, (route) => route.fulfill({
      status: 502,
      json: { detail: {
        message: 'Import auf keinem Server gelungen', code: 'zone_import_failed',
        results: { ns1: 'Nameserver is not canonical', ns2: 'error: enable-lua-record-updates=yes fehlt' },
      } },
    }))
    await run(dlg).click()
    const banner = dlg.getByRole('alert').filter({ hasText: t('zones.importFailed') })
    await expect(banner).toBeFocused()
    await expect(banner).toContainText('ns1: Nameserver is not canonical')
    await expect(banner).toContainText(t('lua.updatesDisabledError', { server: 'ns2' }))
    await expect(field(dlg, t('zones.importContent'))).toHaveValue(zoneFile(zone))

    await page.unroute(IMPORT)
    await page.route(IMPORT, (route) => route.fulfill({
      json: { message: 'import completed', details: { ns1: 'imported', ns2: 'error: RRset conflict' } },
    }))
    await run(dlg).click()
    await expect(dlg.getByRole('alert')).toContainText(t('zones.importPartial', { servers: 'ns1' }))
    await expect(dlg.getByRole('alert')).toContainText('ns2: RRset conflict')
    await expect(field(dlg, t('zones.importContent'))).toHaveValue(zoneFile(zone))
    await expect(page.getByText('import completed')).toHaveCount(0)
  })

  test('Vorschau: Server, die LUA-Records ablehnen, werden genannt; Start bleibt moeglich', async ({ page }) => {
    const zone = uniqueZone('ui-importlua')
    await page.route(PREVIEW, async (route) => {
      const res = await route.fetch()
      await route.fulfill({ response: res, json: { ...(await res.json()), lua_updates_blocked: ['ns2'] } })
    })
    const dlg = await openImport(page, zone, `${zoneFile(zone)}\nlua IN LUA A "pickrandom({'192.0.2.1'})"`)
    await preview(dlg).click()
    await expect(dlg.getByText(t('lua.import.updatesBlocked', { servers: 'ns2' }))).toBeVisible()
    await expect(dlg.getByText(t('lua.settings.updatesHint'))).toBeVisible()
    await expect(run(dlg)).toBeEnabled()
  })
})
