<script setup lang="ts">
import { Controls } from '@vue-flow/controls'
import '@vue-flow/controls/dist/style.css'
import { BaseEdge, Handle, MarkerType, Position, VueFlow, getRectOfNodes, getTransformForBounds, type VueFlowStore } from '@vue-flow/core'
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'
import { NButton, NSelect } from 'naive-ui'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import DeviceIcon from './DeviceIcon.vue'
import { useIsMobile } from '../composables/useIsMobile'
import { NODE_WIDTH, canvasMeasure, layoutGraph, type GraphEdgeIn, type GraphNodeIn } from '../utils/graphLayout'

// 共用關聯圖：自動排版、可縮放平移，節點是前往對應詳細頁的連結（點擊與鍵盤 Enter 共用）。
// focus 為聚焦的節點 id（由父層持有，換圖時由父層清除）；聚焦只改變強調樣式，不改資料範圍、不攔截點擊跳轉。
// edges 是展示用連線（依賴圖已依檢視模式轉換）；flowMode 時聚焦摘要改以流入、流出、雙向、無方向描述。
const props = defineProps<{ nodes: GraphNodeIn[]; edges: GraphEdgeIn[]; focus: string | null; flowMode?: boolean }>()
const emit = defineEmits<{ 'update:focus': [value: string | null] }>()
const isMobile = useIsMobile()
// 副標以畫布量測後分行，節點高度與畫面一致；匯出對話框用同一套量測
const measure = canvasMeasure()
const layout = computed(() => layoutGraph(props.nodes, props.edges, measure))
const container = ref<HTMLElement | null>(null)
let flow: VueFlowStore | null = null

// 節點名稱字級（.node 的 var(--text-aux)）與縮放後的最低可讀字級
const LABEL_FONT_SIZE = 13
const MIN_READABLE_PX = 12

// 視野模式：auto 由程式維持可讀視野；fit 是使用者選的適應全部；manual 是使用者自行平移或縮放。
// 畫布尺寸改變時 auto 重算、fit 重新容納整圖、manual 不動；重設縮放與換圖（VueFlow 重建）回到 auto。
let mode: 'auto' | 'fit' | 'manual' = 'auto'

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

// 可讀視野：非手機先以 Vue Flow 適應全部的同一套算法估算整圖倍率，名稱仍達 12px 就直接容納整圖；
// 否則（含手機）以第一個根節點（沒有上游；沒有根就取第一個節點）靠左置中、100% 縮放，其他節點靠平移查看。
// 依實際畫布而非斷點判斷，側欄開合、圖的大小不同都能涵蓋。空圖沒有節點，不調整。
function readableView() {
  if (!flow || !container.value) return
  const measured = flow.getNodes.value.filter((n) => n.dimensions.width && n.dimensions.height)
  if (!isMobile.value && measured.length) {
    const { width, height } = flow.dimensions.value
    const fit = getTransformForBounds(getRectOfNodes(measured), width, height, flow.minZoom.value, flow.maxZoom.value)
    if (fit.zoom * LABEL_FONT_SIZE >= MIN_READABLE_PX) {
      flow.setViewport(fit)
      return
    }
  }
  const targets = new Set(props.edges.map((e) => e.target))
  const root = layout.value.nodes.find((n) => !targets.has(n.id)) ?? layout.value.nodes[0]
  if (!root) return
  flow.setViewport({ x: 16 - root.position.x, y: container.value.clientHeight / 2 - root.position.y - root.data.height / 2, zoom: 1 })
}

// VueFlow 依節點組合重建時會再次觸發，因此換圖也回到自動模式
// 匯出「目前視野」用：畫布平移縮放與可見尺寸；畫布尚未就緒時回傳 null。只讀取，不改變視野
function viewport() {
  if (!flow || !container.value) return null
  const { x, y, zoom } = flow.getViewport()
  return { x, y, zoom, width: container.value.clientWidth, height: container.value.clientHeight }
}

defineExpose({ viewport })

