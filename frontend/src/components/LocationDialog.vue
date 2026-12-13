<script setup lang="ts">
import { NButton, NForm, NFormItem, NInput, NModal, NSelect } from 'naive-ui'
import { computed, ref, watch } from 'vue'
import { ApiError, api, unwrap, type Schemas } from '../api/client'

type Location = Schemas['LocationOut']

// 新增或編輯站台的一條 Location 規則。upstream 位址與對應服務至少填一項；
// 選服務後列出依其主機 IP 與 Port 推得的候選位址，只在使用者按下採用時才填入，不覆蓋手填值。
const props = defineProps<{ siteId: number; location: Location | null; services: Schemas['ServiceOut'][] }>()
const show = defineModel<boolean>('show', { required: true })
const emit = defineEmits<{ saved: [Location] }>()

// 表單狀態用 ref 而非 reactive：此類對話框以 reactive 時 vue-tsc 會誤判範本中的屬性存取。
const state = ref({
  path: '/',
  upstream: '',
  service_id: null as number | null,
  notes: '',
  error: null as { field: string | null; message: string } | null,
})
const suggestions = ref<string[]>([])

// 開啟時以目前規則（或新規則預設 `/`）重設表單
watch(show, (open) => {
  if (!open) return
  const l = props.location
  Object.assign(state.value, {
    path: l?.path ?? '/',
    upstream: l?.upstream ?? '',
    service_id: l?.service?.id ?? null,
    notes: l?.notes ?? '',
    error: null,
  })
})

// 每次選定服務就查詢候選位址；查詢期間換了服務，較晚回來的舊結果直接丟棄
watch(
  () => [show.value, state.value.service_id] as const,
  async ([open, serviceId]) => {
    suggestions.value = []
    if (!open || serviceId === null) return
    const result = await unwrap(api.GET('/api/services/{service_id}/upstream-suggestions', { params: { path: { service_id: serviceId } } }))
    if (state.value.service_id === serviceId) suggestions.value = result
  },
)

// 已採用（與目前位址相同）的候選不再顯示，避免看起來還沒套用
const candidates = computed(() => suggestions.value.filter((s) => s !== state.value.upstream.trim()))

const serviceOptions = computed(() => props.services.map((s) => ({ label: `${s.name}（${s.host.name}）`, value: s.id })))

function feedback(field: string) {
  return state.value.error?.field === field ? state.value.error.message : undefined
}

// 儲存；後端負責路徑格式、位址格式、機密偵測與至少一項目標的檢查，錯誤依欄位標示。
async function save() {
  state.value.error = null
  const body = { path: state.value.path.trim(), upstream: state.value.upstream, service_id: state.value.service_id, notes: state.value.notes }
  let saved: Location
  try {
    saved = props.location
      ? await unwrap(api.PUT('/api/nginx-locations/{location_id}', { params: { path: { location_id: props.location.id } }, body }))
      : await unwrap(api.POST('/api/nginx-sites/{site_id}/locations', { params: { path: { site_id: props.siteId } }, body }))
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    // pydantic 格式錯誤的原文不易讀，路徑與位址改用固定說明；其餘（含機密偵測、重複路徑）沿用後端訊息
    const formatHints: Record<string, string> = {
      path: '路徑需以 / 開頭且不含空白，例如 /api/',
      upstream: '位址需以 http:// 或 https:// 開頭，接 IP、主機名或容器名稱，可加 Port 與路徑，不可含帳密',
    }
    const message = (e.code === 'validation_error' && e.field && formatHints[e.field]) || e.message
    state.value.error = { field: e.field, message }
    return
  }
  show.value = false
  emit('saved', saved)
}
</script>

<template>
  <NModal v-model:show="show" preset="card" :title="location ? '編輯 Location 規則' : '新增 Location 規則'" class="dialog-md">
    <form @submit.prevent="save">
      <NForm label-placement="top">
        <NFormItem label="路徑前綴" :feedback="feedback('path')" :validation-status="feedback('path') ? 'error' : undefined">
          <NInput v-model:value="state.path" placeholder="/ 或 /api/" :input-props="{ name: 'location-path' }" />
        </NFormItem>
        <NFormItem label="對應服務（選填）" :feedback="feedback('service_id')" :validation-status="feedback('service_id') ? 'error' : undefined">
          <NSelect v-model:value="state.service_id" :options="serviceOptions" filterable clearable data-testid="location-service" />
        </NFormItem>
        <NFormItem label="upstream 位址" :feedback="feedback('upstream')" :validation-status="feedback('upstream') ? 'error' : undefined">
          <NInput v-model:value="state.upstream" placeholder="http://192.168.50.10:3000 或 http://app:8080" :input-props="{ name: 'location-upstream' }" />
        </NFormItem>
        <div v-if="candidates.length" class="suggest" data-testid="upstream-suggestion">
          <span>依服務主機建議：</span>
          <NButton v-for="c in candidates" :key="c" size="small" @click="state.upstream = c">採用 {{ c }}</NButton>
        </div>
        <NFormItem label="備註" :feedback="feedback('notes')" :validation-status="feedback('notes') ? 'error' : undefined">
          <NInput v-model:value="state.notes" type="textarea" :autosize="{ minRows: 1, maxRows: 4 }" />
        </NFormItem>
      </NForm>
      <p class="muted hint">位址與服務至少填一項；只填位址時不會推測對應的服務。</p>
      <p v-if="state.error && !state.error.field" class="error" role="alert">{{ state.error.message }}</p>
      <div class="actions">
        <NButton @click="show = false">取消</NButton>
        <NButton type="primary" attr-type="submit" :disabled="!state.path.trim()">儲存規則</NButton>
      </div>
    </form>
  </NModal>
</template>

<style scoped>
.suggest {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin: -8px 0 16px;
  padding: 8px 10px;
  background: var(--accent-wash);
  border-radius: 6px;
  font-size: var(--text-sm);
  word-break: break-all;
}

.hint {
  margin: 0 0 12px;
  font-size: var(--text-sm);
}

.actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
