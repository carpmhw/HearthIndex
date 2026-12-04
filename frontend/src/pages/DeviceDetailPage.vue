<script setup lang="ts">
import { NButton, NSkeleton, NTag, useDialog, useMessage } from 'naive-ui'
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import AddressTape from '../components/AddressTape.vue'
import InterfaceDialog from '../components/InterfaceDialog.vue'
import IpAssignmentDialog from '../components/IpAssignmentDialog.vue'
import PresenceBadge from '../components/PresenceBadge.vue'
import { useCatalog } from '../composables/useCatalog'
import {
  CONFIDENCE_LABELS,
  CONNECTION_LABELS,
  IP_KIND_LABELS,
  MISSING_LABELS,
  RENEWAL_KIND_LABELS,
  STATUS_LABELS,
  formatDateTime,
  formatPurchaseDate,
} from '../utils/format'

type InterfaceOut = Schemas['InterfaceOut']
type Assignment = Schemas['IpAssignmentOut']

const props = defineProps<{ id: number }>()
const router = useRouter()
const message = useMessage()
const dialog = useDialog()
const catalog = useCatalog()

const device = ref<Schemas['DeviceDetailOut'] | null>(null)
const devices = ref<Schemas['DeviceOut'][]>([])
const interfaceDialog = ref({ show: false, target: null as InterfaceOut | null })
const ipDialog = ref({ show: false, interfaceId: 0, target: null as Assignment | null })

// 重新載入設備（網卡或 IP 變更後呼叫）。
async function load() {
  device.value = await unwrap(api.GET('/api/devices/{device_id}', { params: { path: { device_id: props.id } } }))
}

onMounted(async () => {
  await Promise.all([
    load(),
    catalog.reload(),
    unwrap(api.GET('/api/devices', { params: { query: { include_inactive: true } } })).then((d) => (devices.value = d)),
  ])
})
watch(() => props.id, load)

// 類型目前定義的屬性依定義順序顯示；不在定義內的舊值另列為「其他屬性」。
const definedAttributes = computed(() => {
  const defs = catalog.typeById(device.value?.type_id)?.field_definitions ?? []
  return defs
    .filter((d) => device.value?.attributes[d.key] !== undefined)
    .map((d) => ({ label: d.label, value: formatAttribute(device.value?.attributes[d.key]) }))
})
const otherAttributes = computed(() => {
  const keys = new Set((catalog.typeById(device.value?.type_id)?.field_definitions ?? []).map((d) => d.key))
  return Object.entries(device.value?.attributes ?? {})
    .filter(([k]) => !keys.has(k))
    .map(([k, v]) => ({ label: k, value: formatAttribute(v) }))
})

function formatAttribute(value: unknown): string {
  if (typeof value === 'boolean') return value ? '是' : '否'
  return String(value)
}

// 刪除設備；被其他紀錄參照時把後端列出的參照者顯示出來。
function confirmDelete() {
  dialog.warning({
    title: '刪除設備',
    content: `確定刪除「${device.value?.name}」？其網卡與 IP 配置會一併刪除。`,
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      try {
        await unwrap(api.DELETE('/api/devices/{device_id}', { params: { path: { device_id: props.id } } }))
      } catch (e) {
        if (!(e instanceof ApiError)) throw e
        message.error(e.message, { duration: 6000 })
        return
      }
      message.success('已刪除')
      router.push('/devices')
    },
  })
}

function deleteInterface(target: InterfaceOut) {
  dialog.warning({
    title: '刪除網卡',
    content: `確定刪除網卡${target.label ? `「${target.label}」` : ''}？其 IP 配置會一併刪除。`,
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      await unwrap(api.DELETE('/api/interfaces/{interface_id}', { params: { path: { interface_id: target.id } } }))
      await load()
    },
  })
}

function deleteAssignment(target: Assignment) {
  dialog.warning({
    title: '刪除 IP',
    content: `確定刪除 ${target.ip}？`,
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      await unwrap(api.DELETE('/api/ip-assignments/{assignment_id}', { params: { path: { assignment_id: target.id } } }))
      await load()
    },
  })
}
</script>

