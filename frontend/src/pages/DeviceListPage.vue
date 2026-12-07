<script setup lang="ts">
import { NButton, NDataTable, NInput, NSelect, NSkeleton, NSwitch, NTag, type DataTableColumns } from 'naive-ui'
import { computed, h, onMounted, reactive, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { api, unwrap, type Schemas } from '../api/client'
import DeviceIcon from '../components/DeviceIcon.vue'
import AddressTape from '../components/AddressTape.vue'
import PresenceBadge from '../components/PresenceBadge.vue'
import { useCatalog } from '../composables/useCatalog'
import { useIsMobile } from '../composables/useIsMobile'
import { STATUS_LABELS, toOptions } from '../utils/format'

type Device = Schemas['DeviceOut']

const route = useRoute()
const router = useRouter()
const isMobile = useIsMobile()
const catalog = useCatalog()
const devices = ref<Device[] | null>(null)
const locations = ref<string[]>([])

const filters = reactive({
  q: typeof route.query.q === 'string' ? route.query.q : '',
  category_id: null as number | null,
  type_id: null as number | null,
  status: [] as Device['status'][],
  location: null as string | null,
  include_inactive: false,
})

// 依目前篩選條件向後端查詢；搜尋與篩選都在後端完成，前端不重複實作比對規則。
async function load() {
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

onMounted(async () => {
  await Promise.all([catalog.reload(), load(), unwrap(api.GET('/api/devices/locations')).then((l) => (locations.value = l))])
})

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

// 名稱欄由 NDataTable 渲染，元件的 scoped 樣式套不到，圖示與名稱的排版用行內樣式（只排版、不含顏色）
const NAME_LINK_STYLE = 'display: inline-flex; align-items: center; gap: 6px'

const columns = computed<DataTableColumns<Device>>(() => [
  {
    title: '名稱',
    key: 'name',
    render: (d) => h(RouterLink, { to: `/devices/${d.id}`, style: NAME_LINK_STYLE }, () => [h(DeviceIcon, { icon: d.icon }), d.name]),
  },
  { title: '類型', key: 'type_name' },
  {
    title: '狀態',
    key: 'status',
    render: (d) => STATUS_LABELS[d.status],
  },
  { title: '位置', key: 'location', render: (d) => d.location ?? '' },
  { title: '在線', key: 'online_status', render: (d) => h(PresenceBadge, { state: d.online_status }) },
  {
    title: 'IP',
    key: 'ip',
    render: (d) =>
      h('div', { class: 'tapes' }, [
        ...addresses(d).map((ip) => h(AddressTape, { value: ip })),
        ...(hasAnomaly(d) ? [h('span', { class: 'anomaly' }, 'IP 異常')] : []),
      ]),
  },
  {
    title: 'MAC',
    key: 'mac',
    render: (d) => h('div', { class: 'tapes' }, macs(d).map((m) => h(AddressTape, { value: m.mac, private: m.private }))),
  },
])
</script>

<template>
  <div class="stack">
    <div class="page-head">
      <h1 class="page-title">設備</h1>
      <NButton type="primary" @click="router.push('/devices/new')">新增設備</NButton>
    </div>

    <div class="filters panel">
      <NInput v-model:value="filters.q" placeholder="搜尋名稱、型號、序號、備註、MAC 或 IP" clearable class="grow" :input-props="{ 'aria-label': '搜尋設備' }" />
      <NSelect v-model:value="filters.category_id" :options="catalog.categoryOptions.value" placeholder="類別" clearable class="filter" @update:value="filters.type_id = null" />
      <NSelect v-model:value="filters.type_id" :options="typeFilterOptions" placeholder="類型" clearable class="filter" />
      <NSelect v-model:value="filters.status" :options="toOptions(STATUS_LABELS)" placeholder="狀態" multiple clearable class="filter" />
      <NSelect v-model:value="filters.location" :options="locations.map((l) => ({ label: l, value: l }))" placeholder="位置" clearable class="filter" />
      <label class="toggle">
        <NSwitch v-model:value="filters.include_inactive" size="small" :disabled="filters.status.length > 0" />
        顯示已淘汰／已轉出
      </label>
    </div>

    <NSkeleton v-if="!devices" text :repeat="6" />
    <div v-else-if="devices.length === 0" class="panel muted">
      沒有符合條件的設備。<RouterLink to="/devices/new">新增一台</RouterLink>或調整篩選條件。
    </div>
    <ul v-else-if="isMobile" class="cards" data-testid="device-cards">
      <li v-for="d in devices" :key="d.id" class="card">
        <RouterLink :to="`/devices/${d.id}`" class="card-name name-link"><DeviceIcon :icon="d.icon" />{{ d.name }}</RouterLink>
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
    <NDataTable v-else :columns="columns" :data="devices" :row-key="(d: Device) => d.id" :bordered="false" data-testid="device-table" />
  </div>
</template>

<style scoped>
.filters {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
}

.grow {
  flex: 1 1 260px;
}

.filter {
  width: 150px;
}

.toggle {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 0.9rem;
}

:deep(.tapes),
.tapes {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

:deep(.anomaly) {
  font-size: 0.8rem;
  color: var(--danger);
  font-weight: 600;
}

.cards {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.card {
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.name-link {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.card-name {
  font-weight: 600;
  font-size: 1.05rem;
}

.meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  font-size: 0.9rem;
}

@media (max-width: 767px) {
  .filter {
    flex: 1 1 calc(50% - 5px);
    width: auto;
  }
}
</style>
