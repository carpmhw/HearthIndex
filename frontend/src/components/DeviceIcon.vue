<script setup lang="ts">
import { computed } from 'vue'
import { DEVICE_ICONS, type DeviceIconKey } from '../utils/deviceIcons'

// 設備圖示：顏色跟隨文字（currentColor），深淺色都不需另設 token。
// 旁邊一定有設備名稱或類型文字，所以對螢幕閱讀器隱藏，只用 title 提示圖示名稱。
const props = withDefaults(defineProps<{ icon: DeviceIconKey; size?: number }>(), { size: 18 })
const entry = computed(() => DEVICE_ICONS[props.icon])
</script>

<template>
  <span class="device-icon" :title="entry.label" :data-icon="icon" aria-hidden="true">
    <component :is="entry.component" :size="size" :stroke="1.75" />
  </span>
</template>

<style scoped>
.device-icon {
  display: inline-flex;
  flex: none;
  align-items: center;
  vertical-align: -0.2em;
  opacity: 0.85;
}
</style>
