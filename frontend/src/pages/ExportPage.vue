<template>
  <div class="stack">
    <div class="page-head">
      <h1 class="page-title">匯出備份</h1>
    </div>
    <p class="muted">匯出系統內的全部資料，作為備份或搬到其他工具。帳號與密碼不會包含在檔案中。</p>
    <div class="options">
      <a class="panel option" href="/api/export/json" download data-testid="export-json">
        <h2 class="section-title">JSON</h2>
        <p class="muted">單一檔案，保留完整結構，適合備份與日後還原。</p>
      </a>
      <a class="panel option" href="/api/export/csv" download data-testid="export-csv">
        <h2 class="section-title">CSV（zip）</h2>
        <p class="muted">每個資料表一個 CSV，可用 Excel 直接開啟。</p>
      </a>
      <a class="panel option" href="/api/export/attachments" download data-testid="export-attachments">
        <h2 class="section-title">全部附件（zip）</h2>
        <p class="muted">發票、保卡照片等附件，依設備分資料夾。JSON／CSV 只含附件清單，不含檔案本身。</p>
      </a>
    </div>
  </div>
</template>

<style scoped>
.options {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 16px;
}

.option {
  color: inherit;
  transition: border-color 0.15s ease;
}

.option:hover {
  text-decoration: none;
  border-color: var(--primary);
}

.option p {
  margin: 0;
}
</style>
