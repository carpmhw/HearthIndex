# 升級須知

HearthIndex 啟動時會自動套用資料庫遷移。下列版本會轉換或刪除既有資料，**無法完整降版**；升級前請先照「[備份與回退](#備份與回退)」備份資料目錄並保留舊映像。

從較舊的版本一次升到最新版時，下列轉換會依序全部套用。

## Nginx Location 規則

站台的單一「upstream 服務」改為多條 Location 規則（API 移除 `upstream_service_id`／`upstream`，改用 `locations` 與 `/api/nginx-sites/{id}/locations`、`/api/nginx-locations/{id}`）。

- 原本設定了 upstream 服務的站台，轉成一條只有服務、沒有位址的 `/` 規則；沒有 upstream 的站台維持沒有規則。
- 站台 id、公開網址的參照與設定版本都不變。
- 降版只能還原 `/` 規則的服務，其他路徑與位址會遺失。

## Cloudflare Tunnel Connector

Tunnel 的執行主機與安裝方式改記在多台 Connector（API 移除 `host_device_id`、`install_method`、`credentials_location`，改用 `connectors`）。

- 每條通道原本的執行主機與安裝方式，轉成第一台 Connector；通道 id、網址、備註與設定版本都保留。
- 設定方式的預設值改為 Cloudflare Dashboard，既有通道的設定方式不變。
- **「憑證存放位置」欄位直接刪除**，不會搬到備註或其他欄位。若仍需要這些紀錄，請在升級前另外抄下。
- 降版只能還原第一台 Connector 的主機，憑證存放位置無法還原。

## 存取網址

Tunnel 的公開網址與服務手填的「對外方式／直接公開網址」，轉成獨立的存取網址與路徑；舊的公開網址表與服務欄位移除（API 移除 `/api/tunnels/{id}/hostnames`、`/api/tunnel-hostnames/*`，服務移除 `exposure`、`direct_public_url`、`public_urls`、`missing_tunnel_hostname`，改用 `access` 摘要與 `/api/access-*`）。

- 每個 Tunnel 公開網址成為 `https://<主機名稱>/` 的外網路徑，保留通道、經由的 Nginx 站台、手選的服務、內部位址、Access 保護與備註；DNS 代管記為「不詳」。
- 服務的直接公開網址成為外網直接連線；與 Tunnel 公開網址等價的網址合併成同一個入口，各自保留路徑。
- 原本「不對外」且沒有任何網址的服務，升級後顯示「未設定存取網址」。
- 無法唯一判斷的舊紀錄不會被猜測，而是列為**待確認紀錄**（存取網址頁上方），保留原值與參照，核對後再轉成路徑，或捨棄：
  - 公開網址手選的服務，與經由站台的根路徑 `/` 規則指向不同服務（衝突）。
  - 主機名稱或直接公開網址無法成為網址（例如萬用字元、含帳密或查詢字串）。
  - 宣告「直接開 Port」卻沒有網址，或宣告「經 Tunnel」卻沒有任何公開網址指向它。
- 待確認紀錄不計入服務的存取摘要，但被它參照的服務、站台與 Tunnel 不能刪除。
- 內網路徑、非根路徑與多條路徑無法以舊結構表示，降版會遺失。

IP 位址核對的「保留原值」紀錄是之後才新增的可空欄位，升級時不會改動任何既有位址。

## 服務連接埠

服務的單一 Port 改為多筆連接埠，每筆有用途、主機 Port、容器 Port、傳輸協定、應用協定與備註（API 移除服務的 `port`，改用 `ports` 陣列；仍送出 `port` 的寫入會回 422，不會被忽略）。存取路徑與 Nginx Location 新增選填的 `service_port_id`，指定目標服務埠。

- 有 Port 的服務轉成**一筆**主機埠，例如 `port: 3000` 變成 `{"host_port": 3000, "container_port": null, "transport": "unspecified", "app_protocol": "unspecified", "purpose": null}`；不猜測容器埠、用途或協定。
- 沒有 Port 的服務升級後沒有任何埠。
- 存取網址、路徑與 Location 都照原值保留，也不會自動指定目標埠。
- 內網網址與 upstream 位址的建議只採用應用協定為 HTTP／HTTPS 的主機埠，因此升級後的舊埠在補上應用協定前**不會出現建議**；既有網址仍可照常開啟，也可以手動登記。
- 降版只能放回每個服務第一筆有主機埠的埠號，其餘埠、容器映射、協定、用途，以及路徑與 Location 指定的目標埠都會遺失。需要完整資料請還原升級前的備份。

## 服務關聯的資料流向

關聯類型新增「預設資料流向」（API 欄位 `default_flow`），服務關聯新增可空的個別覆寫 `flow_override` 與計算後的 `effective_flow`；新增內建類型「資料寫入」（代碼 `data_write`）。關聯的來源、目標、目標埠與路徑都不變。

- 內建類型依**代碼**設定初值，即使已改過名稱也一樣；之後可在類型管理修改：
  - 正向：代理轉發、通知發送、資料寫入、訊息佇列
  - 反向：監控採集、資料查詢
  - 雙向：API 呼叫、資料庫、快取、健康檢查、網路閘道、身分驗證
  - 無方向：共用網路、其他，以及所有自訂類型
- 既有關聯全部「跟隨類型預設」，之後修改類型預設會連動；需要例外時再逐筆指定。
- 「資料寫入」排在「其他」之前，其他與自訂類型的排序順延一位。若已有名為「資料寫入」的自訂類型，它保留原名、id 與關聯，仍是自訂類型（無方向）；新的內建類型改名為「資料寫入（內建）」，仍衝突時再加流水號，例如「資料寫入（內建）2」。可自行合併後刪除不用的自訂類型。
- 降版會遺失所有流向設定，並**刪除「資料寫入」類型及使用它的關聯**。需要完整資料請還原升級前的備份與配對映像。

## 備份與回退

所有資料都在容器的 `/data`（資料庫與附件）。以下指令用 `--volumes-from` 直接取用容器掛載的 volume，不必知道 Compose 加上的 volume 名稱前綴。

升級：

```bash
docker compose stop hearthindex
# 備份整個資料目錄（資料庫與附件）
docker run --rm --volumes-from hearthindex -v "$PWD":/backup alpine \
  tar czf /backup/hearthindex-before-upgrade.tgz -C /data .
# 重建會覆蓋 hearthindex:latest，先替目前的映像另加標籤以便回退
docker tag hearthindex:latest hearthindex:before-upgrade
docker compose up -d --build
```

回退時不要只換回舊映像，資料庫已經轉換過。請停止容器、把備份還原回 volume，再以升級前的映像啟動：

```bash
docker compose stop hearthindex
docker run --rm --volumes-from hearthindex -v "$PWD":/backup alpine \
  sh -c 'rm -rf /data/* && tar xzf /backup/hearthindex-before-upgrade.tgz -C /data'
docker tag hearthindex:before-upgrade hearthindex:latest
docker compose up -d --no-build
```
