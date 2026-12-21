import { expect, test, type Page } from '@playwright/test'
import { apiPost, login, pick, typeId } from './helpers'

// 從設備詳情複製建檔。本檔設備名稱都以「複製-」開頭：
// 複製-NAS 裝著同批硬碟 複製-HDD-07，複製-HDD-08 已淘汰（編號已用）；複製-VM-009 跑在 複製-PVE、有兩張網卡；
// 複製-xxx…（128 字元、無數字結尾）用來測自動編號超長。
const ids: Record<string, number> = {}
const LONG = `複製-${'x'.repeat(125)}`

type Device = {
  id: number
  name: string
  serial_number: string | null
  confidence: string
  installed_in: { id: number; name: string } | null
  location: string | null
  model: string | null
  purchase_date: string | null
  purchase_date_precision: string
  warranty_expires_on: string | null
  attributes: Record<string, unknown>
  icon_override: string | null
  inherited_power: { kind: string; host: { name: string } | null } | null
  interfaces: { id: number; label: string | null; connection_type: string; mac: string | null; ip_assignments: unknown[] }[]
}

// 測試失敗後 worker 會重跑 beforeAll；已建立的資料沿用
test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage()
  await login(page)
  const existing = (await (await page.request.get('/api/devices?q=複製-&include_inactive=true')).json()) as { id: number; name: string }[]
  if (existing.some((d) => d.name === '複製-NAS')) {
    for (const d of existing) ids[d.name] = d.id
    await page.close()
    return
  }
  const create = async (name: string, type: string, extra: Record<string, unknown> = {}) => {
    ids[name] = (await apiPost(page, '/api/devices', { name, type_id: await typeId(page, type), ...extra })).id
    return ids[name]
  }
  await create('複製-NAS', 'NAS', { location: '書房' })
  await create('複製-PVE', 'Proxmox 主機', { location: '機櫃' })
  await create('複製-HDD-07', '硬碟', {
    installed_in_id: ids['複製-NAS'],
    model: 'WD Red 8TB',
    serial_number: 'SN-A',
    confidence: 'confirmed',
    purchase_date: '2025-03-01',
    purchase_date_precision: 'month',
    warranty_expires_on: '2028-03-31',
    attributes: { capacity: '8TB' },
    notes: '同批硬碟',
  })
  await create('複製-HDD-08', '硬碟', { installed_in_id: ids['複製-NAS'], status: 'retired' })
  const vm = await create('複製-VM-009', '虛擬機', { installed_in_id: ids['複製-PVE'], attributes: { vcpu: 2 } })
  const nic = await apiPost(page, `/api/devices/${vm}/interfaces`, { label: 'eth0', connection_type: 'wired', mac: '00:11:44:00:00:01' })
  await apiPost(page, `/api/interfaces/${nic.id}/ip-assignments`, { ip: '192.168.50.244' })
  await apiPost(page, `/api/devices/${vm}/interfaces`, { label: 'Wi-Fi 5G', connection_type: '5g', mac: '00:11:44:00:00:02' })
  await create(LONG, 'IoT')
  await page.close()
})

test.beforeEach(({ page }) => login(page))

async function device(page: Page, id: number): Promise<Device> {
  return (await (await page.request.get(`/api/devices/${id}`)).json()) as Device
}

async function count(page: Page): Promise<number> {
  return ((await (await page.request.get('/api/devices?include_inactive=true')).json()) as unknown[]).length
}

// 從設備詳情進入複製表單
async function openDuplicate(page: Page, id: number) {
  await page.goto(`/devices/${id}`)
  await page.getByRole('button', { name: '複製設備' }).click()
  await expect(page).toHaveURL(`/devices/${id}/duplicate`)
  await expect(page.getByRole('heading', { name: '複製設備' })).toBeVisible()
}

const nameInput = (page: Page) => page.locator('input[name=name]')
const copyNics = (page: Page) => page.getByRole('checkbox', { name: /同時複製網卡結構/ })

test('入口、來源提示與預填：共用欄位沿用，個別資料重設', async ({ page }) => {
  await openDuplicate(page, ids['複製-HDD-07'])
  await expect(page.getByTestId('duplicate-source')).toContainText('複製-HDD-07')
  await expect(page.getByTestId('duplicate-source')).toContainText('備註')
  // 複製-HDD-08 已淘汰，編號仍視為已用
  await expect(nameInput(page)).toHaveValue('複製-HDD-09')
  await expect(page.locator('input[name=model]')).toHaveValue('WD Red 8TB')
  await expect(page.locator('input[name=serial_number]')).toHaveValue('')
  await expect(page.getByRole('radiogroup', { name: '資料可信度' }).getByRole('radio', { name: '不詳' })).toBeChecked()
  await expect(page.getByTestId('installed-in-select')).toContainText('複製-NAS')
  // 來源沒有網卡時不顯示網卡選項
  await expect(copyNics(page)).toHaveCount(0)
  await expect(page.getByTestId('form-actions').getByRole('button')).toHaveText(['取消', '新增並繼續複製', '新增設備'])
})

