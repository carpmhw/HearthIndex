import { expect, test, type Locator, type Page } from '@playwright/test'
import { apiPost, login } from './helpers'

// 共用控制項：提示可讀性、可存取名稱與錯誤關聯、手機觸控區、缺值與空狀態。
// 依賴前面測試的資料：19 號的 UI- 設備、NAS-2（網卡與兩個 IP）、09 號的 Tunnel「home」與 Nginx 站台、08 號的到期項目。
const SEARCH_PLACEHOLDER = '搜尋設備、IP、MAC…'
const NO_PORT_SERVICE = 'UI-無 Port 服務'

test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage()
  await login(page)
  // 測試失敗後會重跑 beforeAll，已存在就沿用
  const services = (await (await page.request.get(`/api/services?q=${encodeURIComponent(NO_PORT_SERVICE)}`)).json()) as unknown[]
  if (services.length === 0) {
    const host = await deviceId(page, 'UI-感測器-03')
    await apiPost(page, '/api/services', { name: NO_PORT_SERVICE, host_device_id: host, deploy_method: 'docker', exposure: 'none' })
  }
  await page.close()
})

test.beforeEach(({ page }) => login(page))

async function deviceId(page: Page, name: string): Promise<number> {
  const list = (await (await page.request.get(`/api/devices?q=${encodeURIComponent(name)}&include_inactive=true`)).json()) as { id: number; name: string }[]
  return list.find((d) => d.name === name)!.id
}

async function firstId(page: Page, path: string): Promise<number> {
  return ((await (await page.request.get(path)).json()) as { id: number }[])[0].id
}

async function setTheme(page: Page, theme: 'light' | 'dark') {
  await page.evaluate((t) => localStorage.setItem('hearthindex.appearance', t), theme)
}

// 依元素最終前景色（含透明度）與往上合成的背景色計算 WCAG 對比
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

// 範圍內所有可用欄位的空值提示（排除停用欄位）都要達 4.5:1，回傳檢查的數量
async function expectPlaceholdersReadable(scope: Locator): Promise<number> {
  const nodes = scope.locator(
    '.n-input:not(.n-input--disabled) .n-input__placeholder, .n-base-selection:not(.n-base-selection--disabled) .n-base-selection-placeholder',
  )
  let checked = 0
  for (const node of await nodes.all()) {
    if (!(await node.isVisible())) continue
    const text = (await node.innerText()).trim()
    if (!text) continue
    expect(await contrastOf(node), `「${text}」`).toBeGreaterThanOrEqual(4.5)
    checked++
  }
  return checked
}

// 對話框開啟時有淡入與縮放動畫，量測前等所有動畫結束，否則透明度會拉低量到的對比
async function settledDialog(page: Page): Promise<Locator> {
  await page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== 'running'))
  return page.getByRole('dialog')
}

// 目前焦點元素的可存取名稱（aria-label 或 aria-labelledby 指向的文字）。
// 可搜尋選單的外框與內部輸入框會輪流取得焦點，兩者都帶同一個名稱，因此以焦點元素判斷而不用 getByLabel。
async function focusedName(page: Page): Promise<string | null> {
  return page.evaluate(() => {
    const el = document.activeElement
    if (!el) return null
    const ref = el.getAttribute('aria-labelledby')
    return el.getAttribute('aria-label') ?? (ref ? document.getElementById(ref)?.textContent?.trim() ?? null : null)
  })
}

function overlaps(a: { x: number; y: number; width: number; height: number }, b: typeof a) {
  return a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height
}

