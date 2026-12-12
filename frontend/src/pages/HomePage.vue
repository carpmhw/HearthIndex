<script setup lang="ts">
import { NButton, NInput, NSkeleton, NTag, useMessage } from 'naive-ui'
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, unwrap, type Schemas } from '../api/client'
import AddressTape from '../components/AddressTape.vue'
import { MISSING_LABELS, describeDays } from '../utils/format'

type Upcoming = Schemas['UpcomingItem']

const router = useRouter()
const message = useMessage()
const pending = ref<Schemas['PendingDevice'][] | null>(null)
const discovered = ref<Schemas['DiscoveredOut'][] | null>(null)
const anomalies = ref<Schemas['IpAnomaly'][] | null>(null)
const upcoming = ref<Upcoming[] | null>(null)
const keyword = ref('')

// 各區塊獨立載入，任一個慢不影響其他區塊顯示。
onMounted(() => {
  unwrap(api.GET('/api/devices/pending')).then((v) => (pending.value = v))
  unwrap(api.GET('/api/discovered-hosts')).then((v) => (discovered.value = v))
  unwrap(api.GET('/api/ip-anomalies')).then((v) => (anomalies.value = v))
  unwrap(api.GET('/api/reminders/upcoming')).then((v) => (upcoming.value = v))
})

// 首頁快速查詢：帶著關鍵字跳到設備清單，現場找設備時最常用。
function search() {
  router.push({ path: '/devices', query: keyword.value.trim() ? { q: keyword.value.trim() } : {} })
}

// 直接在首頁標記已處理；之後此到期日不再提醒。
async function acknowledge(item: Upcoming) {
  await unwrap(api.POST('/api/reminders/ack', { body: { source_type: item.source_type, source_id: item.source_id, due_date: item.due_date } }))
  upcoming.value = (upcoming.value ?? []).filter((u) => u !== item)
  message.success(`已標記「${item.title}」為已處理`)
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
        <NInput v-model:value="keyword" placeholder="名稱、型號、序號、MAC 或 IP" clearable :input-props="{ id: 'home-search' }" />
        <NButton attr-type="submit">搜尋</NButton>
      </div>
    </form>

    <section class="panel block" aria-labelledby="upcoming-title">
      <RouterLink to="/renewals" class="block-head">
        <h2 id="upcoming-title" class="section-title">未來 60 天到期</h2>
        <span v-if="upcoming" class="count" :class="{ zero: upcoming.length === 0 }" data-testid="upcoming-count">{{ upcoming.length }}</span>
      </RouterLink>
      <NSkeleton v-if="!upcoming" text :repeat="2" />
      <p v-else-if="upcoming.length === 0" class="muted">近期沒有需要處理的到期事項。</p>
      <ul v-else class="rows" data-testid="upcoming-list">
        <li v-for="item in upcoming" :key="`${item.source_type}-${item.source_id}-${item.due_date}`">
          <div class="row-main">
            <RouterLink :to="item.link">{{ item.title }}</RouterLink>
            <NTag size="small" :bordered="false">{{ item.kind_label }}</NTag>
            <NTag v-if="item.auto_renew" size="small" type="info" :bordered="false">自動續約</NTag>
          </div>
          <div class="row-side">
            <span class="muted">{{ item.due_date }}</span>
            <span class="days" :class="{ overdue: item.days_left < 0 }">{{ describeDays(item.days_left) }}</span>
            <NButton size="tiny" @click="acknowledge(item)">已處理</NButton>
          </div>
        </li>
      </ul>
    </section>

    <div class="pair">
      <section class="panel block" aria-labelledby="discovered-title">
        <RouterLink to="/discovered" class="block-head">
          <h2 id="discovered-title" class="section-title">待確認設備</h2>
          <span v-if="discovered" class="count" :class="{ zero: discovered.length === 0 }" data-testid="discovered-count">{{ discovered.length }}</span>
        </RouterLink>
        <NSkeleton v-if="!discovered" text :repeat="2" />
        <p v-else-if="discovered.length === 0" class="muted">沒有未登記的設備。</p>
        <ul v-else class="rows">
          <li v-for="h in discovered.slice(0, 4)" :key="h.id">
            <AddressTape :value="h.mac" :private="h.is_private_mac" />
            <span class="muted">{{ h.vendor ?? '廠牌不明' }}</span>
          </li>
        </ul>
      </section>

      <section class="panel block" aria-labelledby="anomaly-title">
        <div class="block-head">
          <h2 id="anomaly-title" class="section-title">IP 異常</h2>
          <span v-if="anomalies" class="count" :class="{ zero: anomalies.length === 0 }" data-testid="anomaly-count">{{ anomalies.length }}</span>
        </div>
        <NSkeleton v-if="!anomalies" text :repeat="2" />
        <p v-else-if="anomalies.length === 0" class="muted">所有已觀測的設備都使用保留 IP。</p>
        <ul v-else class="rows" data-testid="anomaly-list">
          <li v-for="a in anomalies" :key="a.assignment_id">
            <RouterLink :to="`/devices/${a.device_id}`">{{ a.device_name }}</RouterLink>
            <span class="muted">保留 {{ a.ip }}，實際 {{ a.observed_ip }}</span>
          </li>
        </ul>
      </section>
    </div>

    <section class="panel block" aria-labelledby="pending-title">
      <RouterLink to="/devices/pending" class="block-head">
        <h2 id="pending-title" class="section-title">待補資料</h2>
        <span v-if="pending" class="count" :class="{ zero: pending.length === 0 }" data-testid="pending-count">{{ pending.length }}</span>
      </RouterLink>
      <NSkeleton v-if="!pending" text :repeat="3" />
      <p v-else-if="pending.length === 0" class="muted">所有設備的資料都已補齊。</p>
      <ul v-else class="rows">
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

.pair {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
  gap: 16px;
}

/* 四區共用同一種區頭：標題靠左、數量靠右，與下方內容間距一致 */
.block-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
  color: inherit;
}

.block-head .section-title {
  margin: 0;
}

.block-head:hover {
  text-decoration: none;
}

/* 數量以琥珀深色當文字（--amber 當文字對比不足 4.5:1），為零時退為輔助色 */
.count {
  font-size: var(--text-page);
  font-weight: 700;
  line-height: 1;
  color: var(--amber-ink);
}

.count.zero {
  color: var(--ink-soft);
}

.block > .muted {
  margin: 0;
  font-size: var(--text-sm);
}

.rows {
  list-style: none;
  margin: 0 0 8px;
  padding: 0;
}

.rows li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 4px 12px;
  padding: 8px 0;
  border-top: 1px solid var(--line);
}

.rows .muted {
  font-size: var(--text-sm);
}

.row-main,
.row-side {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.days {
  font-weight: 600;
  color: var(--amber-ink);
}

.days.overdue {
  color: var(--danger);
}
</style>
