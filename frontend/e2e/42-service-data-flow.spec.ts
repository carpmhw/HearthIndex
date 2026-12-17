import { expect, test, type Download, type Page } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { apiPost, login, pick, typeId } from './helpers'

// 服務關聯的資料流向。「流 VM」跑 流-Alloy、流-Exporter（9100 /metrics）與 流-Prometheus：
// 流-Alloy 採集 流-Exporter（監控採集，預設反向）並寫入 流-Prometheus（資料寫入，預設正向）。
// 「flow.example.com」主機上的 流-B 與 流-A 之間有一條 API 呼叫（雙向）與一條其他（無方向），供聚焦與遮蔽檢查。
const ids: Record<string, number> = {}

type Kind = { id: number; code: string | null; name: string; default_flow: string }

async function kinds(page: Page): Promise<Kind[]> {
  return (await (await page.request.get('/api/dependency-kinds')).json()) as Kind[]
}

// 測試失敗後 worker 會重跑 beforeAll；已建立的資料沿用
test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage()
  await login(page)
  const found = (await (await page.request.get('/api/services?q=流-')).json()) as { id: number; name: string }[]
  if (found.length) {
    for (const s of found) ids[s.name] = s.id
    await page.close()
    return
  }
  const vm = (await apiPost(page, '/api/devices', { name: '流 VM', type_id: await typeId(page, '虛擬機') })).id
  const nas = (await apiPost(page, '/api/devices', { name: 'flow.example.com', type_id: await typeId(page, '虛擬機') })).id
  const service = async (name: string, host: number, body: Record<string, unknown> = {}) => {
    ids[name] = (await apiPost(page, '/api/services', { name, host_device_id: host, ...body })).id
  }
  await service('流-Alloy', vm)
  await service('流-Exporter', vm, { ports: [{ purpose: 'metrics', host_port: 9100, transport: 'tcp', app_protocol: 'http' }] })
  await service('流-Prometheus', vm)
  await service('流-A', vm)
  await service('流-B', nas)
  const all = await kinds(page)
  const kind = (code: string) => all.find((k) => k.code === code)!.id
  const relate = (source: string, target: string, code: string) =>
    apiPost(page, '/api/service-dependencies', { source_service_id: ids[source], target_service_id: ids[target], kind_id: kind(code) })
  await relate('流-Alloy', '流-Prometheus', 'data_write')
  await relate('流-A', '流-B', 'api')
  await relate('流-A', '流-B', 'other')
  await page.close()
})

test.beforeEach(({ page }) => login(page))

function dialog(page: Page) {
  return page.locator('.n-modal')
}

// ── 類型管理 ──

test('內建與自訂類型的預設流向可修改，重新開啟後保留', async ({ page }) => {
  await page.goto('/dependency-kinds')
  const scrape = page.getByTestId('kind-監控採集')
  await expect(scrape.getByTestId('kind-default-flow')).toHaveText('預設反向')
  await expect(page.getByTestId('kind-資料寫入').getByTestId('kind-default-flow')).toHaveText('預設正向')

  await page.getByRole('button', { name: '編輯 監控採集' }).click()
  await pick(page, page.getByTestId('kind-flow-監控採集').locator('.n-base-selection'), '雙向')
  await page.getByRole('button', { name: '儲存', exact: true }).click()
  // 儲存完成後才離開編輯狀態，再重新整理確認保留
  await expect(scrape.getByTestId('kind-default-flow')).toHaveText('預設雙向')
  await page.reload()
  await expect(scrape.getByTestId('kind-default-flow')).toHaveText('預設雙向')
  await page.getByRole('button', { name: '編輯 監控採集' }).click()
  await pick(page, page.getByTestId('kind-flow-監控採集').locator('.n-base-selection'), '反向')
  await page.getByRole('button', { name: '儲存', exact: true }).click()
  await expect(scrape.getByTestId('kind-default-flow')).toHaveText('預設反向')

  await page.getByRole('textbox', { name: '新類型名稱' }).fill('流-推送')
  await pick(page, page.getByTestId('new-kind-flow').locator('.n-base-selection'), '正向')
  await page.getByRole('button', { name: '新增類型' }).click()
  const custom = page.getByTestId('kind-流-推送')
  await expect(custom.getByTestId('kind-default-flow')).toHaveText('預設正向')
  // 等新增欄的選單收合，避免下一次選取點到仍在淡出的舊選單
  await expect(page.locator('.n-base-select-menu:visible')).toHaveCount(0)
  await page.getByRole('button', { name: '編輯 流-推送' }).click()
  await pick(page, page.getByTestId('kind-flow-流-推送').locator('.n-base-selection'), '無方向')
  await page.getByRole('button', { name: '儲存', exact: true }).click()
  await expect(custom.getByTestId('kind-default-flow')).toHaveText('預設無方向')
  await page.reload()
  await expect(custom.getByTestId('kind-default-flow')).toHaveText('預設無方向')
})

