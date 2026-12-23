# AGENTS.md

HearthIndex 的專案說明。流程、代碼規範、Playwright 版本與回覆語言依全域 `AGENTS.md`，這裡只寫本專案特有的事。

## 專案是什麼

自架的家用網路與設備管理系統，取代原本的多分頁 Excel：設備與父子關係、網卡／MAC、網段分區與 IP、區網掃描、到期提醒（Telegram）、服務／Nginx／Cloudflare Tunnel 紀錄、關聯圖。只在內網使用，**只讀不寫外部系統**：不寫路由器、不呼叫 Cloudflare API。

單一容器：FastAPI 同時提供 `/api` 與建置後的 Vue SPA，SQLite 單檔，APScheduler 在程序內排程。

## 目錄

```
backend/
  app/main.py          應用工廠 create_app(settings, clock)；PROTECTED_ROUTERS 清單
  app/models.py        所有 ORM 模型（Alembic 與匯出都從 Base.metadata 取表）
  app/schemas.py       設備／網卡／IP 的輸入輸出模型與轉換函式
  app/routers/         API 路由（HTTP 與 Pydantic schema）
  app/services/        商業規則（addressing、devices、scanning、reminders、notifications、secrets_guard…）
  app/runtime.py       排程器、掃描鎖、通知管道
  alembic/versions/    資料庫結構與資料遷移
  tests/               pytest；helpers.py 提供 make_device／make_interface／type_id
  scripts/build_oui.py 建置映像時產生 MAC 廠牌對照檔
frontend/
  src/api/schema.d.ts  由後端 OpenAPI 產生，勿手改
  src/api/client.ts    openapi-fetch 用戶端、unwrap()、ApiError
  src/preferences.ts   外觀（淺／系統／深）與側欄收合偏好
  src/style.css        淺色與深色的色彩 token
  src/pages/ components/ layouts/ composables/ utils/
  e2e/                 Playwright（檔名編號決定執行順序）
  icons/icon.svg       網站圖示唯一來源
openspec/              規格（specs/）與變更（changes/、changes/archive/）
guide/                 使用者說明（README 只放摘要並連到這裡）
UPGRADING.md           不相容升級的轉換規則與備份回退步驟
```

## 常用指令

套件管理：後端 **uv**，前端 **pnpm（透過 corepack）**，不改用 pip／npm。

```bash
# 後端：在 backend/ 執行
uv sync
uv run uvicorn app.main:create_app --factory --reload --port 8470
uv run pytest -q
uv run ruff check app tests alembic scripts
uv run ruff format --check app tests alembic scripts

# 前端：在 frontend/ 執行
corepack pnpm install
corepack pnpm dev          # 5173，/api 代理到 127.0.0.1:8470
corepack pnpm typecheck
corepack pnpm test         # Vitest
corepack pnpm build && corepack pnpm e2e   # Playwright，需先 build
corepack pnpm gen:api      # 後端 API 變更後必跑
corepack pnpm gen:icons    # 改了 icons/icon.svg 後必跑，產出檔一併提交

# 容器：在專案根目錄執行
docker compose up -d --build      # 預設埠 8470
```

## 完成一項變更前的檢查

依變更範圍挑選，但**改到後端 API 時，前後端都要跑**：

1. `uv run ruff check` 與 `uv run ruff format --check` 通過（檢查範圍見上方指令）
2. `uv run pytest -q` 全數通過
3. 後端 API 有變：`corepack pnpm gen:api`，再 `corepack pnpm typecheck`
4. `corepack pnpm test` 與 `corepack pnpm build && corepack pnpm e2e` 全數通過
5. 改到 Dockerfile、依賴或前端建置：`docker compose -p hearthtest build`，測完用 `docker compose -p hearthtest down -v` 清掉測試 volume
6. 改到畫面：用 Playwright 截圖檢查桌面與 **360px** 寬度（不可水平溢出），以及**深色模式**
7. 遷移會轉換或刪除既有資料、或移除 API 欄位：在 `UPGRADING.md` 新增一節，寫明轉換規則與降版限制

## 後端約定

