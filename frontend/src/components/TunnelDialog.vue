<script setup lang="ts">
import { NButton, NDatePicker, NForm, NFormItem, NInput, NModal, NRadio, NRadioButton, NRadioGroup, NSelect, useDialog } from 'naive-ui'
import { computed, ref, watch } from 'vue'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import { DEPLOY_LABELS, TUNNEL_CONFIG_LABELS, isoDateToTimestamp, timestampToIsoDate, toOptions } from '../utils/format'

type Tunnel = Schemas['TunnelOut']
type ConfigMethod = Tunnel['config_method']
type Connector = { key: number; id: number | null; device_id: number | null; install_method: 'docker' | 'system'; config_path: string; notes: string }

// 新增或編輯 Tunnel 與其 Connector（各台 cloudflared 部署）。通道與整組 Connector 一次送出，
// 後端在同一交易中處理；至少保留一筆，最後一筆不能移除。不保存任何憑證，也不記錄憑證存放位置。
const props = defineProps<{ tunnel: Tunnel | null; devices: Schemas['DeviceOut'][] }>()
const show = defineModel<boolean>('show', { required: true })
const emit = defineEmits<{ saved: [Tunnel] }>()
const confirm = useDialog()

// 表單狀態用 ref 而非 reactive：此類對話框以 reactive 時 vue-tsc 會誤判範本中的屬性存取。
const state = ref({
  name: '',
  tunnel_uuid: '',
  config_method: 'dashboard' as ConfigMethod,
  created_on: null as number | null,
  notes: '',
  connectors: [] as Connector[],
  error: null as { field: string | null; message: string } | null,
})

// 列表渲染用的本機鍵；新增的列還沒有 id，移除中間一列時不能用索引當鍵
let nextKey = 0

// 新增一列 Connector 的預設值
function blankConnector(): Connector {
  return { key: nextKey++, id: null, device_id: null, install_method: 'docker', config_path: '', notes: '' }
}

// 開啟時以目前通道（或空白、預設 Dashboard 與一筆空 Connector）重設表單
watch(show, (open) => {
  if (!open) return
  const t = props.tunnel
  Object.assign(state.value, {
    name: t?.name ?? '',
    tunnel_uuid: t?.tunnel_uuid ?? '',
    config_method: t?.config_method ?? 'dashboard',
    created_on: isoDateToTimestamp(t?.created_on),
    notes: t?.notes ?? '',
    connectors: t
      ? t.connectors.map((c) => ({ key: nextKey++, id: c.id, device_id: c.device.id, install_method: c.install_method, config_path: c.config_path ?? '', notes: c.notes ?? '' }))
      : [blankConnector()],
    error: null,
  })
})

const deviceOptions = computed(() => props.devices.map((d) => ({ label: `${d.name}（${d.type_name}）`, value: d.id })))

// 切換到 Dashboard 時，已填的本機設定檔路徑不再適用；先請使用者確認清除，取消則維持原設定方式
function changeConfigMethod(next: ConfigMethod) {
  const filled = state.value.connectors.filter((c) => c.config_path.trim()).length
  if (next === 'config_yml' || filled === 0) {
    state.value.config_method = next
    return
  }
  confirm.warning({
    title: '切換為 Cloudflare Dashboard',
    content: `Dashboard 管理的通道沒有本機設定檔，將清除 ${filled} 個 Connector 的設定檔路徑。`,
    positiveText: '清除並切換',
    negativeText: '取消',
    onPositiveClick: () => {
      state.value.config_method = next
      for (const c of state.value.connectors) c.config_path = ''
    },
  })
}

function feedback(field: string) {
  return state.value.error?.field === field ? state.value.error.message : undefined
}

// 表單上有對應位置可標示的欄位；其他欄位的錯誤（例如 Connector 不屬於此通道）顯示在表單下方
const shownFields = computed(() => [
  'tunnel_uuid',
  'notes',
  ...state.value.connectors.flatMap((_, i) => [
    `connectors.${i}.device_id`,
    `connectors.${i}.notes`,
    ...(state.value.config_method === 'config_yml' ? [`connectors.${i}.config_path`] : []),
  ]),
])

// 儲存；欄位錯誤（含 connectors.N.欄位）標在對應位置，其餘顯示在表單下方
async function save() {
  state.value.error = null
  const body = {
    name: state.value.name,
    tunnel_uuid: state.value.tunnel_uuid,
    config_method: state.value.config_method,
    created_on: timestampToIsoDate(state.value.created_on),
    notes: state.value.notes,
    connectors: state.value.connectors.map((c) => ({
      id: c.id,
      device_id: c.device_id as number,
      install_method: c.install_method,
      config_path: state.value.config_method === 'config_yml' ? c.config_path : null,
      notes: c.notes,
    })),
  }
  let saved: Tunnel
  try {
    saved = props.tunnel
      ? await unwrap(api.PUT('/api/tunnels/{tunnel_id}', { params: { path: { tunnel_id: props.tunnel.id } }, body }))
      : await unwrap(api.POST('/api/tunnels', { body }))
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    const message = e.field === 'tunnel_uuid' && e.code === 'validation_error' ? 'Tunnel ID 必須是 UUID 格式' : e.message
    state.value.error = { field: e.field, message }
    return
  }
  show.value = false
  emit('saved', saved)
}

