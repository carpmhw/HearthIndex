<script setup lang="ts">
import { NAlert, NButton, NCheckbox, NForm, NFormItem, NInput, NModal, NRadio, NRadioButton, NRadioGroup, NSelect, NSkeleton, useMessage } from 'naive-ui'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import AddressTape from '../components/AddressTape.vue'
import { useCatalog } from '../composables/useCatalog'
import { formatDateTime } from '../utils/format'

type Host = Schemas['DiscoveredOut']
type Status = 'pending' | 'ignored' | 'bound'

const message = useMessage()
const catalog = useCatalog()
const tab = ref<Status>('pending')
const hosts = ref<Host[] | null>(null)
const devices = ref<Schemas['DeviceOut'][]>([])

// 依頁籤載入清單。
async function load() {
  hosts.value = null
  hosts.value = await unwrap(api.GET('/api/discovered-hosts', { params: { query: { status: tab.value } } }))
}

watch(tab, load)
onMounted(async () => {
  await Promise.all([load(), catalog.reload()])
})

// 執行一個處理動作；成功後重新整理清單，錯誤顯示後端訊息。
async function act(action: () => Promise<unknown>, done: string) {
  try {
    await action()
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    message.error(e.message)
    return false
  }
  message.success(done)
  await load()
  return true
}

const ignore = (h: Host) =>
  act(() => unwrap(api.POST('/api/discovered-hosts/{host_id}/ignore', { params: { path: { host_id: h.id } } })), '已忽略')
const unignore = (h: Host) =>
  act(() => unwrap(api.POST('/api/discovered-hosts/{host_id}/unignore', { params: { path: { host_id: h.id } } })), '已移回待確認')

// 登記為新設備：只需要名稱與類型，MAC 與最近 IP 由系統帶入。
const register = reactive({ show: false, host: null as Host | null, name: '', type_id: null as number | null, create_ip: true })

function openRegister(h: Host) {
  Object.assign(register, { show: true, host: h, name: '', type_id: null, create_ip: Boolean(h.last_ip) })
}

async function submitRegister() {
  const host = register.host as Host
  const ok = await act(
    () =>
      unwrap(
        api.POST('/api/discovered-hosts/{host_id}/register', {
          params: { path: { host_id: host.id } },
          body: {
            device: {
              name: register.name,
              type_id: register.type_id as number,
              status: 'active',
              power_supply: 'unknown',
              confidence: 'unknown',
              purchase_date_precision: 'unknown',
              purchase_date_unavailable: false,
              attributes: {},
              notes: host.vendor ? `廠牌：${host.vendor}` : null,
            },
            connection_type: 'wired',
            create_ip: register.create_ip,
          },
        }),
      ),
    `已登記「${register.name}」`,
  )
  if (ok) register.show = false
}

// 綁到既有設備：新增一張網卡，或取代某張網卡的 MAC（例如手機換了 MAC）。
const bind = reactive({ show: false, host: null as Host | null, device_id: null as number | null, mode: 'new' as 'new' | 'replace', interface_id: null as number | null })

async function openBind(h: Host) {
  Object.assign(bind, { show: true, host: h, device_id: null, mode: 'new', interface_id: null })
  devices.value = await unwrap(api.GET('/api/devices'))
}

const deviceOptions = computed(() => devices.value.map((d) => ({ label: `${d.name}（${d.type_name}）`, value: d.id })))
const interfaceOptions = computed(() =>
  (devices.value.find((d) => d.id === bind.device_id)?.interfaces ?? []).map((i) => ({
    label: `${i.label || '網卡'}：${i.mac ?? 'MAC 未填'}`,
    value: i.id,
  })),
)

async function submitBind() {
  const host = bind.host as Host
  const ok = await act(
    () =>
      unwrap(
        api.POST('/api/discovered-hosts/{host_id}/bind', {
          params: { path: { host_id: host.id } },
          body: { device_id: bind.device_id as number, interface_id: bind.mode === 'replace' ? bind.interface_id : null },
        }),
      ),
    '已綁定',
  )
  if (ok) bind.show = false
}
</script>

