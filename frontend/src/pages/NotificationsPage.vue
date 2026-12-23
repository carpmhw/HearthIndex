<script setup lang="ts">
import { NAlert, NButton, NSkeleton, NSwitch, NTag, NTimePicker, useMessage } from 'naive-ui'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import { NOTIFY_STATUS_LABELS, formatDateTime } from '../utils/format'

type LogEntry = Schemas['NotificationLogOut']
const PAGE_SIZE = 100

const route = useRoute()
const router = useRouter()
const message = useMessage()
const settings = ref<Schemas['NotificationSettingsOut'] | null>(null)
const settingsError = ref<string | null>(null)
const log = ref<LogEntry[] | null>(null)
const logError = ref<string | null>(null)
const hasMore = ref(false)
const loadingMore = ref(false)
const logSection = ref<HTMLElement | null>(null)
const quiet = reactive({ enabled: false, start: '23:00', end: '07:00' })
const testing = ref(false)

// 紀錄的篩選條件來自網址（首頁的失敗筆數會帶狀態與起迄時間），原樣送給後端；不合法的值由後端驗證並顯示錯誤
const filter = computed(() => {
  const { status, since, until } = route.query as Record<string, string | undefined>
  return { status: status as LogEntry['status'] | undefined, since, until }
})
const filterText = computed(() => {
  const { status, since, until } = filter.value
  return [since && `${formatDateTime(since)} 起`, until && `到 ${formatDateTime(until)} 為止`, status && `狀態為「${NOTIFY_STATUS_LABELS[status] ?? status}」`].filter(Boolean).join('、')
})

// 讀取一頁發送紀錄。more 為 false 時從頭讀取並取代畫面；條件改變後，較早送出的回應不再採用。
// 讀取期間可能有新紀錄插入而使分頁位移，因此接續時略過已列出的紀錄
let latest = 0
async function loadLog(more = false) {
  const request = ++latest
  const shown = more ? (log.value ?? []) : []
  logError.value = null
  loadingMore.value = more
  if (!more) log.value = null
  try {
    const page = await unwrap(api.GET('/api/notifications/log', { params: { query: { ...filter.value, limit: PAGE_SIZE, offset: shown.length } } }))
    if (request !== latest) return
    const ids = new Set(shown.map((r) => r.id))
    log.value = [...shown, ...page.filter((r) => !ids.has(r.id))]
    hasMore.value = page.length === PAGE_SIZE
  } catch (e) {
    if (request !== latest) return
    logError.value = e instanceof ApiError ? e.message : '無法連線到伺服器'
  }
  loadingMore.value = false
}

// 載入通知設定；失敗只影響設定區塊，發送紀錄照常顯示與定位。
async function loadSettings() {
  settingsError.value = null
  let s: Schemas['NotificationSettingsOut']
  try {
    s = await unwrap(api.GET('/api/notifications/settings'))
  } catch (e) {
    settingsError.value = e instanceof ApiError ? e.message : '無法連線到伺服器'
    return
  }
  settings.value = s
  quiet.enabled = Boolean(s.quiet_start)
  quiet.start = s.quiet_start ?? '23:00'
  quiet.end = s.quiet_end ?? '07:00'
}

// 從首頁帶條件進來時直接定位到紀錄；等上方的設定載入後才捲動，位置才不會被推移
onMounted(async () => {
  await Promise.all([loadSettings(), loadLog()])
  if (filterText.value) logSection.value?.scrollIntoView({ block: 'start' })
})
watch(filter, () => loadLog())

async function saveQuiet() {
  try {
    settings.value = await unwrap(
      api.PUT('/api/notifications/settings', {
        body: quiet.enabled ? { quiet_start: quiet.start, quiet_end: quiet.end } : { quiet_start: null, quiet_end: null },
      }),
    )
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    message.error(e.message)
    return
  }
  message.success('已儲存靜音時段')
}

// 測試發送忽略靜音時段，立即回報結果。篩選的截止時間早於這次發送，列表不會有新的一筆，因此改回全部紀錄（由 watch 重新讀取）。
async function sendTest() {
  testing.value = true
  try {
    const result = await unwrap(api.POST('/api/notifications/test'))
    if (result.status === 'sent') message.success('已發送測試通知')
    else if (result.status === 'unconfigured') message.warning('尚未設定 Telegram，請在環境變數設定 Bot Token 與 Chat ID')
    else message.error(`發送失敗：${result.last_error}`)
    await (filterText.value ? router.push('/notifications') : loadLog())
  } finally {
    testing.value = false
  }
}