const ready = computed(() => !!state.value.name.trim() && state.value.connectors.every((c) => c.device_id !== null))
</script>

<template>
  <NModal v-model:show="show" preset="card" :title="tunnel ? '編輯 Tunnel' : '新增 Tunnel'" class="dialog-md">
    <form @submit.prevent="save">
      <NForm label-placement="top">
        <div class="two">
          <NFormItem label="名稱"><NInput v-model:value="state.name" :input-props="{ name: 'tunnel-name' }" /></NFormItem>
          <NFormItem label="Tunnel ID" :feedback="feedback('tunnel_uuid')" :validation-status="feedback('tunnel_uuid') ? 'error' : undefined">
            <NInput v-model:value="state.tunnel_uuid" placeholder="可留空，UUID 格式" class="mono" />
          </NFormItem>
        </div>
        <!-- 選項文字較長，用一般單選鈕並獨佔一列：按鈕組在窄螢幕斷行時會被拆開，單選鈕可自然換行 -->
        <NFormItem label="設定方式">
          <NRadioGroup :value="state.config_method" @update:value="changeConfigMethod">
            <div class="choices">
              <NRadio v-for="o in toOptions(TUNNEL_CONFIG_LABELS)" :key="o.value" :value="o.value" :label="o.label" />
            </div>
          </NRadioGroup>
        </NFormItem>
        <div class="two">
          <NFormItem label="建立日"><NDatePicker v-model:value="state.created_on" type="date" clearable class="full" /></NFormItem>
        </div>
        <NFormItem label="備註" :feedback="feedback('notes')" :validation-status="feedback('notes') ? 'error' : undefined">
          <NInput v-model:value="state.notes" type="textarea" :autosize="{ minRows: 1, maxRows: 4 }" />
        </NFormItem>

        <fieldset class="connectors" data-testid="connector-editor">
          <legend>Connector（cloudflared 部署）</legend>
          <div v-for="(c, i) in state.connectors" :key="c.key" class="connector" :data-testid="`connector-${i}`">
            <div class="connector-head">
              <span class="muted">第 {{ i + 1 }} 台</span>
              <NButton size="tiny" quaternary type="error" :disabled="state.connectors.length === 1" :aria-label="`移除第 ${i + 1} 台 Connector`" @click="state.connectors.splice(i, 1)">移除</NButton>
            </div>
            <div class="two">
              <NFormItem label="執行設備" :feedback="feedback(`connectors.${i}.device_id`)" :validation-status="feedback(`connectors.${i}.device_id`) ? 'error' : undefined">
                <NSelect v-model:value="c.device_id" :options="deviceOptions" filterable :data-testid="`connector-device-${i}`" />
              </NFormItem>
              <NFormItem label="安裝方式">
                <NRadioGroup v-model:value="c.install_method">
                  <NRadioButton v-for="o in toOptions(DEPLOY_LABELS)" :key="o.value" :value="o.value" :label="o.label" />
                </NRadioGroup>
              </NFormItem>
            </div>
            <NFormItem v-if="state.config_method === 'config_yml'" label="設定檔路徑" :feedback="feedback(`connectors.${i}.config_path`)" :validation-status="feedback(`connectors.${i}.config_path`) ? 'error' : undefined">
              <NInput v-model:value="c.config_path" placeholder="/etc/cloudflared/config.yml" :input-props="{ name: `connector-config-path-${i}` }" />
            </NFormItem>
            <NFormItem label="備註" :feedback="feedback(`connectors.${i}.notes`)" :validation-status="feedback(`connectors.${i}.notes`) ? 'error' : undefined">
              <NInput v-model:value="c.notes" :input-props="{ name: `connector-notes-${i}` }" />
            </NFormItem>
          </div>
          <NButton size="small" @click="state.connectors.push(blankConnector())">新增 Connector</NButton>
        </fieldset>
      </NForm>
      <p v-if="state.error && !shownFields.includes(state.error.field ?? '')" class="error" role="alert">{{ state.error.message }}</p>
      <div class="actions">
        <NButton @click="show = false">取消</NButton>
        <NButton type="primary" attr-type="submit" :disabled="!ready">儲存 Tunnel</NButton>
      </div>
    </form>
  </NModal>
</template>

<style scoped>
.two {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

.full {
  width: 100%;
}

.choices {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
}

.mono :deep(input) {
  font-family: var(--font-mono);
}

/* 每台部署一個區塊，以分隔線區分；窄螢幕欄位改單欄 */
.connectors {
  border: 1px solid var(--line);
  border-radius: 6px;
  padding: 8px 12px 12px;
  margin: 0 0 12px;
  min-width: 0;
}

.connectors legend {
  padding: 0 4px;
  font-size: var(--text-sm);
  color: var(--ink-soft);
}

.connector + .connector {
  border-top: 1px solid var(--line);
  padding-top: 8px;
}

.connector-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

@media (max-width: 767px) {
  .two {
    grid-template-columns: 1fr;
  }
}
</style>
