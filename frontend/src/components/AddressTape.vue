<script setup lang="ts">
// 以「標籤機貼紙」呈現 IP 與 MAC：這是機櫃與網路線上真正會出現的標記，也是介面唯一的裝飾重點。
// 私人隨機 MAC 換成淡紅色貼紙，提醒 DHCP 保留可能失效。
defineProps<{ value: string; private?: boolean; title?: string }>()
</script>

<template>
  <span class="tape" :class="{ 'tape--private': private }" :title="title">{{ value }}</span>
</template>

<style scoped>
.tape {
  display: inline-block;
  padding: 1px 8px;
  font-family: var(--font-mono);
  font-size: var(--text-aux);
  letter-spacing: 0.02em;
  color: var(--tape-ink);
  background: var(--tape);
  border: 1px solid var(--tape-edge);
  border-radius: 2px;
  box-shadow: 0 1px 0 var(--tape-edge);
  white-space: nowrap;
}

.tape--private {
  background: var(--tape-private);
  border-color: var(--tape-private-edge);
  box-shadow: 0 1px 0 var(--tape-private-edge);
}
</style>
