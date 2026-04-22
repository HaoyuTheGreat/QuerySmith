"""BQ connection smoke test — SUPERSEDED by bq_client.py's __main__ block.

Kept here as a historical artifact: this was the first script that proved
the read-only SA + IAM chain worked end-to-end (output was "[OK] Connected.
wallets table has 281 rows."). All active verification now lives in
`python bq_client.py`.
"""

# import os
# from dotenv import load_dotenv
# from google.cloud import bigquery
# from google.api_core.exceptions import GoogleAPIError
#
# load_dotenv()
#
# project_id = os.environ["BQ_PROJECT_ID"]
# dataset = os.environ["BQ_DATASET"]
#
# client = bigquery.Client(project=project_id)
#
# query = f"""
#     SELECT COUNT(*) AS n_wallets
#     FROM `{project_id}.{dataset}.wallets`
# """
#
# try:
#     row = next(iter(client.query(query).result()))
#     print(f"[OK] Connected. `wallets` table has {row.n_wallets} rows.")
# except GoogleAPIError as e:
#     print(f"[FAIL] {type(e).__name__}: {e}")
#     raise