<template>
  <NSkeleton v-if="!device" text :repeat="8" />
  <div v-else class="stack">
    <nav v-if="device.parent_chain.length" class="crumbs muted" aria-label="安裝位置">
      <template v-for="p in device.parent_chain" :key="p.id">
        <RouterLink :to="`/devices/${p.id}`">{{ p.name }}</RouterLink>
        <span aria-hidden="true">›</span>
      </template>
      <span>{{ device.name }}</span>
    </nav>
    <div class="page-head">
      <div>
        <h1 class="page-title">{{ device.name }}</h1>
        <div class="muted subtitle">
          {{ device.category_name }}／{{ device.type_name }}
          <NTag size="small" :type="device.status === 'active' ? 'success' : 'default'" :bordered="false">{{ STATUS_LABELS[device.status] }}</NTag>
          <PresenceBadge :state="device.online_status" data-testid="device-presence" />
          <span v-if="device.last_seen_at">最後上線 {{ formatDateTime(device.last_seen_at) }}</span>
        </div>
      </div>
      <div class="head-actions">
        <NButton @click="router.push(`/devices/${device.id}/edit`)">編輯</NButton>
        <NButton type="error" ghost @click="confirmDelete">刪除</NButton>
      </div>
    </div>

    <div v-if="device.missing.length" class="missing" role="note">
      待補資料：{{ device.missing.map((m) => MISSING_LABELS[m]).join('、') }}
    </div>

    <section class="panel" aria-labelledby="net-title">
      <div class="section-head">
        <h2 id="net-title" class="section-title">網卡與 IP</h2>
        <NButton size="small" @click="interfaceDialog = { show: true, target: null }">新增網卡</NButton>
      </div>
      <p v-if="device.interfaces.length === 0" class="muted">尚未登記網卡。硬碟、UPS 等沒有網路的設備可以不填。</p>
      <ul class="nics">
        <li v-for="nic in device.interfaces" :key="nic.id" class="nic" data-testid="interface">
          <div class="nic-head">
            <strong>{{ nic.label || '網卡' }}</strong>
            <span class="muted">{{ CONNECTION_LABELS[nic.connection_type] }}</span>
            <AddressTape v-if="nic.mac" :value="nic.mac" :private="nic.is_private_mac" :title="nic.is_private_mac ? '私人隨機 MAC' : undefined" />
            <span v-else class="muted">MAC 未填</span>
            <PresenceBadge v-if="nic.mac" :state="nic.presence" />
            <span class="spacer" />
            <NButton size="tiny" quaternary @click="interfaceDialog = { show: true, target: nic }">編輯</NButton>
            <NButton size="tiny" quaternary type="error" @click="deleteInterface(nic)">刪除</NButton>
          </div>
          <p v-if="nic.is_private_mac" class="warn">私人隨機 MAC：請到裝置 Wi-Fi 設定改用固定 MAC，否則 DHCP 保留會失效。</p>
          <p v-if="nic.connected_to" class="muted wire">
            接到 <RouterLink :to="`/devices/${nic.connected_to.id}`">{{ nic.connected_to.name }}</RouterLink>
            <template v-if="nic.port">（{{ nic.port }}）</template>
          </p>
          <ul class="ips">
            <li v-for="a in nic.ip_assignments" :key="a.id">
              <AddressTape :value="a.ip" />
              <span class="muted">{{ IP_KIND_LABELS[a.kind] }}，{{ a.network_name }}{{ a.zone_name ? `／${a.zone_name}` : '' }}</span>
              <span v-if="a.zone_warning" class="warn" data-testid="zone-warning">{{ a.zone_warning }}</span>
              <span v-if="a.anomaly" class="warn danger" data-testid="ip-anomaly">實際使用 {{ a.observed_ip }}，保留未生效</span>
              <span class="spacer" />
              <NButton size="tiny" quaternary @click="ipDialog = { show: true, interfaceId: nic.id, target: a }">編輯</NButton>
              <NButton size="tiny" quaternary type="error" @click="deleteAssignment(a)">刪除</NButton>
            </li>
          </ul>
          <NButton size="tiny" dashed @click="ipDialog = { show: true, interfaceId: nic.id, target: null }">新增 IP</NButton>
        </li>
      </ul>
    </section>

    <section class="panel" aria-labelledby="info-title">
      <h2 id="info-title" class="section-title">基本資料</h2>
      <dl class="facts">
        <div><dt>型號</dt><dd>{{ device.model ?? '—' }}</dd></div>
        <div><dt>序號</dt><dd>{{ device.serial_number ?? '—' }}</dd></div>
        <div><dt>位置</dt><dd>{{ device.location ?? '—' }}</dd></div>
        <div><dt>資料可信度</dt><dd>{{ CONFIDENCE_LABELS[device.confidence] }}</dd></div>
        <div><dt>購買日</dt><dd>{{ formatPurchaseDate(device.purchase_date, device.purchase_date_precision) }}</dd></div>
        <div><dt>購買來源</dt><dd>{{ device.purchase_source ?? '—' }}</dd></div>
        <div><dt>價格</dt><dd>{{ device.price ?? '—' }}</dd></div>
        <div><dt>保固到期</dt><dd>{{ device.warranty_expires_on ?? '—' }}</dd></div>
        <div><dt>供電來源</dt><dd><RouterLink v-if="device.power_source" :to="`/devices/${device.power_source.id}`">{{ device.power_source.name }}</RouterLink><template v-else>—</template></dd></div>
        <div v-for="attr in definedAttributes" :key="attr.label"><dt>{{ attr.label }}</dt><dd>{{ attr.value }}</dd></div>
      </dl>
      <template v-if="otherAttributes.length">
        <h3 class="sub-title">其他屬性</h3>
        <dl class="facts">
          <div v-for="attr in otherAttributes" :key="attr.label"><dt>{{ attr.label }}</dt><dd>{{ attr.value }}</dd></div>
        </dl>
      </template>
      <p v-if="device.notes" class="notes">{{ device.notes }}</p>
    </section>

    <section v-if="device.children.length" class="panel" aria-labelledby="children-title">
      <h2 id="children-title" class="section-title">安裝於此的設備</h2>
      <ul class="plain" data-testid="children">
        <li v-for="c in device.children" :key="c.id">
          <RouterLink :to="`/devices/${c.id}`">{{ c.name }}</RouterLink>
          <span class="muted">{{ c.type_name }}</span>
        </li>
      </ul>
    </section>

    <section v-if="device.renewals.length" class="panel" aria-labelledby="renewals-title">
      <h2 id="renewals-title" class="section-title">到期項目</h2>
      <ul class="plain">
        <li v-for="r in device.renewals" :key="r.id">
          <RouterLink to="/renewals">{{ r.name }}</RouterLink>
          <span class="muted">{{ RENEWAL_KIND_LABELS[r.kind] }}，{{ r.due_date }} 到期</span>
        </li>
      </ul>
    </section>

    <section v-if="device.powered_devices.length" class="panel" aria-labelledby="power-title">
      <h2 id="power-title" class="section-title">接在這台的設備</h2>
      <ul class="plain">
        <li v-for="p in device.powered_devices" :key="p.id">
          <RouterLink :to="`/devices/${p.id}`">{{ p.name }}</RouterLink>
        </li>
      </ul>
    </section>

    <InterfaceDialog v-model:show="interfaceDialog.show" :device-id="device.id" :interface="interfaceDialog.target" :devices="devices" @saved="load" />
    <IpAssignmentDialog v-model:show="ipDialog.show" :interface-id="ipDialog.interfaceId" :type-id="device.type_id" :assignment="ipDialog.target" @saved="load" />
  </div>