test('取消不寫入並回到來源', async ({ page }) => {
  const before = await count(page)
  const writes: string[] = []
  page.on('request', (r) => {
    if (r.method() !== 'GET') writes.push(`${r.method()} ${r.url()}`)
  })
  await openDuplicate(page, ids['複製-HDD-07'])
  await page.getByTestId('form-actions').getByRole('button', { name: '取消' }).click()
  await expect(page).toHaveURL(`/devices/${ids['複製-HDD-07']}`)
  expect(writes).toEqual([])
  expect(await count(page)).toBe(before)
})

test('修改序號後新增：前往新設備，來源不變且不發 PUT', async ({ page }) => {
  const source = await device(page, ids['複製-HDD-07'])
  const methods: string[] = []
  page.on('request', (r) => {
    if (r.url().includes('/api/devices') && r.method() !== 'GET') methods.push(r.method())
  })
  await openDuplicate(page, source.id)
  await page.locator('input[name=serial_number]').fill('SN-B')
  await page.getByRole('button', { name: '新增設備' }).click()
  await expect(page).toHaveURL(/\/devices\/\d+$/)
  await expect(page.getByRole('heading', { name: '複製-HDD-09' })).toBeVisible()
  expect(methods).toEqual(['POST'])
  const created = await device(page, Number(page.url().split('/').pop()))
  expect(created.serial_number).toBe('SN-B')
  expect(created.confidence).toBe('unknown')
  expect(created.installed_in?.name).toBe('複製-NAS')
  expect([created.model, created.purchase_date, created.purchase_date_precision, created.warranty_expires_on]).toEqual(['WD Red 8TB', '2025-03-01', 'month', '2028-03-31'])
  expect(created.attributes).toEqual({ capacity: '8TB' })
  expect(await device(page, source.id)).toEqual(source)
})

test('重整後重新讀取來源，網卡勾選回到預設', async ({ page }) => {
  await openDuplicate(page, ids['複製-VM-009'])
  await expect(copyNics(page)).not.toBeChecked()
  await expect(page.getByTestId('copy-interfaces')).toContainText('2 張')
  await copyNics(page).check()
  await page.reload()
  await expect(nameInput(page)).toHaveValue('複製-VM-010')
  await expect(copyNics(page)).not.toBeChecked()
})

test('虛擬機換宿主並複製網卡結構：只帶名稱與連線方式', async ({ page }) => {
  const source = await device(page, ids['複製-VM-009'])
  await openDuplicate(page, source.id)
  await pick(page, page.getByTestId('installed-in-select'), '複製-NAS（NAS）')
  await copyNics(page).check()
  await page.getByRole('button', { name: '新增設備' }).click()
  await expect(page.getByRole('heading', { name: '複製-VM-010' })).toBeVisible()
  const created = await device(page, Number(page.url().split('/').pop()))
  expect(created.installed_in?.name).toBe('複製-NAS')
  expect(created.inherited_power?.host?.name).toBe('複製-NAS')
  expect(created.icon_override).toBeNull()
  expect(created.interfaces.map((i) => [i.label, i.connection_type, i.mac, i.ip_assignments.length])).toEqual([
    ['eth0', 'wired', null, 0],
    ['Wi-Fi 5G', '5g', null, 0],
  ])
  expect(await device(page, source.id)).toEqual(source)
})

test('名稱自動編號超長時留空並提示，自行命名後可新增', async ({ page }) => {
  await openDuplicate(page, ids[LONG])
  await expect(nameInput(page)).toHaveValue('')
  await expect(page.getByText('自動編號後超過 128 字元，請輸入設備名稱')).toBeVisible()
  await nameInput(page).fill('複製-長名稱副本')
  await page.getByRole('button', { name: '新增設備' }).click()
  await expect(page.getByRole('heading', { name: '複製-長名稱副本' })).toBeVisible()
})

