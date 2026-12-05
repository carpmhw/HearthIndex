<script setup lang="ts">
import { NRadioButton, NRadioGroup, NSkeleton, NSwitch } from 'naive-ui'
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { api, unwrap, type Schemas } from '../api/client'
import GraphView from '../components/GraphView.vue'

type Kind = 'hosts' | 'exposure' | 'power' | 'zones' | 'wiring'

const props = defineProps<{ kind: string }>()
const router = useRouter()
const graph = ref<Schemas['GraphOut'] | null>(null)
const includeRetired = ref(false)

const KINDS: { value: Kind; label: string; hint: string }[] = [
  { value: 'hosts', label: '主機架構', hint: '實體主機 → VM／LXC → 服務' },
  { value: 'exposure', label: '對外路徑', hint: '公開網址 → Tunnel → Nginx → 服務 → 主機' },
  { value: 'power', label: '供電', hint: 'UPS → 接在上面的設備' },
  { value: 'zones', label: '網段配置', hint: '各分區的 IP 使用量，點擊查看 IP 總覽' },
  { value: 'wiring', label: '實體接線', hint: '路由器 → 交換器／AP → 設備（含 Port）' },
]
const current = computed(() => KINDS.find((k) => k.value === props.kind) ?? KINDS[0])

// 依種類與是否顯示已淘汰設備重新載入；資料一改，重新開啟圖就是最新狀態。
async function load() {
  graph.value = null
  graph.value = await unwrap(
    api.GET('/api/graphs/{kind}', { params: { path: { kind: current.value.value }, query: { include_retired: includeRetired.value } } }),
  )
}

watch([() => props.kind, includeRetired], load, { immediate: true })

// 網段配置圖以長條呈現：依網段分組，解析節點的「已配置 / 總數」。
const zoneGroups = computed(() => {
  const groups = new Map<string, { label: string; used: number; total: number; link: string }[]>()
  for (const node of graph.value?.nodes ?? []) {
    const [used, total] = (node.sublabel ?? '0 / 0').split(' / ').map(Number)
    const list = groups.get(node.group ?? '') ?? []
    list.push({ label: node.label, used, total, link: node.link })
    groups.set(node.group ?? '', list)
  }
  return [...groups.entries()]
})
</script>

<template>
  <div class="stack">
    <div class="page-head">
      <h1 class="page-title">關聯圖</h1>
    </div>
    <div class="controls">
      <div class="kinds">
        <NRadioGroup :value="current.value" @update:value="(v: Kind) => router.push(`/graphs/${v}`)">
          <NRadioButton v-for="k in KINDS" :key="k.value" :value="k.value" :label="k.label" />
        </NRadioGroup>
      </div>
      <label v-if="current.value !== 'zones'" class="toggle"><NSwitch v-model:value="includeRetired" size="small" />顯示已淘汰／已轉出</label>
    </div>
    <p class="muted">{{ current.hint }}。由現有資料自動產生，點節點可前往詳細頁。</p>

    <NSkeleton v-if="!graph" height="420px" />
    <template v-else-if="current.value === 'zones'">
      <section v-for="[network, zones] in zoneGroups" :key="network" class="panel">
        <h2 class="section-title">{{ network }}</h2>
        <ul class="bars" data-testid="zone-bars">
          <li v-for="z in zones" :key="z.link">
            <RouterLink :to="z.link" class="bar-link">
              <span class="bar-label">{{ z.label }}</span>
              <span class="bar" role="img" :aria-label="`已配置 ${z.used}，共 ${z.total}`"><span :style="{ width: `${z.total ? (z.used / z.total) * 100 : 0}%` }" /></span>
              <span class="muted">{{ z.used }} / {{ z.total }}</span>
            </RouterLink>
          </li>
        </ul>
      </section>
      <p v-if="zoneGroups.length === 0" class="panel muted">尚未設定任何分區。</p>
    </template>
    <template v-else>
      <p v-if="graph.nodes.length === 0" class="panel muted">目前沒有可畫出的關聯。</p>
      <GraphView v-else :nodes="graph.nodes" :edges="graph.edges" />
      <section v-if="graph.unwired.length" class="panel" aria-labelledby="unwired-title">
        <h2 id="unwired-title" class="section-title">未接線紀錄</h2>
        <p class="muted small">這些設備有網卡，但還沒填「連接到」。</p>
        <div class="unwired">
          <RouterLink v-for="d in graph.unwired" :key="d.id" :to="`/devices/${d.id}`">{{ d.name }}</RouterLink>
        </div>
      </section>
    </template>
  </div>
</template>

<style scoped>
.controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}

/* 窄螢幕時五個切換按鈕放不下，改為可水平捲動而不撐寬頁面 */
.kinds {
  max-width: 100%;
  overflow-x: auto;
}

.toggle {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 0.9rem;
}

.bars {
  list-style: none;
  margin: 0;
  padding: 0;
}

.bar-link {
  display: grid;
  grid-template-columns: 180px 1fr 80px;
  align-items: center;
  gap: 12px;
  padding: 8px 0;
  color: inherit;
}

.bar-link:hover {
  text-decoration: none;
}

.bar-link:hover .bar-label {
  color: var(--primary);
}

.bar {
  height: 10px;
  background: var(--track);
  border-radius: 5px;
  overflow: hidden;
}

.bar span {
  display: block;
  height: 100%;
  background: var(--primary);
}

.small {
  font-size: 0.88rem;
}

.unwired {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 14px;
}

@media (max-width: 767px) {
  .bar-link {
    grid-template-columns: 1fr 70px;
  }

  .bar {
    grid-column: 1 / -1;
    grid-row: 2;
  }
}
</style>