</template>

<style scoped>
.crumbs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 0.9rem;
}

.subtitle {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 4px;
}

.head-actions {
  display: flex;
  gap: 8px;
}

.missing {
  background: var(--amber-soft);
  color: #7a4f0e;
  border-radius: 6px;
  padding: 10px 14px;
}

.section-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
}

.nics {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.nic {
  border: 1px solid var(--line);
  border-radius: 6px;
  padding: 10px 12px;
}

.nic-head,
.ips li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
}

.spacer {
  flex: 1;
}

.ips {
  list-style: none;
  margin: 8px 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.warn {
  color: #7a4f0e;
  background: var(--amber-soft);
  border-radius: 4px;
  padding: 1px 6px;
  font-size: 0.88rem;
  margin: 6px 0 0;
}

.warn.danger {
  color: var(--danger);
  background: #fbeceb;
  margin: 0;
}

.wire {
  margin: 6px 0 0;
  font-size: 0.9rem;
}

.facts {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 10px 20px;
  margin: 0;
}

.facts dt {
  font-size: 0.82rem;
  color: var(--ink-soft);
}

.facts dd {
  margin: 0;
}

.sub-title {
  font-size: 0.95rem;
  margin: 16px 0 8px;
}

.notes {
  white-space: pre-wrap;
  margin: 16px 0 0;
  padding-top: 12px;
  border-top: 1px solid var(--line);
}

.plain {
  list-style: none;
  margin: 0;
  padding: 0;
}

.plain li {
  display: flex;
  gap: 10px;
  padding: 6px 0;
}
</style>
