import { ref, watch } from 'vue'
import { ApiError, type Schemas } from '../api/client'

// 每次輸入立即淘汰舊請求，包含新查詢尚在等待計時器的空檔。
export function useGlobalSearch(request: (q: string) => Promise<Schemas['SearchOut']>) {
  const query = ref('')
  const groups = ref<Schemas['SearchGroup'][]>([])
  const error = ref('')
  const loading = ref(false)
  const retryCount = ref(0)
  let sequence = 0

  // 同一關鍵字也能重新送出，離開元件時一併清除尚未送出的查詢。
  watch([query, retryCount], ([raw], _, cleanup) => {
    const current = ++sequence
    const q = raw.trim()
    groups.value = []
    error.value = ''
    loading.value = !!q
    if (!q) return
    // 只讓目前輸入對應的結果改變畫面。
    const timer = setTimeout(async () => {
      try {
        const data = await request(q)
        if (current === sequence) groups.value = data.groups
      } catch (e) {
        if (current === sequence) error.value = e instanceof ApiError ? e.message : '無法連線到伺服器'
      } finally {
        if (current === sequence) loading.value = false
      }
    }, 250)
    cleanup(() => clearTimeout(timer))
  }, { flush: 'sync' })

  // 快捷鍵可能從其他表單啟動，關閉後讓使用者接續輸入。
  function reset(previous: Pick<HTMLElement, 'focus'> | null) {
    query.value = ''
    previous?.focus()
  }

  return { query, groups, error, loading, reset, retryCount }
}