- **分層**：路由只處理 HTTP 與 schema，規則放 `services/`。沒有 repository 層。
- **錯誤格式**：商業錯誤一律 `raise AppError(status, code, message, field=…, conflicts=[…])`，輸出 `{"detail": {code, message, field, conflicts}}`。唯一性與參照衝突用 409，驗證用 422；前端依 `field` 標示欄位。查不到用 `get_or_404(db, Model, id, "中文名稱")`。
- **登入保護**：新路由加到 `main.py` 的 `PROTECTED_ROUTERS` 就會受 session 保護；只有 health、auth 是公開的。
- **遷移**：改模型後在 `backend/` 用 `uv run alembic revision --autogenerate` 產生新版本（SQLite 需 `render_as_batch`，env.py 已設定），檢查並整理產出內容。`tests/test_migrations.py` 會比對模型與遷移是否一致。預設資料與既有資料的升級回填都寫在資料遷移中，不要在啟動時補種子。已套用的遷移不會重跑，既有資料庫需要回填時要新增遷移。
- **指向設備的新外鍵**：用 `ondelete="RESTRICT"`，並在 `services/devices.py` 以 `@device_reference` 註冊查詢函式，刪除設備時才會回 409 並列出參照者。設備的從屬資料（網卡、附件）用 CASCADE。
- **匯出**：`/api/export/*` 依 metadata 自動包含所有業務資料表；新的非業務表（認證等）要加進 `models.NON_BUSINESS_TABLES`。
- **時間**：資料庫存 UTC（`UTCDateTime`）；「每天」「剩餘天數」「靜音時段」用 `Settings.timezone`（環境變數，預設 Asia/Taipei）。取得現在時間用 `runtime.clock.now()`，測試注入 `FakeClock`。
- **背景工作**：排程器只能一份，uvicorn 固定單一 worker。掃描與到期檢查不直接發通知，而是 `notifications.enqueue()` 寫入 outbox，由發送器處理靜音時段與重試。
- **不保存機密**：Telegram Token 只從環境變數讀，不得出現在資料庫、API 回應、日誌或匯出。Nginx／Tunnel 的快照與欄位存檔前走 `secrets_guard.ensure_no_secret()`。
- **設定**：`app/config.py` 的 `Settings`，環境變數前綴 `HEARTHINDEX_`。`scanner_fixture`、`notify_fixture` 只供 e2e 使用。

## 前端約定

- **API 呼叫**：一律 `await unwrap(api.GET('/api/…'))`，失敗會丟 `ApiError`，在事件處理的邊界 `catch` 並顯示 `e.message`／依 `e.field` 標欄位。multipart 上傳（Excel、附件）openapi-fetch 不支援，直接用 `fetch` 並以 `toApiError()` 轉錯誤。
- **顏色**：只用 `style.css` 的 token（`var(--ink)`、`var(--panel)`…），**`.vue` 樣式裡不可寫死色碼**，否則深色模式會破。需要新顏色時在 `:root` 與 `:root[data-theme='dark']` 各加一個 token。唯一例外是 `App.vue` 給 Naive UI 的 `themeOverrides`（Naive 不讀 CSS 變數）。深色下文字對比需達 WCAG AA（4.5:1）。深色配色來自 color-exploration（seed 20261205 的 Palette 7），來源檔、推導值與對比見 `openspec/changes/archive/2026-12-05-refresh-dark-palette/`；深色主色分兩種用途：`--primary`／Naive `primaryColor` 是可當文字的亮青藍，實心主要按鈕另用較暗的青藍配黑字，不要合併。
- **外觀與偏好**：讀寫走 `preferences.ts`；鍵名與判斷規則必須和 `index.html` 內嵌的防閃爍腳本一致。
- **IP／MAC 顯示**：用 `AddressTape`（黃色標籤貼紙，私人 MAC 為淡紅），這是介面唯一的裝飾重點，深色下也維持黃底深字。
- **圖示**：一般介面用 `@vicons/ionicons5` 的 Outline 版搭配 `NIcon`。設備圖示用 `src/components/DeviceIcon.vue` 顯示，由 `src/utils/deviceIcons.ts` 集中管理 `@tabler/icons-vue` 圖示，避免各頁直接匯入。
- **已知陷阱**：
  - 少數對話框元件的表單狀態用 `reactive` 時 vue-tsc 會誤報範本屬性錯誤，改用 `ref` 物件（見 `ServiceDialog.vue`、`HostnameDialog.vue`）。
  - Naive 的 `NModal` 會被移到 body 底下，元件的 scoped 樣式套不到。對話框寬度一律用 `style.css` 的全域類別 `dialog-sm`（460px）、`dialog-md`（600px）、`dialog-lg`（860px），不要在元件裡寫 scoped 的寬度。e2e 量對話框寬度要用 `offsetWidth`：開啟動畫會縮放卡片，`boundingBox()` 會量到縮小中的寬度。
  - Naive 的 `NSelect` 選項是虛擬捲動，e2e 要先輸入文字篩選（`helpers.pick()`）。
  - pnpm 12 會擋相依套件的安裝腳本；需要時在 `pnpm-workspace.yaml` 的 `allowBuilds` 明確允許（目前有 `vue-demi`）。

