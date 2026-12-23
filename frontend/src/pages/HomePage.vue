<script setup lang="ts">
import { NButton, NInput, NSkeleton, NTag, useMessage } from 'naive-ui'
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import AddressTape from '../components/AddressTape.vue'
import { ACTIVITY_LABELS, MISSING_LABELS, describeDays, formatDateTime } from '../utils/format'

type Upcoming = Schemas['UpcomingItem']

// 單一資料來源的狀態：載入中為 data 與 error 皆空；失敗時保留錯誤訊息，畫面不以 0 代替未知
type Source<T> = { data: T | null; error: string | null }

const router = useRouter()
const message = useMessage()
const keyword = ref('')

const sources = reactive({
  devices: { data: null, error: null } as Source<Schemas['HomeDevicesOut']>,
  deviceList: { data: null, error: null } as Source<Schemas['DeviceOut'][]>,
  networks: { data: null, error: null } as Source<Schemas['NetworkOut'][]>,
  pending: { data: null, error: null } as Source<Schemas['PendingDevice'][]>,
  discovered: { data: null, error: null } as Source<Schemas['DiscoveredOut'][]>,
  anomalies: { data: null, error: null } as Source<Schemas['IpAnomaly'][]>,
  upcoming: { data: null, error: null } as Source<Upcoming[]>,
  scan: { data: null, error: null } as Source<Schemas['ScanRunOut'][]>,
  notifications: { data: null, error: null } as Source<Schemas['HomeNotificationsOut']>,
  reviews: { data: null, error: null } as Source<Schemas['HomeAddressReviewsOut']>,
  activity: { data: null, error: null } as Source<Schemas['HomeActivityOut'][]>,
})
type SourceKey = keyof typeof sources

// 各來源的讀取方式。設備先只讀數量；deviceList 是展開明細才讀的無篩選預設清單（不含已淘汰／已轉出），
// 不經過清單頁保存的條件，避免改寫使用者的篩選
const LOADERS: Record<SourceKey, () => Promise<unknown>> = {
  devices: () => unwrap(api.GET('/api/home/devices')),
  deviceList: () => unwrap(api.GET('/api/devices')),
  networks: () => unwrap(api.GET('/api/networks')),
  pending: () => unwrap(api.GET('/api/devices/pending')),
  discovered: () => unwrap(api.GET('/api/discovered-hosts')),
  anomalies: () => unwrap(api.GET('/api/ip-anomalies')),
  upcoming: () => unwrap(api.GET('/api/reminders/upcoming')),
  scan: () => unwrap(api.GET('/api/scan/runs', { params: { query: { limit: 1 } } })),
  notifications: () => unwrap(api.GET('/api/home/notifications')),
  reviews: () => unwrap(api.GET('/api/home/address-reviews')),
  activity: () => unwrap(api.GET('/api/home/activity')),
}

// 讀取（或重試）單一來源；這裡是頁面與 API 的邊界，失敗只影響這個來源，其他區塊照常顯示
async function load(key: SourceKey) {
  const source = sources[key] as Source<unknown>
  source.data = null
  source.error = null
  try {
    source.data = await LOADERS[key]()
  } catch (e) {
    source.error = e instanceof ApiError ? e.message : '無法連線到伺服器'
  }
}

// 摘要、待辦與網段先讀，全部結束後才讀維運與活動：後端是單一程序，同時送出會拖慢四格摘要（見 guide/performance.md）。
// load() 自行處理失敗，前一批有來源失敗時後一批仍會讀取；已離開首頁就不再送，避免拖慢下一頁
let left = false
onUnmounted(() => (left = true))
onMounted(async () => {
  await Promise.all((['devices', 'networks', 'pending', 'discovered', 'anomalies', 'upcoming'] as const).map(load))
  if (left) return
  for (const key of ['scan', 'notifications', 'reviews', 'activity'] as const) load(key)
})

// 首頁快速查詢：帶著關鍵字跳到設備清單，現場找設備時最常用。
function search() {
  router.push({ path: '/devices', query: keyword.value.trim() ? { q: keyword.value.trim() } : {} })
}

