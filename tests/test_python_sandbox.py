import io
import sys
from types import SimpleNamespace

import pytest

from src import python_sandbox


class FakeFiles:
    def __init__(self):
        self.files = {}

    def write(self, path, stream):
        assert isinstance(stream, io.BytesIO)
        self.files[path] = stream.read()


class FakeSandbox:
    def __init__(self, stdout="", result=None):
        self.files = FakeFiles()
        self.stdout = stdout
        self.result = result
        self.run_calls = []
        self.kill_calls = 0

    def run_code(self, code, timeout):
        self.run_calls.append((code, timeout))
        return SimpleNamespace(
            logs=SimpleNamespace(stdout=[self.stdout], stderr=[]),
            results=[SimpleNamespace(text=self.result)] if self.result else [],
            error=None,
        )

    def kill(self):
        self.kill_calls += 1


def test_python_tool_uploads_only_query_rows_and_kills_one_sandbox(monkeypatch):
    sandbox = FakeSandbox(stdout="2\n")
    creates = []

    def create_sandbox():
        creates.append(True)
        return sandbox

    monkeypatch.setattr(python_sandbox, "_create_sandbox", create_sandbox)
    with python_sandbox.sandbox_run() as run:
        run.set_query_result(
            {
                "columns": ["collision_id", "injured"],
                "rows": [["abc", 2], ["def", 0]],
                "truncated": False,
            }
        )
        first = run.run(
            "import pandas as pd\n"
            "df = pd.read_csv('/tmp/query_results.csv')\n"
            "print(df['injured'].sum())"
        )
        run.run("print('second step')")

    assert creates == [True]
    assert sandbox.files.files[python_sandbox.DATA_FILE] == (
        b"collision_id,injured\r\nabc,2\r\ndef,0\r\n"
    )
    assert sandbox.run_calls[0][1] == python_sandbox.CODE_TIMEOUT_SECONDS
    assert first["data_rows"] == 2
    assert first["output"] == "stdout:\n2\n"
    assert sandbox.kill_calls == 1


def test_python_tool_requires_sql_data_before_creating_sandbox(monkeypatch):
    created = []
    monkeypatch.setattr(
        python_sandbox,
        "_create_sandbox",
        lambda: created.append(True),
    )
    with python_sandbox.sandbox_run() as run:
        with pytest.raises(ValueError, match="Call run_sql"):
            run.run("print('hello')")
    assert created == []


def test_python_tool_rejects_oversized_sql_result():
    run = python_sandbox.SandboxRun()
    with pytest.raises(ValueError, match="oversized"):
        run.set_query_result(
            {
                "columns": ["value"],
                "rows": [[i] for i in range(python_sandbox.MAX_INPUT_ROWS + 1)],
            }
        )


def test_python_tool_caps_combined_stdout_and_results(monkeypatch):
    sandbox = FakeSandbox(
        stdout="a" * (python_sandbox.MAX_OUTPUT_CHARS + 10),
        result="also large",
    )
    monkeypatch.setattr(python_sandbox, "_create_sandbox", lambda: sandbox)
    with python_sandbox.sandbox_run() as run:
        run.set_query_result({"columns": ["value"], "rows": []})
        result = run.run("print('large')")

    assert result["truncated"] is True
    assert len(result["output"]) == python_sandbox.MAX_OUTPUT_CHARS
    assert result["output"].endswith("[Output truncated.]")


def test_python_execution_error_is_reported_with_output(monkeypatch):
    sandbox = FakeSandbox()
    sandbox.run_code = lambda code, timeout: SimpleNamespace(
        logs=SimpleNamespace(stdout=[], stderr=[]),
        results=[],
        error=SimpleNamespace(name="ValueError", value="bad input"),
    )
    monkeypatch.setattr(python_sandbox, "_create_sandbox", lambda: sandbox)
    with python_sandbox.sandbox_run() as run:
        run.set_query_result({"columns": ["value"], "rows": []})
        result = run.run("raise ValueError('bad input')")

    assert result["error"] == "ValueError"
    assert "bad input" in result["output"]


def test_e2b_sandbox_is_created_without_network_or_forwarded_secrets(monkeypatch):
    calls = []
    monkeypatch.setenv("E2B_API_KEY", "host-only-test-key")

    class FakeE2BSandbox:
        @staticmethod
        def create(**kwargs):
            calls.append(kwargs)
            return object()

    monkeypatch.setitem(
        sys.modules,
        "e2b_code_interpreter",
        SimpleNamespace(Sandbox=FakeE2BSandbox),
    )

    python_sandbox._create_sandbox()

    assert calls == [
        {
            "api_key": "host-only-test-key",
            "allow_internet_access": False,
        }
    ]
