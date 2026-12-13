<script setup lang="ts">
import { NButton, NForm, NFormItem, NInput, NInputNumber, NModal, NRadioButton, NRadioGroup, NSelect } from 'naive-ui'
import { computed, ref, watch } from 'vue'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import { APP_PROTOCOL_LABELS, DEPLOY_LABELS, NETWORK_MODE_LABELS, TRANSPORT_LABELS, networkSyntax, toOptions } from '../utils/format'

type Service = Schemas['ServiceOut']
type PortRow = Omit<Schemas['ServicePortIn'], 'transport' | 'app_protocol'> & {
  transport: Schemas['ServicePortOut']['transport']
  app_protocol: Schemas['ServicePortOut']['app_protocol']
  // 畫面列的識別：既有埠用 id，新列用遞增的暫時鍵，移除中間一列時其他列的輸入不會錯位
  key: string
}

// 新增或編輯服務；對外範圍與存取網址不在這裡填，改由存取網址的路徑推導。
const props = defineProps<{ service: Service | null; devices: Schemas['DeviceOut'][] }>()
const show = defineModel<boolean>('show', { required: true })
const emit = defineEmits<{ saved: [Service] }>()

// 表單狀態用 ref 而非 reactive：此元件以 reactive 時 vue-tsc 會誤判範本中的屬性存取。
const state = ref({
  name: '',
  host_device_id: null as number | null,
  ports: [] as PortRow[],
  network_mode: null as Service['network_mode'],
  network_name: '',
  network_target_id: null as number | null,
  deploy_method: 'docker' as Service['deploy_method'],
  backup_method: '',
  monitor_url: '',
  notes: '',
  error: null as { field: string | null; message: string } | null,
})

// 共用網路的候選：同主機的其他 Docker 服務；開啟對話框時載入
const services = ref<Service[]>([])

// 開啟時以目前服務（或空白）重設表單，並載入共用網路的候選服務。
watch(show, async (open) => {
  if (!open) return
  unwrap(api.GET('/api/services')).then((list) => (services.value = list))
  const s = props.service
  Object.assign(state.value, {
    name: s?.name ?? '',
    host_device_id: s?.host.id ?? null,
    ports: (s?.ports ?? []).map((p) => ({ ...p, key: `id-${p.id}` })),
    network_mode: s?.network_mode ?? null,
    network_name: s?.network_name ?? '',
    network_target_id: s?.network_target?.id ?? null,
    deploy_method: s?.deploy_method ?? 'docker',
    backup_method: s?.backup_method ?? '',
    monitor_url: s?.monitor_url ?? '',
    notes: s?.notes ?? '',
    error: null,
  })
})

let nextKey = 0
// 新增一列空白連接埠；協定預設未指定，不依號碼猜測
function addPort() {
  state.value.ports.push({ key: `new-${nextKey++}`, id: null, purpose: '', host_port: null, container_port: null, transport: 'unspecified', app_protocol: 'unspecified', notes: '' })
}

// 系統服務沒有容器埠：切換後仍有容器埠時提示，儲存時清除（後端也會拒絕系統服務的容器埠）
const dropsContainerPorts = computed(() => state.value.deploy_method === 'system' && state.value.ports.some((p) => p.container_port !== null))
const deployWarning = computed(() =>
  [dropsContainerPorts.value ? '容器 Port' : null, dropsNetwork.value ? '網路模式' : null].filter(Boolean).join('與'),
)

const isDocker = computed(() => state.value.deploy_method === 'docker')
const sharesNetwork = computed(() => state.value.network_mode === 'service' || state.value.network_mode === 'container')
// 系統服務沒有網路模式：切換後仍有設定時提示，儲存時清除
const dropsNetwork = computed(() => !isDocker.value && state.value.network_mode !== null)

// 候選顯示服務與主機，同名容器才不會選錯；只列同主機、非自己的 Docker 服務
const targetOptions = computed(() =>
  services.value
    .filter((s) => s.deploy_method === 'docker' && s.host.id === state.value.host_device_id && s.id !== props.service?.id)
    .map((s) => ({ label: `${s.name}（${s.host.name}）`, value: s.id })),
)

// 以 Compose 寫法預覽目前選擇，區分 service: 與 container:
const syntax = computed(() =>
  networkSyntax(state.value.network_mode, state.value.network_name.trim() || '…', services.value.find((s) => s.id === state.value.network_target_id)?.name ?? '…'),
)