function onPaneReady(instance: VueFlowStore) {
  flow = instance
  mode = 'auto'
  readableView()
}

function fitAll() {
  mode = 'fit'
  flow?.fitView()
}

function resetZoom() {
  mode = 'auto'
  readableView()
}

// 使用者以拖曳、滾輪或縮放按鈕改變視野後，尺寸變動不再覆蓋其選擇。
// Vue Flow 只在使用者操作（有來源事件）時發出 move-end，程式設定的視野不會誤判為手動。
function onUserMove() {
  mode = 'manual'
}

// 觀察畫布容器而非視窗：側欄開合與跨斷點都會改變畫布寬度。同一畫格內的多次變更合併處理，忽略零尺寸（隱藏中）
let frame = 0
const resizeObserver = new ResizeObserver((entries) => {
  const { width, height } = entries[0].contentRect
  if (!width || !height) return
  cancelAnimationFrame(frame)
  frame = requestAnimationFrame(() => {
    if (mode === 'auto') readableView()
    else if (mode === 'fit') flow?.fitView()
  })
})
onMounted(() => resizeObserver.observe(container.value!))
onBeforeUnmount(() => {
  resizeObserver.disconnect()
  cancelAnimationFrame(frame)
})

// 鍵盤焦點移到節點連結時，只平移（維持倍率）讓節點完整進入畫布；已在畫面內就不動，也不切換視野模式。
// 以排版座標與各節點高度計算，不受瀏覽器聚焦時的捲動影響；高於畫布的節點置中後仍只能顯示中段
function onFocusIn(event: FocusEvent) {
  const id = (event.target as HTMLElement).closest<HTMLElement>('.vue-flow__node')?.dataset.id
  const node = layout.value.nodes.find((n) => n.id === id)
  if (!flow || !node) return
  const { x, y, zoom } = flow.getViewport()
  const { width, height } = flow.dimensions.value
  const left = node.position.x * zoom + x
  const top = node.position.y * zoom + y
  const h = node.data.height
  if (left >= 0 && top >= 0 && left + NODE_WIDTH * zoom <= width && top + h * zoom <= height) return
  flow.setCenter(node.position.x + NODE_WIDTH / 2, node.position.y + h / 2, { zoom })
}

// 瀏覽器把焦點元素捲入畫面時也會捲動 overflow: hidden 的畫布容器，造成節點與連線錯位；一律歸零，改由視野平移呈現
function onInnerScroll(event: Event) {
  const el = event.target as HTMLElement
  el.scrollLeft = 0
  el.scrollTop = 0
}

// 聚焦節點的直接上游與下游（只看相鄰一層）。資料流向模式下雙向與無方向的連線沒有上下游之分，另外列出；
// 其他圖與依賴模式的箭頭都在終點，分組結果與原本相同。
const related = computed(() => {
  const id = props.focus
  if (!id) return null
  const other = (e: GraphEdgeIn) => (e.source === id ? e.target : e.source)
  const touching = props.edges.filter((e) => e.source === id || e.target === id)
  const directed = (e: GraphEdgeIn) => !props.flowMode || (e.arrows ?? 'end') === 'end'
  const upstream = touching.filter((e) => directed(e) && e.target === id).map(other)
  const downstream = touching.filter((e) => directed(e) && e.source === id).map(other)
  const both = touching.filter((e) => !directed(e) && e.arrows === 'both').map(other)
  const none = touching.filter((e) => !directed(e) && e.arrows === 'none').map(other)
  return { upstream, downstream, both, none, all: new Set(touching.map(other)) }
})

// 換資料後（例如切換顯示已淘汰）聚焦的節點不在圖上時清除聚焦
watch(
  () => props.nodes,
  (nodes) => {
    if (props.focus && !nodes.some((n) => n.id === props.focus)) emit('update:focus', null)
  },
)

