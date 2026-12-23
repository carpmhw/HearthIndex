import { describe, expect, it } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import DeviceSelectionBar from './DeviceSelectionBar.vue'

// 依按鈕文字回傳是否停用
async function buttons(count: number, total: number): Promise<Record<string, boolean>> {
  const html = await renderToString(createSSRApp(DeviceSelectionBar, { count, total }))
  return Object.fromEntries([...html.matchAll(/<button([^>]*)>(.*?)<\/button>/gs)].map(([, attrs, body]) => [body.replace(/<[^>]*>/g, '').trim(), /\sdisabled/.test(attrs)]))
}

describe('DeviceSelectionBar', () => {
  it('沒有選取時，清空、下載與批次更新都停用', async () => {
    expect(await buttons(0, 3)).toEqual({ 清空選取: true, '下載所選 CSV': true, 批次更新: true })
  })

  it('選取任一台後可以操作', async () => {
    expect(await buttons(1, 3)).toEqual({ 清空選取: false, '下載所選 CSV': false, 批次更新: false })
  })
})
