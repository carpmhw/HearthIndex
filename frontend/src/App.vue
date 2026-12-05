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

// 深色值對齊 style.css 的 Palette 7。主色拆兩種用途：primaryColor 也會被 Naive 當成文字色
// （下拉已選項目、日期、外框按鈕），因此用 link 色 #5fd1f7（卡片上 7.3:1）；
// 實心主要按鈕才用 palette 的 accent #008cb5，accent 當文字只有 3.3:1，配黑字則有 5.4:1 以上。
const darkOverrides: GlobalThemeOverrides = {
  common: {
    ...shared,
    primaryColor: '#5fd1f7',
    primaryColorHover: '#84dfff',
    primaryColorPressed: '#49bde3',
    primaryColorSuppl: '#84dfff',
    warningColor: '#ffb83c',
    errorColor: '#ff6f6b',
    textColorBase: '#cfddf0',
    borderColor: '#3f435a',
    bodyColor: '#1f2237',
    cardColor: '#2e3144',
    modalColor: '#2e3144',
    popoverColor: '#353749',
    inputColor: '#272a3e',
    tableColor: '#2e3144',
    tableHeaderColor: '#272a3e',
  },
  Button: {
    colorPrimary: '#008cb5',
    colorHoverPrimary: '#239ac4',
    colorPressedPrimary: '#058eb7',
    colorFocusPrimary: '#239ac4',
    colorDisabledPrimary: '#008cb5',
    borderPrimary: '1px solid #008cb5',
    borderHoverPrimary: '1px solid #239ac4',
    borderPressedPrimary: '1px solid #058eb7',
    borderFocusPrimary: '1px solid #239ac4',
    borderDisabledPrimary: '1px solid #008cb5',
    textColorPrimary: '#000000',
    textColorHoverPrimary: '#000000',
    textColorPressedPrimary: '#000000',
    textColorFocusPrimary: '#000000',
    textColorDisabledPrimary: '#000000',
  },
  // 選取中的按鈕式單選以 primaryColor（#5fd1f7）為底，黑字 12:1。
  Radio: {
    buttonTextColorActive: '#000000',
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