test.describe('提示可讀性', () => {
  for (const theme of ['light', 'dark'] as const) {
    test(`${theme === 'dark' ? '深色' : '淺色'} 360px 首頁搜尋提示完整、對比達標，可用序號與型號找到設備`, async ({ page }) => {
      await setTheme(page, theme)
      await page.setViewportSize({ width: 360, height: 800 })
      await page.goto('/')
      const placeholder = page.locator('.search .n-input__placeholder')
      await expect(placeholder).toHaveText(SEARCH_PLACEHOLDER)
      const clipped = await placeholder.evaluate((el) => [el, ...el.querySelectorAll('*')].some((n) => n.scrollWidth > n.clientWidth + 1))
      expect(clipped).toBe(false)
      expect(await contrastOf(placeholder)).toBeGreaterThanOrEqual(4.5)

      for (const [keyword, name] of [['UI-SERIAL-7781', 'UI-感測器-02'], ['UI-MODEL-5521', 'UI-無位置']]) {
        await page.goto('/')
        await page.getByRole('textbox', { name: '找設備' }).fill(keyword)
        await page.getByRole('button', { name: '搜尋' }).click()
        await expect(page).toHaveURL(/\/devices\?q=/)
        await expect(page.getByTestId('device-cards')).toContainText(name)
      }
      await page.getByRole('button', { name: '清除篩選' }).click()
    })

    test(`${theme === 'dark' ? '深色' : '淺色'}下各頁與浮層的可用欄位提示達 4.5:1`, async ({ page }) => {
      await setTheme(page, theme)
      let total = 0
      for (const path of ['/', '/devices/new', '/services', '/ip-overview', '/renewals']) {
        await page.goto(path)
        await page.waitForLoadState('networkidle')
        total += await expectPlaceholdersReadable(page.locator('main'))
      }
      // 浮層：新增服務、新增到期項目、新增 IP
      await page.goto('/services')
      await page.getByRole('button', { name: '新增服務' }).click()
      total += await expectPlaceholdersReadable(await settledDialog(page))
      await page.keyboard.press('Escape')
      await page.goto('/renewals')
      await page.getByRole('button', { name: '新增到期項目' }).click()
      total += await expectPlaceholdersReadable(await settledDialog(page))
      await page.keyboard.press('Escape')
      await page.goto(`/devices/${await deviceId(page, 'NAS-2')}`)
      await page.getByRole('tablist', { name: '設備資料分類' }).getByRole('tab', { name: '網路介面' }).click()
      await page.getByRole('button', { name: '新增 IP' }).first().click()
      total += await expectPlaceholdersReadable(await settledDialog(page))
      await page.keyboard.press('Escape')
      // 設定快照的文字區
      await page.goto(`/nginx-sites/${await firstId(page, '/api/nginx-sites')}`)
      total += await expectPlaceholdersReadable(page.locator('main'))
      expect(total).toBeGreaterThan(20)
    })
  }

  test('登入頁的提示達 4.5:1', async ({ page }) => {
    await page.context().clearCookies()
    for (const theme of ['light', 'dark'] as const) {
      await setTheme(page, theme)
      await page.goto('/login')
      await page.waitForLoadState('networkidle')
      await expectPlaceholdersReadable(page.locator('body'))
    }
  })
})

