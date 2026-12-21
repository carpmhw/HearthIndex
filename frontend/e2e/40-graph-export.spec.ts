import { expect, test, type Download, type Page } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { login } from './helpers'

// 關聯圖匯出圖片。沿用前面測試建立的資料：主機架構、存取路徑（含 192.168.50.151 與 trace.example.com 等網址）、
// 服務依賴（39 號）、供電、網段配置與實體接線。圖片在瀏覽器內產生，這裡讀下載檔驗證內容。

const KINDS = [
  ['hosts', '主機架構'],
  ['exposure', '存取路徑'],
  ['dependencies', '服務依賴'],
  ['power', '供電'],
  ['zones', '網段配置'],
  ['wiring', '實體接線'],
] as const

test.beforeEach(({ page }) => login(page))

function dialog(page: Page) {
  return page.locator('.n-modal')
}

// Naive 的按鈕式單選把原生 radio 藏起來，點標籤選擇
async function choose(page: Page, label: string) {
  await dialog(page).locator('.n-radio-button').filter({ hasText: new RegExp(`^${label}$`) }).click()
}

async function exportAs(page: Page, options: { format?: 'PNG' | 'SVG（向量）'; extra?: () => Promise<void> } = {}): Promise<Download> {
  await page.getByRole('button', { name: '匯出圖片' }).click()
  await expect(dialog(page)).toBeVisible()
  if (options.format) await choose(page, options.format)
  await options.extra?.()
  const pending = page.waitForEvent('download')
  await dialog(page).getByRole('button', { name: '下載' }).click()
  const download = await pending
  await expect(dialog(page)).toHaveCount(0)
  return download
}

async function text(download: Download): Promise<string> {
  return readFile((await download.path())!, 'utf8')
}

// PNG 的 IHDR 寬高
async function pngDimensions(download: Download): Promise<{ width: number; height: number }> {
  const bytes = await readFile((await download.path())!)
  expect(bytes.subarray(1, 4).toString()).toBe('PNG')
  return { width: bytes.readUInt32BE(16), height: bytes.readUInt32BE(20) }
}

// 在瀏覽器解碼 PNG，回報左上角像素的透明度與非透明像素數
async function pngPixels(page: Page, download: Download): Promise<{ cornerAlpha: number; opaque: number }> {
  const base64 = (await readFile((await download.path())!)).toString('base64')
  return page.evaluate(async (data) => {
    const blob = await (await fetch(`data:image/png;base64,${data}`)).blob()
    const bitmap = await createImageBitmap(blob)
    const canvas = new OffscreenCanvas(bitmap.width, bitmap.height)
    const ctx = canvas.getContext('2d')!
    ctx.drawImage(bitmap, 0, 0)
    const pixels = ctx.getImageData(0, 0, bitmap.width, bitmap.height).data
    let opaque = 0
    for (let i = 3; i < pixels.length; i += 4) if (pixels[i] > 0) opaque++
    return { cornerAlpha: pixels[3], opaque }
  }, base64)
}

const transform = (page: Page) => page.locator('.vue-flow__transformationpane').evaluate((el) => getComputedStyle(el).transform)

test('預設選項、聚焦停用與取消', async ({ page }) => {
  await page.goto('/graphs/hosts')
  await page.getByRole('button', { name: '匯出圖片' }).click()
  const radio = (name: string) => dialog(page).getByRole('radio', { name, exact: true })
  await expect(radio('PNG')).toBeChecked()
  await expect(radio('完整圖')).toBeChecked()
  await expect(radio('2 倍')).toBeChecked()
  await expect(radio('跟隨主題')).toBeChecked()
  await expect(radio('目前視野')).toBeEnabled()
  await expect(radio('聚焦節點與直接關聯')).toBeDisabled()
  for (const name of ['標題', '匯出日期', '圖例']) await expect(dialog(page).getByRole('switch', { name })).toBeChecked()
  await expect(dialog(page).getByRole('switch', { name: '遮蔽 IP、網域與 MAC' })).not.toBeChecked()
  // SVG 沒有倍率
  await choose(page, 'SVG（向量）')
  await expect(radio('2 倍')).toHaveCount(0)
  let downloaded = false
  page.on('download', () => (downloaded = true))
  await dialog(page).getByRole('button', { name: '取消' }).click()
  await expect(dialog(page)).toHaveCount(0)
  expect(downloaded).toBe(false)
})

