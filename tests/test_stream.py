import json
import socket
import threading
import time
from contextlib import nullcontext
from datetime import date
from threading import Event
from types import SimpleNamespace

import pytest
import httpx
import psycopg
import uvicorn
from fastapi.testclient import TestClient

from src import agent, api, quota, tools
from src.tools import ToolSpec


def chunk(content=None, calls=None, finish=None, usage=None):
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                delta=SimpleNamespace(content=content, tool_calls=calls),
                finish_reason=finish,
            )
        ] if usage is None else [],
        usage=usage,
    )


def call_part(index, call_id=None, name=None, arguments=None):
    return SimpleNamespace(
        index=index,
        id=call_id,
        function=SimpleNamespace(name=name, arguments=arguments),
    )


class FakeStream:
    def __init__(self, chunks):
        self.chunks = iter(chunks)
        self.closed = False

    def __iter__(self):
        return self.chunks

    def close(self):
        self.closed = True


class FakeStreamingClient:
    def __init__(self, streams):
        self.streams = [FakeStream(chunks) for chunks in streams]
        self.remaining = iter(self.streams)
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.requests.append(kwargs)
        return next(self.remaining)


@pytest.fixture(autouse=True)
def disable_tracing(monkeypatch):
    monkeypatch.setattr(agent, "request_trace", lambda model: nullcontext(None))
    monkeypatch.setattr(agent, "llm_generation", lambda model: nullcontext(None))
    monkeypatch.setattr(agent, "tool_span", lambda name: nullcontext(None))


def test_stream_emits_call_before_tool_completes_and_pairs_results(monkeypatch):
    started = Event()
    release = Event()

    def query(query):
        started.set()
        if not release.wait(5):
            raise RuntimeError("Test did not release tool.")
        return {"columns": ["total"], "rows": [[2]], "truncated": False}

    monkeypatch.setitem(
        tools.TOOL_REGISTRY, "run_sql",
        ToolSpec(
            name="run_sql", description="Test query.",
            parameters={"properties": {"query": {"type": "string"}}, "required": ["query"]},
            handler=query,
        ),
    )
    client = FakeStreamingClient([
        [
            chunk(calls=[call_part(0, "call-1", "run_sql", '{"query":"SELECT ')]),
            chunk(calls=[call_part(0, arguments='2"}')]),
            chunk(finish="tool_calls"),
        ],
        [
            chunk(content="There are "),
            chunk(content="two."),
            chunk(finish="stop"),
            chunk(usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5)),
        ],
    ])
    events = agent.stream_agent("How many?", client=client)
    try:
        first = next(events)
        assert first["type"] == "tool_call"
        assert first["arguments"] == {"query": "SELECT 2"}
        assert started.wait(5)
        assert not release.is_set()
        release.set()
        rest = list(events)
    finally:
        release.set()
        events.close()

    result = rest[0]
    assert result["type"] == "tool_result"
    assert result["step_id"] == first["step_id"]
    assert result["result"]["rows"] == [[2]]
    assert [event["text"] for event in rest if event["type"] == "token"] == [
        "There are ", "two."
    ]
    assert rest[-2] == {
        "type": "citations",
        "citations": [{"step_id": first["step_id"], "tool": "run_sql", "source": "SELECT 2"}],
    }
    assert rest[-1] == {
        "type": "final", "answer": "There are two.", "chart_data": None,
        "stop_reason": "completed", "trace_id": None,
    }
    assert all(stream.closed for stream in client.streams)
    assert all(request["stream"] for request in client.requests)


def test_stream_includes_langfuse_trace_id_in_final_event(monkeypatch):
    monkeypatch.setattr(
        agent, "request_trace",
        lambda model: nullcontext(SimpleNamespace(trace_id="trace-123", update=lambda **kwargs: None)),
    )
    client = FakeStreamingClient([[chunk(content="Answer."), chunk(finish="stop")]])

    events = list(agent.stream_agent("Question?", client=client))

    assert events[-1]["type"] == "final"
    assert events[-1]["trace_id"] == "trace-123"


