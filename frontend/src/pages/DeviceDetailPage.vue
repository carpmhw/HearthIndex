<script setup lang="ts">
import { NButton, NInput, NPopover, NSkeleton, NTag, useDialog, useMessage } from 'naive-ui'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch, watchEffect } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError, api, toApiError, unwrap, type Schemas } from '../api/client'
import { pageDetail } from '../router'
import DeviceIcon from '../components/DeviceIcon.vue'
import DeviceSequenceNav from '../components/DeviceSequenceNav.vue'
import AddressTape from '../components/AddressTape.vue'
import ImpactDialog from '../components/ImpactDialog.vue'
import InterfaceDialog from '../components/InterfaceDialog.vue'
import IpAssignmentDialog from '../components/IpAssignmentDialog.vue'
import PresenceBadge from '../components/PresenceBadge.vue'
import { useCatalog } from '../composables/useCatalog'
import { useIsMobile } from '../composables/useIsMobile'
import { deviceListSession } from '../deviceListSession'
import {
  CONFIDENCE_LABELS,
  CONNECTION_LABELS,
  IP_KIND_LABELS,
  MISSING_LABELS,
  ACCESS_SCOPE_LABELS,
  DEPLOY_LABELS,
  ROUTE_METHOD_LABELS,
  ROUTE_SCOPE_LABELS,
  RENEWAL_KIND_LABELS,
  STATUS_LABELS,
  formatBytes,
  formatDateTime,
  formatPurchaseDate,
  portLabel,
  POWER_SUPPLY_LABELS,
} from '../utils/format'
import type { DeviceIconKey } from '../utils/deviceIcons'

type InterfaceOut = Schemas['InterfaceOut']
type Assignment = Schemas['IpAssignmentOut']

const props = defineProps<{ id: number }>()
const router = useRouter()
const message = useMessage()
const dialog = useDialog()
const catalog = useCatalog()
const isMobile = useIsMobile()

const device = ref<Schemas['DeviceOverviewOut'] | null>(null)
// 非實體設備由後端推導的供電（跟隨宿主／由上層提供／未指定宿主）；實體設備為 null
const inherited = computed(() => device.value?.inherited_power ?? null)
const devices = ref<Schemas['DeviceOut'][]>([])
const impactOpen = ref(false)
const interfaceDialog = ref({ show: false, target: null as InterfaceOut | null })
const ipDialog = ref({ show: false, interfaceId: 0, target: null as Assignment | null })

// 重新載入設備總覽（網卡、IP 或附件變更後呼叫）；一次取得所有區塊。
async function load() {
  device.value = await unwrap(api.GET('/api/devices/{device_id}/overview', { params: { path: { device_id: props.id } } }))
}

// 分頁標題的設備名稱：只用已載入且與目前這台相符的資料（不用未儲存的表單或頁面上的文字）；
// 切換中仍留著上一台、或讀取失敗時都對不上，標題回到通用的「設備詳細」
watchEffect(() => {
  pageDetail.value = device.value?.id === props.id ? { path: `/devices/${props.id}`, name: device.value.name } : null
})
// 離開詳情就收回名稱，之後再回到同一台也要等重新載入才顯示
onBeforeUnmount(() => (pageDetail.value = null))

// 桌面分類分頁；手機不用分頁，所有分段依序列出。
type TabKey = 'overview' | 'network' | 'relations' | 'services' | 'purchase' | 'attachments'
const TABS: { key: TabKey; label: string }[] = [
  { key: 'overview', label: '總覽' },
  { key: 'network', label: '網路介面' },
  { key: 'relations', label: '關聯設備' },
  { key: 'services', label: '服務' },
  { key: 'purchase', label: '購買與保固' },
  { key: 'attachments', label: '附件' },
]
const tab = ref<TabKey>('overview')

// 分段是否顯示：手機全部顯示，桌面只顯示目前分頁的分段（v-if，隱藏的分頁不留可聚焦控制項）
function shows(key: TabKey): boolean {
  return isMobile.value || tab.value === key
}

// 分頁列的鍵盤操作（WAI-ARIA tabs，自動啟用）：左右鍵循環、Home／End 到頭尾，焦點跟著移到新分頁
function onTabKeydown(event: KeyboardEvent) {
  const index = TABS.findIndex((t) => t.key === tab.value)
  const next = { ArrowRight: index + 1, ArrowLeft: index - 1, Home: 0, End: TABS.length - 1 }[event.key]
  if (next === undefined) return
  event.preventDefault()
  tab.value = TABS[(next + TABS.length) % TABS.length].key
  nextTick(() => document.getElementById(`device-tab-${tab.value}`)?.focus())
}

