"""Read-only BigQuery client wrapper with safety guardrails.

Every BQ call in this project goes through this class. Guardrails:
- Query timeout (prevents runaway queries from hanging the agent)
- Row cap (prevents LLM-generated SELECT * from dumping millions of rows)
"""

import os
import re

from dotenv import load_dotenv
from google.cloud import bigquery

load_dotenv()

_LIMIT_PATTERN = re.compile(r"\blimit\s+\d+\b", re.IGNORECASE)


def _format_field_type(field) -> str:
    if field.fields:
        inner = ", ".join(f"{f.name} {_format_field_type(f)}" for f in field.fields)
        base = f"STRUCT<{inner}>"
    else:
        base = field.field_type
    if field.mode == "REPEATED":
        return f"ARRAY<{base}>"
    return base


class BQClient:
    def __init__(
        self,
        project_id: str | None = None,
        dataset: str | None = None,
        timeout_sec: int = 30,
        max_rows: int = 1000,
    ):
        self.project_id = project_id or os.environ["BQ_PROJECT_ID"]
        self.dataset = dataset or os.environ["BQ_DATASET"]
        self.timeout_sec = timeout_sec
        self.max_rows = max_rows
        self._client = bigquery.Client(project=self.project_id)

    def describe_table(self, table_name: str) -> str:
        table_ref = f"{self.project_id}.{self.dataset}.{table_name}"
        try:
            table = self._client.get_table(table_ref)
        except Exception:
            return f"Table `{table_name}` not found in dataset `{self.dataset}`."

        lines = [f"Table: {table_ref}", ""]
        for field in table.schema:
            lines.append(f"  {field.name}: {_format_field_type(field)}")
        return "\n".join(lines)

    def _ensure_limit(self, sql: str) -> str:
        if _LIMIT_PATTERN.search(sql):
            return sql
        stripped = sql.rstrip().rstrip(";")
        return f"{stripped}\nLIMIT {self.max_rows}"

    def execute_sql(self, sql: str) -> list[dict]:
        safe_sql = self._ensure_limit(sql)

        job_config = bigquery.QueryJobConfig(
            job_timeout_ms=self.timeout_sec * 1000,
        )
        query_job = self._client.query(safe_sql, job_config=job_config)
        iterator = query_job.result(timeout=self.timeout_sec)

        rows = []
        for row in iterator:
            if len(rows) >= self.max_rows:
                break
            rows.append(dict(row))
        return rows


if __name__ == "__main__":
    bq = BQClient()

    print("--- describe_table('wallets') ---")
    print(bq.describe_table("wallets"))

    print("\n--- execute_sql with LIMIT ---")
    for r in bq.execute_sql(
        "SELECT address, status "
        "FROM `smart-wallets-tracker.whale_tracker.wallets` "
        "LIMIT 3"
    ):
        print(r)

    print("\n--- execute_sql WITHOUT LIMIT (guardrail should add one) ---")
    rows = bq.execute_sql(
        "SELECT address FROM `smart-wallets-tracker.whale_tracker.wallets`"
    )
    print(f"Got {len(rows)} rows (capped at {bq.max_rows})")
