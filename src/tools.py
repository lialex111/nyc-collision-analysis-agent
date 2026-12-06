from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Callable
from uuid import UUID

import psycopg
from pglast import ast, parse_sql
from pglast.stream import RawStream
from pglast.visitors import Visitor
from psycopg import sql

from src.charts import ChartData, create_chart
from src.config import get_setting
from src.python_sandbox import MAX_CODE_CHARS, SandboxRun

READER_ROLE = "nyc_agent_reader"
MAX_ROWS = 100
SAMPLE_ROWS = 3
SAFE_FUNCTIONS = {
    "abs", "array_agg", "avg", "btrim", "count", "date_part", "date_trunc",
    "dense_rank", "extract", "lag", "lead", "length", "lower", "ltrim",
    "max", "min", "rank", "round", "row_number", "rtrim", "string_agg",
    "sum", "upper",
}


def _connect() -> psycopg.Connection:
    url = get_setting("DATABASE_READONLY_URL")
    if not url:
        raise RuntimeError("DATABASE_READONLY_URL is not configured.")
    conn = psycopg.connect(url, connect_timeout=10)
    try:
        role, read_only, timeout = conn.execute(
            "SELECT current_user, current_setting('transaction_read_only'), "
            "current_setting('statement_timeout')"
        ).fetchone()
        if (role, read_only, timeout) != (READER_ROLE, "on", "5s"):
            raise RuntimeError("Database reader role or safety settings are invalid.")
        return conn
    except BaseException:
        conn.close()
        raise


def _views(conn: psycopg.Connection) -> list[str]:
    rows = conn.execute(
        """
        SELECT c.relname
        FROM pg_catalog.pg_class AS c
        JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind = 'v'
          AND pg_catalog.has_table_privilege(c.oid, 'SELECT')
        ORDER BY c.relname
        """
    ).fetchall()
    return [row[0] for row in rows]


def _json_value(value: Any) -> Any:
    if isinstance(value, (date, datetime, time, UUID)):
        return value.isoformat() if not isinstance(value, UUID) else str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return value


def list_tables() -> list[str]:
    """List public views available to the reader role."""
    with _connect() as conn:
        return _views(conn)


def describe_table(table: str) -> dict[str, object]:
    """Describe an accessible view and sample up to three of its rows."""
    if not isinstance(table, str) or not table:
        raise ValueError("table must be a non-empty view name.")
    with _connect() as conn:
        if table not in _views(conn):
            raise ValueError("Unknown or inaccessible view.")
        columns = conn.execute(
            """
            SELECT a.attname, pg_catalog.format_type(a.atttypid, a.atttypmod),
                   pg_catalog.col_description(c.oid, a.attnum)
            FROM pg_catalog.pg_class AS c
            JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
            JOIN pg_catalog.pg_attribute AS a ON a.attrelid = c.oid
            WHERE n.nspname = 'public' AND c.relname = %s AND c.relkind = 'v'
              AND a.attnum > 0 AND NOT a.attisdropped
            ORDER BY a.attnum
            """,
            (table,),
        ).fetchall()
        rows = conn.execute(
            sql.SQL("SELECT * FROM public.{} LIMIT {}").format(
                sql.Identifier(table), sql.Literal(SAMPLE_ROWS)
            )
        ).fetchall()
        return {
            "table": table,
            "columns": [
                {
                    "name": name,
                    "type": data_type,
                    "comment": comment,
                    "sample_values": [
                        _json_value(row[index]) for row in rows if row[index] is not None
                    ],
                }
                for index, (name, data_type, comment) in enumerate(columns)
            ],
        }