const statusType: Record<string, 'success' | 'error' | 'warning' | 'default'> = {
  sent: 'success',
  failed: 'error',
  unconfigured: 'warning',
  pending: 'default',
}
</script>

<template>
  <div class="stack">
    <div class="page-head">
      <h1 class="page-title">通知</h1>
      <NButton :loading="testing" data-testid="send-test" @click="sendTest">發送測試通知</NButton>
    </div>

    <div v-if="settingsError" class="panel state-row" role="alert">
      <span class="error">無法載入通知設定：{{ settingsError }}</span>
      <NButton size="small" @click="loadSettings">重試</NButton>
    </div>
    <NSkeleton v-else-if="!settings" text :repeat="4" />
    <template v-else>
      <NAlert v-if="!settings.channel_configured" type="warning" :bordered="false">
        尚未設定 Telegram。請在部署的環境變數設定 HEARTHINDEX_TELEGRAM_BOT_TOKEN 與 HEARTHINDEX_TELEGRAM_CHAT_ID；Token 不會存進系統。
      </NAlert>
      <NAlert v-else type="success" :bordered="false">Telegram 已設定。新設備出現與到期提醒會推播到手機。</NAlert>

      <section class="panel" aria-labelledby="quiet-title">
        <h2 id="quiet-title" class="section-title">靜音時段</h2>
        <p class="muted">時段內產生的通知會延後到結束後送出，不會遺失。時區：{{ settings.timezone }}</p>
        <div class="quiet">
          <label class="toggle"><NSwitch v-model:value="quiet.enabled" aria-label="啟用靜音時段" />啟用</label>
          <NTimePicker v-model:formatted-value="quiet.start" data-control-label="靜音開始時間" value-format="HH:mm" format="HH:mm" :disabled="!quiet.enabled" class="time" />
          <span>到</span>
          <NTimePicker v-model:formatted-value="quiet.end" data-control-label="靜音結束時間" value-format="HH:mm" format="HH:mm" :disabled="!quiet.enabled" class="time" />
          <NButton @click="saveQuiet">儲存</NButton>
        </div>
      </section>
    </template>

    <section ref="logSection" class="panel log-section" aria-labelledby="log-title">
      <h2 id="log-title" class="section-title">發送紀錄</h2>
      <p v-if="filterText" class="muted" data-testid="log-filter">只顯示 {{ filterText }}的紀錄。<RouterLink to="/notifications">顯示全部紀錄</RouterLink></p>
      <NSkeleton v-if="!log && !logError" text :repeat="3" />
      <p v-else-if="log?.length === 0" class="muted">{{ filterText ? '沒有符合條件的通知。' : '還沒有任何通知。' }}</p>
      <ul v-else-if="log" class="log" data-testid="notification-log">
        <li v-for="item in log" :key="item.id">
          <div class="log-head">
            <strong>{{ item.title }}</strong>
            <NTag size="small" :type="statusType[item.status]" :bordered="false">{{ NOTIFY_STATUS_LABELS[item.status] }}</NTag>
            <span v-if="item.retries" class="muted">重試 {{ item.retries }} 次</span>
          </div>
          <div class="muted small">{{ formatDateTime(item.created_at) }}<template v-if="item.sent_at">，送出 {{ formatDateTime(item.sent_at) }}</template></div>
          <p class="body">{{ item.body }}</p>
          <p v-if="item.last_error && item.status !== 'sent'" class="error small">{{ item.last_error }}</p>
        </li>
      </ul>
      <div v-if="logError" class="state-row" role="alert">
        <span class="error">無法載入發送紀錄：{{ logError }}</span>
        <NButton size="small" @click="loadLog(log !== null)">重試</NButton>
      </div>
      <NButton v-else-if="log && hasMore" class="more" :loading="loadingMore" @click="loadLog(true)">載入更多</NButton>
    </section>
  </div>
</template>

<style scoped>
.quiet {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}

.toggle {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.time {
  width: 120px;
}

/* 定位時避開手機黏在上方的頂列 */
.log-section {
  scroll-margin-top: 72px;
}

.state-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 12px;
}

.more {
  margin-top: 12px;
}

.log {
  list-style: none;
  margin: 0;
  padding: 0;
}

.log li {
  padding: 10px 0;
  border-bottom: 1px solid var(--line);
}

.log li:last-child {
  border-bottom: 0;
}

.log-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.body {
  white-space: pre-wrap;
  margin: 4px 0 0;
}

.error {
  color: var(--danger);
  margin: 4px 0 0;
}
</style>
