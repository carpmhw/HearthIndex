<script setup lang="ts">
import { NButton, NDynamicTags, NForm, NFormItem, NInputNumber, NRadioButton, NRadioGroup, NSkeleton, NSwitch, useMessage } from 'naive-ui'
import { onMounted, ref } from 'vue'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import { SCAN_TRIGGER_LABELS, formatDateTime } from '../utils/format'

type ScanSettings = Schemas['ScanSettingsIO']

const message = useMessage()
const form = ref<ScanSettings | null>(null)
const runs = ref<Schemas['ScanRunOut'][]>([])
const saving = ref(false)
const scanning = ref(false)

// 載入設定與最近的掃描紀錄。
async function load() {
  const [settings, list] = await Promise.all([unwrap(api.GET('/api/scan/settings')), unwrap(api.GET('/api/scan/runs'))])
  form.value = settings
  runs.value = list
}

onMounted(load)

// 儲存設定；後端會立即套用到排程。
async function save() {
  if (!form.value) return
  saving.value = true
  try {
    form.value = await unwrap(api.PUT('/api/scan/settings', { body: form.value }))
    message.success(form.value.enabled ? `已儲存，每 ${form.value.interval_minutes} 分鐘掃描一次` : '已儲存，排程掃描已關閉')
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    message.error(e.message)
  } finally {
    saving.value = false
  }
}

// 立即掃描（不受開關影響），完成後重新載入紀錄。
async function scanNow() {
  scanning.value = true
  try {
    const run = await unwrap(api.POST('/api/scan/run'))
    if (run.error) message.error(`掃描失敗：${run.error}`)
    else message.success(`找到 ${run.found_count} 台，其中 ${run.new_count} 台是新設備`)
    runs.value = await unwrap(api.GET('/api/scan/runs'))
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    message.error(e.message)
  } finally {
    scanning.value = false
  }
}
</script>

<template>
  <div class="stack">
    <div class="page-head">
      <h1 class="page-title">掃描</h1>
      <NButton type="primary" :loading="scanning" data-testid="scan-now" @click="scanNow">立即掃描</NButton>
    </div>
    <p class="muted">定期掃描區網，找出未登記的設備並更新在線狀態。只讀取 ARP 回應，不會修改路由器設定；只掃得到與家中主機同一個區網的設備。</p>

    <NSkeleton v-if="!form" text :repeat="5" />
    <form v-else class="panel" @submit.prevent="save">
      <NForm label-placement="top">
        <div class="grid">
          <NFormItem label="排程掃描">
            <NSwitch v-model:value="form.enabled" />
            <span class="muted note">{{ form.enabled ? '開啟' : '關閉（仍可手動掃描）' }}</span>
          </NFormItem>
          <NFormItem label="頻率">
            <NRadioGroup v-model:value="form.interval_minutes">
              <NRadioButton :value="10" label="10 分鐘" />
              <NRadioButton :value="30" label="30 分鐘" />
              <NRadioButton :value="60" label="60 分鐘" />
            </NRadioGroup>
          </NFormItem>
          <NFormItem label="掃描工具">
            <NRadioGroup v-model:value="form.tool">
              <NRadioButton value="arp-scan" label="arp-scan" />
              <NRadioButton value="nmap" label="nmap -sn" />
            </NRadioGroup>
          </NFormItem>
          <NFormItem label="離線判定（連續未回應次數）">
            <NInputNumber v-model:value="form.offline_threshold" :min="1" :max="10" class="narrow" />
          </NFormItem>
        </div>
        <NFormItem label="掃描網段">
          <NDynamicTags v-model:value="form.cidrs" />
        </NFormItem>
      </NForm>
      <div class="actions">
        <NButton type="primary" attr-type="submit" :loading="saving">儲存設定</NButton>
      </div>
    </form>

    <section class="panel" aria-labelledby="runs-title">
      <h2 id="runs-title" class="section-title">掃描紀錄</h2>
      <p v-if="runs.length === 0" class="muted">還沒有掃描紀錄。按「立即掃描」試試看。</p>
      <div v-else class="table-wrap">
        <table class="runs" data-testid="scan-runs">
          <thead>
            <tr><th>時間</th><th>方式</th><th>耗時</th><th>找到</th><th>新設備</th><th>錯誤</th></tr>
          </thead>
          <tbody>
            <tr v-for="r in runs" :key="r.id" :class="{ failed: r.error }">
              <td class="nowrap">{{ formatDateTime(r.started_at) }}</td>
              <td>{{ SCAN_TRIGGER_LABELS[r.trigger] ?? r.trigger }}</td>
              <td>{{ (r.duration_ms / 1000).toFixed(1) }} 秒</td>
              <td>{{ r.error ? '—' : r.found_count }}</td>
              <td>{{ r.error ? '—' : r.new_count }}</td>
              <td class="error">{{ r.error ?? '' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<style scoped>
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  column-gap: 20px;
}

.note {
  margin-left: 10px;
  font-size: 0.9rem;
}

.narrow {
  width: 140px;
}

.actions {
  display: flex;
  justify-content: flex-end;
}

.table-wrap {
  overflow-x: auto;
}

.runs {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.92rem;
}

.runs th,
.runs td {
  text-align: left;
  padding: 6px 8px;
  border-bottom: 1px solid var(--line);
}

.runs th {
  font-weight: 600;
}

.nowrap {
  white-space: nowrap;
}

.error {
  color: var(--danger);
}
</style>