// 「更多」選單：目前只有刪除。開啟時焦點移到第一個項目，Esc 關閉並回到按鈕
const moreOpen = ref(false)

function openMore() {
  moreOpen.value = true
  nextTick(() => document.getElementById('device-more-delete')?.focus())
}

function closeMore() {
  moreOpen.value = false
  document.getElementById('device-more')?.focus()
}

// 總覽與購買分頁的事實欄位；手機的「基本資料」分段兩組都列出
const basicFacts = computed(() =>
  device.value
    ? [
        { label: '型號', value: device.value.model ?? '—' },
        { label: '序號', value: device.value.serial_number_reason
          ? device.value.serial_number_reason === 'none' ? '無序號' : '無法確認'
          : device.value.serial_number ?? '—' },
        { label: '位置', value: device.value.location ?? '—' },
        { label: '資料可信度', value: CONFIDENCE_LABELS[device.value.confidence] },
      ]
    : [],
)
const purchaseFacts = computed(() =>
  device.value
    ? [
        { label: '購買日', value: device.value.purchase_date_unavailable
          ? '無法確認'
          : formatPurchaseDate(device.value.purchase_date, device.value.purchase_date_precision) },
        { label: '購買來源', value: device.value.purchase_source ?? '—' },
        { label: '價格', value: device.value.price === null ? '—' : String(device.value.price) },
        { label: '保固到期', value: device.value.warranty_expires_on ?? '—' },
      ]
    : [],
)

// 區塊預設展開規則：沒有資料的收合；窄螢幕只展開網路與服務，其餘收合以縮短頁面。
function openByDefault(section: string, count: number): boolean {
  if (count === 0) return false
  return !isMobile.value || section === 'network' || section === 'services'
}

// 子設備依類型分組，並顯示該類型前兩個有填的專屬欄位（例如硬碟容量與 SMART 狀態）。
const childGroups = computed(() => {
  const groups = new Map<string, { id: number; name: string; icon: DeviceIconKey; summary: string }[]>()
  for (const child of device.value?.children ?? []) {
    const defs = catalog.types.value.find((t) => t.name === child.type_name)?.field_definitions ?? []
    const summary = defs
      .filter((d) => child.attributes[d.key] !== undefined && child.attributes[d.key] !== null)
      .slice(0, 2)
      .map((d) => `${d.label} ${formatAttribute(child.attributes[d.key])}`)
      .join('，')
    const list = groups.get(child.type_name) ?? []
    list.push({ id: child.id, name: child.name, icon: child.icon, summary })
    groups.set(child.type_name, list)
  }
  return [...groups.entries()]
})

const uploading = ref(false)
const uploadNote = ref('')

// 上傳附件（可多選）；openapi-fetch 不處理 multipart，這裡直接用 fetch。逐檔上傳，失敗的檔案顯示原因。
async function upload(event: Event) {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  uploading.value = true
  for (const file of files) {
    const data = new FormData()
    data.append('file', file)
    if (uploadNote.value.trim()) data.append('description', uploadNote.value.trim())
    const response = await fetch(`/api/devices/${props.id}/attachments`, { method: 'POST', body: data, credentials: 'same-origin' })
    if (!response.ok) message.error(`${file.name}：${toApiError(response.status, await response.json()).message}`)
  }
  uploading.value = false
  uploadNote.value = ''
  input.value = ''
  await load()
}

function deleteAttachment(target: Schemas['AttachmentOut']) {
  dialog.warning({
    title: '刪除附件',
    content: `確定刪除「${target.original_name}」？`,
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      await unwrap(api.DELETE('/api/attachments/{attachment_id}', { params: { path: { attachment_id: target.id } } }))
      await load()
    },
  })
}

onMounted(async () => {
  await Promise.all([
    load(),
    catalog.reload(),
    unwrap(api.GET('/api/devices', { params: { query: { include_inactive: true } } })).then((d) => (devices.value = d)),
  ])
})
// 換一台設備時回到總覽；同一台重新載入（新增網卡、上傳附件）則停在原分頁
watch(
  () => props.id,
  () => {
    tab.value = 'overview'
    moreOpen.value = false
    load()
  },
)

