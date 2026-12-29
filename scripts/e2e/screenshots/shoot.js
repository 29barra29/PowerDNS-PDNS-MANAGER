// Produktbilder aufnehmen (nach seed.js, Start ueber run.sh). Jedes Bild ist ein Eintrag in SHOTS: Seite oeffnen, warten
// bis alles geladen ist, Zustand herstellen. Texte fuer Selektoren kommen aus den Sprachdateien des Frontends.
// Aufnahme: Fenster 1440x900 mit Faktor 1,5, WebP. Vor jedem Bild wird geprueft: nichts laedt mehr, keine Fehlermeldung.
const fs = require('node:fs')
const path = require('node:path')
const { chromium, expect } = require('@playwright/test')
const { PanelApi } = require('../ui/fixtures/api')
const { ADMIN_PASSWORD, BASE_URL, OUT } = require('../ui/fixtures/env')
const { routeExternal } = require('../ui/fixtures/external')
const { tl, exact } = require('../ui/fixtures/i18n')
const { zonePath, rowWith } = require('../ui/fixtures/ui')
const { TEXT, BULK_TEXT } = require('./data')

const LANG = process.env.SHOTS_LANG || 'de'
const ONLY = (process.env.SHOTS_ONLY || '').split(',').map((s) => s.trim()).filter(Boolean)
const LOCALE = LANG === 'de' ? 'de-DE' : 'en-US' // wie das Panel Datum und Uhrzeit schreibt
const L = TEXT[LANG]
const MAIN = 'example.com.'
// Alle Bilder haben 2160x1350 Pixel. Abweichende Fensterbreite, wo 1440x900 Inhalte knapp anschneidet
// (servers: die Tab-Leiste ist breiter als das Fenster und soll zwischen zwei Tabs enden). Immer ein Vielfaches von 8.
const WIDTH = { propagation: 1536, history: 1536, servers: { de: 1464, en: 1408 } }
const widthOf = (name) => WIDTH[name]?.[LANG] || Number(WIDTH[name]) || 1440
const PIXELS = { width: 2160, height: 1350 }
const MAX_BYTES = 250 * 1024

const t = (key, vars) => tl(LANG, key, vars)

/** Nichts laedt mehr: kein Spinner, keine offenen Anfragen, Schriften da. */
async function settled(page) {
  await page.waitForLoadState('networkidle')
  await expect(page.locator('.animate-spin')).toHaveCount(0)
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0)
  await page.evaluate(() => document.fonts.ready)
}

/** Seitenbereich so weit scrollen, dass das Element oben steht (Abstand wie der Seitenrand). */
async function scrollToTop(locator, gap = 24) {
  await locator.evaluate((el, g) => {
    const main = el.closest('main')
    main.scrollTop += el.getBoundingClientRect().top - main.getBoundingClientRect().top - g
  }, gap)
}

const cardOf = (locator) => locator.locator('xpath=ancestor::*[contains(@class,"glass-card")][1]')

const SHOTS = {
  async dashboard(page) {
    await page.goto('/')
    await expect(page.getByRole('heading', { name: 'ns3' })).toBeVisible()
  },

  async zones(page) {
    await page.goto('/zones')
    await expect(page.getByRole('row').filter({ hasText: 'example.org' })).toBeVisible()
  },

  // ab CNAME: darunter stehen MX, TXT (SPF, DKIM, DMARC, Umlaute) und SRV, darueber nur SOA/NS/A/AAAA
  async records(page) {
    await page.goto(zonePath(MAIN))
    const row = rowWith(page, 'autodiscover')
    await expect(row).toBeVisible()
    await settled(page)
    await scrollToTop(cardOf(row))
  },

  async 'record-edit'(page) {
    await page.goto(zonePath(MAIN))
    const row = rowWith(page, '10 mail.example.com')
    await expect(row).toBeVisible()
    await settled(page)
    await row.getByRole('button', { name: t('zoneDetail.edit') }).click()
    await page.getByRole('dialog').locator('input[value="mail.example.com."]').focus()
  },

  async history(page) {
    await page.goto(`${zonePath(MAIN)}?tab=history`)
    const entry = page.locator('li').filter({ has: page.getByText('api', { exact: true }) }).first()
    await expect(entry).toBeVisible()
    await entry.getByRole('button', { name: t('history.showDetails') }).click()
  },

  async dnssec(page) {
    await page.goto(zonePath(MAIN))
    const card = page.getByRole('region', { name: t('dnssec.cardTitle') })
    await expect(card.getByText(exact(t('dnssec.stateSigned')))).toBeVisible()
    await card.getByRole('button', { name: t('dnssec.keysTitle', { count: 1 }) }).click()
  },

  async bulk(page) {
    await page.goto(zonePath(MAIN))
    await page.getByRole('button', { name: t('bulk.openTextEditor') }).click()
    const editor = page.getByRole('dialog')
    await editor.locator('textarea').fill(BULK_TEXT)
    await editor.getByRole('button', { name: exact(t('bulk.preview')) }).click()
    await expect(editor).toHaveAccessibleName(t('bulk.previewTitle'))
  },

  async propagation(page) {
    await page.goto(`${zonePath(MAIN)}?tab=propagation`)
    await expect(page.getByRole('button', { name: exact(t('propagation.rerunCheck')) })).toBeVisible({ timeout: 45_000 })
    const summary = page.getByText(t('propagation.summaryInSync', { total: 9 }))
    await expect(summary).toBeVisible()
    await settled(page)
    await scrollToTop(cardOf(summary), 16)
  },

  async servers(page) {
    await page.goto('/settings?tab=servers')
    await expect(page.getByRole('heading', { name: L.servers.ns3[0] })).toBeVisible()
  },
}

