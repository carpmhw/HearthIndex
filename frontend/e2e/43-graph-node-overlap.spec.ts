import { expect, test, type Download, type Page } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { apiPost, login, typeId } from './helpers'

// 多行節點不重疊：「重疊主機」上跑四埠 gluetun、metatube、雙埠 Hermes Agent 與單埠 Portainer，
// 各自有一個內網入口，重現主機架構與存取路徑中多埠服務蓋住相鄰節點的問題。
const FOUR = ['8000→8000/TCP', '8388→8388/TCP', '8388→8388/UDP', '9999→9999/TCP']
// 名稱加前綴，避免與 37 號測試建立的同名服務混淆
const SERVICES = ['疊 gluetun', '疊 metatube', '疊 Hermes Agent', '疊 Portainer']

// 測試失敗後 worker 會重跑 beforeAll；已建立的資料沿用
test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage()
  await login(page)
  const found = (await (await page.request.get('/api/devices?q=重疊主機')).json()) as unknown[]
  if (found.length) {
    await page.close()
    return
  }
  const host = (await apiPost(page, '/api/devices', { name: '重疊主機', type_id: await typeId(page, '虛擬機') })).id
  const port = (hostPort: number, transport = 'tcp') => ({ host_port: hostPort, container_port: hostPort, transport, app_protocol: transport === 'udp' ? 'unspecified' : 'http' })
  const ports: Record<string, ReturnType<typeof port>[]> = {
    '疊 gluetun': [port(8000), port(8388), port(8388, 'udp'), port(9999)],
    '疊 metatube': [port(8282)],
    '疊 Hermes Agent': [port(8642), port(9119)],
    '疊 Portainer': [port(9443)],
  }
  for (const [i, name] of SERVICES.entries()) {
    const service = await apiPost(page, '/api/services', { name, host_device_id: host, ports: ports[name] })
    await apiPost(page, '/api/access-endpoints', { url: `http://192.168.50.24${i}:${ports[name][0].host_port}/`, routes: [{ scope: 'internal', method: 'direct', service_id: service.id }] })
  }
  await page.close()
})

test.beforeEach(({ page }) => login(page))

function node(page: Page, label: string) {
  return page.locator('.vue-flow__node', { has: page.getByTestId('graph-node').filter({ has: page.locator('.label', { hasText: new RegExp(`^${label}$`) }) }) })
}