// 摘要列展開的設備明細；在線以每台設備的整體狀態判定，多張網卡只計一次
const detail = ref<'total' | 'online' | null>(null)
const onlineList = computed(() => sources.deviceList.data?.filter((d) => d.online_status === 'online') ?? [])
const detailDevices = computed(() => (detail.value === 'online' ? onlineList.value : (sources.deviceList.data ?? [])))

// 是否已送出過明細請求；讀取中或失敗後切換明細都不重送，失敗由重試按鈕處理
let listRequested = false

// 讀取設備明細，成功後以同一份清單更新摘要：兩者讀取時間不同，數量可能已改變，不能讓數字與展開的明細對不上
async function loadDeviceList() {
  listRequested = true
  await load('deviceList')
  if (sources.deviceList.data) sources.devices.data = { total: sources.deviceList.data.length, online: onlineList.value.length }
}

// 切換明細；完整清單只在第一次展開時讀取，之後收合再展開沿用
function toggleDetail(kind: 'total' | 'online') {
  detail.value = detail.value === kind ? null : kind
  if (detail.value && !listRequested) loadDeviceList()
}

// 異常摘要帶到首頁的完整異常列
function showAnomalies() {
  document.getElementById('home-anomalies')?.scrollIntoView({ block: 'start' })
}

// 待辦區塊依規格的優先順序：異常、待確認、60 天到期、待補。有資料（或尚未確定為空）的先列，確定為零筆的縮成簡短提示排在後面
const TODO_ORDER = ['anomalies', 'discovered', 'upcoming', 'pending'] as const
type TodoKey = (typeof TODO_ORDER)[number]
const TODO_META: Record<TodoKey, { title: string; link: string | null; empty: string }> = {
  anomalies: { title: 'IP 異常', link: null, empty: '所有已觀測的設備都使用保留 IP。' },
  discovered: { title: '待確認設備', link: '/discovered', empty: '沒有未登記的設備。' },
  upcoming: { title: '未來 60 天到期', link: '/renewals', empty: '近期沒有需要處理的到期事項。' },
  pending: { title: '待補資料', link: '/devices/pending', empty: '目前沒有待補資料。' },
}
const todoOrder = computed(() => {
  const isEmpty = (key: TodoKey) => sources[key].data?.length === 0
  return [...TODO_ORDER.filter((k) => !isEmpty(k)), ...TODO_ORDER.filter(isEmpty)]
})

// 直接在首頁標記已處理；成功才從清單移除並更新數量，失敗保留該筆並提示，可再按一次重試。
async function acknowledge(item: Upcoming) {
  try {
    await unwrap(api.POST('/api/reminders/ack', { body: { source_type: item.source_type, source_id: item.source_id, due_date: item.due_date } }))
  } catch (e) {
    message.error(e instanceof ApiError ? e.message : '無法連線到伺服器')
    return
  }
  sources.upcoming.data = (sources.upcoming.data ?? []).filter((u) => u !== item)
  message.success(`已標記「${item.title}」為已處理`)
}

// 維運狀態：三個來源各自讀取與重試；「重新整理」只更新這三項，因為它們會隨排程掃描與發送在背景改變
const OPS = [
  { key: 'scan', title: '最近掃描', link: '/scan' },
  { key: 'notifications', title: '通知', link: '/notifications' },
  { key: 'reviews', title: 'IP 位址核對', link: '/access#address-review' },
] as const
const opsLoading = computed(() => OPS.some(({ key }) => !sources[key].data && !sources[key].error))
const lastScan = computed(() => sources.scan.data?.[0])

// 失敗通知的明細連結：起迄時間原樣帶過去，不經 Date 轉換（會捨去微秒），明細才會和這裡的筆數一致
const failedLink = computed(() => {
  const { since, until } = sources.notifications.data!
  return { path: '/notifications', query: { status: 'failed', since, until } }
})

