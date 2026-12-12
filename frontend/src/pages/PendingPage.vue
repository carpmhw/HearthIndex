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
      這裡列出資料可信度為「推估」或「不詳」的設備，以及缺少序號或購買日的實體設備。
      在編輯設備時標記「無法確認」或「無序號」，就能停止該項提醒，其他項目仍會列出。
    </p>
    <NSkeleton v-if="!pending" text :repeat="5" />
    <div v-else-if="pending.length === 0" class="panel muted">目前沒有待補資料。</div>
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
