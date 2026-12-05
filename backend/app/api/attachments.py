"""Upload, preview and delete chat attachments. Everything is scoped to the signed-in user."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_user
from app.db import models as m
from app.db.session import get_session
from app.services import attachments as svc

router = APIRouter(tags=["attachments"])


def public(a: m.Attachment) -> dict:
    return {"id": a.id, "filename": a.filename, "mime": a.mime, "kind": a.kind, "size": a.size,
            "chars": len(a.extracted_text) if a.extracted_text is not None else None, "truncated": a.truncated}


@router.post("/attachments", status_code=201)
async def upload(file: UploadFile = File(...), user: m.User = Depends(current_user),
                 session: AsyncSession = Depends(get_session)):
    # Read at most one byte over the largest allowed size, so an oversized upload is refused without buffering it all.
    data = await file.read(svc.MAX_DOC_BYTES + 1)
    await svc.cleanup_stale(session, user.id)
    try:
        att = await svc.save_upload(session, user.id, file.filename or "file", data)
    except svc.AttachmentError as e:
        raise HTTPException(422, str(e)) from e
    return public(att)


async def _own(session: AsyncSession, user: m.User, att_id: str) -> m.Attachment:
    att = await session.get(m.Attachment, att_id)
    if att is None or att.user_id != user.id:
        raise HTTPException(404, "File not found")
    return att


@router.get("/attachments/{att_id}/content")
async def content(att_id: str, user: m.User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """Image preview only. Documents are never served back, so no uploaded markup is ever rendered."""
    att = await _own(session, user, att_id)
    if att.kind != "image":
        raise HTTPException(404, "No preview for this file")
    data = svc.read_bytes(att)
    if data is None:
        raise HTTPException(404, "File not found")
    return Response(data, media_type=att.mime, headers={
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600",
        "Content-Security-Policy": "default-src 'none'; sandbox"})


@router.delete("/attachments/{att_id}", status_code=204)
async def remove(att_id: str, user: m.User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    att = await _own(session, user, att_id)
    if att.message_id is not None:
        raise HTTPException(409, "This file was already sent. Delete the conversation to remove it.")
    svc.delete_file(att)
    await session.delete(att)
    await session.commit()
