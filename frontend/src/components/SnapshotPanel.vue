<script setup lang="ts">
import { diffLines } from 'diff'
import { NButton, NInput, useMessage } from 'naive-ui'
import { computed, onMounted, ref } from 'vue'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import { formatDateTime } from '../utils/format'

type Snapshot = Schemas['SnapshotOut']

// Nginx 站台與 Tunnel 共用的設定快照：貼上內容存檔、檢視歷史版本與前一版的差異。
const props = defineProps<{ owner: 'nginx' | 'tunnel'; ownerId: number }>()
const emit = defineEmits<{ saved: [] }>()
const message = useMessage()
const history = ref<Snapshot[]>([])
const draft = ref('')
const selected = ref<number | null>(null)
const error = ref('')
const saving = ref(false)

// 載入歷史（由新到舊），預設選最新一版。
async function load() {
  history.value =
    props.owner === 'nginx'
      ? await unwrap(api.GET('/api/nginx-sites/{site_id}/snapshots', { params: { path: { site_id: props.ownerId } } }))
      : await unwrap(api.GET('/api/tunnels/{tunnel_id}/snapshots', { params: { path: { tunnel_id: props.ownerId } } }))
  selected.value = history.value[0]?.id ?? null
}

onMounted(load)

// 存檔；後端偵測到機密會回 422 並指出行號，內容未變則不新增版本。
async function save() {
  error.value = ''
  saving.value = true
  const body = { content: draft.value }
  try {
    const result =
      props.owner === 'nginx'
        ? await unwrap(api.POST('/api/nginx-sites/{site_id}/snapshots', { params: { path: { site_id: props.ownerId } }, body }))
        : await unwrap(api.POST('/api/tunnels/{tunnel_id}/snapshots', { params: { path: { tunnel_id: props.ownerId } }, body }))
    message.success(result.id === history.value[0]?.id ? '內容與最新版本相同，未新增版本' : '已存檔')
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    error.value = e.message
    return
  } finally {
    saving.value = false
  }
  draft.value = ''
  await load()
  emit('saved')
}

const current = computed(() => history.value.find((s) => s.id === selected.value) ?? null)
const previous = computed(() => {
  const index = history.value.findIndex((s) => s.id === selected.value)
  return index >= 0 ? (history.value[index + 1] ?? null) : null
})
// 與前一版逐行比較；沒有前一版時整份視為新增。
const changes = computed(() => (current.value ? diffLines(previous.value?.content ?? '', current.value.content) : []))
</script>

<template>
  <section class="panel" aria-labelledby="snapshot-title">
    <h2 id="snapshot-title" class="section-title">設定內容</h2>
    <p class="muted small">貼上設定檔內容存檔，每次修改都會保留一個版本。請勿貼上私鑰、Token 或憑證內容。</p>
    <NInput v-model:value="draft" type="textarea" :autosize="{ minRows: 4, maxRows: 16 }" data-control-label="設定內容" placeholder="貼上設定內容" class="mono" :input-props="{ name: 'snapshot-content' }" />
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <div class="actions">
      <NButton type="primary" :disabled="!draft.trim()" :loading="saving" @click="save">存檔</NButton>
    </div>

    <p v-if="!history.length" class="muted small">尚無設定版本。</p>
    <template v-else>
      <h3 class="sub-title">版本紀錄</h3>
      <div class="versions" role="list">
        <button
          v-for="(s, i) in history"
          :key="s.id"
          role="listitem"
          class="version"
          :class="{ active: s.id === selected }"
          data-testid="snapshot-version"
          @click="selected = s.id"
        >
          {{ formatDateTime(s.created_at) }}<span v-if="i === 0" class="muted">（最新）</span>
        </button>
      </div>
      <pre class="diff" data-testid="snapshot-diff"><span
        v-for="(part, i) in changes"
        :key="i"
        :class="{ added: part.added, removed: part.removed }"
      >{{ part.value }}</span></pre>
      <p class="muted small">{{ previous ? '綠色為與前一版相比新增的內容，紅色為刪除的內容。' : '這是第一個版本。' }}</p>
    </template>
  </section>
</template>

<style scoped>
.mono :deep(textarea),
.diff {
  font-family: var(--font-mono);
  font-size: var(--text-aux);
}

.actions {
  display: flex;
  justify-content: flex-end;
  margin: 12px 0;
}

.sub-title {
  font-size: var(--text-body);
  margin: 8px 0;
}

.versions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 12px;
}

.version {
  font: inherit;
  font-size: var(--text-aux);
  padding: 4px 12px;
  border: 1px solid var(--line);
  border-radius: var(--radius-control);
  background: var(--panel);
  color: var(--ink);
  cursor: pointer;
  transition:
    border-color 0.15s ease,
    color 0.15s ease;
}

.version:hover {
  border-color: var(--primary);
}

@media (max-width: 767px) {
  .version {
    min-height: 44px;
  }
}

.version.active {
  border-color: var(--primary);
  color: var(--primary);
}

.diff {
  margin: 0;
  padding: 12px;
  background: var(--surface-muted);
  border: 1px solid var(--line);
  border-radius: var(--radius-control);
  /* 長設定行在區塊內橫向捲動、過長時縱向捲動，不撐寬頁面 */
  overflow: auto;
  white-space: pre;
  max-height: 420px;
}

.added {
  background: var(--diff-added-bg);
  color: var(--diff-added-ink);
}

.removed {
  background: var(--diff-removed-bg);
  color: var(--diff-removed-ink);
  text-decoration: line-through;
}
</style>
