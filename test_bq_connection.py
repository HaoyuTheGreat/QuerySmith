"""BQ connection smoke test — proves the read-only SA can query whale_tracker.

Run:
    source venv/bin/activate
    python test_bq_connection.py
"""

import os
from dotenv import load_dotenv
from google.cloud import bigquery
from google.api_core.exceptions import GoogleAPIError

load_dotenv()

project_id = os.environ["BQ_PROJECT_ID"]
dataset = os.environ["BQ_DATASET"]

client = bigquery.Client(project=project_id)

query = f"""
    SELECT COUNT(*) AS n_wallets
    FROM `{project_id}.{dataset}.wallets`
"""

try:
    row = next(iter(client.query(query).result()))
    print(f"[OK] Connected. `wallets` table has {row.n_wallets} rows.")
except GoogleAPIError as e:
    print(f"[FAIL] {type(e).__name__}: {e}")
    raise
