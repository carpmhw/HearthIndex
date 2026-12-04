import { reactive } from 'vue'
import { api, unwrap } from './api/client'

// 登入狀態是全站唯一需要共享的狀態，用一個 reactive 物件即可，不另外引入狀態管理套件。
export const session = reactive({
  loaded: false,
  setupRequired: false,
  authenticated: false,
  username: null as string | null,
})

// 向後端查詢目前狀態並更新；路由守衛在第一次導覽與登入狀態改變後呼叫。
export async function refreshSession(): Promise<void> {
  const status = await unwrap(api.GET('/api/auth/status'))
  session.setupRequired = status.setup_required
  session.authenticated = status.authenticated
  session.username = status.username ?? null
  session.loaded = true
}

// 登出後清除本地狀態；後端即使 session 已失效也回 204。
export async function logout(): Promise<void> {
  await unwrap(api.POST('/api/auth/logout'))
  session.authenticated = false
  session.username = null
}
