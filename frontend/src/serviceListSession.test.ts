import { describe, expect, it } from 'vitest'
import type { SessionStorageLike } from './deviceListSession'
import { DEFAULT_SERVICE_FILTERS, SERVICE_FILTERS_KEY, SERVICE_SEQUENCE_KEY, SERVICE_VIEW_KEY, createServiceListSession } from './serviceListSession'

function memoryStorage(initial: Record<string, string> = {}): SessionStorageLike & { data: Record<string, string> } {
  const data = { ...initial }
  return {
    data,
    getItem: (key) => data[key] ?? null,
    setItem: (key, value) => {
      data[key] = value
    },
    removeItem: (key) => {
      delete data[key]
    },
  }
}

const brokenStorage: SessionStorageLike = {
  getItem: () => {
    throw new Error('SecurityError')
  },
  setItem: () => {
    throw new Error('SecurityError')
  },
  removeItem: () => {
    throw new Error('SecurityError')
  },
}

describe('服務篩選條件', () => {
  it('沒有紀錄時回傳預設值', () => {
    expect(createServiceListSession(memoryStorage()).loadFilters()).toEqual(DEFAULT_SERVICE_FILTERS)
  })

  it('保存後可讀回', () => {
    const session = createServiceListSession(memoryStorage())
    const filters = { q: 'kuma', host_device_id: 3, deploy_method: 'docker' as const, scope: 'external' as const, via: 'tunnel' as const }
    session.saveFilters(filters)
    expect(session.loadFilters()).toEqual(filters)
  })

  it('損毀的 JSON 回預設值', () => {
    expect(createServiceListSession(memoryStorage({ [SERVICE_FILTERS_KEY]: '{oops' })).loadFilters()).toEqual(DEFAULT_SERVICE_FILTERS)
  })

  it('版本不符整份忽略', () => {
    const raw = JSON.stringify({ v: 99, q: 'x', host_device_id: 1, deploy_method: 'docker', scope: 'internal' })
    expect(createServiceListSession(memoryStorage({ [SERVICE_FILTERS_KEY]: raw })).loadFilters()).toEqual(DEFAULT_SERVICE_FILTERS)
  })

  it('型別或選項不符的欄位丟棄、其他欄位保留', () => {
    const raw = JSON.stringify({ v: 2, q: 5, host_device_id: 7, deploy_method: 'k8s', scope: 'external', via: 'ftp' })
    expect(createServiceListSession(memoryStorage({ [SERVICE_FILTERS_KEY]: raw })).loadFilters()).toEqual({
      ...DEFAULT_SERVICE_FILTERS,
      host_device_id: 7,
      scope: 'external',
    })
  })

  it('升級第 1 版：保留關鍵字、主機與部署方式，丟掉過時的對外方式', () => {
    const raw = JSON.stringify({ v: 1, q: 'kuma', host_device_id: 3, deploy_method: 'system', exposure: 'tunnel' })
    const loaded = createServiceListSession(memoryStorage({ [SERVICE_FILTERS_KEY]: raw })).loadFilters()
    expect(loaded).toEqual({ ...DEFAULT_SERVICE_FILTERS, q: 'kuma', host_device_id: 3, deploy_method: 'system' })
    expect(loaded).not.toHaveProperty('exposure')
  })

  it('第 1 版的結果順序不沿用', () => {
    const s = createServiceListSession(memoryStorage({ [SERVICE_SEQUENCE_KEY]: '{"v":1,"ids":[2]}' }))
    expect(s.neighbors(2)).toBeNull()
  })

  it('清除後條件與順序都回到沒有紀錄', () => {
    const storage = memoryStorage()
    const session = createServiceListSession(storage)
    session.saveFilters({ ...DEFAULT_SERVICE_FILTERS, q: 'x' })
    session.saveSequence([1, 2])
    session.clear()
    expect(storage.data[SERVICE_FILTERS_KEY]).toBeUndefined()
    expect(storage.data[SERVICE_SEQUENCE_KEY]).toBeUndefined()
    expect(session.loadFilters()).toEqual(DEFAULT_SERVICE_FILTERS)
    expect(session.neighbors(1)).toBeNull()
  })

  it('儲存停用時不拋錯並使用預設值', () => {
    const session = createServiceListSession(brokenStorage)
    expect(() => session.saveFilters({ ...DEFAULT_SERVICE_FILTERS, q: 'x' })).not.toThrow()
    expect(() => session.saveSequence([1])).not.toThrow()
    expect(() => session.removeFromSequence(1)).not.toThrow()
    expect(() => session.clear()).not.toThrow()
    expect(session.loadFilters()).toEqual(DEFAULT_SERVICE_FILTERS)
    expect(session.neighbors(1)).toBeNull()
  })

  it('沒有 storage（非瀏覽器環境）時也可用', () => {
    const session = createServiceListSession(null)
    expect(session.loadFilters()).toEqual(DEFAULT_SERVICE_FILTERS)
    expect(session.neighbors(1)).toBeNull()
  })

  it('不影響設備清單的鍵', () => {
    const storage = memoryStorage()
    createServiceListSession(storage).saveFilters({ ...DEFAULT_SERVICE_FILTERS, q: 'x' })
    expect(Object.keys(storage.data)).toEqual([SERVICE_FILTERS_KEY])
  })
})

