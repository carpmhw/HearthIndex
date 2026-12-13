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

**服務與存取路徑**
- 服務、Nginx 站台（多條 Location）、Cloudflare Tunnel（多台 Connector）紀錄，可貼上設定內容並保留每次修改的版本
- 存取網址集中管理內網與外網入口，同一網址可有多條路徑（Split DNS），服務的對外範圍由路徑推導
- 從存取網址一路追到實體主機：網址 → Tunnel → Nginx → Location → 服務 → VM → Proxmox
- 自動產生的關聯圖：主機架構、存取路徑、供電、網段配置、實體接線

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

服務、Nginx 站台、Tunnel 與存取網址都是手動紀錄。服務的對外範圍與連線方式不再手填，而是由「存取網址」的路徑推導；設備詳細頁與「關聯圖」也會顯示這些關係。

#### 存取網址

側欄的「存取網址」集中管理內網與外網的 HTTP／HTTPS 入口。一個網址（協定＋網域或 IP＋Port＋路徑）只登記一次，底下可以有多條**路徑**，各自記錄：

- **網路**：內網或外網。
- **連線方式**：直接連線（選服務及／或內部位址）、Nginx（選站台）、Tunnel（選通道與 cloudflared 轉送的內部位址，可選服務）、Tunnel + Nginx（選通道、內部位址與站台）。經過站台時，服務一律由站台的 Location 規則決定，不另外指定。
- **DNS 代管**（網域才有）：Cloudflare、內部 DNS、其他或不詳。Cloudflare DNS 的直接連線與 Nginx 還要選橘雲（Proxy）或灰雲（僅 DNS）；Tunnel 一律經 Cloudflare，沒有灰雲選項。DNS 代管只是紀錄，不會被當成 Tunnel 或代理。
- **Cloudflare Access 保護**（網域才有）與備註。

網址會正規化：協定與網域轉小寫、補上預設 Port，路徑區分大小寫並保留結尾斜線，所以 `https://App.example.com` 與 `https://app.example.com:443/` 是同一個網址；不接受帳密、查詢字串與 `#`。新增等價網址時會提示既有紀錄，可直接把路徑加到既有網址。清單可依網址、服務、站台或 Tunnel 名稱搜尋，每個網址都能複製或另開。刪除網址只會連帶刪除它的路徑；仍被路徑或待確認紀錄使用的服務、站台與 Tunnel 不能刪除。

服務頁依路徑顯示「未設定存取網址／僅內網／僅外網／內外網皆可」與所有連線方式；「未設定」只代表還沒登記，不代表不對外。服務清單可依**存取範圍**（未設定、內網可達、外網可達、內外網皆可）與**連線方式**（直接連線、經 Nginx、經 Tunnel；後兩者都包含 Tunnel + Nginx）篩選，兩者同時選時必須是同一條路徑同時符合。

服務的主機有已配置 IP 且服務有 Port 時，服務頁會提供**內網網址建議**：選 IP、可改協定、Port 與路徑並預覽完整網址，按「確認建立」才會新增；略過不會寫入任何資料，已經有的內網直接連線不會再被建議。若同一網址已有外網紀錄，確認後會沿用該網址新增內網路徑。

**範例：主頁與 API 分在不同路徑**。站台 `app.example.com` 的 Location `/` 指向前端、`/api/` 指向後端，登記網址 `https://app.example.com/` 經此站台後：

- 前端的存取網址是 `https://app.example.com/`，後端是 `https://app.example.com/api/`（入口底下更具體的 Location 會展開成子網址）。
- 若只登記 `https://app.example.com/api/`，則以最長前綴比對到 `/api/`，前端不會被列為這個入口的目標。
- 只填 upstream 位址、沒有綁服務的 Location，追蹤會停在站台，不猜測服務。

**範例：主頁與 API 分在不同網域**。`https://www.example.com/` 與 `https://api.example.com/` 各自用路徑指向同一個服務時，服務會列出兩個網址與各自的連線方式，用任一網域都搜尋得到。

