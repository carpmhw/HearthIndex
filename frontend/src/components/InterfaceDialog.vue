<script setup lang="ts">
import { NAlert, NButton, NForm, NFormItem, NInput, NModal, NRadioButton, NRadioGroup, NSelect } from 'naive-ui'
import { computed, reactive, ref, watch } from 'vue'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import { CONNECTION_LABELS, toOptions } from '../utils/format'

type InterfaceOut = Schemas['InterfaceOut']

// 新增或編輯一張網卡；MAC 輸入時即時檢查格式、私人 MAC 與是否重複。
const props = defineProps<{
  deviceId: number
  interface: InterfaceOut | null
  devices: Schemas['DeviceOut'][]
}>()
const show = defineModel<boolean>('show', { required: true })
const emit = defineEmits<{ saved: [] }>()

const form = reactive({
  label: '',
  mac: '',
  connection_type: 'wired' as InterfaceOut['connection_type'],
  connected_to_id: null as number | null,
  port: '',
  notes: '',
})
const macCheck = ref<Schemas['MacCheck'] | null>(null)
const error = ref<{ field: string | null; message: string } | null>(null)
const saving = ref(false)

// 每次開啟時以目前網卡（或空白）重設表單。
watch(show, (open) => {
  if (!open) return
  const i = props.interface
  Object.assign(form, {
    label: i?.label ?? '',
    mac: i?.mac ?? '',
    connection_type: i?.connection_type ?? 'wired',
    connected_to_id: i?.connected_to?.id ?? null,
    port: i?.port ?? '',
    notes: i?.notes ?? '',
  })
  macCheck.value = null
  error.value = null
})

let timer: number | undefined
// MAC 輸入防抖後向後端檢查；空白時不檢查。
watch(
  () => form.mac,
  (mac) => {
    window.clearTimeout(timer)
    if (!mac.trim()) {
      macCheck.value = null
      return
    }
    timer = window.setTimeout(async () => {
      macCheck.value = await unwrap(
        api.GET('/api/interfaces/check-mac', { params: { query: { mac, exclude_id: props.interface?.id } } }),
      )
    }, 300)
  },
)

// 「連接到」選單：網路類別（路由器、交換器、AP）排前面，排除網卡所屬設備本身。
const connectOptions = computed(() => {
  const others = props.devices.filter((d) => d.id !== props.deviceId)
  const network = others.filter((d) => d.category_name === '網路')
  const rest = others.filter((d) => d.category_name !== '網路')
  return [...network, ...rest].map((d) => ({ label: `${d.name}（${d.type_name}）`, value: d.id }))
})

// 儲存網卡；錯誤標在對應欄位。
async function save() {
  saving.value = true
  error.value = null
  try {
    if (props.interface) {
      await unwrap(api.PUT('/api/interfaces/{interface_id}', { params: { path: { interface_id: props.interface.id } }, body: form }))
    } else {
      await unwrap(api.POST('/api/devices/{device_id}/interfaces', { params: { path: { device_id: props.deviceId } }, body: form }))
    }
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    error.value = { field: e.field, message: e.message }
    return
  } finally {
    saving.value = false
  }
  show.value = false
  emit('saved')
}
</script>

<template>
  <NModal v-model:show="show" preset="card" :title="interface ? '編輯網卡' : '新增網卡'" class="dialog">
    <form @submit.prevent="save">
      <NForm label-placement="top">
        <NFormItem label="名稱">
          <NInput v-model:value="form.label" placeholder="例：eth0、Wi-Fi" :input-props="{ name: 'label' }" />
        </NFormItem>
        <NFormItem
          label="MAC 位址"
          :feedback="error?.field === 'mac' ? error.message : macCheck && !macCheck.valid ? 'MAC 格式不正確' : macCheck?.conflict ? `已被「${macCheck.conflict.device_name}」使用` : undefined"
          :validation-status="error?.field === 'mac' || (macCheck && (!macCheck.valid || macCheck.conflict)) ? 'error' : undefined"
        >
          <NInput v-model:value="form.mac" placeholder="可留空；分隔符號不拘" :input-props="{ name: 'mac' }" />
        </NFormItem>
        <NAlert v-if="macCheck?.is_private" type="warning" :bordered="false" class="hint" data-testid="private-mac-hint">
          這是私人隨機 MAC。請到裝置的 Wi-Fi 設定改用固定 MAC，否則路由器上的 DHCP 保留會失效。
        </NAlert>
        <NFormItem label="連線方式">
          <NRadioGroup v-model:value="form.connection_type">
            <NRadioButton v-for="o in toOptions(CONNECTION_LABELS)" :key="o.value" :value="o.value" :label="o.label" />
          </NRadioGroup>
        </NFormItem>
        <div class="row">
          <NFormItem label="連接到" class="grow" :feedback="error?.field === 'connected_to_id' ? error.message : undefined" :validation-status="error?.field === 'connected_to_id' ? 'error' : undefined">
            <NSelect v-model:value="form.connected_to_id" :options="connectOptions" filterable clearable placeholder="交換器、路由器或 AP" />
          </NFormItem>
          <NFormItem label="連接埠" class="port">
            <NInput v-model:value="form.port" placeholder="例：Port 3" />
          </NFormItem>
        </div>
        <NFormItem label="備註">
          <NInput v-model:value="form.notes" type="textarea" :autosize="{ minRows: 1, maxRows: 4 }" />
        </NFormItem>
      </NForm>
      <p v-if="error && !error.field" class="error" role="alert">{{ error.message }}</p>
      <div class="actions">
        <NButton @click="show = false">取消</NButton>
        <NButton type="primary" attr-type="submit" :loading="saving">儲存網卡</NButton>
      </div>
    </form>
  </NModal>
</template>

<style scoped>
.dialog {
  width: min(520px, calc(100vw - 24px));
}

.hint {
  margin-bottom: 16px;
}

.row {
  display: flex;
  gap: 12px;
}

.grow {
  flex: 1;
}

.port {
  width: 130px;
}

.actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}

.error {
  color: var(--danger);
}
</style>