// 依聚焦狀態加上節點與連線的強調樣式。沒有聚焦時也要明確給空字串：Vue Flow 更新節點時會保留舊屬性，省略 class 會留下上次的樣式
const flowNodes = computed(() =>
  layout.value.nodes.map((n) => {
    const cls = !related.value ? '' : n.id === props.focus ? 'is-focus' : related.value.all.has(n.id) ? 'is-related' : 'is-dim'
    return { ...n, class: cls }
  }),
)
// 連線依語意加上線型 class（edge-{語意}），並依排版結果的 arrows 畫終點、兩端或不畫箭頭（Connector 部署不畫）。
// 同方向的平行邊改用 parallel 自訂連線，依 offset 彎曲分開。
const flowEdges = computed(() =>
  layout.value.edges.map((e) => {
    const cls = !related.value ? '' : e.source === props.focus || e.target === props.focus ? 'edge-related' : 'edge-dim'
    return {
      ...e,
      type: e.offset ? 'parallel' : 'default',
      data: { offset: e.offset, arrows: e.arrows },
      markerEnd: e.arrows === 'none' ? undefined : MarkerType.ArrowClosed,
      markerStart: e.arrows === 'both' ? MarkerType.ArrowClosed : undefined,
      class: [cls, e.deployment ? 'edge-deploy' : '', `edge-${e.semantic}`].filter(Boolean).join(' '),
    }
  }),
)

// 平行邊的路徑：以起訖中點往垂直方向偏移 offset 的二次曲線，標籤放在曲線頂點
function parallelPath(p: { sourceX: number; sourceY: number; targetX: number; targetY: number; data: { offset: number } }) {
  const dx = p.targetX - p.sourceX
  const dy = p.targetY - p.sourceY
  const length = Math.hypot(dx, dy) || 1
  // 控制點偏移量取兩倍，曲線頂點才會落在 offset 處
  const cx = (p.sourceX + p.targetX) / 2 - (dy / length) * p.data.offset * 2
  const cy = (p.sourceY + p.targetY) / 2 + (dx / length) * p.data.offset * 2
  return {
    path: `M ${p.sourceX},${p.sourceY} Q ${cx},${cy} ${p.targetX},${p.targetY}`,
    labelX: (p.sourceX + 2 * cx + p.targetX) / 4,
    labelY: (p.sourceY + 2 * cy + p.targetY) / 4,
  }
}

const labelOf = (id: string) => props.nodes.find((n) => n.id === id)?.label ?? id
const focusOptions = computed(() => props.nodes.map((n) => ({ label: `${n.label}（${KIND_LABELS[n.kind] ?? n.kind}）`, value: n.id })))
</script>

