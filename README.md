# HearthIndex

家用網路與設備管理系統：把家中設備、網卡、MAC、保留 IP 與網段規劃集中在同一處管理，取代原本分散在多個分頁的 Excel。

- 設備登記（含「安裝於」「供電來源」關係、購買日精確度、類型專屬欄位）
- 網卡與 MAC（自動判斷私人隨機 MAC）
- 網段、用途分區與 IP 配置（重複檢查、依類型建議下一個可用 IP）
- 匯入既有 Excel、匯出 JSON／CSV 備份
- 手機可用的回應式介面

系統只在內網使用，不寫入路由器設定：DHCP 保留仍需到路由器後台手動設定，本系統只負責記錄。

## 部署

需求：Docker 與 Docker Compose，部署在家中 24 小時開機的主機上。

```bash
# 建議綁定主機的內網 IP，避免服務出現在其他網路介面上
HEARTHINDEX_HOST=192.168.50.10 HEARTHINDEX_PORT=8470 docker compose up -d --build
```

| 環境變數 | 預設值 | 說明 |
| --- | --- | --- |
| `HEARTHINDEX_HOST` | `0.0.0.0` | 服務綁定的位址 |
| `HEARTHINDEX_PORT` | `8470` | 服務埠號 |
| `HEARTHINDEX_DATABASE_PATH` | `/data/hearthindex.db` | SQLite 資料檔（容器內） |
| `HEARTHINDEX_TIMEZONE` | `Asia/Taipei` | 每日檢查時間、靜音時段與剩餘天數的時區 |
| `HEARTHINDEX_BASE_URL` | （空） | 通知內連結的前綴，例如 `http://192.168.50.10:8470` |
| `HEARTHINDEX_TELEGRAM_BOT_TOKEN` | （空） | Telegram Bot Token，未設定時不發送通知 |
| `HEARTHINDEX_TELEGRAM_CHAT_ID` | （空） | 接收通知的 Chat ID |

Telegram 憑證只放在環境變數，系統不會寫入資料庫、也不會出現在畫面與匯出檔中。建議寫在與 `docker-compose.yml` 同目錄的 `.env` 檔（已被 `.gitignore` 排除）：

```bash
HEARTHINDEX_HOST=192.168.50.10
HEARTHINDEX_BASE_URL=http://192.168.50.10:8470
HEARTHINDEX_TELEGRAM_BOT_TOKEN=123456:ABC...
HEARTHINDEX_TELEGRAM_CHAT_ID=123456789
```

- 容器使用 `network_mode: host`，因此埠號直接開在主機上。
- 所有資料存在 `hearthindex-data` volume（容器內 `/data`）：SQLite 資料檔 `/data/hearthindex.db` 與附件目錄 `/data/attachments/`。

### 備份

備份時請備份整個 `hearthindex-data` volume，資料檔與附件才會一致。也可以從「匯出備份」頁下載：

- **JSON** 或 **CSV（zip）**：所有資料表，包含附件清單（檔名、大小、說明），但不含檔案本身。
- **全部附件（zip）**：所有附件檔案，依設備分資料夾，同一資料夾內檔名重複時自動加上序號。
- 管理介面不可透過 Cloudflare Tunnel 或 Nginx 對外公開。

## 發現新設備與到期提醒

### 掃描區網

「掃描」頁面可設定開關（預設關）、頻率（10／30／60 分鐘）、網段、工具（arp-scan 或 nmap）與離線判定次數，並可隨時「立即掃描」。掃描只讀取網路上的 ARP 回應，不會修改路由器設定。

部署限制：

- **只能掃到同一個區網**：家中主機必須直接接在要掃描的網段上；其他網段、遠端網路與 VPS 都掃不到，VPS 的在線狀態會顯示「未知」。
- **需要 `network_mode: host` 與 `NET_RAW`**：`docker-compose.yml` 已設定 `cap_add: [NET_RAW]`，不使用 privileged。容器內以非 root 使用者執行，掃描工具透過檔案能力取得送封包的權限。
- **固定單一 worker**：排程器（掃描、每日到期檢查、通知發送）在應用程式內執行，只能有一份。映像的啟動指令已固定 `--workers 1`，請勿改成多個 worker，否則會重複掃描與重複通知。

### 到期提醒與通知

- 每天在設定時間（預設 09:00）檢查設備保固、UPS 電池更換（電池上次更換日 + 壽命年數）與「到期項目」（網域、VPS、憑證、訂閱），依提前天數發送 Telegram 通知；每個門檻只發一次，標記「已處理」後不再提醒。
- 主機在檢查時間關機時，開機後會補做當天的檢查。
- 靜音時段內的通知會延後到時段結束後送出；發送失敗會以 1、2、4、8、16 分鐘間隔重試。

## 服務、Nginx 與 Cloudflare Tunnel 紀錄

服務、Nginx 站台與 Tunnel 都是手動紀錄，系統不會連到 Cloudflare 或主機讀取設定。登記後可以從公開網址一路追到實際的主機：公開網址 → Tunnel → Nginx 站台 → 服務 → VM → 實體主機，「關聯圖」頁也會自動畫出這些關係。

### 不保存機密

Tunnel 與 Nginx 的設定內容可以貼上存檔（每次修改保留一個版本），但系統**不保存任何機密**。存檔前會檢查內容，遇到以下情況會拒絕並指出行號：

