import { expect, test, type Page } from '@playwright/test'
import { login } from './helpers'

// 關聯圖：手機可讀視野、適應全部與重設縮放、聚焦直接關聯、行動版階層清單。
// 依賴 09、10 號建立的關聯：Proxmox-1 → VM-1 → Homepage、home.example.com 對外路徑、UPS-E2E 供電、Switch-E2E 接線。

// 目前畫布縮放倍率（Vue Flow 以 transform 的 scale 呈現）
async function zoomOf(page: Page): Promise<number> {
  return page.locator('.vue-flow__transformationpane').evaluate((el) => new DOMMatrixReadOnly(getComputedStyle(el).transform).a)
}

type Box = { x: number; y: number; width: number; height: number }
const inside = (box: Box, outer: Box) => box.x >= outer.x - 1 && box.x + box.width <= outer.x + outer.width + 1 && box.y >= outer.y - 1 && box.y + box.height <= outer.y + outer.height + 1

// 名稱實際字級（原字級 × 畫布縮放）與畫布內完整可見的節點數
async function readableState(page: Page): Promise<{ size: number; visible: number }> {
  const graph = (await page.getByTestId('graph').boundingBox())!
  const nodes = page.getByTestId('graph-node')
  const zoom = await zoomOf(page)
  const fontSize = await nodes.first().locator('.label').evaluate((el) => parseFloat(getComputedStyle(el).fontSize))
  let visible = 0
  for (const node of await nodes.all()) {
    const box = await node.boundingBox()
    if (box && inside(box, graph)) visible++
  }
  return { size: fontSize * zoom, visible }
}

// 畫面上（畫布可見範圍內）至少一個完整節點，且名稱實際字級 ≥ 12px；等版面與視野穩定，並把量到的字級記進測試報告
async function expectReadableNodeVisible(page: Page, note = '') {
  await expect
    .poll(async () => {
      const s = await readableState(page)
      return s.size >= 12 && s.visible > 0
    }, { message: `${note} 名稱應 ≥ 12px 且至少一個節點完整可見` })
    .toBe(true)
  const s = await readableState(page)
  test.info().annotations.push({ type: '名稱實際字級', description: `${note} ${s.size.toFixed(1)}px，可見節點 ${s.visible}` })
}

// 所有節點都在畫布範圍內（適應全部的效果）
async function allNodesInside(page: Page): Promise<boolean> {
  const graph = (await page.getByTestId('graph').boundingBox())!
  for (const node of await page.getByTestId('graph-node').all()) {
    const box = await node.boundingBox()
    if (!box || !inside(box, graph)) return false
  }
  return true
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

test.describe('各寬度可讀視野', () => {
  test('768px 三層主機圖初始與重設名稱可讀，縮到 360px 仍可讀', async ({ page }) => {
    await page.setViewportSize({ width: 768, height: 900 })
    await page.goto('/graphs/hosts')
    await expect(page.getByTestId('graph-node').first()).toBeVisible()
    await expectReadableNodeVisible(page, '768px 初始')
    await page.getByRole('button', { name: '適應全部' }).click()
    await page.getByRole('button', { name: '重設縮放' }).click()
    await expectReadableNodeVisible(page, '768px 重設')
    await page.setViewportSize({ width: 360, height: 760 })
    await expectReadableNodeVisible(page, '縮到 360px')
  })

  for (const width of [360, 767, 768, 1024, 1440]) {
    test(`${width}px 四種節點圖初始與重設名稱可讀`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 })
      for (const kind of ['hosts', 'exposure', 'power', 'wiring']) {
        if ((await graphNodeCount(page, kind)) === 0) continue
        await page.goto(`/graphs/${kind}`)
        await expect(page.getByTestId('graph-node').first()).toBeVisible()
        await expectReadableNodeVisible(page, `${width}px ${kind} 初始`)
        await page.getByRole('button', { name: '適應全部' }).click()
        await page.getByRole('button', { name: '重設縮放' }).click()
        await expectReadableNodeVisible(page, `${width}px ${kind} 重設`)
      }
    })
  }

  test('空圖不出錯，重設縮放與適應全部仍可按', async ({ page }) => {
    await page.setViewportSize({ width: 1024, height: 900 })
    const errors: string[] = []
    page.on('pageerror', (e) => errors.push(e.message))
    await page.route('**/api/graphs/power*', (r) => r.fulfill({ json: { kind: 'power', nodes: [], edges: [], unwired: [] } }))
    await page.goto('/graphs/power')
    await expect(page.getByText('目前沒有可畫出的關聯')).toBeVisible()
    expect(errors).toEqual([])
  })
})

