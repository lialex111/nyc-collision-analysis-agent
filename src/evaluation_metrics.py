import itertools
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from jsonschema import Draft202012Validator
from pglast import ast, parse_sql
from pglast.parser import ParseError
from pglast.visitors import Visitor
from pydantic import ValidationError

from src import tools
from src.charts import ChartData

NUMBER = re.compile(r"(?<![\w.])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![\w.])")


class _SQLReferences(Visitor):
    def __init__(self) -> None:
        super().__init__()
        self.relations: set[str] = set()
        self.has_columns = False

    def visit_RangeVar(self, ancestors: Any, node: ast.RangeVar) -> None:
        self.relations.add(node.relname)

    def visit_ColumnRef(self, ancestors: Any, node: ast.ColumnRef) -> None:
        if any(isinstance(field, (ast.String, ast.A_Star)) for field in node.fields):
            self.has_columns = True


def _number(value: object) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    if not isinstance(value, (str, int, float, Decimal)):
        return None
    try:
        number = Decimal(str(value).replace(",", ""))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _equal_value(actual: object, expected: object, tolerance: float) -> bool:
    if isinstance(expected, (int, float, Decimal)) and not isinstance(expected, bool):
        actual_number = _number(actual)
        expected_number = _number(expected)
        return (
            actual_number is not None
            and expected_number is not None
            and abs(actual_number - expected_number) <= Decimal(str(tolerance))
        )
    return actual == expected


def _rows_match(
    actual: list[list[object]], expected: list[list[object]], tolerance: float
) -> bool:
    if len(actual) != len(expected):
        return False
    # Match rows as a multiset, including duplicates. A bipartite match avoids
    # greedy mispairing when several numeric values fall within tolerance.
    matches = [
        [
            index
            for index, row in enumerate(actual)
            if len(row) == len(gold)
            and all(_equal_value(value, target, tolerance) for value, target in zip(row, gold))
        ]
        for gold in expected
    ]
    assigned: dict[int, int] = {}

    def assign(gold_index: int, seen: set[int]) -> bool:
        for actual_index in matches[gold_index]:
            if actual_index in seen:
                continue
            seen.add(actual_index)
            if actual_index not in assigned or assign(assigned[actual_index], seen):
                assigned[actual_index] = gold_index
                return True
        return False

    return all(assign(index, set()) for index in range(len(expected)))


def result_sets_match(
    actual: dict[str, Any], expected: dict[str, Any], tolerance: float
) -> bool:
    if actual.get("truncated") or expected.get("truncated"):
        return False
    actual_columns, expected_columns = actual.get("columns"), expected.get("columns")
    actual_rows, expected_rows = actual.get("rows"), expected.get("rows")
    if not all(isinstance(item, list) for item in (actual_columns, expected_columns, actual_rows, expected_rows)):
        return False
    width = len(expected_columns)
    if len(actual_columns) != width or len(actual_rows) != len(expected_rows):
        return False
    if any(not isinstance(row, list) or len(row) != width for row in actual_rows + expected_rows):
        return False
    # Column aliases and order need not match; the values must have one
    # consistent column mapping across the entire result set.
    for permutation in itertools.permutations(range(width)):
        reordered = [[row[index] for index in permutation] for row in actual_rows]
        if _rows_match(reordered, expected_rows, tolerance):
            return True
    return False


def _numbers(value: object) -> list[Decimal]:
    if isinstance(value, bool) or value is None:
        return []
    if isinstance(value, (int, float, Decimal)):
        number = _number(value)
        return [number] if number is not None else []
    if isinstance(value, str):
        return [number for match in NUMBER.finditer(value) if (number := _number(match.group())) is not None]
    if isinstance(value, list):
        return [number for item in value for number in _numbers(item)]
    if isinstance(value, dict):
        return [number for item in value.values() for number in _numbers(item)]
    return []


