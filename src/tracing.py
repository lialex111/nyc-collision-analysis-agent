from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any, Protocol

from langfuse import Langfuse

from src.config import get_setting


class TraceObservation(Protocol):
    trace_id: str

    def update(self, *, output: Any = ...) -> None: ...


@lru_cache(maxsize=1)
def _create_client(public_key: str, secret_key: str, base_url: str) -> Langfuse:
    return Langfuse(
        public_key=public_key,
        secret_key=secret_key,
        base_url=base_url,
    )


def get_langfuse() -> Langfuse | None:
    public_key = get_setting("LANGFUSE_PUBLIC_KEY").strip()
    secret_key = get_setting("LANGFUSE_SECRET_KEY").strip()
    if not public_key and not secret_key:
        return None
    if not public_key or not secret_key:
        raise ValueError(
            "LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY must both be set."
        )
    return _create_client(
        public_key,
        secret_key,
        get_setting("LANGFUSE_BASE_URL", "https://cloud.langfuse.com"),
    )


@contextmanager
def request_trace(model: str) -> Iterator[TraceObservation | None]:
    client = get_langfuse()
    if client is None:
        yield None
        return
    with client.start_as_current_observation(
        as_type="span",
        name="nyc-collision-agent",
        input={"model": model},
    ) as observation:
        try:
            yield observation
        except Exception:
            observation.update(
                level="ERROR",
                status_message="Agent run failed.",
            )
            raise


@contextmanager
def llm_generation(model: str) -> Iterator[object | None]:
    client = get_langfuse()
    if client is None:
        yield None
        return
    with client.start_as_current_observation(
        as_type="generation",
        name="nyc-collision-agent-model-call",
        model=model,
        input={"type": "agent_turn"},
    ) as observation:
        try:
            yield observation
        except Exception:
            observation.update(
                level="ERROR",
                status_message="Model request failed.",
            )
            raise


@contextmanager
def tool_span(name: str) -> Iterator[object | None]:
    client = get_langfuse()
    if client is None:
        yield None
        return
    with client.start_as_current_observation(
        as_type="tool",
        name=name,
        input={"tool": name},
    ) as observation:
        try:
            yield observation
        except Exception:
            observation.update(
                level="ERROR",
                status_message="Tool execution failed.",
            )
            raise


def flush_langfuse() -> None:
    client = get_langfuse()
    if client is not None:
        client.flush()
