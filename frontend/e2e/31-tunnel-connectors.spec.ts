import { expect, test, type Page } from '@playwright/test'
import { apiPost, login, pick, typeId } from './helpers'

// Tunnel 的 Connector：預設 Dashboard、本機 config.yml 的設定檔路徑與切換確認、雙主機部署的增減。
// 本檔建立「CF 主機 A／B」與通道「CF-dash」「CF-local」。
const ids: Record<string, number> = {}

// 測試失敗後 worker 會重跑 beforeAll；已建立的設備沿用
test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage()
  await login(page)
  for (const [key, name] of [
    ['a', 'CF 主機 A'],
    ['b', 'CF 主機 B'],
  ]) {
    const found = ((await (await page.request.get(`/api/devices?q=${encodeURIComponent(name)}`)).json()) as { id: number; name: string }[]).find((d) => d.name === name)
    ids[key] = (found ?? (await apiPost(page, '/api/devices', { name, type_id: await typeId(page, '迷你主機') }))).id
  }
  await page.close()
})

test.beforeEach(({ page }) => login(page))

function form(page: Page) {
  return page.locator('.n-card').filter({ has: page.getByTestId('connector-editor') })
}

function connectors(page: Page) {
  return page.getByTestId('connector-list').locator('> li')
}

async function tunnelId(page: Page, name: string): Promise<number> {
  return ((await (await page.request.get('/api/tunnels')).json()) as { id: number; name: string }[]).find((t) => t.name === name)!.id
}

test('新增通道預設 Cloudflare Dashboard，不再有憑證存放位置', async ({ page }) => {
  await page.goto('/tunnels')
  await page.getByRole('button', { name: '新增 Tunnel' }).click()
  await expect(form(page).getByRole('radio', { name: 'Cloudflare Dashboard' })).toBeChecked()
  await expect(form(page)).not.toContainText('憑證存放位置')
  // Dashboard 管理沒有本機設定檔路徑
  await expect(form(page).locator('input[name=connector-config-path-0]')).toHaveCount(0)
  // 第一台只有一筆時不能移除
  await expect(form(page).getByRole('button', { name: '移除第 1 台 Connector' })).toBeDisabled()

  await page.fill('input[name=tunnel-name]', 'CF-dash')
  await pick(page, page.getByTestId('connector-device-0').locator('.n-base-selection'), 'CF 主機 A（迷你主機）')
  await page.getByRole('button', { name: '儲存 Tunnel' }).click()
  await expect(page.getByRole('heading', { name: 'CF-dash' })).toBeVisible()
  await expect(page.locator('.facts')).toContainText('Cloudflare Dashboard')
  await expect(connectors(page)).toHaveText([/CF 主機 A\s*Docker/])
  await expect(page.locator('main')).not.toContainText('憑證存放位置')
})

test('本機 config.yml 可填設定檔路徑，切回 Dashboard 須確認清除', async ({ page }) => {
  await page.goto('/tunnels')
  await page.getByRole('button', { name: '新增 Tunnel' }).click()
  await page.fill('input[name=tunnel-name]', 'CF-local')
  await form(page).getByText('本機 config.yml').click()
  await pick(page, page.getByTestId('connector-device-0').locator('.n-base-selection'), 'CF 主機 A（迷你主機）')
  await page.fill('input[name=connector-config-path-0]', '/etc/cloudflared/local.yml')
  await page.getByRole('button', { name: '儲存 Tunnel' }).click()
  await expect(page.getByRole('heading', { name: 'CF-local' })).toBeVisible()
  await expect(page.locator('.facts')).toContainText('本機 config.yml')
  await expect(connectors(page).first()).toContainText('/etc/cloudflared/local.yml')

  await page.getByRole('button', { name: '編輯', exact: true }).click()
  const path = page.locator('input[name=connector-config-path-0]')
  await expect(path).toHaveValue('/etc/cloudflared/local.yml')
  // 取消：維持本機模式與路徑
  await form(page).getByText('Cloudflare Dashboard').click()
  const warning = page.locator('.n-dialog')
  await expect(warning).toContainText('將清除 1 個 Connector 的設定檔路徑')
  await warning.getByRole('button', { name: '取消' }).click()
  await expect(form(page).getByRole('radio', { name: '本機 config.yml' })).toBeChecked()
  await expect(path).toHaveValue('/etc/cloudflared/local.yml')
  // 確認：切換並清除
  await form(page).getByText('Cloudflare Dashboard').click()
  await page.locator('.n-dialog').getByRole('button', { name: '清除並切換' }).click()
  await expect(form(page).getByRole('radio', { name: 'Cloudflare Dashboard' })).toBeChecked()
  await expect(path).toHaveCount(0)
  await page.getByRole('button', { name: '儲存 Tunnel' }).click()
  await expect(page.locator('.facts')).toContainText('Cloudflare Dashboard')
  await expect(connectors(page).first()).not.toContainText('/etc/cloudflared/local.yml')
})

test('雙 Connector 備援：新增第二台、移除原主機，設備頁反查隨之更新', async ({ page }) => {
  const id = await tunnelId(page, 'CF-dash')
  await page.goto(`/tunnels/${id}`)
  await page.getByRole('button', { name: '編輯', exact: true }).click()
  await form(page).getByRole('button', { name: '新增 Connector' }).click()
  await pick(page, page.getByTestId('connector-device-1').locator('.n-base-selection'), 'CF 主機 B（迷你主機）')
  await page.getByTestId('connector-1').getByText('系統服務').click()
  await page.fill('input[name=connector-notes-1]', '備援')
  await page.getByRole('button', { name: '儲存 Tunnel' }).click()
  await expect(connectors(page)).toHaveText([/CF 主機 A\s*Docker/, /CF 主機 B\s*系統服務\s*備援/])
  await expect(page.locator('main')).toContainText('2 台')

  await page.goto(`/devices/${ids.b}`)
  await page.getByRole('tablist', { name: '設備資料分類' }).getByRole('tab', { name: '服務' }).click()
  await expect(page.getByTestId('section-hosted')).toContainText('CF-dash')

  // 移除原主機 A：剩下的一台不能再移除
  await page.goto(`/tunnels/${id}`)
  await page.getByRole('button', { name: '編輯', exact: true }).click()
  await form(page).getByRole('button', { name: '移除第 1 台 Connector' }).click()
  await expect(form(page).getByRole('button', { name: '移除第 1 台 Connector' })).toBeDisabled()
  await expect(page.getByTestId('connector-device-0')).toContainText('CF 主機 B')
  await page.getByRole('button', { name: '儲存 Tunnel' }).click()
  await expect(connectors(page)).toHaveText([/CF 主機 B\s*系統服務\s*備援/])

  await page.goto(`/devices/${ids.a}`)
  await page.getByRole('tablist', { name: '設備資料分類' }).getByRole('tab', { name: '服務' }).click()
  await expect(page.getByTestId('section-hosted')).not.toContainText('CF-dash')
  await expect(page.getByTestId('section-hosted')).toContainText('CF-local')

  // 仍有部署的主機不能刪除
  const blocked = await page.request.delete(`/api/devices/${ids.b}`)
  expect(blocked.status()).toBe(409)
  expect(await blocked.text()).toContain('CF-dash')
})
