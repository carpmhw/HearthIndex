import { expect, test, type Page } from '@playwright/test'
import { apiPost, login, pick, typeId } from './helpers'

// 設備表單：依用途分組、手機收合低頻區、錯誤定位與手機儲存列。
// 本檔設備名稱都以「表單-」開頭；表單-1～表單-3 是 NAS（有專屬欄位），用來測逐台編輯。
const ids: Record<string, number> = {}

test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage()
  await login(page)
  // 測試失敗後 Playwright 會重跑 beforeAll，已建立的設備直接沿用
  const existing = (await (await page.request.get('/api/devices?q=表單-&include_inactive=true')).json()) as { id: number; name: string }[]
  for (const name of ['表單-1', '表單-2', '表單-3']) {
    ids[name] = existing.find((d) => d.name === name)?.id ?? (await apiPost(page, '/api/devices', { name, type_id: await typeId(page, 'NAS') })).id
  }
  await page.close()
})

test.beforeEach(({ page }) => login(page))

function group(page: Page, name: string | RegExp) {
  return page.getByRole('region', { name })
}

// 手機上可收合分組的標題按鈕
function toggle(page: Page, name: string | RegExp) {
  return group(page, name).getByRole('button', { name, expanded: undefined }).first()
}

// 以關鍵字「表單-」篩選清單，讓編輯頁有逐台順序（表單-1、表單-2、表單-3）
async function filterList(page: Page) {
  await page.goto('/devices')
  await page.getByRole('textbox', { name: '搜尋設備' }).fill('表單-')
  // 等篩選後的查詢完成（只剩 3 台），清單保存的逐台順序才是篩選結果
  await expect(page.getByTestId('device-cards').locator('li').or(page.getByTestId('device-table').locator('tbody tr'))).toHaveCount(3)
}

test.describe('分組與既有規則', () => {
  test('新增與編輯使用相同五組欄位', async ({ page }) => {
    for (const path of ['/devices/new', `/devices/${ids['表單-1']}/edit`]) {
      await page.goto(path)
      await expect(page.locator('input[name=name]')).toBeVisible()
      const basic = group(page, '基本資料')
      await expect(basic.getByRole('textbox', { name: '名稱' })).toBeVisible()
      await expect(basic.getByLabel('類型', { exact: true }).first()).toBeVisible()
      await expect(basic.getByRole('radiogroup', { name: '資料可信度' })).toBeVisible()
      await expect(basic.getByTestId('location-select')).toBeVisible()
      await expect(basic.getByRole('textbox', { name: '型號' })).toBeVisible()
      await expect(basic.getByRole('textbox', { name: '序號' })).toBeVisible()
      await expect(basic.getByTestId('icon-current')).toBeVisible()
      const install = group(page, '安裝與供電')
      await expect(install.getByTestId('installed-in-select')).toBeVisible()
      await expect(install.getByRole('radiogroup', { name: '供電方式' })).toBeVisible()
      await expect(group(page, '購買與保固').getByRole('radiogroup', { name: '購買日精確度' })).toBeVisible()
      await expect(group(page, '其他資訊').getByRole('textbox', { name: '備註' })).toBeVisible()
    }
    // 編輯 NAS 時才有類型專屬欄位
    await expect(group(page, /NAS 專屬欄位/)).toBeVisible()
  })

  test('必填、可信度、圖示、類型屬性與 UPS 相依規則不變', async ({ page }) => {
    await page.goto('/devices/new')
    // 只有名稱與類型必填（NAS 的專屬欄位都不是必填）
    await pick(page, page.getByTestId('type-select'), 'NAS')
    await expect(page.locator('.n-form-item-label__asterisk')).toHaveCount(2)
    await page.getByRole('button', { name: '新增設備' }).click()
    await expect(page.getByRole('textbox', { name: '名稱' })).toHaveAttribute('aria-invalid', 'true')

    await page.getByRole('textbox', { name: '名稱' }).fill('表單測試新增')
    await group(page, '基本資料').getByRole('radiogroup', { name: '資料可信度' }).getByText('已確認', { exact: true }).click()
    await page.getByRole('button', { name: '變更圖示' }).click()
    await page.locator('[data-icon-choice="server"]').click()
    const install = group(page, '安裝與供電')
    await install.getByText('UPS', { exact: true }).click()
    await expect(page.getByTestId('power-source-select')).toBeVisible()
    await install.getByText('市電', { exact: true }).click()
    await expect(page.getByTestId('power-source-select')).toHaveCount(0)
    await group(page, /NAS 專屬欄位/).getByRole('textbox', { name: 'RAID 類型' }).fill('RAID 1')
    await page.getByRole('button', { name: '新增設備' }).click()
    await expect(page.getByRole('heading', { name: '表單測試新增' })).toBeVisible()
    const saved = (await (await page.request.get(page.url().replace('/devices/', '/api/devices/'))).json()) as Record<string, unknown>
    expect(saved.confidence).toBe('confirmed')
    expect(saved.icon_override).toBe('server')
    expect(saved.power_supply).toBe('mains')
    expect((saved.attributes as Record<string, unknown>).raid_type).toBe('RAID 1')
  })
})

