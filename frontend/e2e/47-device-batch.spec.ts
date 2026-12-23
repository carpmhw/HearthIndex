import { readFile } from 'node:fs/promises'
import type { Page } from '@playwright/test'
import { expect, test } from './fixtures'
import { apiPost, pick, typeId } from './helpers'

// 本檔可單獨執行。每個案例都建立自己的設備（名稱含時間與序號），以關鍵字查詢就只剩這幾台，不動共用資料。
type Device = { id: number; name: string; type_id: number; location: string | null; status: string; power_supply: string }

// 清單的位置選單是虛擬捲動且不能輸入篩選，選項太後面會點不到；用固定且排序在最前的名稱，重複執行也不會越積越多
const ZONE_1 = '01-批次一區'
const ZONE_2 = '01-批次二區'

let seq = 0
const unique = () => `批次${Date.now()}${seq++}`

// 以 API 建立本案例獨有的設備
async function make(page: Page, name: string, type: string, fields: Record<string, unknown> = {}): Promise<Device> {
  return apiPost<Device>(page, '/api/devices', { name, type_id: await typeId(page, type), ...fields })
}

// 讀取資料庫目前的內容，確認有沒有真的寫入
async function read(page: Page, device: Device): Promise<Device> {
  return (await page.request.get(`/api/devices/${device.id}`)).json()
}

// 逐台點擊勾選框；已勾選的會取消
async function select(page: Page, ...devices: Device[]) {
  for (const d of devices) await page.getByRole('checkbox', { name: `選取 ${d.name}`, exact: true }).click()
}

const bar = (page: Page) => page.getByTestId('selection-bar')
const dialog = (page: Page) => page.getByRole('dialog').filter({ hasText: '批次更新' })
const previewRow = (page: Page, d: Device) => dialog(page).getByTestId('batch-preview').getByRole('listitem').filter({ hasText: d.name })
const openBatch = (page: Page) => bar(page).getByRole('button', { name: '批次更新' }).click()
// Naive 的原生單選鈕疊在自繪圓點下，點選項文字最接近實際操作
const choose = (page: Page, action: string) => dialog(page).locator('.n-radio', { hasText: action }).click()
const submitPreview = (page: Page) => dialog(page).getByRole('button', { name: /預覽$/ }).click()
const confirm = (page: Page) => dialog(page).getByRole('button', { name: /^確認更新/ })

// 開啟對話框並預覽把位置改成 value
async function previewLocation(page: Page, value: string) {
  await openBatch(page)
  await pick(page, dialog(page).getByTestId('batch-location'), value)
  await submitPreview(page)
}

test('改變篩選或離頁就清空選取，CSV 只含勾選的設備', async ({ page }) => {
  const run = unique()
  const a = await make(page, `${run}-A`, 'IoT', { location: ZONE_1 })
  const b = await make(page, `${run}-B`, 'IoT', { location: ZONE_1 })
  const c = await make(page, `${run}-C, "主"`, 'NAS', { location: ZONE_2, power_supply: 'mains' })
  await page.goto(`/devices?q=${run}`)
  await expect(bar(page)).toContainText('已選 0／3 台')
  for (const name of ['清空選取', '下載所選 CSV', '批次更新']) await expect(bar(page).getByRole('button', { name })).toBeDisabled()

  await select(page, a, b)
  await expect(bar(page)).toContainText('已選 2／3 台')
  await pick(page, page.locator('.filters .n-base-selection').filter({ hasText: '位置' }), ZONE_2)
  await expect(bar(page)).toContainText('已選 0／1 台')
  await select(page, c)
  const [file] = await Promise.all([page.waitForEvent('download'), bar(page).getByRole('button', { name: '下載所選 CSV' }).click()])
  expect(file.suggestedFilename()).toMatch(/^hearthindex-devices-\d{4}-\d{2}-\d{2}\.csv$/)
  expect(await readFile(await file.path(), 'utf8')).toBe(
    `\uFEFF設備 ID,名稱,類型,位置,狀態,供電方式\r\n${c.id},"${run}-C, ""主""",NAS,${ZONE_2},使用中,市電\r\n`,
  )

  // 全選只涵蓋目前結果；清空後離頁再回來也不保留
  await bar(page).getByRole('button', { name: '清空選取' }).click()
  await expect(bar(page)).toContainText('已選 0／1 台')
  await bar(page).getByRole('checkbox', { name: '全選目前結果' }).click()
  await expect(bar(page)).toContainText('已選 1／1 台')
  await page.getByRole('link', { name: c.name }).click()
  await expect(page).toHaveURL(`/devices/${c.id}`)
  await page.goBack()
  // 網址帶關鍵字時只還原關鍵字，因此回到三台
  await expect(bar(page)).toContainText('已選 0／3 台')
})

