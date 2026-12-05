from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import current_user
from app.core.timeutil import iso_utc
from app.db import models as m
from app.db.session import get_session
from app.services import attachments as attsvc
from app.services.persistence import load_trace, summarize

router = APIRouter(tags=["conversations"])


def _conv(c: m.Conversation) -> dict:
    return {"id": c.id, "title": c.title, "created_at": iso_utc(c.created_at),
            "updated_at": iso_utc(c.updated_at)}


async def _owned(session: AsyncSession, user: m.User, cid: str) -> m.Conversation | None:
    c = await session.get(m.Conversation, cid)
    return c if c is not None and c.user_id == user.id else None


@router.get("/conversations")
async def list_conversations(q: str | None = None, limit: int = 100, user: m.User = Depends(current_user),
                             session: AsyncSession = Depends(get_session)):
    stmt = (select(m.Conversation).where(m.Conversation.user_id == user.id)
            .order_by(m.Conversation.updated_at.desc()).limit(min(limit, 500)))
    if q:
        like = f"%{q.strip()}%"
        in_msgs = select(m.Message.conversation_id).where(m.Message.content.ilike(like))
        stmt = stmt.where(m.Conversation.title.ilike(like) | m.Conversation.id.in_(in_msgs))
    return [_conv(c) for c in (await session.execute(stmt)).scalars()]


class TitleBody(BaseModel):
    title: str = Field(min_length=1, max_length=200)


@router.get("/conversations/{cid}")
async def get_conversation(cid: str, user: m.User = Depends(current_user),
                           session: AsyncSession = Depends(get_session)):
    c = (await session.execute(select(m.Conversation).where(
        m.Conversation.id == cid, m.Conversation.user_id == user.id).options(
        selectinload(m.Conversation.messages).selectinload(m.Message.trace)))).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, "Conversation not found")
    from app.api.attachments import public as public_att
    by_msg: dict[str, list[dict]] = {}
    ids = [x.id for x in c.messages]
    if ids:
        rows = (await session.execute(select(m.Attachment).where(m.Attachment.message_id.in_(ids))
                                      .order_by(m.Attachment.created_at))).scalars()
        for a in rows:
            by_msg.setdefault(a.message_id, []).append(public_att(a))
    msgs = []
    for msg in sorted(c.messages, key=lambda x: x.created_at):
        item = {"id": msg.id, "role": msg.role, "content": msg.content, "is_error": msg.is_error,
                "created_at": iso_utc(msg.created_at), "execution": None, "attachments": by_msg.get(msg.id, [])}
        if msg.trace is not None:
            full = await load_trace(session, msg.trace.id)
            item["execution"] = summarize(full) if full else None
        msgs.append(item)
    return {**_conv(c), "messages": msgs}


@router.patch("/conversations/{cid}")
async def rename(cid: str, body: TitleBody, user: m.User = Depends(current_user),
                 session: AsyncSession = Depends(get_session)):
    c = await _owned(session, user, cid)
    if c is None:
        raise HTTPException(404, "Conversation not found")
    c.title = body.title
    await session.commit()
    return _conv(c)


async def _drop_files(session: AsyncSession, id_query, user_id: str) -> None:
    """Remove the stored bytes of attachments about to be deleted with their messages."""
    for att in (await session.execute(select(m.Attachment).where(m.Attachment.id.in_(id_query)))).scalars():
        attsvc.delete_file(att)


@router.delete("/conversations/{cid}", status_code=204)
async def delete_conversation(cid: str, user: m.User = Depends(current_user),
                              session: AsyncSession = Depends(get_session)):
    c = await _owned(session, user, cid)
    if c is None:
        raise HTTPException(404, "Conversation not found")
    await _drop_files(session, select(m.Attachment.id).join(m.Message, m.Attachment.message_id == m.Message.id)
                      .where(m.Message.conversation_id == cid), user.id)
    await session.delete(c)
    await session.commit()


@router.delete("/conversations/{cid}/messages/from/{message_id}", status_code=204)
async def truncate_from(cid: str, message_id: str, user: m.User = Depends(current_user),
                        session: AsyncSession = Depends(get_session)):
    """Delete a message and everything after it (used by edit-and-resend and regenerate)."""
    if await _owned(session, user, cid) is None:
        raise HTTPException(404, "Conversation not found")
    msgs = sorted((await session.execute(select(m.Message).where(m.Message.conversation_id == cid))).scalars(),
                  key=lambda x: x.created_at)
    ids = [x.id for x in msgs]
    if message_id not in ids:
        raise HTTPException(404, "Message not found")
    doomed = ids[ids.index(message_id):]
    # Files on the deleted messages are detached, not destroyed: edit-and-resend and regenerate re-send them.
    await session.execute(update(m.Attachment).where(m.Attachment.message_id.in_(doomed)).values(message_id=None))
    await session.execute(delete(m.Message).where(m.Message.id.in_(doomed)))
    await session.commit()


@router.get("/traces/{trace_id}")
async def get_trace(trace_id: str, user: m.User = Depends(current_user),
                    session: AsyncSession = Depends(get_session)):
    t = await load_trace(session, trace_id)
    if t is None or t.user_id != user.id:
        raise HTTPException(404, "Trace not found")
    return summarize(t)
