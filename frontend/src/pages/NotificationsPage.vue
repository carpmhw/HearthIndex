<script setup lang="ts">
import { NAlert, NButton, NSkeleton, NSwitch, NTag, NTimePicker, useMessage } from 'naive-ui'
import { onMounted, reactive, ref } from 'vue'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import { NOTIFY_STATUS_LABELS, formatDateTime } from '../utils/format'

const message = useMessage()
const settings = ref<Schemas['NotificationSettingsOut'] | null>(null)
const log = ref<Schemas['NotificationLogOut'][]>([])
const quiet = reactive({ enabled: false, start: '23:00', end: '07:00' })
const testing = ref(false)

// 載入設定與發送紀錄。
async function load() {
  const [s, l] = await Promise.all([unwrap(api.GET('/api/notifications/settings')), unwrap(api.GET('/api/notifications/log'))])
  settings.value = s
  log.value = l
  quiet.enabled = Boolean(s.quiet_start)
  quiet.start = s.quiet_start ?? '23:00'
  quiet.end = s.quiet_end ?? '07:00'
}

onMounted(load)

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

// 測試發送忽略靜音時段，立即回報結果。
async function sendTest() {
  testing.value = true
  try {
    const result = await unwrap(api.POST('/api/notifications/test'))
    if (result.status === 'sent') message.success('已發送測試通知')
    else if (result.status === 'unconfigured') message.warning('尚未設定 Telegram，請在環境變數設定 Bot Token 與 Chat ID')
    else message.error(`發送失敗：${result.last_error}`)
    log.value = await unwrap(api.GET('/api/notifications/log'))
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

    <NSkeleton v-if="!settings" text :repeat="4" />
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

    <section class="panel" aria-labelledby="log-title">
      <h2 id="log-title" class="section-title">發送紀錄</h2>
      <p v-if="log.length === 0" class="muted">還沒有任何通知。</p>
      <ul v-else class="log" data-testid="notification-log">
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