// 畫布縮放比（transformationpane 的 matrix）
async function zoom(page: Page): Promise<number> {
  const matrix = await page.locator('.vue-flow__transformationpane').evaluate((el) => getComputedStyle(el).transform)
  return Number(matrix.match(/matrix\(([^,]+)/)![1])
}

// 所有節點的實際外框互不重疊；水平範圍相交的節點，上下間距換算回原始比例至少 24px（容許 1px 量測誤差）。
// 副標每一行都在外框內
async function expectNoOverlap(page: Page) {
  const scale = await zoom(page)
  const boxes = await page.locator('.vue-flow__node').evaluateAll((els) =>
    els.map((el) => {
      const r = el.getBoundingClientRect()
      // 文字可能超出 flex 子元素，直接量測各行字形的範圍。
      const lines = Array.from(el.querySelectorAll('.sub')).flatMap((s) => {
        const range = document.createRange()
        range.selectNodeContents(s)
        return [...range.getClientRects()]
      })
      const inner = el.querySelector('.node')!.getBoundingClientRect()
      return {
        id: (el as HTMLElement).dataset.id,
        left: r.left,
        right: r.right,
        top: r.top,
        bottom: r.bottom,
        linesInside: lines.every((l) => l.top >= inner.top - 0.5 && l.bottom <= inner.bottom + 0.5 && l.left >= inner.left - 0.5 && l.right <= inner.right + 0.5),
      }
    }),
  )
  for (const b of boxes) expect(b.linesInside, `${b.id} 副標超出外框`).toBe(true)
  for (const a of boxes) {
    for (const b of boxes) {
      if (a === b || a.right <= b.left || b.right <= a.left || a.top > b.top) continue
      expect((b.top - a.bottom) / scale, `${a.id} 與 ${b.id} 的間距`).toBeGreaterThanOrEqual(23)
    }
  }
}

// 同時檢查接點與進入服務的實際曲線，避免只有接點跟著新高度移動。
async function expectHandlesCentered(page: Page, label: string) {
  const n = node(page, label)
  const box = (await n.boundingBox())!
  for (const handle of await n.locator('.vue-flow__handle').all()) {
    const h = (await handle.boundingBox())!
    expect(Math.abs(h.y + h.height / 2 - (box.y + box.height / 2))).toBeLessThanOrEqual(1)
  }
  const ends = await page.locator('path.vue-flow__edge-path').evaluateAll((paths) => paths.map((el) => {
    const path = el as SVGPathElement
    const point = path.getPointAtLength(path.getTotalLength()).matrixTransform(path.getScreenCTM()!)
    return { x: point.x, y: point.y }
  }))
  const scale = await zoom(page)
  expect(ends.some((p) => Math.abs(p.x - box.x) <= 6 * scale && Math.abs(p.y - box.y - box.height / 2) <= 1)).toBe(true)
}

for (const [kind, title] of [
  ['hosts', '主機架構'],
  ['exposure', '存取路徑'],
] as const) {
  test(`${title}：多埠服務完整顯示且節點互不遮擋`, async ({ page }) => {
    await page.goto(`/graphs/${kind}`)
    for (const name of SERVICES) await expect(node(page, name)).toHaveCount(1)
    const gluetun = node(page, '疊 gluetun')
    for (const mapping of FOUR) await expect(gluetun).toContainText(mapping)
    await expect(node(page, '疊 Hermes Agent')).toContainText('8642→8642/TCP')
    await expect(node(page, '疊 Hermes Agent')).toContainText('9119→9119/TCP')
    await expectNoOverlap(page)
    await expectHandlesCentered(page, '疊 gluetun')
    await expectHandlesCentered(page, '疊 Portainer')

    // 適應全部、放大與重設縮放後仍不重疊
    await page.getByRole('button', { name: '適應全部' }).click()
    await expectNoOverlap(page)
    await page.locator('.vue-flow__controls-zoomin').click()
    await expectNoOverlap(page)
    await page.getByRole('button', { name: '重設縮放' }).click()
    await expectNoOverlap(page)
    await expectHandlesCentered(page, '疊 gluetun')
  })
}

for (const width of [360, 1280]) {
  test(`${width}px：副標手動換行及空行不溢出節點`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 850 })
    // 只改測試主機的類型顯示，保留真實節點、連線與其他案例的資料。
    await page.route('**/api/graphs/hosts*', async (route) => {
      const response = await route.fetch()
      const json = await response.json()
      const host = json.nodes.find((n: { label: string }) => n.label === '重疊主機')
      host.sublabel = '甲\r\n\n乙\n丙\n丁\n戊\n己\n庚'
      await route.fulfill({ response, json })
    })
    for (const colorScheme of ['light', 'dark'] as const) {
      await page.emulateMedia({ colorScheme })
      await page.goto('/graphs/hosts')
      if (width === 360) await page.getByText('圖', { exact: true }).click()
      const host = node(page, '重疊主機')
      await expect(host).toContainText('庚')
      await host.getByRole('link').focus()
      await expectNoOverlap(page)
      const rows = host.locator('.sub')
      await expect(rows).toHaveCount(8)
      const dy = (await rows.nth(2).boundingBox())!.y - (await rows.first().boundingBox())!.y
      expect(dy / (await zoom(page))).toBeCloseTo(32, 0)
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
      await page.screenshot({ path: testInfo.outputPath(`${width}-${colorScheme}.png`) })
    }
  })
}

test('鍵盤移至畫布外的多行節點時整個節點進入視野，Enter 導覽一次', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 })
  await page.goto('/graphs/hosts')
  const graph = page.getByTestId('graph')
  const gluetun = node(page, '疊 gluetun')
  await expect(gluetun).toHaveCount(1)
  // 先找到前一個 Tab 停駐點，讓後續拖曳後的鍵盤操作確實從相鄰元素出發。
  await gluetun.getByRole('link').focus()
  await page.keyboard.press('Shift+Tab')
  const previous = await page.locator(':focus').elementHandle()
  // 把 gluetun 移到畫布下緣，底部 25px 在畫布外：露出的高度仍容得下 56px 的單行節點，固定高度的判斷會誤以為已完整可見
  const pane = (await graph.boundingBox())!
  const before = (await gluetun.boundingBox())!
  const dy = pane.y + pane.height - (before.height - 25) - before.y
  await page.mouse.move(pane.x + 20, pane.y + pane.height / 2)
  await page.mouse.down()
  await page.mouse.move(pane.x + 20 + (pane.x + 200 - before.x), pane.y + pane.height / 2 + dy, { steps: 5 })
  await page.mouse.up()
  const partial = (await gluetun.boundingBox())!
  expect(partial.y + partial.height).toBeGreaterThan(pane.y + pane.height)

  await previous!.focus()
  await page.keyboard.press('Tab')
  await expect(gluetun.getByRole('link')).toBeFocused()
  await expect
    .poll(async () => {
      const b = (await gluetun.boundingBox())!
      return b.y >= pane.y && b.y + b.height <= pane.y + pane.height
    })
    .toBe(true)

  const urls: string[] = []
  page.on('framenavigated', (frame) => {
    if (frame === page.mainFrame()) urls.push(frame.url())
  })
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/\/services\/\d+$/)
  await expect(page.getByRole('heading', { name: '疊 gluetun' })).toBeVisible()
  expect(urls.filter((u) => /\/services\/\d+$/.test(u))).toHaveLength(1)
})

