<script setup lang="ts">
import { NButton, NForm, NFormItem, NInput, NModal, NProgress, NSelect, NSkeleton, useDialog, useMessage } from 'naive-ui'
import { onMounted, reactive, ref } from 'vue'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import { useCatalog } from '../composables/useCatalog'

type Network = Schemas['NetworkOut']
type Zone = Schemas['ZoneOut']

const message = useMessage()
const dialog = useDialog()
const catalog = useCatalog()
const networks = ref<Network[] | null>(null)

// 重新載入網段與分區使用量。
async function load() {
  networks.value = await unwrap(api.GET('/api/networks'))
}

onMounted(() => Promise.all([load(), catalog.reload()]))

const networkForm = reactive({ show: false, id: null as number | null, name: '', cidr: '', notes: '', error: '' })

async function saveNetwork() {
  const body = { name: networkForm.name, cidr: networkForm.cidr, notes: networkForm.notes }
  try {
    if (networkForm.id) {
      await unwrap(api.PUT('/api/networks/{network_id}', { params: { path: { network_id: networkForm.id } }, body }))
    } else {
      await unwrap(api.POST('/api/networks', { body }))
    }
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    networkForm.error = e.message
    return
  }
  networkForm.show = false
  await load()
}

function deleteNetwork(n: Network) {
  dialog.warning({
    title: '刪除網段',
    content: `確定刪除網段「${n.name}」？其分區會一併刪除。`,
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      try {
        await unwrap(api.DELETE('/api/networks/{network_id}', { params: { path: { network_id: n.id } } }))
      } catch (e) {
        if (!(e instanceof ApiError)) throw e
        message.error(e.message)
        return
      }
      await load()
    },
  })
}

const zoneForm = reactive({
  show: false,
  networkId: 0,
  id: null as number | null,
  name: '',
  start_ip: '',
  end_ip: '',
  device_type_ids: [] as number[],
  error: '',
})

function openZone(networkId: number, z: Zone | null) {
  Object.assign(zoneForm, {
    show: true,
    networkId,
    id: z?.id ?? null,
    name: z?.name ?? '',
    start_ip: z?.start_ip ?? '',
    end_ip: z?.end_ip ?? '',
    device_type_ids: z ? [...z.device_type_ids] : [],
    error: '',
  })
}

async function saveZone() {
  const body = { name: zoneForm.name, start_ip: zoneForm.start_ip, end_ip: zoneForm.end_ip, device_type_ids: zoneForm.device_type_ids }
  try {
    if (zoneForm.id) {
      await unwrap(api.PUT('/api/zones/{zone_id}', { params: { path: { zone_id: zoneForm.id } }, body }))
    } else {
      await unwrap(api.POST('/api/networks/{network_id}/zones', { params: { path: { network_id: zoneForm.networkId } }, body }))
    }
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    zoneForm.error = e.message
    return
  }
  zoneForm.show = false
  await load()
}

function deleteZone(z: Zone) {
  dialog.warning({
    title: '刪除分區',
    content: `確定刪除分區「${z.name}」？已配置的 IP 不受影響。`,
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      await unwrap(api.DELETE('/api/zones/{zone_id}', { params: { path: { zone_id: z.id } } }))
      await load()
    },
  })
}
</script>

