<script setup lang="ts">
import { NConfigProvider, NDialogProvider, NMessageProvider, darkTheme, dateZhTW, zhTW, type GlobalThemeOverrides } from 'naive-ui'
import { computed } from 'vue'
import { preferences } from './preferences'

const fontFamily = "'Noto Sans TC', 'PingFang TC', 'Microsoft JhengHei', system-ui, sans-serif"
const shared = { borderRadius: '6px', fontFamily, fontSize: '15px', fontSizeMedium: '15px' }

// Naive UI 元件不讀 CSS 變數，因此淺／深兩組覆寫值手動對齊 style.css 的 token。
const lightOverrides: GlobalThemeOverrides = {
  common: {
    ...shared,
    primaryColor: '#2b5f9e',
    primaryColorHover: '#3a71b3',
    primaryColorPressed: '#214c80',
    primaryColorSuppl: '#3a71b3',
    warningColor: '#b7791f',
    errorColor: '#b4332c',
    textColorBase: '#1d2433',
    borderColor: '#d9dee7',
  },
}

const darkOverrides: GlobalThemeOverrides = {
  common: {
    ...shared,
    primaryColor: '#6ea2e0',
    primaryColorHover: '#8ab6ea',
    primaryColorPressed: '#5289cc',
    primaryColorSuppl: '#8ab6ea',
    warningColor: '#e0a84a',
    errorColor: '#f0766c',
    textColorBase: '#e3e8ef',
    borderColor: '#2c3746',
    bodyColor: '#141a23',
    cardColor: '#1c2430',
    modalColor: '#1c2430',
    popoverColor: '#232d3b',
    inputColor: '#19202a',
    tableColor: '#1c2430',
    tableHeaderColor: '#19202a',
  },
  // 深色下主色較亮，白字對比只有 2.7:1，改用深色字（6.8:1）以符合 WCAG AA。
  Button: {
    textColorPrimary: '#0f1620',
    textColorHoverPrimary: '#0f1620',
    textColorPressedPrimary: '#0f1620',
    textColorFocusPrimary: '#0f1620',
    textColorDisabledPrimary: '#0f1620',
  },
  Radio: {
    buttonTextColorActive: '#0f1620',
  },
}

const isDark = computed(() => preferences.resolved.value === 'dark')
</script>

<template>
  <NConfigProvider
    :locale="zhTW"
    :date-locale="dateZhTW"
    :theme="isDark ? darkTheme : null"
    :theme-overrides="isDark ? darkOverrides : lightOverrides"
  >
    <NMessageProvider>
      <NDialogProvider>
        <RouterView />
      </NDialogProvider>
    </NMessageProvider>
  </NConfigProvider>
</template>
