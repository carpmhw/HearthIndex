"""設備附件：依檔頭判定類型、以 UUID 檔名存檔、刪除與孤兒檔清理、打包下載。"""

import re
import uuid
import zipfile
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Attachment, Device

MAX_BYTES = 20 * 1024 * 1024
PREVIEWABLE = {"application/pdf", "image/jpeg", "image/png", "image/webp"}
_HEIC_BRANDS = {b"heic", b"heix", b"hevc", b"heim", b"heis", b"mif1", b"msf1"}


# 依檔頭 magic bytes 判定類型，不信任副檔名；不支援的類型回傳 None。
def detect_type(head: bytes) -> str | None:
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[4:8] == b"ftyp" and head[8:12] in _HEIC_BRANDS:
        return "image/heic"
    return None


# 寫入檔案（UUID 檔名）並回傳存檔名稱；目錄不存在時建立。
def store(directory: Path, content: bytes) -> str:
    directory.mkdir(parents=True, exist_ok=True)
    name = uuid.uuid4().hex
    (directory / name).write_bytes(content)
    return name


# 刪除實體檔案；檔案已不存在時忽略（紀錄才是依據）。
def remove_files(directory: Path, stored_names: list[str]) -> None:
    for name in stored_names:
        (directory / name).unlink(missing_ok=True)


# 啟動時清理沒有紀錄對應的檔案（例如刪除設備後刪檔失敗留下的檔案）。
def cleanup_orphans(db: Session, directory: Path) -> int:
    if not directory.exists():
        return 0
    known = set(db.scalars(select(Attachment.stored_name)))
    orphans = [p for p in directory.iterdir() if p.is_file() and p.name not in known]
    for path in orphans:
        path.unlink(missing_ok=True)
    return len(orphans)


_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


# zip 內的資料夾與檔名不可含路徑分隔或控制字元。
def _safe(name: str) -> str:
    return _UNSAFE.sub("_", name).strip(" .") or "未命名"


# 同一資料夾內檔名重複時加上序號：發票.pdf → 發票 (2).pdf。
def _unique(name: str, used: set[str]) -> str:
    candidate, number = name, 2
    stem, dot, ext = name.rpartition(".")
    while candidate in used:
        candidate = f"{stem} ({number}).{ext}" if dot else f"{name} ({number})"
        number += 1
    used.add(candidate)
    return candidate


# 依設備分資料夾的路徑清單 [(zip 內路徑, 實體檔案)]；設備同名時資料夾加上 id 區分。
def archive_entries(db: Session, directory: Path) -> list[tuple[str, Path]]:
    rows = db.execute(
        select(Attachment, Device).join(Device).order_by(Device.name, Device.id, Attachment.id)
    ).all()
    name_counts: dict[str, int] = {}
    for device in {d.id: d for _, d in rows}.values():
        name_counts[device.name] = name_counts.get(device.name, 0) + 1
    used: dict[str, set[str]] = {}
    entries = []
    for attachment, device in rows:
        folder = _safe(device.name)
        if name_counts[device.name] > 1:
            folder = f"{folder} (#{device.id})"
        filename = _unique(_safe(attachment.original_name), used.setdefault(folder, set()))
        path = directory / attachment.stored_name
        if path.exists():
            entries.append((f"{folder}/{filename}", path))
    return entries


class _ChunkWriter:
    """給 zipfile 寫入的不可 seek 串流：寫入的資料暫存後由產生器逐段送出。"""

    def __init__(self) -> None:
        self.chunks: list[bytes] = []

    # 收下 zipfile 寫出的資料。
    def write(self, data: bytes) -> int:
        self.chunks.append(bytes(data))
        return len(data)

    # zipfile 會呼叫 flush；資料已在 chunks 中，不需動作。
    def flush(self) -> None:
        pass

    # 取出目前累積的資料並清空。
    def take(self) -> bytes:
        data = b"".join(self.chunks)
        self.chunks.clear()
        return data


# 串流產生 zip：每寫完一個檔案就送出一段，不在磁碟產生暫存檔。
def stream_zip(entries: list[tuple[str, Path]]) -> Iterator[bytes]:
    writer = _ChunkWriter()
    with zipfile.ZipFile(writer, "w", zipfile.ZIP_STORED) as archive:
        for arcname, path in entries:
            with path.open("rb") as src, archive.open(arcname, "w") as dst:
                while block := src.read(1024 * 1024):
                    dst.write(block)
                    yield writer.take()
            yield writer.take()
    yield writer.take()