test.describe('手機收合與錯誤定位', () => {
  test.beforeEach(({ page }) => page.setViewportSize({ width: 360, height: 760 }))

  test('預設展開基本資料與安裝供電，收合低頻區；收合後儲存的值可還原', async ({ page }) => {
    await page.goto(`/devices/${ids['表單-1']}/edit`)
    for (const name of ['購買與保固', /NAS 專屬欄位/, '其他資訊']) {
      await expect(toggle(page, name)).toHaveAttribute('aria-expanded', 'false')
    }
    await expect(page.getByRole('textbox', { name: '備註' })).toBeHidden()
    await expect(page.getByRole('textbox', { name: '型號' })).toBeVisible()
    await expect(group(page, '安裝與供電').getByTestId('installed-in-select')).toBeVisible()

    await toggle(page, '購買與保固').click()
    await group(page, '購買與保固').getByText('年', { exact: true }).click()
    const date = group(page, '購買與保固').getByRole('textbox', { name: '購買日', exact: true })
    await date.fill('2020')
    await date.press('Enter')
    await toggle(page, '其他資訊').click()
    await page.getByRole('textbox', { name: '備註' }).fill('表單手機備註')
    await toggle(page, '購買與保固').click()
    await toggle(page, '其他資訊').click()
    await expect(page.getByRole('textbox', { name: '備註' })).toBeHidden()
    await page.getByRole('button', { name: '儲存', exact: true }).click()
    await expect(page).toHaveURL(`/devices/${ids['表單-1']}`)

    await page.goto(`/devices/${ids['表單-1']}/edit`)
    await toggle(page, '購買與保固').click()
    await toggle(page, '其他資訊').click()
    await expect(page.getByRole('textbox', { name: '備註' })).toHaveValue('表單手機備註')
    await expect(group(page, '購買與保固').getByRole('textbox', { name: '購買日', exact: true })).toHaveValue('2020')
  })

  test('錯誤在收合區時自動展開並聚焦，保留其他輸入且不換頁', async ({ page }) => {
    await page.goto(`/devices/${ids['表單-2']}/edit`)
    await page.getByRole('textbox', { name: '型號' }).fill('表單-型號未存')
    await toggle(page, '購買與保固').click()
    await group(page, '購買與保固').getByText('月', { exact: true }).click()
    await toggle(page, '購買與保固').click()
    await page.getByRole('button', { name: '儲存', exact: true }).click()

    await expect(toggle(page, '購買與保固')).toHaveAttribute('aria-expanded', 'true')
    const date = group(page, '購買與保固').getByRole('textbox', { name: '購買日', exact: true })
    await expect(date).toBeFocused()
    await expect(date).toHaveAttribute('aria-invalid', 'true')
    await expect(page).toHaveURL(`/devices/${ids['表單-2']}/edit`)
    await expect(page.getByRole('textbox', { name: '型號' })).toHaveValue('表單-型號未存')
  })
})