// ── 匯出圖片 ──

function dialog(page: Page) {
  return page.locator('.n-modal')
}

// 開啟匯出對話框、選格式與範圍並下載
async function exportAs(page: Page, format: 'PNG' | 'SVG（向量）', scope?: string): Promise<Download> {
  await page.getByRole('button', { name: '匯出圖片' }).click()
  await expect(dialog(page)).toBeVisible()
  const choose = (label: string) => dialog(page).locator('.n-radio-button').filter({ hasText: new RegExp(`^${label}$`) }).click()
  await choose(format)
  if (scope) await choose(scope)
  const pending = page.waitForEvent('download')
  await dialog(page).getByRole('button', { name: '下載' }).click()
  const download = await pending
  await expect(dialog(page)).toHaveCount(0)
  return download
}

const svgText = async (download: Download) => readFile((await download.path())!, 'utf8')

// 以同範圍的 SVG 定位各筆映射，在 PNG 內逐列檢查文字與底色的對比，避免空白或截斷的圖片通過。
async function expectPngMappings(page: Page, download: Download, svg: string, mappings = FOUR) {
  const bytes = await readFile((await download.path())!)
  const result = await page.evaluate(async ({ png, svg, mappings }) => {
    const image = new Image()
    image.src = `data:image/png;base64,${png}`
    await image.decode()
    const doc = new DOMParser().parseFromString(svg, 'image/svg+xml')
    const root = doc.documentElement
    const group = doc.querySelector('g[clip-path]')!.parentElement!
    const [dx, dy] = group.getAttribute('transform')!.slice(10, -1).split(',').map(Number)
    const service = [...group.querySelectorAll('g')].find((g) => g.textContent?.includes('疊 gluetun'))!
    const labels = [...service.querySelectorAll('text')]
    const ctx = document.createElement('canvas').getContext('2d')!
    // 只取文字列內部，避開框線、色條與相鄰列；預設 PNG 為兩倍尺寸。
    // 取樣前清空，讓超出圖片範圍的末行無法沿用上一次的像素。
    const ink = mappings.map((mapping) => {
      const label = labels.find((t) => t.textContent?.includes(mapping))!
      const x = Math.round((dx + Number(label.getAttribute('x'))) * 2)
      const y = Math.round((dy + Number(label.getAttribute('y'))) * 2)
      ctx.clearRect(0, 0, 150, 24)
      ctx.drawImage(image, x - 6, y - 12, 150, 24, 0, 0, 150, 24)
      const pixels = ctx.getImageData(0, 0, 150, 24).data
      let count = 0
      for (let i = 0; i < pixels.length; i += 4) {
        if (Math.abs(pixels[i + 1] - pixels[1]) > 40) count++
      }
      return count
    })
    return {
      ink,
      size: [image.width, image.height],
      expected: [Number(root.getAttribute('width')) * 2, Number(root.getAttribute('height')) * 2],
    }
  }, { png: bytes.toString('base64'), svg, mappings })
  expect(result.size).toEqual(result.expected)
  for (const [i, count] of result.ink.entries()) expect(count, mappings[i]).toBeGreaterThan(100)
}

// 在空白頁面渲染下載的 SVG，檢查每個節點群組的文字都在外框內、各節點外框互不重疊（含可讀的末行）
async function expectSvgReadable(page: Page, svg: string) {
  const viewer = await page.context().newPage()
  await viewer.setContent(svg)
  const result = await viewer.evaluate(() => {
    const groups = Array.from(document.querySelectorAll('svg > g g[clip-path] > g'))
    const rects = groups.map((g) => (g.querySelector('rect') as SVGRectElement).getBBox())
    const outside = groups.flatMap((g, i) => {
      const r = rects[i]
      return Array.from(g.querySelectorAll('text'))
        .filter((t) => {
          const b = t.getBBox()
          return b.y < r.y - 0.5 || b.y + b.height > r.y + r.height + 0.5 || b.x + b.width > r.x + r.width + 0.5
        })
        .map((t) => t.textContent)
    })
    const overlaps: string[] = []
    rects.forEach((a, i) =>
      rects.forEach((b, j) => {
        if (i < j && a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height) overlaps.push(`${i}/${j}`)
      }),
    )
    return { count: groups.length, outside, overlaps }
  })
  await viewer.close()
  expect(result.count).toBeGreaterThan(0)
  expect(result.outside).toEqual([])
  expect(result.overlaps).toEqual([])
}