// 類型目前定義的屬性依定義順序顯示；不在定義內的舊值另列為「其他屬性」。
const definedAttributes = computed(() => {
  const defs = catalog.typeById(device.value?.type_id)?.field_definitions ?? []
  return defs
    .filter((d) => device.value?.attributes[d.key] !== undefined)
    .map((d) => ({ label: d.label, value: formatAttribute(device.value?.attributes[d.key]) }))
})
const otherAttributes = computed(() => {
  const keys = new Set((catalog.typeById(device.value?.type_id)?.field_definitions ?? []).map((d) => d.key))
  return Object.entries(device.value?.attributes ?? {})
    .filter(([k]) => !keys.has(k))
    .map(([k, v]) => ({ label: k, value: formatAttribute(v) }))
})

function formatAttribute(value: unknown): string {
  if (typeof value === 'boolean') return value ? '是' : '否'
  return String(value)
}

// 刪除設備；被其他紀錄參照時把後端列出的參照者顯示出來。
function confirmDelete() {
  dialog.warning({
    title: '刪除設備',
    content: `確定刪除「${device.value?.name}」？其網卡、IP 配置與附件會一併刪除。`,
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      try {
        await unwrap(api.DELETE('/api/devices/{device_id}', { params: { path: { device_id: props.id } } }))
      } catch (e) {
        if (!(e instanceof ApiError)) throw e
        message.error(e.message, { duration: 6000 })
        return
      }
      message.success('已刪除')
      deviceListSession.removeFromSequence(props.id)
      router.push('/devices')
    },
  })
}

function deleteInterface(target: InterfaceOut) {
  dialog.warning({
    title: '刪除網卡',
    content: `確定刪除網卡${target.label ? `「${target.label}」` : ''}？其 IP 配置會一併刪除。`,
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      await unwrap(api.DELETE('/api/interfaces/{interface_id}', { params: { path: { interface_id: target.id } } }))
      await load()
    },
  })
}

function deleteAssignment(target: Assignment) {
  dialog.warning({
    title: '刪除 IP',
    content: `確定刪除 ${target.ip}？`,
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      await unwrap(api.DELETE('/api/ip-assignments/{assignment_id}', { params: { path: { assignment_id: target.id } } }))
      await load()
    },
  })
}
</script>

