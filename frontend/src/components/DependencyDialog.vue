<script setup lang="ts">
import { NButton, NForm, NFormItem, NInput, NModal, NRadioButton, NRadioGroup, NSelect } from 'naive-ui'
import { computed, ref, watch } from 'vue'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import { portLabel } from '../utils/format'
import { FLOW_LABELS, FLOW_OPTIONS, flowSentence, type Flow } from '../utils/serviceFlow'

type Service = Schemas['ServiceOut']
type Relation = Schemas['DependencyOut']

// 新增或編輯一筆服務關聯。從服務頁開啟，方向分「本服務使用…」與「…使用本服務」，
// 送出時換算成來源與目標。共用網路由 Docker 設定帶入，不在選項中。
// 資料流向預設跟隨類型（送 null），也可個別指定；預覽一律以原依賴的來源與目標描述，從被使用方開啟也不翻轉。
const props = defineProps<{ service: Service; relation: Relation | null }>()
const show = defineModel<boolean>('show', { required: true })
const emit = defineEmits<{ saved: [] }>()

// 表單狀態用 ref 而非 reactive：此類對話框以 reactive 時 vue-tsc 會誤判範本中的屬性存取。
const state = ref({
  direction: 'uses' as 'uses' | 'used_by',
  other_id: null as number | null,
  kind_id: null as number | null,
  target_port_id: null as number | null,
  path: '',
  notes: '',
  // inherit＝跟隨類型預設；NSelect 不能以 null 當選項值，送出時再換成 null
  flow: 'inherit' as Flow | 'inherit',
  error: null as { field: string | null; message: string } | null,
})
const services = ref<Service[]>([])
const kinds = ref<Schemas['KindOut'][]>([])

// 開啟時依目前關聯（或空白）重設表單，並載入可選的服務與類型
watch(show, async (open) => {
  if (!open) return
  const r = props.relation
  const uses = !r || r.source.id === props.service.id
  state.value = {
    direction: uses ? 'uses' : 'used_by',
    other_id: r ? (uses ? r.target.id : r.source.id) : null,
    kind_id: r?.kind.id ?? null,
    target_port_id: r?.target_port?.id ?? null,
    path: r?.path ?? '',
    notes: r?.notes ?? '',
    flow: r?.flow_override ?? 'inherit',
    error: null,
  }
  const [s, k] = await Promise.all([unwrap(api.GET('/api/services')), unwrap(api.GET('/api/dependency-kinds'))])
  services.value = s
  kinds.value = k
})

// 目標服務：「本服務使用」時是選的服務，「使用本服務」時是本服務
const targetId = computed(() => (state.value.direction === 'uses' ? state.value.other_id : props.service.id))
const portOptions = computed(() =>
  ((targetId.value === props.service.id ? props.service : services.value.find((s) => s.id === targetId.value))?.ports ?? []).map((p) => ({ label: portLabel(p), value: p.id })),
)

// 目標改變後，目前的目標埠不屬於新目標就清除（舊埠留著送出會被後端以 422 拒絕）
watch(targetId, () => {
  if (services.value.length && !portOptions.value.some((o) => o.value === state.value.target_port_id)) state.value.target_port_id = null
})

// 候選以主機區分同名服務，不列自己
const otherOptions = computed(() => services.value.filter((s) => s.id !== props.service.id).map((s) => ({ label: `${s.name}（${s.host.name}）`, value: s.id })))
const kindOptions = computed(() => kinds.value.filter((k) => k.code !== 'shared_network').map((k) => ({ label: k.name, value: k.id })))

// 流向選項：跟隨類型時標出目前類型的預設方向
const kindFlow = computed(() => kinds.value.find((k) => k.id === state.value.kind_id)?.default_flow ?? null)
const flowOptions = computed(() => [
  { label: kindFlow.value ? `跟隨類型預設（${FLOW_LABELS[kindFlow.value]}）` : '跟隨類型預設', value: 'inherit' },
  ...FLOW_OPTIONS,
])
// 以兩端名稱預覽實際流向；尚未選對方服務或類型時不顯示
const flowPreview = computed(() => {
  const flow = state.value.flow === 'inherit' ? kindFlow.value : state.value.flow
  const other = services.value.find((s) => s.id === state.value.other_id)
  if (!flow || !other) return null
  const uses = state.value.direction === 'uses'
  return flowSentence(flow, uses ? props.service.name : other.name, uses ? other.name : props.service.name)
})

