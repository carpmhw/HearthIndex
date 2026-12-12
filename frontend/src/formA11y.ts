// 表單與篩選控制項的可存取名稱與錯誤關聯。
// Naive UI 的 NFormItem 標籤沒有 for、NSelect 的可聚焦節點不接受外部 aria 屬性、驗證錯誤也沒有關聯到欄位，
// 填值後提示消失就無法辨識欄位用途。這裡以單一 MutationObserver 監看整個 body（對話框會被移到 body 底下），
// DOM 變動後補上：
// - NFormItem 內的控制項以 aria-labelledby 指向標籤文字（不含必填星號）；按鈕式單選群組標成 radiogroup。
// - 欄位驗證失敗時加 aria-invalid，並以 aria-describedby 指向錯誤訊息；恢復後移除。
// - 不在 NFormItem 內的控制項，在元件上寫 data-control-label="名稱"，名稱會放到實際可聚焦的節點。
// 已有 aria-label 的控制項（例如透過 input-props 指定）不覆寫。

// 實際接受輸入或焦點的節點：一般輸入（含可搜尋選單的輸入框）、文字區、開關，以及選單的選取區本身。
// 只取選取區（單選 label、多選 tags），不取其中的標籤刪除鈕等內部按鈕，以免覆寫它們自己的名稱。
const CONTROLS =
  'input:not([type="hidden"]):not([type="radio"]):not([type="checkbox"]):not([type="file"]), textarea, [role="switch"], .n-base-selection-label[tabindex], .n-base-selection-tags[tabindex]'

let seq = 0

// 取得元素 id，沒有就配一個；只用在本模組建立的關聯
function idOf(el: HTMLElement, prefix: string): string {
  if (!el.id) el.id = `${prefix}-${++seq}`
  return el.id
}

// 掃描一次並補上名稱與錯誤關聯；重複執行結果相同
function apply(root: HTMLElement) {
  for (const host of root.querySelectorAll<HTMLElement>('[data-control-label]')) {
    const name = host.dataset.controlLabel!
    const targets = host.matches(CONTROLS) ? [host] : [...host.querySelectorAll<HTMLElement>(CONTROLS)]
    for (const control of targets) control.setAttribute('aria-label', name)
  }

  for (const item of root.querySelectorAll<HTMLElement>('.n-form-item')) {
    const label = item.querySelector<HTMLElement>(':scope > .n-form-item-label')
    const blank = item.querySelector<HTMLElement>(':scope > .n-form-item-blank')
    if (!label || !blank) continue
    const labelId = idOf(label.querySelector<HTMLElement>('.n-form-item-label__text') ?? label, 'field-label')
    const feedback = item.querySelector<HTMLElement>(':scope > .n-form-item-feedback-wrapper')
    const invalid = blank.classList.contains('n-form-item-blank--error') && feedback !== null

    for (const control of blank.querySelectorAll<HTMLElement>(CONTROLS)) {
      if (!control.hasAttribute('aria-label')) control.setAttribute('aria-labelledby', labelId)
      if (invalid) {
        control.setAttribute('aria-invalid', 'true')
        control.setAttribute('aria-describedby', idOf(feedback, 'field-error'))
      } else if (control.getAttribute('aria-invalid') === 'true') {
        control.removeAttribute('aria-invalid')
        control.removeAttribute('aria-describedby')
      }
    }
    for (const group of blank.querySelectorAll<HTMLElement>('.n-radio-group')) {
      group.setAttribute('role', 'radiogroup')
      group.setAttribute('aria-labelledby', labelId)
    }
  }
}

// 啟動監看；只監看節點增減與 class（驗證狀態以 class 呈現），本模組寫入的 aria／id 不會再觸發掃描。
// 同一個畫格內的多次變動合併成一次掃描。
export function installFormA11y(root: HTMLElement): void {
  let pending = false
  const observer = new MutationObserver(() => {
    if (pending) return
    pending = true
    requestAnimationFrame(() => {
      pending = false
      apply(root)
    })
  })
  observer.observe(root, { subtree: true, childList: true, attributes: true, attributeFilter: ['class'] })
  apply(root)
}
