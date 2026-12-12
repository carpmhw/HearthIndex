<script setup lang="ts">
import { ContrastOutline, MoonOutline, SunnyOutline } from '@vicons/ionicons5'
import { NIcon } from 'naive-ui'
import { preferences, type Appearance } from '../preferences'

// 三段式外觀切換（淺色／跟隨系統／深色），用於展開的側欄與手機抽屜；收合側欄改用單一循環按鈕。
// tone 決定配色：側欄用導覽色（nav），抽屜是一般面板（panel）。
defineProps<{ tone: 'nav' | 'panel' }>()

const OPTIONS: { value: Appearance; label: string; icon: typeof SunnyOutline }[] = [
  { value: 'light', label: '淺色', icon: SunnyOutline },
  { value: 'system', label: '跟隨系統', icon: ContrastOutline },
  { value: 'dark', label: '深色', icon: MoonOutline },
]
</script>

<template>
  <div class="switch" :class="`tone-${tone}`" role="group" aria-label="外觀">
    <button
      v-for="o in OPTIONS"
      :key="o.value"
      type="button"
      class="option"
      :aria-label="o.label"
      :aria-pressed="preferences.appearance.value === o.value"
      :title="o.label"
      @click="preferences.setAppearance(o.value)"
    >
      <NIcon :component="o.icon" :size="16" />
    </button>
  </div>
</template>

<style scoped>
.switch {
  display: inline-flex;
  border-radius: 6px;
  padding: 2px;
  gap: 2px;
}

.option {
  display: grid;
  place-items: center;
  width: 32px;
  height: 26px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  cursor: pointer;
}

.tone-nav {
  background: var(--nav-hover);
}

.tone-nav .option {
  color: var(--nav-ink-soft);
}

.tone-nav .option[aria-pressed='true'] {
  background: var(--nav-active);
  color: var(--nav-active-ink);
}

.tone-panel {
  background: var(--surface-muted);
  border: 1px solid var(--line);
}

.tone-panel .option {
  color: var(--ink-soft);
}

/* 抽屜只在手機出現，三個選項放大到 44×44 觸控區 */
.tone-panel .option {
  width: 44px;
  height: 44px;
}

.tone-panel .option[aria-pressed='true'] {
  background: var(--panel);
  color: var(--primary);
}
</style>
