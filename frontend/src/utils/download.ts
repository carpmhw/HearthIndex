// 把瀏覽器內產生的內容存成檔案；不經過後端，內容只留在使用者的電腦上。
export function download(blob: Blob, name: string): void {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.click()
  // 下載開始後釋放本機物件網址
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