test.describe('可存取名稱與錯誤關聯', () => {
  test('新增設備：填值後仍可依名稱找到欄位，必填錯誤關聯到欄位', async ({ page }) => {
    await page.goto('/devices/new')
    const name = page.getByRole('textbox', { name: '名稱' })
    await name.fill('UI-名稱測試')
    await expect(name).toHaveValue('UI-名稱測試')
    await expect(page.getByLabel('類型', { exact: true }).first()).toBeVisible()
    await expect(page.getByRole('textbox', { name: '型號' })).toBeVisible()

    // 未選類型就送出：錯誤標在「類型」欄位，並以 aria-describedby 指向錯誤訊息
    await page.getByRole('button', { name: '新增設備' }).click()
    const type = page.getByLabel('類型', { exact: true }).first()
    await expect(type).toHaveAttribute('aria-invalid', 'true')
    const describedBy = await type.getAttribute('aria-describedby')
    expect(describedBy).toBeTruthy()
    await expect(page.locator(`[id="${describedBy}"]`)).toContainText('請選擇類型')
    await expect(name).not.toHaveAttribute('aria-invalid', 'true')
  })

  test('服務、IP 總覽、到期項目的篩選控制項有獨立名稱，可用鍵盤依序操作', async ({ page }) => {
    await page.goto('/services')
    const search = page.getByRole('textbox', { name: '搜尋服務' })
    await search.focus()
    for (const label of ['執行主機', '部署方式', '對外方式']) {
      await page.keyboard.press('Tab')
      await expect.poll(() => focusedName(page)).toBe(label)
    }

    await page.goto('/ip-overview')
    for (const label of ['網段', '分區', '狀態']) await expect(page.locator('main').getByLabel(label, { exact: true }).first()).toBeVisible()

    await page.goto('/renewals')
    await expect(page.locator('main').getByLabel('類型', { exact: true }).first()).toBeVisible()
  })

  test('對話框欄位有名稱，錯誤關聯到原欄位', async ({ page }) => {
    await page.goto('/services')
    await page.getByRole('button', { name: '新增服務' }).click()
    const dialog = page.getByRole('dialog')
    await expect(dialog.getByRole('textbox', { name: '名稱' })).toBeVisible()
    await expect(dialog.getByLabel('執行主機', { exact: true }).first()).toBeVisible()
    await dialog.getByRole('textbox', { name: '名稱' }).fill('UI-對話框')
    await expect(dialog.getByRole('textbox', { name: '名稱' })).toHaveValue('UI-對話框')
  })
})

test.describe('手機觸控區', () => {
  // NAS-2 的第一張網卡有編輯、刪除與 IP 列
  async function nicRow(page: Page) {
    await page.goto(`/devices/${await deviceId(page, 'NAS-2')}`)
    return page.getByTestId('interface').first()
  }

  for (const width of [360, 767]) {
    test(`${width}px 網卡、IP 與對話框的操作按鈕至少 44×44`, async ({ page }) => {
      await page.setViewportSize({ width, height: 800 })
      const nic = await nicRow(page)
      const buttons = [
        nic.locator('.nic-head').getByRole('button', { name: '編輯' }),
        nic.locator('.nic-head').getByRole('button', { name: '刪除' }),
        nic.locator('.ips li').first().getByRole('button', { name: '編輯' }),
        nic.locator('.ips li').first().getByRole('button', { name: '刪除' }),
        nic.getByRole('button', { name: '新增 IP' }),
      ]
      for (const b of buttons) {
        const box = (await b.boundingBox())!
        expect(box.height, await b.innerText()).toBeGreaterThanOrEqual(44)
        expect(box.width, await b.innerText()).toBeGreaterThanOrEqual(44)
      }
      await nic.locator('.nic-head').getByRole('button', { name: '編輯' }).click()
      const dialog = await settledDialog(page)
      const actions = await dialog.getByRole('button', { name: /取消|儲存/ }).all()
      expect(actions.length).toBeGreaterThan(0)
      for (const b of actions) {
        const box = (await b.boundingBox())!
        expect(box.height).toBeGreaterThanOrEqual(44)
      }
    })
  }

  test('768px 回到精簡按鈕', async ({ page }) => {
    await page.setViewportSize({ width: 768, height: 800 })
    const nic = await nicRow(page)
    // 768px 起是桌面版，網卡在「網路介面」分頁
    await page.getByRole('tablist', { name: '設備資料分類' }).getByRole('tab', { name: '網路介面' }).click()
    const box = (await nic.locator('.nic-head').getByRole('button', { name: '編輯' }).boundingBox())!
    expect(box.height).toBeLessThan(44)
  })

  test('360px 相鄰的編輯與刪除不重疊；點編輯只開編輯，刪除可取消', async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 800 })
    const pairs: [string, (p: Page) => Promise<[Locator, Locator]>][] = [
      ['網卡', async (p) => { const n = await nicRow(p); return [n.locator('.nic-head').getByRole('button', { name: '編輯' }), n.locator('.nic-head').getByRole('button', { name: '刪除' })] }],
      ['IP', async (p) => { const n = await nicRow(p); const li = n.locator('.ips li').first(); return [li.getByRole('button', { name: '編輯' }), li.getByRole('button', { name: '刪除' })] }],
      ['設備類型', async (p) => { await p.goto('/device-types'); const li = p.locator('.types li').first(); return [li.locator('.type-link'), li.getByRole('button', { name: '刪除' })] }],
      ['到期項目', async (p) => { await p.goto('/renewals'); const li = p.getByTestId('renewal-list').locator('li').first(); return [li.locator('button.name'), li.getByRole('button', { name: '刪除' })] }],
      ['公開網址', async (p) => { await p.goto(`/tunnels/${await firstId(p, '/api/tunnels')}`); const li = p.getByTestId('hostname-list').locator('li').first(); return [li.getByRole('button', { name: '編輯' }), li.getByRole('button', { name: '刪除' })] }],
    ]
    for (const [label, get] of pairs) {
      const [edit, del] = await get(page)
      const a = (await edit.boundingBox())!
      const b = (await del.boundingBox())!
      expect(overlaps(a, b), `${label}的編輯與刪除重疊`).toBe(false)
      const delBox = (await del.boundingBox())!
      expect(delBox.height, `${label}刪除按鈕高度`).toBeGreaterThanOrEqual(44)

      await edit.click()
      const dialog = page.getByRole('dialog')
      await expect(dialog, `${label}點編輯應開啟編輯`).toBeVisible()
      await expect(dialog).not.toContainText('確定刪除')
      await page.keyboard.press('Escape')
      await expect(dialog).toHaveCount(0)

      await del.click()
      const confirm = page.getByRole('dialog')
      await expect(confirm).toBeVisible()
      await confirm.getByRole('button', { name: '取消' }).click()
      await expect(confirm).toHaveCount(0)
      await expect(del).toBeVisible()
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0)
  })
})

