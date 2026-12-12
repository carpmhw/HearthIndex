<script setup lang="ts">
import DeviceIcon from './DeviceIcon.vue'
import { DEVICE_ICONS, DEVICE_ICON_KEYS, type DeviceIconKey } from '../utils/deviceIcons'

// 圖示選擇器：格狀按鈕，每格圖示＋名稱，用一般 button 讓 Tab／Enter 就能操作。
// followIcon 有值時在最前面多一格「跟隨類型」（設備表單用），選它代表 modelValue 為 null。
const props = defineProps<{ followIcon?: DeviceIconKey }>()
const model = defineModel<DeviceIconKey | null>({ required: true })
</script>

<template>
  <div class="icon-picker" role="radiogroup" aria-label="圖示">
    <button
      v-if="props.followIcon"
      type="button"
      class="choice"
      role="radio"
      :aria-checked="model === null"
      :class="{ selected: model === null }"
      data-icon-choice="follow"
      @click="model = null"
    >
      <DeviceIcon :icon="props.followIcon" :size="22" />
      <span>跟隨類型</span>
    </button>
    <button
      v-for="key in DEVICE_ICON_KEYS"
      :key="key"
      type="button"
      class="choice"
      role="radio"
      :aria-checked="model === key"
      :class="{ selected: model === key }"
      :data-icon-choice="key"
      @click="model = key"
    >
      <DeviceIcon :icon="key" :size="22" />
      <span>{{ DEVICE_ICONS[key].label }}</span>
    </button>
  </div>
</template>

<style scoped>
.icon-picker {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(88px, 1fr));
  gap: 6px;
  width: 100%;
}

.choice {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: 8px 4px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--panel);
  color: var(--ink);
  font: inherit;
  font-size: var(--text-aux);
  line-height: 1.3;
  text-align: center;
  cursor: pointer;
}

.choice:hover {
  border-color: var(--primary);
}

.choice.selected {
  border-color: var(--primary);
  background: var(--accent-wash);
  box-shadow: inset 0 0 0 1px var(--primary);
}
</style>