// ── 關聯編輯與服務明細 ──

test('從被使用方登記 Alloy 採集，切換類型、覆寫與恢復繼承', async ({ page }) => {
  await page.goto(`/services/${ids['流-Exporter']}`)
  const usedBy = page.getByTestId('dependencies-used_by').getByTestId('dependency')
  if ((await usedBy.count()) === 0) {
    await page.getByRole('button', { name: '新增關聯' }).click()
    await dialog(page).locator('.n-radio-button').filter({ hasText: '…使用 流-Exporter' }).click()
    await pick(page, page.getByTestId('dependency-other').locator('.n-base-selection'), '流-Alloy（流 VM）')
    await pick(page, page.getByTestId('dependency-kind').locator('.n-base-selection'), '監控採集')
    await expect(page.getByTestId('dependency-flow')).toContainText('跟隨類型預設（反向）')
    await expect(page.getByTestId('dependency-flow-preview')).toHaveText('資料 流-Exporter → 流-Alloy')
    await pick(page, page.getByTestId('dependency-port').locator('.n-base-selection'), 'metrics 9100/TCP')
    await page.fill('input[name=dependency-path]', '/metrics')
    await dialog(page).getByRole('button', { name: '儲存關聯' }).click()
    await expect(dialog(page)).toHaveCount(0)
  }
  await expect(usedBy).toHaveCount(1)
  await expect(usedBy.getByTestId('dependency-flow')).toHaveText('資料 流-Exporter → 流-Alloy・跟隨類型')

  // 從 Alloy 端查看是同一個方向，Alloy 仍是使用方
  await page.goto(`/services/${ids['流-Alloy']}`)
  const scrapeFromAlloy = page.getByTestId('dependencies-uses').getByTestId('dependency').filter({ hasText: '監控採集' })
  await expect(scrapeFromAlloy).toContainText('流-Exporter')
  await expect(scrapeFromAlloy).toContainText('9100')
  await expect(scrapeFromAlloy.getByTestId('dependency-flow')).toHaveText('資料 流-Exporter → 流-Alloy・跟隨類型')

  // 回到被使用方編輯：改成資料寫入後跟著變正向；個別指定反向；再恢復繼承
  await page.goto(`/services/${ids['流-Exporter']}`)
  const edit = async () => {
    await usedBy.getByRole('button', { name: /^編輯關聯/ }).click()
    await expect(dialog(page)).toBeVisible()
  }
  const save = async () => {
    await dialog(page).getByRole('button', { name: '儲存關聯' }).click()
    await expect(dialog(page)).toHaveCount(0)
  }
  await edit()
  // 從被使用方開啟時方向維持「…使用本服務」，來源與目標不翻轉
  await expect(dialog(page).getByRole('radio', { name: '…使用 流-Exporter' })).toBeChecked()
  await pick(page, page.getByTestId('dependency-kind').locator('.n-base-selection'), '資料寫入')
  await expect(page.getByTestId('dependency-flow-preview')).toHaveText('資料 流-Alloy → 流-Exporter')
  await save()
  await expect(usedBy.getByTestId('dependency-flow')).toHaveText('資料 流-Alloy → 流-Exporter・跟隨類型')

  await edit()
  await pick(page, page.getByTestId('dependency-flow').locator('.n-base-selection'), '反向')
  await expect(page.getByTestId('dependency-flow-preview')).toHaveText('資料 流-Exporter → 流-Alloy')
  await save()
  await expect(usedBy.getByTestId('dependency-flow')).toHaveText('資料 流-Exporter → 流-Alloy・個別指定')

  // 已個別指定時換回監控採集仍保留覆寫，之後恢復繼承就跟隨新類型
  await edit()
  await pick(page, page.getByTestId('dependency-kind').locator('.n-base-selection'), '監控採集')
  await pick(page, page.getByTestId('dependency-flow').locator('.n-base-selection'), '跟隨類型預設（反向）')
  await save()
  await expect(usedBy.getByTestId('dependency-flow')).toHaveText('資料 流-Exporter → 流-Alloy・跟隨類型')
  await expect(usedBy).toContainText('監控採集')
})

