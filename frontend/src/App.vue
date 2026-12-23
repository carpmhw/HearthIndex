<script setup lang="ts">
import { NConfigProvider, NDialogProvider, NMessageProvider, darkTheme, dateZhTW, zhTW, type GlobalThemeOverrides } from 'naive-ui'
import { computed } from 'vue'
import { preferences } from './preferences'

const fontFamily = "'Noto Sans TC', 'PingFang TC', 'Microsoft JhengHei', system-ui, sans-serif"
const shared = { borderRadius: '6px', fontFamily, fontSize: '15px', fontSizeMedium: '15px' }
// 浮層（卡片、對話框）用面板圓角 10px，與 style.css 的 --radius-panel 一致；一般控制項沿用 6px。
const overlayRadius = { Card: { borderRadius: '10px' }, Dialog: { borderRadius: '10px' } }

// 步驟條的未到／已完成步驟預設用停用色（淺 1.78:1、深 3.47:1），改用輔助文字色，仍與目前步驟有明顯區別
function stepsSoftText(color: string): GlobalThemeOverrides['Steps'] {
  return {
    indicatorTextColorWait: color,
    indicatorBorderColorWait: color,
    headerTextColorWait: color,
    headerTextColorFinish: color,
    descriptionTextColorWait: color,
    descriptionTextColorFinish: color,
  }
}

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
    // 空值提示用輔助文字色（對齊 style.css 的 --ink-soft）；Naive 預設淺色只有 1.78:1。輸入框、選單、日期、數值欄與浮層都讀這個值
    placeholderColor: '#5a6478',
    // 控制項外框比分隔線（--line #e3e7ec）深一階，空白輸入框在白底上仍可辨認
    borderColor: '#d9dee7',
    dividerColor: '#e3e7ec',
    bodyColor: '#ffffff',
    tableHeaderColor: '#f6f8fa',
  },
  ...overlayRadius,
  // 表頭用淡底與次要文字色，懸停列只改底色（對齊 style.css 的 .data-table）
  DataTable: {
    thColor: '#f6f8fa',
    thTextColor: '#5a6478',
    thFontWeight: '600',
    tdColorHover: '#f6f8fa',
    borderColor: '#e3e7ec',
  },
  // 未勾選的方框是設備清單批次選取的主要操作，Naive 預設外框接近底色；加深到對比 3:1 以上
  Checkbox: { border: '1px solid #7d8798' },
  Steps: stepsSoftText('#5a6478'),
  // Naive 淺色標籤以狀態色直接當文字（綠 2.96:1、琥珀 3.08:1），改用各自的深色 token 讓狀態文字達 4.5:1
  Tag: {
    textColorSuccess: '#1f7a4d',
    textColorWarning: '#7a4f0e',
    textColorError: '#9a2a24',
    textColorInfo: '#2b5f9e',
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
    // 深色提示同樣對齊 --ink-soft；在輸入框底 #272a3e 上 6.6:1，Naive 預設約 3.4:1
    placeholderColor: '#a7b3c2',
    borderColor: '#3f435a',
    bodyColor: '#1f2237',
    cardColor: '#2e3144',
    modalColor: '#2e3144',
    popoverColor: '#353749',
    inputColor: '#272a3e',
    tableColor: '#2e3144',
    tableHeaderColor: '#272a3e',
    dividerColor: '#3f435a',
  },
  ...overlayRadius,
  Checkbox: { border: '1px solid #8b95a5' },
  Steps: stepsSoftText('#a7b3c2'),
  DataTable: {
    thColor: '#272a3e',
    thTextColor: '#a7b3c2',
    thFontWeight: '600',
    tdColorHover: '#272a3e',
    borderColor: '#3f435a',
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
