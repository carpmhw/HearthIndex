<script setup lang="ts">
import { ChevronBackOutline, ChevronForwardOutline } from '@vicons/ionicons5'
import { NButton, NIcon } from 'naive-ui'
import { computed } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { deviceListSession } from '../deviceListSession'

// 設備詳情與編輯頁頂端的導覽：回到清單（清單自行還原篩選）與在清單結果中的位置。
// 上一台／下一台只在詳情頁顯示；編輯頁若可不儲存就切換，容易遺失修改，逐台編輯改用「儲存並編輯下一台」。
const props = defineProps<{ deviceId: number; showSteps?: boolean }>()
const router = useRouter()

// 每次換設備都重新讀取，sessionStorage 是唯一來源
const position = computed(() => deviceListSession.neighbors(props.deviceId))
</script>

<template>
  <nav class="sequence-nav" aria-label="設備清單導覽" data-testid="sequence-nav">
    <RouterLink to="/devices" class="back">
      <NIcon :component="ChevronBackOutline" />
      回到清單
    </RouterLink>
    <template v-if="position">
      <span class="muted" data-testid="sequence-position">第 {{ position.index }}／{{ position.total }} 台</span>
      <div v-if="showSteps" class="steps">
        <NButton size="small" :disabled="position.prev === null" @click="router.push(`/devices/${position.prev}`)">
          <template #icon><NIcon :component="ChevronBackOutline" /></template>
          上一台
        </NButton>
        <NButton size="small" icon-placement="right" :disabled="position.next === null" @click="router.push(`/devices/${position.next}`)">
          <template #icon><NIcon :component="ChevronForwardOutline" /></template>
          下一台
        </NButton>
      </div>
    </template>
  </nav>
</template>

<style scoped>
.sequence-nav {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 16px;
  margin-bottom: 8px;
}

.back {
  display: inline-flex;
  align-items: center;
  gap: 2px;
}

.steps {
  display: flex;
  gap: 6px;
  margin-left: auto;
}
</style>