def hallucinated_numbers(answer: str, events: list[dict[str, Any]]) -> list[str]:
    evidence: list[Decimal] = []
    calls: dict[str, str] = {}
    for event in events:
        if event.get("type") == "tool_call":
            calls[event["step_id"]] = event["tool"]
        elif event.get("type") == "tool_result" and not event.get("is_error"):
            result = event.get("result")
            if not isinstance(result, dict):
                continue
            name = calls.get(event["step_id"])
            if name == "run_sql":
                evidence.extend(_numbers(result.get("rows")))
            elif name == "run_python":
                evidence.extend(_numbers(result.get("output")))
            elif name == "describe_table":
                for column in result.get("columns", []):
                    if isinstance(column, dict):
                        evidence.extend(_numbers(column.get("sample_values")))
    unsupported = []
    for match in NUMBER.finditer(answer):
        text = match.group()
        number = _number(text)
        if number is None:
            continue
        decimals = len(text.rsplit(".", 1)[1]) if "." in text else 0
        rounding = Decimal("0.5") * (Decimal(10) ** -decimals)
        if not any(abs(number - item) <= rounding for item in evidence):
            unsupported.append(text)
    return unsupported


def tool_metrics(
    events: list[dict[str, Any]], views: set[str]
) -> dict[str, Any]:
    calls: dict[str, dict[str, Any]] = {}
    described: set[str] = set()
    valid = invalid = inspected = uninspected = errors = 0
    details = []
    for event in events:
        if event.get("type") == "tool_call":
            name = event["tool"]
            arguments = event.get("arguments")
            valid_call = name in tools.TOOL_REGISTRY
            if valid_call:
                schema = tools.TOOL_REGISTRY[name].parameters
                valid_call = Draft202012Validator(schema).is_valid(arguments)
            schema_checked = None
            if valid_call and name == "describe_table":
                valid_call = arguments["table"] in views
            if valid_call and name == "run_python":
                valid_call = bool(arguments["code"].strip())
            if valid_call and name == "create_chart":
                try:
                    ChartData.model_validate(arguments)
                except ValidationError:
                    valid_call = False
            if valid_call and name == "run_sql":
                try:
                    tools._validate_sql(arguments["query"], views)
                    references = _SQLReferences()
                    references(parse_sql(arguments["query"])[0].stmt)
                    used_views = references.relations & views
                    if references.has_columns and used_views:
                        schema_checked = used_views <= described
                        if schema_checked:
                            inspected += 1
                        else:
                            uninspected += 1
                except (ValueError, TypeError, ParseError):
                    valid_call = False
            if valid_call:
                valid += 1
            else:
                invalid += 1
            calls[event["step_id"]] = {
                "name": name,
                "arguments": arguments,
                "valid": valid_call,
                "schema_checked": schema_checked,
            }
        elif event.get("type") == "tool_result":
            call = calls.get(event["step_id"])
            if call is None:
                raise ValueError("Tool result has no matching tool call.")
            failed = bool(event.get("is_error"))
            errors += int(failed)
            payload = event.get("result")
            if (
                failed
                and call["name"] == "run_sql"
                and call["valid"]
                and isinstance(payload, dict)
                and str(payload.get("error", "")).startswith(("UndefinedColumn:", "UndefinedTable:"))
            ):
                call["valid"] = False
                valid -= 1
                invalid += 1
            if call["name"] == "describe_table" and call["valid"] and not failed:
                described.add(call["arguments"]["table"])
            details.append({
                "name": call["name"],
                "valid": call["valid"],
                "schema_checked": call["schema_checked"],
                "error": failed,
            })
    return {
        "valid_calls": valid,
        "invalid_calls": invalid,
        "calls": valid + invalid,
        "sql_schema_inspected": inspected,
        "sql_schema_uninspected": uninspected,
        "tool_errors": errors,
        "details": details,
    }


