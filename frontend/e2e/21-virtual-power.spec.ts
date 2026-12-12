import { expect, test, type Page } from '@playwright/test'
import { apiPost, login, pick, typeId } from './helpers'

// 非實體設備的供電跟隨宿主：表單不顯示供電欄位，詳情沿「安裝於」推導供電來源。
// 本檔設備名稱都以「VP-」開頭，避免和前面測試衝突。
const ids: Record<string, number> = {}

test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage()
  await login(page)
  // 測試失敗後 Playwright 會重跑 beforeAll，已建立的設備直接沿用
  const existing = (await (await page.request.get('/api/devices?q=VP-&include_inactive=true')).json()) as { id: number; name: string }[]
  const make = async (name: string, type: string, body: Record<string, unknown> = {}) => {
    ids[name] = existing.find((d) => d.name === name)?.id ?? (await apiPost(page, '/api/devices', { name, type_id: await typeId(page, type), ...body })).id
  }
  await make('VP-UPS', 'UPS')
  await make('VP-主機', 'Proxmox 主機', { power_supply: 'ups', power_source_id: ids['VP-UPS'] })
  await make('VP-VM', '虛擬機', { installed_in_id: ids['VP-主機'] })
  await make('VP-LXC', 'LXC 容器', { installed_in_id: ids['VP-VM'] })
  await make('VP-市電主機', '伺服器', { power_supply: 'mains' })
  await make('VP-市電VM', '虛擬機', { installed_in_id: ids['VP-市電主機'] })
  await make('VP-雲端', '雲端廠商')
  await make('VP-VPS', 'VPS', { installed_in_id: ids['VP-雲端'] })
  await make('VP-孤兒', '虛擬機')
  await page.close()
})

test.beforeEach(({ page }) => login(page))

function supplyField(page: Page) {
  return page.locator('.n-form-item', { hasText: '供電方式' })
}

test.describe('表單', () => {
  test('新增虛擬機時不顯示供電欄位，儲存後供電為不詳', async ({ page }) => {
    await page.goto('/devices/new')
    await page.fill('input[name=name]', 'VP-新VM')
    await expect(supplyField(page)).toBeVisible()
    await pick(page, page.getByTestId('type-select'), '虛擬機')
    await expect(supplyField(page)).toHaveCount(0)
    await expect(page.getByTestId('power-source-select')).toHaveCount(0)
    await page.getByRole('button', { name: '新增設備' }).click()
    await expect(page.getByRole('heading', { name: 'VP-新VM' })).toBeVisible()
    const saved = (await (await page.request.get(page.url().replace(/\/devices\//, '/api/devices/'))).json()) as { power_supply: string; power_source: unknown }
    expect([saved.power_supply, saved.power_source]).toEqual(['unknown', null])
  })

  test('先選 UPS 再改成虛擬機，送出時不帶供電設定', async ({ page }) => {
    await page.goto('/devices/new')
    await page.fill('input[name=name]', 'VP-改類型')
    await pick(page, page.getByTestId('type-select'), '伺服器')
    await supplyField(page).getByText('UPS', { exact: true }).click()
    // 供電設備選項的標籤附有類型，以部分文字比對
    await page.getByTestId('power-source-select').click()
    await page.keyboard.type('VP-UPS')
    await page.locator('.n-base-select-option', { hasText: 'VP-UPS' }).first().click()
    await pick(page, page.getByTestId('type-select'), '虛擬機')
    await page.getByRole('button', { name: '新增設備' }).click()
    await expect(page.getByRole('heading', { name: 'VP-改類型' })).toBeVisible()
    await expect(page.getByTestId('power-supply')).toHaveText('未指定宿主')
  })

  test('編輯時把虛擬機改為伺服器，供電欄位出現且可選 UPS', async ({ page }) => {
    await page.goto(`/devices/${ids['VP-孤兒']}/edit`)
    await expect(page.locator('input[name=name]')).toHaveValue('VP-孤兒')
    await expect(supplyField(page)).toHaveCount(0)
    await pick(page, page.getByTestId('type-select'), '伺服器')
    await expect(supplyField(page)).toBeVisible()
    await supplyField(page).getByText('UPS', { exact: true }).click()
    await expect(page.getByTestId('power-source-select')).toBeVisible()
    // 不儲存，維持測試資料
  })
})

test.describe('詳情的供電來源', () => {
  const powerOf = (page: Page) => page.getByTestId('power-supply')

  test('虛擬機跟隨宿主，宿主與 UPS 都可點', async ({ page }) => {
    await page.goto(`/devices/${ids['VP-VM']}`)
    await expect(powerOf(page)).toHaveText('跟隨宿主 VP-主機（UPS：VP-UPS）')
    await powerOf(page).getByRole('link', { name: 'VP-UPS' }).click()
    await expect(page).toHaveURL(`/devices/${ids['VP-UPS']}`)
    await page.goto(`/devices/${ids['VP-VM']}`)
    await powerOf(page).getByRole('link', { name: 'VP-主機' }).click()
    await expect(page).toHaveURL(`/devices/${ids['VP-主機']}`)
  })

  test('多層虛擬化跟隨第一台實體宿主', async ({ page }) => {
    await page.goto(`/devices/${ids['VP-LXC']}`)
    await expect(powerOf(page)).toHaveText('跟隨宿主 VP-主機（UPS：VP-UPS）')
    await page.goto(`/devices/${ids['VP-市電VM']}`)
    await expect(powerOf(page)).toHaveText('跟隨宿主 VP-市電主機（市電）')
  })

  test('VPS 安裝於雲端廠商顯示「由廠商提供」，沒有宿主顯示「未指定宿主」', async ({ page }) => {
    await page.goto(`/devices/${ids['VP-VPS']}`)
    await expect(powerOf(page)).toHaveText('由 VP-雲端 提供')
    await powerOf(page).getByRole('link', { name: 'VP-雲端' }).click()
    await expect(page).toHaveURL(`/devices/${ids['VP-雲端']}`)
    await page.goto(`/devices/${ids['VP-孤兒']}`)
    await expect(powerOf(page)).toHaveText('未指定宿主')
  })

  test('實體設備維持原本的供電顯示', async ({ page }) => {
    await page.goto(`/devices/${ids['VP-主機']}`)
    await expect(powerOf(page)).toHaveText('VP-UPS')
    await page.goto(`/devices/${ids['VP-市電主機']}`)
    await expect(powerOf(page)).toHaveText('市電')
  })
})
