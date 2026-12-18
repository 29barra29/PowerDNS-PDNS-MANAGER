// SOA-Hostmaster-Reparatur (3.0.1): Banner in der Zonenansicht und Wartungskarte unter Einstellungen -> DNS-Optionen.
// Eigene Testzonen mit absichtlich falschem RNAME (zweiter Nameserver, wie PDNS Manager 2.2.0 bis 2.4.1 ihn beim
// Anlegen eingetragen hat), direkt in PowerDNS gesetzt – keine Altdaten noetig.
// Geprueft: Reparatur aus dem Banner, Erfolgsmeldung mit role="status" bekommt den Fokus (das Banner samt Knopf
// verschwindet) und gibt ihn beim Ausblenden an die Zonen-Ueberschrift weiter; "Alle reparieren" in der Karte zeigt das
// Ergebnis je Zone, danach ist nichts mehr offen (kein Knopf mehr, kein zweiter Lauf mit denselben Zonen).
// Selektoren nur ueber Texte, die es schon vor dem Locale-Merge gibt (neue 3.0.1-Texte kommen per Fragment).
const { test, expect } = require('../fixtures/test')
const { pdns, uniqueZone } = require('../fixtures/api')
const { t, pattern } = require('../fixtures/i18n')
const { zonePath, acceptNextConfirm } = require('../fixtures/ui')

const SERVERS = ['ns1', 'ns2']
const wrongSoa = (serial) => `ns1.e2e.test. ns2.e2e.test. ${serial} 10800 3600 604800 3600`

/** Zone anlegen (ns1+ns2) und den Hostmaster auf beiden Servern auf den zweiten Nameserver setzen. */
async function createBrokenZone(adminApi, prefix) {
  const zone = uniqueZone(prefix)
  await adminApi.createZone(zone)
  for (const srv of SERVERS) await pdns.replace(srv, zone, zone, 'SOA', wrongSoa(2026121801), 3600)
  return zone
}

async function rnameOn(adminApi, server, zone) {
  const [soa] = await adminApi.rrsetContents(server, zone, zone, 'SOA')
  return String(soa || '').split(/\s+/)[1]
}

test.describe('SOA-Hostmaster (3.0.1)', () => {
  const zones = []
  test.afterAll(async ({ adminApi }) => {
    for (const z of zones) await adminApi.deleteZone(z)
  })

  test('Banner: reparieren, Fokus auf die Erfolgsmeldung, danach auf die Ueberschrift', async ({ page, adminApi }) => {
    const zone = await createBrokenZone(adminApi, 'ui-soa')
    zones.push(zone)
    await page.goto(zonePath(zone))
    const banner = page.getByRole('status').filter({ hasText: t('soaRepair.bannerTitle') })
    await expect(banner).toBeVisible()
    await expect(banner).toContainText('ns2.e2e.test.')
    await expect(banner).toContainText(`hostmaster.${zone}`)

    const confirm = acceptNextConfirm(page)
    await banner.getByRole('button', { name: t('soaRepair.repairButton') }).click()
    expect(await confirm).toContain(`hostmaster.${zone}`)

    const ok = page.getByRole('status').filter({ hasText: pattern('soaRepair.repairedOk') })
    await expect(ok).toBeVisible()
    await expect(ok).toBeFocused()
    await expect(banner).toHaveCount(0)
    // Die Meldung schliesst sich nach einigen Sekunden selbst: Fokus geht auf die Ueberschrift, nicht auf <body>
    await expect(ok).toHaveCount(0, { timeout: 15_000 })
    await expect(page.getByRole('heading', { level: 1, name: zone.replace(/\.$/, ''), exact: true })).toBeFocused()
    for (const srv of SERVERS) await expect.poll(() => rnameOn(adminApi, srv, zone)).toBe(`hostmaster.${zone}`)
  })

  test('Karte: pruefen, alle reparieren, danach nichts mehr offen', async ({ page, adminApi }) => {
    const broken = [await createBrokenZone(adminApi, 'ui-soa-a'), await createBrokenZone(adminApi, 'ui-soa-b')]
    zones.push(...broken)
    await page.goto('/settings?tab=dns')
    const card = page.locator('.glass-card').filter({ has: page.getByRole('heading', { name: t('soaRepair.cardTitle') }) })
    await card.getByRole('button', { name: t('soaRepair.scanButton') }).click()
    for (const zone of broken) await expect(card.getByRole('link', { name: zone, exact: true })).toBeVisible()

    const repairAll = card.getByRole('button', { name: pattern('soaRepair.repairAllButton_other') })
    const confirm = acceptNextConfirm(page)
    await repairAll.click()
    await confirm
    const done = card.getByRole('status').filter({ hasText: pattern('soaRepair.bulkDone') })
    await expect(done).toBeVisible()
    // Ergebnis je Zone bleibt sichtbar; Knopf weg (nur noch offene Zonen zaehlen), Fokus auf der Meldung
    for (const zone of broken) {
      const row = card.locator('li').filter({ has: page.getByRole('link', { name: zone, exact: true }) })
      await expect(row).toContainText(t('soaRepair.resultRepaired'))
      for (const srv of SERVERS) await expect.poll(() => rnameOn(adminApi, srv, zone)).toBe(`hostmaster.${zone}`)
    }
    await expect(repairAll).toHaveCount(0)
    await expect(done).toBeFocused()
  })
})