**範例：Split DNS**。同一個 `https://home.example.com/`，內網 DNS 直接解析到 Nginx，外網經 Cloudflare Tunnel 再到 Nginx：只建立一個網址，加兩條路徑——內網「Nginx」選站台，外網「Tunnel + Nginx」選通道、內部位址 `http://192.168.50.10:80` 與站台（輸入內部位址時會建議匹配的站台）。服務顯示「內外網皆可」；刪除外網路徑後變成「僅內網」。

**關聯圖的「存取路徑」**與服務頁、設備頁、Tunnel 頁使用同一套推導，同一條路徑在各畫面追到的目標一致：每條路徑各自畫出經過的 Cloudflare Proxy（只有橘雲才有）、Tunnel、站台與 Location，再接到共用的服務與主機，所以多個網址共用同一個 Tunnel 時不會交叉串錯；Tunnel 跑在哪些主機（Connector）以虛線另外標示，不算轉送的一段；沒有綁服務的規則或內部位址停在已知位址。手機可切換成階層清單，資料與圖相同。

#### IP 位址核對

設備的配置 IP 改變後，存取網址頁會列出仍寫著舊 IP 的紀錄。只比對有明確主機關聯的三類位址，並以設備在 HearthIndex「已配置」的 IP 為準（掃描觀測到的變動不算換址）：

- 直接連線的網址與內部位址：對照路徑指定服務的主機。
- Nginx Location 的 upstream：對照規則綁定服務的主機。
- Tunnel 的內部位址：直連服務時對照服務主機；經 Nginx 時對照站台主機（不是 Connector 或後端服務）。

網域、容器名稱、`localhost`、回環位址、沒有服務關聯或主機沒有任何配置 IP 的紀錄都不會提示；主機多了一個 IP 而舊 IP 仍在配置中也不算差異。每筆差異可以：

- **更新本機紀錄**：選一個候選 IP，確認前會預覽完整的新位址；只替換主機 IP，協定、Port 與路徑不變。直接連線的網址改變時，只把這一條路徑移到新網址（已有相同網址就沿用），同網址的其他路徑留在原址；新網址已有完全相同的路徑會被拒絕且不做任何修改。
- **保留原值**：例如外網 NAT 對應的預期差異。同一差異不再提示，可在「顯示已保留」中隨時改為更新；主機配置再次改變時會重新比對。

> [!NOTE]
> 這裡只更新 HearthIndex 自己的紀錄，不會連到路由器、Nginx、Cloudflare 或 DNS，也不會改動已存檔的設定版本。實際的設定仍需要你自行修改。

API 範例：

```bash
# 新增網址並同時建立兩條路徑（任何一條不合法就整筆不寫入）
curl -b cookies.txt -X POST http://localhost:8470/api/access-endpoints \
  -H 'Content-Type: application/json' \
  -d '{"url": "https://home.example.com", "routes": [
        {"scope": "internal", "method": "nginx", "nginx_site_id": 3},
        {"scope": "external", "method": "tunnel_nginx", "tunnel_id": 1,
         "nginx_site_id": 3, "internal_address": "http://192.168.50.10:80",
         "dns_provider": "cloudflare", "access_protected": true}]}'

# 某條路徑實際抵達的位置（每個目標一列：網址 → Tunnel → 站台 → Location → 服務 → 主機）
curl -b cookies.txt http://localhost:8470/api/access-routes/5/path

# 外網可達且經 Tunnel 的服務
curl -b cookies.txt 'http://localhost:8470/api/services?scope=external&via=tunnel'
```

IP 位址核對的 API：

```bash
# 目前的差異（加 include_held=true 一併列出已保留的）
curl -b cookies.txt http://localhost:8470/api/address-reviews
# 以候選 IP 更新本機紀錄，或保留原值
curl -b cookies.txt -X POST http://localhost:8470/api/address-reviews/apply \
  -H 'Content-Type: application/json' \
  -d '{"kind": "location", "record_id": 4, "field": "upstream", "ip": "192.168.50.32"}'
curl -b cookies.txt -X POST http://localhost:8470/api/address-reviews/hold \
  -H 'Content-Type: application/json' \
  -d '{"kind": "route", "record_id": 7, "field": "internal_address"}'
```

#### Nginx Location 規則

一個站台可以依路徑把請求轉到不同目標，在站台詳細頁的「Location 規則」逐條新增、編輯或刪除。每條規則包含：

