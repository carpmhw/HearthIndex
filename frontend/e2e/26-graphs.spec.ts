import { expect, test, type Page } from '@playwright/test'
import { login } from './helpers'

// 關聯圖：手機可讀視野、適應全部與重設縮放、聚焦直接關聯、行動版階層清單。
// 依賴 09、10 號建立的關聯：Proxmox-1 → VM-1 → Homepage、home.example.com 對外路徑、UPS-E2E 供電、Switch-E2E 接線。

// 目前畫布縮放倍率（Vue Flow 以 transform 的 scale 呈現）
async function zoomOf(page: Page): Promise<number> {
  return page.locator('.vue-flow__transformationpane').evaluate((el) => new DOMMatrixReadOnly(getComputedStyle(el).transform).a)
}

// 畫面上（畫布可見範圍內）至少一個節點名稱的實際字級 ≥ 12px
async function expectReadableNodeVisible(page: Page) {
  const graph = (await page.getByTestId('graph').boundingBox())!
  const labels = page.getByTestId('graph-node').locator('.label')
  const zoom = await zoomOf(page)
  const fontSize = await labels.first().evaluate((el) => parseFloat(getComputedStyle(el).fontSize))
  expect(fontSize * zoom).toBeGreaterThanOrEqual(12)
  let visible = 0
  for (const label of await labels.all()) {
    const box = await label.boundingBox()
    if (box && box.x >= graph.x && box.x + box.width <= graph.x + graph.width && box.y >= graph.y && box.y + box.height <= graph.y + graph.height) visible++
  }
  expect(visible).toBeGreaterThan(0)
}

async function graphNodeCount(page: Page, kind: string): Promise<number> {
  return ((await (await page.request.get(`/api/graphs/${kind}`)).json()) as { nodes: unknown[] }).nodes.length
}

test.beforeEach(({ page }) => login(page))

test.describe('手機視野', () => {
  test.beforeEach(({ page }) => page.setViewportSize({ width: 360, height: 760 }))

  test('四種節點圖初始名稱可讀；適應全部看見整圖，重設縮放回到可讀視野', async ({ page }) => {
    for (const kind of ['hosts', 'exposure', 'power', 'wiring']) {
      if ((await graphNodeCount(page, kind)) === 0) continue
      await page.goto(`/graphs/${kind}`)
      await expect(page.getByTestId('graph-node').first()).toBeVisible()
      await expectReadableNodeVisible(page)
    }

    await page.goto('/graphs/hosts')
    await expect(page.getByTestId('graph-node').first()).toBeVisible()
    await page.getByRole('button', { name: '適應全部' }).click()
    const graph = (await page.getByTestId('graph').boundingBox())!
    await expect
      .poll(async () => {
        for (const node of await page.getByTestId('graph-node').all()) {
          const box = (await node.boundingBox())!
          if (box.x < graph.x - 1 || box.x + box.width > graph.x + graph.width + 1) return false
        }
        return true
      })
      .toBe(true)
    await page.getByRole('button', { name: '重設縮放' }).click()
    await expect.poll(() => zoomOf(page)).toBe(1)
    await expectReadableNodeVisible(page)
  })
})

test.describe('聚焦直接關聯', () => {
  test('以鍵盤聚焦 VM-1 強調上下游，再點主機節點前往詳情；可取消，換圖會清除', async ({ page }) => {
    await page.goto('/graphs/hosts')
    const node = (label: string) => page.locator('.vue-flow__node', { has: page.getByTestId('graph-node').filter({ hasText: new RegExp(`^.*${label}`) }) }).first()
    await expect(node('VM-1')).toBeVisible()

    const picker = page.getByLabel('聚焦節點', { exact: true }).first()
    await picker.focus()
    await page.keyboard.press('Enter')
    await page.keyboard.type('VM-1')
    await page.keyboard.press('Enter')
    await expect(node('VM-1')).toHaveClass(/is-focus/)
    await expect(node('Proxmox-1')).toHaveClass(/is-related/)
    await expect(node('Homepage')).toHaveClass(/is-related/)
    const summary = page.getByTestId('focus-summary')
    await expect(summary).toContainText('上游')
    await expect(summary).toContainText('Proxmox-1')
    await expect(summary).toContainText('下游')
    await expect(summary).toContainText('Homepage')
    await expect(page.locator('.vue-flow__edge.edge-related')).toHaveCount(2)

    await page.getByRole('button', { name: '取消聚焦' }).click()
    await expect(page.locator('.vue-flow__node.is-focus')).toHaveCount(0)

    // 聚焦不攔截節點跳轉
    await picker.click()
    await page.keyboard.type('VM-1')
    await page.keyboard.press('Enter')
    await node('Proxmox-1').click()
    await expect(page).toHaveURL(/\/devices\/\d+$/)

    // 換圖清除聚焦
    await page.goto('/graphs/hosts')
    await picker.click()
    await page.keyboard.type('VM-1')
    await page.keyboard.press('Enter')
    await expect(page.locator('.vue-flow__node.is-focus')).toHaveCount(1)
    await page.getByText('供電', { exact: true }).click()
    await expect(page).toHaveURL(/\/graphs\/power$/)
    await expect(page.locator('.vue-flow__node.is-focus')).toHaveCount(0)
  })
})

