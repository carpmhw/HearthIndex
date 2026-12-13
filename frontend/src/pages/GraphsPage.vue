<script setup lang="ts">
import { NButton, NRadioButton, NRadioGroup, NSkeleton, NSwitch } from 'naive-ui'
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { api, unwrap, type Schemas } from '../api/client'
import GraphExportDialog from '../components/GraphExportDialog.vue'
import GraphView from '../components/GraphView.vue'
import { useIsMobile } from '../composables/useIsMobile'
import { flattenGraph } from '../utils/graphTree'

type Kind = 'hosts' | 'exposure' | 'dependencies' | 'power' | 'zones' | 'wiring'

const props = defineProps<{ kind: string }>()
const router = useRouter()
const graph = ref<Schemas['GraphOut'] | null>(null)
const includeRetired = ref(false)
// 存取圖是否沿服務關聯顯示一般依賴、採集、閘道與共用網路；代理轉發一律顯示。預設關閉，避免把依賴看成入口
const includeDependencies = ref(false)
const isMobile = useIsMobile()
// 手機可把節點圖切成階層清單；兩者用同一份圖資料
const display = ref<'graph' | 'list'>('graph')
// 匯出圖片：GraphView 提供目前視野；網段配置以畫面上可見的分區為「可見區域」
const exporting = ref(false)
const graphView = ref<InstanceType<typeof GraphView> | null>(null)
const zonePanel = ref<HTMLElement | null>(null)
function currentViewport() {
  return display.value === 'list' && isMobile.value ? null : (graphView.value?.viewport() ?? null)
}
function visibleZones(): Set<string> {
  const keys = new Set<string>()
  for (const el of zonePanel.value?.querySelectorAll<HTMLElement>('[data-zone-key]') ?? []) {
    const box = el.getBoundingClientRect()
    if (box.bottom > 0 && box.top < window.innerHeight) keys.add(el.dataset.zoneKey!)
  }
  return keys
}
// 聚焦的節點；換圖種時清除，切換顯示已淘汰時由 GraphView 判斷目標是否還在
const focus = ref<string | null>(null)

const KINDS: { value: Kind; label: string; hint: string }[] = [
  { value: 'hosts', label: '主機架構', hint: '實體主機 → VM／LXC → 服務' },
  { value: 'exposure', label: '存取路徑', hint: '存取網址 →（橘雲 Proxy）→ Tunnel → Nginx → Location → 服務 → 主機，內網與外網分開標示；虛線為 Tunnel 的 Connector 部署' },
  { value: 'dependencies', label: '服務依賴', hint: '來源服務 → 被使用的服務，箭頭為登記的方向；同名服務以主機區分，共用網路由 Docker 設定帶入' },
  { value: 'power', label: '供電', hint: 'UPS → 接在上面的設備' },
  { value: 'zones', label: '網段配置', hint: '各分區的 IP 使用量，點擊查看 IP 總覽' },
  { value: 'wiring', label: '實體接線', hint: '路由器 → 交換器／AP → 設備（含 Port）' },
]
const current = computed(() => KINDS.find((k) => k.value === props.kind) ?? KINDS[0])

// 依種類與是否顯示已淘汰設備重新載入；資料一改，重新開啟圖就是最新狀態。
async function load() {
  graph.value = null
  graph.value = await unwrap(
    api.GET('/api/graphs/{kind}', {
      params: { path: { kind: current.value.value }, query: { include_retired: includeRetired.value, include_dependencies: includeDependencies.value } },
    }),
  )
}

watch([() => props.kind, includeRetired, includeDependencies], load, { immediate: true })

// 圖例：線型與 GraphView 的連線樣式相同；存取圖另有 Connector 部署
const LEGEND: { semantic: string; label: string }[] = [
  { semantic: 'proxy', label: '代理轉發' },
  { semantic: 'publish', label: '入站發布' },
  { semantic: 'scrape', label: '監控採集' },
  { semantic: 'dependency', label: '一般依賴' },
  { semantic: 'shared_network', label: '共用網路' },
  { semantic: 'gateway', label: '出站閘道' },
]
const legend = computed(() =>
  current.value.value === 'exposure' ? [{ semantic: 'flow', label: '存取路徑' }, { semantic: 'deploy', label: 'Connector 部署' }, ...LEGEND] : current.value.value === 'dependencies' ? LEGEND : [],
)
watch(
  () => props.kind,
  () => (focus.value = null),
)

