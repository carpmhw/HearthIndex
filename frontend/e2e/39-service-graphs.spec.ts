import { expect, test, type Page } from '@playwright/test'
import { apiPost, login, typeId } from './helpers'

// 服務依賴圖與存取圖的跨服務追蹤。「圖 Mint」跑 圖-Grafana、圖-Prometheus、圖-cAdvisor，「圖 PVE」跑另一個 圖-cAdvisor；
// Grafana 查詢 Prometheus，Prometheus 採集兩個 cAdvisor（8100 /metrics）。
// 內網 http://192.168.50.151/ 直接到 圖-前端，圖-前端 代理轉發到 圖-後端，圖-後端 依賴 圖-資料庫。
const ids: Record<string, number> = {}

// 測試失敗後 worker 會重跑 beforeAll；已建立的資料沿用
test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage()
  await login(page)
  const found = (await (await page.request.get('/api/services?q=圖-')).json()) as { id: number; name: string; host: { name: string } }[]
  if (found.length) {
    for (const s of found) ids[`${s.name}@${s.host.name}`] = s.id
    await page.close()
    return
  }
  const mint = (await apiPost(page, '/api/devices', { name: '圖 Mint', type_id: await typeId(page, '迷你主機') })).id
  const pve = (await apiPost(page, '/api/devices', { name: '圖 PVE', type_id: await typeId(page, 'Proxmox 主機') })).id
  const metrics = [{ purpose: 'metrics', host_port: 8100, container_port: 8080, transport: 'tcp', app_protocol: 'http' }]
  const service = async (name: string, host: number, body: Record<string, unknown> = {}) => {
    const created = await apiPost<{ id: number; ports: { id: number }[] }>(page, '/api/services', { name, host_device_id: host, ...body })
    ids[`${name}@${host === mint ? '圖 Mint' : '圖 PVE'}`] = created.id
    return created
  }
  const grafana = await service('圖-Grafana', mint)
  const prometheus = await service('圖-Prometheus', mint)
  const cadvisors = [await service('圖-cAdvisor', mint, { ports: metrics }), await service('圖-cAdvisor', pve, { ports: metrics })]
  const front = await service('圖-前端', mint)
  const back = await service('圖-後端', mint)
  const db = await service('圖-資料庫', mint)
  const kinds = (await (await page.request.get('/api/dependency-kinds')).json()) as { id: number; code: string | null }[]
  const kind = (code: string) => kinds.find((k) => k.code === code)!.id
  const relate = (source: { id: number }, target: { id: number }, code: string, extra: Record<string, unknown> = {}) =>
    apiPost(page, '/api/service-dependencies', { source_service_id: source.id, target_service_id: target.id, kind_id: kind(code), ...extra })
  await relate(grafana, prometheus, 'data_query')
  for (const c of cadvisors) await relate(prometheus, c, 'metrics_scrape', { target_port_id: c.ports[0].id, path: '/metrics' })
  await relate(front, back, 'proxy')
  await relate(back, db, 'database')
  await apiPost(page, '/api/access-endpoints', { url: 'http://192.168.50.151/', routes: [{ scope: 'internal', method: 'direct', service_id: front.id }] })
  await page.close()
})

test.beforeEach(({ page }) => login(page))

function node(page: Page, label: string) {
  return page.locator('.vue-flow__node', { has: page.getByTestId('graph-node').filter({ hasText: label }) })
}

test('服務依賴圖：方向、主機、埠與路徑，聚焦與圖例', async ({ page }) => {
  await page.goto('/graphs')
  await page.getByText('服務依賴', { exact: true }).click()
  await expect(page).toHaveURL('/graphs/dependencies')
  await expect(page.getByTestId('graph-legend')).toContainText('監控採集')
  await expect(page.getByTestId('graph-legend')).toContainText('出站閘道')
  await expect(page.getByTestId('graph-legend')).toContainText('入站發布')
  await expect(node(page, '圖-cAdvisor')).toHaveCount(2)
  await expect(node(page, '圖-cAdvisor').filter({ hasText: '圖 PVE' })).toHaveCount(1)
  // 全套執行時其他測試也有採集關聯，只核對本檔 Prometheus 發出的連線
  const api = (await (await page.request.get('/api/graphs/dependencies')).json()) as { edges: { id: string; source: string; kind: string }[] }
  const scrapes = api.edges.filter((e) => e.source === `service:${ids['圖-Prometheus@圖 Mint']}`)
  expect(scrapes.map((e) => e.kind)).toEqual(['scrape', 'scrape'])
  for (const e of scrapes) {
    const edge = page.locator(`.vue-flow__edge[data-id="${e.id}"]`)
    await expect(edge).toHaveClass(/edge-scrape/)
    await expect(edge).toContainText('監控採集・metrics 8100→8080/TCP・/metrics')
  }

  // 聚焦 Prometheus：上游 Grafana、下游兩個 cAdvisor
  const picker = page.getByLabel('聚焦節點', { exact: true }).first()
  await picker.click()
  await page.keyboard.type('圖-Prometheus')
  await page.keyboard.press('Enter')
  const summary = page.getByTestId('focus-summary')
  await expect(summary).toContainText('上游 圖-Grafana')
  await expect(summary).toContainText('下游 圖-cAdvisor、圖-cAdvisor')

  // 鍵盤 Enter 前往服務詳情
  const link = page.getByTestId('graph').getByRole('link', { name: /圖-Grafana/ })
  await link.focus()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(`/services/${ids['圖-Grafana@圖 Mint']}`)
})

