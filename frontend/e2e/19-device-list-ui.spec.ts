import { expect, test, type Locator, type Page } from '@playwright/test'
import { apiPost, login, pick, typeId } from './helpers'

// 設備清單工具列、手機篩選收合、提示可讀性與名稱／型號呈現。
// 依賴 01 建立的管理員與前面測試建立的 IoT 類型；本檔設備都放在 PLACE，名稱以「UI-」開頭避免和前面衝突。
const PLACE = 'UI 驗收區'
const LONG_MODEL = 'UltraLongModelName-X9000-Pro-Max-Edition-2026-Revision-B'
const ids: Record<string, number> = {}

const SELECT_LABELS = ['類別', '類型', '狀態', '位置'] as const
const SEARCH_PLACEHOLDER = '搜尋設備、IP、MAC…'

test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage()
  await login(page)
  const iot = await typeId(page, 'IoT')
  // 測試失敗後 Playwright 會換新 worker 重跑 beforeAll，已建立的設備直接沿用，避免重複
  const existing = (await (await page.request.get('/api/devices?q=UI-&include_inactive=true')).json()) as { id: number; name: string }[]
  const make = async (name: string, body: Record<string, unknown>) => {
    ids[name] = existing.find((d) => d.name === name)?.id ?? (await apiPost(page, '/api/devices', { name, type_id: iot, ...body })).id
  }
  await make('UI-感測器-01', { location: PLACE, model: LONG_MODEL })
  await make('UI-感測器-02', { location: PLACE, model: 'S-02', serial_number: 'UI-SERIAL-7781', notes: '放在 UI-NOTE-4417 旁邊', status: 'idle' })
  await make('UI-感測器-03', { location: PLACE })
  // 沒有位置、沒有網卡的設備，用來檢查缺值的「—」
  await make('UI-無位置', { model: 'UI-MODEL-5521' })
  await page.close()
})

test.beforeEach(({ page }) => login(page))

function toolbar(page: Page) {
  return page.locator('.filters')
}

// 篩選選單的可聚焦節點（依可存取名稱）
function filterControl(page: Page, label: string): Locator {
  return toolbar(page).getByLabel(label, { exact: true })
}

// 以元素最終前景色與往上合成的背景色計算 WCAG 對比
async function contrastOf(locator: Locator): Promise<number> {
  return locator.evaluate((el) => {
    const parse = (c: string) => (c.match(/[\d.]+/g) ?? []).map(Number)
    const lum = ([r, g, b]: number[]) => {
      const f = (v: number) => (v / 255 <= 0.04045 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4)
      return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)
    }
    const blend = (fg: number[], bg: number[]) => {
      const a = fg[3] ?? 1
      return [0, 1, 2].map((i) => fg[i] * a + bg[i] * (1 - a))
    }
    const layers: number[][] = []
    let opacity = 1
    for (let n: Element | null = el; n; n = n.parentElement) {
      opacity *= Number(getComputedStyle(n).opacity)
      const c = parse(getComputedStyle(n).backgroundColor)
      if (c.length === 3 || c[3] > 0) {
        layers.push(c)
        if (c.length === 3 || c[3] === 1) break
      }
    }
    let bg = [255, 255, 255]
    if (layers.length && (layers.at(-1)!.length === 3 || layers.at(-1)![3] === 1)) bg = layers.pop()!.slice(0, 3)
    while (layers.length) bg = blend(layers.pop()!, bg)
    const fg = parse(getComputedStyle(el).color)
    const color = blend([fg[0], fg[1], fg[2], (fg[3] ?? 1) * opacity], bg)
    const [a, b] = [lum(color), lum(bg)].sort((x, y) => y - x)
    return (a + 0.05) / (b + 0.05)
  })
}

// 五個提示：搜尋框與四個選單的空值提示，需完整顯示且對比達 4.5:1
async function expectReadablePlaceholders(page: Page) {
  const search = toolbar(page).locator('.n-input__placeholder')
  await expect(search).toHaveText(SEARCH_PLACEHOLDER)
  const placeholders = [search, ...SELECT_LABELS.map((l) => toolbar(page).locator('.n-base-selection-placeholder', { hasText: l }))]
  for (const p of placeholders) {
    await expect(p).toBeVisible()
    expect(await contrastOf(p), await p.innerText()).toBeGreaterThanOrEqual(4.5)
    const clipped = await p.evaluate((el) => [el, ...el.querySelectorAll('*')].some((n) => n.scrollWidth > n.clientWidth + 1))
    expect(clipped, `${await p.innerText()} 被截斷`).toBe(false)
  }
}

function centerY(box: { y: number; height: number }) {
  return box.y + box.height / 2
}

