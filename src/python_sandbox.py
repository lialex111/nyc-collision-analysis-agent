import csv
import io
from contextlib import contextmanager
from typing import Any, Iterator

from src.config import get_setting

MAX_CODE_CHARS = 20_000
MAX_OUTPUT_CHARS = 12_000
MAX_INPUT_ROWS = 100
DATA_FILE = "/tmp/query_results.csv"
CODE_TIMEOUT_SECONDS = 30


def _create_sandbox() -> Any:
    api_key = get_setting("E2B_API_KEY")
    if not api_key:
        raise RuntimeError("Set E2B_API_KEY in .env or the environment.")
    from e2b_code_interpreter import Sandbox

    return Sandbox.create(api_key=api_key, allow_internet_access=False)


class SandboxRun:
    def __init__(self) -> None:
        self._sandbox: Any | None = None
        self._query_result: dict[str, Any] | None = None

    def set_query_result(self, result: object) -> None:
        if not isinstance(result, dict):
            raise ValueError("SQL result must be an object.")
        columns = result.get("columns")
        rows = result.get("rows")
        if (
            not isinstance(columns, list)
            or not all(isinstance(column, str) for column in columns)
            or not isinstance(rows, list)
            or len(rows) > MAX_INPUT_ROWS
            or not all(isinstance(row, list) and len(row) == len(columns) for row in rows)
        ):
            raise ValueError("SQL result has an invalid or oversized row shape.")
        self._query_result = result

    def clear_query_result(self) -> None:
        self._query_result = None

    def _get_sandbox(self) -> Any:
        if self._sandbox is None:
            self._sandbox = _create_sandbox()
        return self._sandbox

    def run(self, code: str) -> dict[str, object]:
        if not isinstance(code, str) or not code.strip():
            raise ValueError("Python code must be a non-empty string.")
        if len(code) > MAX_CODE_CHARS:
            raise ValueError(f"Python code exceeds {MAX_CODE_CHARS} characters.")
        result = self._query_result
        if result is None:
            raise ValueError("Call run_sql before run_python to provide data.")

        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(result["columns"])
        writer.writerows(result["rows"])

        sandbox = self._get_sandbox()
        sandbox.files.write(DATA_FILE, io.BytesIO(output.getvalue().encode("utf-8")))
        execution = sandbox.run_code(code, timeout=CODE_TIMEOUT_SECONDS)

        sections = []
        logs = getattr(execution, "logs", None)
        if logs is not None:
            stdout = "".join(getattr(logs, "stdout", ()) or ())
            stderr = "".join(getattr(logs, "stderr", ()) or ())
            if stdout:
                sections.append("stdout:\n" + stdout)
            if stderr:
                sections.append("stderr:\n" + stderr)
        for item in getattr(execution, "results", ()) or ():
            text = getattr(item, "text", None)
            if text:
                sections.append("result:\n" + text)

        execution_error = getattr(execution, "error", None)
        if execution_error is not None:
            sections.append(
                "error:\n"
                + str(getattr(execution_error, "name", "PythonError"))
                + ": "
                + str(getattr(execution_error, "value", "Execution failed."))
            )

        combined = "\n".join(sections) or "(No output.)"
        truncated = len(combined) > MAX_OUTPUT_CHARS
        if truncated:
            marker = "\n[Output truncated.]"
            combined = combined[: MAX_OUTPUT_CHARS - len(marker)] + marker
        response: dict[str, object] = {
            "output": combined,
            "truncated": truncated,
            "data_rows": len(result["rows"]),
            "data_truncated": bool(result.get("truncated", False)),
            "data_file": DATA_FILE,
        }
        if execution_error is not None:
            response["error"] = str(getattr(execution_error, "name", "PythonError"))
        return response

    def close(self) -> None:
        if self._sandbox is not None:
            sandbox, self._sandbox = self._sandbox, None
            sandbox.kill()


@contextmanager
def sandbox_run() -> Iterator[SandboxRun]:
    run = SandboxRun()
    try:
        yield run
    finally:
        run.close()
