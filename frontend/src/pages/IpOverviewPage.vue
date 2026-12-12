<script setup lang="ts">
import { NButton, NForm, NFormItem, NInput, NModal, NRadioButton, NRadioGroup, NSelect, NSkeleton, useMessage } from 'naive-ui'
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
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
// 狀態條件：四種位址狀態之一，或 'used'（已使用＝所有非可用狀態）；捷徑與下拉選單共用這個值
const status = ref<string | null>(null)
const view = ref<'grid' | 'list'>(isMobile.value ? 'list' : 'grid')
// 搜尋：IP 或設備名稱的部分比對；兩種檢視共用
const keyword = ref('')
// 精確定位的位址與定位失敗時的提示
const located = ref<string | null>(null)
const locateHint = ref('')
// 因分區或狀態篩選而定位失敗的位址；只有這種失敗會在篩選改變後重新判斷，格式與網段錯誤不受篩選影響
const hiddenTarget = ref<string | null>(null)
// 分區統計預設桌面展開、手機收合
const showZoneStats = ref(!isMobile.value)

const STATUS_SHORTCUTS: { value: string | null; label: string }[] = [
  { value: null, label: '全部' },
  { value: 'assigned', label: '已配置' },
  { value: 'free', label: '可用' },
  { value: 'anomaly', label: '異常' },
  { value: 'unregistered', label: '未登記佔用' },
  { value: 'used', label: '已使用' },
]
const statusOptions = [...toOptions(ADDRESS_STATUS_LABELS), { label: '已使用', value: 'used' }]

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
// 換網段時舊的分區、狀態、搜尋與定位都不適用，一併清空
watch(networkId, () => {
  zoneId.value = null
  status.value = null
  keyword.value = ''
  located.value = null
  locateHint.value = ''
  hiddenTarget.value = null
  load()
})
// 改了搜尋字就取消上一次的定位標示與提示
watch(keyword, () => {
  located.value = null
  locateHint.value = ''
  hiddenTarget.value = null
})
watch(zoneId, load)

const zoneOptions = computed(() => (networks.value.find((n) => n.id === networkId.value)?.zones ?? []).map((z) => ({ label: `${z.name}（${z.range_label}）`, value: z.id })))

// 分區與狀態條件（不含搜尋）；定位時用來判斷位址是否被篩選排除
function passesFilters(a: Address): boolean {
  if (zoneId.value && a.zone_id !== zoneId.value) return false
  if (status.value === 'used') return a.status !== 'free'
  return !status.value || a.status === status.value
}

// 搜尋去頭尾空白；IP 部分比對，設備名稱不分英文大小寫
function matchesKeyword(a: Address): boolean {
  const q = keyword.value.trim().toLowerCase()
  return !q || a.ip.includes(q) || (a.device_name ?? '').toLowerCase().includes(q)
}

const visible = computed(() => (overview.value?.addresses ?? []).filter((a) => passesFilters(a) && matchesKeyword(a)))

// 定位的位址被篩掉（例如配置後狀態改變）時取消標示
watch(visible, (list) => {
  if (located.value && !list.some((a) => a.ip === located.value)) located.value = null
})

// 調整分區或狀態後，被篩選隱藏的目標若已可見就撤下提示，避免提示與結果矛盾；
// 刻意不自動重新定位或移動焦點，使用者再按定位才聚焦。仍被排除時保留提示
watch([zoneId, status], () => {
  const address = overview.value?.addresses.find((a) => a.ip === hiddenTarget.value)
  if (!address || !passesFilters(address)) return
  locateHint.value = ''
  hiddenTarget.value = null
})

// 全網段四類位址數量，由完整位址清單計算（不受分區、狀態、搜尋影響），合計等於主機數
const counts = computed(() => {
  const result: Record<string, number> = { assigned: 0, anomaly: 0, unregistered: 0, free: 0 }
  for (const a of overview.value?.addresses ?? []) result[a.status]++
  return result
})

const IPV4 = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/