test('預覽後取消不寫入；確認後整批更新，依原條件重查並清空選取', async ({ page }) => {
  const run = unique()
  const a = await make(page, `${run}-A`, 'IoT', { location: `${run}舊` })
  const b = await make(page, `${run}-B`, 'IoT', { location: `${run}新` })
  const c = await make(page, `${run}-C`, 'IoT')
  await page.goto(`/devices?q=${run}`)
  await select(page, a, b)
  await previewLocation(page, `${run}新`)
  await expect(previewRow(page, a)).toContainText(`${run}舊`)
  await expect(previewRow(page, a)).toContainText('將變更')
  await expect(previewRow(page, b)).toContainText('不變')
  await expect(confirm(page)).toHaveText('確認更新 1 台')
  await dialog(page).getByRole('button', { name: '取消' }).click()
  await expect(dialog(page)).toBeHidden()
  await expect(bar(page)).toContainText('已選 2／3 台')
  expect((await read(page, a)).location).toBe(`${run}舊`)

  // 修改條件後先前的預覽失效，必須重新預覽才能確認
  await openBatch(page)
  await choose(page, '變更狀態')
  await pick(page, dialog(page).getByTestId('batch-status'), '已淘汰')
  await submitPreview(page)
  await expect(confirm(page)).toHaveText('確認更新 2 台')
  await choose(page, '清除位置')
  await expect(confirm(page)).toHaveCount(0)
  await submitPreview(page)
  await expect(previewRow(page, a)).toContainText('未設定')
  await choose(page, '變更狀態')
  await submitPreview(page)
  await confirm(page).click()

  // 已淘汰的設備依原條件（預設不列出）不再出現，關鍵字保留
  await expect(page.getByText('已更新 2 台設備')).toBeVisible()
  await expect(bar(page)).toContainText('已選 0／1 台')
  await expect(page.getByRole('link', { name: c.name })).toBeVisible()
  await expect(page.getByRole('textbox', { name: '搜尋設備' })).toHaveValue(run)
  for (const d of [a, b]) expect((await read(page, d)).status).toBe('retired')
  expect((await read(page, a)).location).toBe(`${run}舊`)
})

test('同時選取 NAS 與虛擬機指定 UPS：說明原因並阻止送出，移除虛擬機後可更新', async ({ page }) => {
  const run = unique()
  const ups = await make(page, `${run}-電源`, 'UPS')
  const nas = await make(page, `${run}-NAS`, 'NAS')
  const vm = await make(page, `${run}-VM`, '虛擬機')
  await page.goto(`/devices?q=${run}`)
  await select(page, nas, vm)
  await openBatch(page)
  await choose(page, '指定 UPS')
  await pick(page, dialog(page).getByTestId('batch-ups'), ups.name)
  await submitPreview(page)
  await expect(previewRow(page, vm)).toContainText('供電跟隨宿主')
  await expect(confirm(page)).toBeDisabled()
  await dialog(page).getByRole('button', { name: '取消' }).click()
  expect((await read(page, nas)).power_supply).toBe('unknown')

  await select(page, vm)
  await openBatch(page)
  await choose(page, '指定 UPS')
  await pick(page, dialog(page).getByTestId('batch-ups'), ups.name)
  await submitPreview(page)
  await confirm(page).click()
  await expect(bar(page)).toContainText('已選 0／3 台')
  expect(await read(page, nas)).toMatchObject({ power_supply: 'ups', power_source: { id: ups.id } })
})

test('預覽後有變動：整批不寫入並指出設備，重新預覽後才能送出', async ({ page }) => {
  const run = unique()
  const a = await make(page, `${run}-A`, 'IoT', { location: `${run}舊` })
  const b = await make(page, `${run}-B`, 'IoT', { location: `${run}新` })
  await page.goto(`/devices?q=${run}`)
  await select(page, a, b)
  await previewLocation(page, `${run}新`)
  await expect(confirm(page)).toBeEnabled()
  await page.request.put(`/api/devices/${b.id}`, { data: { name: b.name, type_id: b.type_id, location: `${run}他處` } })
  await confirm(page).click()
  await expect(dialog(page).getByRole('alert')).toContainText(b.name)
  await expect(confirm(page)).toHaveCount(0)
  expect((await read(page, a)).location).toBe(`${run}舊`)

  await dialog(page).getByRole('button', { name: '重新預覽' }).click()
  await expect(previewRow(page, b)).toContainText(`${run}他處`)

  // 其中一台被刪除：同樣整批不寫入；取消後清單重查，已刪除的設備不再算入選取
  await page.request.delete(`/api/devices/${b.id}`)
  await confirm(page).click()
  await expect(dialog(page).getByRole('alert')).toContainText('已不存在')
  // 後端已查不到名稱，要用勾選時的名稱指出是哪一台
  await expect(dialog(page).getByRole('alert')).toContainText(b.name)
  await submitPreview(page)
  await expect(previewRow(page, b)).toContainText('設備已不存在')
  await expect(confirm(page)).toBeDisabled()
  await dialog(page).getByRole('button', { name: '取消' }).click()
  await expect(bar(page)).toContainText('已選 1／1 台')
  expect((await read(page, a)).location).toBe(`${run}舊`)
})

