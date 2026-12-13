<script setup lang="ts">
import { NButton, NInput, NSkeleton, NTag, useDialog, useMessage } from 'naive-ui'
import { onMounted, ref } from 'vue'
import { ApiError, api, unwrap, type Schemas } from '../api/client'

type Kind = Schemas['KindOut']

const dialog = useDialog()
const message = useMessage()
const kinds = ref<Kind[] | null>(null)
// 新增欄與正在改名的列；錯誤只顯示在對應的輸入框下方
const draft = ref({ name: '', error: null as string | null })
const editing = ref({ id: null as number | null, name: '', error: null as string | null })

async function load() {
  kinds.value = await unwrap(api.GET('/api/dependency-kinds'))
}

onMounted(load)

// 新增自訂類型；名稱去除頭尾空白後由後端檢查空白與重複
async function create() {
  draft.value.error = null
  try {
    await unwrap(api.POST('/api/dependency-kinds', { body: { name: draft.value.name } }))
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    draft.value.error = e.message
    return
  }
  draft.value.name = ''
  await load()
}

function startRename(kind: Kind) {
  editing.value = { id: kind.id, name: kind.name, error: null }
}

// 改名後兩端關聯都以 id 引用，會一起顯示新名稱
async function rename() {
  const id = editing.value.id as number
  try {
    await unwrap(api.PUT('/api/dependency-kinds/{kind_id}', { params: { path: { kind_id: id } }, body: { name: editing.value.name } }))
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    editing.value.error = e.message
    return
  }
  editing.value.id = null
  await load()
}

// 刪除自訂類型；仍有關聯使用時顯示後端列出的關聯
function remove(kind: Kind) {
  dialog.warning({
    title: '刪除關聯類型',
    content: `確定刪除「${kind.name}」？`,
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      try {
        await unwrap(api.DELETE('/api/dependency-kinds/{kind_id}', { params: { path: { kind_id: kind.id } } }))
      } catch (e) {
        if (!(e instanceof ApiError)) throw e
        message.error(e.message, { duration: 6000 })
        return
      }
      await load()
    },
  })
}
</script>

<template>
  <div class="stack">
    <div class="page-head">
      <h1 class="page-title">關聯類型</h1>
    </div>
    <p class="muted">服務關聯的分類，例如監控採集、資料庫、出站閘道。內建類型可以改顯示名稱但不能刪除；自訂類型一律視為一般依賴。</p>

    <form class="panel add" @submit.prevent="create">
      <NInput v-model:value="draft.name" placeholder="新類型名稱，例如：檔案同步" :input-props="{ 'aria-label': '新類型名稱' }" class="grow" :status="draft.error ? 'error' : undefined" />
      <NButton type="primary" attr-type="submit" :disabled="!draft.name.trim()">新增類型</NButton>
      <p v-if="draft.error" class="error full" role="alert">{{ draft.error }}</p>
    </form>

    <NSkeleton v-if="!kinds" text :repeat="6" />
    <ul v-else class="panel kinds" data-testid="kind-list">
      <li v-for="k in kinds" :key="k.id" :data-testid="`kind-${k.name}`">
        <template v-if="editing.id === k.id">
          <form class="rename" @submit.prevent="rename">
            <NInput v-model:value="editing.name" :input-props="{ 'aria-label': `${k.name} 的新名稱` }" class="grow" :status="editing.error ? 'error' : undefined" />
            <NButton size="small" type="primary" attr-type="submit">儲存</NButton>
            <NButton size="small" @click="editing.id = null">取消</NButton>
            <p v-if="editing.error" class="error full" role="alert">{{ editing.error }}</p>
          </form>
        </template>
        <template v-else>
          <span class="name">{{ k.name }}</span>
          <NTag v-if="k.builtin" size="small" :bordered="false">內建</NTag>
          <span class="muted small">{{ k.usage ? `${k.usage} 筆關聯` : '未使用' }}</span>
          <span class="actions">
            <NButton size="small" quaternary :aria-label="`改名 ${k.name}`" @click="startRename(k)">改名</NButton>
            <NButton v-if="!k.builtin" size="small" quaternary type="error" :aria-label="`刪除 ${k.name}`" @click="remove(k)">刪除</NButton>
          </span>
        </template>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.add,
.rename {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
}

.grow {
  flex: 1 1 200px;
}

.full {
  flex-basis: 100%;
  margin: 0;
}

.kinds {
  list-style: none;
  margin: 0;
}

.kinds li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 8px;
  padding: 8px 0;
  border-bottom: 1px solid var(--line);
}

.kinds li:last-child {
  border-bottom: none;
}

.rename {
  width: 100%;
}

.name {
  font-weight: 600;
  overflow-wrap: anywhere;
}

.small {
  font-size: var(--text-sm);
}

.actions {
  margin-left: auto;
  display: flex;
  gap: 4px;
}
</style>
