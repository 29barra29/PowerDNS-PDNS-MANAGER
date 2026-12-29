// Darstellung (3.0.2): Reiterleiste der Einstellungen (alle Reiter erreichbar: Umbruch auf breiten Fenstern, sonst
// scrollbar mit Pfeilknoepfen; Tastatur), dunkle Bedienelemente des Browsers, sichtbarer Tastaturfokus und keine
// abgeschnittenen Platzhalter in den laengsten Formularen – in allen Sprachen des Panels.
const { test, expect } = require('../fixtures/test')
const { PanelApi, uniqueZone } = require('../fixtures/api')
const { t, tl, exact } = require('../fixtures/i18n')
const { dialog, zonePath } = require('../fixtures/ui')

/** Tabs, die nicht vollstaendig in der Leiste zu sehen sind */
const hiddenTabs = (list) => list.evaluate((el) => {
  const box = el.getBoundingClientRect()
  return [...el.querySelectorAll('[role="tab"]')].filter((tab) => {
    const r = tab.getBoundingClientRect()
    return r.left < box.left - 1 || r.right > box.right + 1
  }).map((tab) => tab.textContent)
})

const insideList = (tab) => tab.evaluate((el) => {
  const r = el.getBoundingClientRect()
  const box = el.parentElement.getBoundingClientRect()
  return r.left >= box.left - 1 && r.right <= box.right + 1
})

test.describe('Reiterleiste der Einstellungen', () => {
  test('1440 px: alle Reiter sichtbar, ohne Pfeilknoepfe; Tastatur bewegt nur den Fokus', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto('/settings')
    const list = page.getByRole('tablist', { name: t('settings.title') })
    await expect(list.getByRole('tab')).toHaveCount(13)
    expect(await hiddenTabs(list)).toEqual([])
    await expect(page.locator('[data-tab-scroll]')).toHaveCount(0)

    const profile = list.getByRole('tab', { name: t('settings.profile'), exact: true })
    const about = list.getByRole('tab', { name: t('settings.about'), exact: true })
    await expect(profile).toHaveAttribute('aria-selected', 'true')
    await profile.focus()
    await page.keyboard.press('End')
    await expect(about).toBeFocused()
    await expect(profile, 'Pfeiltasten oeffnen den Reiter noch nicht').toHaveAttribute('aria-selected', 'true')
    await page.keyboard.press('Enter')
    await expect(about).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByRole('tabpanel', { name: t('settings.about') })).toBeVisible()
    await page.keyboard.press('ArrowRight')
    await expect(profile).toBeFocused()
  })

  test('390 px: Pfeilknoepfe, aktiver Reiter im Bild, die Seite selbst scrollt nicht seitlich', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto('/settings?tab=monitoring')
    const list = page.getByRole('tablist', { name: t('settings.title') })
    const active = list.getByRole('tab', { selected: true })
    await expect(active).toHaveText(t('settings.monitoring.tab'))
    await expect.poll(() => insideList(active)).toBe(true)
    const left = page.locator('[data-tab-scroll="left"]')
    const right = page.locator('[data-tab-scroll="right"]')
    await expect(left).toBeEnabled()
    await expect(right).toBeEnabled()

    const about = list.getByRole('tab', { name: t('settings.about'), exact: true })
    await expect.poll(async () => { if (await right.isEnabled()) await right.click(); return insideList(about) }).toBe(true)
    await expect(right).toBeDisabled()
    await about.click()
    await expect(page.getByRole('heading', { name: t('settingsMore.aboutTitle') }).first()).toBeVisible()

    // Tastatur: Pos1 scrollt den ersten Reiter ins Bild
    await about.focus()
    await page.keyboard.press('Home')
    const profile = list.getByRole('tab', { name: t('settings.profile'), exact: true })
    await expect(profile).toBeFocused()
    await expect.poll(() => insideList(profile)).toBe(true)
    await expect(left).toBeDisabled()
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
  })
})