test('來源 ID 為 0 時不顯示一般新增表單', async ({ page }) => {
  await page.goto('/devices/0/duplicate')
  await expect(page.getByRole('alert')).toContainText('找不到來源設備')
  await expect(page.getByRole('heading', { name: '複製設備' })).toBeVisible()
  await expect(nameInput(page)).toHaveCount(0)
  await expect(page.getByTestId('form-actions')).toHaveCount(0)
  await page.getByRole('button', { name: '返回設備清單' }).click()
  await expect(page).toHaveURL('/devices')
})

test('來源 ID 重用後拒絕舊表單，保留名稱與網卡勾選', async ({ page }) => {
  const type_id = await typeId(page, 'IoT')
  const source = await apiPost(page, '/api/devices', { name: '複製-原設備', type_id })
  const path = `/api/devices/${source.id}`
  await apiPost(page, `${path}/interfaces`, { label: '原網卡', connection_type: 'wired' })
  await openDuplicate(page, source.id)
  await nameInput(page).fill('複製-保留輸入')
  await copyNics(page).check()
  expect((await page.request.delete(path)).status()).toBe(204)
  const replacement = await apiPost(page, '/api/devices', { name: '複製-替代設備', type_id })
  expect(replacement.id).toBe(source.id)
  await apiPost(page, `${path}/interfaces`, { label: '其他網卡', connection_type: 'wired' })
  const before = await count(page)
  const response = page.waitForResponse(`**${path}/duplicate*`)
  await page.getByRole('button', { name: '新增並繼續複製' }).click()
  expect((await response).status()).toBe(404)
  await expect(page.getByRole('alert')).toContainText('找不到來源設備')
  await expect(nameInput(page)).toHaveValue('複製-保留輸入')
  await expect(copyNics(page)).toBeChecked()
  expect(await count(page)).toBe(before)
})

test('來源已刪除：開啟時顯示找不到來源，送出時保留已填資料', async ({ page }) => {
  const temp = (await apiPost(page, '/api/devices', { name: '複製-暫時來源', type_id: await typeId(page, 'IoT') })).id
  await openDuplicate(page, temp)
  await nameInput(page).fill('複製-暫時副本')
  await page.request.delete(`/api/devices/${temp}`)
  const before = await count(page)
  await page.getByRole('button', { name: '新增設備' }).click()
  await expect(page.getByRole('alert')).toContainText('找不到來源設備')
  await expect(page).toHaveURL(`/devices/${temp}/duplicate`)
  await expect(nameInput(page)).toHaveValue('複製-暫時副本')
  expect(await count(page)).toBe(before)

  // 直接開啟已刪除來源：不顯示空白表單，可返回清單
  await page.goto(`/devices/${temp}/duplicate`)
  await expect(page.getByText('找不到來源設備')).toBeVisible()
  await expect(nameInput(page)).toHaveCount(0)
  await page.getByRole('button', { name: '返回設備清單' }).click()
  await expect(page).toHaveURL('/devices')
})

// 連續複製後網址的來源 id
const sourceIdOf = (page: Page) => Number(page.url().match(/\/devices\/(\d+)\/duplicate$/)![1])

test('新增並繼續複製：改名後以新設備為來源，建議下一號並沿用位置', async ({ page }) => {
  await openDuplicate(page, ids['複製-NAS'])
  await nameInput(page).fill('機櫃-08')
  await page.getByTestId('location-select').click()
  await page.keyboard.type('複製-儲藏室')
  await page.keyboard.press('Enter')
  await page.locator('input[name=serial_number]').fill('SN-R8')
  await page.getByRole('button', { name: '新增並繼續複製' }).click()

  await expect(nameInput(page)).toHaveValue('機櫃-09')
  await expect(nameInput(page)).toBeFocused()
  const first = sourceIdOf(page)
  expect(first).not.toBe(ids['複製-NAS'])
  await expect(page.getByTestId('duplicate-source')).toContainText('機櫃-08')
  await expect(page.getByTestId('location-select')).toContainText('複製-儲藏室')
  await expect(page.locator('input[name=serial_number]')).toHaveValue('')
  const created = await device(page, first)
  expect([created.name, created.serial_number, created.location]).toEqual(['機櫃-08', 'SN-R8', '複製-儲藏室'])

  await page.getByTestId('form-actions').getByRole('button', { name: '取消' }).click()
  await expect(page).toHaveURL(`/devices/${first}`)
  const named = (await (await page.request.get('/api/devices?q=機櫃-0&include_inactive=true')).json()) as { name: string }[]
  expect(named.map((d) => d.name)).toEqual(['機櫃-08'])
})