<template>
  <div class="stack">
    <div class="page-head">
      <h1 class="page-title">網段與 IP</h1>
      <NButton @click="Object.assign(networkForm, { show: true, id: null, name: '', cidr: '', notes: '', error: '' })">新增網段</NButton>
    </div>
    <p class="muted">分區對應設備類型，新增 IP 時會在對應分區內建議下一個可用位址。DHCP 保留仍需到路由器後台手動設定。</p>
    <NSkeleton v-if="!networks" text :repeat="5" />
    <section v-for="n in networks" :key="n.id" class="panel" :data-testid="`network-${n.name}`">
      <div class="net-head">
        <div>
          <h2 class="section-title">{{ n.name }}</h2>
          <div class="muted">{{ n.cidr }}，已配置 {{ n.assignment_count }} 個 IP</div>
        </div>
        <div class="net-actions">
          <NButton size="small" @click="openZone(n.id, null)">新增分區</NButton>
          <NButton size="small" quaternary @click="Object.assign(networkForm, { show: true, id: n.id, name: n.name, cidr: n.cidr, notes: n.notes ?? '', error: '' })">編輯</NButton>
          <NButton size="small" quaternary type="error" @click="deleteNetwork(n)">刪除</NButton>
        </div>
      </div>
      <ul class="zones">
        <li v-for="z in n.zones" :key="z.id">
          <div class="zone-main">
            <button class="zone-name" @click="openZone(n.id, z)">{{ z.name }}</button>
            <span class="range">{{ z.range_label }}</span>
            <span class="muted types">{{ z.device_type_names.join('、') || '未對應類型' }}</span>
          </div>
          <div class="usage">
            <NProgress type="line" :percentage="Math.round((z.used / z.size) * 100)" :show-indicator="false" :height="6" />
            <span class="muted">{{ z.used }} / {{ z.size }}</span>
            <NButton size="tiny" quaternary type="error" @click="deleteZone(z)">刪除</NButton>
          </div>
        </li>
      </ul>
    </section>

    <NModal v-model:show="networkForm.show" preset="card" :title="networkForm.id ? '編輯網段' : '新增網段'" class="dialog">
      <form @submit.prevent="saveNetwork">
        <NForm label-placement="top">
          <NFormItem label="名稱"><NInput v-model:value="networkForm.name" /></NFormItem>
          <NFormItem label="CIDR"><NInput v-model:value="networkForm.cidr" placeholder="192.168.50.0/24" /></NFormItem>
          <NFormItem label="備註"><NInput v-model:value="networkForm.notes" /></NFormItem>
        </NForm>
        <p v-if="networkForm.error" class="error" role="alert">{{ networkForm.error }}</p>
        <div class="actions"><NButton type="primary" attr-type="submit">儲存網段</NButton></div>
      </form>
    </NModal>

    <NModal v-model:show="zoneForm.show" preset="card" :title="zoneForm.id ? '編輯分區' : '新增分區'" class="dialog">
      <form @submit.prevent="saveZone">
        <NForm label-placement="top">
          <NFormItem label="名稱"><NInput v-model:value="zoneForm.name" placeholder="例：IoT" /></NFormItem>
          <div class="range-row">
            <NFormItem label="起始 IP"><NInput v-model:value="zoneForm.start_ip" placeholder="192.168.50.100" /></NFormItem>
            <NFormItem label="結束 IP"><NInput v-model:value="zoneForm.end_ip" placeholder="192.168.50.149" /></NFormItem>
          </div>
          <NFormItem label="對應的設備類型">
            <NSelect v-model:value="zoneForm.device_type_ids" :options="catalog.typeOptions.value" multiple filterable />
          </NFormItem>
        </NForm>
        <p v-if="zoneForm.error" class="error" role="alert">{{ zoneForm.error }}</p>
        <div class="actions"><NButton type="primary" attr-type="submit">儲存分區</NButton></div>
      </form>
    </NModal>
  </div>
</template>

<style scoped>
.net-head {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}

.net-actions {
  display: flex;
  gap: 4px;
}

.zones {
  list-style: none;
  margin: 0;
  padding: 0;
}

.zones li {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 260px;
  gap: 6px 16px;
  align-items: center;
  padding: 10px 0;
  border-top: 1px solid var(--line);
}

.zone-main {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 4px 12px;
}

.zone-name {
  background: none;
  border: 0;
  padding: 0;
  font: inherit;
  font-weight: 600;
  color: var(--primary);
  cursor: pointer;
}

.range {
  font-family: var(--font-mono);
  font-size: 0.9rem;
}

.types {
  font-size: 0.88rem;
}

.usage {
  display: grid;
  grid-template-columns: 1fr auto auto;
  gap: 10px;
  align-items: center;
}

.dialog {
  width: min(480px, calc(100vw - 24px));
}

.range-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

.error {
  color: var(--danger);
}

.actions {
  display: flex;
  justify-content: flex-end;
}

@media (max-width: 767px) {
  .zones li {
    grid-template-columns: 1fr;
  }
}
</style>
