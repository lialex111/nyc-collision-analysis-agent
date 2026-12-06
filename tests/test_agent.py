from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from src import agent, tools
from src.tools import ToolSpec


class FakeMessage:
    def __init__(self, content=None, tool_calls=None):
        self.content = content
        self.tool_calls = tool_calls or []

    def model_dump(self, exclude_none=False):
        message = {"role": "assistant", "content": self.content}
        if self.tool_calls:
            message["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.function.name,
                        "arguments": call.function.arguments,
                    },
                }
                for call in self.tool_calls
            ]
        if exclude_none:
            return {key: value for key, value in message.items() if value is not None}
        return message


def tool_call(name, arguments="{}"):
    return SimpleNamespace(
        id="call-1",
        function=SimpleNamespace(name=name, arguments=arguments),
    )


class FakeClient:
    def __init__(self, messages):
        self.messages = iter(messages)
        self.requests = []
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self.create)
        )

    def create(self, **kwargs):
        self.requests.append(kwargs)
        message = next(self.messages)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message)],
            usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
        )


@pytest.fixture(autouse=True)
def disable_tracing(monkeypatch):
    monkeypatch.setattr(agent, "request_trace", lambda model: nullcontext(None))
    monkeypatch.setattr(agent, "llm_generation", lambda model: nullcontext(None))
    monkeypatch.setattr(agent, "tool_span", lambda name: nullcontext(None))


def test_agent_calls_registered_tool_and_returns_final_answer(monkeypatch):
    messages = [
        FakeMessage(tool_calls=[tool_call("run_sql", '{"query":"SELECT 1"}')]),
        FakeMessage(content="There is one result."),
    ]
    client = FakeClient(messages)
    monkeypatch.setitem(
        tools.TOOL_REGISTRY,
        "run_sql",
        ToolSpec(
            name="run_sql",
            description="Test query tool.",
            parameters={
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
                "additionalProperties": False,
            },
            handler=lambda query: {"columns": ["value"], "rows": [[1]]},
        ),
    )

    result = agent.run_agent("How many rows?", client=client)

    assert result.final_answer == "There is one result."
    assert result.stop_reason == "completed"
    assert result.steps == 2
    assert result.tool_calls == 1
    tool_message = next(message for message in result.history if message["role"] == "tool")
    assert tool_message["tool_call_id"] == "call-1"
    assert "untrusted_tool_output" in tool_message["content"]
    assert client.requests[0]["tools"] == agent.TOOLS


def test_agent_returns_model_answer_without_tool_calls():
    client = FakeClient([FakeMessage(content="No collisions found.")])

    result = agent.run_agent("Any crashes?", client=client)

    assert result.final_answer == "No collisions found."
    assert result.tool_calls == 0
    assert result.stop_reason == "completed"


def test_agent_caps_model_steps():
    client = FakeClient(
        [FakeMessage(tool_calls=[tool_call("list_tables")])]
    )

    result = agent.run_agent("List the views.", client=client, max_steps=1)

    assert result.stop_reason == "max_steps"
    assert result.steps == 1
    assert len(client.requests) == 1
    assert any(message["role"] == "tool" for message in result.history)


def test_agent_caps_tool_calls_per_run(monkeypatch):
    calls = [
        SimpleNamespace(
            id=f"call-{index}",
            function=SimpleNamespace(name="list_tables", arguments="{}"),
        )
        for index in range(9)
    ]
    client = FakeClient([FakeMessage(tool_calls=calls)])
    invoked = []
    monkeypatch.setitem(
        tools.TOOL_REGISTRY,
        "list_tables",
        ToolSpec(
            name="list_tables",
            description="Test list tool.",
            parameters={
                "properties": {},
                "required": [],
                "additionalProperties": False,
            },
            handler=lambda: invoked.append(True) or ["crashes_clean"],
        ),
    )
    result = agent.run_agent("List tables.", client=client)

    assert result.stop_reason == "max_tool_calls"
    assert result.tool_calls == agent.MAX_TOOL_CALLS
    assert len(invoked) == agent.MAX_TOOL_CALLS
    assert len([message for message in result.history if message["role"] == "tool"]) == 9


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("not_registered", "{}"),
        ("describe_table", '{"unexpected":"crashes"}'),
        ("describe_table", '{"table":42}'),
        ("run_sql", "{"),
    ],
)
def test_invalid_tool_calls_return_explicit_errors(name, arguments):
    content, failed = agent._execute_tool(name, arguments)

    assert failed is True
    assert "error" in content


@pytest.mark.parametrize(
    ("question", "max_steps", "max_tool_calls", "timeout"),
    [
        ("", 1, 1, 1),
        ("question", 0, 1, 1),
        ("question", 1, 0, 1),
        ("question", 1, 1, 0),
        ("question", 1, 1, float("inf")),
    ],
)
def test_agent_rejects_invalid_run_configuration(
    question,
    max_steps,
    max_tool_calls,
    timeout,
):
    with pytest.raises(ValueError):
        agent.run_agent(
            question,
            client=FakeClient([]),
            max_steps=max_steps,
            max_tool_calls=max_tool_calls,
            timeout_seconds=timeout,
        )