- 私鑰區塊（`-----BEGIN ... PRIVATE KEY-----`）
- Tunnel 憑證 JSON 中的 `TunnelSecret`
- `cloudflared ... --token <token>` 或 `TUNNEL_TOKEN=<token>`
- 以 `eyJ` 開頭的長 token 字串
- 明文的 `Authorization "Basic ..."` 標頭

只引用憑證檔路徑是允許的，例如 config.yml 中的 `credentials-file: /etc/cloudflared/<id>.json`。

Tunnel 的 Token、credentials JSON 請放在密碼管理器，並在 Tunnel 的「憑證存放位置」欄位記錄存放在哪個項目（例如「1Password / cloudflared home」）。這項檢查只是避免手滑貼上，貼上前仍請自行確認內容不含機密。

## 首次設定

1. 瀏覽 `http://<主機 IP>:8470`，系統會自動進入「建立管理員」頁面。
2. 輸入帳號與至少 12 個字元的密碼。系統只有這一個帳號，建立後此頁面永久關閉。
3. 登入狀態閒置 7 天後失效，需要重新登入。

### 忘記密碼

網頁上沒有「忘記密碼」功能，需在主機上執行：

```bash
docker exec -it hearthindex python -m app.cli reset-password
```

輸入兩次新密碼後完成重設，所有已登入的裝置都會被登出。若要在腳本中使用，可加上 `--password-stdin` 從標準輸入讀取密碼。

## 匯入 Excel

「匯入 Excel」頁面分四個步驟，確認前不會寫入任何資料。

1. **上傳檔案**：只接受 `.xlsx`，上限 10 MB。每個分頁的第一列必須是標題列，空白列會被略過。
2. **欄位對應**：系統依標題文字自動對應欄位，可逐欄調整或設為「忽略」。

   | 欄位 | 會自動辨識的標題 |
   | --- | --- |
   | 設備名稱 | 名稱、設備名稱、裝置名稱、設備、裝置 |
   | MAC | MAC、MAC 位址、實體位址 |
   | 保留 IP | IP、保留 IP、IP 位址、固定 IP |
   | 備註 | 備註、說明 |
   | 購買日 | 購買日、購買日期、購入日、購入日期、購買時間 |
   | 購買來源 | 購買來源、購買地點、來源、通路、購買通路 |

   分頁名稱與設備類型同名時（例：「行動裝置」「IoT」「娛樂」）會自動套用該類型；其他分頁（例：「設備」）請整頁選擇類型，或在預覽中逐列指定。
3. **預覽與修正**：每列顯示轉換結果與問題，有問題的列預設不匯入。可直接修改名稱、類型、MAC、IP 後按「重新檢查」，或保持不勾選以略過。會被標示的問題包括：
   - 缺少名稱或類型
   - MAC、IP 格式錯誤，或 IP 不在任何網段內
   - MAC、IP 與系統內既有資料重複，或在檔案內重複
4. **完成**：所有勾選的列在同一個交易中寫入。若預覽後資料被其他人改動而產生衝突，整批都不會寫入，並會要求重新檢查。

轉換規則：

- 每列建立一台設備；有 MAC 時建立一張網卡，有 IP 時在該網卡建立「DHCP 保留」類型的 IP 配置（沒有 MAC 也會建立一張 MAC 留空的網卡）。
- 購買日依內容判定精確度：完整日期（`2023-03-05`、`2020年5月3日`）為「日」，年月（`2022/8`）為「月」，只有年份（`2019`）為「年」。無法辨識時精確度設為「不詳」，原文會附加到備註末尾。
- 匯入的設備資料可信度一律設為「推估」，會出現在首頁的「待補資料」清單中，方便逐台確認。

## 開發

```bash
# 後端（Python 3.12，使用 uv）
cd backend
uv sync
uv run uvicorn app.main:create_app --factory --reload --port 8470   # http://127.0.0.1:8470

# 前端（使用 pnpm，可用 corepack 啟用）
cd frontend
corepack pnpm install
corepack pnpm dev       # http://127.0.0.1:5173，/api 會轉給後端
corepack pnpm gen:api   # 後端 API 變更後重新產生 src/api/schema.d.ts
```

資料庫結構以 Alembic 管理，應用程式啟動時會自動套用尚未執行的遷移。

網站圖示（瀏覽器分頁、iPhone／Android 主畫面）只有一份來源：`frontend/icons/icon.svg`。修改後執行 `corepack pnpm gen:icons`，會重新產生 `frontend/public/` 下的 `favicon.svg`、`apple-touch-icon.png`、`icon-192.png`、`icon-512.png`，再一併提交這些產出檔。

## 測試

```bash
cd backend && uv run pytest                     # 後端 API 測試
cd frontend && corepack pnpm test               # 前端單元測試（Vitest）
cd frontend && corepack pnpm build && corepack pnpm e2e   # 端對端測試（Playwright）
```

端對端測試使用 `@playwright/test` 1.65.1（Chromium revision 1255），首次執行前先安裝瀏覽器：

```bash
cd frontend && corepack pnpm exec playwright install chromium
```

`pnpm e2e` 會自動以空白資料庫啟動後端；若要對已部署的容器測試，設定 `E2E_BASE_URL`（測試需要空白資料庫，會建立管理員帳號）。