// 換模式時清掉不適用的名稱與共用對象，避免送出矛盾的設定
watch(
  () => state.value.network_mode,
  (mode) => {
    if (mode !== 'custom') state.value.network_name = ''
    if (mode !== 'service' && mode !== 'container') state.value.network_target_id = null
  },
)

const hostOptions = computed(() => props.devices.map((d) => ({ label: `${d.name}（${d.type_name}）`, value: d.id })))

function feedback(field: string) {
  return state.value.error?.field === field ? state.value.error.message : undefined
}

// 儲存；空白監控網址送 null，讓後端不做網址格式驗證。
async function save() {
  state.value.error = null
  const body = {
    name: state.value.name,
    host_device_id: state.value.host_device_id as number,
    ports: state.value.ports.map(({ key: _key, ...p }) => ({
      ...p,
      container_port: state.value.deploy_method === 'system' ? null : p.container_port,
    })),
    deploy_method: state.value.deploy_method,
    network_mode: isDocker.value ? state.value.network_mode : null,
    network_name: isDocker.value ? state.value.network_name : null,
    network_target_id: isDocker.value ? state.value.network_target_id : null,
    backup_method: state.value.backup_method,
    monitor_url: state.value.monitor_url.trim() || null,
    notes: state.value.notes,
  }
  let saved: Service
  try {
    saved = props.service
      ? await unwrap(api.PUT('/api/services/{service_id}', { params: { path: { service_id: props.service.id } }, body }))
      : await unwrap(api.POST('/api/services', { body }))
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    state.value.error = { field: e.field, message: e.field === 'monitor_url' ? '網址需以 http:// 或 https:// 開頭' : e.message }
    return
  }
  show.value = false
  emit('saved', saved)
}
</script>

