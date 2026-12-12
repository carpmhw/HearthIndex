<script setup lang="ts">
// 表單分組：以標題命名的區域（region）。collapsible 時標題變成可展開／收合的按鈕，
// 內容以 v-show 隱藏而不卸載，欄位值與驗證狀態都保留；隱藏時內容不在焦點順序內。
// 展開狀態由父層持有，儲存失敗時父層可以直接展開錯誤所在的分組。
const props = defineProps<{ id: string; title: string; collapsible?: boolean; open?: boolean }>()
const emit = defineEmits<{ toggle: [] }>()
</script>

<template>
  <section class="form-group" :aria-labelledby="`${props.id}-title`">
    <h2 :id="`${props.id}-title`" class="section-title group-title">
      <button
        v-if="props.collapsible"
        type="button"
        class="group-toggle"
        :aria-expanded="props.open"
        :aria-controls="`${props.id}-body`"
        @click="emit('toggle')"
      >
        <span>{{ props.title }}</span>
        <span class="chevron" aria-hidden="true">{{ props.open ? '收合' : '展開' }}</span>
      </button>
      <template v-else>{{ props.title }}</template>
    </h2>
    <div v-show="!props.collapsible || props.open" :id="`${props.id}-body`">
      <slot />
    </div>
  </section>
</template>

<style scoped>
.form-group + .form-group {
  margin-top: 16px;
  padding-top: 16px;
  border-top: 1px solid var(--line);
}

.group-title {
  margin-bottom: 12px;
}

/* 標題按鈕撐滿整列，至少 44px 高，手機好點 */
.group-toggle {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  min-height: 44px;
  padding: 0;
  border: 0;
  background: none;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.chevron {
  color: var(--primary);
  font-size: var(--text-aux);
  font-weight: 400;
}
</style>