// ── 關聯圖 ──

function node(page: Page, label: string) {
  return page.locator('.vue-flow__node', { has: page.getByTestId('graph-node').filter({ hasText: new RegExp(`^服務${label}`) }) })
}

async function x(page: Page, label: string): Promise<number> {
  return (await node(page, label).boundingBox())!.x
}

test('Alloy 範例在服務依賴與資料流向間切換，保留聚焦，存取圖不受影響', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/graphs/dependencies')
  const mode = page.getByTestId('dependency-mode')
  await expect(mode.getByRole('radio', { name: '服務依賴' })).toBeChecked()
  await expect(page.getByTestId('graph-legend')).toContainText('箭頭：使用方 → 被使用方')
  await page.getByRole('button', { name: '適應全部' }).click()
  expect(await x(page, '流-Alloy')).toBeLessThan(await x(page, '流-Exporter'))
  expect(await x(page, '流-Alloy')).toBeLessThan(await x(page, '流-Prometheus'))

  const picker = page.getByLabel('聚焦節點', { exact: true }).first()
  await picker.click()
  await page.keyboard.type('流-Alloy')
  await page.keyboard.press('Enter')
  const summary = page.getByTestId('focus-summary')
  await expect(summary).toContainText('上游 無')
  await expect(summary).toContainText('下游 流-Prometheus、流-Exporter')

  await mode.locator('.n-radio-button').filter({ hasText: '資料流向' }).click()
  await expect(page.getByTestId('graph-legend')).toContainText('箭頭：資料流向')
  await expect(page.getByTestId('graph-legend')).toContainText('無方向')
  // 聚焦保留，摘要改以流入流出描述
  await expect(summary).toContainText('流入自 流-Exporter')
  await expect(summary).toContainText('流出至 流-Prometheus')
  await page.getByRole('button', { name: '適應全部' }).click()
  expect(await x(page, '流-Exporter')).toBeLessThan(await x(page, '流-Alloy'))
  expect(await x(page, '流-Alloy')).toBeLessThan(await x(page, '流-Prometheus'))

  // 雙向兩端有箭頭、無方向沒有箭頭
  const edges = (await (await page.request.get('/api/graphs/dependencies')).json()) as { edges: { id: string; source: string; flow: string }[] }
  const pair = edges.edges.filter((e) => e.source === `service:${ids['流-A']}`)
  expect(pair.map((e) => e.flow).sort()).toEqual(['both', 'none'])
  for (const e of pair) {
    const path = page.locator(`.vue-flow__edge[data-id="${e.id}"] path.vue-flow__edge-path`)
    if (e.flow === 'both') {
      await expect(path).toHaveAttribute('marker-start', /url/)
      await expect(path).toHaveAttribute('marker-end', /url/)
    } else {
      await expect(path).not.toHaveAttribute('marker-start', /url/)
      await expect(path).not.toHaveAttribute('marker-end', /url/)
    }
  }

  // 鍵盤導覽仍可前往服務詳情
  await page.getByTestId('graph').getByRole('link', { name: /流-Prometheus/ }).focus()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(`/services/${ids['流-Prometheus']}`)
  await page.goBack()

  // 切回服務依賴還原方向
  await page.goto('/graphs/dependencies')
  await mode.locator('.n-radio-button').filter({ hasText: '資料流向' }).click()
  await mode.locator('.n-radio-button').filter({ hasText: '服務依賴' }).click()
  await page.getByRole('button', { name: '適應全部' }).click()
  expect(await x(page, '流-Alloy')).toBeLessThan(await x(page, '流-Exporter'))

  // 存取圖沒有模式切換
  await page.goto('/graphs/exposure')
  await expect(page.getByTestId('dependency-mode')).toHaveCount(0)
})