def sql_results(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    names: dict[str, str] = {}
    results = []
    for event in events:
        if event.get("type") == "tool_call":
            names[event["step_id"]] = event["tool"]
        elif (
            event.get("type") == "tool_result"
            and names.get(event["step_id"]) == "run_sql"
            and not event.get("is_error")
            and isinstance(event.get("result"), dict)
        ):
            results.append(event["result"])
    return results


def _rate(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    normal = [item for item in results if item["fault"] is None]
    graded = [item for item in normal if item["task_success"] is not None]
    sql = [item for item in normal if item["sql_correct"] is not None]
    error_runs = [item for item in results if item["tool_metrics"]["tool_errors"] > 0]
    graded_error_runs = [item for item in error_runs if item["task_success"] is not None]
    fault_runs = [item for item in results if item["fault"] is not None]
    fault_errors = [item for item in fault_runs if item["fault_injected"]]
    graded_fault_errors = [item for item in fault_errors if item["task_success"] is not None]
    valid = sum(item["tool_metrics"]["valid_calls"] for item in normal)
    calls = sum(item["tool_metrics"]["calls"] for item in normal)
    inspected = sum(item["tool_metrics"]["sql_schema_inspected"] for item in normal)
    uninspected = sum(item["tool_metrics"]["sql_schema_uninspected"] for item in normal)
    agent_costs = [item["agent_model_cost_usd"] for item in results]
    judge_costs = [item["judge_model_cost_usd"] for item in results]
    return {
        "normal_runs": len(normal),
        "task_success": {"passed": sum(item["task_success"] is True for item in graded), "graded": len(graded), "ungraded": len(normal) - len(graded), "rate": _rate(sum(item["task_success"] is True for item in graded), len(graded))},
        "sql_correctness": {"passed": sum(item["sql_correct"] is True for item in sql), "applicable": len(sql), "rate": _rate(sum(item["sql_correct"] is True for item in sql), len(sql))},
        "tool_call_accuracy": {"valid": valid, "calls": calls, "rate": _rate(valid, calls)},
        "schema_inspection": {"inspected_sql_calls": inspected, "applicable_sql_calls": inspected + uninspected, "rate": _rate(inspected, inspected + uninspected)},
        "hallucinated_numbers": {"unsupported_occurrences": sum(len(item["unsupported_numbers"]) for item in normal), "runs_with_unsupported_numbers": sum(bool(item["unsupported_numbers"]) for item in normal), "method": "Numeric literal heuristic; compares final text against successful SQL rows, Python output, and schema samples with displayed rounding. Chart echoes are excluded."},
        "recovery": {"successful": sum(item["task_success"] is True for item in graded_error_runs), "graded_error_runs": len(graded_error_runs), "ungraded_error_runs": len(error_runs) - len(graded_error_runs), "rate": _rate(sum(item["task_success"] is True for item in graded_error_runs), len(graded_error_runs))},
        "injected_faults": {"attempted": len(fault_runs), "injected": len(fault_errors), "graded": len(graded_fault_errors), "recovered": sum(item["task_success"] is True for item in graded_fault_errors), "recovery_rate": _rate(sum(item["task_success"] is True for item in graded_fault_errors), len(graded_fault_errors))},
        "steps_total": sum(item["steps"] for item in normal if item["steps"] is not None),
        "steps_mean": _rate(sum(item["steps"] for item in normal if item["steps"] is not None), sum(item["steps"] is not None for item in normal)),
        "agent_input_tokens": sum(item["agent_input_tokens"] for item in normal if item["agent_input_tokens"] is not None),
        "agent_output_tokens": sum(item["agent_output_tokens"] for item in normal if item["agent_output_tokens"] is not None),
        "latency_seconds_total": round(sum(item["latency_seconds"] for item in normal), 3),
        "latency_seconds_mean": _rate(sum(item["latency_seconds"] for item in normal), len(normal)),
        "agent_model_cost_usd": sum(agent_costs) if all(value is not None for value in agent_costs) else None,
        "judge_model_cost_usd": sum(judge_costs) if all(value is not None for value in judge_costs) else None,
        "known_agent_model_cost_usd": sum(value for value in agent_costs if value is not None),
        "known_judge_model_cost_usd": sum(value for value in judge_costs if value is not None),
        "cost_note": "Only provider-reported model costs are included. E2B and other service costs are unavailable; null means at least one cost was not reported.",
    }