// 網段配置率：容量扣除網路與廣播位址（2^(32−前綴) − 2）；配置數取已登記的 IP 配置，不用在線或掃描數代替。
// 百分比最多一位小數；/31、/32 沒有可配置的主機位址，不顯示比率
function usage(network: Schemas['NetworkOut']) {
  const prefix = Number(network.cidr.split('/')[1])
  const capacity = 2 ** (32 - prefix) - 2
  const percent = capacity > 0 ? Math.round((network.assignment_count / capacity) * 1000) / 10 : null
  return { capacity, percent }
}
</script>

<template>
  <div class="stack">
    <div class="page-head">
      <h1 class="page-title">首頁</h1>
      <NButton type="primary" @click="router.push('/devices/new')">新增設備</NButton>
    </div>

    <form class="search panel" role="search" data-region="search" @submit.prevent="search">
      <label for="home-search" class="section-title">找設備</label>
      <div class="search-row">
        <NInput v-model:value="keyword" placeholder="搜尋設備、IP、MAC…" clearable :input-props="{ id: 'home-search' }" />
        <NButton attr-type="submit">搜尋</NButton>
      </div>
    </form>

    <!-- 四項摘要：數字是最近一次讀取的快照，不是即時監測 -->
    <div class="summary" data-testid="home-summary" data-region="summary">
      <button type="button" class="card" data-testid="summary-total" :aria-expanded="detail === 'total'" :disabled="!sources.devices.data" @click="toggleDetail('total')">
        <span class="label">設備總數</span>
        <span class="value">{{ sources.devices.data?.total ?? (sources.devices.error ? '—' : '…') }}</span>
        <span v-if="sources.devices.error" class="state">無法載入</span>
      </button>
      <button type="button" class="card" data-testid="summary-online" :aria-expanded="detail === 'online'" :disabled="!sources.devices.data" @click="toggleDetail('online')">
        <span class="label">在線設備</span>
        <span class="value">{{ sources.devices.data?.online ?? (sources.devices.error ? '—' : '…') }}</span>
        <span v-if="sources.devices.error" class="state">無法載入</span>
      </button>
      <RouterLink to="/discovered" class="card" data-testid="summary-discovered">
        <span class="label">待確認設備</span>
        <span class="value">{{ sources.discovered.data?.length ?? (sources.discovered.error ? '—' : '…') }}</span>
        <span v-if="sources.discovered.error" class="state">無法載入</span>
      </RouterLink>
      <button type="button" class="card" data-testid="summary-anomalies" :disabled="!sources.anomalies.data" @click="showAnomalies">
        <span class="label">IP 異常</span>
        <span class="value" :class="{ alert: (sources.anomalies.data?.length ?? 0) > 0 }">{{ sources.anomalies.data?.length ?? (sources.anomalies.error ? '—' : '…') }}</span>
        <span v-if="sources.anomalies.error" class="state">無法載入</span>
      </button>
    </div>

    <div v-if="sources.devices.error" class="panel state-row" role="alert" data-testid="devices-error">
      <span>無法載入設備：{{ sources.devices.error }}</span>
      <NButton size="small" @click="load('devices')">重試</NButton>
    </div>

    <section
      v-if="detail"
      class="panel"
      data-testid="summary-detail"
      :aria-label="detail === 'online' ? '在線設備' : '所有設備'"
      :aria-busy="!sources.deviceList.data && !sources.deviceList.error"
    >
      <div v-if="sources.deviceList.error" class="state-row" role="alert">
        <span class="error">無法載入設備明細：{{ sources.deviceList.error }}</span>
        <NButton size="small" @click="loadDeviceList">重試</NButton>
      </div>
      <NSkeleton v-else-if="!sources.deviceList.data" text :repeat="2" />
      <p v-else-if="detailDevices.length === 0" class="muted empty">目前沒有{{ detail === 'online' ? '在線的' : '' }}設備。</p>
      <ul v-else class="device-links">
        <li v-for="d in detailDevices" :key="d.id">
          <RouterLink :to="`/devices/${d.id}`">{{ d.name }}</RouterLink>
          <span class="muted">{{ d.type_name }}</span>
        </li>
      </ul>
    </section>

    <div class="columns">
      <div class="todos" data-testid="home-todos" data-region="todos">
        <template v-for="key in todoOrder" :key="key">
          <section
            :id="key === 'anomalies' ? 'home-anomalies' : undefined"
            class="panel block"
            :class="{ compact: sources[key].data?.length === 0 }"
            :data-testid="`todo-${key}`"
            :aria-labelledby="`todo-${key}-title`"
          >
            <div class="block-head">
              <h2 :id="`todo-${key}-title`" class="section-title">
                <RouterLink v-if="TODO_META[key].link" :to="TODO_META[key].link!" class="head-link">{{ TODO_META[key].title }}</RouterLink>
                <template v-else>{{ TODO_META[key].title }}</template>
              </h2>
              <span
                v-if="sources[key].data"
                class="count"
                :class="{ zero: sources[key].data!.length === 0 }"
                :data-testid="`${key === 'anomalies' ? 'anomaly' : key}-count`"
              >
                {{ sources[key].data!.length }}
              </span>
            </div>

            <div v-if="sources[key].error" class="state-row" role="alert">
              <span class="error">無法載入：{{ sources[key].error }}</span>
              <NButton size="small" @click="load(key)">重試</NButton>
            </div>
            <NSkeleton v-else-if="!sources[key].data" text :repeat="2" />
            <p v-else-if="sources[key].data!.length === 0" class="muted empty">{{ TODO_META[key].empty }}</p>

            <ul v-else-if="key === 'anomalies'" class="rows" data-testid="anomaly-list">
              <li v-for="a in sources.anomalies.data" :key="a.assignment_id">
                <RouterLink :to="`/devices/${a.device_id}`">{{ a.device_name }}</RouterLink>
                <span class="muted">保留 {{ a.ip }}，實際 {{ a.observed_ip }}</span>
              </li>
            </ul>
            <ul v-else-if="key === 'discovered'" class="rows">
              <li v-for="h in sources.discovered.data!.slice(0, 4)" :key="h.id">
                <AddressTape :value="h.mac" :private="h.is_private_mac" />
                <span class="muted">{{ h.vendor ?? '廠牌不明' }}</span>
              </li>
            </ul>
            <ul v-else-if="key === 'upcoming'" class="rows" data-testid="upcoming-list">
              <li v-for="item in sources.upcoming.data" :key="`${item.source_type}-${item.source_id}-${item.due_date}`">
                <div class="row-main">
                  <RouterLink :to="item.link">{{ item.title }}</RouterLink>
                  <NTag size="small" :bordered="false">{{ item.kind_label }}</NTag>
                  <NTag v-if="item.auto_renew" size="small" type="info" :bordered="false">自動續約</NTag>
                </div>
                <div class="row-side">
                  <span class="muted">{{ item.due_date }}</span>
                  <span class="days" :class="{ overdue: item.days_left < 0 }">{{ describeDays(item.days_left) }}</span>
                  <NButton size="tiny" @click="acknowledge(item)">已處理</NButton>
                </div>
              </li>
            </ul>
            <template v-else>
              <ul class="rows">
                <li v-for="item in sources.pending.data!.slice(0, 5)" :key="item.id">
                  <RouterLink :to="`/devices/${item.id}`">{{ item.name }}</RouterLink>
                  <span class="muted">{{ item.missing.map((m) => MISSING_LABELS[m]).join('、') }}</span>
                </li>
              </ul>
              <RouterLink v-if="sources.pending.data!.length > 5" to="/devices/pending">查看全部 {{ sources.pending.data!.length }} 台</RouterLink>
            </template>
          </section>
        </template>
      </div>

      <div class="side">
        <section class="panel" data-testid="home-operations" data-region="operations" aria-labelledby="home-operations-title">
          <div class="block-head">
            <h2 id="home-operations-title" class="section-title">維運狀態</h2>
            <NButton size="small" :loading="opsLoading" @click="OPS.forEach(({ key }) => load(key))">重新整理</NButton>
          </div>
          <ul class="rows">
            <li v-for="{ key, title, link } in OPS" :key="key" class="op" :data-testid="`ops-${key}`" :aria-busy="!sources[key].data && !sources[key].error">
              <RouterLink :to="link">{{ title }}</RouterLink>
              <div v-if="sources[key].error" class="state-row" role="alert">
                <span class="error">無法載入：{{ sources[key].error }}</span>
                <NButton size="small" @click="load(key)">重試</NButton>
              </div>
              <NSkeleton v-else-if="!sources[key].data" text />
              <template v-else-if="key === 'scan'">
                <span v-if="!lastScan">尚無掃描紀錄</span>
                <template v-else>
                  <span v-if="lastScan.error" class="bad">掃描失敗：{{ lastScan.error }}</span>
                  <span v-else>找到 {{ lastScan.found_count }} 台，新設備 {{ lastScan.new_count }} 台</span>
                  <span class="muted">{{ formatDateTime(lastScan.started_at) }}</span>
                </template>
              </template>
              <template v-else-if="key === 'notifications'">
                <span :class="{ warn: !sources.notifications.data!.channel_configured }">{{ sources.notifications.data!.channel_configured ? '管道已設定' : '管道未設定，通知不會送出' }}</span>
                <span>近 7 天<RouterLink :to="failedLink" :class="{ bad: sources.notifications.data!.failed > 0 }">失敗 {{ sources.notifications.data!.failed }} 筆</RouterLink></span>
                <span class="muted">統計至 {{ formatDateTime(sources.notifications.data!.until) }}</span>
              </template>
              <span v-else-if="sources.reviews.data!.count > 0" class="warn">{{ sources.reviews.data!.count }} 筆待核對</span>
              <span v-else class="muted">沒有待核對的位址</span>
            </li>
          </ul>
        </section>

        <section class="panel networks" data-testid="home-networks" data-region="networks" aria-labelledby="home-networks-title">
          <h2 id="home-networks-title" class="section-title">網段配置</h2>
          <div v-if="sources.networks.error" class="state-row" role="alert">
            <span class="error">無法載入網段：{{ sources.networks.error }}</span>
            <NButton size="small" @click="load('networks')">重試</NButton>
          </div>
          <NSkeleton v-else-if="!sources.networks.data" text :repeat="2" />
          <p v-else-if="sources.networks.data.length === 0" class="muted empty">尚未設定網段。<RouterLink to="/networks">前往設定</RouterLink></p>
          <ul v-else class="network-list">
            <li v-for="n in sources.networks.data" :key="n.id">
              <RouterLink :to="`/ip-overview?network=${n.id}`" class="network-name">{{ n.name }}</RouterLink>
              <span class="muted mono">{{ n.cidr }}</span>
              <template v-if="usage(n).percent !== null">
                <div
                  class="bar"
                  role="progressbar"
                  :aria-label="`${n.name} 配置率`"
                  aria-valuemin="0"
                  aria-valuemax="100"
                  :aria-valuenow="usage(n).percent!"
                >
                  <span :style="{ width: `${Math.min(usage(n).percent!, 100)}%` }" />
                </div>
                <span class="usage">已配置 {{ n.assignment_count }}／{{ usage(n).capacity }}，{{ usage(n).percent }}%</span>
              </template>
              <span v-else class="usage muted">已配置 {{ n.assignment_count }}，沒有可配置的主機位址</span>
            </li>
          </ul>
        </section>

        <section class="panel" data-testid="home-activity" data-region="activity" aria-labelledby="home-activity-title">
          <h2 id="home-activity-title" class="section-title">近期活動</h2>
          <div v-if="sources.activity.error" class="state-row" role="alert">
            <span class="error">無法載入近期活動：{{ sources.activity.error }}</span>
            <NButton size="small" @click="load('activity')">重試</NButton>
          </div>
          <NSkeleton v-else-if="!sources.activity.data" text :repeat="2" />
          <p v-else-if="sources.activity.data.length === 0" class="muted empty">還沒有活動。新增設備，或儲存 Nginx、Tunnel 的設定內容後會列在這裡。</p>
          <ol v-else class="rows">
            <li v-for="a in sources.activity.data" :key="`${a.kind}-${a.id}`">
              <RouterLink :to="a.link" class="activity-name">{{ a.name }}</RouterLink>
              <span class="muted">{{ ACTIVITY_LABELS[a.kind] }}，<time :datetime="a.created_at">{{ formatDateTime(a.created_at) }}</time></span>
            </li>
          </ol>
        </section>
      </div>
    </div>
  </div>
