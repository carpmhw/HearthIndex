<script setup lang="ts">
import { NButton, NDataTable, NInput, NSelect, NSkeleton, NSwitch, NTag, type DataTableColumns } from 'naive-ui'
import { computed, h, onMounted, reactive, ref, watch, type Directive } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { api, unwrap, type Schemas } from '../api/client'
import DeviceIcon from '../components/DeviceIcon.vue'
import AddressTape from '../components/AddressTape.vue'
import PresenceBadge from '../components/PresenceBadge.vue'
import { useCatalog } from '../composables/useCatalog'
import { useIsMobile } from '../composables/useIsMobile'
import { DEFAULT_FILTERS, deviceListSession } from '../deviceListSession'
import { STATUS_LABELS, toOptions } from '../utils/format'

type Device = Schemas['DeviceOut']

const route = useRoute()
const router = useRouter()
const isMobile = useIsMobile()
const catalog = useCatalog()
const devices = ref<Device[] | null>(null)
const locations = ref<string[]>([])
// 手機版次要條件是否展開；只屬於本頁畫面狀態，不保存、不影響查詢，每次進入都從收合開始
const expanded = ref(false)

// 初始條件：網址帶關鍵字（例如首頁搜尋）時只套關鍵字、其他條件清空；否則還原本次瀏覽期間上次的條件。
const filters = reactive(
  typeof route.query.q === 'string' ? { ...DEFAULT_FILTERS, q: route.query.q } : deviceListSession.loadFilters(),
)

// 依目前篩選條件向後端查詢；搜尋與篩選都在後端完成，前端不重複實作比對規則。
// 每次查詢都保存條件與結果順序，詳情頁、編輯頁依這個順序提供上一台／下一台。
async function load() {
  deviceListSession.saveFilters({ ...filters, status: [...filters.status] })
  devices.value = await unwrap(
    api.GET('/api/devices', {
      params: {
        query: {
          q: filters.q,
          category_id: filters.category_id ?? undefined,
          type_id: filters.type_id ?? undefined,
          status: filters.status.length ? filters.status : undefined,
          location: filters.location ?? undefined,
          include_inactive: filters.include_inactive,
        },
      },
    }),
  )
  deviceListSession.saveSequence(devices.value.map((d) => d.id))
}

let timer: number | undefined
// 關鍵字輸入防抖，避免每打一個字就查詢一次；其他篩選立即生效。
watch(
  () => filters.q,
  (q) => {
    window.clearTimeout(timer)
    timer = window.setTimeout(() => {
      router.replace({ query: q ? { q } : {} })
      load()
    }, 250)
  },
)
watch(() => [filters.category_id, filters.type_id, filters.status, filters.location, filters.include_inactive], load, { deep: true })

// 清除篩選：恢復預設並刪除保存的條件；之後的查詢會再以預設條件保存。
function clearFilters() {
  deviceListSession.clearFilters()
  Object.assign(filters, { ...DEFAULT_FILTERS, status: [] })
}

onMounted(async () => {
  if (filters.q && route.query.q !== filters.q) router.replace({ query: { q: filters.q } })
  await Promise.all([catalog.reload(), load(), unwrap(api.GET('/api/devices/locations')).then((l) => (locations.value = l))])
})

// 有效的次要條件組數（手機收合時顯示在篩選按鈕上）：類別、類型、狀態、位置各算一組；
// 開關只有在未指定狀態時才會影響結果（後端指定狀態時忽略它），所以只在那時計入。關鍵字一直可見，不計入。
const activeCount = computed(
  () =>
    [filters.category_id !== null, filters.type_id !== null, filters.status.length > 0, filters.location !== null].filter(Boolean).length +
    (filters.include_inactive && filters.status.length === 0 ? 1 : 0),
)

// Naive 的 NSelect 不會把 aria 屬性交給實際可聚焦的節點；掛載後補上可存取名稱，讓報讀與鍵盤操作能分辨四個選單
const vControlLabel: Directive<HTMLElement, string> = {
  mounted(el, binding) {
    el.querySelector('[tabindex="0"]')?.setAttribute('aria-label', binding.value)
  },
}

const typeFilterOptions = computed(() =>
  filters.category_id === null
    ? catalog.typeOptions.value
    : catalog.typeOptions.value.filter((g) => g.key === `c${filters.category_id}`),
)

// 列出一台設備的所有 IP（含網卡名稱），表格與卡片共用。
function addresses(device: Device) {
  return device.interfaces.flatMap((i) => i.ip_assignments.map((a) => a.ip))
}

