import { expect, test, type Page } from '@playwright/test'
import { apiPost, login, pick, typeId } from './helpers'

// 服務關聯。「依賴 Mint」跑 Prometheus 與 cAdvisor，「依賴 PVE」跑另一個 cAdvisor；兩個 cAdvisor 都以 8100 提供 /metrics。
const ids: Record<string, number> = {}

// 測試失敗後 worker 會重跑 beforeAll；已建立的資料沿用
test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage()
  await login(page)
  const found = (await (await page.request.get('/api/services?q=依賴-')).json()) as { id: number; name: string; host: { name: string } }[]
  if (found.length) {
    for (const s of found) ids[`${s.name}@${s.host.name}`] = s.id
    await page.close()
    return
  }
  const mint = (await apiPost(page, '/api/devices', { name: '依賴 Mint', type_id: await typeId(page, '迷你主機') })).id
  const pve = (await apiPost(page, '/api/devices', { name: '依賴 PVE', type_id: await typeId(page, 'Proxmox 主機') })).id
  const metrics = [{ purpose: 'metrics', host_port: 8100, container_port: 8080, transport: 'tcp', app_protocol: 'http' }]
  ids['依賴-Prometheus@依賴 Mint'] = (await apiPost(page, '/api/services', { name: '依賴-Prometheus', host_device_id: mint })).id
  ids['依賴-cAdvisor@依賴 Mint'] = (await apiPost(page, '/api/services', { name: '依賴-cAdvisor', host_device_id: mint, ports: metrics })).id
  ids['依賴-cAdvisor@依賴 PVE'] = (await apiPost(page, '/api/services', { name: '依賴-cAdvisor', host_device_id: pve, ports: metrics })).id
  await page.close()
})

test.beforeEach(({ page }) => login(page))

function dialog(page: Page) {
  return page.locator('.n-modal')
}

// 在 Prometheus 頁新增一筆「監控採集」關聯到指定主機上的 cAdvisor
async function addScrape(page: Page, host: string) {
  await page.getByRole('button', { name: '新增關聯' }).click()
  await pick(page, page.getByTestId('dependency-other').locator('.n-base-selection'), `依賴-cAdvisor（${host}）`)
  await pick(page, page.getByTestId('dependency-kind').locator('.n-base-selection'), '監控採集')
  await pick(page, page.getByTestId('dependency-port').locator('.n-base-selection'), 'metrics 8100→8080/TCP')
  await page.fill('input[name=dependency-path]', '/metrics')
  await dialog(page).getByRole('button', { name: '儲存關聯' }).click()
  await expect(dialog(page)).toHaveCount(0)
}

test('Prometheus 採集兩台主機上的 cAdvisor，兩端都能反查', async ({ page }) => {
  await page.goto(`/services/${ids['依賴-Prometheus@依賴 Mint']}`)
  await addScrape(page, '依賴 Mint')
  await addScrape(page, '依賴 PVE')
  const uses = page.getByTestId('dependencies-uses').getByTestId('dependency')
  await expect(uses).toHaveCount(2)
  await expect(uses.nth(0)).toContainText('依賴 Mint')
  await expect(uses.nth(1)).toContainText('依賴 PVE')
  await expect(uses.nth(1)).toContainText('/metrics')

  await uses.nth(1).getByRole('link', { name: '依賴-cAdvisor' }).click()
  await expect(page).toHaveURL(`/services/${ids['依賴-cAdvisor@依賴 PVE']}`)
  const usedBy = page.getByTestId('dependencies-used_by').getByTestId('dependency')
  await expect(usedBy).toHaveCount(1)
  await expect(usedBy).toContainText('監控採集')
  await expect(usedBy).toContainText('依賴-Prometheus')

  // 刪除其中一條不影響另一條
  await usedBy.getByRole('button', { name: /^刪除關聯/ }).click()
  await page.locator('.n-dialog').getByRole('button', { name: '刪除' }).click()
  await expect(usedBy).toHaveCount(0)
  await page.goto(`/services/${ids['依賴-cAdvisor@依賴 Mint']}`)
  await expect(page.getByTestId('dependencies-used_by').getByTestId('dependency')).toHaveCount(1)
})