<template>
  <NSkeleton v-if="!device" text :repeat="8" />
  <div v-else class="stack">
    <DeviceSequenceNav :device-id="device.id" show-steps />
    <nav v-if="device.parent_chain.length" class="crumbs muted" aria-label="安裝位置">
      <template v-for="p in device.parent_chain" :key="p.id">
        <RouterLink :to="`/devices/${p.id}`">{{ p.name }}</RouterLink>
        <span aria-hidden="true">›</span>
      </template>
      <span>{{ device.name }}</span>
    </nav>
    <div class="page-head">
      <div>
        <h1 class="page-title title-with-icon"><DeviceIcon :icon="device.icon" :size="24" />{{ device.name }}</h1>
        <div class="muted subtitle" data-testid="device-summary">
          {{ device.category_name }}／{{ device.type_name }}
          <NTag size="small" :type="device.status === 'active' ? 'success' : 'default'" :bordered="false">{{ STATUS_LABELS[device.status] }}</NTag>
          <PresenceBadge :state="device.online_status" data-testid="device-presence" />
          <span v-if="device.model">型號 {{ device.model }}</span>
          <span v-if="device.location">位置 {{ device.location }}</span>
          <span v-if="device.last_seen_at">最後上線 {{ formatDateTime(device.last_seen_at) }}</span>
        </div>
      </div>
      <div class="head-actions">
        <NButton @click="router.push(`/devices/${device.id}/edit`)">編輯</NButton>
        <NButton @click="router.push(`/devices/${device.id}/duplicate`)">複製設備</NButton>
        <NButton @click="impactOpen = true">故障影響</NButton>
        <NPopover trigger="manual" :show="moreOpen" placement="bottom-end" :show-arrow="false" @clickoutside="moreOpen = false">
          <template #trigger>
            <NButton id="device-more" aria-haspopup="menu" :aria-expanded="moreOpen" aria-controls="device-more-menu" @click="moreOpen ? (moreOpen = false) : openMore()">
              更多
            </NButton>
          </template>
          <div id="device-more-menu" role="menu" aria-label="更多操作" class="more-menu" @keydown.esc.prevent="closeMore">
            <button
              id="device-more-delete"
              type="button"
              role="menuitem"
              class="menu-item danger"
              @click="
                moreOpen = false;
                confirmDelete()
              "
            >
              刪除設備
            </button>
          </div>
        </NPopover>
      </div>
    </div>

    <div v-if="device.missing.length" class="missing" role="note">
      待補資料：{{ device.missing.map((m) => MISSING_LABELS[m]).join('、') }}
    </div>

    <div v-if="!isMobile" role="tablist" aria-label="設備資料分類" class="tabs" @keydown="onTabKeydown">
      <button
        v-for="t in TABS"
        :id="`device-tab-${t.key}`"
        :key="t.key"
        type="button"
        role="tab"
        class="tab"
        :aria-selected="tab === t.key"
        :tabindex="tab === t.key ? 0 : -1"
        aria-controls="device-tabpanel"
        @click="tab = t.key"
      >
        {{ t.label }}
      </button>
    </div>

    <div id="device-tabpanel" :role="isMobile ? undefined : 'tabpanel'" :aria-labelledby="isMobile ? undefined : `device-tab-${tab}`" class="stack">
      <section v-if="!isMobile && tab === 'overview'" class="panel" data-testid="network-summary" aria-labelledby="network-summary-title">
        <div class="block-head">
          <h2 id="network-summary-title" class="section-title">網路摘要</h2>
          <NButton size="small" quaternary @click="tab = 'network'">查看網路介面</NButton>
        </div>
        <p v-if="device.interfaces.length === 0" class="muted empty-note">尚未登記網卡。</p>
        <ul v-else class="plain">
          <li v-for="nic in device.interfaces" :key="nic.id" class="summary-nic">
            <strong>{{ nic.label || '網卡' }}</strong>
            <AddressTape v-for="a in nic.ip_assignments" :key="a.id" :value="a.ip" />
            <AddressTape v-if="nic.mac" :value="nic.mac" :private="nic.is_private_mac" />
            <PresenceBadge v-if="nic.mac" :state="nic.presence" />
          </li>
        </ul>
      </section>

      <details v-if="shows('network')" class="panel block" :open="openByDefault('network', device.interfaces.length)" data-testid="section-network">
        <summary>
          <h2 class="section-title">網卡與 IP</h2><span class="count">{{ device.interfaces.length || '無' }}</span>
          <!-- 按鈕放在 summary 內，區塊收合時也能新增；prevent 避免點擊同時切換收合 -->
          <NButton size="small" class="summary-action" @click.prevent="interfaceDialog = { show: true, target: null }">新增網卡</NButton>
        </summary>
        <p v-if="device.interfaces.length === 0" class="muted">尚未登記網卡。硬碟、UPS 等沒有網路的設備可以不填。</p>
        <ul class="nics">
          <li v-for="nic in device.interfaces" :key="nic.id" class="nic" data-testid="interface">
            <div class="nic-head">
              <strong>{{ nic.label || '網卡' }}</strong>
              <span class="muted">{{ CONNECTION_LABELS[nic.connection_type] }}</span>
              <AddressTape v-if="nic.mac" :value="nic.mac" :private="nic.is_private_mac" :title="nic.is_private_mac ? '私人隨機 MAC' : undefined" />
              <span v-else class="muted">MAC 未填</span>
              <PresenceBadge v-if="nic.mac" :state="nic.presence" />
              <span class="spacer" />
              <NButton size="tiny" quaternary @click="interfaceDialog = { show: true, target: nic }">編輯</NButton>
              <NButton size="tiny" quaternary type="error" @click="deleteInterface(nic)">刪除</NButton>
            </div>
            <p v-if="nic.is_private_mac" class="warn">私人隨機 MAC：請到裝置 Wi-Fi 設定改用固定 MAC，否則 DHCP 保留會失效。</p>
            <p v-if="nic.connected_to" class="muted wire">
              接到 <RouterLink :to="`/devices/${nic.connected_to.id}`">{{ nic.connected_to.name }}</RouterLink>
              <template v-if="nic.port">（{{ nic.port }}）</template>
            </p>
            <ul class="ips">
              <li v-for="a in nic.ip_assignments" :key="a.id">
                <AddressTape :value="a.ip" />
                <span class="muted">{{ IP_KIND_LABELS[a.kind] }}，{{ a.network_name }}{{ a.zone_name ? `／${a.zone_name}` : '' }}</span>
                <span v-if="a.zone_warning" class="warn" data-testid="zone-warning">{{ a.zone_warning }}</span>
                <span v-if="a.anomaly" class="warn danger" data-testid="ip-anomaly">實際使用 {{ a.observed_ip }}，保留未生效</span>
                <span class="spacer" />
                <NButton size="tiny" quaternary @click="ipDialog = { show: true, interfaceId: nic.id, target: a }">編輯</NButton>
                <NButton size="tiny" quaternary type="error" @click="deleteAssignment(a)">刪除</NButton>
              </li>
            </ul>
            <NButton size="tiny" dashed @click="ipDialog = { show: true, interfaceId: nic.id, target: null }">新增 IP</NButton>
          </li>
        </ul>
      </details>

      <details v-if="shows('services')" class="panel block" :open="openByDefault('services', device.services.length)" data-testid="section-services">
        <summary><h2 class="section-title">服務與對外路徑</h2><span class="count">{{ device.services.length || '無' }}</span></summary>
        <p v-if="device.services.length === 0" class="muted empty-note">尚無相關紀錄。</p>
        <ul class="plain services">
          <li v-for="s in device.services" :key="s.id" class="service">
            <div>
              <RouterLink :to="`/services/${s.id}`" class="strong">{{ s.name }}</RouterLink>
              <span v-if="s.on_child" class="muted">（於 <RouterLink :to="`/devices/${s.host.id}`">{{ s.host.name }}</RouterLink>）</span>
              <span v-if="s.ports.length" class="muted" data-testid="service-ports">・{{ s.ports.map(portLabel).join('、') }}</span>
              <NTag size="small" :bordered="false">{{ ACCESS_SCOPE_LABELS[s.access.scope] }}</NTag>
            </div>
            <div v-for="e in s.access.entries" :key="`${e.route_id}-${e.url}`" class="muted small">
              <a :href="e.url" target="_blank" rel="noopener">{{ e.url }}</a>（{{ ROUTE_SCOPE_LABELS[e.scope] }}・{{ ROUTE_METHOD_LABELS[e.method] }}<template v-if="e.tunnel">・Tunnel <RouterLink :to="`/tunnels/${e.tunnel.id}`">{{ e.tunnel.name }}</RouterLink></template><template v-if="e.nginx_site">・<RouterLink :to="`/nginx-sites/${e.nginx_site.id}`">{{ e.nginx_site.name }}</RouterLink><template v-if="e.location_path"> 規則 {{ e.location_path }}</template></template><template v-if="e.service_port">・目標 {{ portLabel(e.service_port) }}</template>）
              <RouterLink :to="`/access/${e.endpoint_id}`">管理</RouterLink>
            </div>
            <div v-for="p in s.reverse_proxies" :key="p.id" class="muted small">反向代理 <RouterLink :to="`/nginx-sites/${p.id}`">{{ p.server_name }}:{{ p.listen_port }}</RouterLink></div>
          </li>
        </ul>
      </details>

      <details v-if="shows('overview')" class="panel block" :open="!isMobile" data-testid="section-info">
        <summary><h2 class="section-title">基本資料</h2></summary>
        <dl class="facts">
          <div v-for="f in basicFacts" :key="f.label"><dt>{{ f.label }}</dt><dd>{{ f.value }}</dd></div>
          <!-- 桌面的購買資料在「購買與保固」分頁，手機沒有分頁，維持列在基本資料 -->
          <template v-if="isMobile">
            <div v-for="f in purchaseFacts" :key="f.label"><dt>{{ f.label }}</dt><dd>{{ f.value }}</dd></div>
          </template>
          <div>
            <dt>供電來源</dt>
            <!-- 非實體設備顯示後端沿「安裝於」推導的結果；文字與連結寫在同一行，避免換行變成多餘空白 -->
            <dd v-if="inherited" data-testid="power-supply">
              <template v-if="inherited.kind === 'host' && inherited.host">跟隨宿主 <RouterLink :to="`/devices/${inherited.host.id}`">{{ inherited.host.name }}</RouterLink>（<template v-if="inherited.power_source">UPS：<RouterLink :to="`/devices/${inherited.power_source.id}`">{{ inherited.power_source.name }}</RouterLink></template><template v-else>{{ POWER_SUPPLY_LABELS[inherited.power_supply ?? 'unknown'] }}</template>）</template>
              <template v-else-if="inherited.kind === 'provider' && inherited.host">由 <RouterLink :to="`/devices/${inherited.host.id}`">{{ inherited.host.name }}</RouterLink> 提供</template>
              <template v-else>未指定宿主</template>
            </dd>
            <dd v-else data-testid="power-supply"><RouterLink v-if="device.power_source" :to="`/devices/${device.power_source.id}`">{{ device.power_source.name }}</RouterLink><template v-else>{{ POWER_SUPPLY_LABELS[device.power_supply] }}</template></dd>
          </div>
          <div v-for="attr in definedAttributes" :key="attr.label"><dt>{{ attr.label }}</dt><dd>{{ attr.value }}</dd></div>
        </dl>
        <template v-if="otherAttributes.length">
          <h3 class="sub-title">其他屬性</h3>
          <dl class="facts">
            <div v-for="attr in otherAttributes" :key="attr.label"><dt>{{ attr.label }}</dt><dd>{{ attr.value }}</dd></div>
          </dl>
        </template>
        <p v-if="device.notes" class="notes">{{ device.notes }}</p>
      </details>

      <details v-if="shows('relations')" class="panel block" :open="openByDefault('children', device.children.length)" data-testid="section-children">
        <summary><h2 class="section-title">安裝於此的設備</h2><span class="count">{{ device.children.length || '無' }}</span></summary>
        <p v-if="device.children.length === 0" class="muted empty-note">尚無相關紀錄。</p>
        <div v-for="[typeName, items] in childGroups" :key="typeName" class="child-group">
          <h3 class="sub-title">{{ typeName }}</h3>
          <ul class="plain" data-testid="children">
            <li v-for="c in items" :key="c.id">
              <RouterLink :to="`/devices/${c.id}`" class="name-link"><DeviceIcon :icon="c.icon" />{{ c.name }}</RouterLink>
              <span class="muted">{{ c.summary }}</span>
            </li>
          </ul>
        </div>
      </details>

      <details v-if="shows('relations')" class="panel block" :open="openByDefault('power', device.powered_devices.length + (device.power_source ? 1 : 0))" data-testid="section-power">
        <summary><h2 class="section-title">供電</h2><span class="count">{{ device.powered_devices.length || device.power_source ? '' : '無' }}</span></summary>
        <p v-if="!device.power_source && device.powered_devices.length === 0" class="muted empty-note">尚無相關紀錄。</p>
        <p v-if="device.power_source">接在 <RouterLink :to="`/devices/${device.power_source.id}`">{{ device.power_source.name }}</RouterLink></p>
        <template v-if="device.powered_devices.length">
          <h3 class="sub-title">接在這台的設備</h3>
          <ul class="plain" data-testid="powered">
            <li v-for="p in device.powered_devices" :key="p.id"><RouterLink :to="`/devices/${p.id}`" class="name-link"><DeviceIcon :icon="p.icon" />{{ p.name }}</RouterLink></li>
          </ul>
        </template>
      </details>

      <details v-if="shows('services')" class="panel block" :open="openByDefault('hosted', device.tunnels.length + device.nginx_sites.length)" data-testid="section-hosted">
        <summary><h2 class="section-title">Tunnel 與 Nginx</h2><span class="count">{{ device.tunnels.length + device.nginx_sites.length || '無' }}</span></summary>
        <p v-if="device.tunnels.length + device.nginx_sites.length === 0" class="muted empty-note">尚無相關紀錄。</p>
        <ul class="plain">
          <li v-for="t in device.tunnels" :key="`t${t.id}`">cloudflared <RouterLink :to="`/tunnels/${t.id}`">{{ t.name }}</RouterLink><span class="muted">本機 Connector：{{ t.connectors.map((c) => DEPLOY_LABELS[c.install_method] + (c.config_path ? `（${c.config_path}）` : '')).join('、') }}・{{ t.route_count }} 條存取路徑</span></li>
          <li v-for="n in device.nginx_sites" :key="`n${n.id}`">Nginx <RouterLink :to="`/nginx-sites/${n.id}`">{{ n.name }}:{{ n.listen_port }}</RouterLink></li>
        </ul>
      </details>

      <section v-if="!isMobile && tab === 'purchase'" class="panel" data-testid="section-purchase" aria-labelledby="purchase-title">
        <h2 id="purchase-title" class="section-title">購買與保固</h2>
        <dl class="facts">
          <div v-for="f in purchaseFacts" :key="f.label"><dt>{{ f.label }}</dt><dd>{{ f.value }}</dd></div>
        </dl>
      </section>

      <details v-if="shows('purchase')" class="panel block" :open="openByDefault('renewals', device.renewals.length)" data-testid="section-renewals">
        <summary><h2 class="section-title">到期項目</h2><span class="count">{{ device.renewals.length || '無' }}</span></summary>
        <p v-if="device.renewals.length === 0" class="muted empty-note">尚無相關紀錄。</p>
        <ul class="plain">
          <li v-for="r in device.renewals" :key="r.id">
            <RouterLink to="/renewals">{{ r.name }}</RouterLink>
            <span class="muted">{{ RENEWAL_KIND_LABELS[r.kind] }}，{{ r.due_date }} 到期</span>
          </li>
        </ul>
      </details>

      <details v-if="shows('attachments')" class="panel block" :open="openByDefault('attachments', device.attachments.length)" data-testid="section-attachments">
        <summary><h2 class="section-title">附件</h2><span class="count">{{ device.attachments.length || '無' }}</span></summary>
        <p v-if="device.attachments.length === 0" class="muted empty-note">尚無相關紀錄。</p>
        <ul class="attachments" data-testid="attachments">
          <li v-for="a in device.attachments" :key="a.id">
            <a v-if="a.previewable && a.content_type.startsWith('image/')" :href="`/api/attachments/${a.id}`" target="_blank" rel="noopener" class="thumb">
              <img :src="`/api/attachments/${a.id}`" :alt="a.original_name" loading="lazy" />
            </a>
            <div class="file">
              <a :href="a.previewable ? `/api/attachments/${a.id}` : `/api/attachments/${a.id}?download=1`" target="_blank" rel="noopener">{{ a.original_name }}</a>
              <span class="muted small">{{ a.description ? `${a.description}，` : '' }}{{ formatBytes(a.size) }}，{{ formatDateTime(a.uploaded_at) }}</span>
            </div>
            <NButton size="tiny" quaternary type="error" @click="deleteAttachment(a)">刪除</NButton>
          </li>
        </ul>
        <div class="upload">
          <NInput v-model:value="uploadNote" size="small" data-control-label="附件說明" placeholder="說明（選填），例：購買發票" class="upload-note" />
          <label class="upload-button">
            <input type="file" multiple accept=".pdf,.jpg,.jpeg,.png,.webp,.heic,application/pdf,image/*" :disabled="uploading" data-testid="attachment-input" @change="upload" />
            {{ uploading ? '上傳中…' : '選擇檔案上傳' }}
          </label>
          <span class="muted small">PDF、JPEG、PNG、WebP、HEIC，單檔 20 MB 以內</span>
        </div>
      </details>

    </div>

    <ImpactDialog v-model:show="impactOpen" kind="device" :id="device.id" :name="device.name" />
    <InterfaceDialog v-model:show="interfaceDialog.show" :device-id="device.id" :interface="interfaceDialog.target" :devices="devices" @saved="load" />
    <IpAssignmentDialog v-model:show="ipDialog.show" :interface-id="ipDialog.interfaceId" :type-id="device.type_id" :assignment="ipDialog.target" @saved="load" />
  </div>