</template>

<style scoped>
.search-row {
  display: flex;
  gap: 8px;
}

.search .section-title {
  display: block;
}

/* 摘要：桌面一列四格，手機二乘二；每格都是可操作的按鈕或連結，至少 44px 高 */
.summary {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
  min-height: 44px;
  padding: 12px 16px;
  border: 1px solid var(--line);
  border-radius: var(--radius-panel);
  background: var(--panel);
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: border-color 0.15s ease;
}

.card:hover:not(:disabled) {
  border-color: var(--primary);
  text-decoration: none;
}

.card:disabled {
  cursor: default;
}

.card[aria-expanded='true'] {
  border-color: var(--primary);
}

.label {
  color: var(--ink-soft);
  font-size: var(--text-sm);
}

.value {
  font-size: var(--text-page);
  font-weight: 700;
  line-height: 1.2;
}

.value.alert {
  color: var(--danger);
}

.state {
  color: var(--danger);
  font-size: var(--text-aux);
}

.state-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 12px;
}

.device-links {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 8px 16px;
  list-style: none;
  margin: 0;
  padding: 0;
}

.device-links li {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 8px;
}

/* 桌面待辦一欄，維運、網段與活動一欄；手機依序先待辦再其他 */
.columns {
  display: grid;
  grid-template-columns: minmax(0, 3fr) minmax(0, 2fr);
  gap: 16px;
  align-items: start;
}

