// Texte in Record-Werten (3.0.2): Umlaute lesbar in Tabelle, Filter, Formular und Loeschrueckfrage, gespeichert als
// \DDD; lange TXT-Werte nach Bytes zerlegt; Punycode-Vorschlag bei Umlauten im Namen; Fehlerbanner im Record-Dialog
// rollt ins Bild und bekommt den Fokus; Warnung, wenn ein Peer den bisherigen Wert nicht hat.
const { test, expect } = require('../fixtures/test')
const { uniqueZone, pdns } = require('../fixtures/api')
const { t, exact } = require('../fixtures/i18n')
const { field, zonePath, dialog, rowWith, acceptNextConfirm } = require('../fixtures/ui')

const bare = (zone) => zone.replace(/\.$/, '')

async function openAdd(page, type) {
  await page.getByRole('main').getByRole('button', { name: t('zoneDetail.addRecord') }).first().click()
  const add = dialog(page, t('zoneDetail.addRecord'))
  if (type) await field(add, t('zoneDetail.recordType')).selectOption(type)
  return add
}

test.describe('Texte in Record-Werten', () => {
  const zones = []
  test.afterAll(async ({ adminApi }) => {
    for (const z of zones) await adminApi.deleteZone(z)
  })

  test('vorhandener TXT-Wert mit Umlauten: Anzeige, Filter, Formular, TTL-Aenderung laesst den Wert in Ruhe', async ({ page, adminApi }) => {
    const zone = uniqueZone('ui-txt')
    zones.push(zone)
    await adminApi.createZone(zone)
    const name = `text.${zone}`
    // "Büro" und eine eigene Aufteilung in zwei Teile, so wie PowerDNS sie liefert
    const wire = '"B\\195\\188ro Nord" "Raum 1"'
    for (const srv of ['ns1', 'ns2']) await pdns.replace(srv, zone, name, 'TXT', [wire])

    await page.goto(zonePath(zone))
    const row = rowWith(page, '"Büro Nord" "Raum 1"')
    await expect(row).toBeVisible()
    await page.getByLabel(t('zoneDetail.filterLabel')).fill('büro')
    await expect(row).toBeVisible()
    await expect(rowWith(page, 'ns1.e2e.test.')).toHaveCount(0)

    await row.getByRole('button', { name: t('zoneDetail.edit') }).click()
    const edit = dialog(page, t('zoneDetail.editRecord'))
    await expect(field(edit, t('zoneDetail.fieldText'))).toHaveValue('"Büro Nord" "Raum 1"')
    await edit.getByRole('button', { name: exact(t('common.save')) }).click()
    await expect(page.getByText(t('zoneDetail.recordUpdated', { type: 'TXT', name: bare(name) }))).toBeVisible()
    for (const srv of ['ns1', 'ns2']) expect(await adminApi.rrsetContents(srv, zone, name, 'TXT')).toEqual([wire])

    const question = acceptNextConfirm(page)
    await rowWith(page, 'Büro').getByRole('button', { name: t('zoneDetail.deleteRecord') }).click()
    expect(await question).toContain('Büro Nord')
    await expect(page.getByText(t('zoneDetail.recordDeleted', { type: 'TXT', name: bare(name) }))).toBeVisible()
  })

  test('gespeicherte Werte am Rand der Eingaberegeln: nur die TTL aendern geht', async ({ page, adminApi }) => {
    const zone = uniqueZone('ui-ttlonly')
    zones.push(zone)
    await adminApi.createZone(zone)
    // Text, der selbst mit " beginnt, und ein DNAME-Ziel nach RFC 2317 (kein Hostname)
    const cases = [
      { type: 'TXT', name: `zitat.${zone}`, wire: '"\\"hallo\\" welt"', shown: 'hallo' },
      { type: 'DNAME', name: `netz.${zone}`, wire: '0/25.2.0.192.in-addr.arpa.', shown: '0/25.2.0.192' },
    ]
    for (const srv of ['ns1', 'ns2']) for (const c of cases) await pdns.replace(srv, zone, c.name, c.type, [c.wire])

    await page.goto(zonePath(zone))
    for (const c of cases) {
      await rowWith(page, c.shown).getByRole('button', { name: t('zoneDetail.edit') }).click()
      const edit = dialog(page, t('zoneDetail.editRecord'))
      await edit.locator('#record-ttl').fill('7200')
      await edit.getByRole('button', { name: exact(t('common.save')) }).click()
      await expect(page.getByText(t('zoneDetail.recordUpdated', { type: c.type, name: bare(c.name) }))).toBeVisible()
      for (const srv of ['ns1', 'ns2']) {
        const stored = (await adminApi.records(srv, zone)).filter((r) => r.name === c.name && r.type === c.type)
        expect(stored.map((r) => [r.content, r.ttl]), srv).toEqual([[c.wire, 7200]])
      }
    }
  })

  // Braucht das Backend ab 3.0.2: Es schreibt Umlaute als \DDD (vorher: 5.1 lehnt ab, 4.9/5.0 speichern UTF-8 roh)
  test('TXT mit Umlauten anlegen: in PowerDNS als \\DDD, lange Texte in Teilen zu hoechstens 255 Byte', async ({ page, adminApi }) => {
    const zone = uniqueZone('ui-txtnew')
    zones.push(zone)
    await adminApi.createZone(zone)
    await page.goto(zonePath(zone))

    let add = await openAdd(page, 'TXT')
    await field(add, t('zoneDetail.nameRelative')).fill('kurz')
    await field(add, t('zoneDetail.fieldText')).fill('sagt "Grüße"')
    await add.getByRole('button', { name: exact(t('common.save')) }).click()
    await expect(page.getByText(t('zoneDetail.recordCreated', { type: 'TXT', name: `kurz.${bare(zone)}` }))).toBeVisible()
    await expect(rowWith(page, '"sagt \\"Grüße\\""')).toBeVisible()
    for (const srv of ['ns1', 'ns2']) {
      await expect.poll(() => adminApi.rrsetContents(srv, zone, `kurz.${zone}`, 'TXT'))
        .toEqual(['"sagt \\"Gr\\195\\188\\195\\159e\\""'])
    }

    // 200 Umlaute = 400 Byte: zwei Teile, obwohl der Text kuerzer als 255 Zeichen ist
    add = await openAdd(page, 'TXT')
    await field(add, t('zoneDetail.nameRelative')).fill('lang')
    await field(add, t('zoneDetail.fieldText')).fill('ü'.repeat(200))
    await expect(add.getByText(t('zoneDetail.txtTooLong', { bytes: 400, count: 2 }))).toBeVisible()
    await add.getByRole('button', { name: exact(t('common.save')) }).click()
    await expect(page.getByText(t('zoneDetail.recordCreated', { type: 'TXT', name: `lang.${bare(zone)}` }))).toBeVisible()
    const umlauts = (n) => `"${'\\195\\188'.repeat(n)}"`
    await expect.poll(() => adminApi.rrsetContents('ns1', zone, `lang.${zone}`, 'TXT')).toEqual([`${umlauts(127)} ${umlauts(73)}`])

    // Im Formular wieder ein Stueck
    await rowWith(page, `lang.${bare(zone)}`).or(rowWith(page, 'üüü')).first().getByRole('button', { name: t('zoneDetail.edit') }).click()
    const edit = dialog(page, t('zoneDetail.editRecord'))
    await expect(field(edit, t('zoneDetail.fieldText'))).toHaveValue('ü'.repeat(200))
    await page.keyboard.press('Escape')

    // Globale Suche: PowerDNS vergleicht mit \\DDD, der Nutzer sucht mit Umlauten
    await page.goto('/search')
    await page.getByPlaceholder(t('search.placeholder')).fill('Grüße')
    await page.getByRole('button', { name: exact(t('search.button')) }).click()
    await expect(page.locator('tbody tr').filter({ hasText: `kurz.${bare(zone)}` })).toHaveCount(1)
  })

  test('Umlaute in Name und Ziel: Punycode-Vorschlag statt Fehler von PowerDNS', async ({ page, adminApi }) => {
    const zone = uniqueZone('ui-idn')
    zones.push(zone)
    await adminApi.createZone(zone)
    await page.goto(zonePath(zone))
    const add = await openAdd(page, 'CNAME')
    await field(add, t('zoneDetail.nameRelative')).fill('büro')
    await expect(add.getByText(t('zoneDetail.nameNonAscii', { suggestion: 'xn--bro-hoa' })).first()).toBeVisible()
    await field(add, t('zoneDetail.fieldTarget')).fill('www.müller.example')
    await expect(add.getByText(t('zoneDetail.hostNonAscii', { suggestion: 'www.xn--mller-kva.example' })).first()).toBeVisible()
  })

  test('Fehler beim Speichern: Banner oben im Dialog ist sichtbar und hat den Fokus', async ({ page, adminApi }) => {
    const zone = uniqueZone('ui-banner')
    zones.push(zone)
    await adminApi.createZone(zone)
    await pdns.replace('ns1', zone, `www.${zone}`, 'CNAME', [`ziel.${zone}`])

    // niedriges Fenster: Der Speichern-Knopf steht unten im gerollten Dialog, das Banner oben
    await page.setViewportSize({ width: 1000, height: 480 })
    await page.goto(zonePath(zone))
    const add = await openAdd(page, 'A')
    await field(add, t('zoneDetail.nameRelative')).fill('www')
    await field(add, t('zoneDetail.fieldIpv4')).fill('192.0.2.60')
    const save = add.getByRole('button', { name: exact(t('common.save')) })
    for (const attempt of [1, 2]) {
      await save.scrollIntoViewIfNeeded()
      await save.click()
      const banner = add.getByRole('alert').filter({ hasText: t('zoneDetail.createErrorTitle') })
      await expect(banner, `Versuch ${attempt}`).toBeInViewport()
      await expect(banner, `Versuch ${attempt}`).toBeFocused()
    }
  })

  test('Peer ohne den bisherigen Wert: Warnung statt stillem Ueberspringen', async ({ page, adminApi }) => {
    const zone = uniqueZone('ui-nomatch')
    zones.push(zone)
    await adminApi.createZone(zone)
    const name = `www.${zone}`
    await adminApi.addRecord('ns1', zone, { name, type: 'A', contents: ['192.0.2.70'] })
    await pdns.replace('ns2', zone, name, 'A', ['198.51.100.70'])

    await page.goto(zonePath(zone))
    await rowWith(page, '192.0.2.70').getByRole('button', { name: t('zoneDetail.edit') }).click()
    const edit = dialog(page, t('zoneDetail.editRecord'))
    await field(edit, t('zoneDetail.fieldIpv4')).fill('192.0.2.71')
    await edit.getByRole('button', { name: exact(t('common.save')) }).click()
    await expect(page.getByText(t('zoneDetail.fanoutNoMatch', { servers: 'ns2' }))).toBeVisible()
    expect(await adminApi.rrsetContents('ns2', zone, name, 'A')).toEqual(['198.51.100.70'])
  })
})