</template>

<style scoped>
.title-with-icon,
.name-link {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.crumbs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  font-size: var(--text-sm);
}

/* 摘要列：類型、狀態、在線、型號、位置；長型號或位置時整項換行，不擠成直排 */
.subtitle {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 8px;
  margin-top: 4px;
}

.head-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

/* 桌面分類分頁：底線標示目前分頁，鍵盤焦點沿用全域外框 */
.tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  border-bottom: 1px solid var(--line);
}

.tab {
  margin-bottom: -1px;
  padding: 8px 12px;
  border: 0;
  border-bottom: 2px solid transparent;
  background: none;
  color: var(--ink-soft);
  font: inherit;
  font-size: var(--text-sm);
  cursor: pointer;
  transition:
    color 0.15s ease,
    border-color 0.15s ease;
}

.tab:hover {
  color: var(--ink);
}

.tab[aria-selected='true'] {
  border-bottom-color: var(--primary);
  color: var(--primary);
  font-weight: 600;
}

/* 「更多」選單在浮層內；項目至少 44px 高，手機也好點 */
.more-menu {
  display: flex;
  flex-direction: column;
  min-width: 140px;
  margin: -4px -6px;
}

.menu-item {
  min-height: 44px;
  padding: 8px 12px;
  border: 0;
  border-radius: var(--radius-control);
  background: none;
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.menu-item:hover,
.menu-item:focus-visible {
  background: var(--surface-muted);
}

.menu-item.danger {
  color: var(--danger);
}

.block-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 12px;
}

