<script setup lang="ts">
import { NButton, NRadio, NRadioGroup, NSwitch, NTag, useMessage } from 'naive-ui'
import { onMounted, ref } from 'vue'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import { ROUTE_SCOPE_LABELS } from '../utils/format'

type Issue = Schemas['IssueOut']

// 設備配置 IP 改變後，列出有明確主機關聯、但位址仍是舊 IP 的紀錄（直接連線網址、Location upstream、Tunnel 內部位址）。
// 使用者可選候選 IP 預覽並更新「本機紀錄」，或保留原值（例如外網 NAT 的預期差異）；不會改動外部的 DNS、Nginx 或 Cloudflare。
// 有任何更新時通知上層重新整理網址清單（直接連線改址會把路徑移到新網址）。
// 平常沒有差異就不佔版面；由首頁入口進來（requested）時一律顯示，讓使用者看到「沒有」或讀取失敗，而不是空白。
// loaded 在每次讀取結束（含失敗）後送出，供上層等內容就緒再捲動。
defineProps<{ requested?: boolean }>()
const emit = defineEmits<{ changed: []; loaded: [] }>()
const message = useMessage()
const issues = ref<Issue[]>([])
const loaded = ref(false)
const loadError = ref<string | null>(null)
const showHeld = ref(false)
const chosen = ref<Record<string, string>>({})

const FIELD_LABELS: Record<string, string> = { url: '直接連線網址', internal_address: 'Tunnel 內部位址', upstream: 'Location upstream' }

// 差異的唯一鍵（紀錄種類＋id＋欄位）
function keyOf(issue: Issue): string {
  return `${issue.kind}:${issue.record_id}:${issue.field}`
}

// 重新比對；每筆預設選第一個候選 IP。失敗時保留已列出的差異並顯示錯誤，不讓使用者誤以為沒有差異
async function load() {
  loadError.value = null
  try {
    issues.value = await unwrap(api.GET('/api/address-reviews', { params: { query: { include_held: showHeld.value } } }))
    loaded.value = true
  } catch (e) {
    loadError.value = e instanceof ApiError ? e.message : '無法連線到伺服器'
  }
  emit('loaded')
  chosen.value = Object.fromEntries(issues.value.map((i) => [keyOf(i), chosen.value[keyOf(i)] ?? i.candidates[0]?.ip ?? '']))
}

onMounted(load)

// 選定候選 IP 後的完整位址預覽
function preview(issue: Issue): string {
  return issue.candidates.find((c) => c.ip === chosen.value[keyOf(issue)])?.value ?? ''
}

// 以選定的候選 IP 更新本機紀錄；過期（已無差異）或衝突時顯示原因並重新比對
async function applyIssue(issue: Issue) {
  try {
    await unwrap(api.POST('/api/address-reviews/apply', { body: { kind: issue.kind, record_id: issue.record_id, field: issue.field, ip: chosen.value[keyOf(issue)] } }))
    message.success(`已更新為 ${preview(issue)}`)
    emit('changed')
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    message.error(e.message, { duration: 6000 })
  }
  await load()
}

// 保留原值：同一差異不再提示，主機配置再變時才重新比對
async function holdIssue(issue: Issue) {
  try {
    await unwrap(api.POST('/api/address-reviews/hold', { body: { kind: issue.kind, record_id: issue.record_id, field: issue.field } }))
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    message.error(e.message, { duration: 6000 })
  }
  await load()
}

defineExpose({ load })
</script>

<template>
  <section v-if="issues.length || showHeld || loadError || requested" class="panel" aria-labelledby="address-review-title" data-testid="address-review">
    <div class="section-head">
      <h2 id="address-review-title" class="section-title" tabindex="-1">IP 位址核對<template v-if="loaded">（{{ issues.filter((i) => !i.held).length }}）</template></h2>
      <label class="toggle"><NSwitch v-model:value="showHeld" size="small" @update:value="load" />顯示已保留</label>
    </div>
    <div v-if="loadError" class="section-head" role="alert">
      <span class="error">無法載入位址核對：{{ loadError }}</span>
      <NButton size="small" @click="load">重試</NButton>
    </div>
    <p v-if="issues.length" class="muted small">主機的配置 IP 已改變，這些紀錄仍是原本的 IP。更新只改 HearthIndex 的紀錄，DNS、Nginx 與 Cloudflare 的實際設定仍需自行修改。</p>
    <p v-else-if="loaded && !loadError" class="muted small">{{ showHeld ? '沒有待核對或已保留的差異。' : '目前沒有待核對的位址。' }}</p>
    <ul class="plain">
      <li v-for="i in issues" :key="keyOf(i)" class="issue" :data-testid="`address-issue-${i.field}`">
        <div class="issue-head">
          <strong>{{ FIELD_LABELS[i.field] }}</strong>
          <NTag v-if="i.scope" size="small" :bordered="false">{{ ROUTE_SCOPE_LABELS[i.scope] }}</NTag>
          <NTag v-if="i.held" size="small" type="warning" :bordered="false">已保留</NTag>
          <span class="muted small break">{{ i.context }}</span>
        </div>
        <p class="small break">
          目前 <code>{{ i.value }}</code>，主機 <RouterLink :to="`/devices/${i.device.id}`">{{ i.device.name }}</RouterLink> 已不再配置 {{ i.ip }}
        </p>
        <NRadioGroup v-model:value="chosen[keyOf(i)]" :aria-label="`${FIELD_LABELS[i.field]}的候選 IP`">
          <div class="choices">
            <NRadio v-for="c in i.candidates" :key="c.ip" :value="c.ip" :label="c.ip" />
          </div>
        </NRadioGroup>
        <p class="small break">更新後：<code data-testid="address-preview">{{ preview(i) }}</code></p>
        <div class="actions">
          <NButton v-if="!i.held" size="small" @click="holdIssue(i)">保留原值</NButton>
          <NButton size="small" type="primary" @click="applyIssue(i)">更新本機紀錄</NButton>
        </div>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.section-head {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: baseline;
  gap: 8px;
}

/* 由首頁定位過來時避開手機黏在上方的頂列 */
.section-title {
  scroll-margin-top: 72px;
}

.toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-sm);
}

.plain {
  list-style: none;
  margin: 0;
  padding: 0;
}

.issue {
  padding: 10px 0;
  border-top: 1px solid var(--line);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.issue p {
  margin: 0;
}

.issue-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 8px;
}

.choices {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
}

.actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

.small {
  font-size: var(--text-sm);
}

.break {
  word-break: break-all;
}
</style>
