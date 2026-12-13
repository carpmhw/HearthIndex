// 複製文字到剪貼簿。管理介面通常以內網 http 開啟，非安全來源沒有 navigator.clipboard，
// 改用暫時的 textarea 與 execCommand 後備；兩者都失敗時回傳 false，由呼叫端提示手動複製。
export async function copyText(text: string): Promise<boolean> {
  if (window.isSecureContext && navigator.clipboard) {
    try {
      await navigator.clipboard.writeText(text)
      return true
    } catch {
      // 權限被拒時改走後備做法
    }
  }
  const area = document.createElement('textarea')
  area.value = text
  area.setAttribute('readonly', '')
  area.style.position = 'fixed'
  area.style.opacity = '0'
  document.body.appendChild(area)
  area.select()
  const ok = document.execCommand('copy')
  area.remove()
  return ok
}