// 第一列搜尋與清除同列；第二列四個選單與開關同列，且在第一列下方
async function expectDesktopRows(page: Page) {
  const search = await toolbar(page).locator('.n-input').first().boundingBox()
  const clear = await page.getByRole('button', { name: '清除篩選' }).boundingBox()
  expect(Math.abs(centerY(search!) - centerY(clear!))).toBeLessThan(4)
  const second = [
    ...(await Promise.all(SELECT_LABELS.map((l) => toolbar(page).locator('.n-select', { hasText: l }).boundingBox()))),
    await toolbar(page).locator('.toggle').boundingBox(),
  ]
  for (const box of second) {
    expect(box!.y).toBeGreaterThan(search!.y + search!.height)
    expect(Math.abs(centerY(box!) - centerY(second[0]!))).toBeLessThan(4)
  }
}

async function pageOverflow(page: Page) {
  return page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
}

test.describe('桌面工具列', () => {
  test('1440px 展開與收合側欄時，搜尋與清除同列、其他條件在第二列', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto('/devices')
    await expectDesktopRows(page)
    await page.getByRole('button', { name: '收合側欄' }).click()
    await expectDesktopRows(page)
    await page.getByRole('button', { name: '展開側欄' }).click()
  })

  test('768px 選取多個狀態後，搜尋與清除仍同列、條件可操作且無整頁溢出', async ({ page }) => {
    await page.setViewportSize({ width: 768, height: 900 })
    await page.goto('/devices')
    await pick(page, toolbar(page).locator('.n-base-selection').filter({ hasText: '狀態' }), '使用中')
    // 多選選單選完第一項後仍開著；不要再點觸發區，窄版時可能點到標籤的刪除鈕
    await page.locator('.n-base-select-option', { hasText: /^閒置$/ }).click()
    await page.keyboard.press('Escape')
    const search = await toolbar(page).locator('.n-input').first().boundingBox()
    const clear = await page.getByRole('button', { name: '清除篩選' }).boundingBox()
    expect(Math.abs(centerY(search!) - centerY(clear!))).toBeLessThan(4)
    for (const label of SELECT_LABELS) await expect(filterControl(page, label)).toBeVisible()
    expect(await pageOverflow(page)).toBe(0)
    await page.getByRole('button', { name: '清除篩選' }).click()
  })
})

test.describe('提示可讀性', () => {
  for (const theme of ['light', 'dark'] as const) {
    for (const width of [1440, 360]) {
      test(`${theme === 'dark' ? '深色' : '淺色'} ${width}px 五個提示完整且對比達 4.5:1`, async ({ page }) => {
        await page.evaluate((t) => localStorage.setItem('hearthindex.appearance', t), theme)
        await page.setViewportSize({ width, height: 900 })
        await page.goto('/devices')
        if (width < 768) await page.getByRole('button', { name: /^篩選/ }).click()
        await expectReadablePlaceholders(page)
        for (const label of [...SELECT_LABELS, '搜尋設備']) await expect(toolbar(page).getByLabel(label, { exact: true })).toHaveCount(1)
      })
    }
  }

  test('提示縮短後仍可依型號、序號、備註搜尋', async ({ page }) => {
    await page.goto('/devices')
    const search = page.getByRole('textbox', { name: '搜尋設備' })
    for (const keyword of ['UI-MODEL-5521', 'UI-SERIAL-7781', 'UI-NOTE-4417']) {
      await search.fill(keyword)
      await expect(page.getByTestId('device-table').locator('tbody tr')).toHaveCount(1)
    }
    await search.fill('')
  })
})

