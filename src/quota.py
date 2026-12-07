import psycopg

from src.config import get_setting


def reserve_request() -> bool:
    url = get_setting("QUOTA_DATABASE_URL")
    if not url:
        raise RuntimeError("QUOTA_DATABASE_URL is not configured.")
    with psycopg.connect(url, connect_timeout=10, autocommit=True) as conn:
        # Atomically reserve a slot in the shared 100-request daily quota via SQL function.
        # The database resets the counter on a new UTC day and returns False
        # without incrementing it when today's quota is exhausted.
        row = conn.execute("SELECT agent_quota.reserve_request()").fetchone()
    if row is None or not isinstance(row[0], bool):
        raise RuntimeError("Database quota returned an invalid result.")
    return row[0]
