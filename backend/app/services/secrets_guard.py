"""機密內容偵測：在保存 Nginx／Tunnel 設定快照或欄位前，擋下明顯的憑證、私鑰與 token。

定位是「防手滑」而非安全邊界：規則以逐行比對為主，誤判時使用者可移除該行後再保存。
只引用憑證檔路徑（例如 `credentials-file: /etc/cloudflared/x.json`）不算機密。
"""

import re

from app.errors import AppError

# (規則名稱, 逐行比對的樣式)
_LINE_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("私鑰", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("Tunnel 憑證（TunnelSecret）", re.compile(r'"?TunnelSecret"?\s*[:=]')),
    ("cloudflared token", re.compile(r"--token[\s=]+\S{20,}")),
    ("cloudflared token", re.compile(r"\bTUNNEL_TOKEN\s*[=:]\s*\S{20,}")),
    ("JWT／Base64 token", re.compile(r"\beyJ[A-Za-z0-9_-]{30,}")),
    (
        "明文 Basic 認證",
        re.compile(r"Authorization\s+\"?Basic\s+[A-Za-z0-9+/=]{8,}", re.IGNORECASE),
    ),
]


# 回傳第一個命中的 (規則名稱, 行號)；沒有命中回傳 None。行號從 1 起算。
def find_secret(text: str) -> tuple[str, int] | None:
    for number, line in enumerate(text.splitlines(), start=1):
        for name, pattern in _LINE_RULES:
            if pattern.search(line):
                return name, number
    return None


# 偵測到機密時拋出 422，指出欄位與行號，並提示改記「存放在哪個密碼管理器項目」。
def ensure_no_secret(text: str | None, field: str) -> None:
    if not text:
        return
    hit = find_secret(text)
    if hit is None:
        return
    name, line = hit
    raise AppError(
        422,
        "secret_detected",
        f"第 {line} 行疑似含有{name}，系統不保存機密。請移除該內容，"
        "改在「憑證存放位置」記錄存放於哪個密碼管理器項目。",
        field=field,
    )