test('手機清單使用同一模式並以文字區分雙向與無方向', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 760 })
  await page.goto('/graphs/dependencies')
  await page.getByTestId('dependency-mode').locator('.n-radio-button').filter({ hasText: '資料流向' }).click()
  await page.locator('.display-toggle .n-radio-button').filter({ hasText: '清單' }).click()
  const list = page.getByTestId('graph-list')
  const row = (label: string) => list.locator('li', { has: page.getByRole('link', { name: label, exact: true }) })
  // Exporter 是根，Alloy 在其下一層（流入），Prometheus 再下一層
  const exporterDepth = Number(await row('流-Exporter').first().getAttribute('data-depth'))
  await expect(row('流-Alloy').first()).toHaveAttribute('data-depth', String(exporterDepth + 1))
  await expect(row('流-Alloy').first().getByTestId('row-flow')).toHaveText('流入')
  await expect(row('流-Prometheus').first()).toHaveAttribute('data-depth', String(exporterDepth + 2))
  const bTags = await row('流-B').getByTestId('row-flow').allTextContents()
  expect(bTags.sort()).toEqual(['無方向', '雙向'])
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0)
})

// ── 匯出 ──

async function exportSvg(page: Page, extra?: () => Promise<void>): Promise<{ file: Download; svg: string }> {
  await page.getByRole('button', { name: '匯出圖片' }).click()
  await expect(dialog(page)).toBeVisible()
  await dialog(page).locator('.n-radio-button').filter({ hasText: /^SVG（向量）$/ }).click()
  await extra?.()
  const pending = page.waitForEvent('download')
  await dialog(page).getByRole('button', { name: '下載' }).click()
  const file = await pending
  await expect(dialog(page)).toHaveCount(0)
  return { file, svg: await readFile((await file.path())!, 'utf8') }
}

// 匯出圖中節點名稱文字的 x 座標（與畫面相同排版）
function svgX(svg: string, label: string): number {
  return Number(new RegExp(`<text x="([\\d.-]+)"[^>]*font-weight="600"[^>]*>${label}</text>`).exec(svg)![1])
}

test('兩種模式下載的方向與畫面相同，標題與圖例辨識模式', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/graphs/dependencies')
  const mode = page.getByTestId('dependency-mode')
  await mode.locator('.n-radio-button').filter({ hasText: '資料流向' }).click()
  const flow = await exportSvg(page)
  expect(flow.file.suggestedFilename()).toMatch(/^HearthIndex-服務依賴・資料流向-\d{4}-\d{2}-\d{2}\.svg$/)
  expect(flow.svg).toContain('HearthIndex 服務依賴・資料流向')
  expect(flow.svg).toContain('箭頭：資料流向')
  expect(flow.svg).toContain('marker-start=')
  expect(svgX(flow.svg, '流-Exporter')).toBeLessThan(svgX(flow.svg, '流-Alloy'))
  expect(svgX(flow.svg, '流-Alloy')).toBeLessThan(svgX(flow.svg, '流-Prometheus'))
  // PNG 由同一份 SVG 產生
  await page.getByRole('button', { name: '匯出圖片' }).click()
  const pending = page.waitForEvent('download')
  await dialog(page).getByRole('button', { name: '下載' }).click()
  expect((await pending).suggestedFilename()).toMatch(/^HearthIndex-服務依賴・資料流向-.*\.png$/)
  // 目前視野也可匯出
  const viewport = await exportSvg(page, () => dialog(page).locator('.n-radio-button').filter({ hasText: /^目前視野$/ }).click())
  expect(viewport.svg).toContain('箭頭：資料流向')

  await mode.locator('.n-radio-button').filter({ hasText: '服務依賴' }).click()
  const dependency = await exportSvg(page)
  expect(dependency.file.suggestedFilename()).toMatch(/^HearthIndex-服務依賴-\d{4}/)
  expect(dependency.svg).toContain('箭頭：使用方 → 被使用方')
  expect(svgX(dependency.svg, '流-Alloy')).toBeLessThan(svgX(dependency.svg, '流-Exporter'))
  expect(svgX(dependency.svg, '流-Alloy')).toBeLessThan(svgX(dependency.svg, '流-Prometheus'))
  // 關閉圖例時不輸出箭頭說明
  const noLegend = await exportSvg(page, () => dialog(page).getByRole('switch', { name: '圖例' }).click())
  expect(noLegend.svg).not.toContain('箭頭：使用方')
})