.block-head .section-title {
  margin: 0;
}

.summary-nic {
  flex-wrap: wrap;
  align-items: center;
}

.missing {
  background: var(--amber-soft);
  color: var(--amber-ink);
  border-radius: var(--radius-control);
  padding: 12px 16px;
}

/* 可收合區塊：summary 內放標題與數量，沒有資料時顯示「無」 */
.block > summary {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  cursor: pointer;
  list-style: none;
}

.block > summary::-webkit-details-marker {
  display: none;
}

.block > summary .section-title {
  margin: 0;
}

.block > summary::after {
  content: '展開';
  font-size: var(--text-aux);
  color: var(--primary);
}

.block[open] > summary::after {
  content: '收合';
}

.block[open] > summary {
  margin-bottom: 12px;
}

.count {
  margin-left: auto;
  margin-right: 12px;
  color: var(--ink-soft);
  font-size: var(--text-sm);
}

.summary-action {
  margin-right: 12px;
}

/* 展開後沒有內容的區段說明；收合摘要仍顯示「無」 */
.empty-note {
  margin: 0;
}

.strong {
  font-weight: 600;
}

.services .service {
  display: block;
  border-top: 1px solid var(--line);
}

.child-group + .child-group {
  margin-top: 8px;
}

.attachments {
  list-style: none;
  margin: 0;
  padding: 0;
}

