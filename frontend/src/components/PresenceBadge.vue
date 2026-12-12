<script setup lang="ts">
import { PRESENCE_LABELS } from '../utils/format'

// 在線狀態標記：顏色之外同時顯示文字，避免只靠顏色辨識。
defineProps<{ state: string }>()
</script>

<template>
  <span class="presence" :class="`presence--${state}`">
    <span class="dot" aria-hidden="true" />{{ PRESENCE_LABELS[state] }}
  </span>
</template>

<style scoped>
.presence {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-aux);
  color: var(--ink-soft);
  white-space: nowrap;
}

.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--dot-muted);
}

.presence--online {
  color: var(--success-ink);
}

.presence--online .dot {
  background: var(--success);
}

.presence--offline {
  color: var(--danger);
}

.presence--offline .dot {
  background: var(--danger);
}
</style>