describe('服務檢視方式', () => {
  it('沒有紀錄時是卡片', () => {
    expect(createServiceListSession(memoryStorage()).loadView()).toBe('cards')
  })

  it('保存後可讀回', () => {
    const session = createServiceListSession(memoryStorage())
    session.saveView('list')
    expect(session.loadView()).toBe('list')
  })

  it('舊版分頁狀態只有篩選條件時回到卡片，條件照常還原', () => {
    const raw = JSON.stringify({ v: 2, q: 'kuma', host_device_id: null, deploy_method: null, scope: null, via: null })
    const session = createServiceListSession(memoryStorage({ [SERVICE_FILTERS_KEY]: raw }))
    expect(session.loadView()).toBe('cards')
    expect(session.loadFilters().q).toBe('kuma')
  })

  it('未知值、損毀或版本不符時回到卡片', () => {
    for (const raw of ['{"v":2,"view":"grid"}', '{oops', '{"v":1,"view":"list"}']) {
      expect(createServiceListSession(memoryStorage({ [SERVICE_VIEW_KEY]: raw })).loadView()).toBe('cards')
    }
  })

  it('清除篩選不重設檢視方式', () => {
    const session = createServiceListSession(memoryStorage())
    session.saveView('list')
    session.clear()
    expect(session.loadView()).toBe('list')
  })

  it('儲存停用時不拋錯並使用卡片', () => {
    const session = createServiceListSession(brokenStorage)
    expect(() => session.saveView('list')).not.toThrow()
    expect(session.loadView()).toBe('cards')
  })
})

describe('服務結果順序', () => {
  const session = createServiceListSession(memoryStorage())
  session.saveSequence([10, 20, 30])

  it('首筆沒有上一筆', () => {
    expect(session.neighbors(10)).toEqual({ index: 1, total: 3, prev: null, next: 20 })
  })

  it('中間有前後', () => {
    expect(session.neighbors(20)).toEqual({ index: 2, total: 3, prev: 10, next: 30 })
  })

  it('末筆沒有下一筆', () => {
    expect(session.neighbors(30)).toEqual({ index: 3, total: 3, prev: 20, next: null })
  })

  it('不在結果中回傳 null', () => {
    expect(session.neighbors(99)).toBeNull()
  })

  it('移除後順序跟著更新', () => {
    const s = createServiceListSession(memoryStorage())
    s.saveSequence([1, 2, 3])
    s.removeFromSequence(2)
    expect(s.neighbors(3)).toEqual({ index: 2, total: 2, prev: 1, next: null })
  })

  it('損毀或版本不符的順序視為沒有紀錄', () => {
    expect(createServiceListSession(memoryStorage({ [SERVICE_SEQUENCE_KEY]: '{"v":2,"ids":["a",2]}' })).neighbors(2)).toBeNull()
    expect(createServiceListSession(memoryStorage({ [SERVICE_SEQUENCE_KEY]: '{"v":3,"ids":[2]}' })).neighbors(2)).toBeNull()
    expect(createServiceListSession(memoryStorage({ [SERVICE_SEQUENCE_KEY]: '[2]' })).neighbors(2)).toBeNull()
  })
})
