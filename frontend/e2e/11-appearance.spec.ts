import { expect, test, type Page } from '@playwright/test'
import { login } from './helpers'

const DARK_PAPER = 'rgb(31, 34, 55)'
const LIGHT_PAPER = 'rgb(255, 255, 255)'
const DARK_NAV = '#151829'
const DARK_NAV_RGB = 'rgb(21, 24, 41)'
const LIGHT_NAV = '#f6f8fa'
const LIGHT_NAV_RGB = 'rgb(246, 248, 250)'

// 在頁面任何腳本執行前寫入偏好，模擬「之前已選過」的使用者。
async function presetAppearance(page: Page, value: string) {
  await page.addInitScript((v) => window.localStorage.setItem('hearthindex.appearance', v), value)
}

// 記錄文件剛建立、樣式尚未繪製時的 data-theme 與瀏覽器列顏色，用來確認繪製前就已套用外觀。
async function recordEarlyTheme(page: Page) {
  await page.addInitScript(() => {
    document.addEventListener('readystatechange', () => {
      if (document.readyState === 'interactive' && !('earlyTheme' in window)) {
        const w = window as unknown as { earlyTheme?: string; earlyThemeColor?: string | null }
        w.earlyTheme = document.documentElement.dataset.theme
        w.earlyThemeColor = document.querySelector('meta[name="theme-color"]')?.getAttribute('content')
      }
    })
  })
}

// 讀出側欄實際底色，與瀏覽器列顏色比對。
async function sidebarBackground(page: Page): Promise<string> {
  return page.getByTestId('sidebar').evaluate((el) => getComputedStyle(el).backgroundColor)
}

test('已保存深色時，第一個畫面就是深色（含登入頁）', async ({ page }) => {
  await presetAppearance(page, 'dark')
  await recordEarlyTheme(page)
  await page.goto('/login')
  expect(await page.evaluate(() => (window as unknown as { earlyTheme?: string }).earlyTheme)).toBe('dark')
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await login(page)
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  expect(await page.evaluate(() => getComputedStyle(document.documentElement).backgroundColor)).toBe(DARK_PAPER)
})

test('跟隨系統時依系統深淺色顯示', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'dark' })
  await login(page)
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await page.emulateMedia({ colorScheme: 'light' })
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  expect(await page.evaluate(() => getComputedStyle(document.documentElement).backgroundColor)).toBe(LIGHT_PAPER)
})

test('深色時瀏覽器列顏色等於側欄底色，載入與切換一致', async ({ page }) => {
  const themeColor = page.locator('meta[name="theme-color"]')
  await presetAppearance(page, 'dark')
  await page.goto('/login')
  await expect(themeColor).toHaveAttribute('content', DARK_NAV)
  await login(page)
  expect(await sidebarBackground(page)).toBe(DARK_NAV_RGB)

  const switcher = page.getByRole('group', { name: '外觀' })
  await switcher.getByRole('button', { name: '淺色' }).click()
  await expect(themeColor).toHaveAttribute('content', LIGHT_NAV)
  await switcher.getByRole('button', { name: '深色' }).click()
  await expect(themeColor).toHaveAttribute('content', DARK_NAV)
})

test('系統深色但已保存淺色時，首繪前瀏覽器列就等於淺色側欄', async ({ page }) => {
  const themeColor = page.locator('meta[name="theme-color"]')
  await page.emulateMedia({ colorScheme: 'dark' })
  await presetAppearance(page, 'light')
  await recordEarlyTheme(page)
  await page.goto('/login')
  const early = await page.evaluate(() => (window as unknown as { earlyThemeColor?: string }).earlyThemeColor)
  expect(early).toBe(LIGHT_NAV)
  await login(page)
  expect(await sidebarBackground(page)).toBe(LIGHT_NAV_RGB)
  await expect(themeColor).toHaveAttribute('content', LIGHT_NAV)
  expect(await page.evaluate(() => getComputedStyle(document.documentElement).backgroundColor)).toBe(LIGHT_PAPER)
})

