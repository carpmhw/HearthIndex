<script setup lang="ts">
import { Controls } from '@vue-flow/controls'
import '@vue-flow/controls/dist/style.css'
import { Handle, Position, VueFlow, type NodeMouseEvent } from '@vue-flow/core'
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'
import { computed } from 'vue'
import { useRouter } from 'vue-router'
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
          <span class="kind">{{ KIND_LABELS[data.kind] }}</span>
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
  border-radius: 8px;
}

.node {
  width: 190px;
  min-height: 56px;
  padding: 6px 10px;
  display: flex;
  flex-direction: column;
  justify-content: center;
  background: var(--panel);
  border: 1px solid var(--line);
  border-left: 4px solid #9aa6b8;
  border-radius: 6px;
  cursor: pointer;
  font-size: 0.85rem;
  line-height: 1.3;
}

.node:hover {
  border-color: var(--primary);
}

.kind {
  font-size: 0.7rem;
  color: var(--ink-soft);
}

.label {
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sub {
  font-size: 0.75rem;
  color: var(--ink-soft);
}

/* 節點種類以左側色條區分，種類名稱也以文字標示 */
.k-device {
  border-left-color: var(--brand);
}

.k-service {
  border-left-color: #2e9e63;
}

.k-nginx_site {
  border-left-color: #b7791f;
}

.k-tunnel {
  border-left-color: #e2832d;
}

.k-hostname,
.k-url {
  border-left-color: var(--tape-edge);
  background: #fffbe6;
}
</style>