const KIND_LABELS: Record<string, string> = {
  device: '設備',
  service: '服務',
  nginx_site: 'Nginx',
  tunnel: 'Tunnel',
  hostname: '公開網址',
  url: '存取網址',
  location: 'Location',
  proxy: 'Proxy',
  address: '位址',
}
// 階層清單：依連線方向展開，共用下游與環以參照列出（見 utils/graphTree）
const treeRows = computed(() => (graph.value ? flattenGraph(graph.value.nodes, graph.value.edges) : []))

// 網段配置圖以長條呈現：依網段分組，解析節點的「已配置 / 總數」。
const zoneGroups = computed(() => {
  const groups = new Map<string, { label: string; used: number; total: number; link: string }[]>()
  for (const node of graph.value?.nodes ?? []) {
    const [used, total] = (node.sublabel ?? '0 / 0').split(' / ').map(Number)
    const list = groups.get(node.group ?? '') ?? []
    list.push({ label: node.label, used, total, link: node.link })
    groups.set(node.group ?? '', list)
  }
  return [...groups.entries()]
})
</script>

<template>
  <div class="stack">
    <div class="page-head">
      <h1 class="page-title">關聯圖</h1>
    </div>
    <div class="controls">
      <div class="kinds">
        <NRadioGroup :value="current.value" @update:value="(v: Kind) => router.push(`/graphs/${v}`)">
          <NRadioButton v-for="k in KINDS" :key="k.value" :value="k.value" :label="k.label" />
        </NRadioGroup>
      </div>
      <NButton size="small" :disabled="!graph" @click="exporting = true">匯出圖片</NButton>
      <label v-if="current.value === 'exposure'" class="toggle"><NSwitch v-model:value="includeDependencies" size="small" aria-label="顯示服務依賴" />顯示服務依賴</label>
      <label v-if="current.value !== 'zones' && current.value !== 'dependencies'" class="toggle"><NSwitch v-model:value="includeRetired" size="small" aria-label="顯示已淘汰／已轉出" />顯示已淘汰／已轉出</label>
    </div>
    <p class="muted">{{ current.hint }}。由現有資料自動產生，點節點可前往詳細頁。</p>
    <ul v-if="legend.length" class="legend" aria-label="圖例" data-testid="graph-legend">
      <li v-for="item in legend" :key="item.semantic"><span class="swatch" :class="`swatch-${item.semantic}`" aria-hidden="true" />{{ item.label }}</li>
    </ul>

    <NSkeleton v-if="!graph" height="420px" />
    <template v-else-if="current.value === 'zones'">
      <div ref="zonePanel" class="stack">
      <section v-for="[network, zones] in zoneGroups" :key="network" class="panel">
        <h2 class="section-title">{{ network }}</h2>
        <ul class="bars" data-testid="zone-bars">
          <li v-for="z in zones" :key="z.link" :data-zone-key="z.link">
            <RouterLink :to="z.link" class="bar-link">
              <span class="bar-label">{{ z.label }}</span>
              <span class="bar" role="img" :aria-label="`已配置 ${z.used}，共 ${z.total}`"><span :style="{ width: `${z.total ? (z.used / z.total) * 100 : 0}%` }" /></span>
              <span class="muted">{{ z.used }} / {{ z.total }}</span>
            </RouterLink>
          </li>
        </ul>
      </section>
      <p v-if="zoneGroups.length === 0" class="panel muted">尚未設定任何分區。</p>
      </div>
    </template>
    <template v-else>
      <NRadioGroup v-if="isMobile" v-model:value="display" size="small" class="display-toggle">
        <NRadioButton value="graph" label="圖" />
        <NRadioButton value="list" label="清單" />
      </NRadioGroup>
      <p v-if="graph.nodes.length === 0" class="panel muted">目前沒有可畫出的關聯。</p>
      <ul v-else-if="isMobile && display === 'list'" class="panel tree" data-testid="graph-list" aria-label="階層清單">
        <li v-for="row in treeRows" :key="row.key" :data-depth="row.depth" :style="{ paddingLeft: `${row.depth * 16}px` }">
          <span v-if="row.edgeLabel" class="edge-label">{{ row.edgeLabel }}</span>
          <span v-else-if="row.depth" class="edge-label" aria-hidden="true" />
          <span class="kind">{{ KIND_LABELS[row.node.kind] ?? row.node.kind }}</span>
          <RouterLink :to="row.node.link" data-node>{{ row.node.label }}</RouterLink>
          <span v-if="row.node.sublabel" class="muted small">{{ row.node.sublabel }}</span>
          <span v-if="row.isRef" class="muted small">（見上方）</span>
        </li>
      </ul>
      <GraphView v-else ref="graphView" v-model:focus="focus" :nodes="graph.nodes" :edges="graph.edges" />
      <section v-if="graph.unwired.length" class="panel" aria-labelledby="unwired-title">
        <h2 id="unwired-title" class="section-title">未接線紀錄</h2>
        <p class="muted small">這些設備有網卡，但還沒填「連接到」。</p>
        <div class="unwired">
          <RouterLink v-for="d in graph.unwired" :key="d.id" :to="`/devices/${d.id}`">{{ d.name }}</RouterLink>
        </div>
      </section>
    </template>
    <GraphExportDialog
      v-if="graph"
      v-model:show="exporting"
      :graph-name="current.label"
      :nodes="current.value === 'zones' ? undefined : graph.nodes"
      :edges="current.value === 'zones' ? undefined : graph.edges"
      :zones="current.value === 'zones' ? zoneGroups.map(([network, zones]) => ({ network, zones: zones.map((z) => ({ key: z.link, label: z.label, used: z.used, total: z.total })) })) : undefined"
      :visible-zones="visibleZones"
      :viewport="currentViewport"
      :focus="focus"
      :kind-labels="KIND_LABELS"
    />
  </div>
