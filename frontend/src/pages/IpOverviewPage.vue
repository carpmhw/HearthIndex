<script setup lang="ts">
import { NButton, NForm, NFormItem, NModal, NRadioButton, NRadioGroup, NSelect, NSkeleton, useMessage } from 'naive-ui'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import AddressTape from '../components/AddressTape.vue'
import { useIsMobile } from '../composables/useIsMobile'
import { ADDRESS_STATUS_LABELS, toOptions } from '../utils/format'

type Address = Schemas['AddressOut']

const route = useRoute()
const router = useRouter()
const message = useMessage()
const isMobile = useIsMobile()
const networks = ref<Schemas['NetworkOut'][]>([])
const overview = ref<Schemas['NetworkOverviewOut'] | null>(null)
const networkId = ref<number | null>(Number(route.query.network) || null)
const zoneId = ref<number | null>(Number(route.query.zone) || null)
const status = ref<string | null>(null)
const view = ref<'grid' | 'list'>(isMobile.value ? 'list' : 'grid')

// 載入選定網段的總覽，並把網段與分區寫回網址，方便從關聯圖直接連進來。
async function load() {
  if (!networkId.value) return
  overview.value = await unwrap(api.GET('/api/networks/{network_id}/overview', { params: { path: { network_id: networkId.value } } }))
  router.replace({ query: { network: networkId.value, ...(zoneId.value ? { zone: zoneId.value } : {}) } })
}

onMounted(async () => {
  networks.value = await unwrap(api.GET('/api/networks'))
  networkId.value ??= networks.value[0]?.id ?? null
  await load()
})
watch(networkId, () => {
  zoneId.value = null
  load()
})
watch(zoneId, load)

const zoneOptions = computed(() => (networks.value.find((n) => n.id === networkId.value)?.zones ?? []).map((z) => ({ label: `${z.name}（${z.range_label}）`, value: z.id })))

const visible = computed(() =>
  (overview.value?.addresses ?? []).filter((a) => (!zoneId.value || a.zone_id === zoneId.value) && (!status.value || a.status === status.value)),
)

// 每個位址最後一段數字，用於格狀檢視。
const octet = (ip: string) => ip.split('.')[3]
const SHORT: Record<string, string> = { anomaly: '異', assigned: '用', unregistered: '未', free: '空' }

// 點擊位址：已配置或異常前往設備、未登記佔用前往待確認清單、可用位址開啟「配置給…」。
function open(address: Address) {
  if (address.status === 'free') {
    openAssign(address)
  } else if (address.status === 'unregistered') {
    router.push('/discovered')
  } else if (address.device_id) {
    router.push(`/devices/${address.device_id}`)
  }
}

const assign = reactive({ show: false, ip: '', device_id: null as number | null, interface_id: null as number | 'new' | null, error: '' })
const devices = ref<Schemas['DeviceOut'][]>([])

async function openAssign(address: Address) {
  Object.assign(assign, { show: true, ip: address.ip, device_id: null, interface_id: null, error: '' })
  devices.value = await unwrap(api.GET('/api/devices'))
}

const interfaceOptions = computed(() => [
  ...(devices.value.find((d) => d.id === assign.device_id)?.interfaces ?? []).map((i) => ({ label: `${i.label || '網卡'}：${i.mac ?? 'MAC 未填'}`, value: i.id })),
  { label: '新增一張網卡', value: 'new' as const },
])

// 配置 IP：需要時先建立網卡，再建立 IP 配置（沿用重複與網段檢查），完成後即時更新總覽。
async function submitAssign() {
  assign.error = ''
  try {
    let interfaceId = assign.interface_id
    if (interfaceId === 'new') {
      const created = await unwrap(api.POST('/api/devices/{device_id}/interfaces', { params: { path: { device_id: assign.device_id as number } }, body: { connection_type: 'wired' } }))
      interfaceId = created.id
    }
    await unwrap(
      api.POST('/api/interfaces/{interface_id}/ip-assignments', {
        params: { path: { interface_id: interfaceId as number } },
        body: { ip: assign.ip, network_id: networkId.value, kind: 'dhcp_reservation' },
      }),
    )
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    assign.error = e.message
    return
  }
  assign.show = false
  message.success(`已配置 ${assign.ip}`)
  await load()
}
</script>