<template>
  <NModal v-model:show="show" preset="card" :title="service ? '編輯服務' : '新增服務'" class="dialog-lg">
    <form @submit.prevent="save">
      <NForm label-placement="top">
        <NFormItem label="名稱" :feedback="feedback('name')" :validation-status="feedback('name') ? 'error' : undefined">
          <NInput v-model:value="state.name" placeholder="例：Uptime Kuma" :input-props="{ name: 'service-name' }" />
        </NFormItem>
        <NFormItem label="執行主機">
          <NSelect v-model:value="state.host_device_id" :options="hostOptions" filterable data-testid="service-host" />
        </NFormItem>
        <NFormItem label="部署方式" :feedback="deployWarning ? `系統服務沒有${deployWarning}，儲存時會清除` : undefined" :validation-status="deployWarning ? 'warning' : undefined">
          <NRadioGroup v-model:value="state.deploy_method">
            <NRadioButton v-for="o in toOptions(DEPLOY_LABELS)" :key="o.value" :value="o.value" :label="o.label" />
          </NRadioGroup>
        </NFormItem>

        <div v-if="isDocker" class="network" data-testid="network-editor">
          <NFormItem label="網路模式" :feedback="feedback('network_mode')" :validation-status="feedback('network_mode') ? 'error' : undefined">
            <NSelect v-model:value="state.network_mode" :options="toOptions(NETWORK_MODE_LABELS)" placeholder="未指定" clearable data-testid="network-mode" />
          </NFormItem>
          <NFormItem v-if="state.network_mode === 'custom'" label="網路名稱" :feedback="feedback('network_name')" :validation-status="feedback('network_name') ? 'error' : undefined">
            <NInput v-model:value="state.network_name" placeholder="例：proxy" :input-props="{ name: 'network-name' }" />
          </NFormItem>
          <NFormItem v-if="sharesNetwork" label="共用網路的服務（同主機）" :feedback="feedback('network_target_id')" :validation-status="feedback('network_target_id') ? 'error' : undefined">
            <NSelect v-model:value="state.network_target_id" :options="targetOptions" filterable data-testid="network-target" />
          </NFormItem>
          <p v-if="syntax" class="muted hint"><code data-testid="network-syntax">{{ syntax }}</code><template v-if="sharesNetwork">：主機 Port 由共用的服務發布，映射仍登記在本服務。</template></p>
        </div>

        <fieldset class="ports" data-testid="port-editor">
          <legend>連接埠</legend>
          <p class="muted hint">每筆填主機 Port 或容器 Port（至少一個）。應用協定為 HTTP／HTTPS 的主機 Port 才會產生內網網址建議。</p>
          <div v-for="(p, i) in state.ports" :key="p.key" class="port-row" data-testid="port-row">
            <NFormItem label="用途" :feedback="feedback(`ports.${i}.purpose`)" :validation-status="feedback(`ports.${i}.purpose`) ? 'error' : undefined">
              <NInput v-model:value="p.purpose" placeholder="例：管理介面" :input-props="{ 'aria-label': `第 ${i + 1} 筆用途` }" />
            </NFormItem>
            <NFormItem label="主機 Port" :feedback="feedback(`ports.${i}.host_port`)" :validation-status="feedback(`ports.${i}.host_port`) ? 'error' : undefined">
              <NInputNumber v-model:value="p.host_port" :min="1" :max="65535" :show-button="false" clearable :input-props="{ 'aria-label': `第 ${i + 1} 筆主機 Port` }" />
            </NFormItem>
            <NFormItem v-if="state.deploy_method === 'docker'" label="容器 Port" :feedback="feedback(`ports.${i}.container_port`)" :validation-status="feedback(`ports.${i}.container_port`) ? 'error' : undefined">
              <NInputNumber v-model:value="p.container_port" :min="1" :max="65535" :show-button="false" clearable :input-props="{ 'aria-label': `第 ${i + 1} 筆容器 Port` }" />
            </NFormItem>
            <NFormItem label="傳輸">
              <NSelect v-model:value="p.transport" :options="toOptions(TRANSPORT_LABELS)" :data-control-label="`第 ${i + 1} 筆傳輸協定`" />
            </NFormItem>
            <NFormItem label="應用協定">
              <NSelect v-model:value="p.app_protocol" :options="toOptions(APP_PROTOCOL_LABELS)" :data-control-label="`第 ${i + 1} 筆應用協定`" />
            </NFormItem>
            <NFormItem label="備註" class="port-notes">
              <NInput v-model:value="p.notes" :input-props="{ 'aria-label': `第 ${i + 1} 筆備註` }" />
            </NFormItem>
            <NButton quaternary class="remove" :aria-label="`移除第 ${i + 1} 筆連接埠`" @click="state.ports.splice(i, 1)">移除</NButton>
          </div>
          <NButton size="small" @click="addPort">新增連接埠</NButton>
        </fieldset>
        <p class="muted hint">存取網址與對外範圍改在「存取網址」登記，儲存後可在服務頁新增或採用內網建議。</p>
        <NFormItem label="監控網址（Uptime Kuma）" :feedback="feedback('monitor_url')" :validation-status="feedback('monitor_url') ? 'error' : undefined">
          <NInput v-model:value="state.monitor_url" placeholder="https://status.example.com/..." />
        </NFormItem>
        <NFormItem label="備份方式"><NInput v-model:value="state.backup_method" /></NFormItem>
        <NFormItem label="備註"><NInput v-model:value="state.notes" type="textarea" :autosize="{ minRows: 1, maxRows: 4 }" /></NFormItem>
      </NForm>
      <p v-if="state.error && !state.error.field" class="error" role="alert">{{ state.error.message }}</p>
      <div class="actions">
        <NButton @click="show = false">取消</NButton>
        <NButton type="primary" attr-type="submit" :disabled="!state.name.trim() || !state.host_device_id">儲存服務</NButton>
      </div>
    </form>
  </NModal>
</template>

<style scoped>
/* 連接埠逐列編輯：寬螢幕一列排開，窄螢幕自動換行成兩欄；備註佔滿整列 */
.ports {
  border: 1px solid var(--line);
  border-radius: var(--radius-panel);
  padding: 8px 16px 16px;
  margin: 0 0 16px;
  min-width: 0;
}

.ports legend {
  padding: 0 4px;
  font-weight: 600;
}

.network {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(220px, 100%), 1fr));
  column-gap: 12px;
}

.network .hint {
  grid-column: 1 / -1;
  overflow-wrap: anywhere;
}

.port-row {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(110px, 100%), 1fr));
  column-gap: 12px;
  align-items: start;
  padding: 8px 0;
  border-bottom: 1px solid var(--line);
  margin-bottom: 8px;
}

.port-row :deep(.n-input-number) {
  width: 100%;
}

.port-notes {
  grid-column: 1 / -2;
}

.remove {
  align-self: center;
}

.hint {
  margin: -8px 0 16px;
  font-size: var(--text-sm);
}

.actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