- **路徑前綴**：以 `/` 開頭，例如 `/`、`/api/`。同一站台內不可重複，大小寫與結尾斜線照原樣保存（`/api` 與 `/api/` 是兩條規則）。
- **upstream 位址**：`http://` 或 `https://` 開頭，可填 IP、主機名稱、容器名稱或 `localhost`，可加 Port 與路徑，例如 `http://192.168.50.10:3000`、`http://socket:9000`。不能包含帳號密碼。
- **對應服務**（選填）：選了服務後，系統依服務所在主機的每個 IP 和服務 Port 列出建議位址，按「採用」才會填入，不會覆蓋已填寫的位址。

位址與服務至少要填一項。服務頁的「反向代理」只列出明確綁定該服務的規則，只填位址的規則不會被猜成某個服務。

存取網址經過站台時，依網址路徑做最長前綴比對，並展開入口底下更具體的規則（見上方「主頁與 API」範例）。從舊版升級時，原本設定了 upstream 服務的站台會轉成一條只有服務、沒有位址的 `/` 規則。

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
- 設備詳細頁會列出部署在該設備上的通道；仍有 Connector 的設備不能刪除。
- Tunnel 詳細頁列出經過此通道的存取網址與完整追蹤，可帶入此通道新增存取網址。仍有存取網址使用的通道不能刪除；解除後刪除會一併刪除它的 Connector 與設定版本，設備與網址不受影響。

> [!IMPORTANT]
> **從舊版升級**：每條通道原本的執行主機與安裝方式會轉成第一台 Connector，通道 ID、網址、備註與設定版本都保留。舊版的「憑證存放位置」欄位會**直接刪除**，不會搬到備註或其他欄位；若仍需要這些紀錄，請在升級前另外抄下。這項移除無法還原，降版只能還原第一台 Connector 的主機，要完整回復請使用升級前備份的資料目錄與映像。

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

#### 升級到存取網址版本前的備份與回退

這個版本把 Tunnel 的公開網址與服務手填的「對外方式／直接公開網址」轉成獨立的**存取網址與路徑**，轉換後舊的公開網址表與服務欄位會移除。轉換規則：

- 每個 Tunnel 公開網址成為 `https://<主機名稱>/` 的外網路徑，保留通道、經由的 Nginx 站台、手選的服務、內部位址、Access 保護與備註；DNS 代管記為「不詳」。
- 服務的直接公開網址成為外網直接連線；與 Tunnel 公開網址等價的網址合併成同一個入口，各自保留路徑。
- 無法唯一判斷的舊紀錄不會被猜測，而是列為**待確認紀錄**，保留原值與參照，核對後再轉成路徑：
  - 公開網址手選的服務與經由站台的根路徑 `/` 規則指向不同服務（衝突）。
  - 主機名稱或直接公開網址無法成為網址（例如萬用字元、含帳密或查詢字串）。
  - 宣告「直接開 Port」卻沒有網址，或宣告「經 Tunnel」卻沒有任何公開網址指向它。
- 原本「不對外」且沒有任何網址的服務，升級後顯示「未設定存取網址」。

升級步驟：

```bash
docker compose stop hearthindex
# 備份整個資料目錄（資料庫與附件）；--volumes-from 直接取用容器掛載的 volume，不必知道 Compose 加上的名稱前綴
docker run --rm --volumes-from hearthindex -v "$PWD":/backup alpine \
  tar czf /backup/hearthindex-before-access.tgz -C /data .
# 重建會覆蓋 hearthindex:latest，先替目前的映像另加標籤以便回退
docker tag hearthindex:latest hearthindex:before-access
docker compose up -d --build
```

回退時不要只換回舊映像：多條路徑、內網路徑與待確認紀錄無法以舊結構表示，降版會遺失資料。請停止容器、把備份還原回 volume，再以升級前的映像啟動：

```bash
docker compose stop hearthindex
docker run --rm --volumes-from hearthindex -v "$PWD":/backup alpine \
  sh -c 'rm -rf /data/* && tar xzf /backup/hearthindex-before-access.tgz -C /data'
docker tag hearthindex:before-access hearthindex:latest
docker compose up -d --no-build
```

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
