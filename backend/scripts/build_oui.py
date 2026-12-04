"""下載 IEEE MA-L（OUI）清單並轉成「前綴六碼<TAB>廠牌」的精簡對照檔，供執行期離線查詢 MAC 廠牌。

用法：python scripts/build_oui.py <輸出路徑>
映像建置時執行；下載失敗或內容異常時以非零結束碼中止建置，避免映像缺少對照檔。
"""

import csv
import io
import sys
import urllib.request
from pathlib import Path

SOURCE = "https://standards-oui.ieee.org/oui/oui.csv"
# IEEE 會拒絕沒有 User-Agent 的請求
USER_AGENT = "HearthIndex-build/1.0"
MIN_ENTRIES = 10000


# 下載、解析並寫出對照檔；回傳筆數。
def main(output: Path) -> int:
    request = urllib.request.Request(SOURCE, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=120) as response:
        text = response.read().decode("utf-8")
    rows = {}
    for row in csv.DictReader(io.StringIO(text)):
        prefix = row["Assignment"].strip().upper()
        vendor = " ".join(row["Organization Name"].split())
        if len(prefix) == 6 and vendor:
            rows[prefix] = vendor
    if len(rows) < MIN_ENTRIES:
        raise SystemExit(f"OUI 清單筆數異常：{len(rows)}")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("".join(f"{p}\t{v}\n" for p, v in sorted(rows.items())), encoding="utf-8")
    return len(rows)


if __name__ == "__main__":
    print(f"寫出 {main(Path(sys.argv[1]))} 筆 OUI")