<template>
  <div class="stack">
    <div class="page-head">
      <h1 class="page-title">待確認設備</h1>
    </div>
    <p class="muted">掃描時看到、但還沒登記的設備。逐一登記、綁到既有設備，或忽略訪客的裝置。</p>

    <NRadioGroup v-model:value="tab" aria-label="顯示狀態">
      <NRadioButton value="pending" label="待確認" />
      <NRadioButton value="ignored" label="已忽略" />
      <NRadioButton value="bound" label="已綁定" />
    </NRadioGroup>

    <NSkeleton v-if="!hosts" text :repeat="4" />
    <div v-else-if="hosts.length === 0" class="panel muted">
      {{ tab === 'pending' ? '目前沒有待確認的設備。' : tab === 'ignored' ? '沒有已忽略的設備。' : '還沒有綁定紀錄。' }}
    </div>
    <ul v-else class="hosts" data-testid="discovered-list">
      <li v-for="h in hosts" :key="h.id" class="panel host">
        <div class="host-main">
          <div class="addresses">
            <AddressTape :value="h.mac" :private="h.is_private_mac" />
            <AddressTape v-if="h.last_ip" :value="h.last_ip" />
          </div>
          <div class="muted meta">
            廠牌：{{ h.vendor ?? '不明' }}　首次 {{ formatDateTime(h.first_seen_at) }}　最後 {{ formatDateTime(h.last_seen_at) }}
          </div>
          <p v-if="h.is_private_mac && tab === 'pending'" class="warn">
            私人隨機 MAC：這台裝置可能每次連線都換 MAC。若是自己的手機，請到 Wi-Fi 設定改用固定 MAC，否則 DHCP 保留會失效。
          </p>
          <p v-if="h.device_name">已綁定到 <RouterLink :to="`/devices/${h.device_id}`">{{ h.device_name }}</RouterLink></p>
        </div>
        <div v-if="tab === 'pending'" class="host-actions">
          <NButton size="small" type="primary" @click="openRegister(h)">登記為新設備</NButton>
          <NButton size="small" @click="openBind(h)">綁到既有設備</NButton>
          <NButton size="small" quaternary @click="ignore(h)">忽略</NButton>
        </div>
        <div v-else-if="tab === 'ignored'" class="host-actions">
          <NButton size="small" @click="unignore(h)">取消忽略</NButton>
        </div>
      </li>
    </ul>

    <NModal v-model:show="register.show" preset="card" title="登記為新設備" class="dialog-sm">
      <form @submit.prevent="submitRegister">
        <p v-if="register.host" class="addresses">
          <AddressTape :value="register.host.mac" :private="register.host.is_private_mac" />
          <AddressTape v-if="register.host.last_ip" :value="register.host.last_ip" />
        </p>
        <NForm label-placement="top">
          <NFormItem label="名稱"><NInput v-model:value="register.name" :input-props="{ name: 'register-name' }" /></NFormItem>
          <NFormItem label="類型">
            <NSelect v-model:value="register.type_id" :options="catalog.typeOptions.value" filterable data-testid="register-type" />
          </NFormItem>
          <NCheckbox v-if="register.host?.last_ip" v-model:checked="register.create_ip">以 {{ register.host.last_ip }} 建立 DHCP 保留紀錄</NCheckbox>
        </NForm>
        <div class="actions">
          <NButton type="primary" attr-type="submit" :disabled="!register.name.trim() || !register.type_id">登記設備</NButton>
        </div>
      </form>
    </NModal>

    <NModal v-model:show="bind.show" preset="card" title="綁到既有設備" class="dialog-sm">
      <form @submit.prevent="submitBind">
        <NForm label-placement="top">
          <NFormItem label="設備">
            <NSelect v-model:value="bind.device_id" :options="deviceOptions" filterable data-testid="bind-device" @update:value="bind.interface_id = null" />
          </NFormItem>
          <NFormItem label="方式">
            <NRadioGroup v-model:value="bind.mode">
              <NRadio value="new">新增一張網卡</NRadio>
              <NRadio value="replace" :disabled="interfaceOptions.length === 0">取代既有網卡的 MAC</NRadio>
            </NRadioGroup>
          </NFormItem>
          <NFormItem v-if="bind.mode === 'replace'" label="要取代的網卡">
            <NSelect v-model:value="bind.interface_id" :options="interfaceOptions" data-testid="bind-interface" />
          </NFormItem>
        </NForm>
        <NAlert v-if="bind.mode === 'replace'" type="info" :bordered="false">適用於手機更換了 MAC 的情況：網卡改用新的 MAC，其 IP 配置保持不變。</NAlert>
        <div class="actions">
          <NButton type="primary" attr-type="submit" :disabled="!bind.device_id || (bind.mode === 'replace' && !bind.interface_id)">綁定</NButton>
        </div>
      </form>
    </NModal>
  </div>
</template>

<style scoped>
.hosts {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.host {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 12px;
}

.host-main {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.addresses {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 0 0 12px;
}

.host-main .addresses {
  margin: 0;
}

.meta {
  font-size: var(--text-aux);
}

.warn {
  margin: 0;
  color: var(--amber-ink);
  background: var(--amber-soft);
  border-radius: 4px;
  padding: 4px 8px;
  font-size: var(--text-aux);
}

.host-main p {
  margin: 0;
}

.host-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  gap: 6px;
}

.actions {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
</style>
