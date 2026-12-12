<script setup lang="ts">
import { NSkeleton, NTag } from 'naive-ui'
import { onMounted, ref } from 'vue'
import { api, unwrap, type Schemas } from '../api/client'
import { MISSING_LABELS } from '../utils/format'

const pending = ref<Schemas['PendingDevice'][] | null>(null)

onMounted(async () => {
  pending.value = await unwrap(api.GET('/api/devices/pending'))
})
</script>

<template>
  <div class="stack">
    <div class="page-head">
      <h1 class="page-title">待補資料</h1>
    </div>
    <p class="muted">
      資料可信度為推估或不詳、或實體設備缺少序號與購買日的設備。可從機身標籤、MAC 前綴、電商訂單或電子發票找線索。
    </p>
    <NSkeleton v-if="!pending" text :repeat="5" />
    <div v-else-if="pending.length === 0" class="panel muted">所有設備的資料都已補齊。</div>
    <ul v-else class="panel list" data-testid="pending-list">
      <li v-for="item in pending" :key="item.id">
        <div>
          <RouterLink :to="`/devices/${item.id}`">{{ item.name }}</RouterLink>
          <span class="muted type">{{ item.type_name }}</span>
        </div>
        <div class="tags">
          <NTag v-for="m in item.missing" :key="m" size="small" type="warning" :bordered="false">{{ MISSING_LABELS[m] }}</NTag>
        </div>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.list {
  list-style: none;
  margin: 0;
}

.list li {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 6px 16px;
  padding: 10px 0;
  border-bottom: 1px solid var(--line);
}

.list li:last-child {
  border-bottom: 0;
}

.type {
  margin-left: 8px;
  font-size: var(--text-sm);
}

.tags {
  display: flex;
  gap: 6px;
}
</style>
