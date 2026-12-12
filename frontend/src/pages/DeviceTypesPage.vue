<script setup lang="ts">
import {
  NButton,
  NCheckbox,
  NDynamicTags,
  NForm,
  NFormItem,
  NInput,
  NModal,
  NSelect,
  NSkeleton,
  NSwitch,
  useDialog,
  useMessage,
} from 'naive-ui'
import { onMounted, reactive, ref } from 'vue'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import DeviceIcon from '../components/DeviceIcon.vue'
import IconPicker from '../components/IconPicker.vue'
import { useCatalog } from '../composables/useCatalog'
import type { DeviceIconKey } from '../utils/deviceIcons'
import { FIELD_TYPE_LABELS, toOptions } from '../utils/format'

type DeviceType = Schemas['DeviceTypeOut']
type FieldRow = Schemas['FieldDefinition'] & { existing: boolean }

const message = useMessage()
const dialog = useDialog()
const catalog = useCatalog()
const loaded = ref(false)

onMounted(async () => {
  await catalog.reload()
  loaded.value = true
})

// 類別編輯（新增或改名）。
const categoryForm = reactive({ show: false, id: null as number | null, name: '' })

async function saveCategory() {
  const body = { name: categoryForm.name, sort_order: 0 }
  try {
    if (categoryForm.id) {
      const current = catalog.categories.value.find((c) => c.id === categoryForm.id)
      await unwrap(api.PUT('/api/device-categories/{category_id}', { params: { path: { category_id: categoryForm.id } }, body: { ...body, sort_order: current?.sort_order ?? 0 } }))
    } else {
      await unwrap(api.POST('/api/device-categories', { body: { ...body, sort_order: catalog.categories.value.length + 1 } }))
    }
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    message.error(e.message)
    return
  }
  categoryForm.show = false
  await catalog.reload()
}

function deleteCategory(id: number, name: string) {
  dialog.warning({
    title: '刪除類別',
    content: `確定刪除類別「${name}」？`,
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      try {
        await unwrap(api.DELETE('/api/device-categories/{category_id}', { params: { path: { category_id: id } } }))
      } catch (e) {
        if (!(e instanceof ApiError)) throw e
        message.error(e.message)
        return
      }
      await catalog.reload()
    },
  })
}

// 類型編輯：欄位定義整批送出；既有欄位的識別鍵鎖定不可改，避免設備上的舊值對不上。
const typeForm = reactive({
  show: false,
  id: null as number | null,
  category_id: null as number | null,
  name: '',
  is_physical: true,
  can_host: false,
  sort_order: 0,
  icon: 'generic' as DeviceIconKey | null,
  fields: [] as FieldRow[],
})

function openType(categoryId: number, t: DeviceType | null) {
  Object.assign(typeForm, {
    show: true,
    id: t?.id ?? null,
    category_id: t?.category_id ?? categoryId,
    name: t?.name ?? '',
    is_physical: t?.is_physical ?? true,
    can_host: t?.can_host ?? false,
    sort_order: t?.sort_order ?? 0,
    icon: t?.icon ?? 'generic',
    fields: (t?.field_definitions ?? []).map((f) => ({ ...f, options: [...(f.options ?? [])], existing: true })),
  })
}

function addField() {
  typeForm.fields.push({ key: '', label: '', type: 'text', options: [], required: false, existing: false })
}

async function saveType() {
  const body = {
    category_id: typeForm.category_id as number,
    name: typeForm.name,
    is_physical: typeForm.is_physical,
    can_host: typeForm.can_host,
    sort_order: typeForm.sort_order,
    // 類型一定有圖示；選擇器沒有「跟隨」選項，null 只是共用元件的型別
    icon: typeForm.icon ?? 'generic',
    field_definitions: typeForm.fields.map(({ existing: _existing, ...f }) => f),
  }
  try {
    if (typeForm.id) {
      await unwrap(api.PUT('/api/device-types/{type_id}', { params: { path: { type_id: typeForm.id } }, body }))
    } else {
      await unwrap(api.POST('/api/device-types', { body }))
    }
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    message.error(e.code === 'validation_error' ? '欄位設定不完整：識別鍵需為小寫英文開頭，單選欄位需有選項，識別鍵不可重複' : e.message)
    return
  }
  typeForm.show = false
  await catalog.reload()
}

function deleteType(t: DeviceType) {
  dialog.warning({
    title: '刪除類型',
    content: `確定刪除類型「${t.name}」？`,
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      try {
        await unwrap(api.DELETE('/api/device-types/{type_id}', { params: { path: { type_id: t.id } } }))
      } catch (e) {
        if (!(e instanceof ApiError)) throw e
        message.error(e.message)
        return
      }
      await catalog.reload()
    },
  })
}
</script>

