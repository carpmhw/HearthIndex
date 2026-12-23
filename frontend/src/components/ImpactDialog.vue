<script setup lang="ts">
import { NButton, NModal, NSkeleton } from 'naive-ui'
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError, api, unwrap, type Schemas } from '../api/client'

type Impact = Schemas['ImpactOut']
type Item = Schemas['ImpactItem']

// 單一來源停機的影響估算，設備、服務、站台與 Connector 詳情共用。
// 判定都在後端，這裡只分組呈現；唯讀，不提供任何修改。
const props = defineProps<{ kind: 'device' | 'service' | 'nginx' | 'connector'; id: number; name: string }>()
const show = defineModel<boolean>('show', { required: true })

const KIND_LABELS: Record<Item['kind'], string> = {
  device: '設備',
  service: '服務',
  nginx: 'Nginx 站台',
  connector: 'Connector',
  tunnel: 'Tunnel',
  endpoint: '存取網址',
}

const result = ref<Impact | null>(null)
const error = ref('')
const loading = ref(false)
const summary = ref<HTMLElement | null>(null)
// 每次讀取遞增；關閉後改查另一個來源時，較晚回來的舊結果直接丟棄
let request = 0

// 讀取推演結果；重試時保留錯誤訊息到有結果為止，避免按鈕消失又出現
async function load() {
  const current = ++request
  loading.value = true
  let data: Impact | null = null
  let failure = ''
  try {
    data = await unwrap(api.GET('/api/impact/{kind}/{source_id}', { params: { path: { kind: props.kind, source_id: props.id } } }))
  } catch (e) {
    failure = e instanceof ApiError ? e.message : '無法連線到伺服器'
  }
  if (current !== request) return
  const retried = error.value !== '' && data !== null
  result.value = data
  error.value = failure
  loading.value = false
  // 重試成功後「重試」按鈕已移除，把焦點交給結果摘要
  if (retried) {
    await nextTick()
    summary.value?.focus()
  }
}

// 每次開啟都重讀，關聯剛改過也看得到最新結果；開著時換了來源也要重讀，避免標題與清單不是同一個對象
watch([show, () => props.kind, () => props.id], () => {
  if (!show.value) return
  result.value = null
  error.value = ''
  load()
})

// 由導覽結果決定關閉，而不是連結的點擊：上一頁也要關，在新分頁開啟則保留清單；
// afterEach 對前往目前頁面的重複導覽同樣會觸發
onBeforeUnmount(useRouter().afterEach(() => (show.value = false)))

// 每條受影響的路徑都有候選才歸到「可能有備援」；只有部分路徑有候選的留在原本的程度，候選另外標示
const groups = computed(() => {
  const items = result.value?.items ?? []
  return [
    { key: 'direct', title: '直接影響', note: '與來源只隔一層供電、安裝、部署、共用網路或存取路徑。', items: items.filter((i) => i.level === 'direct' && !i.covered) },
    { key: 'possible', title: '可能影響', note: '隔了多層，或屬於一般服務依賴。', items: items.filter((i) => i.level === 'possible' && !i.covered) },
    { key: 'covered', title: '可能有備援', note: '登記上還有未受波及的候選，不保證可用，維護前請實際確認。', items: items.filter((i) => i.covered) },
    { key: 'monitoring', title: '監控可能受影響', note: '採集或檢查的對象停機，監控資料可能中斷或發出告警；服務本身不一定受影響。', items: items.filter((i) => i.level === 'monitoring') },
  ].filter((g) => g.items.length > 0)
})
</script>

<template>
  <NModal v-model:show="show" preset="card" :title="`故障影響：${name}`" class="dialog-lg">
    <p class="muted small limit">假設「{{ name }}」停機，僅依本機登記的關係估算，不會探測實際狀態；沒有登記的依賴、備援與網路接線不在內，已淘汰／已轉出的設備與其中的對象也不列入。</p>
    <div v-if="error" class="failure">
      <p class="error" role="alert">{{ error }}</p>
      <NButton size="small" :loading="loading" @click="load">重試</NButton>
    </div>
    <NSkeleton v-else-if="!result" text :repeat="4" />
    <template v-else>
      <p ref="summary" class="summary" tabindex="-1" role="status">
        <template v-if="result.items.length === 0">沒有登記任何會受影響的對象。若實際上有其他設備或服務使用它，請先補上關聯。</template>
        <template v-else>共 {{ result.items.length }} 個對象：{{ groups.map((g) => `${g.title} ${g.items.length}`).join('、') }}。</template>
      </p>
      <section v-for="g in groups" :key="g.key" class="group" :aria-labelledby="`impact-${g.key}`">
        <h3 :id="`impact-${g.key}`" class="group-title">{{ g.title }}（{{ g.items.length }}）</h3>
        <p class="muted small note">{{ g.note }}</p>
        <ul class="items">
          <li v-for="i in g.items" :key="`${i.kind}-${i.id}`" data-testid="impact-item">
            <div class="head">
              <RouterLink :to="i.link" class="name">{{ i.label }}</RouterLink>
              <span class="muted small">{{ KIND_LABELS[i.kind] }}<template v-if="i.sublabel">・{{ i.sublabel }}</template></span>
            </div>
            <p class="chain" data-testid="impact-chain">{{ [result.source.label, ...i.chain.map((s) => `${s.label}（${s.reason}）`)].join(' → ') }}</p>
            <div v-if="i.alternatives.length" class="alternatives" data-testid="impact-alternatives">
              <span class="small">{{ i.covered ? '候選' : '只有部分路徑有候選' }}</span>
              <ul>
                <li v-for="a in i.alternatives" :key="`${a.kind}-${a.id}-${a.label}`">
                  <RouterLink :to="a.link">{{ a.label }}</RouterLink>
                  <span class="muted">：{{ a.reason }}</span>
                </li>
              </ul>
            </div>
          </li>
        </ul>
      </section>
    </template>
  </NModal>
</template>

<style scoped>
.limit,
.note {
  margin: 0;
}

.failure {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  margin-top: 16px;
}

.failure .error {
  margin: 0;
}

.summary {
  margin: 16px 0 0;
}

.group {
  margin-top: 16px;
}

.group-title {
  margin: 0;
  font-size: var(--text-body);
}

.items {
  list-style: none;
  margin: 8px 0 0;
  padding: 0;
}

.items > li {
  padding: 8px 0;
  border-top: 1px solid var(--line);
  overflow-wrap: anywhere;
}

.head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 0 8px;
}

.name {
  font-weight: 600;
}

.chain {
  margin: 4px 0 0;
  font-size: var(--text-sm);
}

.alternatives {
  margin-top: 8px;
  padding: 8px 12px;
  background: var(--surface-muted);
  border-radius: var(--radius-control);
  font-size: var(--text-sm);
}

.alternatives ul {
  margin: 4px 0 0;
  padding-left: 20px;
}
</style>
