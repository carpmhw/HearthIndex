<script setup lang="ts">
import { CopyOutline, OpenOutline } from '@vicons/ionicons5'
import { NButton, NIcon, NInput, NSkeleton, NTag, useDialog, useMessage } from 'naive-ui'
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import AccessRouteDialog from '../components/AccessRouteDialog.vue'
import AddressReviewPanel from '../components/AddressReviewPanel.vue'
import { copyText } from '../utils/clipboard'
import { REVIEW_REASON_LABELS, ROUTE_METHOD_LABELS, ROUTE_SCOPE_LABELS } from '../utils/format'

type Review = Schemas['ReviewOut']

const route = useRoute()
const router = useRouter()
const message = useMessage()
const confirm = useDialog()
const endpoints = ref<Schemas['EndpointOut'][] | null>(null)
const reviews = ref<Review[]>([])
const q = ref('')
const dialog = ref({ show: false, review: null as Review | null })
const loadError = ref<string | null>(null)

// 依關鍵字查詢網址（網址、備註、服務／站台／通道名稱）；最新一次查詢才更新畫面
let latest = 0
async function load() {
  const request = ++latest
  loadError.value = null
  try {
    const [found, pending] = await Promise.all([
      unwrap(api.GET('/api/access-endpoints', { params: { query: { q: q.value } } })),
      unwrap(api.GET('/api/access-reviews')),
    ])
    if (request !== latest) return
    endpoints.value = found
    reviews.value = pending
  } catch (e) {
    if (request !== latest) return
    loadError.value = e instanceof ApiError ? e.message : '無法連線到伺服器'
  }
}

let timer: number | undefined
watch(q, () => {
  window.clearTimeout(timer)
  timer = window.setTimeout(load, 250)
})

// 首頁的「IP 位址核對」以 #address-review 進來：核對區與上方的待確認清單都讀取完才定位，否則會被較晚出現的內容推離畫面。
// 焦點一併移到標題，鍵盤使用者可直接從核對區往下操作；等待期間使用者已開始操作其他欄位時不打斷
const reviewRequested = computed(() => route.hash === '#address-review')
let reviewLoaded = () => {}
const reviewReady = new Promise<void>((resolve) => (reviewLoaded = resolve))
onMounted(async () => {
  await Promise.all([load(), reviewReady])
  if (!reviewRequested.value || document.activeElement !== document.body) return
  const title = document.getElementById('address-review-title')!
  title.focus({ preventScroll: true })
  title.scrollIntoView({ block: 'start' })
})

// 複製完整網址；非安全來源下改用後備做法，仍失敗才請使用者手動複製
async function copy(url: string) {
  if (await copyText(url)) message.success('已複製網址')
  else message.warning('無法自動複製，請手動選取網址')
}

// 待確認紀錄的名稱：原始的主機名稱、直接網址或服務名稱
function reviewLabel(review: Review): string {
  const o = review.original as Record<string, unknown>
  return String(o.hostname ?? o.direct_public_url ?? o.name ?? '舊入口')
}

// 捨棄待確認紀錄（例如舊的對外宣告已不適用）；只刪除這筆紀錄
function dismiss(review: Review) {
  confirm.warning({
    title: '捨棄待確認紀錄',
    content: `確定捨棄「${reviewLabel(review)}」？不會建立任何存取網址。`,
    positiveText: '捨棄',
    negativeText: '取消',
    onPositiveClick: async () => {
      await unwrap(api.DELETE('/api/access-reviews/{review_id}', { params: { path: { review_id: review.id } } }))
      await load()
    },
  })
}
</script>