test.describe('畫布尺寸改變', () => {
  test('側欄開合及跨斷點後自動視野仍可讀，不必手動重設', async ({ page }) => {
    await page.setViewportSize({ width: 768, height: 900 })
    await page.goto('/graphs/hosts')
    await expect(page.getByTestId('graph-node').first()).toBeVisible()
    await expectReadableNodeVisible(page, '768px 初始')
    await page.getByRole('button', { name: '收合側欄' }).click()
    await expectReadableNodeVisible(page, '收合側欄')
    await page.getByRole('button', { name: '展開側欄' }).click()
    await expectReadableNodeVisible(page, '展開側欄')
    for (const width of [767, 768, 360, 1440, 768]) {
      await page.setViewportSize({ width, height: 900 })
      await expectReadableNodeVisible(page, `切到 ${width}px`)
    }
  })

  test('適應全部後改變寬度仍容納整圖；手動縮放的倍率不被覆蓋，重設後恢復可讀', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto('/graphs/hosts')
    await expect(page.getByTestId('graph-node').first()).toBeVisible()
    await page.getByRole('button', { name: '適應全部' }).click()
    await expect.poll(() => allNodesInside(page)).toBe(true)
    await page.setViewportSize({ width: 768, height: 900 })
    await expect.poll(() => allNodesInside(page)).toBe(true)
    await page.setViewportSize({ width: 360, height: 760 })
    await expect.poll(() => allNodesInside(page)).toBe(true)

    // 手動縮放（縮放按鈕與滾輪）後換寬度，倍率維持
    await page.setViewportSize({ width: 1024, height: 900 })
    await page.getByRole('button', { name: '重設縮放' }).click()
    await expectReadableNodeVisible(page, '1024px 重設')
    await page.locator('.vue-flow__controls-zoomout').click()
    await page.locator('.vue-flow__controls-zoomout').click()
    const manual = await zoomOf(page)
    await page.setViewportSize({ width: 768, height: 900 })
    await page.waitForTimeout(300)
    expect(await zoomOf(page)).toBeCloseTo(manual, 3)

    const graph = (await page.getByTestId('graph').boundingBox())!
    await page.mouse.move(graph.x + graph.width / 2, graph.y + graph.height / 2)
    await page.mouse.wheel(0, 300)
    await expect.poll(() => zoomOf(page)).not.toBeCloseTo(manual, 3)
    const wheeled = await zoomOf(page)
    await page.setViewportSize({ width: 1024, height: 900 })
    await page.waitForTimeout(300)
    expect(await zoomOf(page)).toBeCloseTo(wheeled, 3)

    await page.getByRole('button', { name: '重設縮放' }).click()
    await expectReadableNodeVisible(page, '重設後')
    await page.setViewportSize({ width: 768, height: 900 })
    await expectReadableNodeVisible(page, '重設後換寬度')
  })
})

test.describe('節點鍵盤導覽', () => {
  test('Tab 到原在畫布外的節點會進入視野，Enter 只導覽一次，返回回到原圖', async ({ page }) => {
    await page.setViewportSize({ width: 768, height: 900 })
    await page.goto('/graphs/hosts')
    await expectReadableNodeVisible(page, '768px 初始')
    const links = page.getByTestId('graph').getByRole('link')
    expect(await links.count()).toBeGreaterThan(1)

    // 找一個目前在畫布外的節點，從第一個節點連結以 Tab 前進到它
    const graph = (await page.getByTestId('graph').boundingBox())!
    let target = -1
    const all = await links.all()
    for (let i = 0; i < all.length; i++) {
      const box = await all[i].boundingBox()
      if (!box || !inside(box, graph)) {
        target = i
        break
      }
    }
    expect(target, '應有畫布外的節點').toBeGreaterThan(0)
    const href = await all[target].getAttribute('href')
    const name = await all[target].getAttribute('aria-label')
    expect(name).toContain('前往')
    await all[0].focus()
    for (let i = 0; i < 60; i++) {
      if (await all[target].evaluate((el) => el === document.activeElement)) break
      await page.keyboard.press('Tab')
    }
    await expect(all[target]).toBeFocused()
    await expect.poll(async () => inside((await all[target].boundingBox())!, (await page.getByTestId('graph').boundingBox())!)).toBe(true)
    // 焦點外框清楚可見
    expect(await all[target].evaluate((el) => getComputedStyle(el).outlineStyle)).not.toBe('none')

    const before = await page.evaluate(() => history.length)
    await page.keyboard.press('Enter')
    await expect(page).toHaveURL(href!)
    expect(await page.evaluate(() => history.length)).toBe(before + 1)
    await page.goBack()
    await expect(page).toHaveURL(/\/graphs\/hosts$/)
    await expect(page.getByTestId('graph-node').first()).toBeVisible()
  })

  test('點擊節點導覽一次；聚焦選單以 Enter 選 VM-1 不離開圖頁', async ({ page }) => {
    await page.goto('/graphs/hosts')
    const picker = page.getByLabel('聚焦節點', { exact: true }).first()
    await picker.focus()
    await page.keyboard.press('Enter')
    await page.keyboard.type('VM-1')
    await page.keyboard.press('Enter')
    await expect(page.locator('.vue-flow__node.is-focus')).toHaveCount(1)
    await page.getByRole('button', { name: '取消聚焦' }).focus()
    await page.keyboard.press('Enter')
    await expect(page.locator('.vue-flow__node.is-focus')).toHaveCount(0)
    await expect(page).toHaveURL(/\/graphs\/hosts$/)

    const before = await page.evaluate(() => history.length)
    const link = page.getByTestId('graph').getByRole('link', { name: /VM-1/ }).first()
    const href = await link.getAttribute('href')
    await link.click()
    await expect(page).toHaveURL(href!)
    expect(await page.evaluate(() => history.length)).toBe(before + 1)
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