test.describe('手機儲存列', () => {
  test.beforeEach(({ page }) => page.setViewportSize({ width: 360, height: 640 }))

  function saveBar(page: Page) {
    return page.getByTestId('form-actions')
  }

  test('捲動時儲存列可達，不遮擋底部備註與焦點', async ({ page }) => {
    await filterList(page)
    await page.goto(`/devices/${ids['表單-2']}/edit`)
    await expect(page.locator('input[name=name]')).toHaveValue('表單-2')
    // 表單開頭時儲存列就在視窗內
    const bar = await saveBar(page).boundingBox()
    expect(bar!.y + bar!.height).toBeLessThanOrEqual(640 + 1)
    await expect(saveBar(page).getByRole('button', { name: '儲存並編輯下一台' })).toBeEnabled()

    await toggle(page, '其他資訊').click()
    const notes = page.getByRole('textbox', { name: '備註' })
    await notes.focus()
    await notes.fill('表單底部備註')
    const notesBox = (await notes.boundingBox())!
    const barBox = (await saveBar(page).boundingBox())!
    expect(notesBox.y + notesBox.height).toBeLessThanOrEqual(barBox.y + 1)
  })

  test('儲存中停用、失敗留在原台；成功切到下一台並重設，最後一台停用下一台', async ({ page }) => {
    await filterList(page)
    await page.goto(`/devices/${ids['表單-1']}/edit`)
    const next = saveBar(page).getByRole('button', { name: '儲存並編輯下一台' })

    // 失敗：伺服器回錯誤時留在原台
    await page.route('**/api/devices/*', (route) =>
      route.request().method() === 'PUT'
        ? route.fulfill({ status: 500, json: { detail: { code: 'boom', message: '伺服器錯誤', field: null, conflicts: [] } } })
        : route.continue(),
    )
    await next.click()
    await expect(page.locator('.n-message')).toContainText('伺服器錯誤')
    await expect(page).toHaveURL(`/devices/${ids['表單-1']}/edit`)
    await page.unroute('**/api/devices/*')

    // 儲存中：延遲回應期間按鈕停用
    let release: () => void = () => {}
    const gate = new Promise<void>((r) => (release = r))
    await page.route('**/api/devices/*', async (route) => {
      if (route.request().method() === 'PUT') await gate
      await route.continue()
    })
    await toggle(page, '其他資訊').click()
    await next.click()
    await expect(next).toHaveClass(/n-button--(loading|disabled)/)
    // 載入中的按鈕名稱會多出載入圖示，改以 submit 按鈕定位
    await expect(saveBar(page).locator('button[type="submit"]')).toHaveClass(/n-button--(loading|disabled)/)
    release()
    await expect(page).toHaveURL(`/devices/${ids['表單-2']}/edit`)
    await page.unroute('**/api/devices/*')

    // 換到下一台：資料、錯誤與展開狀態都重設
    await expect(page.locator('input[name=name]')).toHaveValue('表單-2')
    await expect(toggle(page, '其他資訊')).toHaveAttribute('aria-expanded', 'false')
    await expect(page.locator('[aria-invalid="true"]')).toHaveCount(0)

    await page.goto(`/devices/${ids['表單-3']}/edit`)
    await expect(saveBar(page).getByRole('button', { name: '儲存並編輯下一台' })).toBeDisabled()

    // 取消沿用原本的返回上一頁（上一頁是表單-2 的編輯頁）
    await saveBar(page).getByRole('button', { name: '取消' }).click()
    await expect(page).toHaveURL(`/devices/${ids['表單-2']}/edit`)
  })
})
