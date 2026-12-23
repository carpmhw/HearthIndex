import { expect, test } from '@playwright/test'
import { ADMIN, usesFixtures } from './helpers'

test('首次設定 → 登出 → 登入', async ({ page }) => {
  // 必須在第一次導覽前跳過：外部部署若還沒初始化，這個案例會在上面留下已知密碼的管理員
  test.skip(!usesFixtures, '首次設定只在本機空庫執行，不替外部網址建立管理員')
  await page.goto('/devices')
  await expect(page).toHaveURL(/\/setup$/)
  await page.fill('input[name=username]', ADMIN.username)
  await page.fill('input[name=password]', 'short')
  await page.fill('input[name=confirm]', 'short')
  await page.getByRole('button', { name: '建立帳號' }).click()
  // 密碼規則錯誤顯示在密碼欄位下方
  await expect(page.locator('.n-form-item', { has: page.locator('input[name=password]') })).toContainText('至少需要 12 個字元')

  await page.fill('input[name=password]', ADMIN.password)
  await page.fill('input[name=confirm]', 'different password')
  await page.getByRole('button', { name: '建立帳號' }).click()
  await expect(page.locator('.n-form-item', { has: page.locator('input[name=confirm]') })).toContainText('兩次輸入的密碼不一致')

  await page.fill('input[name=password]', ADMIN.password)
  await page.fill('input[name=confirm]', ADMIN.password)
  await page.getByRole('button', { name: '建立帳號' }).click()
  await expect(page).toHaveURL('/')
  await expect(page.getByRole('heading', { name: '首頁' })).toBeVisible()

  await page.getByRole('button', { name: '登出' }).click()
  await expect(page).toHaveURL(/\/login$/)
  await page.goto('/devices')
  await expect(page).toHaveURL(/\/login\?next=/)

  await page.fill('input[name=username]', ADMIN.username)
  await page.fill('input[name=password]', 'wrong password!!')
  await page.getByRole('button', { name: '登入' }).click()
  await expect(page.getByRole('alert')).toHaveText('帳號或密碼錯誤')

  await page.fill('input[name=password]', ADMIN.password)
  await page.getByRole('button', { name: '登入' }).click()
  await expect(page).toHaveURL('/devices')
})