def test_tool_error_is_attached_to_step_and_agent_continues(monkeypatch):
    def fail(query):
        raise ValueError("Invalid query.")

    monkeypatch.setitem(
        tools.TOOL_REGISTRY, "run_sql",
        ToolSpec(
            name="run_sql", description="Test query.",
            parameters={"properties": {"query": {"type": "string"}}, "required": ["query"]},
            handler=fail,
        ),
    )
    client = FakeStreamingClient([
        [chunk(calls=[call_part(0, "bad", "run_sql", '{"query":"bad"}')]), chunk(finish="tool_calls")],
        [chunk(content="Could not query."), chunk(finish="stop")],
    ])

    events = list(agent.stream_agent("Question?", client=client))

    assert events[0]["step_id"] == events[1]["step_id"]
    assert events[1]["is_error"] is True
    assert "Invalid query" in events[1]["result"]["error"]
    assert events[-2]["citations"] == []
    assert events[-1]["answer"] == "Could not query."


def test_python_execution_error_is_reported_in_its_step(monkeypatch):
    monkeypatch.setitem(
        tools.TOOL_REGISTRY, "run_python",
        ToolSpec(
            name="run_python", description="Test Python.",
            parameters={"properties": {"code": {"type": "string"}}, "required": ["code"]},
            handler=lambda session, code: {"output": "error: bad input", "error": "ValueError"},
        ),
    )
    client = FakeStreamingClient([
        [chunk(calls=[call_part(0, "bad", "run_python", '{"code":"raise ValueError()"}')]), chunk(finish="tool_calls")],
        [chunk(content="Python failed."), chunk(finish="stop")],
    ])

    events = list(agent.stream_agent("Question?", client=client))

    assert events[1]["is_error"] is True
    assert events[1]["result"]["output"] == "error: bad input"
    assert events[-2]["citations"][0]["source"] == "raise ValueError()"
    assert events[-1]["answer"] == "Python failed."


def test_stream_sends_valid_chart_and_clears_failed_replacement():
    valid = {
        "type": "bar", "x_key": "borough", "series": ["count"],
        "data": [{"borough": "Queens", "count": 12}],
    }
    invalid = {**valid, "data": [{"borough": "Queens", "count": "not a number"}]}
    client = FakeStreamingClient([
        [chunk(calls=[call_part(0, "chart-1", "create_chart", json.dumps(valid))]), chunk(finish="tool_calls")],
        [chunk(content="Here is the chart."), chunk(finish="stop")],
    ])

    events = list(agent.stream_agent("Chart crashes.", client=client))

    assert events[1]["result"] == valid
    assert events[-1]["chart_data"] == valid

    client = FakeStreamingClient([
        [chunk(calls=[call_part(0, "chart-1", "create_chart", json.dumps(valid))]), chunk(finish="tool_calls")],
        [chunk(calls=[call_part(0, "chart-2", "create_chart", json.dumps(invalid))]), chunk(finish="tool_calls")],
        [chunk(content="Unable to update the chart."), chunk(finish="stop")],
    ])

    events = list(agent.stream_agent("Chart crashes.", client=client))

    failed = [event for event in events if event["type"] == "tool_result"][-1]
    assert failed["is_error"] is True
    assert events[-1]["chart_data"] is None


def test_stream_accepts_100_chart_points():
    chart = {
        "type": "line",
        "x_key": "day",
        "series": ["count"],
        "data": [{"day": index, "count": index} for index in range(100)],
    }
    client = FakeStreamingClient([
        [chunk(calls=[call_part(0, "chart", "create_chart", json.dumps(chart))]), chunk(finish="tool_calls")],
        [chunk(content="Chart ready."), chunk(finish="stop")],
    ])

    events = list(agent.stream_agent("Chart crashes.", client=client))

    assert events[1]["is_error"] is False
    assert events[-1]["chart_data"] == chart


def test_stream_rejects_more_than_100_chart_points():
    chart = {
        "type": "bar",
        "x_key": "day",
        "series": ["count"],
        "data": [{"day": index, "count": index} for index in range(101)],
    }
    client = FakeStreamingClient([
        [chunk(calls=[call_part(0, "chart", "create_chart", json.dumps(chart))]), chunk(finish="tool_calls")],
        [chunk(content="Too many points."), chunk(finish="stop")],
    ])

    events = list(agent.stream_agent("Chart crashes.", client=client))

    assert events[1]["is_error"] is True
    assert events[-1]["chart_data"] is None