<template>
  <div class="stack">
    <div class="page-head">
      <h1 class="page-title">存取網址</h1>
      <NButton type="primary" @click="dialog = { show: true, review: null }">新增存取網址</NButton>
    </div>
    <p class="muted">內網與外網的 HTTP／HTTPS 入口。同一個網址可依網路記錄多條路徑，服務的對外範圍與連線方式由這些路徑推導。</p>

    <section v-if="reviews.length" class="panel" aria-labelledby="reviews-title" data-testid="review-list">
      <h2 id="reviews-title" class="section-title">待確認（{{ reviews.length }}）</h2>
      <p class="muted small">升級時無法唯一判斷的舊入口，不計入服務的存取摘要。核對後建立路徑，或捨棄不再適用的紀錄。</p>
      <ul class="plain">
        <li v-for="r in reviews" :key="r.id" class="review">
          <div class="review-main">
            <strong class="break">{{ reviewLabel(r) }}</strong>
            <NTag size="small" type="warning" :bordered="false">{{ REVIEW_REASON_LABELS[r.reason] }}</NTag>
            <span class="muted small">
              <template v-if="r.service">服務 <RouterLink :to="`/services/${r.service.id}`">{{ r.service.name }}</RouterLink> </template>
              <template v-if="r.tunnel">Tunnel <RouterLink :to="`/tunnels/${r.tunnel.id}`">{{ r.tunnel.name }}</RouterLink> </template>
              <template v-if="r.nginx_site">站台 <RouterLink :to="`/nginx-sites/${r.nginx_site.id}`">{{ r.nginx_site.name }}</RouterLink></template>
            </span>
          </div>
          <div class="review-actions">
            <NButton size="small" @click="dialog = { show: true, review: r }">核對</NButton>
            <NButton size="small" quaternary type="error" @click="dismiss(r)">捨棄</NButton>
          </div>
        </li>
      </ul>
    </section>

    <AddressReviewPanel :requested="reviewRequested" @changed="load" @loaded="reviewLoaded()" />

    <div class="panel filters">
      <NInput v-model:value="q" placeholder="搜尋網址、服務、站台或 Tunnel" clearable :input-props="{ 'aria-label': '搜尋存取網址' }" />
    </div>

    <div v-if="loadError" class="panel state" role="alert">
      <span>無法載入存取網址：{{ loadError }}</span>
      <NButton @click="load">重試</NButton>
    </div>
    <NSkeleton v-else-if="!endpoints" text :repeat="4" />
    <div v-else-if="endpoints.length === 0" class="panel muted" data-testid="endpoints-empty">{{ q.trim() ? '查無符合的存取網址。' : '還沒有存取網址。按「新增存取網址」登記第一個入口。' }}</div>
    <ul v-else class="list" data-testid="endpoint-list">
      <li v-for="e in endpoints" :key="e.id" class="panel item">
        <div class="head">
          <RouterLink :to="`/access/${e.id}`" class="url">{{ e.url }}</RouterLink>
          <span class="tools">
            <NButton size="tiny" quaternary :aria-label="`複製 ${e.url}`" @click="copy(e.url)"><template #icon><NIcon :component="CopyOutline" /></template></NButton>
            <NButton size="tiny" quaternary tag="a" :href="e.url" target="_blank" rel="noopener" :aria-label="`另開 ${e.url}`"><template #icon><NIcon :component="OpenOutline" /></template></NButton>
          </span>
        </div>
        <p v-if="e.routes.length === 0" class="muted small">尚無路徑</p>
        <ul v-else class="plain routes">
          <li v-for="r in e.routes" :key="r.id" class="small">
            <NTag size="small" :bordered="false">{{ ROUTE_SCOPE_LABELS[r.scope] }}</NTag>
            <span>{{ ROUTE_METHOD_LABELS[r.method] }}</span>
            <span class="muted">→ {{ r.targets.map((t) => t.service?.name ?? '未關聯').join('、') }}</span>
          </li>
        </ul>
      </li>
    </ul>

    <AccessRouteDialog v-model:show="dialog.show" :review="dialog.review" @saved="(id) => (dialog.review ? load() : router.push(`/access/${id}`))" />
  </div>
</template>

<style scoped>
.filters {
  display: flex;
}

.filters > * {
  flex: 1;
}

.state {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
  gap: 12px;
}

.item {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.head {
  display: flex;
  align-items: flex-start;
  gap: 6px;
}

.url {
  font-weight: 600;
  word-break: break-all;
  flex: 1;
}

.tools {
  display: flex;
  flex-shrink: 0;
}

.plain {
  list-style: none;
  margin: 0;
  padding: 0;
}

.routes li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 8px;
  padding: 2px 0;
}

.review {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 0;
  border-top: 1px solid var(--line);
}

.review-main {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 8px;
  min-width: 0;
}

.review-actions {
  display: flex;
  gap: 6px;
}

.break {
  word-break: break-all;
}

.small {
  font-size: var(--text-sm);
}
</style>