const transform = (page: Page) => page.locator('.vue-flow__transformationpane').evaluate((el) => getComputedStyle(el).transform)

test('匯出完整圖與聚焦：SVG 與 PNG 保留四筆映射且末行在外框內', async ({ page }) => {
  await page.goto('/graphs/hosts')
  await expect(node(page, '疊 gluetun')).toHaveCount(1)
  const before = await transform(page)
  const full = await svgText(await exportAs(page, 'SVG（向量）'))
  for (const mapping of FOUR) expect(full).toContain(mapping)
  await expectSvgReadable(page, full)
  await expectPngMappings(page, await exportAs(page, 'PNG'), full)

  const picker = page.getByLabel('聚焦節點', { exact: true }).first()
  await picker.click()
  await page.keyboard.type('疊 gluetun')
  await page.keyboard.press('Enter')
  const focused = await svgText(await exportAs(page, 'SVG（向量）', '聚焦節點與直接關聯'))
  for (const mapping of FOUR) expect(focused).toContain(mapping)
  expect(focused).toContain('重疊主機')
  expect(focused).not.toContain('疊 Portainer')
  await expectSvgReadable(page, focused)
  await expectPngMappings(page, await exportAs(page, 'PNG', '聚焦節點與直接關聯'), focused)
  expect(await transform(page)).toBe(before)
})

test('匯出目前視野：視野只含多行節點下半部時仍輸出該節點，裁切與畫面一致', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 })
  await page.goto('/graphs/hosts')
  const gluetun = node(page, '疊 gluetun')
  await expect(gluetun).toHaveCount(1)
  const graph = page.getByTestId('graph')
  const pane = (await graph.boundingBox())!
  const box = (await gluetun.boundingBox())!
  const scale = await zoom(page)
  // 從畫布上沒有節點的位置開始拖曳，把 gluetun 頂端移到畫布上緣之上 70px（原始比例），只露出後幾行
  const start = await graph.evaluate((el) => {
    const r = el.getBoundingClientRect()
    for (let x = r.right - 40; x > r.left; x -= 10) {
      for (let y = r.top + 40; y < r.bottom - 40; y += 10) {
        if (document.elementFromPoint(x, y)?.classList.contains('vue-flow__pane')) return { x, y }
      }
    }
    return null
  })
  expect(start).not.toBeNull()
  const dx = pane.x + 100 - box.x
  const dy = pane.y - 70 * scale - box.y
  await page.mouse.move(start!.x, start!.y)
  await page.mouse.down()
  await page.mouse.move(start!.x + dx, start!.y + dy, { steps: 8 })
  await page.mouse.up()
  const moved = (await gluetun.boundingBox())!
  expect(moved.y).toBeLessThan(pane.y)
  expect(moved.y + moved.height).toBeGreaterThan(pane.y)

  const before = await transform(page)
  const svg = await svgText(await exportAs(page, 'SVG（向量）', '目前視野'))
  expect(svg).toContain('9999→9999/TCP')
  // 裁切範圍就是畫布可見範圍換回原始比例
  const clip = svg.match(/<clipPath id="area"><rect x="([^"]+)" y="([^"]+)" width="([^"]+)" height="([^"]+)"/)!
  const [x, y] = await page.evaluate((matrix) => {
    const origin = new DOMMatrix(matrix).inverse().transformPoint({ x: 0, y: 0 })
    return [origin.x, origin.y]
  }, before)
  const inner = await graph.evaluate((el) => ({ width: el.clientWidth, height: el.clientHeight }))
  expect(Math.abs(Number(clip[1]) - x)).toBeLessThanOrEqual(1)
  expect(Math.abs(Number(clip[2]) - y)).toBeLessThanOrEqual(1)
  expect(Math.abs(Number(clip[3]) - inner.width / scale)).toBeLessThanOrEqual(1)
  expect(Math.abs(Number(clip[4]) - inner.height / scale)).toBeLessThanOrEqual(1)
  await expectPngMappings(page, await exportAs(page, 'PNG', '目前視野'), svg, [FOUR[3]])
  expect(await transform(page)).toBe(before)
})

test.describe('手機清單', () => {
  test.use({ viewport: { width: 360, height: 760 } })

  test('沒有畫布時下載完整圖仍保留多行節點', async ({ page }) => {
    await page.goto('/graphs/hosts')
    await page.getByText('清單', { exact: true }).click()
    const svg = await svgText(await exportAs(page, 'SVG（向量）'))
    for (const mapping of FOUR) expect(svg).toContain(mapping)
    await expectSvgReadable(page, svg)
    await expectPngMappings(page, await exportAs(page, 'PNG'), svg)
  })
})
