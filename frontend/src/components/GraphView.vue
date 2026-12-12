<script setup lang="ts">
import { Controls } from '@vue-flow/controls'
import '@vue-flow/controls/dist/style.css'
import { Handle, Position, VueFlow, type NodeMouseEvent } from '@vue-flow/core'
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import DeviceIcon from './DeviceIcon.vue'
import { layoutGraph, type GraphEdgeIn, type GraphNodeIn } from '../utils/graphLayout'

// 共用關聯圖：自動排版、可縮放平移，點節點前往對應詳細頁。
const props = defineProps<{ nodes: GraphNodeIn[]; edges: GraphEdgeIn[] }>()
const router = useRouter()
const layout = computed(() => layoutGraph(props.nodes, props.edges))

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
</script>

<template>
  <div class="graph" data-testid="graph">
    <VueFlow
      :key="layout.nodes.map((n) => n.id).join()"
      :nodes="layout.nodes"
      :edges="layout.edges"
      :nodes-draggable="false"
      :nodes-connectable="false"
      :min-zoom="0.2"
      fit-view-on-init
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
      <Controls :show-interactive="false" />
    </VueFlow>
  </div>
</template>

<style scoped>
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