// 任一 IP 配置的觀測 IP 與保留 IP 不符。
function hasAnomaly(device: Device) {
  return device.interfaces.some((i) => i.ip_assignments.some((a) => a.anomaly))
}

function macs(device: Device) {
  return device.interfaces.filter((i) => i.mac).map((i) => ({ mac: i.mac as string, private: i.is_private_mac }))
}

// 表格內容由 NDataTable 渲染，樣式以本頁的 :deep 類別套用。
// 名稱欄：圖示與名稱是連結，型號放在連結之外的次行，相近名稱可靠型號區分；沒有型號就不留空行。
function renderName(d: Device) {
  return h('div', { class: 'name-cell' }, [
    h(RouterLink, { to: `/devices/${d.id}`, class: 'name-link' }, () => [h(DeviceIcon, { icon: d.icon, size: 22 }), d.name]),
    d.model ? h('div', { class: 'model' }, d.model) : null,
  ])
}

// 桌面欄位缺值以淡色「—」標示，與「未知」等實際狀態區分
const empty = () => h('span', { class: 'empty' }, '—')

// 欄寬優先留給名稱與地址；狀態類短文字不換行。極窄的桌面寬度改在表格內橫向捲動。
const columns = computed<DataTableColumns<Device>>(() => [
  { title: '名稱', key: 'name', minWidth: 200, render: renderName },
  { title: '類型', key: 'type_name', minWidth: 100 },
  { title: '狀態', key: 'status', width: 80, render: (d) => h('span', { class: 'nowrap' }, STATUS_LABELS[d.status]) },
  { title: '位置', key: 'location', minWidth: 100, render: (d) => d.location ?? empty() },
  { title: '在線', key: 'online_status', width: 84, render: (d) => h(PresenceBadge, { state: d.online_status }) },
  {
    title: 'IP',
    key: 'ip',
    minWidth: 150,
    render: (d) =>
      addresses(d).length || hasAnomaly(d)
        ? h('div', { class: 'tapes' }, [
            ...addresses(d).map((ip) => h(AddressTape, { value: ip })),
            ...(hasAnomaly(d) ? [h('span', { class: 'anomaly' }, 'IP 異常')] : []),
          ])
        : empty(),
  },
  {
    title: 'MAC',
    key: 'mac',
    minWidth: 170,
    render: (d) =>
      macs(d).length ? h('div', { class: 'tapes' }, macs(d).map((m) => h(AddressTape, { value: m.mac, private: m.private }))) : empty(),
  },
])
</script>

<template>
  <div class="stack">
    <div class="page-head">
      <h1 class="page-title">設備</h1>
      <NButton type="primary" @click="router.push('/devices/new')">新增設備</NButton>
    </div>

    <!-- DOM 順序：搜尋 →（手機）篩選按鈕 → 條件區 → 清除，讓展開後 Tab 直接進入條件；視覺位置由 grid 區域決定 -->
    <div class="filters panel" :class="{ 'is-mobile': isMobile }">
      <NInput
        v-model:value="filters.q"
        placeholder="搜尋設備、IP、MAC…"
        clearable
        class="search"
        :input-props="{ 'aria-label': '搜尋設備' }"
      />
      <NButton
        v-if="isMobile"
        class="filter-toggle"
        :aria-expanded="expanded"
        aria-controls="device-filter-panel"
        @click="expanded = !expanded"
      >
        篩選（{{ activeCount }}）
      </NButton>
      <div v-show="!isMobile || expanded" id="device-filter-panel" class="filter-panel">
        <NSelect
          v-model:value="filters.category_id"
          v-control-label="'類別'"
          :options="catalog.categoryOptions.value"
          placeholder="類別"
          clearable
          class="filter"
          @update:value="filters.type_id = null"
        />
        <NSelect v-model:value="filters.type_id" v-control-label="'類型'" :options="typeFilterOptions" placeholder="類型" clearable class="filter" />
        <NSelect
          v-model:value="filters.status"
          v-control-label="'狀態'"
          :options="toOptions(STATUS_LABELS)"
          placeholder="狀態"
          multiple
          clearable
          class="filter"
        />
        <NSelect
          v-model:value="filters.location"
          v-control-label="'位置'"
          :options="locations.map((l) => ({ label: l, value: l }))"
          placeholder="位置"
          clearable
          class="filter"
        />
        <label class="toggle">
          <NSwitch
            v-model:value="filters.include_inactive"
            size="small"
            :disabled="filters.status.length > 0"
            aria-label="顯示已淘汰／已轉出"
            :aria-disabled="filters.status.length > 0"
          />
          顯示已淘汰／已轉出
        </label>
      </div>
      <NButton quaternary class="clear" @click="clearFilters">清除篩選</NButton>
    </div>

    <NSkeleton v-if="!devices" text :repeat="6" />
    <div v-else-if="devices.length === 0" class="panel muted">
      沒有符合條件的設備。<RouterLink to="/devices/new">新增一台</RouterLink>或調整篩選條件。
    </div>
    <ul v-else-if="isMobile" class="cards" data-testid="device-cards">
      <li v-for="d in devices" :key="d.id" class="card">
        <div class="name-cell">
          <RouterLink :to="`/devices/${d.id}`" class="card-name name-link"><DeviceIcon :icon="d.icon" :size="22" />{{ d.name }}</RouterLink>
          <div v-if="d.model" class="model">{{ d.model }}</div>
        </div>
        <div class="muted meta">
          <PresenceBadge :state="d.online_status" />
          {{ d.type_name }}<template v-if="d.location">，{{ d.location }}</template>
          <NTag v-if="d.status !== 'active'" size="small" :bordered="false">{{ STATUS_LABELS[d.status] }}</NTag>
        </div>
        <div v-if="addresses(d).length || macs(d).length" class="tapes">
          <AddressTape v-for="ip in addresses(d)" :key="ip" :value="ip" />
          <AddressTape v-for="m in macs(d)" :key="m.mac" :value="m.mac" :private="m.private" />
        </div>
      </li>
    </ul>
    <NDataTable
      v-else
      :columns="columns"
      :data="devices"
      :row-key="(d: Device) => d.id"
      :bordered="false"
      :scroll-x="900"
      data-testid="device-table"
    />
  </div>