test('自訂類型改名後兩端同步顯示，使用中不能刪除', async ({ page }) => {
  await page.goto('/')
  await page.getByTestId('sidebar').getByRole('link', { name: '關聯類型' }).click()
  await expect(page).toHaveURL('/dependency-kinds')
  await page.getByRole('textbox', { name: '新類型名稱' }).fill('檔案同步')
  await page.getByRole('button', { name: '新增類型' }).click()
  await expect(page.getByTestId('kind-檔案同步')).toContainText('未使用')
  await page.getByRole('textbox', { name: '新類型名稱' }).fill('檔案同步')
  await page.getByRole('button', { name: '新增類型' }).click()
  await expect(page.getByRole('alert')).toContainText('已有同名的關聯類型')

  const kinds = (await (await page.request.get('/api/dependency-kinds')).json()) as { id: number; name: string }[]
  const kind = kinds.find((k) => k.name === '檔案同步')!
  await apiPost(page, '/api/service-dependencies', {
    source_service_id: ids['依賴-cAdvisor@依賴 Mint'],
    target_service_id: ids['依賴-cAdvisor@依賴 PVE'],
    kind_id: kind.id,
  })
  await page.reload()
  await page.getByRole('button', { name: '改名 檔案同步' }).click()
  await page.getByRole('textbox', { name: '檔案同步 的新名稱' }).fill('雙向同步')
  await page.getByRole('button', { name: '儲存', exact: true }).click()
  await expect(page.getByTestId('kind-雙向同步')).toContainText('1 筆關聯')

  await page.getByRole('button', { name: '刪除 雙向同步' }).click()
  await page.locator('.n-dialog').getByRole('button', { name: '刪除' }).click()
  await expect(page.locator('.n-message')).toContainText('仍有關聯使用')
  // 內建類型沒有刪除按鈕
  await expect(page.getByRole('button', { name: '刪除 監控採集' })).toHaveCount(0)

  for (const key of ['依賴-cAdvisor@依賴 Mint', '依賴-cAdvisor@依賴 PVE']) {
    await page.goto(`/services/${ids[key]}`)
    await expect(page.locator('[data-testid^="dependencies-"]').getByTestId('dependency').filter({ hasText: '雙向同步' })).toHaveCount(1)
  }
})

for (const [width, theme] of [
  [360, 'light'],
  [360, 'dark'],
  [1280, 'light'],
  [1280, 'dark'],
] as const) {
  test(`${width}px（${theme}）服務關聯與類型管理不水平溢出`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.evaluate((t) => localStorage.setItem('hearthindex.appearance', t), theme)
    const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    await page.goto(`/services/${ids['依賴-cAdvisor@依賴 Mint']}`)
    await expect(page.getByTestId('dependencies-used_by').getByTestId('dependency').first()).toBeVisible()
    expect(await overflow()).toBe(0)
    await page.getByTestId('dependencies-used_by').scrollIntoViewIfNeeded()
    await page.screenshot({ path: `test-results/dependencies-service-${width}-${theme}.png` })
    await page.getByRole('button', { name: '新增關聯' }).click()
    expect(await dialog(page).evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0)
    await page.waitForTimeout(400)
    await page.screenshot({ path: `test-results/dependencies-dialog-${width}-${theme}.png` })
    await page.keyboard.press('Escape')
    await page.goto('/dependency-kinds')
    await expect(page.getByTestId('kind-list').locator('li')).toHaveCount(14)
    expect(await overflow()).toBe(0)
    await page.screenshot({ path: `test-results/dependencies-kinds-${width}-${theme}.png`, fullPage: true })
  })
}