<template>
  <div class="stack">
    <div class="page-head">
      <h1 class="page-title">IP 總覽</h1>
    </div>

    <div class="panel filters">
      <NSelect v-model:value="networkId" data-control-label="網段" :options="networks.map((n) => ({ label: `${n.name}（${n.cidr}）`, value: n.id }))" class="network" />
      <NSelect v-model:value="zoneId" :options="zoneOptions" data-control-label="分區" placeholder="全部分區" clearable class="filter" data-testid="zone-filter" />
      <NSelect v-model:value="status" :options="toOptions(ADDRESS_STATUS_LABELS)" data-control-label="狀態" placeholder="全部狀態" clearable class="filter" data-testid="status-filter" />
      <NRadioGroup v-model:value="view" size="small">
        <NRadioButton value="grid" label="格狀" />
        <NRadioButton value="list" label="清單" />
      </NRadioGroup>
    </div>

    <NSkeleton v-if="!overview" text :repeat="6" />
    <template v-else>
      <section class="stats" aria-label="分區統計">
        <div v-for="z in overview.zones" :key="z.zone_id ?? 'outside'" class="panel stat">
          <div class="stat-name">{{ z.name }} <span class="muted">{{ z.range_label }}</span></div>
          <div class="bar" role="img" :aria-label="`已配置 ${z.assigned}，共 ${z.total}`"><span :style="{ width: `${z.total ? (z.assigned / z.total) * 100 : 0}%` }" /></div>
          <div class="muted small" :data-testid="`zone-stat-${z.name}`">已配置 {{ z.assigned }}／可用 {{ z.available }}／共 {{ z.total }}</div>
        </div>
      </section>

      <div class="legend muted small">
        <span v-for="(label, key) in ADDRESS_STATUS_LABELS" :key="key" class="legend-item"><span class="swatch" :class="`s-${key}`">{{ SHORT[key] }}</span>{{ label }}</span>
      </div>

      <div v-if="view === 'grid'" class="grid" data-testid="ip-grid">
        <button
          v-for="a in visible"
          :key="a.ip"
          class="cell"
          :class="`s-${a.status}`"
          :title="`${a.ip}：${ADDRESS_STATUS_LABELS[a.status]}${a.device_name ? `，${a.device_name}` : ''}${a.note ? `（${a.note}）` : ''}`"
          :aria-label="`${a.ip} ${ADDRESS_STATUS_LABELS[a.status]}${a.device_name ? ` ${a.device_name}` : ''}`"
          @click="open(a)"
        >
          <span class="num">{{ octet(a.ip) }}</span><span class="tag">{{ SHORT[a.status] }}</span>
        </button>
      </div>
      <ul v-else class="panel list" data-testid="ip-list">
        <li v-for="a in visible" :key="a.ip">
          <button class="row" @click="open(a)">
            <AddressTape :value="a.ip" />
            <span class="status" :class="`t-${a.status}`">{{ ADDRESS_STATUS_LABELS[a.status] }}</span>
            <span>{{ a.device_name ?? '' }}</span>
            <span class="muted small">{{ a.zone_name ?? '不屬任何分區' }}{{ a.note ? `，${a.note}` : '' }}</span>
          </button>
        </li>
      </ul>
    </template>

    <NModal v-model:show="assign.show" preset="card" :title="`配置 ${assign.ip}`" class="dialog-sm">
      <form @submit.prevent="submitAssign">
        <NForm label-placement="top">
          <NFormItem label="設備">
            <NSelect v-model:value="assign.device_id" :options="devices.map((d) => ({ label: `${d.name}（${d.type_name}）`, value: d.id }))" filterable data-testid="assign-device" @update:value="assign.interface_id = null" />
          </NFormItem>
          <NFormItem v-if="assign.device_id" label="網卡">
            <NSelect v-model:value="assign.interface_id" :options="interfaceOptions" data-testid="assign-interface" />
          </NFormItem>
        </NForm>
        <p v-if="assign.error" class="error" role="alert">{{ assign.error }}</p>
        <div class="actions">
          <NButton type="primary" attr-type="submit" :disabled="!assign.device_id || !assign.interface_id">配置 IP</NButton>
        </div>
      </form>
    </NModal>
  </div>
</template>

<style scoped>
.filters {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}

.network {
  width: 240px;
}

.filter {
  width: 170px;
}

.stats {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 12px;
}

.stat {
  padding: 12px 14px;
}

.stat-name {
  font-weight: 600;
}

.bar {
  height: 6px;
  background: var(--track);
  border-radius: 3px;
  margin: 8px 0 6px;
  overflow: hidden;
}

.bar span {
  display: block;
  height: 100%;
  background: var(--primary);
}

.legend {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
}

.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.swatch {
  display: inline-grid;
  place-items: center;
  width: 20px;
  height: 20px;
  border-radius: 3px;
  font-size: 0.75rem;
}

.grid {
  display: grid;
  grid-template-columns: repeat(16, minmax(0, 1fr));
  gap: 4px;
}

.cell {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 4px 0;
  border: 1px solid transparent;
  border-radius: 4px;
  font: inherit;
  cursor: pointer;
}

.num {
  font-family: var(--font-mono);
  font-size: var(--text-aux);
}

.tag {
  font-size: 0.7rem;
}

/* 狀態同時以顏色與文字（用、異、未、空）區分 */
.s-free {
  background: var(--surface-muted);
  border-color: var(--line);
  color: var(--ink-soft);
}

.s-assigned {
  background: var(--tape);
  border-color: var(--tape-edge);
  color: var(--tape-ink);
}

.s-anomaly {
  background: var(--status-anomaly-bg);
  border-color: var(--status-anomaly-edge);
  color: var(--status-anomaly-ink);
}

.s-unregistered {
  background: var(--status-unregistered-bg);
  border-color: var(--status-unregistered-edge);
  color: var(--status-unregistered-ink);
}

.list {
  list-style: none;
  margin: 0;
}

.row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 12px;
  width: 100%;
  padding: 8px 0;
  border: 0;
  border-bottom: 1px solid var(--line);
  background: none;
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.status {
  font-weight: 600;
  font-size: var(--text-aux);
}

.t-anomaly {
  color: var(--danger);
}

.t-unregistered {
  color: var(--primary);
}

.t-free {
  color: var(--ink-soft);
}

.actions {
  display: flex;
  justify-content: flex-end;
}

@media (max-width: 767px) {
  .grid {
    grid-template-columns: repeat(8, minmax(0, 1fr));
  }

  .network,
  .filter {
    flex: 1 1 100%;
    width: auto;
  }
}
</style>