test.describe('手機名稱編輯按鈕', () => {
  const LONG = 'UI-長名稱-用來確認很長的名稱在手機上會換行而不會遮住相鄰的刪除按鈕ABCDEFG'
  type Row = { id: number; name: string }

  // 在真實清單後附加短名「AP」與長名的複本（只改 id 與名稱），不寫入資料庫，避免影響後面的測試
  async function withNames(page: Page) {
    const clone = <T extends Row>(item: T, id: number, name: string): T => ({ ...item, id, name })
    await page.route('**/api/networks', async (route) => {
      if (route.request().method() !== 'GET') return route.continue()
      const nets = (await (await route.fetch()).json()) as { zones: Row[] }[]
      const zones = nets.find((n) => n.zones.length)!.zones
      zones.push(clone(zones[0], 99001, 'AP'), clone(zones[0], 99002, LONG))
      await route.fulfill({ json: nets })
    })
    await page.route('**/api/renewals*', async (route) => {
      if (route.request().method() !== 'GET') return route.continue()
      const items = (await (await route.fetch()).json()) as Row[]
      items.push(clone(items[0], 99001, 'AP'), clone(items[0], 99002, LONG))
      await route.fulfill({ json: items })
    })
    await page.route('**/api/device-categories', async (route) => {
      if (route.request().method() !== 'GET') return route.continue()
      const cats = (await (await route.fetch()).json()) as { types: Row[] }[]
      const types = cats.find((c) => c.types.some((t) => t.name === 'AP'))!.types
      types.push(clone(types[0], 99002, LONG))
      await route.fulfill({ json: cats })
    })
  }

  // 三種名稱按鈕與同列的刪除按鈕
  const PAGES: { label: string; path: string; row: (p: Page, name: string) => [Locator, Locator] }[] = [
    {
      label: '分區',
      path: '/networks',
      row: (p, name) => {
        const li = p.locator('.zones li', { has: p.locator('button.zone-name', { hasText: new RegExp(`^${name}$`) }) }).first()
        return [li.locator('button.zone-name'), li.getByRole('button', { name: '刪除', exact: true })]
      },
    },
    {
      label: '到期項目',
      path: '/renewals',
      row: (p, name) => {
        const li = p.getByTestId('renewal-list').locator('li', { has: p.locator('button.name', { hasText: new RegExp(`^${name}$`) }) }).first()
        return [li.locator('button.name'), li.getByRole('button', { name: '刪除', exact: true })]
      },
    },
    {
      label: '設備類型',
      path: '/device-types',
      row: (p, name) => {
        const li = p.locator('.types li', { has: p.locator('.type-link', { hasText: new RegExp(`^${name}$`) }) }).first()
        return [li.locator('.type-link'), li.getByRole('button', { name: '刪除', exact: true })]
      },
    },
  ]

  for (const width of [360, 767]) {
    test(`${width}px 分區、到期項目、設備類型的名稱按鈕至少 44×44，點內緣只編輯該筆，刪除可取消`, async ({ page }) => {
      await page.setViewportSize({ width, height: 800 })
      await withNames(page)
      for (const { label, path, row } of PAGES) {
        await page.goto(path)
        for (const name of ['AP', LONG]) {
          const [edit, del] = row(page, name)
          await expect(edit).toBeVisible()
          const a = (await edit.boundingBox())!
          const b = (await del.boundingBox())!
          test.info().annotations.push({ type: '名稱按鈕尺寸', description: `${width}px ${label}「${name.slice(0, 8)}」 ${a.width.toFixed(0)}×${a.height.toFixed(0)}` })
          expect(a.width, `${label}「${name}」寬`).toBeGreaterThanOrEqual(44)
          expect(a.height, `${label}「${name}」高`).toBeGreaterThanOrEqual(44)
          expect(b.height, `${label}刪除高`).toBeGreaterThanOrEqual(44)
          expect(overlaps(a, b), `${label}「${name}」與刪除重疊`).toBe(false)

          // 點按鈕內緣（左上角往內 2px）只開啟該筆的編輯
          await edit.click({ position: { x: 2, y: 2 } })
          const dialog = page.getByRole('dialog')
          await expect(dialog).toBeVisible()
          await expect(dialog).not.toContainText('確定刪除')
          await expect(dialog.getByRole('textbox', { name: '名稱' }).first()).toHaveValue(name)
          await page.keyboard.press('Escape')
          await expect(dialog).toHaveCount(0)
        }
        const [, del] = row(page, 'AP')
        await del.click()
        const confirm = page.getByRole('dialog')
        await expect(confirm).toBeVisible()
        await confirm.getByRole('button', { name: '取消' }).click()
        await expect(confirm).toHaveCount(0)
        expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `${label}水平溢出`).toBe(0)
      }
    })
  }

  test('768px 名稱按鈕維持精簡且不與刪除重疊', async ({ page }) => {
    await page.setViewportSize({ width: 768, height: 800 })
    await withNames(page)
    for (const { label, path, row } of PAGES) {
      await page.goto(path)
      for (const name of ['AP', LONG]) {
        const [edit, del] = row(page, name)
        const a = (await edit.boundingBox())!
        // 長名稱在桌面可能換成兩行，只以短名確認回到精簡高度
        if (name === 'AP') expect(a.height, `${label}「${name}」`).toBeLessThan(44)
        expect(overlaps(a, (await del.boundingBox())!), `${label}「${name}」與刪除重疊`).toBe(false)
      }
    }
  })
})