test('存取圖沿代理轉發延伸，開啟服務依賴才顯示資料庫', async ({ page }) => {
  await page.goto('/graphs/exposure')
  await expect(node(page, '圖-前端')).toHaveCount(1)
  await expect(node(page, '圖-後端')).toHaveCount(1)
  await expect(page.locator('.vue-flow__edge.edge-proxy')).toHaveCount(1)
  await expect(node(page, '圖-資料庫')).toHaveCount(0)
  await page.getByRole('switch', { name: '顯示服務依賴' }).click()
  await expect(node(page, '圖-資料庫')).toHaveCount(1)
  await expect(page.locator('.vue-flow__edge.edge-dependency')).not.toHaveCount(0)
  // 節點可能在可讀視野外，以鍵盤聚焦連結（會先捲入視野）再按 Enter
  await page.getByTestId('graph').getByRole('link', { name: /圖-資料庫/ }).focus()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(`/services/${ids['圖-資料庫@圖 Mint']}`)
  // 資料庫沒有自己的入口，存取摘要不受圖延伸影響
  await expect(page.getByTestId('access-summary')).toContainText('未設定存取網址')
})

// 名稱實際字級（原字級 × 畫布縮放）與畫布內完整可見的節點數，與 26 號的可讀視野檢查相同
async function readableState(page: Page): Promise<{ size: number; visible: number }> {
  const graph = (await page.getByTestId('graph').boundingBox())!
  const zoom = await page.locator('.vue-flow__transformationpane').evaluate((el) => new DOMMatrixReadOnly(getComputedStyle(el).transform).a)
  const nodes = page.getByTestId('graph-node')
  const fontSize = await nodes.first().locator('.label').evaluate((el) => parseFloat(getComputedStyle(el).fontSize))
  let visible = 0
  for (const n of await nodes.all()) {
    const box = await n.boundingBox()
    if (box && box.x >= graph.x - 1 && box.x + box.width <= graph.x + graph.width + 1 && box.y >= graph.y - 1 && box.y + box.height <= graph.y + graph.height + 1) visible++
  }
  return { size: fontSize * zoom, visible }
}

test('服務依賴圖的可讀視野：各寬度初次顯示與重設後名稱可讀且至少一個節點完整可見', async ({ page }) => {
  const readable = () => expect.poll(async () => {
    const s = await readableState(page)
    return s.size >= 12 && s.visible > 0
  }).toBe(true)
  for (const width of [360, 768, 1280]) {
    await page.setViewportSize({ width, height: 800 })
    await page.goto('/graphs/dependencies')
    await expect(page.getByTestId('graph-node').first()).toBeVisible()
    await readable()
    await page.getByRole('button', { name: '適應全部' }).click()
    await page.getByRole('button', { name: '重設縮放' }).click()
    await readable()
  }
})

test.describe('行動版清單', () => {
  test.beforeEach(({ page }) => page.setViewportSize({ width: 360, height: 760 }))

  test('依賴圖的清單與圖一致：兩條採集各自一列並帶標籤', async ({ page }) => {
    await page.goto('/graphs/dependencies')
    await page.getByText('清單', { exact: true }).click()
    const list = page.getByTestId('graph-list')
    const rows = list.locator('li')
    const prometheus = rows.filter({ hasText: '圖-Prometheus' }).first()
    await expect(prometheus).toContainText('資料查詢')
    await expect(rows.filter({ hasText: '圖-cAdvisor' }).filter({ hasText: '監控採集' })).toHaveCount(2)
    const api = (await (await page.request.get('/api/graphs/dependencies')).json()) as { nodes: { link: string }[] }
    const hrefs = await list.locator('a[data-node]').evaluateAll((els) => els.map((e) => e.getAttribute('href')!))
    expect([...new Set(hrefs)].sort()).toEqual([...new Set(api.nodes.map((n) => n.link))].sort())
  })
})

for (const [width, theme] of [
  [360, 'light'],
  [360, 'dark'],
  [1280, 'light'],
  [1280, 'dark'],
] as const) {
  test(`${width}px（${theme}）服務依賴圖與存取圖不水平溢出`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.evaluate((t) => localStorage.setItem('hearthindex.appearance', t), theme)
    const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    await page.goto('/graphs/dependencies')
    await expect(page.getByTestId('graph-node').first()).toBeVisible()
    await page.getByRole('button', { name: '適應全部' }).click()
    expect(await overflow()).toBe(0)
    await page.screenshot({ path: `test-results/graphs-dependencies-${width}-${theme}.png` })
    await page.goto('/graphs/exposure')
    await page.getByRole('switch', { name: '顯示服務依賴' }).click()
    await expect(node(page, '圖-資料庫')).toHaveCount(1)
    await page.getByRole('button', { name: '適應全部' }).click()
    expect(await overflow()).toBe(0)
    await page.screenshot({ path: `test-results/graphs-exposure-${width}-${theme}.png` })
  })
}
