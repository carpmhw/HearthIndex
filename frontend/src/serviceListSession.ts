import type { Schemas } from './api/client'
import type { Neighbors, SessionStorageLike } from './deviceListSession'

// 服務清單的篩選條件與最近一次成功查詢的結果順序，只在本次瀏覽分頁保留（sessionStorage）：
// 用 localStorage 會讓另一個分頁的篩選互相污染；關閉分頁後恢復預設，避免忘了還套著篩選。
// 檢視方式（卡片／列表）另存一個鍵：它不是查詢條件，切換時不重查，清除篩選也不重設；
// 舊版分頁狀態沒有這個鍵，一律回到預設的卡片。
// 三份資料都帶版本號。第 2 版以「可達網路」與「連線方式」取代舊的手填對外方式：
// 讀到第 1 版時保留仍有效的關鍵字、主機與部署方式，丟掉過時的對外方式；更舊或未知的版本整份忽略。
export const SERVICE_FILTERS_KEY = 'hearthindex.serviceList.filters'
export const SERVICE_SEQUENCE_KEY = 'hearthindex.serviceList.sequence'
export const SERVICE_VIEW_KEY = 'hearthindex.serviceList.view'
const VERSION = 2
const LEGACY_VERSION = 1

type Service = Schemas['ServiceOut']

export type ServiceScope = 'unset' | 'internal' | 'external' | 'both'
export type ServiceVia = 'direct' | 'nginx' | 'tunnel'
export type ServiceListView = 'cards' | 'list'

export type ServiceListFilters = {
  q: string
  host_device_id: number | null
  deploy_method: Service['deploy_method'] | null
  scope: ServiceScope | null
  via: ServiceVia | null
}

export const DEFAULT_SERVICE_FILTERS: ServiceListFilters = { q: '', host_device_id: null, deploy_method: null, scope: null, via: null }

const DEPLOY_METHODS: Service['deploy_method'][] = ['docker', 'system']
const SCOPES: ServiceScope[] = ['unset', 'internal', 'external', 'both']
const VIAS: ServiceVia[] = ['direct', 'nginx', 'tunnel']

export type ServiceListSession = {
  loadFilters(): ServiceListFilters
  saveFilters(filters: ServiceListFilters): void
  clear(): void
  saveSequence(ids: number[]): void
  removeFromSequence(id: number): void
  neighbors(id: number): Neighbors | null
  loadView(): ServiceListView
  saveView(view: ServiceListView): void
}

// sessionStorage 是不可信資料的邊界：存取失敗（停用、隱私模式）或內容損壞都視為沒有紀錄，
// 只在這裡捕捉例外並逐欄檢查，頁面拿到的一律是已確定型別的值。
export function createServiceListSession(storage: SessionStorageLike | null): ServiceListSession {
  // 讀取並檢查版本；accept 列出可接受的版本號（篩選條件可升級第 1 版，順序只接受目前版本）
  function read(key: string, accept: number[] = [VERSION]): Record<string, unknown> | null {
    try {
      const raw = storage?.getItem(key)
      const value: unknown = raw ? JSON.parse(raw) : null
      return typeof value === 'object' && value !== null && accept.includes((value as Record<string, unknown>).v as number) ? (value as Record<string, unknown>) : null
    } catch {
      return null
    }
  }

  function write(key: string, value: object): void {
    try {
      storage?.setItem(key, JSON.stringify({ v: VERSION, ...value }))
    } catch {
      // 無法保存只代表下次不會還原，不影響目前操作
    }
  }

  function readSequence(): number[] | null {
    const ids = read(SERVICE_SEQUENCE_KEY)?.ids
    return Array.isArray(ids) && ids.every((v) => Number.isInteger(v)) ? (ids as number[]) : null
  }

  return {
    // 不符的欄位各自退回預設，其餘仍還原，避免一個壞欄位讓整組條件消失或讓查詢失敗
    loadFilters() {
      const r = read(SERVICE_FILTERS_KEY, [VERSION, LEGACY_VERSION])
      if (!r) return { ...DEFAULT_SERVICE_FILTERS }
      const current = r.v === VERSION
      return {
        q: typeof r.q === 'string' ? r.q : '',
        host_device_id: Number.isInteger(r.host_device_id) ? (r.host_device_id as number) : null,
        deploy_method: DEPLOY_METHODS.includes(r.deploy_method as Service['deploy_method']) ? (r.deploy_method as Service['deploy_method']) : null,
        scope: current && SCOPES.includes(r.scope as ServiceScope) ? (r.scope as ServiceScope) : null,
        via: current && VIAS.includes(r.via as ServiceVia) ? (r.via as ServiceVia) : null,
      }
    },
    saveFilters(filters) {
      write(SERVICE_FILTERS_KEY, filters)
    },
    // 清除篩選時舊順序也一併失效：它對應的是舊條件，留著會在明細顯示與清單不符的位置
    clear() {
      try {
        storage?.removeItem(SERVICE_FILTERS_KEY)
        storage?.removeItem(SERVICE_SEQUENCE_KEY)
      } catch {
        // 同 write：清除失敗不影響目前畫面
      }
    },
    saveSequence(ids) {
      write(SERVICE_SEQUENCE_KEY, { ids })
    },
    removeFromSequence(id) {
      const ids = readSequence()
      if (ids) write(SERVICE_SEQUENCE_KEY, { ids: ids.filter((i) => i !== id) })
    },
    // 依最近結果的順序找前後筆；不在結果中回傳 null，明細就只顯示回到清單，不顯示失真的位置
    neighbors(id) {
      const ids = readSequence()
      const i = ids ? ids.indexOf(id) : -1
      if (!ids || i < 0) return null
      return { index: i + 1, total: ids.length, prev: ids[i - 1] ?? null, next: ids[i + 1] ?? null }
    },
    // 只認得目前版本的兩種值，其餘（缺值、舊版、未知值）都回到卡片
    loadView() {
      return read(SERVICE_VIEW_KEY)?.view === 'list' ? 'list' : 'cards'
    },
    saveView(view) {
      write(SERVICE_VIEW_KEY, { view })
    },
  }
}

// 取得 sessionStorage；某些瀏覽器設定下光是存取屬性就會拋錯
function browserSessionStorage(): SessionStorageLike | null {
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

export const serviceListSession: ServiceListSession = createServiceListSession(typeof window === 'undefined' ? null : browserSessionStorage())
