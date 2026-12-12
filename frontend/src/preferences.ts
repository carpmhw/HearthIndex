import { computed, ref, watchEffect, type ComputedRef, type Ref } from 'vue'

// 外觀與側欄偏好只存在各瀏覽器的 localStorage，不跨裝置同步。
// 鍵名與判斷規則必須與 index.html 內嵌的防閃爍腳本一致，否則載入後外觀會再變一次。
export const APPEARANCE_KEY = 'hearthindex.appearance'
export const SIDEBAR_KEY = 'hearthindex.sidebar'

export type Appearance = 'light' | 'system' | 'dark'
export type ResolvedAppearance = 'light' | 'dark'
export type SidebarState = 'expanded' | 'collapsed'

export type StorageLike = { getItem(key: string): string | null; setItem(key: string, value: string): void }
export type MediaLike = {
  matches: boolean
  addEventListener(type: 'change', listener: (event: { matches: boolean }) => void): void
}

export type Preferences = {
  appearance: Ref<Appearance>
  resolved: ComputedRef<ResolvedAppearance>
  sidebar: Ref<SidebarState>
  setAppearance(value: Appearance): void
  cycleAppearance(): void
  setSidebar(value: SidebarState): void
}

const APPEARANCES: Appearance[] = ['light', 'system', 'dark']
const SIDEBAR_STATES: SidebarState[] = ['expanded', 'collapsed']

// 讀取保存值；儲存無法存取（隱私模式、停用）或值不合法時回傳預設，這是外部 I/O 邊界因此在此捕捉例外。
function read<T extends string>(storage: StorageLike | null, key: string, allowed: T[], fallback: T): T {
  let value: string | null = null
  try {
    value = storage?.getItem(key) ?? null
  } catch {
    return fallback
  }
  return allowed.includes(value as T) ? (value as T) : fallback
}

// 寫入保存值；寫入失敗只代表下次無法記住，不影響目前操作。
function write(storage: StorageLike | null, key: string, value: string): void {
  try {
    storage?.setItem(key, value)
  } catch {
    // 儲存失敗時維持記憶體中的狀態即可
  }
}

// 建立偏好狀態；儲存與系統深色偏好以參數注入，測試可用假物件，正式環境見下方的 preferences。
export function createPreferences(storage: StorageLike | null, media: MediaLike | null): Preferences {
  const appearance = ref<Appearance>(read(storage, APPEARANCE_KEY, APPEARANCES, 'system'))
  const sidebar = ref<SidebarState>(read(storage, SIDEBAR_KEY, SIDEBAR_STATES, 'expanded'))
  const systemDark = ref(media?.matches ?? false)
  media?.addEventListener('change', (event) => {
    systemDark.value = event.matches
  })

  const resolved = computed<ResolvedAppearance>(() => {
    if (appearance.value === 'system') return systemDark.value ? 'dark' : 'light'
    return appearance.value
  })

  // 更新外觀並保存。
  function setAppearance(value: Appearance) {
    appearance.value = value
    write(storage, APPEARANCE_KEY, value)
  }

  return {
    appearance,
    resolved,
    sidebar,
    setAppearance,
    // 收合側欄時只有一顆按鈕，依「淺色 → 跟隨系統 → 深色」循環。
    cycleAppearance() {
      setAppearance(APPEARANCES[(APPEARANCES.indexOf(appearance.value) + 1) % APPEARANCES.length])
    },
    setSidebar(value) {
      sidebar.value = value
      write(storage, SIDEBAR_KEY, value)
    },
  }
}

// 讓 <html data-theme>、color-scheme 與瀏覽器列顏色跟著外觀變動；初始值已由 index.html 的內嵌腳本設定。
// 瀏覽器列顏色等於 style.css 各外觀的 --nav-bg（側欄與手機頂列底色），三處色值必須一致。
export function bindDocumentTheme(prefs: Preferences): void {
  watchEffect(() => {
    const theme = prefs.resolved.value
    document.documentElement.dataset.theme = theme
    document.documentElement.style.colorScheme = theme
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', theme === 'dark' ? '#151829' : '#f6f8fa')
  })
}

// 取得 localStorage；某些瀏覽器設定下光是存取屬性就會拋錯。
function browserStorage(): StorageLike | null {
  try {
    return window.localStorage
  } catch {
    return null
  }
}

// 全站共用的偏好狀態（瀏覽器環境）。
export const preferences: Preferences =
  typeof window === 'undefined'
    ? createPreferences(null, null)
    : createPreferences(browserStorage(), window.matchMedia('(prefers-color-scheme: dark)'))
