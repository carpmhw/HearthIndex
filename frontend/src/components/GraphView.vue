<script setup lang="ts">
import { Controls } from '@vue-flow/controls'
import '@vue-flow/controls/dist/style.css'
import { Handle, Position, VueFlow, type NodeMouseEvent, type VueFlowStore } from '@vue-flow/core'
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'
import { NButton, NSelect } from 'naive-ui'
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import DeviceIcon from './DeviceIcon.vue'
import { useIsMobile } from '../composables/useIsMobile'
import { NODE_HEIGHT, layoutGraph, type GraphEdgeIn, type GraphNodeIn } from '../utils/graphLayout'

// 共用關聯圖：自動排版、可縮放平移，點節點前往對應詳細頁。
// focus 為聚焦的節點 id（由父層持有，換圖時由父層清除）；聚焦只改變強調樣式，不改資料範圍、不攔截點擊跳轉。
const props = defineProps<{ nodes: GraphNodeIn[]; edges: GraphEdgeIn[]; focus: string | null }>()
const emit = defineEmits<{ 'update:focus': [value: string | null] }>()
const router = useRouter()
const isMobile = useIsMobile()
const layout = computed(() => layoutGraph(props.nodes, props.edges))
const container = ref<HTMLElement | null>(null)
let flow: VueFlowStore | null = null

const KIND_LABELS: Record<string, string> = {
  device: '設備',
  service: '服務',
  nginx_site: 'Nginx',
  tunnel: 'Tunnel',
  hostname: '公開網址',
  url: '公開網址',
}

function onNodeClick(event: NodeMouseEvent) {
  router.push(event.node.data.link)
}

// 可讀視野：以第一個根節點（沒有上游；沒有根就取第一個節點）靠左置中、100% 縮放，名稱維持原字級。
// 手機初次顯示與「重設縮放」用這個；桌面空間夠，初次與重設都適應整張圖。
function readableView() {
  if (!flow || !container.value) return
  if (!isMobile.value) {
    flow.fitView()
    return
  }
  const targets = new Set(props.edges.map((e) => e.target))
  const root = layout.value.nodes.find((n) => !targets.has(n.id)) ?? layout.value.nodes[0]
  if (!root) return
  flow.setViewport({ x: 16 - root.position.x, y: container.value.clientHeight / 2 - root.position.y - NODE_HEIGHT / 2, zoom: 1 })
}

function onPaneReady(instance: VueFlowStore) {
  flow = instance
  readableView()
}

function fitAll() {
  flow?.fitView()
}

// 聚焦節點的直接上游與下游（只看相鄰一層）
const related = computed(() => {
  const id = props.focus
  if (!id) return null
  const upstream = props.edges.filter((e) => e.target === id).map((e) => e.source)
  const downstream = props.edges.filter((e) => e.source === id).map((e) => e.target)
  return { upstream, downstream, all: new Set([...upstream, ...downstream]) }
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
const flowEdges = computed(() =>
  layout.value.edges.map((e) => {
    const cls = !related.value ? '' : e.source === props.focus || e.target === props.focus ? 'edge-related' : 'edge-dim'
    return { ...e, class: cls }
  }),
)

const labelOf = (id: string) => props.nodes.find((n) => n.id === id)?.label ?? id
const focusOptions = computed(() => props.nodes.map((n) => ({ label: `${n.label}（${KIND_LABELS[n.kind] ?? n.kind}）`, value: n.id })))
</script>

<template>
  <div class="graph-wrap">
    <div class="toolbar">
      <NButton size="small" @click="fitAll">適應全部</NButton>
      <NButton size="small" @click="readableView">重設縮放</NButton>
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
      聚焦 {{ labelOf(focus!) }}：上游 {{ related.upstream.map(labelOf).join('、') || '無' }}；下游 {{ related.downstream.map(labelOf).join('、') || '無' }}
    </p>
    <div ref="container" class="graph" data-testid="graph">
      <VueFlow
        :key="layout.nodes.map((n) => n.id).join()"
        :nodes="flowNodes"
        :edges="flowEdges"
        :nodes-draggable="false"
        :nodes-connectable="false"
        :min-zoom="0.2"
        @pane-ready="onPaneReady"
        @node-click="onNodeClick"
      >
        <template #node-entity="{ data }">
          <Handle type="target" :position="Position.Left" />
          <div class="node" :class="`k-${data.kind}`" :data-testid="`graph-node`" :title="`前往 ${data.label}`">
            <span class="kind"><DeviceIcon v-if="data.icon" :icon="data.icon" :size="14" />{{ KIND_LABELS[data.kind] }}</span>
            <span class="label">{{ data.label }}</span>
            <span v-if="data.sublabel" class="sub">{{ data.sublabel }}</span>
          </div>
          <Handle type="source" :position="Position.Right" />
        </template>
        <Controls :show-interactive="false" :show-fit-view="false" />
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
  width: 190px;
  min-height: 56px;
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
}

.node:hover {
  border-color: var(--primary);
}

.kind {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  color: var(--ink-soft);
}

.label {
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sub {
  font-size: 12px;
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
</style>
