import hashlib
import json
import sys

import pytest

from src import agent, evaluation, tools
from src.charts import ChartData
from src.python_sandbox import SandboxRun
from src.tools import ToolSpec


def test_result_sets_compare_values_not_sql_or_aliases():
    gold = {"columns": ["borough", "count"], "rows": [["QUEENS", 10], ["BRONX", 12]]}
    actual = {"columns": ["n", "place"], "rows": [[12, "BRONX"], [10, "QUEENS"]]}
    assert evaluation.result_sets_match(actual, gold, 0)
    assert not evaluation.result_sets_match({**actual, "truncated": True}, gold, 0)
    assert not evaluation.result_sets_match(
        {"columns": ["n", "place"], "rows": [[12, "BRONX"], [12, "BRONX"]]}, gold, 0
    )


def test_result_set_tolerance_uses_complete_row_matching():
    gold = {"columns": ["value"], "rows": [[1.0], [1.01]]}
    actual = {"columns": ["other"], "rows": [["1.005"], ["1.0"]]}
    assert evaluation.result_sets_match(actual, gold, 0.006)
    assert not evaluation.result_sets_match(actual, gold, 0.001)
    assert not evaluation.result_sets_match(
        {"columns": ["value"], "rows": [[None]]},
        {"columns": ["value"], "rows": [[0]]},
        0,
    )


def call(step, name, arguments):
    return {"type": "tool_call", "step_id": step, "tool": name, "arguments": arguments}


def result(step, payload, error=False):
    return {"type": "tool_result", "step_id": step, "result": payload, "is_error": error}


def test_tool_accuracy_schema_and_invalid_sql():
    events = [
        call("1", "run_sql", {"query": "SELECT borough FROM crashes_clean"}),
        result("1", {"columns": ["borough"], "rows": [["QUEENS"]]}),
        call("2", "describe_table", {"table": "crashes_clean"}),
        result("2", {"table": "crashes_clean", "columns": []}),
        call("3", "run_sql", {"query": "SELECT borough FROM crashes_clean"}),
        result("3", {"columns": ["borough"], "rows": [["QUEENS"]]}),
        call("4", "run_sql", {"query": "SELECT FROM"}),
        result("4", {"error": "syntax error"}, True),
        call("5", "create_chart", {"type": "bar", "x_key": "x", "series": ["y"], "data": []}),
        result("5", {"error": "empty chart"}, True),
        call("6", "invented_tool", {}),
        result("6", {"error": "unknown"}, True),
    ]
    metrics = evaluation.tool_metrics(events, {"crashes_clean"})
    assert (metrics["valid_calls"], metrics["invalid_calls"]) == (3, 3)
    assert metrics["sql_schema_inspected"] == 1
    assert metrics["sql_schema_uninspected"] == 1
    assert metrics["tool_errors"] == 3


def test_select_star_requires_inspection_but_count_star_does_not():
    events = [
        call("1", "run_sql", {"query": "SELECT * FROM crashes_clean"}),
        result("1", {"columns": [], "rows": []}),
        call("2", "run_sql", {"query": "SELECT count(*) FROM crashes_clean"}),
        result("2", {"columns": ["count"], "rows": [[1]]}),
    ]
    metrics = evaluation.tool_metrics(events, {"crashes_clean"})
    assert metrics["sql_schema_uninspected"] == 1
    assert metrics["sql_schema_inspected"] == 0


def test_tool_accuracy_checks_chart_invariants_and_blank_python():
    chart = {"type": "bar", "x_key": "x", "series": ["y", "y"], "data": [{"x": "a", "y": 2}]}
    events = [
        call("1", "create_chart", chart),
        result("1", {"error": "duplicate series"}, True),
        call("2", "run_python", {"code": "  "}),
        result("2", {"error": "empty code"}, True),
    ]
    assert evaluation.tool_metrics(events, set())["invalid_calls"] == 2


def test_hallucination_detection_uses_results_and_rounding_not_chart_echoes():
    events = [
        call("1", "run_sql", {"query": "SELECT value FROM crashes_clean"}),
        result("1", {"columns": ["value"], "rows": [[1234, 12.345]], "truncated": False}),
        call("2", "create_chart", {}),
        result("2", {"data": [{"x": "year", "value": 9000}]}),
    ]
    assert evaluation.hallucinated_numbers("1,234 crashes; rate 12.35; 9000 others.", events) == ["9000"]