.todos,
.side {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.block-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}

.block-head .section-title {
  margin: 0;
}

.head-link {
  color: inherit;
}

/* 零筆區塊縮成一行：名稱、數量與入口，空狀態說明以輔助文字接在下方 */
.block.compact {
  padding-block: 12px;
}

.block.compact .block-head {
  margin-bottom: 4px;
}

.block.compact .section-title {
  font-size: var(--text-body);
}

/* 數量以琥珀深色當文字（--amber 當文字對比不足 4.5:1），為零時退為輔助色 */
.count {
  font-size: var(--text-page);
  font-weight: 700;
  line-height: 1;
  color: var(--amber-ink);
}

.compact .count {
  font-size: var(--text-section);
}

.count.zero {
  color: var(--ink-soft);
}

.empty {
  margin: 0;
  font-size: var(--text-sm);
}

.rows {
  list-style: none;
  margin: 0 0 8px;
  padding: 0;
}

.rows li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 4px 12px;
  padding: 8px 0;
  border-top: 1px solid var(--line);
}

.rows .muted {
  font-size: var(--text-sm);
}

/* 維運狀態每列上下排：項目名稱連到明細頁，下面是結果與時間 */
.rows .op {
  flex-direction: column;
  align-items: stretch;
  font-size: var(--text-sm);
}

.op > a {
  align-self: flex-start;
  font-size: var(--text-body);
}

.op span > a {
  margin-left: 4px;
}

.bad {
  color: var(--danger);
}

.warn {
  color: var(--amber-ink);
}

.activity-name {
  min-width: 0;
  overflow-wrap: anywhere;
}

.row-main,
.row-side {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.days {
  font-weight: 600;
  color: var(--amber-ink);
}

.days.overdue {
  color: var(--danger);
}

.network-list {
  display: flex;
  flex-direction: column;
  gap: 16px;
  list-style: none;
  margin: 0;
  padding: 0;
}

.network-list li {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 4px 8px;
}

.network-name {
  font-weight: 600;
}

.mono {
  font-family: var(--font-mono);
  font-size: var(--text-aux);
}

.bar {
  flex-basis: 100%;
  height: 8px;
  background: var(--track);
  border-radius: 4px;
  overflow: hidden;
}

.bar span {
  display: block;
  height: 100%;
  background: var(--primary);
}

.usage {
  font-size: var(--text-sm);
}

@media (max-width: 767px) {
  .summary {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .columns {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