.attachments li {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 8px 0;
  border-top: 1px solid var(--line);
}

.thumb img {
  width: 56px;
  height: 56px;
  object-fit: cover;
  border-radius: 4px;
  border: 1px solid var(--line);
}

.file {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-width: 0;
  word-break: break-all;
}

.upload {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  margin-top: 12px;
}

.upload-note {
  max-width: 280px;
}

.upload-button {
  position: relative;
  display: inline-block;
  padding: 4px 12px;
  border: 1px dashed var(--primary);
  border-radius: 6px;
  color: var(--primary);
  cursor: pointer;
  font-size: var(--text-sm);
}

@media (max-width: 767px) {
  .upload-button {
    display: inline-flex;
    align-items: center;
    min-height: 44px;
  }
}

.upload-button input {
  position: absolute;
  inset: 0;
  opacity: 0;
  cursor: pointer;
}

.upload-button:focus-within {
  outline: 2px solid var(--primary);
  outline-offset: 2px;
}

.nics {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.nic {
  border: 1px solid var(--line);
  border-radius: var(--radius-control);
  padding: 12px 16px;
}

.nic-head,
.ips li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
}

.spacer {
  flex: 1;
}

.ips {
  list-style: none;
  margin: 8px 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.warn {
  color: var(--amber-ink);
  background: var(--amber-soft);
  border-radius: 4px;
  padding: 1px 6px;
  font-size: var(--text-aux);
  margin: 6px 0 0;
}

.warn.danger {
  color: var(--danger);
  background: var(--danger-soft);
  margin: 0;
}

.wire {
  margin: 6px 0 0;
  font-size: var(--text-sm);
}

.facts {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 12px 24px;
  margin: 0;
}

.facts dt {
  font-size: var(--text-aux);
  color: var(--ink-soft);
}

.facts dd {
  margin: 0;
}

.sub-title {
  font-size: var(--text-body);
  margin: 16px 0 8px;
}

.notes {
  white-space: pre-wrap;
  margin: 16px 0 0;
  padding-top: 12px;
  border-top: 1px solid var(--line);
}

.plain {
  list-style: none;
  margin: 0;
  padding: 0;
}

.plain li {
  display: flex;
  gap: 12px;
  padding: 6px 0;
}
</style>
