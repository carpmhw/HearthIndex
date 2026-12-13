<script setup lang="ts">
import { HelpCircleOutline } from '@vicons/ionicons5'
import { NButton, NIcon, NInput, NPopover, NRadioButton, NRadioGroup, NSelect, NSkeleton, NTag } from 'naive-ui'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import ServiceAccessEntries from '../components/ServiceAccessEntries.vue'
import ServiceDialog from '../components/ServiceDialog.vue'
import { DEFAULT_SERVICE_FILTERS, serviceListSession, type ServiceListView } from '../serviceListSession'
import { ACCESS_SCOPE_LABELS, DEPLOY_LABELS, SCOPE_FILTER_LABELS, VIA_LABELS, portLabel, toOptions } from '../utils/format'

type Service = Schemas['ServiceOut']

const router = useRouter()
const services = ref<Service[] | null>(null)
const devices = ref<Schemas['DeviceOut'][]>([])
const dialog = ref(false)
// 最近一次查詢失敗的訊息；成功後清空。失敗時保留篩選，使用者可重試或修改條件
const loadError = ref<string | null>(null)
// 初始條件先從本分頁保存的紀錄還原，再以它查詢；返回、重新整理與側欄重入都會回到上次的條件
const filters = reactive(serviceListSession.loadFilters())
// 卡片或列表；兩者顯示同一份結果與順序，切換只換呈現，不重新查詢
const view = ref<ServiceListView>(serviceListSession.loadView())
watch(view, (v) => serviceListSession.saveView(v))
// 篩選說明浮層；用手動控制，讓按鈕可用鍵盤（Enter／Space 開關、Esc 關閉）與觸控操作
const helpOpen = ref(false)
// 每次查詢遞增；只有最近一次送出的請求可以更新結果與保存的順序，較慢的舊回應直接丟棄
let latest = 0

// 依篩選條件查詢服務；這裡是頁面與 API 的邊界，失敗時改顯示錯誤與重試，而不是讓清單停在載入中。
// 送出前保存條件，成功後保存結果順序，供服務明細逐筆導覽；失敗時保留上次成功的順序。
async function load() {
  const request = ++latest
  serviceListSession.saveFilters({ ...filters })
  loadError.value = null
  try {
    const result = await unwrap(
      api.GET('/api/services', {
        params: {
          query: {
            q: filters.q,
            host_device_id: filters.host_device_id ?? undefined,
            deploy_method: filters.deploy_method ?? undefined,
            scope: filters.scope ?? undefined,
            via: filters.via ?? undefined,
          },
        },
      }),
    )
    if (request !== latest) return
    services.value = result
    serviceListSession.saveSequence(result.map((s) => s.id))
  } catch (e) {
    if (request !== latest) return
    loadError.value = e instanceof ApiError ? e.message : '無法連線到伺服器'
  }
}

// 是否有任何搜尋或篩選條件；用來區分「完全沒有紀錄」與「查無符合」
const filtering = computed(
  () => !!filters.q.trim() || filters.host_device_id !== null || filters.deploy_method !== null || filters.scope !== null || filters.via !== null,
)

// 清除搜尋與篩選並刪除保存的條件與舊順序；條件改變會觸發重查，再以預設條件保存新的結果順序
function clearFilters() {
  serviceListSession.clear()
  Object.assign(filters, DEFAULT_SERVICE_FILTERS)
}

watch(filters, load, { deep: true })
onMounted(async () => {
  await load()
  devices.value = await unwrap(api.GET('/api/devices'))
})

const hostOptions = computed(() => devices.value.map((d) => ({ label: d.name, value: d.id })))
</script>