def test_fault_injects_first_sql_only_and_restores_handler(monkeypatch):
    monkeypatch.setitem(
        tools.TOOL_REGISTRY,
        "run_sql",
        ToolSpec(
            name="run_sql",
            description="Test.",
            parameters={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
            handler=lambda query: {"columns": ["n"], "rows": [[1]]},
        ),
    )
    original = agent._execute_tool
    context, state = evaluation._fault("timeout")
    with context, SandboxRunContext() as session:
        _, payload, failed = agent._execute_tool("run_sql", {"query": "SELECT 1"}, False, session)
        assert failed and "timeout" in payload["error"]
        _, payload, failed = agent._execute_tool("run_sql", {"query": "SELECT 1"}, False, session)
        assert not failed and payload["rows"] == [[1]]
    assert state["injected"]
    assert agent._execute_tool is original


class SandboxRunContext:
    def __enter__(self):
        self.session = SandboxRun()
        return self.session

    def __exit__(self, *args):
        self.session.close()


def test_recovery_is_measured_only_for_error_runs():
    def item(fault, errors, success):
        return {
            "fault": fault,
            "fault_injected": fault is not None,
            "task_success": success,
            "sql_correct": None,
            "tool_metrics": {
                "tool_errors": errors, "valid_calls": 1, "calls": 1,
                "sql_schema_inspected": 0, "sql_schema_uninspected": 0,
            },
            "unsupported_numbers": [], "steps": 2, "latency_seconds": 1,
            "agent_input_tokens": 10, "agent_output_tokens": 5,
            "agent_model_cost_usd": 0.01, "judge_model_cost_usd": 0.01,
        }
    summary = evaluation.summarize([
        item(None, 0, True), item("timeout", 1, True),
        item("sql_error", 1, False), item("sql_error", 1, None),
    ])
    assert summary["recovery"] == {
        "successful": 1, "graded_error_runs": 2, "ungraded_error_runs": 1, "rate": 0.5
    }


def test_run_case_uses_actual_sql_result_and_required_tools(monkeypatch, tmp_path):
    events = [
        {"type": "token", "text": "Checking the data.", "turn": 1},
        call("1", "run_sql", {"query": "SELECT count(*) FROM crashes_clean"}),
        result("1", {"columns": ["count"], "rows": [[42]], "truncated": False}),
        {"type": "final", "answer": "42 crashes", "chart_data": None, "stop_reason": "completed"},
    ]
    agent_result = agent.AgentResult(
        final_answer="42 crashes", history=[], steps=2, tool_calls=1, stop_reason="completed"
    )

    def stream(*args, **kwargs):
        yield from events
        return agent_result

    monkeypatch.setattr(agent, "stream_agent", stream)
    monkeypatch.setattr(
        evaluation, "judge_answer",
        lambda *args: (evaluation.Judgment(success=True, reason="Matches."), 0.01),
    )
    task = {
        "id": "test", "question": "How many?", "tolerance": {"numeric_absolute": 0},
        "required_tools": ["run_python"],
    }
    outcome = evaluation.run_case(task, {"columns": ["n"], "rows": [[42]]}, {"crashes_clean"}, None, "model", "judge")
    assert outcome["sql_correct"] is True
    assert outcome["task_success"] is False
    assert outcome["missing_required_tools"] == ["run_python"]
    assert outcome["unsupported_numbers"] == []
    assert outcome["trace"] == events
    output = tmp_path / "report.json"
    evaluation._write(output, {"results": [outcome]})
    assert json.loads(output.read_text(encoding="utf-8"))["results"][0]["trace"] == events


def test_successful_case_does_not_save_trace(monkeypatch):
    def stream(*args, **kwargs):
        yield {"type": "token", "text": "Answer", "turn": 1}
        return agent.AgentResult(
            final_answer="Answer", history=[], steps=1, tool_calls=0, stop_reason="completed"
        )

    monkeypatch.setattr(agent, "stream_agent", stream)
    monkeypatch.setattr(
        evaluation, "judge_answer",
        lambda *args: (evaluation.Judgment(success=True, reason="Matches."), 0.01),
    )
    outcome = evaluation.run_case(
        {"id": "test", "question": "Question"}, None, set(), None, "model", "judge"
    )
    assert outcome["task_success"] is True
    assert "trace" not in outcome


def test_judge_failure_is_not_counted_as_success(monkeypatch):
    def stream(*args, **kwargs):
        yield {"type": "token", "text": "Answer", "turn": 1}
        return agent.AgentResult(
            final_answer="Answer", history=[], steps=1, tool_calls=0, stop_reason="completed"
        )

    def fail(*args):
        raise ValueError("invalid judge JSON")

    monkeypatch.setattr(agent, "stream_agent", stream)
    monkeypatch.setattr(evaluation, "judge_answer", fail)
    outcome = evaluation.run_case(
        {"id": "test", "question": "Question", "tolerance": {"numeric_absolute": 0}},
        None, set(), None, "model", "judge",
    )
    assert outcome["task_success"] is None
    assert "invalid judge JSON" in outcome["judge_error"]
    assert outcome["trace"] == [{"type": "token", "text": "Answer", "turn": 1}]


def test_agent_failure_is_recorded_as_ungraded(monkeypatch):
    def stream(*args, **kwargs):
        yield call("1", "run_sql", {"query": "SELECT count(*) FROM crashes_clean"})
        yield result("1", {"columns": ["count"], "rows": [[1]], "truncated": False})
        yield {"type": "token", "text": "Partial", "turn": 2}
        raise RuntimeError("model unavailable")

    monkeypatch.setattr(agent, "stream_agent", stream)
    outcome = evaluation.run_case(
        {"id": "test", "question": "Question", "tolerance": {"numeric_absolute": 0}},
        {"columns": ["n"], "rows": [[1]]}, set(), None, "model", "judge",
    )
    assert outcome["task_success"] is None
    assert outcome["sql_correct"] is None
    assert outcome["steps"] is None
    assert "model unavailable" in outcome["run_error"]
    assert outcome["judge_model_cost_usd"] == 0.0
    assert outcome["trace"] == [
        call("1", "run_sql", {"query": "SELECT count(*) FROM crashes_clean"}),
        result("1", {"columns": ["count"], "rows": [[1]], "truncated": False}),
        {"type": "token", "text": "Partial", "turn": 2},
    ]


def test_ci_tasks_reuse_questions_and_sql_but_not_full_snapshot_answers():
    full = json.loads((evaluation.ROOT / "data" / "eval_tasks_dev.json").read_text(encoding="utf-8"))
    ci = json.loads((evaluation.ROOT / "tests" / "fixtures" / "ci" / "eval_tasks_ci.json").read_text(encoding="utf-8"))
    originals = {task["id"]: task for task in full["tasks"]}
    assert len(ci["tasks"]) == 5
    assert len({task["id"] for task in ci["tasks"]}) == 5
    for task in ci["tasks"]:
        original = originals[task["id"]]
        assert task["question"] == original["question"]
        assert task["gold_sql"] == original["gold_sql"]
        assert task["gold_answer"] != original["gold_answer"]


def test_held_out_tasks_are_disjoint_and_compatible():
    dev = json.loads((evaluation.ROOT / "data" / "eval_tasks_dev.json").read_text(encoding="utf-8"))
    held_out = json.loads(evaluation.TASKS_PATH.read_text(encoding="utf-8"))
    tasks = held_out["tasks"]
    assert len(tasks) == 30
    assert len({task["id"] for task in tasks}) == len(tasks)
    assert {task["id"] for task in tasks}.isdisjoint(task["id"] for task in dev["tasks"])
    assert {task["question"] for task in tasks}.isdisjoint(
        task["question"] for task in dev["tasks"]
    )
    for key in ("snapshot_date", "latest_crash_date", "date_window"):
        assert held_out[key] == dev[key]

    views = {"crashes_clean", "persons_clean", "vehicles_clean"}
    for task in tasks:
        if task["gold_sql"] is None:
            assert task["gold_answer"]["answerable"] is False
            assert task["tolerance"]["string_match"] == "semantic"
            continue
        tools._validate_sql(task["gold_sql"], views)
        answer = task["gold_answer"]
        assert answer["rows"] and len(answer["rows"]) <= tools.MAX_ROWS
        assert all(len(row) == len(answer["columns"]) for row in answer["rows"])
        if "gold_chart" in task:
            assert "create_chart" in task["required_tools"]
            chart = task["gold_chart"]
            keys = {chart["x_key"], *chart["series"]}
            ChartData.model_validate({
                **chart,
                "data": [
                    {key: value for key, value in zip(answer["columns"], row) if key in keys}
                    for row in answer["rows"]
                ],
            })


def test_runner_defaults_to_test_set(monkeypatch, tmp_path):
    task_file = evaluation.ROOT / "data" / "eval_tasks.json"
    task = json.loads(task_file.read_text(encoding="utf-8"))["tasks"][0]
    output = tmp_path / "report.json"
    monkeypatch.setattr(sys, "argv", [
        "evaluation", "--task", task["id"], "--no-faults", "--output", str(output)
    ])
    monkeypatch.setattr(tools, "list_tables", lambda: ["crashes_clean"])
    monkeypatch.setattr(tools, "run_sql", lambda query: task["gold_answer"])
    monkeypatch.setattr(agent, "_client", lambda: object())
    monkeypatch.setattr(evaluation, "_git", lambda *args: "")
    monkeypatch.setattr(evaluation, "flush_langfuse", lambda: None)
    monkeypatch.setattr(evaluation, "summarize", lambda results: {"runs": len(results)})
    monkeypatch.setattr(
        evaluation, "run_case",
        lambda selected, *args: {
            "task_id": selected["id"], "run_error": None, "judge_error": None,
        },
    )
    evaluation.main()
    report = json.loads(output.read_text(encoding="utf-8"))
    assert [item["task_id"] for item in report["results"]] == [task["id"]]
    assert report["task_file_sha256"] == hashlib.sha256(task_file.read_bytes()).hexdigest()


def test_runner_uses_specified_task_file(monkeypatch, tmp_path):
    task = {
        "id": "fixture", "question": "How many?", "gold_sql": "SELECT count(*) FROM crashes_clean",
        "gold_answer": {"columns": ["count"], "rows": [[2]]},
        "tolerance": {"numeric_absolute": 0},
    }
    task_file = tmp_path / "fixture.json"
    task_file.write_text(json.dumps({
        "snapshot_date": "2026-12-05", "latest_crash_date": "2025-01-31", "tasks": [task]
    }), encoding="utf-8")
    output = tmp_path / "report.json"
    monkeypatch.setattr(sys, "argv", [
        "evaluation", "--tasks-file", str(task_file), "--no-faults", "--output", str(output)
    ])
    monkeypatch.setattr(tools, "list_tables", lambda: ["crashes_clean"])
    monkeypatch.setattr(tools, "run_sql", lambda query: {"columns": ["count"], "rows": [[2]]})
    monkeypatch.setattr(agent, "_client", lambda: object())
    monkeypatch.setattr(evaluation, "get_setting", lambda name, default: default)
    monkeypatch.setattr(evaluation, "_git", lambda *args: "")
    monkeypatch.setattr(evaluation, "flush_langfuse", lambda: None)
    monkeypatch.setattr(evaluation, "summarize", lambda results: {"runs": len(results)})
    seen = []

    def run_case(selected, gold, *args):
        seen.append((selected["id"], gold["rows"], args[2], args[3]))
        return {"run_error": None, "judge_error": None}

    monkeypatch.setattr(evaluation, "run_case", run_case)
    evaluation.main()
    report = json.loads(output.read_text(encoding="utf-8"))
    assert seen == [("fixture", [[2]], "openai/gpt-6-luna", "openai/gpt-6-luna")]
    assert report["model"] == report["judge_model"] == "openai/gpt-6-luna"
    assert report["task_file_sha256"] == hashlib.sha256(task_file.read_bytes()).hexdigest()
    assert report["latest_crash_date"] == "2025-01-31"
    metrics_path = evaluation.ROOT / "src" / "evaluation_metrics.py"
    assert report["source_sha256"][str(metrics_path.relative_to(evaluation.ROOT))] == (
        hashlib.sha256(metrics_path.read_bytes()).hexdigest()
    )


def test_runner_rejects_full_snapshot_gold_on_different_fixture(monkeypatch, tmp_path):
    task_file = tmp_path / "wrong-gold.json"
    task_file.write_text(json.dumps({
        "tasks": [{
            "id": "fixture", "gold_sql": "SELECT count(*) FROM crashes_clean",
            "gold_answer": {"columns": ["count"], "rows": [[261383]]},
            "tolerance": {"numeric_absolute": 0},
        }]
    }), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["evaluation", "--tasks-file", str(task_file)])
    monkeypatch.setattr(tools, "list_tables", lambda: ["crashes_clean"])
    monkeypatch.setattr(tools, "run_sql", lambda query: {"columns": ["count"], "rows": [[6482]]})
    with pytest.raises(RuntimeError, match="Snapshot does not match gold answer"):
        evaluation.main()