<template>
  <div class="stack">
    <div class="page-head">
      <h1 class="page-title">設備類型</h1>
      <NButton @click="Object.assign(categoryForm, { show: true, id: null, name: '' })">新增類別</NButton>
    </div>
    <p class="muted">類型決定設備表單上的專屬欄位，例如 UPS 的電池更換日、硬碟的容量。</p>
    <NSkeleton v-if="!loaded" text :repeat="6" />
    <section v-for="c in catalog.categories.value" :key="c.id" class="panel" :data-testid="`category-${c.name}`">
      <div class="cat-head">
        <h2 class="section-title">{{ c.name }}</h2>
        <div class="cat-actions">
          <NButton size="small" @click="openType(c.id, null)">新增類型</NButton>
          <NButton size="small" quaternary @click="Object.assign(categoryForm, { show: true, id: c.id, name: c.name })">改名</NButton>
          <NButton size="small" quaternary type="error" @click="deleteCategory(c.id, c.name)">刪除</NButton>
        </div>
      </div>
      <p v-if="c.types.length === 0" class="muted">尚無類型。</p>
      <ul class="types">
        <li v-for="t in c.types" :key="t.id">
          <button class="type-link name-edit" @click="openType(c.id, t)"><DeviceIcon :icon="t.icon" />{{ t.name }}</button>
          <span class="muted">
            {{ t.field_definitions.length ? t.field_definitions.map((f) => f.label).join('、') : '無專屬欄位' }}
            <template v-if="!t.is_physical">；非實體設備</template>
            <template v-if="t.can_host">；可安裝其他設備</template>
          </span>
          <span class="muted count">{{ t.device_count }} 台</span>
          <NButton size="tiny" quaternary type="error" @click="deleteType(t)">刪除</NButton>
        </li>
      </ul>
    </section>

    <NModal v-model:show="categoryForm.show" preset="card" :title="categoryForm.id ? '類別改名' : '新增類別'" class="dialog-sm">
      <form @submit.prevent="saveCategory">
        <NFormItem label="類別名稱">
          <NInput v-model:value="categoryForm.name" :input-props="{ name: 'category-name' }" />
        </NFormItem>
        <div class="actions">
          <NButton type="primary" attr-type="submit" :disabled="!categoryForm.name.trim()">儲存類別</NButton>
        </div>
      </form>
    </NModal>

    <NModal v-model:show="typeForm.show" preset="card" :title="typeForm.id ? `編輯類型：${typeForm.name}` : '新增類型'" class="dialog-lg">
      <form @submit.prevent="saveType">
        <NForm label-placement="top">
          <div class="type-grid">
            <NFormItem label="類型名稱">
              <NInput v-model:value="typeForm.name" :input-props="{ name: 'type-name' }" />
            </NFormItem>
            <NFormItem label="類別">
              <NSelect v-model:value="typeForm.category_id" :options="catalog.categoryOptions.value" />
            </NFormItem>
            <NFormItem label="實體設備">
              <NSwitch v-model:value="typeForm.is_physical" />
              <span class="muted switch-note">關閉時不要求序號與購買日（例：虛擬機、VPS）</span>
            </NFormItem>
            <NFormItem label="可安裝其他設備">
              <NSwitch v-model:value="typeForm.can_host" data-testid="can-host-switch" />
              <span class="muted switch-note">開啟後會出現在設備表單「安裝於」的預設清單（例：NAS、Proxmox 主機）</span>
            </NFormItem>
          </div>
        </NForm>
        <h3 class="sub-title">圖示</h3>
        <p class="muted small">同類型的設備預設顯示這個圖示，單一設備可在設備表單另外指定。</p>
        <IconPicker class="icon-picker-spaced" v-model="typeForm.icon" />
        <h3 class="sub-title">專屬欄位</h3>
        <div v-for="(f, i) in typeForm.fields" :key="i" class="field-row" data-testid="field-row">
          <NInput v-model:value="f.label" placeholder="顯示名稱" :input-props="{ 'aria-label': '顯示名稱' }" />
          <NInput v-model:value="f.key" placeholder="識別鍵，例：battery_date" :disabled="f.existing" :input-props="{ 'aria-label': '識別鍵' }" />
          <NSelect v-model:value="f.type" :options="toOptions(FIELD_TYPE_LABELS)" :disabled="f.existing" data-control-label="資料型別" />
          <NDynamicTags v-if="f.type === 'select'" v-model:value="f.options" class="options" data-control-label="選項" />
          <NCheckbox v-model:checked="f.required">必填</NCheckbox>
          <NButton size="small" quaternary type="error" @click="typeForm.fields.splice(i, 1)">移除</NButton>
        </div>
        <p class="muted small">移除欄位後，設備上已填的值仍會保留在「其他屬性」中供檢視。</p>
        <NButton size="small" dashed @click="addField">新增欄位</NButton>
        <div class="actions">
          <NButton @click="typeForm.show = false">取消</NButton>
          <NButton type="primary" attr-type="submit" :disabled="!typeForm.name.trim()">儲存類型</NButton>
        </div>
      </form>
    </NModal>
  </div>
</template>

<style scoped>
.icon-picker-spaced {
  margin-bottom: 24px;
}

.cat-head {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 8px;
}

.cat-actions {
  display: flex;
  gap: 4px;
}

.types {
  list-style: none;
  margin: 0;
  padding: 0;
}

.types li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 12px;
  padding: 8px 0;
  border-top: 1px solid var(--line);
}

.type-link {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: none;
  border: 0;
  padding: 0;
  font: inherit;
  font-weight: 600;
  color: var(--primary);
  cursor: pointer;
}

.count {
  margin-left: auto;
}

.type-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  column-gap: 16px;
}

.switch-note {
  margin-left: 8px;
  font-size: var(--text-aux);
}

.sub-title {
  font-size: var(--text-body);
  margin: 8px 0 12px;
}

.field-row {
  display: grid;
  grid-template-columns: 1fr 1fr 110px auto auto;
  gap: 8px;
  align-items: center;
  margin-bottom: 8px;
}

.field-row .options {
  grid-column: 1 / -1;
  order: 10;
}

.actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 16px;
}

@media (max-width: 767px) {
  .field-row {
    grid-template-columns: 1fr 1fr;
    padding-bottom: 8px;
    border-bottom: 1px solid var(--line);
  }
}
</style>