/** PNG des Browsers im Browser selbst als WebP kodieren: hoechste Qualitaet, die unter MAX_BYTES bleibt. */
async function toWebp(encoder, png) {
  for (const quality of [0.92, 0.88, 0.84, 0.8, 0.74, 0.68]) {
    const url = await encoder.evaluate(async ([src, q]) => {
      const img = new Image()
      img.src = src
      await img.decode()
      const canvas = document.createElement('canvas')
      canvas.width = img.naturalWidth
      canvas.height = img.naturalHeight
      canvas.getContext('2d').drawImage(img, 0, 0)
      return canvas.toDataURL('image/webp', q)
    }, [`data:image/png;base64,${png.toString('base64')}`, quality])
    const webp = Buffer.from(url.split(',')[1], 'base64')
    if (webp.length <= MAX_BYTES) return { webp, quality }
  }
  throw new Error('Bild bleibt auch bei Qualitaet 0.68 zu gross')
}

async function main() {
  const names = Object.keys(SHOTS).filter((n) => !ONLY.length || ONLY.includes(n))
  const unknown = ONLY.filter((n) => !SHOTS[n])
  if (unknown.length) throw new Error(`Unbekannte Bilder: ${unknown.join(', ')} (moeglich: ${Object.keys(SHOTS).join(', ')})`)
  fs.mkdirSync(OUT, { recursive: true })

  const api = await PanelApi.login(L.users.admin.username, ADMIN_PASSWORD)
  const storageState = await api.storageState()
  await api.dispose()

  const browser = await chromium.launch({
    channel: 'chromium',
    // Sprache des Browsers selbst (Datumsfelder), nicht nur die der Seite
    args: [`--unsafely-treat-insecure-origin-as-secure=${BASE_URL}`, `--lang=${LOCALE}`],
    env: { ...process.env, LANGUAGE: LOCALE.replace('-', '_') },
  })
  const encoder = await (await browser.newContext()).newPage()
  try {
    for (const name of names) {
      const scale = PIXELS.width / widthOf(name)
      const context = await browser.newContext({
        baseURL: BASE_URL, storageState, deviceScaleFactor: scale, colorScheme: 'dark', reducedMotion: 'reduce',
        viewport: { width: PIXELS.width / scale, height: PIXELS.height / scale }, locale: LOCALE, timezoneId: 'Europe/Berlin',
      })
      await routeExternal(context)
      const page = await context.newPage()
      const problems = []
      page.on('console', (m) => { if (m.type() === 'error') problems.push(m.text()) })
      page.on('pageerror', (e) => problems.push(String(e)))
      await SHOTS[name](page)
      await settled(page)
      await expect(page.locator('html')).toHaveAttribute('lang', LANG)
      await expect(page.locator('[role="alert"]:visible')).toHaveCount(0)
      if (problems.length) throw new Error(`${name}: Fehler in der Browser-Konsole: ${problems.join(' | ')}`)
      await page.mouse.move(0, 0)
      const png = await page.screenshot({ animations: 'disabled', scale: 'device' })
      const { webp, quality } = await toWebp(encoder, png)
      const file = path.join(OUT, `${name}.${LANG}.webp`)
      fs.writeFileSync(file, webp)
      fs.writeFileSync(file.replace(/\.webp$/, '.png'), png) // Rohbild, bleibt im Arbeitsordner
      console.log(`[shoot] ${path.basename(file)}: ${Math.round(webp.length / 1024)} KB (Qualitaet ${quality})`)
      await context.close()
    }
  } finally {
    await browser.close()
  }
}

main().catch((err) => {
  console.error(err)
  process.exit(1)
})
