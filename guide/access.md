# 服務、反向代理與存取網址

服務、Nginx 站台、Cloudflare Tunnel 與存取網址都是手動紀錄，HearthIndex 不會連到 Nginx 或 Cloudflare。服務的對外範圍與連線方式不需要手填，而是由存取網址的路徑推導；服務頁、設備頁、Tunnel 頁與關聯圖使用同一套推導，同一條路徑在各畫面追到的目標一致。

閱讀順序：先登記 [Nginx 站台](#nginx-站台與-location-規則) 與 [Tunnel](#cloudflare-tunnel-與-connector)，再用 [存取網址](#存取網址) 把入口串起來。

## Nginx 站台與 Location 規則

一個站台可以依路徑把請求轉到不同目標，在站台詳細頁逐條維護「Location 規則」。每條規則有：

- **路徑前綴**：以 `/` 開頭，例如 `/`、`/api/`；站內不可重複，大小寫與結尾斜線照原樣保存。
- **upstream 位址**：IP、主機名稱、容器名稱或 `localhost`，可加 Port 與路徑，例如 `http://socket:9000`。
- **對應服務**（選填）：選了服務會依服務主機的每個 IP 與 Port 列出建議位址，按「採用」才會填入。

位址與服務至少填一項。服務頁的「反向代理」只列出明確綁定該服務的規則；只填位址的規則不會被猜成某個服務。

## Cloudflare Tunnel 與 Connector

Tunnel 記錄通道本身：名稱、Tunnel ID（選填，UUID）、設定方式（預設 **Cloudflare Dashboard**，用本機 `config.yml` 管理的選「本機 config.yml」）、建立日與備註。

哪台主機在跑 cloudflared 記在 **Connector**，同一條通道可以有多台互為備援。每台填執行設備與安裝方式（Docker／系統服務），本機 config.yml 管理的通道還可以填設定檔路徑。

- 每條通道至少要有一台 Connector。從本機 config.yml 切回 Dashboard 時，會先詢問是否清除已填的設定檔路徑。
- 設備頁列出部署在該設備上的 Connector；仍有 Connector 的設備不能刪除。
- Tunnel 頁列出經過此通道的存取網址與完整追蹤，可帶入此通道新增網址。仍有存取網址使用的通道不能刪除。

## 存取網址

側欄的「存取網址」集中管理內網與外網的 HTTP／HTTPS 入口。一個網址（協定＋網域或 IP＋Port＋路徑）只登記一次，底下可以有多條**路徑**，各自記錄：

| 項目 | 內容 |
| --- | --- |
| 網路 | 內網或外網 |
| 連線方式 | **直接連線**（服務及／或內部位址）、**Nginx**（站台）、**Tunnel**（通道、cloudflared 轉送的內部位址、選填服務）、**Tunnel + Nginx**（通道、內部位址、站台）。經過站台時，服務由 Location 規則決定 |
| DNS 代管 | 網域才有：Cloudflare、內部 DNS、其他或不詳。Cloudflare DNS 的直接連線與 Nginx 要選橘雲（Proxy）或灰雲（僅 DNS）；Tunnel 一律經 Cloudflare |
| Access 保護 | 網域才有 |

網址會正規化（協定與網域轉小寫、補預設 Port），所以 `https://App.example.com` 與 `https://app.example.com:443/` 是同一個網址；路徑區分大小寫。新增等價網址時會提示既有紀錄，可以直接把路徑加到既有網址。刪除網址只會連帶刪除它的路徑；仍被路徑使用的服務、站台與 Tunnel 不能刪除。

**服務的存取摘要**：服務頁依路徑顯示「未設定存取網址／僅內網／僅外網／內外網皆可」與所有連線方式；「未設定」只代表還沒登記，不代表不對外。服務清單可依存取範圍（未設定、內網可達、外網可達、內外網皆可）與連線方式（直接連線、經 Nginx、經 Tunnel，後兩者都包含 Tunnel + Nginx）篩選；兩者同時選時，必須是同一條路徑同時符合（篩選列的 ? 按鈕也有這段說明）。

**服務清單的呈現**：每筆服務依序顯示名稱、部署方式與範圍摘要、執行主機與 Port，接著逐條列出入口。每條路徑各佔一列，網址前標示「內網／外網」（以顏色區分）與連線方式；同一個網址有兩條路徑（例如內網直接連線、外網經 Nginx）時會列成兩列，不會合併。同名服務可從主機分辨；還沒登記入口的服務顯示「未設定存取網址」。清單可切換「卡片」或「列表」，兩者是同一份結果與順序，選擇會在本次瀏覽分頁保留，清除篩選不影響檢視方式；手機上的列表每筆改為附欄名的堆疊列。

**內網網址建議**：服務的主機有配置 IP 且服務有 Port 時，服務頁會建議內網直接連線。可選 IP、改協定、Port 與路徑並預覽，按「確認建立」才會新增；略過不寫入任何資料，已有的內網直接連線不會再被建議。

### 範例：主頁與 API 分在不同路徑

站台 `app.example.com` 的 Location `/` 指向前端、`/api/` 指向後端，登記 `https://app.example.com/` 經此站台：

- 前端的網址是 `https://app.example.com/`，後端是 `https://app.example.com/api/`（入口底下更具體的規則會展開成子網址）。
- 若只登記 `https://app.example.com/api/`，以最長前綴比對到 `/api/`，前端不會列為這個入口的目標。
- 只填位址、沒有綁服務的規則，追蹤停在已知位址。

### 範例：主頁與 API 分在不同網域

`https://www.example.com/` 與 `https://api.example.com/` 各自用路徑指向同一個服務時，服務列出兩個網址與各自的連線方式，用任一網域都搜尋得到。

### 範例：Split DNS

`https://home.example.com/` 在內網直接解析到 Nginx，外網經 Cloudflare Tunnel 再到 Nginx：只建立一個網址，加兩條路徑——內網「Nginx」選站台；外網「Tunnel + Nginx」選通道、內部位址 `http://192.168.50.10:80` 與站台（輸入內部位址時會建議匹配的站台）。服務顯示「內外網皆可」，刪除外網路徑後變成「僅內網」。

### 待確認紀錄

從舊版升級時無法唯一判斷的舊入口，會列在存取網址頁上方的「待確認」。它們不計入服務摘要，可以核對後建立路徑，或捨棄不再適用的紀錄。轉換規則見 [UPGRADING.md](../UPGRADING.md#存取網址)。

## IP 位址核對

設備的配置 IP 改變後，存取網址頁會列出仍寫著舊 IP 的紀錄。只比對有明確主機關聯的三類位址，以設備在 HearthIndex「已配置」的 IP 為準（掃描觀測到的變動不算）：

- 直接連線的網址與內部位址：對照路徑指定服務的主機。
- Location upstream：對照規則綁定服務的主機。
- Tunnel 的內部位址：直連服務時對照服務主機；經 Nginx 時對照站台主機。

網域、容器名稱、`localhost`、回環位址、沒有服務關聯或主機沒有配置 IP 的紀錄不會提示；主機多了一個 IP 而舊 IP 仍在配置中也不算差異。每筆差異可以：

- **更新本機紀錄**：選候選 IP 並預覽，只替換主機 IP，協定、Port 與路徑不變。直接連線的網址改變時，只把這條路徑移到新網址，同網址的其他路徑留在原址。
- **保留原值**：例如外網 NAT 的預期差異。同一差異不再提示，可在「顯示已保留」中改為更新；主機配置再次改變時會重新比對。

> [!NOTE]
> 這裡只更新 HearthIndex 自己的紀錄，不會連到路由器、Nginx、Cloudflare 或 DNS，也不會改動已存檔的設定版本。實際的設定仍需要自行修改。

## 存取路徑圖

關聯圖的「存取路徑」中，每條路徑各自畫出經過的 Cloudflare Proxy（只有橘雲才有）、Tunnel、站台與 Location，再接到共用的服務與主機，所以多個網址共用同一個 Tunnel 時不會交叉串錯。Tunnel 跑在哪些主機（Connector）以虛線另外標示，不算轉送的一段。手機可切換成階層清單，資料與圖相同。

## 設定內容與機密檢查

Tunnel 與 Nginx 的設定內容可以貼上存檔，每次修改保留一個版本並可檢視差異，但系統**不保存任何機密**。設定內容、Tunnel 與 Connector 的備註、設定檔路徑、Location 與存取路徑的位址在存檔前都會檢查並拒絕：

- 私鑰區塊（`-----BEGIN ... PRIVATE KEY-----`）
- Tunnel 憑證 JSON 中的 `TunnelSecret`
- `cloudflared ... --token <token>` 或 `TUNNEL_TOKEN=<token>`
- 以 `eyJ` 開頭的長 token 字串
- 明文的 `Authorization "Basic ..."` 標頭

只引用憑證檔路徑是允許的，例如 `credentials-file: /etc/cloudflared/<id>.json`。命中時會指出是第幾行並請你移除，不會回顯該內容。

> [!TIP]
> Token 與 credentials JSON 請放在密碼管理器。這項檢查只為避免手滑，貼上前仍請自行確認。

## API

完整 API 文件（OpenAPI）見部署後的 `http://<主機 IP>:8470/api/docs`；實際呼叫 API 仍需先登入取得 session。
