import asyncio
import ipaddress
import json
import logging
from contextlib import asynccontextmanager, closing
from threading import Event
from typing import Any, AsyncIterator

import psycopg
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator

from src.agent import stream_agent
from src.config import get_setting
from src.quota import reserve_request
from src.tracing import flush_langfuse

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    try:
        yield
    finally:
        await asyncio.to_thread(flush_langfuse)


app = FastAPI(title="NYC Collision Analysis Agent", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "https://nyc-collision-agent.vercel.app"],
    allow_methods=["POST"],
    allow_headers=["Content-Type"],
)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)

    @field_validator("question")
    @classmethod
    def question_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Question must not be blank.")
        return value


def _trusted_proxy_count() -> int:
    value = get_setting("TRUSTED_PROXY_COUNT", "1")
    try:
        count = int(value)
    except ValueError as exc:
        raise RuntimeError("TRUSTED_PROXY_COUNT must be a non-negative integer.") from exc
    if count < 0:
        raise RuntimeError("TRUSTED_PROXY_COUNT must be a non-negative integer.")
    return count


def _client_ip(request: Request) -> str:
    """Return the client IP that the nearest trusted proxy observed.

    Each proxy appends the address it received the request from to the end of
    X-Forwarded-For, and clients can put anything at the start. Cloud Run's
    front end is one trusted proxy, so the client is the last entry; with an
    external load balancer in front of Cloud Run, set TRUSTED_PROXY_COUNT=2.
    With TRUSTED_PROXY_COUNT=0 the header is ignored.
    """
    proxies = _trusted_proxy_count()
    forwarded_for = request.headers.get("x-forwarded-for")
    if proxies and forwarded_for is not None:
        entries = [entry.strip() for entry in forwarded_for.split(",")]
        raw_ip = entries[-proxies] if len(entries) >= proxies else ""
    else:
        raw_ip = request.client.host if request.client is not None else ""
    return ipaddress.ip_address(raw_ip).compressed


def _sse(event: dict[str, Any]) -> str:
    return f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"


async def _events(question: str) -> AsyncIterator[str]:
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
    cancelled = Event()

    def send(event: dict[str, Any] | None) -> None:
        try:
            loop.call_soon_threadsafe(queue.put_nowait, event)
        except RuntimeError:
            if not loop.is_closed():
                raise

    def produce() -> None:
        try:
            with closing(stream_agent(question)) as events:
                for event in events:
                    if cancelled.is_set():
                        break
                    send(event)
        except Exception as exc:
            logger.error("Agent stream failed: %s", type(exc).__name__)
            if not cancelled.is_set():
                send({"type": "error", "message": "The agent could not complete the request."})
        finally:
            send(None)

    task = asyncio.create_task(asyncio.to_thread(produce))
    try:
        while True:
            event = await queue.get()
            if event is None:
                break
            yield _sse(event)
    finally:
        cancelled.set()
        if task.done():
            await task


@app.post("/chat/stream")
async def chat_stream(payload: ChatRequest, request: Request) -> StreamingResponse:
    try:
        client_ip = _client_ip(request)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="A valid client IP is required.") from exc

    try:
        allowed = await asyncio.to_thread(reserve_request, client_ip)
    except (psycopg.Error, RuntimeError) as exc:
        logger.error("Quota check failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Daily quota is unavailable.") from exc
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Daily limit reached. Try again after midnight UTC.",
        )
    return StreamingResponse(
        _events(payload.question),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