for (const [kind, name] of KINDS) {
  test(`${name}：下載 PNG 與獨立 SVG，檔名含圖名與日期`, async ({ page }) => {
    await page.goto(`/graphs/${kind}`)
    await expect(page.getByRole('button', { name: '匯出圖片' })).toBeEnabled()
    const svgFile = await exportAs(page, { format: 'SVG（向量）' })
    expect(svgFile.suggestedFilename()).toMatch(new RegExp(`^HearthIndex-${name}-\\d{4}-\\d{2}-\\d{2}\\.svg$`))
    const svg = await text(svgFile)
    expect(svg.startsWith('<svg xmlns="http://www.w3.org/2000/svg"')).toBe(true)
    expect(svg).toContain(`HearthIndex ${name}`)
    expect(svg).toContain('匯出日期')
    // 獨立檔：不引用外部資源、不嵌點陣圖，也不帶原始連結
    expect(svg).not.toMatch(/href=|<image|https?:\/\/(?!www\.w3\.org)[^"<]*"/)
    const pngFile = await exportAs(page)
    expect(pngFile.suggestedFilename()).toMatch(new RegExp(`^HearthIndex-${name}-\\d{4}-\\d{2}-\\d{2}\\.png$`))
    const width = Number(/^<svg[^>]* width="(\d+)"/.exec(svg)![1])
    expect((await pngDimensions(pngFile)).width).toBe(width * 2)
    expect((await pngPixels(page, pngFile)).opaque).toBeGreaterThan(0)
  })
}

test('PNG 1／2／3 倍尺寸、透明背景與非空內容；下載後視野不變', async ({ page }) => {
  await page.goto('/graphs/hosts')
  await expect(page.getByTestId('graph-node').first()).toBeVisible()
  await page.getByRole('button', { name: '重設縮放' }).click()
  const before = await transform(page)
  const svg = await text(await exportAs(page, { format: 'SVG（向量）' }))
  const width = Number(/^<svg[^>]* width="(\d+)"/.exec(svg)![1])
  const height = Number(/^<svg[^>]* height="(\d+)"/.exec(svg)![1])
  for (const scale of [1, 2, 3]) {
    const file = await exportAs(page, { extra: () => choose(page, `${scale} 倍`) })
    expect(await pngDimensions(file)).toEqual({ width: width * scale, height: height * scale })
  }
  const transparent = await exportAs(page, { extra: () => choose(page, '透明') })
  const pixels = await pngPixels(page, transparent)
  expect(pixels.cornerAlpha).toBe(0)
  expect(pixels.opaque).toBeGreaterThan(0)
  const solid = await exportAs(page, { extra: () => choose(page, '深色') })
  expect((await pngPixels(page, solid)).cornerAlpha).toBe(255)
  expect(await transform(page)).toBe(before)
})

test('遮蔽 IP 與網域：圖檔與 SVG 原始內容都找不到完整值', async ({ page }) => {
  await page.goto('/graphs/exposure')
  // 節點內的長網址與畫面一樣截斷，因此以「最後一段是數字的完整 IP」判斷是否露出
  const fullIp = /192\.168\.50\.\d/
  const plain = await text(await exportAs(page, { format: 'SVG（向量）' }))
  expect(plain).toMatch(fullIp)
  expect(plain).toContain('trace.example.com')
  const masked = await text(
    await exportAs(page, { format: 'SVG（向量）', extra: () => dialog(page).getByRole('switch', { name: '遮蔽 IP、網域與 MAC' }).click() }),
  )
  expect(masked).not.toMatch(fullIp)
  expect(masked).not.toContain('trace.example.com')
  expect(masked).not.toContain('example.com')
  expect(masked).toContain('192.168.50.x')
  expect(masked).toContain('trace.***.***')
  // 畫面不受影響
  await expect(page.getByTestId('graph').getByText('http://192.168.50.151/')).toHaveCount(1)
})

test('目前視野與聚焦範圍', async ({ page }) => {
  // 窄畫布的可讀視野只看得到部分節點（至少一個完整可見）
  await page.setViewportSize({ width: 360, height: 760 })
  await page.goto('/graphs/dependencies')
  const nodeCount = (svg: string) => (svg.match(/height="\d+" rx="6"/g) ?? []).length
  const full = nodeCount(await text(await exportAs(page, { format: 'SVG（向量）' })))
  await page.getByRole('button', { name: '重設縮放' }).click()
  const view = nodeCount(await text(await exportAs(page, { format: 'SVG（向量）', extra: () => choose(page, '目前視野') })))
  expect(view).toBeGreaterThan(0)
  expect(view).toBeLessThan(full)

  const picker = page.getByLabel('聚焦節點', { exact: true }).first()
  await picker.click()
  await page.keyboard.type('圖-Prometheus')
  await page.keyboard.press('Enter')
  const focused = await text(await exportAs(page, { format: 'SVG（向量）', extra: () => choose(page, '聚焦節點與直接關聯') }))
  // Prometheus、Grafana 與兩個 cAdvisor
  expect(nodeCount(focused)).toBe(4)
  expect(focused).toContain('圖-Prometheus')
  expect(focused).not.toContain('圖-資料庫')
})

test('網段配置：完整配置與可見區域，沒有聚焦選項', async ({ page }) => {
  await page.goto('/graphs/zones')
  await page.getByRole('button', { name: '匯出圖片' }).click()
  await expect(dialog(page).getByRole('radio', { name: '完整配置' })).toBeChecked()
  await expect(dialog(page).getByRole('radio', { name: '目前可見區域' })).toBeEnabled()
  await expect(dialog(page).getByRole('radio', { name: '聚焦節點與直接關聯' })).toHaveCount(0)
  await dialog(page).getByRole('button', { name: '取消' }).click()
  const svg = await text(await exportAs(page, { format: 'SVG（向量）', extra: () => choose(page, '目前可見區域') }))
  const first = page.getByTestId('zone-bars').first().locator('li').first()
  const label = (await first.locator('.bar-label').innerText()).trim()
  expect(svg).toContain(label)
  expect(svg).toMatch(/\d+ \/ \d+/)
})

test('圖片太大時提示改用 SVG，不下載 PNG', async ({ page }) => {
  const nodes = Array.from({ length: 80 }, (_, i) => ({ id: `device:${i}`, kind: 'device', label: `長鏈-${i}`, sublabel: null, link: `/devices/${i}`, group: null, icon: null }))
  const edges = nodes.slice(1).map((n, i) => ({ id: `e${i}`, source: nodes[i].id, target: n.id, label: null, kind: 'flow' }))
  await page.route('**/api/graphs/power*', (r) => r.fulfill({ json: { kind: 'power', nodes, edges, unwired: [] } }))
  await page.goto('/graphs/power')
  await page.getByRole('button', { name: '匯出圖片' }).click()
  let downloaded = false
  page.on('download', () => (downloaded = true))
  await dialog(page).getByRole('button', { name: '下載' }).click()
  await expect(page.getByTestId('export-error')).toContainText('圖片太大')
  await expect(page.getByTestId('export-error')).toContainText('SVG')
  expect(downloaded).toBe(false)
  await choose(page, 'SVG（向量）')
  const pending = page.waitForEvent('download')
  await dialog(page).getByRole('button', { name: '下載' }).click()
  expect((await pending).suggestedFilename()).toMatch(/\.svg$/)
})

test.describe('手機清單', () => {
  test.use({ viewport: { width: 360, height: 760 } })

  test('沒有畫布時停用目前視野與聚焦，仍可匯出完整圖', async ({ page }) => {
    await page.goto('/graphs/hosts')
    await page.getByText('清單', { exact: true }).click()
    await page.getByRole('button', { name: '匯出圖片' }).click()
    await expect(dialog(page).getByRole('radio', { name: '目前視野' })).toBeDisabled()
    await expect(dialog(page).getByRole('radio', { name: '聚焦節點與直接關聯' })).toBeDisabled()
    expect(await dialog(page).evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0)
    const pending = page.waitForEvent('download')
    await dialog(page).getByRole('button', { name: '下載' }).click()
    expect((await pending).suggestedFilename()).toMatch(/^HearthIndex-主機架構-.*\.png$/)
  })
})

for (const [width, theme] of [
  [360, 'light'],
  [360, 'dark'],
  [1280, 'light'],
  [1280, 'dark'],
] as const) {
  test(`${width}px（${theme}）匯出按鈕與對話框不水平溢出`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.evaluate((t) => localStorage.setItem('hearthindex.appearance', t), theme)
    await page.goto('/graphs/exposure')
    await page.getByRole('button', { name: '匯出圖片' }).click()
    await expect(dialog(page)).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0)
    expect(await dialog(page).evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0)
    await page.waitForTimeout(400)
    await page.screenshot({ path: `test-results/graph-export-dialog-${width}-${theme}.png` })
  })
}
