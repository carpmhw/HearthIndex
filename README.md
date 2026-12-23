<div align="center">

<img src="frontend/icons/icon.svg" alt="HearthIndex" width="96" height="96" />

# HearthIndex

**把家裡的設備、網路與服務記在同一處的自架管理系統**

[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](backend/pyproject.toml)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)](backend/app/main.py)
[![Vue 3](https://img.shields.io/badge/Vue-3-4FC08D?logo=vuedotjs&logoColor=white)](frontend/package.json)
[![SQLite](https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white)](#架構)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](docker-compose.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[功能](#功能) • [快速開始](#快速開始) • [使用說明](#使用說明) • [升級須知](UPGRADING.md) • [架構](#架構) • [開發](#開發)

</div>

HearthIndex 取代原本分散在好幾個分頁的 Excel：設備、網卡與 MAC、保留 IP、網段規劃、架設的服務與 Cloudflare Tunnel 都集中管理。它會定期掃描區網找出沒登記的設備，並在保固、網域、VPS 到期前用 Telegram 提醒你。手機也能用，支援深色模式，方便在機櫃前現場查詢。

> [!NOTE]
> HearthIndex 只讀不寫：DHCP 保留仍要到路由器後台手動設定，Tunnel 也只做紀錄，不會呼叫 Cloudflare API。

## 功能

**設備與網路**
- 設備登記：「安裝於」（NAS → 硬碟、Proxmox → VM）與「供電來源」（UPS）關係、購買日精確度（日／月／年）、依類型自訂的專屬欄位
- 複製設備：以既有設備預填新增表單，名稱自動編號、序號等個別資料重設，可選擇一併建立網卡結構，並可連續新增同批設備（見 [guide/device-duplication.md](guide/device-duplication.md)）
- 設備批次操作：在清單勾選設備後下載所選 CSV，或先逐台預覽再整批更新位置、供電 UPS 或狀態；任何一台失效就整批不寫入（見 [guide/device-batch.md](guide/device-batch.md)）
- 網卡與 MAC：自動辨識私人隨機 MAC，提醒改用固定 MAC
- 網段與用途分區：IP 重複檢查、依設備類型建議下一個可用 IP、整個網段的 IP 總覽表
- 舊設備資料不齊也能先登記，首頁的「待補資料」清單提醒你逐台補齊

**發現與提醒**
- 以 arp-scan 或 nmap 定期掃描區網（可開關），未登記的設備進入「待確認」清單
- 在線／離線狀態，以及保留 IP 未生效的「IP 異常」
- 保固、UPS 電池、網域、VPS、憑證、訂閱的到期提醒，透過 Telegram 推播，支援靜音時段
- 首頁集中待辦、維運狀態（最近掃描、通知、IP 位址核對）與近期活動，各區塊分開載入，單一來源失敗不影響其他區塊

**服務與存取路徑**
- 服務、Nginx 站台（多條 Location）、Cloudflare Tunnel（多台 Connector）紀錄，可貼上設定內容並保留每次修改的版本
- 存取網址集中管理內網與外網入口，同一網址可有多條路徑（Split DNS），服務的對外範圍由路徑推導
- 從存取網址一路追到實體主機：網址 → Tunnel → Nginx → Location → 服務 → VM → Proxmox
- 自動產生的關聯圖：主機架構、存取路徑、服務依賴、供電、網段配置、實體接線；存取路徑可沿代理轉發追到下游服務，線型區分轉發、入站發布、監控採集、一般依賴、共用網路與出站閘道；服務依賴圖可切換成依資料流向排列；可在瀏覽器內匯出 PNG／SVG，分享前可遮蔽 IP、網域與 MAC（見 [guide/graphs.md](guide/graphs.md)）
- 故障影響：從設備、服務、Nginx 站台或 Tunnel Connector 推演停機會牽連哪些對象，列出原因鏈與可能的備援；只依登記的關係估算，不探測外部（見 [guide/graphs.md](guide/graphs.md#故障影響)）

**資料進出**
- 匯入既有 Excel（先預覽、標示衝突，確認後才寫入）
- 匯出全部資料為 JSON 或 CSV，設備附件（發票、保卡照片）可打包下載

**介面**
- 淺色、深色與跟隨系統三種外觀，選擇保存在瀏覽器，跟隨系統時隨作業系統即時切換
- 桌面版側欄可收合成圖示列，騰出寬度給關聯圖、IP 總覽等寬頁面；手機版為抽屜選單

## 快速開始

### 需求

- 一台 24 小時開機、接在家中區網上的主機
- Docker 與 Docker Compose

### 部署

在 `docker-compose.yml` 同目錄建立 `.env`（已被 `.gitignore` 排除）：

```bash
HEARTHINDEX_HOST=192.168.50.10          # 綁定主機的內網 IP
HEARTHINDEX_BASE_URL=http://192.168.50.10:8470
HEARTHINDEX_TELEGRAM_BOT_TOKEN=123456:ABC...   # 選填，未設定時不發送通知
HEARTHINDEX_TELEGRAM_CHAT_ID=123456789
```

啟動：

```bash
docker compose up -d --build
```

> [!WARNING]
> 從舊版升級前請先看 [UPGRADING.md](UPGRADING.md)：部分版本會轉換或刪除既有資料且無法完整降版，需先備份資料目錄並保留舊映像。

開啟 `http://<主機 IP>:8470`，系統會先進入「建立管理員」頁面。輸入帳號與至少 12 個字元的密碼即可開始使用。系統只有這一個帳號，建立後此頁面永久關閉；登入閒置 7 天後需要重新登入。

> [!IMPORTANT]
> 管理介面存放整個家用網路的地圖，只能在內網使用，不要透過 Cloudflare Tunnel 或 Nginx 對外公開。

### 設定

| 環境變數 | 預設值 | 說明 |
| --- | --- | --- |
| `HEARTHINDEX_HOST` | `0.0.0.0` | 服務綁定的位址，建議設為主機的內網 IP |
| `HEARTHINDEX_PORT` | `8470` | 服務埠號 |
| `HEARTHINDEX_DATABASE_PATH` | `/data/hearthindex.db` | SQLite 資料檔（容器內） |
| `HEARTHINDEX_TIMEZONE` | `Asia/Taipei` | 每日檢查時間、靜音時段與剩餘天數的時區 |
| `HEARTHINDEX_BASE_URL` | （空） | 通知內連結的前綴 |
| `HEARTHINDEX_TELEGRAM_BOT_TOKEN` | （空） | Telegram Bot Token |
| `HEARTHINDEX_TELEGRAM_CHAT_ID` | （空） | 接收通知的 Chat ID |

Telegram 憑證只從環境變數讀取，不會寫入資料庫，也不會出現在畫面與匯出檔中。

### 部署限制

- **只能掃到同一個區網**：其他網段、遠端網路與 VPS 都掃不到，VPS 的在線狀態會顯示「未知」。
- **需要 `network_mode: host` 與 `NET_RAW`**：`docker-compose.yml` 已設定好，不使用 privileged；容器以非 root 使用者執行。
- **固定單一 worker**：掃描、每日到期檢查與通知發送都在應用程式內排程，映像已固定 `--workers 1`。
- **健康檢查每 60 秒一次**：Compose 以映像內的 BusyBox `wget` 查詢 `/api/health`（會一併確認 SQLite 可用），依 `HEARTHINDEX_HOST`／`HEARTHINDEX_PORT` 決定位址，不經過 HTTP 代理。單次請求逾時 3 秒、整次上限 5 秒，連續失敗 3 次才標為 `unhealthy`，因此故障約需 3 分鐘（另加探測耗時）才會反映；啟動後也要等第一次探測（約 60 秒）才會顯示 `healthy`。健康狀態只是標記，不會自動重啟容器。
- **健康檢查需要新映像**：探測依賴映像內的 BusyBox，更新時映像與 `docker-compose.yml` 要一起換，執行 `docker compose up -d --build` 重建容器；只換 Compose 而沿用舊映像會一直顯示 `unhealthy`。
- **資料目錄必須能被 uid 10001 寫入**：容器以使用者 `hearth`（uid 10001）執行。`docker-compose.yml` 的具名 volume `hearthindex-data` 會自動沿用正確的擁有者，不需設定。若改成 bind mount 主機資料夾（例如 `./data:/data`，或在 Portainer stack 指定主機路徑），要先把資料夾交給 uid 10001，否則容器會啟動失敗並顯示「資料目錄 /data 無法寫入」：

  ```bash
  mkdir -p ./data
  sudo chown -R 10001:10001 ./data
  ```

> [!WARNING]
> 不要把 uvicorn 改成多個 worker，否則會重複掃描、重複發送通知。

## 使用說明

登入後按 **Ctrl + K**（Mac 用 **⌘ + K**）或點手機頂列的放大鏡，從設備、網卡、服務、存取網址、Nginx 站台與 Tunnel 找到相關紀錄。詳見[全域搜尋](guide/search.md)。

### 匯入既有 Excel

「匯入 Excel」頁面分四步：上傳 → 欄位對應 → 預覽與修正 → 完成，確認前不會寫入任何資料。

- 只接受 `.xlsx`（上限 10 MB），每個分頁的第一列須為標題列。
- 標題會自動對應：

  | 欄位 | 會自動辨識的標題 |
  | --- | --- |
  | 設備名稱 | 名稱、設備名稱、裝置名稱、設備、裝置 |
  | MAC | MAC、MAC 位址、實體位址 |
  | 保留 IP | IP、保留 IP、IP 位址、固定 IP |
  | 備註 | 備註、說明 |
  | 購買日 | 購買日、購買日期、購入日、購入日期、購買時間 |
  | 購買來源 | 購買來源、購買地點、來源、通路、購買通路 |

- 分頁名稱與設備類型同名時（例如「行動裝置」「IoT」「娛樂」）會自動套用該類型；其他分頁要整頁選擇類型，或在預覽中逐列指定。
- 預覽會標出缺少名稱或類型、MAC／IP 格式錯誤、IP 不在任何網段、與既有資料或檔案內重複的列，有問題的列預設不匯入，可直接修改後「重新檢查」。
- 購買日依內容判定精確度：`2023-03-05` 為日、`2022/8` 為月、`2019` 為年；無法辨識時設為「不詳」，原文附加到備註。
- 勾選的列在同一個交易中寫入；匯入的設備資料可信度設為「推估」，會出現在「待補資料」清單。

### 掃描區網

「掃描」頁可設定開關（預設關）、頻率（10／30／60 分鐘）、網段、工具（arp-scan 或 nmap）與離線判定次數，也可以隨時「立即掃描」。連續多次沒回應才判定離線，避免 IoT 省電造成誤判。

未登記的 MAC 會進入「待確認設備」：可以登記成新設備、綁到既有設備（新增網卡，或手機換 MAC 時取代舊的），或忽略訪客裝置。同一個 MAC 只會通知一次。

### 到期提醒與通知

- 每天在設定時間（預設 09:00）檢查設備保固、UPS 電池（上次更換日加壽命年數）與「到期項目」（網域、VPS、憑證、訂閱）。
- 依提前天數發送 Telegram 通知，每個門檻只發一次；標記「已處理」後不再提醒，更新到期日後重新計算。
- 主機在檢查時間關機時，開機後會補做當天的檢查。
- 靜音時段內的通知延後到結束後送出；發送失敗會以 1、2、4、8、16 分鐘間隔重試。
- 「通知」頁可以發送測試通知並查看發送紀錄。

### 首頁的維運狀態與近期活動

| 項目 | 統計口徑 |
| --- | --- |
| 最近掃描 | 最新一次掃描的時間與結果，手動與排程都算；失敗時顯示原因 |
| 通知管道 | 只表示環境變數是否已設定，不代表能成功送達；要確認請在「通知」頁發送測試通知 |
| 近 7 天失敗 | 統計時間往前 168 小時內建立，而且最後仍發送失敗的通知，包含測試通知。等待重試與「管道未設定」不計入。點進去會看到同一段時間的失敗紀錄 |
| IP 位址核對 | 仍寫著舊 IP 的位址數；同一條路徑的網址與內部位址都過期時算 2 筆。不含已選擇「保留原值」的差異 |
| 近期活動 | 最近五筆新增設備，以及 Nginx、Tunnel 設定內容的新版本。掃描更新的在線狀態不列入，也不會顯示設定內容 |

數字是載入當下的結果，按「重新整理」可更新維運狀態。

### 服務、反向代理與存取網址

服務、Nginx 站台、Cloudflare Tunnel 與存取網址都是手動紀錄，不會連到 Nginx 或 Cloudflare。

- **Nginx 站台**以多條 Location 規則（`/`、`/api/`…）記錄各路徑轉到哪個服務或位址。
- **Cloudflare Tunnel** 記錄通道設定，跑 cloudflared 的主機記為 Connector，可多台備援。
- **存取網址**集中管理內網與外網入口；同一網址可依網路記錄多條路徑（直接連線、Nginx、Tunnel、Tunnel + Nginx），服務的對外範圍與連線方式由路徑推導，不需手填。
- 設備換 IP 後，**IP 位址核對**會列出仍寫著舊 IP 的紀錄，可更新本機紀錄或保留原值。
- Tunnel 與 Nginx 的設定內容可貼上存檔並保留修改版本，存檔前會擋下私鑰、Tunnel 憑證與 token 等機密。

詳細說明與「主頁與 API 分路徑／分網域」「Split DNS」範例見 [guide/access.md](guide/access.md)；關聯圖與箭頭語意見 [guide/graphs.md](guide/graphs.md)。

### 備份

所有資料都在 `hearthindex-data` volume（容器內 `/data`）：資料檔 `/data/hearthindex.db` 與附件目錄 `/data/attachments/`。備份時請備份整個 volume，資料與附件才會一致。

也可以從「匯出備份」頁下載：

- **JSON** 或 **CSV（zip）**：所有資料表，包含附件清單，但不含檔案本身。
- **全部附件（zip）**：依設備分資料夾，同名檔案自動加上序號。

### 忘記密碼

網頁上沒有「忘記密碼」，請在主機上執行：

```bash
docker exec -it hearthindex python -m app.cli reset-password
```

重設後所有已登入的裝置都會被登出。腳本中可加 `--password-stdin` 從標準輸入讀取密碼。

## 架構

單一容器：FastAPI 同時提供 REST API（`/api`）與建置後的前端，SQLite 單檔儲存，APScheduler 在程序內排程掃描、到期檢查與通知發送。

```
backend/    FastAPI、SQLAlchemy、Alembic 遷移、pytest
  app/routers/    API 路由
  app/services/   商業規則（掃描、提醒、通知、機密偵測…）
frontend/   Vue 3、Vite、TypeScript、Naive UI、Vue Flow
  src/pages/      各頁面
  e2e/            Playwright 端對端測試
  icons/icon.svg  網站圖示的唯一來源
Dockerfile          多階段建置：前端 → OUI 廠牌清單 → 執行環境
docker-compose.yml  host 網路、NET_RAW、資料 volume
```

## 開發

```bash
# 後端（Python 3.12，使用 uv）
cd backend
uv sync
uv run uvicorn app.main:create_app --factory --reload --port 8470

# 前端（pnpm，可用 corepack 啟用）
cd frontend
corepack pnpm install
corepack pnpm dev        # http://127.0.0.1:5173，/api 轉給後端
```

| 指令 | 用途 |
| --- | --- |
| `corepack pnpm gen:api` | 後端 API 變更後，重新產生 `src/api/schema.d.ts` |
| `corepack pnpm gen:icons` | 修改 `icons/icon.svg` 後，重新產生 `public/` 下的 favicon 與主畫面 PNG（產出檔需一併提交） |

資料庫結構以 Alembic 管理，應用程式啟動時會自動套用尚未執行的遷移。API 文件（OpenAPI）在 `/api/docs`。

### 測試

```bash
cd backend && uv run pytest                               # 後端 API 測試
cd frontend && corepack pnpm test                         # 前端單元測試（Vitest）
cd frontend && corepack pnpm build && corepack pnpm e2e   # 端對端測試（Playwright）
```

端對端測試使用 `@playwright/test` 1.66.0（Chromium revision 1259），首次執行前先安裝瀏覽器：

```bash
cd frontend && corepack pnpm exec playwright install chromium
```

`pnpm e2e` 會以空白資料庫自動啟動後端，並用檔案模擬掃描結果與 Telegram 通知。首頁與清單的效能量測方式與結果見 [guide/performance.md](guide/performance.md)。

> [!CAUTION]
> 設定 `E2E_BASE_URL` 可改對已部署的系統測試，但測試會寫入測試資料，不要對正式使用中的系統執行。測試不會替外部系統建立管理員，需先自行完成首次設定。
