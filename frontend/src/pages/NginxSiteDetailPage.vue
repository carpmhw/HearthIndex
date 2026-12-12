<script setup lang="ts">
import { ChevronBackOutline } from '@vicons/ionicons5'
import { NButton, NIcon, NSkeleton, useDialog, useMessage } from 'naive-ui'
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import NginxSiteDialog from '../components/NginxSiteDialog.vue'
import SnapshotPanel from '../components/SnapshotPanel.vue'
import { SSL_LABELS, formatDateTime } from '../utils/format'

const props = defineProps<{ id: number }>()
const router = useRouter()
const message = useMessage()
const dialog = useDialog()
const site = ref<Schemas['NginxSiteOut'] | null>(null)
const devices = ref<Schemas['DeviceOut'][]>([])
const services = ref<Schemas['ServiceOut'][]>([])
const editing = ref(false)

// 重新載入站台（快照存檔後更新修改時間）。
async function load() {
  site.value = await unwrap(api.GET('/api/nginx-sites/{site_id}', { params: { path: { site_id: props.id } } }))
}

onMounted(async () => {
  await load()
  const [d, s] = await Promise.all([unwrap(api.GET('/api/devices')), unwrap(api.GET('/api/services'))])
  devices.value = d
  services.value = s
})

function remove() {
  dialog.warning({
    title: '刪除站台',
    content: `確定刪除「${site.value?.server_name}」與其所有設定版本？`,
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      try {
        await unwrap(api.DELETE('/api/nginx-sites/{site_id}', { params: { path: { site_id: props.id } } }))
      } catch (e) {
        if (!(e instanceof ApiError)) throw e
        message.error(e.message, { duration: 6000 })
        return
      }
      router.push('/nginx-sites')
    },
  })
}
</script>

<template>
  <!-- 回到清單的目的地固定，不依賴瀏覽紀錄；從服務、書籤或其他頁進入都回到同一份清單，載入中也可使用 -->
  <div class="stack">
    <RouterLink to="/nginx-sites" class="back">
      <NIcon :component="ChevronBackOutline" />
      回到清單
    </RouterLink>
    <NSkeleton v-if="!site" text :repeat="6" />
    <template v-else>
      <div class="page-head">
        <div>
          <h1 class="page-title">{{ site.server_name }}:{{ site.listen_port }}</h1>
          <div class="muted">Nginx 站台<template v-if="site.modified_at">，設定修改於 {{ formatDateTime(site.modified_at) }}</template></div>
        </div>
        <div class="actions">
          <NButton @click="editing = true">編輯</NButton>
          <NButton type="error" ghost @click="remove">刪除</NButton>
        </div>
      </div>
      <section class="panel">
        <dl class="facts">
          <div><dt>執行主機</dt><dd><RouterLink :to="`/devices/${site.host.id}`">{{ site.host.name }}</RouterLink></dd></div>
          <div><dt>upstream 服務</dt><dd><RouterLink v-if="site.upstream" :to="`/services/${site.upstream.id}`">{{ site.upstream.name }}</RouterLink><template v-else>未設定</template></dd></div>
          <div><dt>SSL 憑證來源</dt><dd>{{ SSL_LABELS[site.ssl_source] }}</dd></div>
          <div><dt>設定檔路徑</dt><dd class="mono">{{ site.config_path ?? '—' }}</dd></div>
        </dl>
        <p v-if="site.notes" class="notes">{{ site.notes }}</p>
      </section>
      <SnapshotPanel owner="nginx" :owner-id="site.id" @saved="load" />
      <NginxSiteDialog v-model:show="editing" :site="site" :devices="devices" :services="services" @saved="(s) => (site = s)" />
    </template>
  </div>
</template>

<style scoped>
.back {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  align-self: flex-start;
}

.actions {
  display: flex;
  gap: 8px;
}

.facts {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 12px 24px;
  margin: 0;
}

.facts dt {
  font-size: var(--text-aux);
  color: var(--ink-soft);
}

.facts dd {
  margin: 0;
  word-break: break-all;
}

.mono {
  font-family: var(--font-mono);
  font-size: var(--text-aux);
}

.notes {
  white-space: pre-wrap;
  margin: 16px 0 0;
}
</style>
