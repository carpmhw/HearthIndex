"""產生去識別化的 Excel 匯入測試檔 sample.xlsx（4 個分頁，含重複 MAC、不明購買日、只有 IP 的列）。

執行：uv run python tests/fixtures/make_sample.py
"""

from datetime import datetime
from pathlib import Path

from openpyxl import Workbook

HEADERS = ["名稱", "MAC", "保留 IP", "備註", "購買日期", "購買地點"]

SHEETS = {
    "行動裝置": [
        ["手機 A", "a4:83:e7:00:00:01", "192.168.50.50", "", datetime(2023, 3, 5), "電商"],
        ["平板 B", "DA-A1-19-00-00-02", "192.168.50.51", "私人 MAC", "2022/8", "實體店"],
    ],
    "IoT": [
        ["智慧插座", "3C:22:FB:00:00:03", "192.168.50.100", "", "2021", ""],
        ["門鈴", "", "192.168.50.101", "只有 IP", "大概前年", ""],
        ["燈泡", "3C:22:FB:00:00:03", "", "MAC 與插座重複", "", ""],
    ],
    "娛樂": [
        ["客廳電視", "B8:27:EB:00:00:04", "192.168.50.150", "", "2020年5月3日", "家電行"],
        [None, None, None, None, None, None],
    ],
    "設備": [
        ["路由器", "F0:2F:74:00:00:05", "192.168.50.1", "閘道", "2019", "電商"],
        ["NAS", "00:11:32:00:00:06", "192.168.50.10", "", "2021-11-11", "電商"],
    ],
}


# 依 SHEETS 內容寫出測試用 xlsx。
def main() -> None:
    workbook = Workbook()
    workbook.remove(workbook.active)
    for title, rows in SHEETS.items():
        sheet = workbook.create_sheet(title)
        sheet.append(HEADERS)
        for row in rows:
            sheet.append(row)
    workbook.save(Path(__file__).with_name("sample.xlsx"))


if __name__ == "__main__":
    main()
