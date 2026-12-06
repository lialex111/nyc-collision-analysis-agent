import csv
import os
from pathlib import Path

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[3]
RAW = ROOT / "data" / "raw"
FILES = {
    "crashes": "Motor_Vehicle_Collisions_-_Crashes_20261205.csv",
    "persons": "Motor_Vehicle_Collisions_-_Person_20261205.csv",
    "vehicles": "Motor_Vehicle_Collisions_-_Vehicles_20261205.csv",
}


def _column_name(header: str) -> str:
    return header.lower().replace(" ", "_")


def main() -> None:
    url = os.environ.get("CI_FIXTURE_DATABASE_URL")
    if not url:
        raise ValueError("Set CI_FIXTURE_DATABASE_URL to an empty staging database.")
    collision_ids: set[str] = set()
    with psycopg.connect(url) as conn:
        for table, filename in FILES.items():
            path = RAW / filename
            with path.open(newline="", encoding="utf-8-sig") as source:
                reader = csv.DictReader(source)
                if not reader.fieldnames:
                    raise ValueError(f"{path.name} has no header.")
                columns = [_column_name(header) for header in reader.fieldnames]
                conn.execute(
                    sql.SQL("CREATE TABLE public.{} ({})").format(
                        sql.Identifier(table),
                        sql.SQL(", ").join(
                            sql.SQL("{} text").format(sql.Identifier(column))
                            for column in columns
                        ),
                    )
                )
                count = 0
                with conn.cursor().copy(
                    sql.SQL("COPY public.{} ({}) FROM STDIN").format(
                        sql.Identifier(table),
                        sql.SQL(", ").join(map(sql.Identifier, columns)),
                    )
                ) as copy:
                    for row in reader:
                        if table == "crashes":
                            if not (
                                row["CRASH DATE"].startswith("01/")
                                and row["CRASH DATE"].endswith("/2025")
                            ):
                                continue
                            collision_ids.add(row["COLLISION_ID"])
                        elif row["COLLISION_ID"] not in collision_ids:
                            continue
                        copy.write_row([row[header] or None for header in reader.fieldnames])
                        count += 1
                print(f"{table}: {count} records", flush=True)
        if not collision_ids:
            raise ValueError("No January 2025 crash records found.")
        for table in FILES:
            conn.execute(
                sql.SQL("CREATE INDEX {} ON public.{} (collision_id)").format(
                    sql.Identifier(f"ci_{table}_collision_id_idx"),
                    sql.Identifier(table),
                )
            )
        views = (ROOT / "sql" / "clean_views.sql").read_text(encoding="utf-8")
        statements = "\n".join(
            line for line in views.splitlines() if line.strip() not in ("BEGIN;", "COMMIT;")
        )
        conn.execute(statements)


if __name__ == "__main__":
    main()