</template>

<style scoped>
/* 桌面：第一列搜尋與清除，第二列四個選單與開關（寬度不足時換行）。
   手機：搜尋一列，下一列篩選按鈕與清除，展開的條件區在最下方 */
.filters {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  grid-template-areas:
    'search clear'
    'panel panel';
  gap: 12px;
  align-items: center;
}

.filters.is-mobile {
  grid-template-columns: auto minmax(0, 1fr);
  grid-template-areas:
    'search search'
    'toggle clear'
    'panel panel';
}

.search {
  grid-area: search;
}

.filter-toggle {
  grid-area: toggle;
}

.clear {
  grid-area: clear;
  justify-self: end;
}

.filter-panel {
  grid-area: panel;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}

.filter {
  flex: 1 1 150px;
  min-width: 140px;
}

.is-mobile .filter-panel {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.is-mobile .filter {
  min-width: 0;
}

.is-mobile .toggle {
  grid-column: 1 / -1;
}

.toggle {
  display: inline-flex;
  flex: none;
  align-items: center;
  gap: 8px;
  font-size: var(--text-sm);
}

/* Naive 預設提示色（淺色約 1.8:1）太淡，只在本工具列改用輔助文字色，深淺色都達 4.5:1 */
.filters :deep(.n-input__placeholder),
.filters :deep(.n-base-selection-placeholder) {
  color: var(--ink-soft);
}

:deep(.tapes),
.tapes {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

:deep(.anomaly) {
  font-size: var(--text-aux);
  color: var(--danger);
  font-weight: 600;
}

:deep(.name-cell) {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

:deep(.name-link) {
  display: inline-flex;
  align-items: center;
  align-self: flex-start;
  gap: 8px;
  font-weight: 600;
}

/* 型號是辨識相近設備的次要資訊：對齊名稱文字（圖示 22px＋間距 8px），長字串可斷行 */
:deep(.model) {
  padding-left: 30px;
  color: var(--ink-soft);
  font-size: var(--text-aux);
  overflow-wrap: anywhere;
}

:deep(.empty) {
  color: var(--ink-soft);
}

:deep(.nowrap) {
  white-space: nowrap;
}

/* 在線狀態在本頁放大：圓點 10px、文字 14px；未知用輔助文字色圓點，比預設灰點清楚 */
:deep(.presence) {
  font-size: var(--text-sm);
}

:deep(.presence .dot) {
  width: 10px;
  height: 10px;
}

:deep(.presence--unknown .dot) {
  background: var(--ink-soft);
}

.cards {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.card {
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: var(--radius-panel);
  padding: 12px 16px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.card-name {
  font-size: 16px;
}

.meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  font-size: var(--text-sm);
}
</style>
