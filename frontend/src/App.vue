<script setup lang="ts">
import { NConfigProvider, NDialogProvider, NMessageProvider, dateZhTW, zhTW, type GlobalThemeOverrides } from 'naive-ui'

const fontFamily = "'Noto Sans TC', 'PingFang TC', 'Microsoft JhengHei', system-ui, sans-serif"

// Naive UI 主題對齊 style.css 的 token，讓元件與自訂樣式是同一套顏色。
const themeOverrides: GlobalThemeOverrides = {
  common: {
    primaryColor: '#2b5f9e',
    primaryColorHover: '#3a71b3',
    primaryColorPressed: '#214c80',
    primaryColorSuppl: '#3a71b3',
    warningColor: '#b7791f',
    errorColor: '#b4332c',
    textColorBase: '#1d2433',
    borderColor: '#d9dee7',
    borderRadius: '6px',
    fontFamily,
    fontSize: '15px',
    fontSizeMedium: '15px',
  },
}
</script>

<template>
  <NConfigProvider :locale="zhTW" :date-locale="dateZhTW" :theme-overrides="themeOverrides">
    <NMessageProvider>
      <NDialogProvider>
        <RouterView />
      </NDialogProvider>
    </NMessageProvider>
  </NConfigProvider>
</template>
