import createClient, { type Middleware } from 'openapi-fetch'
import type { components, paths } from './schema'

export type Schemas = components['schemas']

// 後端錯誤格式 {detail: {code, message, field, conflicts}}；422 驗證錯誤則是 FastAPI 預設的陣列格式。
export class ApiError extends Error {
  status: number
  code: string
  field: string | null
  conflicts: Record<string, unknown>[]

  constructor(status: number, code: string, message: string, field: string | null, conflicts: Record<string, unknown>[]) {
    super(message)
    this.status = status
    this.code = code
    this.field = field
    this.conflicts = conflicts
  }
}

type ValidationItem = { loc: (string | number)[]; msg: string }
type ErrorBody = {
  detail?:
    | string
    | ValidationItem[]
    | { code: string; message: string; field: string | null; conflicts: Record<string, unknown>[] }
}

let unauthorizedHandler: () => void = () => {}

// 由路由模組註冊 401 時的處理（導向登入頁），避免 client 與 router 互相 import。
export function onUnauthorized(handler: () => void): void {
  unauthorizedHandler = handler
}

// session 失效時（非認證端點回 401）統一交給註冊的處理函數。
const authMiddleware: Middleware = {
  onResponse({ request, response }) {
    if (response.status === 401 && !new URL(request.url).pathname.startsWith('/api/auth/')) {
      unauthorizedHandler()
    }
  },
}

export const api = createClient<paths>({ baseUrl: '', credentials: 'same-origin' })
api.use(authMiddleware)

// 把各種錯誤主體轉成 ApiError；pydantic 驗證錯誤取第一筆並把 loc 轉成欄位名稱（例：attributes.bay_count）。
export function toApiError(status: number, body: unknown): ApiError {
  const detail = (body as ErrorBody | undefined)?.detail
  if (Array.isArray(detail)) {
    const first = detail[0]
    const field = first ? first.loc.filter((p) => p !== 'body').join('.') : null
    return new ApiError(status, 'validation_error', first ? `欄位格式不正確：${first.msg}` : '資料格式不正確', field || null, [])
  }
  if (detail && typeof detail === 'object') {
    return new ApiError(status, detail.code, detail.message, detail.field, detail.conflicts)
  }
  return new ApiError(status, 'http_error', typeof detail === 'string' ? detail : `請求失敗（${status}）`, null, [])
}

// openapi-fetch 回傳 {data, error}；失敗時丟出 ApiError，讓呼叫端在事件處理的邊界統一顯示訊息。
export async function unwrap<T>(request: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  const { data, error, response } = await request
  if (!response.ok) {
    throw toApiError(response.status, error)
  }
  return data as T
}
