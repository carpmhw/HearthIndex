<script setup lang="ts">
import { SearchOutline, CloseOutline } from '@vicons/ionicons5'
import { NIcon } from 'naive-ui'
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { api, unwrap, type Schemas } from '../api/client'
import { useGlobalSearch } from '../composables/useGlobalSearch'

const destinations = {
  device: ['設備', 'devices'], interface: ['網卡', 'devices'], service: ['服務', 'services'],
  access: ['存取網址', 'access'], nginx: ['Nginx 站台', 'nginx-sites'], tunnel: ['Tunnel', 'tunnels'],
} as const
const router = useRouter()
const dialog = ref<HTMLDialogElement>()
const input = ref<HTMLInputElement>()
let previous: HTMLElement | null = null
const active = ref(0)
const { query, groups, loading, error, reset, retryCount } = useGlobalSearch(
  q => unwrap(api.POST('/api/search', { body: { q } })),
)
// 同一列同時供鍵盤和觸控使用，導覽只接受本機固定路徑。
const rows = computed(() => groups.value.flatMap(group => group.items.map((item, i) => ({
  ...item, kind: group.kind, total: i === 0 ? group.total : 0,
  key: `search-${group.kind}-${item.id}`,
}))))

// 新結果的首列可直接按 Enter 開啟。
watch(rows, () => { active.value = 0 })

// 使用原生對話框限制焦點範圍，避免 Tab 跑到背景頁面。
function open() {
  if (!dialog.value?.open) {
    previous = document.activeElement instanceof HTMLElement ? document.activeElement : null
    dialog.value?.showModal()
  }
  input.value?.focus()
}

// 不攔截輸入法組字及另有修飾鍵的快捷鍵。
function shortcut(event: KeyboardEvent) {
  if (event.isComposing || event.shiftKey || event.altKey || !(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== 'k') return
  event.preventDefault()
  // 編輯對話框與抽屜自行管理焦點；切換紀錄會讓原草稿失去對應的資料。
  if (document.querySelector('.n-modal, .n-drawer')) return
  open()
}

// 網卡回到所屬設備，其他類別直接開啟詳情。
function choose(row: Schemas['SearchItem'] & { kind: Schemas['SearchGroup']['kind'] }) {
  dialog.value?.close()
  router.push(`/${destinations[row.kind][1]}/${row.owner_id}`)
}

// 讓焦點留在輸入框以便繼續改字，長清單則捲動至目前選項。
function navigate(event: KeyboardEvent) {
  if (event.isComposing || !rows.value.length) return
  if (event.key === 'Enter') {
    event.preventDefault()
    choose(rows.value[active.value]!)
  } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault()
    const count = rows.value.length
    active.value = (active.value + (event.key === 'ArrowDown' ? 1 : -1) + count) % count
    document.getElementById(rows.value[active.value]!.key)?.scrollIntoView({ block: 'nearest' })
  }
}

onMounted(() => window.addEventListener('keydown', shortcut))
onBeforeUnmount(() => window.removeEventListener('keydown', shortcut))
defineExpose({ open })
</script>

<template>
  <dialog ref="dialog" class="dialog-md search" aria-label="全域搜尋" @close="reset(previous)">
    <div class="bar">
      <NIcon aria-hidden="true" :size="21" :component="SearchOutline" />
      <input ref="input" v-model="query" name="global-search" spellcheck="false" autofocus maxlength="128" role="combobox"
        aria-label="全域搜尋" autocomplete="off" aria-autocomplete="list" aria-controls="search-results"
        :aria-expanded="!!rows.length" :aria-activedescendant="rows[active]?.key"
        placeholder="搜尋設備、IP、服務或網址…" @keydown="navigate" />
      <button type="button" aria-label="關閉全域搜尋" @click="dialog?.close()">
        <NIcon aria-hidden="true" :size="20" :component="CloseOutline" />
      </button>
    </div>
    <div class="hint" role="status">
      <template v-if="!query.trim()">可輸入型號、序號、MAC、連接埠或代理位址。</template>
      <template v-else-if="loading">搜尋中…</template>
      <template v-else-if="error">{{ error }} <button @click="retryCount++; input?.focus()">重試</button></template>
      <template v-else-if="!rows.length">找不到符合的紀錄</template>
      <template v-else>顯示 {{ rows.length }} 筆 · ↑ ↓ 選取，Enter 開啟</template>
    </div>
    <div v-show="rows.length" id="search-results" role="listbox" aria-label="搜尋結果">
      <template v-for="(row, index) in rows" :key="row.key">
        <div v-if="row.total" role="presentation" class="heading">
          {{ destinations[row.kind][0] }} · {{ row.total }} 筆{{ row.total > 10 ? '（前 10 筆）' : '' }}
        </div>
        <RouterLink :id="row.key" role="option" tabindex="-1" :aria-selected="index === active"
          :to="`/${destinations[row.kind][1]}/${row.owner_id}`"
          :aria-label="`${destinations[row.kind][0]} ${row.label} ${row.context} #${row.id}，符合${row.matched_field}`"
          @click="dialog?.close()">
          <span><strong>{{ row.label }}</strong> <small>{{ row.context }} #{{ row.id }}</small></span>
          <small>{{ row.matched_field }}</small>
        </RouterLink>
      </template>
    </div>
  </dialog>
</template>

<style scoped>
.search {
  padding: 0; border: 1px solid var(--line); border-radius: 10px;
  background: var(--panel); color: var(--ink); margin: 10dvh auto auto;
  max-height: 80dvh; overscroll-behavior: contain;
}
.search::backdrop { background: color-mix(in srgb, var(--ink) 30%, transparent); }
.bar, [role="option"] { display: flex; align-items: center; gap: 12px; padding: 6px 16px; }
.bar { border-bottom: 1px solid var(--line); color: var(--primary); }
.bar:focus-within { border-color: var(--primary); }
input { flex: 1; min-width: 0; background: transparent; color: var(--ink); font: inherit; font-size: 16px; border: 0; outline: none; }
input::placeholder, small, .hint { color: var(--ink-soft); }
button { background: none; border: none; color: var(--primary); cursor: pointer; min-width: 44px; min-height: 44px; }
button:hover { background: var(--accent-wash); }
.hint, .heading { padding: 10px 16px; font-size: var(--text-aux); }
.heading { font-weight: 600; background: var(--surface-muted); }
[role="listbox"] { overflow-y: auto; max-height: 54dvh; overscroll-behavior: contain; }
[role="option"] { min-height: 46px; justify-content: space-between; color: inherit; text-decoration: none; overflow-wrap: anywhere; }
[role="option"] > small { flex: none; }
[role="option"]:hover, [aria-selected="true"] { background: var(--accent-wash); }
[aria-selected="true"] { box-shadow: inset 3px 0 var(--primary); }
small { font-size: var(--text-aux); }
</style>
