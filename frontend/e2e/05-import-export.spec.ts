import { expect, test } from '@playwright/test'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { login, pick } from './helpers'

const sample = path.join(path.dirname(fileURLToPath(import.meta.url)), '../../backend/tests/fixtures/sample.xlsx')

test.beforeEach(({ page }) => login(page))

test('匯入 Excel：指定類型後匯入', async ({ page }) => {
  await page.goto('/import')
  await page.getByTestId('xlsx-input').setInputFiles(sample)
  const deviceSheet = page.getByTestId('sheet-設備')
  await pick(page, deviceSheet.locator('.n-base-selection').first(), '路由器')
  await page.getByRole('button', { name: '產生預覽' }).click()

  const table = page.getByTestId('preview-table')
  await expect(table).toContainText('MAC 與「IoT」第 2 列重複')
  // 04-network 測試的手機已取得 .50，與檔案中手機 A 的保留 IP 衝突
  await expect(table).toContainText('IP 已存在：測試手機')
  await expect(page.getByText('將匯入 6 列、略過 2 列')).toBeVisible()
  // 購買日依精確度只顯示到確定的程度，不顯示補上的日期與「（日）」這類容易誤讀為星期的標籤
  await expect(table).toContainText('2023 年 3 月 5 日')
  await expect(table).toContainText('2022 年 8 月')
  await expect(table).not.toContainText('（日）')
  await expect(table).not.toContainText('2022-08-01')

  // 表頭全選只作用於檢查通過的列：全選時點一下全不選，部分勾選時點一下全選
  const selectAll = page.getByRole('checkbox', { name: '全選檢查通過的列' })
  await expect(selectAll).toHaveAttribute('aria-checked', 'true')
  await selectAll.click()
  await expect(page.getByText('將匯入 0 列、略過 8 列')).toBeVisible()
  await page.getByRole('checkbox', { name: '匯入 客廳電視' }).click()
  await expect(selectAll).toHaveAttribute('aria-checked', 'mixed')
  await selectAll.click()
  await expect(page.getByText('將匯入 6 列、略過 2 列')).toBeVisible()

  await page.getByRole('button', { name: '確認匯入' }).click()
  await expect(page.getByTestId('import-result')).toContainText('已匯入 6、略過 2')

  await page.goto('/devices')
  await expect(page.getByTestId('device-table')).toContainText('客廳電視')
})

test('匯出 JSON 與 CSV', async ({ page }) => {
  await page.goto('/export')
  const [json] = await Promise.all([page.waitForEvent('download'), page.getByTestId('export-json').click()])
  expect(json.suggestedFilename()).toMatch(/^hearthindex-.*\.json$/)
  const [csv] = await Promise.all([page.waitForEvent('download'), page.getByTestId('export-csv').click()])
  expect(csv.suggestedFilename()).toMatch(/^hearthindex-.*\.zip$/)
})
