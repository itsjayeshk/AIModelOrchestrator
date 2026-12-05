"""Chat endpoint: Server-Sent Events carrying live trace events, real token deltas (Direct only),
and the final persisted message with Execution Details."""
from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import current_user, user_manager
from app.core.logging import get_logger
from app.core.redaction import redact
from app.core.timeutil import iso_utc
from app.db import models as m
from app.db.session import session_scope
from app.orchestration.engine import Orchestrator
from app.orchestration.strategies import get_strategy
from app.orchestration.strategies.base import ConfigurationError
from app.orchestration.types import ModelRef, TraceEvent
from app.providers.capabilities import image_support
from app.providers.manager import ProviderManager
from app.services import attachments as attsvc
from app.services import config_store as cs
from app.services import keys as keysvc
from app.services.persistence import load_trace, save_outcome, summarize

router = APIRouter(tags=["chat"])
log = get_logger("chat")
MAX_HISTORY_CHARS = 60_000


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=20_000)
    conversation_id: str | None = None
    strategy: str | None = None
    direct_model: ModelRef | None = None
    attachment_ids: list[str] = Field(default_factory=list, max_length=attsvc.MAX_PER_MESSAGE)


def models_to_call(strategy_id: str, config) -> list[ModelRef]:
    """Models a strategy will certainly use (the Auto router picks per message and handles fallbacks itself)."""
    if strategy_id == "auto_router":
        return []
    if strategy_id == "direct":
        ref = config.direct_model or (config.cheap_models[0] if config.cheap_models else None)
        return [ref] if ref else []
    return [*config.cheap_models, *([config.strong_model] if config.strong_model else [])]


def build_prompt(history: list[tuple[str, str]], message: str) -> str:
    """Providers take a single prompt, so prior turns are flattened into it (documented limitation)."""
    if not history:
        return message
    lines, size = [], 0
    for role, content in reversed(history):
        line = f"{'User' if role == 'user' else 'Assistant'}: {content}"
        size += len(line)
        if size > MAX_HISTORY_CHARS:
            break
        lines.append(line)
    convo = "\n\n".join(reversed(lines))
    return f"Conversation so far:\n\n{convo}\n\nUser: {message}\n\nReply to the last user message."


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _event_payload(e: TraceEvent) -> dict:
    return {"seq": e.seq, "kind": e.kind, "detail": e.detail, "at": iso_utc(e.at)}


@router.post("/chat/stream")
async def chat_stream(body: ChatRequest, request: Request, user: m.User = Depends(current_user),
                      mgr: ProviderManager = Depends(user_manager)):
    # ---- resolve configuration and conversation before streaming starts, so errors are plain HTTP ----
    async with session_scope() as s:
        settings = await cs.get_user_settings(s, user.id)
        strategy_id = body.strategy or settings.default_strategy
        try:
            get_strategy(strategy_id)
        except ConfigurationError as e:
            raise HTTPException(422, str(e)) from e
        try:
            config = await cs.build_config(s, user.id, settings, body.direct_model, strategy_id)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        registry = await cs.load_registry(s, user.id, await keysvc.available_providers(s, user.id))
        try:
            atts = await attsvc.claim(s, user.id, body.attachment_ids)
            images = attsvc.images_for(atts)
        except attsvc.AttachmentError as e:
            raise HTTPException(422, str(e)) from e
        if images:
            blocked = [r.key for r in models_to_call(strategy_id, config)
                       if image_support(r.provider, r.model_id) == "no"]
            if blocked:
                raise HTTPException(422, "These models do not accept images: " + ", ".join(blocked) +
                                    ". Choose models that can see images, or remove the image.")
        doc_text = attsvc.document_block(atts)
        if body.conversation_id:
            conv = await s.get(m.Conversation, body.conversation_id)
            if conv is None or conv.user_id != user.id:
                raise HTTPException(404, "Conversation not found")
        else:
            conv = m.Conversation(user_id=user.id, title=body.message.strip().replace("\n", " ")[:60])
            s.add(conv)
            await s.flush()
        prior = (await s.execute(select(m.Message).where(m.Message.conversation_id == conv.id)
                                 .order_by(m.Message.created_at))).scalars().all()
        history = [(x.role, x.content) for x in prior if not x.is_error]
        user_msg = m.Message(conversation_id=conv.id, role="user", content=body.message)
        s.add(user_msg)
        await s.flush()
        for a in atts:
            a.message_id = user_msg.id
        await s.commit()
        conv_id, user_id = conv.id, user_msg.id

    # Files apply to the message they are attached to; earlier turns in `history` are text only.
    prompt = build_prompt(history, f"{doc_text}\n\n{body.message}" if doc_text else body.message)
    orchestrator = Orchestrator(mgr, registry)
    queue: asyncio.Queue[str | None] = asyncio.Queue()
    streaming = strategy_id == "direct"

    async def sink(ev: TraceEvent):
        await queue.put(sse("trace", _event_payload(ev)))

    async def delta(text: str):
        await queue.put(sse("delta", {"text": text}))

    async def worker():
        try:
            outcome = await orchestrator.run(prompt, strategy_id, config, sink,
                                             delta if streaming else None, query=body.message,
                                             images=images)
        except ConfigurationError as e:
            await queue.put(sse("error", {"message": str(e), "kind": "configuration"}))
            return
        except Exception as e:  # noqa: BLE001 - never leak internals
            log.error("chat_worker_failed", error_type=type(e).__name__, detail=redact(str(e)))
            await queue.put(sse("error", {"message": "Unexpected error while handling the request."}))
            return
        async with session_scope() as s:
            content = outcome.final_answer if outcome.final_answer is not None else \
                f"Request failed: {outcome.error or 'unknown error'}"
            msg = m.Message(conversation_id=conv_id, role="assistant", content=content,
                            is_error=outcome.final_answer is None)
            s.add(msg)
            await s.flush()
            trace = await save_outcome(s, outcome, msg.id, user.id)
            conv = await s.get(m.Conversation, conv_id)
            if conv:
                conv.updated_at = msg.created_at
            await s.commit()
            full = await load_trace(s, trace.id)
            payload = {"conversation_id": conv_id, "message": {
                "id": msg.id, "role": "assistant", "content": content, "is_error": msg.is_error,
                "created_at": iso_utc(msg.created_at), "execution": summarize(full)}}
        await queue.put(sse("final", payload))

    async def stream():
        yield sse("meta", {"conversation_id": conv_id, "user_message_id": user_id,
                           "strategy": strategy_id, "streams_tokens": streaming})
        task = asyncio.create_task(worker())
        try:
            while True:
                if await request.is_disconnected():
                    task.cancel()
                    return
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=0.5)
                except TimeoutError:
                    if task.done() and queue.empty():
                        break
                    continue
                yield item
                if item.startswith(("event: final", "event: error")):
                    break
        finally:
            if not task.done():
                task.cancel()  # client stopped generation

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
