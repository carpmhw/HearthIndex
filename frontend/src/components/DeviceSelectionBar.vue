<script setup lang="ts">
import { NButton, NCheckbox } from 'naive-ui'
import { ref } from 'vue'

// 設備清單的選取狀態與批次操作入口。選取內容由清單頁持有，這裡只顯示數量並回報操作；
// 沒有選取時停用操作而不是隱藏，避免勾選第一台時整份清單往下跳。
defineProps<{ count: number; total: number }>()
const emit = defineEmits<{ all: [checked: boolean]; clear: []; download: []; batch: [] }>()
const all = ref<{ focus(): void } | null>(null)

// 批次更新後三個按鈕都已停用，讓清單頁把焦點交給仍可操作的全選
defineExpose({ focus: () => all.value?.focus() })
</script>

<template>
  <div class="bar" role="group" aria-label="設備選取與批次操作" data-testid="selection-bar">
    <div class="state">
      <NCheckbox ref="all" class="all" :checked="count > 0 && count === total" :indeterminate="count > 0 && count < total" @update:checked="emit('all', $event)">
        全選目前結果
      </NCheckbox>
      <span class="count" role="status">已選 {{ count }}／{{ total }} 台</span>
    </div>
    <div class="actions">
      <NButton quaternary :disabled="count === 0" @click="emit('clear')">清空選取</NButton>
      <NButton :disabled="count === 0" @click="emit('download')">下載所選 CSV</NButton>
      <NButton :disabled="count === 0" @click="emit('batch')">批次更新</NButton>
    </div>
  </div>
</template>

<style scoped>
.bar,
.state,
.actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
}

.bar {
  justify-content: space-between;
}

.count {
  color: var(--ink-soft);
  font-size: var(--text-sm);
  font-variant-numeric: tabular-nums;
}

@media (max-width: 767px) {
  .state {
    width: 100%;
    justify-content: space-between;
  }

  .all {
    min-height: 44px;
    align-items: center;
  }

  .actions {
    width: 100%;
    gap: 8px;
  }

  .actions > * {
    flex: 1 1 auto;
    padding: 0 8px;
  }
}
</style>