test.describe('行動版階層清單', () => {
  test.beforeEach(({ page }) => page.setViewportSize({ width: 360, height: 760 }))

  // 清單中所有節點連結（去重後），應與 API 圖資料的節點一一對應
  async function listLinks(page: Page): Promise<string[]> {
    const hrefs = await page.getByTestId('graph-list').locator('a[data-node]').evaluateAll((els) => els.map((e) => e.getAttribute('href')!))
    return [...new Set(hrefs)].sort()
  }

  test('圖與清單資料一致（含切換顯示已淘汰），未接線紀錄只列一次', async ({ page }) => {
    for (const retired of [false, true]) {
      const api = (await (await page.request.get(`/api/graphs/hosts?include_retired=${retired}`)).json()) as { nodes: { link: string }[] }
      await page.goto('/graphs/hosts')
      if (retired) await page.getByRole('switch', { name: '顯示已淘汰／已轉出' }).click()
      await page.getByText('清單', { exact: true }).click()
      await expect(page.getByTestId('graph-list')).toBeVisible()
      await expect.poll(() => listLinks(page)).toEqual([...new Set(api.nodes.map((n) => n.link))].sort())
    }

    await page.goto('/graphs/hosts')
    await page.getByText('清單', { exact: true }).click()
    const list = page.getByTestId('graph-list')
    // VM-1 在 Proxmox-1 底下，並帶「安裝於」連線標籤
    const vm = list.locator('li', { has: page.locator('a[data-node]', { hasText: 'VM-1' }) }).first()
    await expect(vm).toHaveAttribute('data-depth', '1')
    await vm.locator('a[data-node]').click()
    await expect(page).toHaveURL(/\/devices\/\d+$/)

    await page.goto('/graphs/wiring')
    for (const view of ['清單', '圖']) {
      await page.getByText(view, { exact: true }).click()
      await expect(page.getByRole('heading', { name: '未接線紀錄' })).toHaveCount(1)
    }
  })

  test('多個公開網址指向同一 Tunnel 時清單以參照列出且不無限展開', async ({ page }) => {
    const graph = {
      kind: 'exposure',
      unwired: [],
      nodes: [
        { id: 'h1', kind: 'hostname', label: 'a.example.com', sublabel: 'Access 保護', link: '/tunnels/1' },
        { id: 'h2', kind: 'hostname', label: 'b.example.com', sublabel: null, link: '/tunnels/1' },
        { id: 't', kind: 'tunnel', label: 'home', sublabel: null, link: '/tunnels/1' },
        { id: 's', kind: 'service', label: 'Homepage', sublabel: null, link: '/services/1' },
      ],
      edges: [
        { source: 'h1', target: 't' },
        { source: 'h2', target: 't' },
        { source: 't', target: 's', label: 'http' },
      ],
    }
    await page.route('**/api/graphs/exposure*', (r) => r.fulfill({ json: graph }))
    await page.goto('/graphs/exposure')
    await page.getByText('清單', { exact: true }).click()
    const rows = page.getByTestId('graph-list').locator('li')
    await expect(rows).toHaveCount(5)
    await expect(rows.nth(0)).toContainText('Access 保護')
    await expect(rows.nth(2)).toContainText('http')
    await expect(rows.nth(4)).toContainText('home')
    await expect(rows.nth(4)).toContainText('見上方')
  })

  test('空圖在圖與清單都有提示', async ({ page }) => {
    await page.route('**/api/graphs/power*', (r) => r.fulfill({ json: { kind: 'power', nodes: [], edges: [], unwired: [] } }))
    await page.goto('/graphs/power')
    await expect(page.getByText('目前沒有可畫出的關聯')).toBeVisible()
    await page.getByText('清單', { exact: true }).click()
    await expect(page.getByText('目前沒有可畫出的關聯')).toBeVisible()
  })
})
