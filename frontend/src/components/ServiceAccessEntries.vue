<script setup lang="ts">
import type { Schemas } from '../api/client'
import { ROUTE_METHOD_LABELS, ROUTE_SCOPE_LABELS, portLabel } from '../utils/format'

// 服務清單（卡片與列表共用）的入口清單：每條存取路徑各佔一列，網址旁就近標示範圍與方式。
// 刻意不以網址文字去重：同一網址可能同時有內網直連與外網經 Nginx 兩條路徑，合併會遺失差異；
// 以 route_id＋有效網址＋Location 區分，一條路徑展開成多個子網址時也各自成列。
// 有指定目標服務埠時標在方式旁，多埠服務可分辨各入口打到哪個埠。
// 長網址允許在任意位置換行、保留完整連結，不以截斷隱藏不同入口間的差異。
defineProps<{ entries: Schemas['AccessEntry'][] }>()
</script>

<template>
  <ul v-if="entries.length" class="entries">
    <li v-for="e in entries" :key="`${e.route_id}|${e.url}|${e.location_path ?? ''}`" class="entry" data-testid="access-entry">
      <span class="badge" :class="e.scope">{{ ROUTE_SCOPE_LABELS[e.scope] }}</span>
      <span class="method">{{ ROUTE_METHOD_LABELS[e.method] }}<template v-if="e.service_port">・目標 {{ portLabel(e.service_port) }}</template></span>
      <a :href="e.url" target="_blank" rel="noopener" class="url">{{ e.url }}</a>
    </li>
  </ul>
  <span v-else class="muted empty" data-testid="access-empty">未設定存取網址</span>
</template>

<style scoped>
.entries {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: var(--text-sm);
}

.entry {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  column-gap: 6px;
  row-gap: 2px;
  min-width: 0;
}

.badge {
  flex: none;
  padding: 0 6px;
  border-radius: var(--radius-control);
  font-size: var(--text-aux);
  font-weight: 600;
}

.badge.internal {
  background: var(--scope-internal-bg);
  color: var(--scope-internal-ink);
}

.badge.external {
  background: var(--scope-external-bg);
  color: var(--scope-external-ink);
}

.method {
  flex: none;
  color: var(--ink-soft);
  font-size: var(--text-aux);
}

.url {
  flex: 1 1 100%;
  min-width: 0;
  overflow-wrap: anywhere;
}

.empty {
  font-size: var(--text-sm);
}
</style>
