<script setup lang="ts">
import { NButton, NInput, NSkeleton } from 'naive-ui'
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, unwrap, type Schemas } from '../api/client'
import { MISSING_LABELS } from '../utils/format'

const router = useRouter()
const pending = ref<Schemas['PendingDevice'][] | null>(null)
const keyword = ref('')

onMounted(async () => {
  pending.value = await unwrap(api.GET('/api/devices/pending'))
})

// 首頁快速查詢：帶著關鍵字跳到設備清單，現場找設備時最常用。
function search() {
  router.push({ path: '/devices', query: keyword.value.trim() ? { q: keyword.value.trim() } : {} })
}
</script>

<template>
  <div class="stack">
    <div class="page-head">
      <h1 class="page-title">首頁</h1>
      <NButton type="primary" @click="router.push('/devices/new')">新增設備</NButton>
    </div>

    <form class="search panel" role="search" @submit.prevent="search">
      <label for="home-search" class="section-title">找設備</label>
      <div class="search-row">
        <NInput id="home-search" v-model:value="keyword" placeholder="名稱、型號、序號、MAC 或 IP" clearable :input-props="{ id: 'home-search' }" />
        <NButton attr-type="submit">搜尋</NButton>
      </div>
    </form>

    <section class="panel block" aria-labelledby="pending-title">
      <RouterLink to="/devices/pending" class="block-head">
        <h2 id="pending-title" class="section-title">待補資料</h2>
        <span v-if="pending" class="count" :class="{ zero: pending.length === 0 }" data-testid="pending-count">{{ pending.length }}</span>
      </RouterLink>
      <NSkeleton v-if="!pending" text :repeat="3" />
      <p v-else-if="pending.length === 0" class="muted">所有設備的資料都已補齊。</p>
      <ul v-else class="pending-list">
        <li v-for="item in pending.slice(0, 5)" :key="item.id">
          <RouterLink :to="`/devices/${item.id}`">{{ item.name }}</RouterLink>
          <span class="muted">{{ item.missing.map((m) => MISSING_LABELS[m]).join('、') }}</span>
        </li>
      </ul>
      <RouterLink v-if="pending && pending.length > 5" to="/devices/pending">查看全部 {{ pending.length }} 台</RouterLink>
    </section>
  </div>
</template>

<style scoped>
.search-row {
  display: flex;
  gap: 8px;
}

.search .section-title {
  display: block;
}

.block-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  color: inherit;
}

.block-head:hover {
  text-decoration: none;
}

.count {
  font-size: 1.6rem;
  font-weight: 700;
  color: var(--amber);
}

.count.zero {
  color: var(--ink-soft);
}

.pending-list {
  list-style: none;
  margin: 0 0 8px;
  padding: 0;
}

.pending-list li {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 4px 12px;
  padding: 8px 0;
  border-top: 1px solid var(--line);
}
</style>
