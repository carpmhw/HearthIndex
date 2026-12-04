import { expect, test } from '@playwright/test'
import { ADMIN } from './helpers'

test('首次設定 → 登出 → 登入', async ({ page }) => {
  await page.goto('/devices')
  await expect(page).toHaveURL(/\/setup$/)
  await page.fill('input[name=username]', ADMIN.username)
  await page.fill('input[name=password]', 'short')
  await page.fill('input[name=confirm]', 'short')
  await page.getByRole('button', { name: '建立帳號' }).click()
  await expect(page.getByRole('alert')).toContainText('12')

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
