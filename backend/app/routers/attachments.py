from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db, get_or_404
from app.errors import AppError, not_found
from app.models import Attachment, Device, utcnow
from app.services import attachments as attachment_service

router = APIRouter(tags=["attachments"])
DbSession = Annotated[Session, Depends(get_db)]


class AttachmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    device_id: int
    original_name: str
    content_type: str
    size: int
    description: str | None
    uploaded_at: datetime
    previewable: bool = False


# 附件輸出；標示瀏覽器能否直接預覽（HEIC 不行，只能下載）。
def attachment_out(attachment: Attachment) -> AttachmentOut:
    out = AttachmentOut.model_validate(attachment)
    out.previewable = attachment.content_type in attachment_service.PREVIEWABLE
    return out


@router.get("/devices/{device_id}/attachments", response_model=list[AttachmentOut])
def list_attachments(device_id: int, db: DbSession) -> list[AttachmentOut]:
    get_or_404(db, Device, device_id, "設備")
    rows = db.scalars(
        select(Attachment).where(Attachment.device_id == device_id).order_by(Attachment.uploaded_at)
    )
    return [attachment_out(a) for a in rows]


# 上傳附件：上限 20 MB（超過 413），類型依檔頭判定而非副檔名。
@router.post("/devices/{device_id}/attachments", response_model=AttachmentOut, status_code=201)
def upload_attachment(
    device_id: int,
    file: UploadFile,
    request: Request,
    db: DbSession,
    description: Annotated[str | None, Form(max_length=255)] = None,
) -> AttachmentOut:
    get_or_404(db, Device, device_id, "設備")
    content = file.file.read(attachment_service.MAX_BYTES + 1)
    if len(content) > attachment_service.MAX_BYTES:
        raise AppError(413, "file_too_large", "檔案超過 20 MB")
    content_type = attachment_service.detect_type(content[:16])
    if content_type is None:
        raise AppError(
            422, "unsupported_type", "只支援 PDF、JPEG、PNG、WebP、HEIC 檔案", field="file"
        )
    stored = attachment_service.store(request.app.state.settings.attachments_dir, content)
    attachment = Attachment(
        device_id=device_id,
        stored_name=stored,
        original_name=(file.filename or "附件")[:255],
        content_type=content_type,
        size=len(content),
        description=(description or "").strip() or None,
        uploaded_at=utcnow(),
    )
    db.add(attachment)
    db.commit()
    return attachment_out(attachment)


# 下載或預覽：可預覽的類型預設 inline，帶 download=1 時一律下載；一律加 nosniff 防止瀏覽器猜測類型。
@router.get("/attachments/{attachment_id}")
def download_attachment(
    attachment_id: int, request: Request, db: DbSession, download: bool = False
) -> FileResponse:
    attachment = get_or_404(db, Attachment, attachment_id, "附件")
    path = request.app.state.settings.attachments_dir / attachment.stored_name
    if not path.exists():
        raise not_found("附件檔案")
    inline = not download and attachment.content_type in attachment_service.PREVIEWABLE
    return FileResponse(
        path,
        media_type=attachment.content_type,
        filename=attachment.original_name,
        content_disposition_type="inline" if inline else "attachment",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.delete("/attachments/{attachment_id}", status_code=204)
def delete_attachment(attachment_id: int, request: Request, db: DbSession) -> None:
    attachment = get_or_404(db, Attachment, attachment_id, "附件")
    stored = attachment.stored_name
    db.delete(attachment)
    db.commit()
    attachment_service.remove_files(request.app.state.settings.attachments_dir, [stored])


# 全部附件打包下載：依設備分資料夾、同名檔加序號，串流輸出。
@router.get("/export/attachments")
def export_attachments(request: Request, db: DbSession) -> StreamingResponse:
    entries = attachment_service.archive_entries(db, request.app.state.settings.attachments_dir)
    filename = f"hearthindex-attachments-{utcnow().strftime('%Y%m%d-%H%M%S')}.zip"
    return StreamingResponse(
        attachment_service.stream_zip(entries),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