class _QueryValidator(Visitor):
    def __init__(self, views: set[str]):
        super().__init__()
        self.views = views
        self.ctes: set[str] = set()

    def visit_CommonTableExpr(self, ancestors: Any, node: ast.CommonTableExpr) -> None:
        self.ctes.add(node.ctename)
        if not isinstance(node.ctequery, ast.SelectStmt):
            raise ValueError("CTEs must contain SELECT queries.")

    def visit_SelectStmt(self, ancestors: Any, node: ast.SelectStmt) -> None:
        if node.intoClause or node.lockingClause:
            raise ValueError("SELECT INTO and row locking are not allowed.")

    def visit_RangeVar(self, ancestors: Any, node: ast.RangeVar) -> None:
        scoped_ctes = set()
        parent = ancestors
        while parent:
            if isinstance(parent.node, ast.SelectStmt) and parent.node.withClause:
                scoped_ctes.update(cte.ctename for cte in parent.node.withClause.ctes)
            parent = parent.parent
        if node.schemaname not in (None, "public") or (
            node.relname not in self.views
            and not (node.schemaname is None and node.relname in scoped_ctes)
        ):
            raise ValueError("Queries may access only the available views and CTEs.")

    def visit_FuncCall(self, ancestors: Any, node: ast.FuncCall) -> None:
        parts = [part.sval for part in node.funcname]
        if not (len(parts) == 1 or len(parts) == 2 and parts[0] == "pg_catalog"):
            raise ValueError("Only supported built-in functions are allowed.")
        if parts[-1] not in SAFE_FUNCTIONS:
            raise ValueError(f"Unsupported SQL function: {parts[-1]}.")


def _validate_sql(query: str, views: set[str]) -> tuple[str, set[str]]:
    statements = parse_sql(query)
    if len(statements) != 1 or not isinstance(statements[0].stmt, ast.SelectStmt):
        raise ValueError("Exactly one SELECT statement is required.")
    validator = _QueryValidator(views)
    validator(statements[0].stmt)
    return RawStream()(statements[0].stmt), validator.ctes


def run_sql(query: str) -> dict[str, object]:
    """Execute one restricted SELECT and return at most 100 rows."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must be a non-empty SQL SELECT.")
    with _connect() as conn:
        statement, ctes = _validate_sql(query, set(_views(conn)))
        if ctes:
            collision = conn.execute(
                "SELECT EXISTS (SELECT 1 FROM pg_catalog.pg_class "
                "WHERE relname = ANY(%s))",
                (list(ctes),),
            ).fetchone()[0]
            if collision:
                raise ValueError("CTE names must not match existing relation names.")
        cursor = conn.execute(
            sql.SQL("SELECT * FROM ({}) AS tool_result LIMIT {}").format(
                sql.SQL(statement), sql.Literal(MAX_ROWS + 1)
            )
        )
        rows = cursor.fetchall()
        return {
            "columns": [column.name for column in cursor.description],
            "rows": [[_json_value(value) for value in row] for row in rows[:MAX_ROWS]],
            "truncated": len(rows) > MAX_ROWS,
        }


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., object]

    def openai_definition(self) -> dict[str, object]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


TOOL_REGISTRY = {
    "list_tables": ToolSpec(
        name="list_tables",
        description="List accessible collision data views.",
        parameters={"type": "object", "properties": {}, "additionalProperties": False},
        handler=list_tables,
    ),
    "describe_table": ToolSpec(
        name="describe_table",
        description="Describe a view's columns, comments, and sample values.",
        parameters={
            "type": "object",
            "properties": {"table": {"type": "string"}},
            "required": ["table"],
            "additionalProperties": False,
        },
        handler=describe_table,
    ),
    "run_sql": ToolSpec(
        name="run_sql",
        description=(
            "Run one SELECT on accessible views; returns at most 100 rows and "
            "times out after 5 seconds. Allowed functions: "
            + ", ".join(sorted(SAFE_FUNCTIONS))
            + "."
        ),
        parameters={
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
            "additionalProperties": False,
        },
        handler=run_sql,
    ),
    "run_python": ToolSpec(
        name="run_python",
        description=(
            "Analyze the most recent run_sql result in an isolated Python sandbox. "
            "Read the CSV at /tmp/query_results.csv with pandas or csv. "
            "Internet access is disabled; stdout and results are capped."
        ),
        parameters={
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": MAX_CODE_CHARS,
                }
            },
            "required": ["code"],
            "additionalProperties": False,
        },
        handler=SandboxRun.run,
    ),
    "create_chart": ToolSpec(
        name="create_chart",
        description=(
            "Create a line or bar chart from verified query or Python results. "
            "Use at most 100 data points and 8 numeric series. Every row must "
            "contain exactly the x key and series keys; series values may be "
            "numeric or null. Do not invent values."
        ),
        parameters=ChartData.model_json_schema(),
        handler=create_chart,
    ),
}
TOOLS = [spec.openai_definition() for spec in TOOL_REGISTRY.values()]
