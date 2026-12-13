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

[功能](#功能) • [快速開始](#快速開始) • [使用說明](#使用說明) • [架構](#架構) • [開發](#開發)

</div>

HearthIndex 取代原本分散在好幾個分頁的 Excel：設備、網卡與 MAC、保留 IP、網段規劃、架設的服務與 Cloudflare Tunnel 都集中管理。它會定期掃描區網找出沒登記的設備，並在保固、網域、VPS 到期前用 Telegram 提醒你。手機也能用，支援深色模式，方便在機櫃前現場查詢。

> [!NOTE]
> HearthIndex 只讀不寫：DHCP 保留仍要到路由器後台手動設定，Tunnel 也只做紀錄，不會呼叫 Cloudflare API。

## 功能

**設備與網路**
- 設備登記：「安裝於」（NAS → 硬碟、Proxmox → VM）與「供電來源」（UPS）關係、購買日精確度（日／月／年）、依類型自訂的專屬欄位
- 網卡與 MAC：自動辨識私人隨機 MAC，提醒改用固定 MAC
- 網段與用途分區：IP 重複檢查、依設備類型建議下一個可用 IP、整個網段的 IP 總覽表
- 舊設備資料不齊也能先登記，首頁的「待補資料」清單提醒你逐台補齊

**發現與提醒**
- 以 arp-scan 或 nmap 定期掃描區網（可開關），未登記的設備進入「待確認」清單
- 在線／離線狀態，以及保留 IP 未生效的「IP 異常」
- 保固、UPS 電池、網域、VPS、憑證、訂閱的到期提醒，透過 Telegram 推播，支援靜音時段

**服務與對外路徑**
- 服務、Nginx 站台、Cloudflare Tunnel 紀錄，可貼上設定內容並保留每次修改的版本
- 從公開網址一路追到實體主機：公開網址 → Tunnel → Nginx → 服務 → VM → Proxmox
- 自動產生的關聯圖：主機架構、對外路徑、供電、網段配置、實體接線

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
- **資料目錄必須能被 uid 10001 寫入**：容器以使用者 `hearth`（uid 10001）執行。`docker-compose.yml` 的具名 volume `hearthindex-data` 會自動沿用正確的擁有者，不需設定。若改成 bind mount 主機資料夾（例如 `./data:/data`，或在 Portainer stack 指定主機路徑），要先把資料夾交給 uid 10001，否則容器會啟動失敗並顯示「資料目錄 /data 無法寫入」：

  ```bash
  mkdir -p ./data
  sudo chown -R 10001:10001 ./data
  ```

> [!WARNING]
> 不要把 uvicorn 改成多個 worker，否則會重複掃描、重複發送通知。

## 使用說明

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

### 服務、Nginx 與 Cloudflare Tunnel

服務、Nginx 站台與 Tunnel 都是手動紀錄。輸入公開網址的內部位址時，系統會建議經由哪個 Nginx 站台，並串出到實體主機的完整路徑；設備詳細頁與「關聯圖」也會顯示這些關係。

#### Nginx Location 規則

一個站台可以依路徑把請求轉到不同目標，在站台詳細頁的「Location 規則」逐條新增、編輯或刪除。每條規則包含：

- **路徑前綴**：以 `/` 開頭，例如 `/`、`/api/`。同一站台內不可重複，大小寫與結尾斜線照原樣保存（`/api` 與 `/api/` 是兩條規則）。
- **upstream 位址**：`http://` 或 `https://` 開頭，可填 IP、主機名稱、容器名稱或 `localhost`，可加 Port 與路徑，例如 `http://192.168.50.10:3000`、`http://socket:9000`。不能包含帳號密碼。
- **對應服務**（選填）：選了服務後，系統依服務所在主機的每個 IP 和服務 Port 列出建議位址，按「採用」才會填入，不會覆蓋已填寫的位址。

位址與服務至少要填一項。服務頁的「反向代理」只列出明確綁定該服務的規則，只填位址的規則不會被猜成某個服務。

**根路徑 `/`** 有特別的用途：公開網址經由此站台、但沒有自己選服務時，對外路徑與關聯圖只用 `/` 規則的服務，不會從 `/api/` 等子路徑任選一條。公開網址自己選的服務與 `/` 規則的服務不同時，對外路徑會標示「待核對」，但保留原本的選擇。從舊版升級時，原本設定了 upstream 服務的站台會轉成一條只有服務、沒有位址的 `/` 規則。

API 範例（需先登入取得 session cookie）：

```bash
# 新增規則：/api/ 轉到後端容器，並綁定服務 12
curl -b cookies.txt -X POST http://localhost:8470/api/nginx-sites/3/locations \
  -H 'Content-Type: application/json' \
  -d '{"path": "/api/", "upstream": "http://backend:8000", "service_id": 12}'

# 依服務 12 的主機 IP 取得建議位址
curl -b cookies.txt http://localhost:8470/api/services/12/upstream-suggestions

# 修改或刪除單一規則，不影響同站台的其他規則
curl -b cookies.txt -X PUT http://localhost:8470/api/nginx-locations/7 \
  -H 'Content-Type: application/json' -d '{"path": "/", "upstream": "http://frontend:3000"}'
curl -b cookies.txt -X DELETE http://localhost:8470/api/nginx-locations/7
```

同一站台已有相同路徑時回應 409，未填任何目標時回應 422。

#### Cloudflare Tunnel 與 Connector

Tunnel 記錄通道本身：名稱、Tunnel ID（選填，UUID 格式，不可重複）、設定方式、建立日與備註。設定方式預設為 **Cloudflare Dashboard**；在本機用 `config.yml` 管理的通道選「本機 config.yml」。

哪台主機在跑 cloudflared 記在 **Connector**。同一條通道可以有多台 Connector 互為備援，每台填執行設備與安裝方式（Docker／系統服務），可加備註；本機 config.yml 管理的通道還可以填該台的設定檔路徑。在「新增 Tunnel」或通道的「編輯」中增減 Connector，與通道一起儲存：

- 每條通道至少要有一台 Connector，最後一台不能移除。
- 從本機 config.yml 切回 Dashboard 時，會先詢問是否清除已填的設定檔路徑，取消則維持原設定方式。
- 設備詳細頁會列出部署在該設備上的通道；仍有 Connector 的設備不能刪除。刪除通道會一併刪除它的 Connector，設備不受影響。

> [!IMPORTANT]
> **從舊版升級**：每條通道原本的執行主機與安裝方式會轉成第一台 Connector，通道 ID、公開網址、備註與設定版本都保留。舊版的「憑證存放位置」欄位會**直接刪除**，不會搬到備註或其他欄位；若仍需要這些紀錄，請在升級前另外抄下。這項移除無法還原，降版只能還原第一台 Connector 的主機，要完整回復請使用升級前備份的資料目錄與映像。

Tunnel 與 Nginx 的設定內容可以貼上存檔，每次修改保留一個版本並可檢視差異，但系統**不保存任何機密**。存檔前會檢查並拒絕：

- 私鑰區塊（`-----BEGIN ... PRIVATE KEY-----`）
- Tunnel 憑證 JSON 中的 `TunnelSecret`
- `cloudflared ... --token <token>` 或 `TUNNEL_TOKEN=<token>`
- 以 `eyJ` 開頭的長 token 字串
- 明文的 `Authorization "Basic ..."` 標頭

只引用憑證檔路徑是允許的，例如 `credentials-file: /etc/cloudflared/<id>.json`。

> [!TIP]
> Token 與 credentials JSON 請放在密碼管理器，HearthIndex 不記錄它們存放在哪裡。Tunnel 備註、Connector 的設定檔路徑與備註，以及設定內容存檔前都會做上述檢查，命中時會指出是第幾行並請你移除，不會回顯該內容。這項檢查只為避免手滑，貼上前仍請自行確認。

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

資料庫結構以 Alembic 管理，應用程式啟動時會自動套用尚未執行的遷移。

### 測試

```bash
cd backend && uv run pytest                               # 後端 API 測試
cd frontend && corepack pnpm test                         # 前端單元測試（Vitest）
cd frontend && corepack pnpm build && corepack pnpm e2e   # 端對端測試（Playwright）
```

端對端測試使用 `@playwright/test` 1.65.1（Chromium revision 1255），首次執行前先安裝瀏覽器：

```bash
cd frontend && corepack pnpm exec playwright install chromium
```

`pnpm e2e` 會以空白資料庫自動啟動後端，並用檔案模擬掃描結果與 Telegram 通知。

> [!CAUTION]
> 設定 `E2E_BASE_URL` 可改對已部署的系統測試，但測試會建立管理員帳號並寫入測試資料，不要對正式使用中的系統執行。