def test_invalid_tool_arguments_are_shown_and_reported(monkeypatch):
    called = []
    monkeypatch.setitem(
        tools.TOOL_REGISTRY, "run_sql",
        ToolSpec(
            name="run_sql", description="Test query.",
            parameters={"properties": {"query": {"type": "string"}}, "required": ["query"]},
            handler=lambda query: called.append(query),
        ),
    )
    client = FakeStreamingClient([
        [chunk(calls=[call_part(0, "bad", "run_sql", "{")]), chunk(finish="tool_calls")],
        [chunk(content="Invalid query."), chunk(finish="stop")],
    ])

    events = list(agent.stream_agent("Question?", client=client))

    assert events[0]["arguments"] == "{"
    assert events[1]["step_id"] == events[0]["step_id"]
    assert events[1]["is_error"] is True
    assert "valid JSON" in events[1]["result"]["error"]
    assert not called
    assert events[-1]["answer"] == "Invalid query."


def test_oversized_tool_result_is_replaced_with_error(monkeypatch):
    monkeypatch.setitem(
        tools.TOOL_REGISTRY, "list_tables",
        ToolSpec(
            name="list_tables", description="Test list.",
            parameters={"properties": {}},
            handler=lambda: "x" * (agent.MAX_TOOL_OUTPUT_CHARS + 1),
        ),
    )
    client = FakeStreamingClient([
        [chunk(calls=[call_part(0, "large", "list_tables", "{}")]), chunk(finish="tool_calls")],
        [chunk(content="Too large."), chunk(finish="stop")],
    ])

    events = list(agent.stream_agent("Question?", client=client))

    assert events[1]["is_error"] is True
    assert "Tool output exceeded" in events[1]["result"]["error"]
    assert events[-1]["answer"] == "Too large."


def test_sse_serializes_structured_tool_values():
    event = {"type": "tool_result", "step_id": "step-1", "result": {"date": date(2026, 1, 2)}, "is_error": False}

    encoded = api._sse(event)
    payload = json.loads(encoded.splitlines()[1][6:])

    assert payload["result"] == {"date": "2026-01-02"}


def test_stream_does_not_retry_after_emitting_text():
    class BrokenStream(FakeStream):
        def __iter__(self):
            yield chunk(content="Partial")
            raise ConnectionError("broken")

    client = FakeStreamingClient([])
    stream = BrokenStream([])
    client.chat.completions.create = lambda **kwargs: stream
    events = agent.stream_agent("Question?", client=client)

    assert next(events)["text"] == "Partial"
    with pytest.raises(ConnectionError):
        list(events)
    assert stream.closed


def test_stream_pairs_skipped_tool_calls_when_limit_is_reached(monkeypatch):
    monkeypatch.setitem(
        tools.TOOL_REGISTRY, "list_tables",
        ToolSpec(
            name="list_tables", description="Test list.",
            parameters={"properties": {}},
            handler=lambda: [],
        ),
    )
    client = FakeStreamingClient([[
        chunk(calls=[
            call_part(index, f"call-{index}", "list_tables", "{}")
            for index in range(3)
        ]),
        chunk(finish="tool_calls"),
    ]])

    events = list(agent.stream_agent("Question?", client=client, max_tool_calls=1))

    calls = [event for event in events if event["type"] == "tool_call"]
    results = [event for event in events if event["type"] == "tool_result"]
    assert len({call["step_id"] for call in calls}) == 3
    assert [call["step_id"] for call in calls] == [result["step_id"] for result in results]
    assert [result["is_error"] for result in results] == [False, True, True]
    assert events[-1]["stop_reason"] == "max_tool_calls"


