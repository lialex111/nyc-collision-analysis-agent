import os
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from dotenv import dotenv_values
from langfuse import Langfuse

from src.tools import ROOT


@lru_cache(maxsize=1)
def _create_client(public_key: str, secret_key: str, base_url: str) -> Langfuse:
    return Langfuse(
        public_key=public_key,
        secret_key=secret_key,
        base_url=base_url,
    )


def get_langfuse() -> Langfuse | None:
    settings = dotenv_values(ROOT / ".env")
    public_key = os.environ.get("LANGFUSE_PUBLIC_KEY") or settings.get(
        "LANGFUSE_PUBLIC_KEY", ""
    )
    secret_key = os.environ.get("LANGFUSE_SECRET_KEY") or settings.get(
        "LANGFUSE_SECRET_KEY", ""
    )
    public_key = public_key.strip()
    secret_key = secret_key.strip()
    if not public_key and not secret_key:
        return None
    if not public_key or not secret_key:
        raise ValueError(
            "LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY must both be set."
        )
    return _create_client(
        public_key,
        secret_key,
        os.environ.get("LANGFUSE_BASE_URL")
        or settings.get("LANGFUSE_BASE_URL")
        or "https://cloud.langfuse.com",
    )


@contextmanager
def request_trace(model: str) -> Iterator[object | None]:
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