// 精確定位：只接受完整 IPv4；依序判斷格式、是否為本網段的主機位址、是否被分區或狀態篩掉。
// 找到就捲動到該位址、聚焦並標示；不開啟配置、不跳頁、不改篩選
async function locate() {
  located.value = null
  hiddenTarget.value = null
  const q = keyword.value.trim()
  const parts = IPV4.exec(q)
  if (!parts || parts.slice(1).some((n) => Number(n) > 255)) {
    locateHint.value = '請輸入完整的 IPv4 位址，例如 192.168.50.2'
    return
  }
  const address = overview.value?.addresses.find((a) => a.ip === q)
  if (!address) {
    locateHint.value = `${q} 不在 ${overview.value?.cidr} 的可用主機範圍，請確認網段`
    return
  }
  if (!passesFilters(address)) {
    locateHint.value = `${q} 被目前的分區或狀態篩選隱藏，請調整篩選後再定位`
    hiddenTarget.value = q
    return
  }
  locateHint.value = ''
  located.value = q
  await nextTick()
  const el = document.querySelector<HTMLElement>(`[data-ip="${q}"]`)
  el?.scrollIntoView({ block: 'center' })
  el?.focus()
}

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
      <NSelect v-model:value="networkId" data-testid="network-filter" data-control-label="網段" :options="networks.map((n) => ({ label: `${n.name}（${n.cidr}）`, value: n.id }))" class="network" />
      <NSelect v-model:value="zoneId" :options="zoneOptions" data-control-label="分區" placeholder="全部分區" clearable class="filter" data-testid="zone-filter" />
      <NSelect v-model:value="status" :options="statusOptions" data-control-label="狀態" placeholder="全部狀態" clearable class="filter" data-testid="status-filter" />
      <NRadioGroup v-model:value="view" size="small">
        <NRadioButton value="grid" label="格狀" />
        <NRadioButton value="list" label="清單" />
      </NRadioGroup>
      <div class="shortcuts" role="group" aria-label="狀態捷徑">
        <NButton
          v-for="o in STATUS_SHORTCUTS"
          :key="o.label"
          size="small"
          :type="status === o.value ? 'primary' : 'default'"
          :secondary="status === o.value"
          :aria-pressed="status === o.value"
          @click="status = o.value"
        >
          {{ o.label }}
        </NButton>
      </div>
      <div class="search">
        <NInput
          v-model:value="keyword"
          placeholder="搜尋 IP 或設備…"
          clearable
          :input-props="{ 'aria-label': '搜尋 IP 或設備', 'aria-describedby': 'locate-hint' }"
          @keydown.enter.prevent="locate"
        />
        <NButton @click="locate">定位</NButton>
      </div>
      <p v-if="locateHint" id="locate-hint" class="hint" role="status" data-testid="locate-hint">{{ locateHint }}</p>
    </div>

    <NSkeleton v-if="!overview" text :repeat="6" />
    <template v-else>
      <!-- 全網段摘要：不受分區與搜尋影響；色票同時作為格狀檢視的圖例 -->
      <section class="panel summary" data-testid="ip-summary" aria-label="網段摘要">
        <span class="summary-total">主機 {{ overview.addresses.length }}</span>
        <span v-for="(label, key) in ADDRESS_STATUS_LABELS" :key="key" class="summary-item">
          <span class="swatch" :class="`s-${key}`">{{ SHORT[key] }}</span>{{ label }}
          <strong :data-testid="`count-${key}`">{{ counts[key] }}</strong>
        </span>
      </section>

      <NButton quaternary size="small" class="stats-toggle" :aria-expanded="showZoneStats" aria-controls="zone-stats" @click="showZoneStats = !showZoneStats">
        分區統計（{{ showZoneStats ? '收合' : '展開' }}）
      </NButton>
      <section v-show="showZoneStats" id="zone-stats" class="stats" aria-label="分區統計">
        <div v-for="z in overview.zones" :key="z.zone_id ?? 'outside'" class="panel stat">
          <div class="stat-name">{{ z.name }} <span class="muted">{{ z.range_label }}</span></div>
          <div class="bar" role="img" :aria-label="`已配置 ${z.assigned}，共 ${z.total}`"><span :style="{ width: `${z.total ? (z.assigned / z.total) * 100 : 0}%` }" /></div>
          <div class="muted small" :data-testid="`zone-stat-${z.name}`">已配置 {{ z.assigned }}／可用 {{ z.available }}／共 {{ z.total }}</div>
        </div>
      </section>

      <p v-if="visible.length === 0" class="panel muted" data-testid="ip-empty">沒有符合條件的位址。可清除搜尋或調整分區、狀態。</p>
      <div v-else-if="view === 'grid'" class="grid" data-testid="ip-grid">
        <button
          v-for="a in visible"
          :key="a.ip"
          class="cell"
          :class="[`s-${a.status}`, { located: located === a.ip }]"
          :data-ip="a.ip"
          :title="`${a.ip}：${ADDRESS_STATUS_LABELS[a.status]}${a.device_name ? `，${a.device_name}` : ''}${a.note ? `（${a.note}）` : ''}`"
          :aria-label="`${a.ip} ${ADDRESS_STATUS_LABELS[a.status]}${a.device_name ? ` ${a.device_name}` : ''}`"
          @click="open(a)"
        >
          <span class="num">{{ octet(a.ip) }}</span><span class="tag">{{ SHORT[a.status] }}</span>
        </button>
      </div>
      <ul v-else class="panel list" data-testid="ip-list">
        <li v-for="a in visible" :key="a.ip">
          <button class="row" :class="{ located: located === a.ip }" :data-ip="a.ip" @click="open(a)">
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

.shortcuts {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  flex-basis: 100%;
}

.search {
  display: flex;
  flex: 1 1 280px;
  gap: 8px;
}

.hint {
  flex-basis: 100%;
  margin: 0;
  color: var(--amber-ink);
  font-size: var(--text-sm);
}

/* 全網段摘要：主機數與四類位址數量，一列排開、窄螢幕換行 */
.summary {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 20px;
}

.summary-total {
  font-weight: 600;
}

.summary-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-sm);
}

.stats-toggle {
  align-self: flex-start;
}

/* 精確定位的位址：主色外框，鍵盤焦點仍有全域外框 */
.located {
  outline: 2px solid var(--primary);
  outline-offset: 2px;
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