def test_api_sends_typed_sse_and_handles_stream_errors(monkeypatch):
    monkeypatch.setattr(api, "reserve_request", lambda client_ip: True)

    def fake_stream(question):
        assert question == "Question?"
        yield {"type": "token", "text": "Hi", "turn": 1}
        yield {
            "type": "final", "answer": "Hi", "chart_data": None,
            "stop_reason": "completed", "trace_id": "trace-123",
        }

    monkeypatch.setattr(api, "stream_agent", fake_stream)
    response = TestClient(api.app).post(
        "/chat/stream",
        json={"question": "Question?"},
        headers={"X-Forwarded-For": "203.0.113.7"},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = [
        json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")
    ]
    assert [event["type"] for event in events] == ["token", "final"]
    assert events[-1]["trace_id"] == "trace-123"
    assert TestClient(api.app).post("/chat/stream", json={"question": "  "}).status_code == 422

    def broken_stream(question):
        raise RuntimeError("sensitive details")
        yield

    monkeypatch.setattr(api, "stream_agent", broken_stream)
    response = TestClient(api.app).post(
        "/chat/stream",
        json={"question": "Question?"},
        headers={"X-Forwarded-For": "203.0.113.7"},
    )
    assert "event: error" in response.text
    assert "sensitive details" not in response.text


def test_api_flushes_events_before_the_next_step_finishes(monkeypatch):
    monkeypatch.setattr(api, "reserve_request", lambda client_ip: True)
    release = Event()

    def fake_stream(question):
        yield {"type": "tool_call", "step_id": "step-1", "tool": "run_sql", "arguments": {}}
        if not release.wait(5):
            raise RuntimeError("Test did not release tool.")
        yield {"type": "tool_result", "step_id": "step-1", "result": [], "is_error": False}
        yield {"type": "final", "answer": "Done", "chart_data": None, "stop_reason": "completed"}

    monkeypatch.setattr(api, "stream_agent", fake_stream)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(api.app, log_level="error", lifespan="off"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.01)
        assert server.started
        with httpx.Client(timeout=5, trust_env=False) as client:
            with client.stream(
                "POST",
                f"http://127.0.0.1:{port}/chat/stream",
                json={"question": "Question?"},
                headers={"X-Forwarded-For": "203.0.113.7"},
            ) as response:
                lines = response.iter_lines()
                assert next(lines) == "event: tool_call"
                assert json.loads(next(lines)[6:])["step_id"] == "step-1"
                assert not release.is_set()
                release.set()
                assert "event: tool_result" in list(lines)
    finally:
        release.set()
        server.should_exit = True
        thread.join(timeout=5)
        listener.close()
    assert not thread.is_alive()


@pytest.mark.parametrize(
    ("origin", "status"),
    [
        ("http://localhost:5173", 200),
        ("https://nyc-collision-agent.vercel.app", 200),
        ("https://unrelated.example", 400),
    ],
)
def test_api_cors_preflight(origin, status, monkeypatch):
    monkeypatch.setattr(
        api, "reserve_request",
        lambda client_ip: pytest.fail("Preflight must not consume quota"),
    )
    response = TestClient(api.app).options(
        "/chat/stream",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert response.status_code == status
    assert response.headers.get("access-control-allow-origin") == (origin if status == 200 else None)


def test_api_rejects_requests_when_daily_quota_is_exhausted(monkeypatch):
    monkeypatch.setattr(api, "reserve_request", lambda client_ip: False)
    monkeypatch.setattr(api, "stream_agent", lambda question: pytest.fail("Agent must not run"))

    response = TestClient(api.app).post(
        "/chat/stream",
        json={"question": "Question?"},
        headers={
            "Origin": "https://nyc-collision-agent.vercel.app",
            "X-Forwarded-For": "203.0.113.7",
        },
    )

    assert response.status_code == 429
    assert response.json()["detail"] == "Daily limit reached. Try again after midnight UTC."
    assert response.headers["access-control-allow-origin"] == "https://nyc-collision-agent.vercel.app"


@pytest.mark.parametrize("error", [RuntimeError, psycopg.OperationalError])
def test_api_fails_closed_when_quota_is_unavailable(monkeypatch, error):
    def unavailable(client_ip: str):
        raise error("sensitive details")

    monkeypatch.setattr(api, "reserve_request", unavailable)
    monkeypatch.setattr(api, "stream_agent", lambda question: pytest.fail("Agent must not run"))

    response = TestClient(api.app).post(
        "/chat/stream",
        json={"question": "Question?"},
        headers={"X-Forwarded-For": "203.0.113.7"},
    )

    assert response.status_code == 503
    assert "sensitive details" not in response.text


def test_api_fails_closed_when_quota_configuration_is_missing(monkeypatch):
    monkeypatch.setattr(quota, "get_setting", lambda name: "")
    monkeypatch.setattr(api, "stream_agent", lambda question: pytest.fail("Agent must not run"))

    response = TestClient(api.app).post(
        "/chat/stream",
        json={"question": "Question?"},
        headers={"X-Forwarded-For": "203.0.113.7"},
    )

    assert response.status_code == 503


PEER = ("192.0.2.10", 50000)


def _reserved_ips_for(monkeypatch, forwarded_for: str | None, proxies: str | None = None):
    reserved_ips = []
    monkeypatch.setattr(
        api, "reserve_request",
        lambda client_ip: reserved_ips.append(client_ip) or True,
    )
    monkeypatch.setattr(
        api,
        "stream_agent",
        lambda question: iter([{"type": "final", "answer": "Hi", "chart_data": None}]),
    )
    monkeypatch.setattr(
        api,
        "get_setting",
        lambda name, default="": proxies if name == "TRUSTED_PROXY_COUNT" and proxies is not None else default,
    )
    headers = {"X-Forwarded-For": forwarded_for} if forwarded_for is not None else {}

    response = TestClient(api.app, client=PEER).post(
        "/chat/stream", json={"question": "Question?"}, headers=headers
    )

    assert response.status_code == 200
    return reserved_ips


def test_api_uses_ip_appended_by_cloud_run_for_daily_quota(monkeypatch):
    # Cloud Run's front end appends the address it saw to the end of the header.
    assert _reserved_ips_for(monkeypatch, "198.51.100.24") == ["198.51.100.24"]


def test_api_ignores_client_supplied_forwarded_entries(monkeypatch):
    # A client that sends its own header cannot choose which IP is charged.
    spoofed = "203.0.113.1, 203.0.113.2, 198.51.100.24"

    assert _reserved_ips_for(monkeypatch, spoofed) == ["198.51.100.24"]


def test_api_honours_extra_trusted_proxy_hops(monkeypatch):
    # Behind an external load balancer: client-supplied, client, load balancer.
    forwarded = "203.0.113.1, 198.51.100.24, 35.191.0.1"

    assert _reserved_ips_for(monkeypatch, forwarded, proxies="2") == ["198.51.100.24"]


def test_api_ignores_forwarded_header_when_no_proxy_is_trusted(monkeypatch):
    assert _reserved_ips_for(monkeypatch, "203.0.113.1", proxies="0") == [PEER[0]]


def test_api_uses_peer_address_without_forwarded_header(monkeypatch):
    assert _reserved_ips_for(monkeypatch, None) == [PEER[0]]


@pytest.mark.parametrize(
    "forwarded_for",
    ["10.0.0.1, not-an-ip", "", "198.51.100.24, "],
)
def test_api_rejects_invalid_forwarded_ip_before_quota_check(monkeypatch, forwarded_for):
    monkeypatch.setattr(
        api, "reserve_request",
        lambda client_ip: pytest.fail("Invalid IP must not consume quota"),
    )
    monkeypatch.setattr(api, "stream_agent", lambda question: pytest.fail("Agent must not run"))

    response = TestClient(api.app).post(
        "/chat/stream",
        json={"question": "Question?"},
        headers={"X-Forwarded-For": forwarded_for},
    )

    assert response.status_code == 400


def test_api_fails_closed_on_invalid_proxy_count(monkeypatch):
    monkeypatch.setattr(
        api, "get_setting",
        lambda name, default="": "-1" if name == "TRUSTED_PROXY_COUNT" else default,
    )
    monkeypatch.setattr(
        api, "reserve_request",
        lambda client_ip: pytest.fail("Misconfiguration must not consume quota"),
    )

    response = TestClient(api.app, raise_server_exceptions=False).post(
        "/chat/stream",
        json={"question": "Question?"},
        headers={"X-Forwarded-For": "198.51.100.24"},
    )

    assert response.status_code == 500