test.describe('手機篩選收合', () => {
  test.beforeEach(({ page }) => page.setViewportSize({ width: 360, height: 800 }))

  test('初次進入收合，隱藏條件不在焦點順序；可用鍵盤展開、操作再收合', async ({ page }) => {
    await page.goto('/devices')
    const toggle = page.getByRole('button', { name: /^篩選/ })
    await expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await expect(toggle).toContainText('0')
    for (const label of SELECT_LABELS) await expect(filterControl(page, label)).toBeHidden()

    // 收合時：搜尋 → 篩選 → 清除，再往下就是結果，不會進入隱藏條件
    await page.getByRole('textbox', { name: '搜尋設備' }).focus()
    await page.keyboard.press('Tab')
    await expect(toggle).toBeFocused()
    await page.keyboard.press('Tab')
    await expect(page.getByRole('button', { name: '清除篩選' })).toBeFocused()
    await page.keyboard.press('Tab')
    expect(await page.evaluate(() => !!document.activeElement?.closest('#device-filter-panel'))).toBe(false)

    // 鍵盤展開後依序聚焦四個選單與開關
    await toggle.focus()
    await page.keyboard.press('Enter')
    await expect(toggle).toHaveAttribute('aria-expanded', 'true')
    const panelId = await toggle.getAttribute('aria-controls')
    expect(panelId).toBe('device-filter-panel')
    for (const label of SELECT_LABELS) {
      await page.keyboard.press('Tab')
      await expect(filterControl(page, label)).toBeFocused()
    }
    await page.keyboard.press('Tab')
    await expect(page.getByRole('switch', { name: '顯示已淘汰／已轉出' })).toBeFocused()

    // 選一個位置後收合，按鈕仍有可見焦點
    await filterControl(page, '位置').focus()
    await page.keyboard.press('Enter')
    await page.keyboard.type(PLACE)
    await page.keyboard.press('Enter')
    await expect(toggle).toContainText('1')
    await toggle.focus()
    await page.keyboard.press('Enter')
    await expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await expect(toggle).toBeFocused()
    expect(await toggle.evaluate((el) => getComputedStyle(el).outlineStyle)).not.toBe('none')
    await page.getByRole('button', { name: '清除篩選' }).click()
  })

  test('有效條件組數：位置加兩個狀態算兩組，關鍵字不計，開關僅生效時計入；返回清單後保持', async ({ page }) => {
    await page.goto('/devices')
    const toggle = page.getByRole('button', { name: /^篩選/ })
    await toggle.click()
    // 開關在未指定狀態時生效，算一組
    await page.getByRole('switch', { name: '顯示已淘汰／已轉出' }).click()
    await expect(toggle).toContainText('1')
    await page.getByRole('textbox', { name: '搜尋設備' }).fill('UI-感測器')
    await pick(page, toolbar(page).locator('.n-base-selection').filter({ hasText: '位置' }), PLACE)
    await pick(page, toolbar(page).locator('.n-base-selection').filter({ hasText: '狀態' }), '使用中')
    // 多選選單選完第一項後仍開著；不要再點觸發區，窄版時可能點到標籤的刪除鈕
    await page.locator('.n-base-select-option', { hasText: /^閒置$/ }).click()
    await page.keyboard.press('Escape')
    // 指定狀態後開關停用，不再計入：位置＋狀態＝2
    await expect(page.getByRole('switch', { name: '顯示已淘汰／已轉出' })).toBeDisabled()
    await expect(toggle).toContainText('2')
    const cards = page.getByTestId('device-cards').locator('li')
    await expect(cards).toHaveCount(3)
    const order = await cards.locator('.card-name').allInnerTexts()

    await toggle.click()
    await expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await cards.first().getByRole('link').first().click()
    const nav = page.getByTestId('sequence-nav')
    await expect(nav.getByTestId('sequence-position')).toHaveText('第 1／3 台')
    await nav.getByRole('link', { name: '回到清單' }).click()
    await expect(page.getByRole('textbox', { name: '搜尋設備' })).toHaveValue('UI-感測器')
    await expect(toggle).toContainText('2')
    await expect(cards.locator('.card-name')).toHaveText(order)
  })

  test('收合時空結果可直接清除，條件恢復預設', async ({ page }) => {
    await page.goto('/devices')
    const toggle = page.getByRole('button', { name: /^篩選/ })
    await toggle.click()
    await pick(page, toolbar(page).locator('.n-base-selection').filter({ hasText: '位置' }), PLACE)
    await page.getByRole('textbox', { name: '搜尋設備' }).fill('UI-沒有這台設備')
    await toggle.click()
    await expect(page.getByText('沒有符合條件的設備')).toBeVisible()
    await page.getByRole('button', { name: '清除篩選' }).click()
    await expect(page.getByRole('textbox', { name: '搜尋設備' })).toHaveValue('')
    await expect(toggle).toContainText('0')
    await expect(page.getByTestId('device-cards').locator('li').first()).toBeVisible()
  })

  test('首頁搜尋覆蓋已保存條件，次要條件數為 0', async ({ page }) => {
    await page.goto('/devices')
    const toggle = page.getByRole('button', { name: /^篩選/ })
    await toggle.click()
    await pick(page, toolbar(page).locator('.n-base-selection').filter({ hasText: '位置' }), PLACE)
    await expect(toggle).toContainText('1')
    await page.goto('/')
    await page.locator('#home-search').fill('NAS')
    await page.getByRole('button', { name: '搜尋', exact: true }).click()
    await expect(page.getByRole('textbox', { name: '搜尋設備' })).toHaveValue('NAS')
    await expect(toggle).toContainText('0')
    await page.getByRole('button', { name: '清除篩選' }).click()
  })

  test('展開、收合與 767／768px 來回切換不改變查詢與結果順序', async ({ page }) => {
    await page.goto('/devices')
    const toggle = page.getByRole('button', { name: /^篩選/ })
    await toggle.click()
    await pick(page, toolbar(page).locator('.n-base-selection').filter({ hasText: '位置' }), PLACE)
    const cards = page.getByTestId('device-cards').locator('li .card-name')
    await expect(cards).toHaveCount(3)
    const order = await cards.allInnerTexts()
    await toggle.click()
    await expect(cards).toHaveText(order)

    await page.setViewportSize({ width: 768, height: 800 })
    const rows = page.getByTestId('device-table').locator('tbody tr td:first-child a')
    await expect(rows).toHaveText(order)
    await page.setViewportSize({ width: 767, height: 800 })
    await expect(cards).toHaveText(order)
    await expect(page.getByRole('button', { name: /^篩選/ })).toContainText('1')
    await page.getByRole('button', { name: '清除篩選' }).click()
  })
})