<template>
  <div class="stack">
    <div class="page-head">
      <h1 class="page-title">服務</h1>
      <NButton type="primary" @click="dialog = true">新增服務</NButton>
    </div>
    <p class="muted">家中與 VPS 上架設的服務，以及連到它們的內外網入口。</p>

    <div class="panel filters">
      <NInput v-model:value="filters.q" placeholder="搜尋名稱或存取網址" clearable class="grow" :input-props="{ 'aria-label': '搜尋服務' }" />
      <NSelect v-model:value="filters.host_device_id" :options="hostOptions" data-control-label="執行主機" placeholder="執行主機" clearable filterable class="filter" />
      <NSelect v-model:value="filters.deploy_method" :options="toOptions(DEPLOY_LABELS)" data-control-label="部署方式" placeholder="部署方式" clearable class="filter" />
      <NSelect v-model:value="filters.scope" :options="toOptions(SCOPE_FILTER_LABELS)" data-control-label="存取範圍" placeholder="存取範圍" clearable class="filter" />
      <NSelect v-model:value="filters.via" :options="toOptions(VIA_LABELS)" data-control-label="連線方式" placeholder="連線方式" clearable class="filter" />
      <NPopover trigger="manual" :show="helpOpen" placement="bottom-end" style="max-width: min(320px, calc(100vw - 24px))" @clickoutside="helpOpen = false">
        <template #trigger>
          <NButton quaternary circle aria-label="篩選說明" :aria-expanded="helpOpen" @click="helpOpen = !helpOpen" @keydown.esc="helpOpen = false">
            <template #icon><NIcon :component="HelpCircleOutline" /></template>
          </NButton>
        </template>
        <div data-testid="filter-help">存取範圍與連線方式由「存取網址」的路徑推導。兩者同時篩選時，必須由同一條路徑同時符合；「經 Nginx」「經 Tunnel」都包含 Tunnel + Nginx。</div>
      </NPopover>
      <NButton v-if="filtering" quaternary @click="clearFilters">清除篩選</NButton>
    </div>

    <div v-if="loadError" class="panel state" role="alert" data-testid="services-error">
      <span>無法載入服務：{{ loadError }}</span>
      <NButton @click="load">重試</NButton>
    </div>
    <div v-else-if="!services" data-testid="services-loading"><NSkeleton text :repeat="4" /></div>
    <div v-else-if="services.length === 0 && filtering" class="panel state muted" data-testid="services-no-match">
      <span>查無符合條件的服務，請調整搜尋或篩選條件。</span>
      <NButton @click="clearFilters">清除條件</NButton>
    </div>
    <div v-else-if="services.length === 0" class="panel muted" data-testid="services-empty">還沒有服務紀錄。按「新增服務」登記第一個服務。</div>
    <template v-else>
      <div class="toolbar">
        <span class="muted small">共 {{ services.length }} 筆</span>
        <NRadioGroup v-model:value="view" size="small" aria-label="檢視方式">
          <NRadioButton value="cards" label="卡片" />
          <NRadioButton value="list" label="列表" />
        </NRadioGroup>
      </div>

      <ul v-if="view === 'cards'" class="cards" data-testid="service-list">
        <li v-for="s in services" :key="s.id" class="panel card" :data-service-id="s.id">
          <RouterLink :to="`/services/${s.id}`" class="name">{{ s.name }}</RouterLink>
          <div class="summary" data-testid="service-summary">
            <NTag size="small" :bordered="false">{{ DEPLOY_LABELS[s.deploy_method] }}</NTag>
            <NTag v-if="s.access.scope !== 'none'" size="small" type="info" :bordered="false">{{ ACCESS_SCOPE_LABELS[s.access.scope] }}</NTag>
          </div>
          <dl class="facts">
            <div data-testid="service-host">
              <dt>主機</dt>
              <dd><RouterLink :to="`/devices/${s.host.id}`">{{ s.host.name }}</RouterLink></dd>
            </div>
            <div data-testid="service-port">
              <dt>Port</dt>
              <dd>{{ s.ports.length ? s.ports.map(portLabel).join('、') : '—' }}</dd>
            </div>
          </dl>
          <ServiceAccessEntries :entries="s.access.entries" />
        </li>
      </ul>

      <table v-else class="data-table rows" data-testid="service-table">
        <thead>
          <tr>
            <th>服務</th>
            <th>部署與範圍</th>
            <th>主機</th>
            <th>Port</th>
            <th>存取網址</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="s in services" :key="s.id" :data-service-id="s.id">
            <td class="name-cell"><RouterLink :to="`/services/${s.id}`" class="name">{{ s.name }}</RouterLink></td>
            <td data-label="部署與範圍" data-testid="service-summary">
              <div class="summary">
                <NTag size="small" :bordered="false">{{ DEPLOY_LABELS[s.deploy_method] }}</NTag>
                <NTag v-if="s.access.scope !== 'none'" size="small" type="info" :bordered="false">{{ ACCESS_SCOPE_LABELS[s.access.scope] }}</NTag>
              </div>
            </td>
            <td data-label="主機" data-testid="service-host" class="host-cell"><RouterLink :to="`/devices/${s.host.id}`">{{ s.host.name }}</RouterLink></td>
            <td data-label="Port" data-testid="service-port">{{ s.ports.length ? s.ports.map(portLabel).join('、') : '—' }}</td>
            <td data-label="存取網址" class="entries-cell"><ServiceAccessEntries :entries="s.access.entries" /></td>
          </tr>
        </tbody>
      </table>
    </template>

    <ServiceDialog v-model:show="dialog" :service="null" :devices="devices" @saved="(s) => router.push(`/services/${s.id}`)" />
  </div>
</template>

<style scoped>
/* 讀取失敗與查無符合：說明在左、可執行的操作在右，窄螢幕換行 */
.state {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.filters {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}

.grow {
  flex: 1 1 240px;
}

.filter {
  width: 160px;
}

.toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.cards {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(300px, 100%), 1fr));
  gap: 12px;
}

/* 資訊層級：名稱獨立一行 → 部署與範圍摘要 → 主機與 Port（明示欄名）→ 逐條入口 */
.card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}

.name {
  font-weight: 600;
  font-size: var(--text-section);
  overflow-wrap: anywhere;
}

.summary {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.facts {
  display: flex;
  flex-wrap: wrap;
  column-gap: 16px;
  row-gap: 2px;
  margin: 0;
  font-size: var(--text-sm);
}

.facts > div {
  display: flex;
  gap: 6px;
  min-width: 0;
}

.facts dt {
  color: var(--ink-soft);
}

.facts dd {
  margin: 0;
  overflow-wrap: anywhere;
}

.rows .name {
  font-size: var(--text-body);
}

/* 名稱與主機是辨識同名服務的依據，給足最小寬度避免逐字斷行；剩餘寬度留給入口 */
.name-cell,
.host-cell {
  min-width: 9em;
}

.entries-cell {
  min-width: 240px;
}

@media (max-width: 767px) {
  .filter {
    flex: 1 1 calc(50% - 5px);
    width: auto;
  }

  /* 窄版列表改為堆疊列：每筆一塊，欄位前以欄名標示，不靠橫向捲動 */
  .rows thead {
    display: none;
  }

  .rows,
  .rows tbody,
  .rows tr,
  .rows td {
    display: block;
  }

  .rows tr {
    padding: 8px 0;
    border-bottom: 1px solid var(--line);
  }

  .rows td {
    display: grid;
    grid-template-columns: 6em minmax(0, 1fr);
    gap: 8px;
    padding: 4px 0;
    border-bottom: none;
  }

  .rows td.name-cell {
    display: block;
  }

  .rows td[data-label]::before {
    content: attr(data-label);
    color: var(--ink-soft);
    font-size: var(--text-aux);
  }

  .name-cell,
  .host-cell,
  .entries-cell {
    min-width: 0;
  }
}
</style>