test('確認時斷線：提示結果不明並要求重新預覽，關閉後清單顯示實際內容', async ({ page }) => {
  const run = unique()
  const a = await make(page, `${run}-A`, 'IoT', { location: `${run}舊` })
  await make(page, `${run}-B`, 'IoT', { location: `${run}新` })
  await page.goto(`/devices?q=${run}`)
  await select(page, a)
  // 預覽時斷線
  await page.route('**/batch/preview', (route) => route.abort(), { times: 1 })
  await previewLocation(page, `${run}新`)
  await expect(dialog(page).getByRole('alert')).toContainText('無法連線到伺服器')
  await submitPreview(page)
  await expect(confirm(page)).toBeEnabled()
  // 後端已寫入，但回應沒有送達
  await page.route('**/batch/apply', async (route) => {
    await route.fetch()
    await route.abort()
  })
  await confirm(page).click()
  await expect(dialog(page).getByRole('alert')).toContainText('無法確認是否已寫入')
  await expect(confirm(page)).toHaveCount(0)
  await dialog(page).getByRole('button', { name: '重新預覽' }).click()
  await expect(previewRow(page, a)).toContainText('不變')
  await dialog(page).getByRole('button', { name: '取消' }).click()
  await expect(page.getByTestId('device-table').locator('tbody tr', { hasText: a.name })).toContainText(`${run}新`)
})

test('開啟後清單才查詢完成，批次對象仍是開啟當下選取的設備', async ({ page }) => {
  const run = unique()
  const a = await make(page, `${run}-A`, 'IoT', { location: ZONE_1 })
  const b = await make(page, `${run}-B`, 'IoT', { location: ZONE_2 })
  await page.goto(`/devices?q=${run}`)
  await expect(bar(page)).toContainText('已選 0／2 台')
  let release = () => {}
  const held = new Promise<void>((resolve) => (release = resolve))
  await page.route(/\/api\/devices\?.*location=/, async (route) => {
    await held
    await route.continue()
  })
  await pick(page, page.locator('.filters .n-base-selection').filter({ hasText: '位置' }), ZONE_2)
  await select(page, a, b)
  await openBatch(page)
  await choose(page, '清除位置')
  await submitPreview(page)
  await expect(confirm(page)).toHaveText('確認更新 2 台')
  release()
  await expect(page.getByTestId('device-table').locator('tbody tr')).toHaveCount(1)
  await expect(dialog(page)).toContainText('批次更新 2 台設備')
  await confirm(page).click()
  await expect(page.getByText('已更新 2 台設備')).toBeVisible()
  for (const d of [a, b]) expect((await read(page, d)).location).toBeNull()
})

test('只用鍵盤操作時，焦點依序移到預覽結果、重新預覽與選取列', async ({ page }) => {
  const run = unique()
  const a = await make(page, `${run}-A`, 'IoT', { location: `${run}舊` })
  await page.goto(`/devices?q=${run}`)
  await select(page, a)
  await openBatch(page)
  await choose(page, '清除位置')
  await dialog(page).getByRole('button', { name: '預覽' }).press('Enter')
  await expect(dialog(page).getByTestId('batch-preview')).toBeFocused()
  await page.request.put(`/api/devices/${a.id}`, { data: { name: a.name, type_id: a.type_id, location: `${run}他處` } })
  await confirm(page).press('Enter')
  const again = dialog(page).getByRole('button', { name: '重新預覽' })
  await expect(again).toBeFocused()
  await again.press('Enter')
  await expect(dialog(page).getByTestId('batch-preview')).toBeFocused()
  await confirm(page).press('Enter')
  await expect(dialog(page)).toBeHidden()
  await expect(bar(page).getByRole('checkbox', { name: '全選目前結果' })).toBeFocused()
})

for (const theme of ['light', 'dark'] as const) {
  test(`360px ${theme === 'dark' ? '深色' : '淺色'}：卡片可用鍵盤勾選，選取列與預覽不溢出`, async ({ page }) => {
    const run = unique()
    const a = await make(page, `${run}-${'很長的設備名稱'.repeat(6)}`, 'NAS', { location: '長位置名稱'.repeat(10) })
    const vm = await make(page, `${run}-VM`, '虛擬機')
    const ups = await make(page, `${run}-電源`, 'UPS')
    await page.evaluate((t) => localStorage.setItem('hearthindex.appearance', t), theme)
    await page.setViewportSize({ width: 360, height: 800 })
    await page.goto(`/devices?q=${run}`)
    for (const d of [a, vm]) {
      const box = page.getByRole('checkbox', { name: `選取 ${d.name}`, exact: true })
      const size = await box.boundingBox()
      expect(Math.min(size!.width, size!.height)).toBeGreaterThanOrEqual(44)
      await box.focus()
      await page.keyboard.press('Space')
      await expect(box).toBeChecked()
    }
    const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    expect(await overflow()).toBe(0)
    await openBatch(page)
    await choose(page, '指定 UPS')
    await pick(page, dialog(page).getByTestId('batch-ups'), ups.name)
    await submitPreview(page)
    await expect(previewRow(page, a)).toBeVisible()
    expect(await overflow()).toBe(0)
    expect(await dialog(page).evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0)
    await page.keyboard.press('Escape')
    await expect(dialog(page)).toBeHidden()
  })
}