test('連續複製時網卡勾選延續，取消勾選後新來源無網卡即隱藏；重新開始恢復未勾選', async ({ page }) => {
  await openDuplicate(page, ids['複製-VM-009'])
  await copyNics(page).check()
  await page.getByRole('button', { name: '新增並繼續複製' }).click()
  await expect(page).not.toHaveURL(`/devices/${ids['複製-VM-009']}/duplicate`)
  const first = sourceIdOf(page)
  expect((await device(page, first)).interfaces.map((i) => i.label)).toEqual(['eth0', 'Wi-Fi 5G'])
  await expect(copyNics(page)).toBeChecked()

  await copyNics(page).uncheck()
  await page.getByRole('button', { name: '新增並繼續複製' }).click()
  await expect(page).not.toHaveURL(`/devices/${first}/duplicate`)
  const second = sourceIdOf(page)
  expect((await device(page, second)).interfaces).toEqual([])
  await expect(page.getByTestId('copy-interfaces')).toHaveCount(0)

  await openDuplicate(page, ids['複製-VM-009'])
  await expect(copyNics(page)).not.toBeChecked()
})

test('送出期間連按只送一次', async ({ page }) => {
  await openDuplicate(page, ids['複製-HDD-07'])
  await nameInput(page).fill('複製-連按副本')
  let posts = 0
  let release: () => void = () => {}
  const gate = new Promise<void>((r) => (release = r))
  await page.route('**/api/devices/*/duplicate*', async (route) => {
    posts++
    await gate
    await route.continue()
  })
  const actions = page.getByTestId('form-actions')
  await actions.locator('button[type="submit"]').click()
  await expect(actions.locator('button[type="submit"]')).toHaveClass(/n-button--(loading|disabled)/)
  await expect(actions.getByRole('button', { name: '新增並繼續複製' })).toHaveClass(/n-button--(loading|disabled)/)
  await actions.locator('button[type="submit"]').click({ force: true })
  await nameInput(page).press('Enter')
  release()
  await expect(page.getByRole('heading', { name: '複製-連按副本' })).toBeVisible()
  expect(posts).toBe(1)
  await page.unroute('**/api/devices/*/duplicate*')
})

test.describe('手機', () => {
  test.use({ viewport: { width: 360, height: 640 } })

  test('驗證失敗時展開錯誤區段並標示欄位，保留輸入與網卡選項，來源不前進', async ({ page }) => {
    const before = await count(page)
    await openDuplicate(page, ids['複製-VM-009'])
    await nameInput(page).fill('複製-手機副本')
    await copyNics(page).check()
    await page.route('**/api/devices/*/duplicate*', (route) =>
      route.fulfill({ status: 422, json: { detail: { code: 'invalid_attribute', message: 'vCPU 必須是數字', field: 'attributes.vcpu', conflicts: [] } } }),
    )
    await page.getByTestId('form-actions').getByRole('button', { name: '新增並繼續複製' }).click()
    const attributes = page.getByRole('region', { name: /虛擬機 專屬欄位/ })
    await expect(attributes.getByRole('button').first()).toHaveAttribute('aria-expanded', 'true')
    await expect(attributes.getByText('vCPU 必須是數字')).toBeVisible()
    await expect(attributes.locator('[aria-invalid="true"]').first()).toBeFocused()
    await expect(page).toHaveURL(`/devices/${ids['複製-VM-009']}/duplicate`)
    await expect(page.getByTestId('duplicate-source')).toContainText('複製-VM-009')
    await expect(nameInput(page)).toHaveValue('複製-手機副本')
    await expect(copyNics(page)).toBeChecked()
    expect(await count(page)).toBe(before)
    await page.unroute('**/api/devices/*/duplicate*')
  })

  test('操作列可達、不遮擋最後欄位，頁面不水平溢出', async ({ page }) => {
    await openDuplicate(page, ids['複製-VM-009'])
    const bar = page.getByTestId('form-actions')
    for (const name of ['取消', '新增並繼續複製', '新增設備']) await expect(bar.getByRole('button', { name })).toBeInViewport()
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0)
    // 捲到底：網卡選項（表單最後的欄位）在操作列上方
    await copyNics(page).focus()
    await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight))
    const option = (await page.getByTestId('copy-interfaces').boundingBox())!
    const barBox = (await bar.boundingBox())!
    expect(option.y + option.height).toBeLessThanOrEqual(barBox.y + 1)
    // 鍵盤可從網卡選項依序到達三個操作
    await copyNics(page).focus()
    for (const name of ['取消', '新增並繼續複製', '新增設備']) {
      await page.keyboard.press('Tab')
      await expect(bar.getByRole('button', { name })).toBeFocused()
    }
  })
})