## 測試約定

- **pytest**：fixtures 在 `tests/conftest.py`：`client`（已建管理員並登入）、`anon_client`、`app_settings`（暫存資料庫、關閉排程器）、`clock`（`FakeClock`，2026-12-04 10:00 台北）。每個測試獨立的暫存 SQLite。
- `tests/test_query_costs.py` 檢查清單的 SQL 數不隨筆數成長；清單輸出新增關聯時要整批載入（服務在 `service_outs()`），不要在單筆輸出函式內查詢。
- 掃描相關測試把 `app_settings.scanner_fixture` 指向 JSON 檔；通知測試直接替換 `client.app.state.runtime.channel`。
- **Playwright**：在 `frontend/` 以 `corepack pnpm exec playwright install chromium` 安裝瀏覽器。
  - 單一 worker、依檔名順序執行。新測試用新的編號檔，並注意不要和其他檔的資料衝突（IP、MAC、名稱）。
  - **新檔要能單獨執行**（`corepack pnpm e2e e2e/24-`，可再加 `-g '案例名稱'`）：
    - `test`、`expect` 從 `e2e/fixtures.ts` 匯入。`page` 已登入並停在首頁，不必再呼叫 `login()`；空庫會自動建立管理員。
    - 共用的唯讀資料在 `test.beforeAll(async ({ setupPage }) => …)` 建立，用 `helpers.ensureNamed()` 沿用同名資料，worker 重啟重跑時才不會重複。
    - 會編輯或刪除資料的案例，在案例內用 `apiPost()` 建立獨有資料（名稱加 `Date.now()`），不要動共用資料。
    - `fixtures.ts` 只加 test 範圍的 fixture：worker 範圍的會讓 Playwright 把檔案另外分組、改變執行順序。
  - 已可單獨執行：17、24、29、39、46、47、48，以及不需登入的 45。**其餘 01–44 是舊檔，仍依賴前面檔案建立的資料**（01 建立管理員），須跑完整套件；其中 27 用到 17 的「導覽-A／B」，40 用到 39 的「圖-」服務與入口，這些名稱不可改。01 測首次設定，必須維持從 `@playwright/test` 匯入並最先執行。
  - 46 是首頁與兩個清單的載入成本，另開埠（`E2E_PORT`＋1、＋2）與暫存快照執行；一般執行只量小型資料一次，完整量測與比較方式見 `guide/performance.md`。
  - 資料目錄是 `frontend/.e2e-data/`（每次執行清空），掃描與通知以該目錄的檔案模擬。
  - 前置資料可用 `helpers.apiPost()` 直接呼叫 API；選元素優先用角色與 `data-testid`。
  - 不要對正式部署設定 `E2E_BASE_URL` 執行，其他案例仍可能寫入測試資料。測試不會替外部網址建立管理員：01 整個跳過首次設定；使用 `fixtures.ts` 的檔案遇到尚未設定的部署會直接報錯。
- 修 bug 時先寫會失敗的測試，再修。

## OpenSpec 流程

階段與授權依全域 `AGENTS.md`。指令在專案根目錄執行：`openspec list --specs` 查詢現有能力，封存前須通過 `openspec validate <name> --strict`。

> 目前 `.gitignore` 排除了 `openspec/` 與 `docs/`，規格與封存只存在本機；要進版本控制的使用者文件放 `guide/`，不要放 `docs/`。

## 部署須知

- 預設埠 **8470**；`network_mode: host`、`cap_add: [NET_RAW]`，不使用 privileged，容器以非 root 使用者 `hearth` 執行。
- 資料在 volume 的 `/data`：`hearthindex.db` 與 `attachments/`，備份要整個目錄。
- 使用預設具名 volume 不需額外設定權限。若改用 bind mount，主機上的資料目錄與既有資料庫檔案必須允許 `hearth`（UID `10001`）寫入，設定範例見 `README.md`。
- 管理介面不可透過 Tunnel 或 Nginx 對外。
- 修改密碼：`docker exec -it hearthindex python -m app.cli reset-password`。