test('手動或跟隨系統回到淺色時，瀏覽器列立即與淺色側欄一致，重新載入仍相同', async ({ page }) => {
  const themeColor = page.locator('meta[name="theme-color"]')
  // 不用 presetAppearance：初始化腳本在每次重新載入都會覆寫偏好，無法驗證保存結果
  await login(page)
  const switcher = page.getByRole('group', { name: '外觀' })
  await switcher.getByRole('button', { name: '深色' }).click()
  await expect(themeColor).toHaveAttribute('content', DARK_NAV)

  // 手動從深色切至淺色
  await switcher.getByRole('button', { name: '淺色' }).click()
  await expect(themeColor).toHaveAttribute('content', LIGHT_NAV)
  await expect.poll(() => sidebarBackground(page)).toBe(LIGHT_NAV_RGB)
  await page.reload()
  await expect(themeColor).toHaveAttribute('content', LIGHT_NAV)
  expect(await sidebarBackground(page)).toBe(LIGHT_NAV_RGB)

  // 跟隨系統，系統由深色切至淺色
  await page.emulateMedia({ colorScheme: 'dark' })
  await switcher.getByRole('button', { name: '跟隨系統' }).click()
  await expect(themeColor).toHaveAttribute('content', DARK_NAV)
  await page.emulateMedia({ colorScheme: 'light' })
  await expect(themeColor).toHaveAttribute('content', LIGHT_NAV)
  await expect.poll(() => sidebarBackground(page)).toBe(LIGHT_NAV_RGB)
  await page.reload()
  await expect(themeColor).toHaveAttribute('content', LIGHT_NAV)
  expect(await sidebarBackground(page)).toBe(LIGHT_NAV_RGB)
})

// 在頁面內以 WCAG 公式計算元素文字色對其實際底色（往上找第一個不透明背景）的對比。
async function contrastOf(page: Page, selector: string): Promise<number> {
  return page.locator(selector).first().evaluate((el) => {
    const parse = (c: string) => (c.match(/[\d.]+/g) ?? []).map(Number)
    const lum = ([r, g, b]: number[]) => {
      const f = (v: number) => (v / 255 <= 0.04045 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4)
      return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)
    }
    let node: Element | null = el
    let bg = [0, 0, 0, 0]
    while (node) {
      bg = parse(getComputedStyle(node).backgroundColor)
      if (bg.length === 3 || bg[3] === 1) break
      node = node.parentElement
    }
    const [a, b] = [lum(parse(getComputedStyle(el).color)), lum(bg)].sort((x, y) => y - x)
    return (a + 0.05) / (b + 0.05)
  })
}

for (const theme of ['light', 'dark'] as const) {
  test(`${theme === 'dark' ? '深色' : '淺色'}下內文、輔助文字、連結與主要按鈕各狀態對比達 4.5:1`, async ({ page }) => {
    await presetAppearance(page, theme)
    await login(page)
    // 首頁有面板內文與輔助文字
    expect(await contrastOf(page, 'main .panel p.muted')).toBeGreaterThanOrEqual(4.5)
    await page.goto('/devices')
    const link = 'main table a[href^="/devices/"]'
    await expect(page.locator(link).first()).toBeVisible()
    expect(await contrastOf(page, link)).toBeGreaterThanOrEqual(4.5)
    expect(await contrastOf(page, 'main table td')).toBeGreaterThanOrEqual(4.5)
    expect(await contrastOf(page, 'main table th')).toBeGreaterThanOrEqual(4.5)

    const button = page.getByRole('button', { name: '新增設備' })
    const label = 'main button.n-button--primary-type'
    expect(await contrastOf(page, label)).toBeGreaterThanOrEqual(4.5)
    await button.hover()
    await expect.poll(() => contrastOf(page, label)).toBeGreaterThanOrEqual(4.5)
    await page.mouse.down()
    await expect.poll(() => contrastOf(page, label)).toBeGreaterThanOrEqual(4.5)
    await page.mouse.up()
  })
}