<template>
  <div class="graph-wrap">
    <div class="toolbar">
      <NButton size="small" @click="fitAll">適應全部</NButton>
      <NButton size="small" @click="resetZoom">重設縮放</NButton>
      <NSelect
        :value="focus"
        :options="focusOptions"
        filterable
        clearable
        placeholder="聚焦節點"
        data-control-label="聚焦節點"
        class="focus-select"
        @update:value="(v: string | null) => emit('update:focus', v)"
      />
      <NButton v-if="focus" size="small" @click="emit('update:focus', null)">取消聚焦</NButton>
    </div>
    <p v-if="related" class="focus-summary" aria-live="polite" data-testid="focus-summary">
      <template v-if="flowMode">
        聚焦 {{ labelOf(focus!) }}：流入自 {{ related.upstream.map(labelOf).join('、') || '無' }}；流出至 {{ related.downstream.map(labelOf).join('、') || '無' }}<template v-if="related.both.length">；雙向 {{ related.both.map(labelOf).join('、') }}</template><template v-if="related.none.length">；無方向 {{ related.none.map(labelOf).join('、') }}</template>
      </template>
      <template v-else>
        聚焦 {{ labelOf(focus!) }}：上游 {{ related.upstream.map(labelOf).join('、') || '無' }}；下游 {{ related.downstream.map(labelOf).join('、') || '無' }}
      </template>
    </p>
    <!-- 節點外框不可聚焦也不可選取，Tab 與 Enter 交給節點內的連結，避免同一節點兩個焦點、一次操作導覽兩次 -->
    <div ref="container" class="graph" data-testid="graph" @focusin="onFocusIn" @scroll.capture="onInnerScroll">
      <VueFlow
        :key="layout.nodes.map((n) => n.id).join()"
        :nodes="flowNodes"
        :edges="flowEdges"
        :nodes-draggable="false"
        :nodes-connectable="false"
        :nodes-focusable="false"
        :edges-focusable="false"
        :elements-selectable="false"
        :min-zoom="0.2"
        @pane-ready="onPaneReady"
        @move-end="onUserMove"
      >
        <template #node-entity="{ data }">
          <Handle type="target" :position="Position.Left" />
          <RouterLink
            :to="data.link"
            class="node"
            :class="`k-${data.kind}`"
            :style="{ height: `${data.height}px` }"
            data-testid="graph-node"
            :title="`前往 ${data.label}`"
            :aria-label="`${KIND_LABELS[data.kind] ?? data.kind} ${data.label}${data.sublabel ? `，${data.sublabel}` : ''}：前往詳細頁`"
          >
            <span class="kind"><DeviceIcon v-if="data.icon" :icon="data.icon" :size="14" />{{ KIND_LABELS[data.kind] }}</span>
            <span class="label">{{ data.label }}</span>
            <!-- 副標依排版結果逐行顯示，不交給瀏覽器自動換行，畫面高度才會與排版相同 -->
            <span v-for="(line, i) in data.sublabelLines" :key="i" class="sub">{{ line }}</span>
          </RouterLink>
          <Handle type="source" :position="Position.Right" />
        </template>
        <!-- 自訂連線收到的 marker 未設定時仍是空參照 url('#')，依 data.arrows 決定是否帶出 -->
        <template #edge-parallel="edge">
          <BaseEdge
            :id="edge.id"
            :path="parallelPath(edge).path"
            :label-x="parallelPath(edge).labelX"
            :label-y="parallelPath(edge).labelY"
            :label="edge.label"
            :marker-end="edge.data.arrows === 'none' ? undefined : edge.markerEnd"
            :marker-start="edge.data.arrows === 'both' ? edge.markerStart : undefined"
            :style="edge.style"
            :interaction-width="edge.interactionWidth"
          />
        </template>
        <Controls :show-interactive="false" :show-fit-view="false" @zoom-in="onUserMove" @zoom-out="onUserMove" />
      </VueFlow>
    </div>
  </div>
</template>

<style scoped>
/* 工具列：適應全部、重設縮放、聚焦節點與取消，窄螢幕換行 */
.toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.focus-select {
  flex: 1 1 200px;
  max-width: 320px;
}

.focus-summary {
  margin: 0 0 8px;
  font-size: var(--text-sm);
}

/* 聚焦：被聚焦與直接相連的節點加主色外框，其餘淡化；相關連線加粗 */
.graph :deep(.vue-flow__node.is-focus .node) {
  border-color: var(--primary);
  box-shadow: 0 0 0 2px var(--primary);
}

.graph :deep(.vue-flow__node.is-related .node) {
  border-color: var(--primary);
}

.graph :deep(.vue-flow__node.is-dim),
.graph :deep(.vue-flow__edge.edge-dim) {
  opacity: 0.3;
}

.graph :deep(.vue-flow__edge.edge-related .vue-flow__edge-path) {
  stroke: var(--primary);
  stroke-width: 2;
}

.graph {
  height: min(70vh, 640px);
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: var(--radius-panel);
}

/* Vue Flow 內建樣式是淺色寫死的，以 token 覆寫連線、標籤、連接點與縮放按鈕，讓深色模式也清楚 */
.graph :deep(.vue-flow__edge-path) {
  stroke: var(--ink-soft);
}

.graph :deep(.vue-flow__edge-textbg) {
  fill: var(--panel);
}

.graph :deep(.vue-flow__edge-text) {
  fill: var(--ink);
}

