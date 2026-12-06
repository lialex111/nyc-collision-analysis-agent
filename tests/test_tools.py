from types import SimpleNamespace

import pytest

from src import tools


VIEWS = {"crashes_clean", "persons_clean", "vehicles_clean"}


@pytest.mark.parametrize(
    "query",
    [
        "SELECT count(*) FROM crashes_clean",
        "WITH monthly AS (SELECT crash_ts FROM crashes_clean) "
        "SELECT date_trunc('month', crash_ts), count(*) FROM monthly GROUP BY 1",
        "SELECT collision_id FROM public.vehicles_clean WHERE vehicle_occupants > 2",
    ],
)
def test_validate_allows_common_analysis_queries(query):
    statement, _ = tools._validate_sql(query, VIEWS)
    assert statement


@pytest.mark.parametrize(
    "query",
    [
        "SELECT * FROM crashes",
        "SELECT * FROM pg_catalog.pg_class",
        "SELECT 1; SELECT 2",
        "DELETE FROM crashes_clean",
        "WITH changed AS (DELETE FROM crashes RETURNING *) SELECT * FROM changed",
        "SELECT * INTO copied FROM crashes_clean",
        "SELECT * FROM crashes_clean FOR UPDATE",
        "SELECT set_config('statement_timeout', '0', true)",
        "SELECT pg_catalog.set_config('transaction_read_only', 'off', true)",
        "SELECT pg_sleep(10)",
        "SELECT * FROM pg_class WHERE EXISTS "
        "(WITH pg_class AS (SELECT 1) SELECT * FROM pg_class)",
    ],
)
def test_validate_rejects_unsafe_queries(query):
    with pytest.raises(ValueError):
        tools._validate_sql(query, VIEWS)


class FakeCursor:
    def __init__(self, rows, columns=()):
        self.rows = rows
        self.description = [SimpleNamespace(name=name) for name in columns]

    def fetchone(self):
        return self.rows[0]

    def fetchall(self):
        return self.rows


class FakeConnection:
    def __init__(self, rows=(), collision=False):
        self.rows = rows
        self.collision = collision
        self.queries = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def execute(self, query, params=None):
        statement = query.as_string() if hasattr(query, "as_string") else query
        self.queries.append(statement)
        if "SELECT EXISTS" in statement:
            return FakeCursor([(self.collision,)])
        return FakeCursor(self.rows, ["collision_id"])


def test_run_sql_caps_rows_and_reports_truncation(monkeypatch):
    conn = FakeConnection([(str(i),) for i in range(101)])
    monkeypatch.setattr(tools, "_connect", lambda: conn)
    monkeypatch.setattr(tools, "_views", lambda connection: sorted(VIEWS))
    result = tools.run_sql("SELECT collision_id FROM crashes_clean")
    assert len(result["rows"]) == 100
    assert result["truncated"] is True
    assert "LIMIT 101" in conn.queries[-1]


def test_cte_cannot_shadow_existing_database_relation(monkeypatch):
    conn = FakeConnection(collision=True)
    monkeypatch.setattr(tools, "_connect", lambda: conn)
    monkeypatch.setattr(tools, "_views", lambda connection: sorted(VIEWS))
    with pytest.raises(ValueError, match="CTE names"):
        tools.run_sql("WITH pg_class AS (SELECT 1) SELECT * FROM pg_class")


def test_describe_returns_comments_and_sample_values(monkeypatch):
    class DescriptionConnection(FakeConnection):
        def execute(self, query, params=None):
            statement = query.as_string() if hasattr(query, "as_string") else query
            if "col_description" in statement:
                return FakeCursor([("collision_id", "text", "Collision identifier")])
            return FakeCursor([("one",), (None,), ("two",)])

    conn = DescriptionConnection()
    monkeypatch.setattr(tools, "_connect", lambda: conn)
    monkeypatch.setattr(tools, "_views", lambda connection: sorted(VIEWS))
    result = tools.describe_table("crashes_clean")
    assert result["columns"] == [
        {
            "name": "collision_id",
            "type": "text",
            "comment": "Collision identifier",
            "sample_values": ["one", "two"],
        }
    ]
    with pytest.raises(ValueError, match="Unknown or inaccessible"):
        tools.describe_table("crashes")


def test_reader_connection_rejects_unsafe_configuration(monkeypatch):
    conn = FakeConnection([("neondb_owner", "off", "0")])
    conn.close = lambda: setattr(conn, "closed", True)
    monkeypatch.setenv("DATABASE_READONLY_URL", "postgresql://example")
    monkeypatch.setattr(tools.psycopg, "connect", lambda *args, **kwargs: conn)
    with pytest.raises(RuntimeError, match="safety settings"):
        tools._connect()
    assert conn.closed
