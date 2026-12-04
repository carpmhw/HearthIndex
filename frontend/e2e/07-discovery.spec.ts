import { expect, test } from '@playwright/test'
import { login, pick, setScanResult, usesFixtures } from './helpers'

test.skip(!usesFixtures, '需要測試用掃描器')
test.beforeEach(({ page }) => login(page))

const PLUG = '3C:22:FB:00:11:22'
const GUEST = 'DA:A1:19:77:77:77'
const NAS_NIC = '00:11:32:00:00:99'

test('立即掃描：已登記設備上線、未登記設備進入待確認', async ({ page }) => {
  await setScanResult([
    { ip: '192.168.50.50', mac: 'DA:A1:19:00:00:99' },
    { ip: '192.168.50.201', mac: PLUG },
    { ip: '192.168.50.202', mac: GUEST },
    { ip: '192.168.50.12', mac: NAS_NIC },
  ])
  await page.goto('/scan')
  await page.getByTestId('scan-now').click()
  await expect(page.locator('.n-message')).toContainText('找到 4 台，其中 3 台是新設備')
  await expect(page.getByTestId('scan-runs')).toContainText('手動')

  await page.goto('/devices')
  await page.getByLabel('搜尋設備').fill('測試手機')
  await page.getByRole('link', { name: '測試手機' }).click()
  await expect(page.getByTestId('device-presence')).toHaveText('在線')

  await page.goto('/')
  await expect(page.getByTestId('discovered-count')).toHaveText('3')
})

test('待確認設備：登記、綁定、忽略', async ({ page }) => {
  await page.goto('/discovered')
  const list = page.getByTestId('discovered-list')
  await expect(list.locator('li')).toHaveCount(3)

  const plug = list.locator('li', { hasText: PLUG })
  await plug.getByRole('button', { name: '登記為新設備' }).click()
  await page.fill('input[name=register-name]', '書房插座')
  await pick(page, page.getByTestId('register-type').locator('.n-base-selection'), 'IoT')
  await page.getByRole('button', { name: '登記設備' }).click()
  await expect(page.locator('.n-message')).toContainText('已登記「書房插座」')

  const nas = list.locator('li', { hasText: NAS_NIC })
  await nas.getByRole('button', { name: '綁到既有設備' }).click()
  await pick(page, page.getByTestId('bind-device').locator('.n-base-selection'), 'NAS-1（NAS）')
  await page.getByRole('button', { name: '綁定', exact: true }).click()
  await expect(page.locator('.n-message', { hasText: '已綁定' })).toBeVisible()

  const guest = list.locator('li', { hasText: GUEST })
  await expect(guest).toContainText('私人隨機 MAC')
  await guest.getByRole('button', { name: '忽略' }).click()
  await expect(page.getByText('目前沒有待確認的設備。')).toBeVisible()

  await page.locator('.n-radio-button', { hasText: '已忽略' }).click()
  await expect(page.getByTestId('discovered-list')).toContainText(GUEST)
  await page.locator('.n-radio-button', { hasText: '已綁定' }).click()
  await expect(page.getByTestId('discovered-list')).toContainText('書房插座')
  await expect(page.getByTestId('discovered-list')).toContainText('NAS-1')
})

test('通知：測試發送並出現在紀錄', async ({ page }) => {
  await page.goto('/notifications')
  await page.getByTestId('send-test').click()
  await expect(page.locator('.n-message')).toContainText('已發送測試通知')
  const log = page.getByTestId('notification-log')
  await expect(log.locator('li').first()).toContainText('HearthIndex 測試通知')
  await expect(log.locator('li').first()).toContainText('已發送')
})