.graph :deep(.vue-flow__handle) {
  background: var(--ink-soft);
  border-color: var(--panel);
}

.graph :deep(.vue-flow__controls) {
  box-shadow: none;
  border: 1px solid var(--line);
}

.graph :deep(.vue-flow__controls-button) {
  background: var(--panel);
  border-bottom-color: var(--line);
  color: var(--ink);
  fill: var(--ink);
}

.graph :deep(.vue-flow__controls-button:hover) {
  background: var(--surface-muted);
}

.node {
  /* 尺寸與 graphLayout.ts 的節點盒模型一致：高度由排版給定，各列行高固定為整數 px */
  width: 190px;
  padding: 6px 10px;
  display: flex;
  flex-direction: column;
  justify-content: center;
  color: var(--ink);
  background: var(--panel);
  border: 1px solid var(--line);
  border-left: 4px solid var(--ink-soft);
  border-radius: 6px;
  cursor: pointer;
  font-size: var(--text-aux);
  line-height: 1.3;
  text-decoration: none;
  /* 節點外框不可選取時 Vue Flow 會關掉外框的指標事件，連結本身要重新接收點擊 */
  pointer-events: all;
}

.node:hover {
  border-color: var(--primary);
}

.kind {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  line-height: 16px;
  color: var(--ink-soft);
}

.label {
  line-height: 17px;
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sub {
  font-size: 12px;
  line-height: 16px;
  /* 空白列沒有文字行盒，仍須與匯出圖片保留相同的行距。 */
  min-height: 1lh;
  white-space: pre;
  color: var(--ink-soft);
}

/* 節點種類以左側色條區分，種類名稱也以文字標示。
   設備用主色：深色導覽底色與面板幾乎相同，借用會讓色條看不見 */
.k-device {
  border-left-color: var(--primary);
}

.k-service {
  border-left-color: var(--success);
}

.k-nginx_site {
  border-left-color: var(--amber);
}

.k-tunnel {
  border-left-color: var(--orange);
}

.k-hostname,
.k-url {
  border-left-color: var(--tape-edge);
  background: var(--tape-wash);
}

.k-location {
  border-left-color: var(--amber);
  border-left-style: dashed;
}

.k-proxy {
  border-left-color: var(--orange);
  border-left-style: dashed;
}

/* 未關聯服務的已知位址：追蹤到此為止 */
.k-address {
  border-left-color: var(--ink-soft);
  border-style: dashed;
}

/* Connector 部署：Tunnel 跑在哪台主機，不是轉送路徑的一段，以虛線區分 */
.graph :deep(.vue-flow__edge.edge-deploy .vue-flow__edge-path) {
  stroke-dasharray: 5 4;
}

/* 服務層關係的線型與顏色，與 GraphsPage 的圖例相同（文字標籤也會寫出類型）。
   實線＝轉送類（代理轉發、入站發布），虛線＝服務層依賴，點線＝共用網路 */
.graph :deep(.vue-flow__edge.edge-proxy .vue-flow__edge-path) {
  stroke: var(--amber);
  stroke-width: 2;
}

.graph :deep(.vue-flow__edge.edge-publish .vue-flow__edge-path) {
  stroke: var(--primary);
  stroke-width: 2;
}

.graph :deep(.vue-flow__edge.edge-scrape .vue-flow__edge-path) {
  stroke: var(--success);
  stroke-dasharray: 6 4;
}

.graph :deep(.vue-flow__edge.edge-dependency .vue-flow__edge-path) {
  stroke: var(--ink-soft);
  stroke-dasharray: 6 4;
}

.graph :deep(.vue-flow__edge.edge-shared_network .vue-flow__edge-path) {
  stroke: var(--ink-soft);
  stroke-dasharray: 1 4;
  stroke-linecap: round;
  stroke-width: 2;
}

.graph :deep(.vue-flow__edge.edge-gateway .vue-flow__edge-path) {
  stroke: var(--orange);
  stroke-dasharray: 10 4 2 4;
}
</style>
