import { computed, ref } from 'vue'
import { api, unwrap, type Schemas } from '../api/client'

// 類別與類型清單：設備表單、篩選列與網段分區都需要，載入一次後由各頁共用同一份資料。
export function useCatalog() {
  const categories = ref<Schemas['CategoryOut'][]>([])

  // 重新向後端載入（類型被修改後呼叫）。
  async function reload() {
    categories.value = await unwrap(api.GET('/api/device-categories'))
  }

  const types = computed(() => categories.value.flatMap((c) => c.types))

  // 依類別分組的類型選單，供 NSelect 使用。
  const typeOptions = computed(() =>
    categories.value.map((c) => ({
      type: 'group' as const,
      label: c.name,
      key: `c${c.id}`,
      children: c.types.map((t) => ({ label: t.name, value: t.id })),
    })),
  )

  const categoryOptions = computed(() => categories.value.map((c) => ({ label: c.name, value: c.id })))

  // 依 id 找類型。
  function typeById(id: number | null | undefined) {
    return types.value.find((t) => t.id === id)
  }

  return { categories, types, typeOptions, categoryOptions, typeById, reload }
}