test('輸入關鍵字後立刻點進詳情，不會被尚未觸發的查詢拉回清單', async ({ page }) => {
  // 延後詳情頁程式的下載，讓導覽等待期間一定跨過 250ms 的防抖計時
  await page.route('**/assets/DeviceDetailPage-*.js', async (route) => {
    await new Promise((r) => setTimeout(r, 600))
    await route.continue()
  })
  await page.goto('/devices')
  const link = page.getByRole('link', { name: 'UI-感測器-01', exact: true })
  await expect(link).toBeVisible()
  await page.getByRole('textbox', { name: '搜尋設備' }).fill('UI-感測器')
  await link.click()
  await expect(page).toHaveURL(`/devices/${ids['UI-感測器-01']}`)
  // 超過 250ms 防抖時間後仍停在詳情頁
  await page.waitForTimeout(600)
  await expect(page).toHaveURL(`/devices/${ids['UI-感測器-01']}`)
})

test.describe('名稱、型號與缺值', () => {
  test('桌面：有型號才顯示次行，名稱連結可進入詳情；空位置、IP、MAC 顯示「—」與未知狀態', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto('/devices')
    await page.getByRole('textbox', { name: '搜尋設備' }).fill('UI-')
    const table = page.getByTestId('device-table')
    const row = (name: string) => table.locator('tbody tr', { has: page.getByRole('link', { name, exact: true }) })

    await expect(row('UI-感測器-01').locator('.model')).toHaveText(LONG_MODEL)
    await expect(row('UI-感測器-03').locator('.model')).toHaveCount(0)
    // 型號在連結之外，連結名稱只有設備名稱
    await expect(row('UI-感測器-01').getByRole('link')).toHaveText('UI-感測器-01')
    expect(await pageOverflow(page)).toBe(0)

    const cells = row('UI-無位置').locator('td')
    await expect(cells.nth(3)).toHaveText('—')
    await expect(cells.nth(5)).toHaveText('—')
    await expect(cells.nth(6)).toHaveText('—')
    await expect(cells.nth(4)).toHaveText('未知')
    await expect(cells.nth(4).locator('.dot')).toBeVisible()
    expect(await cells.nth(4).locator('.dot').evaluate((el) => el.getBoundingClientRect().width)).toBeGreaterThanOrEqual(10)

    await row('UI-感測器-02').getByRole('link', { name: 'UI-感測器-02' }).click()
    await expect(page).toHaveURL(`/devices/${ids['UI-感測器-02']}`)
    await page.goto('/devices')
    await page.getByRole('textbox', { name: '搜尋設備' }).fill('')
  })

  test('手機：卡片顯示型號、省略缺值，多筆地址完整可讀', async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 800 })
    await page.goto('/devices')
    await page.getByRole('textbox', { name: '搜尋設備' }).fill('UI-')
    const card = (name: string) => page.getByTestId('device-cards').locator('li', { has: page.getByRole('link', { name, exact: true }) })
    await expect(card('UI-感測器-01').locator('.model')).toHaveText(LONG_MODEL)
    await expect(card('UI-感測器-03').locator('.model')).toHaveCount(0)
    await expect(card('UI-無位置')).not.toContainText('—')
    expect(await pageOverflow(page)).toBe(0)

    // 前面測試建立的設備：兩個 IP（NAS-2）與私人 MAC（測試手機）
    await page.getByRole('textbox', { name: '搜尋設備' }).fill('')
    const nas2 = card('NAS-2')
    await expect(nas2.locator('.tape')).toHaveCount(3)
    await expect(card('測試手機').locator('.tape--private')).toBeVisible()
    expect(await pageOverflow(page)).toBe(0)
  })
})