test('Dunkle Bedienelemente und sichtbarer Tastaturfokus', async ({ page }) => {
  await page.goto('/zones')
  await expect(page.getByRole('button', { name: t('zones.newZone') })).toBeVisible()
  expect(await page.evaluate(() => getComputedStyle(document.documentElement).colorScheme)).toBe('dark')
  await page.getByRole('button', { name: t('zones.newZone') }).click()
  const dlg = dialog(page, t('zones.createZone'))
  const box = dlg.locator('label').filter({ hasText: t('zones.enableDnssec') }).locator('input[type="checkbox"]')
  // bis zum Haekchen tabben: :focus-visible gilt nur fuer die Tastatur
  await expect.poll(async () => {
    await page.keyboard.press('Tab')
    return box.evaluate((el) => el === document.activeElement)
  }, { intervals: [50] }).toBe(true)
  const outline = await box.evaluate((el) => { const c = getComputedStyle(el); return [c.outlineStyle, c.outlineWidth] })
  expect(outline).toEqual(['solid', '2px'])
})

/** Leere Felder, deren Platzhalter breiter ist als das Feld */
const clippedPlaceholders = (scope) => scope.evaluate((root) => {
  const ctx = document.createElement('canvas').getContext('2d')
  return [...root.querySelectorAll('input[placeholder]')].filter((el) => !el.value && el.offsetParent).filter((el) => {
    const c = getComputedStyle(el)
    ctx.font = `${c.fontWeight} ${c.fontSize} ${c.fontFamily}`
    return ctx.measureText(el.placeholder).width > el.clientWidth - parseFloat(c.paddingLeft) - parseFloat(c.paddingRight) + 1
  }).map((el) => el.placeholder)
})

// Seiten und Dialoge, deren Platzhalter bis 3.0.1 in einer Sprache abgeschnitten waren
const FORMS = {
  Verlauf: async (page, _t, zone) => {
    await page.goto(`${zonePath(zone)}?tab=history`)
    await expect(page.locator('#zh-q')).toBeVisible()
    return page.locator('main')
  },
  Protokoll: async (page, _t) => {
    await page.goto('/audit')
    await expect(page.locator('main input[type="search"]').first()).toBeVisible()
    return page.locator('main')
  },
  'Server bearbeiten': async (page, tr) => {
    await page.goto('/settings?tab=servers')
    await page.getByRole('main').getByRole('button', { name: exact(tr('common.edit')) }).first().click()
    const dlg = page.getByRole('dialog')
    await expect(dlg.locator('input[type="password"]')).toBeVisible()
    return dlg
  },
}

test('Platzhalter passen in allen Sprachen in ihre Felder', async ({ adminApi, openAs }) => {
  test.slow()
  const zone = uniqueZone('ui-layout')
  await adminApi.createZone(zone)
  const user = await adminApi.createUser({ role: 'admin' })
  const api = await PanelApi.login(user.username, user.password)
  try {
    const clipped = []
    for (const lang of ['de', 'en', 'sr', 'hr', 'bs', 'hu']) {
      await api.put('auth/me', { preferred_language: lang })
      const page = await openAs(api)
      for (const [name, open] of Object.entries(FORMS)) {
        await page.setViewportSize({ width: 1440, height: 900 })
        const scope = await open(page, (key) => tl(lang, key), zone)
        await expect(page.locator('html')).toHaveAttribute('lang', lang)
        await page.evaluate(() => document.fonts.ready)
        for (const width of [1440, 1280, 390]) {
          await page.setViewportSize({ width, height: 900 })
          for (const text of await clippedPlaceholders(scope)) clipped.push(`${lang} ${name} ${width}: ${text}`)
        }
      }
      await page.context().close()
    }
    expect(clipped).toEqual([])
  } finally {
    await api.dispose()
    await adminApi.deleteUser(user.id)
    await adminApi.deleteZone(zone)
  }
})
