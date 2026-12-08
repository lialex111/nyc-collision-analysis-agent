import psycopg

from src.config import get_setting


def reserve_request(client_ip: str) -> bool:
    url = get_setting("QUOTA_DATABASE_URL")
    if not url:
        raise RuntimeError("QUOTA_DATABASE_URL is not configured.")
    with psycopg.connect(url, connect_timeout=10, autocommit=True) as conn:
        # The database atomically enforces both the shared and per-IP UTC-day limits.
        row = conn.execute(
            "SELECT agent_quota.reserve_request(%s::inet)",
            (client_ip,),
        ).fetchone()
    if row is None or not isinstance(row[0], bool):
        raise RuntimeError("Database quota returned an invalid result.")
    return row[0]
