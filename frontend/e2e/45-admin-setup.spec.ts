import { createServer } from 'node:http'
import type { AddressInfo } from 'node:net'
import { expect, test } from '@playwright/test'
import { ADMIN, ensureAdmin } from './helpers'

// 測試前置的建帳規則。以本機的假後端回應，不碰本套件共用的資料庫，也不會連到真正的外部部署。
const CASES = [
  { name: '本機空庫：建立一次管理員', external: false, setupRequired: true, setups: [ADMIN], error: null },
  { name: '本機已有管理員：不重複建立', external: false, setupRequired: false, setups: [], error: null },
  { name: '外部網址尚未設定：回報錯誤且不建帳', external: true, setupRequired: true, setups: [], error: /不會自動建立管理員/ },
  { name: '外部網址已有管理員：直接沿用', external: true, setupRequired: false, setups: [], error: null },
]

// 外部與否由環境變數決定，與實際執行時相同；每個案例後還原，不影響同一個 worker 的其他測試。
const originalBaseUrl = process.env.E2E_BASE_URL
test.afterEach(() => {
  if (originalBaseUrl === undefined) delete process.env.E2E_BASE_URL
  else process.env.E2E_BASE_URL = originalBaseUrl
})

for (const c of CASES) {
  test(c.name, async ({ playwright }) => {
    const setups: unknown[] = []
    const server = createServer(async (req, res) => {
      if (req.method === 'POST' && req.url === '/api/auth/setup') {
        let body = ''
        for await (const chunk of req) body += chunk
        setups.push(JSON.parse(body))
        res.statusCode = 201
      }
      res.setHeader('Content-Type', 'application/json')
      res.end(JSON.stringify({ setup_required: c.setupRequired, authenticated: false, username: null }))
    })
    await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve))
    const baseURL = `http://127.0.0.1:${(server.address() as AddressInfo).port}`
    if (c.external) process.env.E2E_BASE_URL = baseURL
    else delete process.env.E2E_BASE_URL
    const request = await playwright.request.newContext({ baseURL })
    const result = ensureAdmin(request)
    if (c.error) await expect(result).rejects.toThrow(c.error)
    else await result
    expect(setups).toEqual(c.setups)
    await request.dispose()
    server.close()
  })
}