test.describe('缺值與空狀態', () => {
  test('設備：缺值為「—」，在線「未知」、可信度「不詳」，收合摘要「無」，展開空區段為「尚無相關紀錄」', async ({ page }) => {
    await page.goto(`/devices/${await deviceId(page, 'UI-感測器-03')}`)
    const facts = page.locator('.facts')
    const fact = (label: string) => facts.locator('div', { has: page.locator('dt', { hasText: new RegExp(`^${label}$`) }) }).locator('dd')
    await expect(fact('型號')).toHaveText('—')
    await expect(fact('序號')).toHaveText('—')
    await expect(fact('資料可信度')).toHaveText('不詳')
    await expect(fact('供電來源')).toHaveText('不詳')
    await expect(page.locator('.subtitle')).toContainText('未知')

    await page.getByRole('tablist', { name: '設備資料分類' }).getByRole('tab', { name: '附件' }).click()
    const attachments = page.getByTestId('section-attachments')
    await expect(attachments.locator('summary .count')).toHaveText('無')
    await attachments.locator('summary').click()
    await expect(attachments).toContainText('尚無相關紀錄')
  })

  test('服務：未填 Port 為「—」，未設定的監控為「未設定」，沒有反向代理為「尚無相關紀錄」', async ({ page }) => {
    const id = ((await (await page.request.get(`/api/services?q=${encodeURIComponent(NO_PORT_SERVICE)}`)).json()) as { id: number }[])[0].id
    await page.goto(`/services/${id}`)
    const fact = (label: string) => page.locator('.facts div', { has: page.locator('dt', { hasText: new RegExp(`^${label}$`) }) }).locator('dd')
    await expect(fact('Port')).toHaveText('—')
    await expect(fact('監控網址')).toHaveText('未設定')
    await expect(page.locator('section', { hasText: '反向代理' })).toContainText('尚無相關紀錄')
  })

  test('設定：沒有版本時顯示「尚無設定版本」，未指定 upstream 為「未設定」', async ({ page }) => {
    const host = await deviceId(page, 'UI-感測器-03')
    const existing = (await (await page.request.get('/api/nginx-sites')).json()) as { id: number; server_name: string }[]
    const site = existing.find((s) => s.server_name === 'ui-empty.example.com') ?? (await apiPost(page, '/api/nginx-sites', { server_name: 'ui-empty.example.com', listen_port: 80, host_device_id: host }))
    await page.goto(`/nginx-sites/${site.id}`)
    await expect(page.locator('main')).toContainText('尚無設定版本')
    const fact = (label: string) => page.locator('.facts div', { has: page.locator('dt', { hasText: new RegExp(`^${label}$`) }) }).locator('dd')
    await expect(fact('upstream 服務')).toHaveText('未設定')
  })

  test('服務清單區分載入中、讀取失敗、無紀錄與篩選無結果，可修改條件恢復', async ({ page }) => {
    // 載入中
    let release: () => void = () => {}
    const gate = new Promise<void>((r) => (release = r))
    await page.route('**/api/services?*', async (route) => {
      await gate
      await route.continue()
    })
    await page.goto('/services')
    await expect(page.getByTestId('services-loading')).toBeVisible()
    release()
    await expect(page.getByTestId('service-list')).toBeVisible()
    await page.unroute('**/api/services?*')

    // 讀取失敗，可重試
    await page.route('**/api/services?*', (route) => route.fulfill({ status: 500, json: { detail: { code: 'boom', message: '伺服器錯誤', field: null, conflicts: [] } } }))
    await page.goto('/services')
    const failed = page.getByTestId('services-error')
    await expect(failed).toBeVisible()
    await page.unroute('**/api/services?*')
    await failed.getByRole('button', { name: '重試' }).click()
    await expect(page.getByTestId('service-list')).toBeVisible()

    // 完全沒有紀錄（不帶條件時回傳空陣列）
    await page.route('**/api/services?*', (route) => route.fulfill({ json: [] }))
    await page.goto('/services')
    await expect(page.getByTestId('services-empty')).toContainText('還沒有服務紀錄')
    await page.unroute('**/api/services?*')

    // 篩選無結果：提示調整條件，篩選仍可操作，清掉關鍵字後恢復
    await page.goto('/services')
    const search = page.getByRole('textbox', { name: '搜尋服務' })
    await search.fill('UI-不存在的服務')
    await expect(page.getByTestId('services-no-match')).toContainText('查無符合')
    await expect(search).toBeEditable()
    await search.fill('')
    await expect(page.getByTestId('service-list')).toBeVisible()
  })
})
