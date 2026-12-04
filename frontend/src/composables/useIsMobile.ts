import { onBeforeUnmount, ref } from 'vue'

const QUERY = '(max-width: 767px)'

// 以 matchMedia 追蹤是否為窄螢幕，讓表格與卡片版型切換；只在需要切換元件結構時使用，純樣式差異交給 CSS。
export function useIsMobile() {
  const media = window.matchMedia(QUERY)
  const isMobile = ref(media.matches)
  const update = (event: MediaQueryListEvent) => {
    isMobile.value = event.matches
  }
  media.addEventListener('change', update)
  onBeforeUnmount(() => media.removeEventListener('change', update))
  return isMobile
}