test('聚焦匯出保留雙向與無方向，遮蔽不外洩', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/graphs/dependencies')
  await page.getByTestId('dependency-mode').locator('.n-radio-button').filter({ hasText: '資料流向' }).click()
  const picker = page.getByLabel('聚焦節點', { exact: true }).first()
  await picker.click()
  await page.keyboard.type('流-A')
  await page.locator('.n-base-select-option:visible', { hasText: /^流-A（服務）$/ }).click()
  await expect(page.getByTestId('focus-summary')).toContainText('雙向 流-B')
  await expect(page.getByTestId('focus-summary')).toContainText('無方向 流-B')
  const { svg } = await exportSvg(page, async () => {
    await dialog(page).locator('.n-radio-button').filter({ hasText: '聚焦節點與直接關聯' }).click()
    await dialog(page).getByRole('switch', { name: '遮蔽 IP、網域與 MAC' }).click()
  })
  expect(svg).not.toContain('flow.example.com')
  expect(svg).toContain('flow.***.***')
  const paths = svg.match(/<path d="M[^"]*"[^>]*\/>/g)!.filter((p) => p.includes('stroke-width'))
  expect(paths).toHaveLength(2)
  expect(paths.filter((p) => p.includes('marker-start=') && p.includes('marker-end='))).toHaveLength(1)
  expect(paths.filter((p) => !p.includes('marker-'))).toHaveLength(1)
})

for (const [width, theme] of [
  [360, 'light'],
  [360, 'dark'],
  [1280, 'light'],
  [1280, 'dark'],
] as const) {
  test(`${width}px（${theme}）資料流向畫面與表單不水平溢出`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.evaluate((t) => localStorage.setItem('hearthindex.appearance', t), theme)
    const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    await page.goto('/graphs/dependencies')
    await page.getByTestId('dependency-mode').locator('.n-radio-button').filter({ hasText: '資料流向' }).click()
    await expect(page.getByTestId('graph-node').first()).toBeVisible()
    expect(await overflow()).toBe(0)
    // 等切換按鈕的轉場結束再截圖
    await page.waitForTimeout(400)
    await page.screenshot({ path: `test-results/data-flow-graph-${width}-${theme}.png`, fullPage: true })
    await page.goto(`/services/${ids['流-Exporter']}`)
    await page.getByTestId('dependencies-used_by').scrollIntoViewIfNeeded()
    expect(await overflow()).toBe(0)
    await page.screenshot({ path: `test-results/data-flow-service-${width}-${theme}.png` })
    await page.getByTestId('dependencies-used_by').getByRole('button', { name: /^編輯關聯/ }).click()
    await expect(page.getByTestId('dependency-flow-preview')).toBeVisible()
    expect(await dialog(page).evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0)
    await page.waitForTimeout(400)
    await page.screenshot({ path: `test-results/data-flow-dialog-${width}-${theme}.png` })
    await page.keyboard.press('Escape')
    await page.goto('/dependency-kinds')
    await page.getByRole('button', { name: '編輯 監控採集' }).click()
    expect(await overflow()).toBe(0)
    await page.screenshot({ path: `test-results/data-flow-kinds-${width}-${theme}.png`, fullPage: true })
  })
}