</template>

<style scoped>
/* 圖例：以與連線相同的顏色與線型示意，文字說明語意；箭頭方向即登記的使用方向 */
.legend {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
  font-size: var(--text-sm);
  color: var(--ink-soft);
}

.legend li {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.swatch {
  width: 28px;
  border-top: 2px solid var(--ink-soft);
}

.swatch-deploy {
  border-top-style: dashed;
}

.swatch-proxy {
  border-top-color: var(--amber);
}

.swatch-publish {
  border-top-color: var(--primary);
}

.swatch-scrape {
  border-top: 2px dashed var(--success);
}

.swatch-dependency {
  border-top-style: dashed;
}

.swatch-shared_network {
  border-top-style: dotted;
  border-top-width: 3px;
}

.swatch-gateway {
  border-top: 2px dashed var(--orange);
}

.display-toggle {
  align-self: flex-start;
}

/* 階層清單：以縮排表示上下游，每列可換行；連線標籤與種類用輔助文字 */
.tree {
  list-style: none;
  margin: 0;
  display: flex;
  flex-direction: column;
}

.tree li {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 2px 8px;
  padding-block: 8px;
  border-top: 1px solid var(--line);
}

.tree li:first-child {
  border-top: 0;
}

.tree .kind,
.tree .edge-label {
  color: var(--ink-soft);
  font-size: var(--text-aux);
}

.tree .edge-label::before {
  content: '↳ ';
}

.controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}

/* 窄螢幕時六個切換按鈕放不下，改為可水平捲動而不撐寬頁面 */
.kinds {
  max-width: 100%;
  overflow-x: auto;
}

.toggle {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: var(--text-sm);
}

.bars {
  list-style: none;
  margin: 0;
  padding: 0;
}

.bar-link {
  display: grid;
  grid-template-columns: 180px 1fr 80px;
  align-items: center;
  gap: 12px;
  padding: 8px 0;
  color: inherit;
}

.bar-link:hover {
  text-decoration: none;
}

.bar-link:hover .bar-label {
  color: var(--primary);
}

.bar {
  height: 10px;
  background: var(--track);
  border-radius: 5px;
  overflow: hidden;
}

.bar span {
  display: block;
  height: 100%;
  background: var(--primary);
}

.unwired {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
}

@media (max-width: 767px) {
  .bar-link {
    grid-template-columns: 1fr 70px;
  }

  .bar {
    grid-column: 1 / -1;
    grid-row: 2;
  }
}
</style>