function feedback(field: string) {
  return state.value.error?.field === field ? state.value.error.message : undefined
}

// 儲存；空白路徑與備註送 null
async function save() {
  state.value.error = null
  const other = state.value.other_id as number
  const uses = state.value.direction === 'uses'
  const body = {
    source_service_id: uses ? props.service.id : other,
    target_service_id: uses ? other : props.service.id,
    kind_id: state.value.kind_id as number,
    target_port_id: state.value.target_port_id,
    path: state.value.path.trim() || null,
    notes: state.value.notes.trim() || null,
    flow_override: state.value.flow === 'inherit' ? null : state.value.flow,
  }
  try {
    if (props.relation?.id) {
      await unwrap(api.PUT('/api/service-dependencies/{dependency_id}', { params: { path: { dependency_id: props.relation.id } }, body }))
    } else {
      await unwrap(api.POST('/api/service-dependencies', { body }))
    }
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    // 來源與目標的錯誤都標在「對方服務」欄
    const field = e.field === 'source_service_id' || e.field === 'target_service_id' ? 'other_id' : e.field
    const message = e.code === 'validation_error' && e.field === 'path' ? '路徑需以 / 開頭且不含空白，例如 /metrics' : e.message
    state.value.error = { field, message }
    return
  }
  show.value = false
  emit('saved')
}
</script>

<template>
  <NModal v-model:show="show" preset="card" :title="relation ? '編輯服務關聯' : '新增服務關聯'" class="dialog-md">
    <form @submit.prevent="save">
      <NForm label-placement="top">
        <NFormItem label="方向">
          <NRadioGroup v-model:value="state.direction">
            <NRadioButton value="uses" :label="`${service.name} 使用…`" />
            <NRadioButton value="used_by" :label="`…使用 ${service.name}`" />
          </NRadioGroup>
        </NFormItem>
        <NFormItem :label="state.direction === 'uses' ? '被使用的服務' : '使用本服務的服務'" :feedback="feedback('other_id')" :validation-status="feedback('other_id') ? 'error' : undefined">
          <NSelect v-model:value="state.other_id" :options="otherOptions" filterable data-testid="dependency-other" />
        </NFormItem>
        <NFormItem label="類型" :feedback="feedback('kind_id')" :validation-status="feedback('kind_id') ? 'error' : undefined">
          <NSelect v-model:value="state.kind_id" :options="kindOptions" filterable data-testid="dependency-kind" />
        </NFormItem>
        <NFormItem label="資料流向" :feedback="feedback('flow_override')" :validation-status="feedback('flow_override') ? 'error' : undefined">
          <div class="flow-field">
            <NSelect v-model:value="state.flow" :options="flowOptions" data-testid="dependency-flow" />
            <p v-if="flowPreview" class="muted flow-preview" data-testid="dependency-flow-preview">資料 {{ flowPreview }}</p>
          </div>
        </NFormItem>
        <NFormItem label="目標連接埠（選填）" :feedback="feedback('target_port_id')" :validation-status="feedback('target_port_id') ? 'error' : undefined">
          <NSelect v-model:value="state.target_port_id" :options="portOptions" :disabled="!portOptions.length" clearable data-testid="dependency-port" />
        </NFormItem>
        <NFormItem label="路徑（選填）" :feedback="feedback('path')" :validation-status="feedback('path') ? 'error' : undefined">
          <NInput v-model:value="state.path" placeholder="/metrics" :input-props="{ name: 'dependency-path' }" />
        </NFormItem>
        <NFormItem label="備註" :feedback="feedback('notes')" :validation-status="feedback('notes') ? 'error' : undefined">
          <NInput v-model:value="state.notes" type="textarea" :autosize="{ minRows: 1, maxRows: 4 }" />
        </NFormItem>
      </NForm>
      <p class="muted hint">關聯只是紀錄，不會建立存取網址、不改網路模式，也不會連到任何服務。</p>
      <p v-if="state.error && !state.error.field" class="error" role="alert">{{ state.error.message }}</p>
      <div class="actions">
        <NButton @click="show = false">取消</NButton>
        <NButton type="primary" attr-type="submit" :disabled="!state.other_id || !state.kind_id">儲存關聯</NButton>
      </div>
    </form>
  </NModal>
</template>

<style scoped>
.flow-field {
  width: 100%;
}

.flow-preview {
  margin: 4px 0 0;
  font-size: var(--text-sm);
  overflow-wrap: anywhere;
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
