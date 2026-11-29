"""Quick DuckDB check: attach both table buckets and time one small query (Q3)."""
import time
import duckdb
from common import bucket_arn

con = duckdb.connect()
con.execute("INSTALL httpfs; LOAD httpfs; INSTALL aws; LOAD aws; INSTALL iceberg; LOAD iceberg;")
con.execute("CREATE OR REPLACE SECRET s3 (TYPE s3, PROVIDER credential_chain, REGION 'us-east-1')")
for a, b in (("a", "iceberg-bench-a-nocompact"), ("b", "iceberg-bench-b-compact")):
    con.execute(f"ATTACH '{bucket_arn(b)}' AS {a} (TYPE iceberg, ENDPOINT_TYPE s3_tables)")
    t = time.time()
    r = con.execute(f"SELECT vendor_id, count(*) FROM {a}.bench.trips WHERE pickup_ts BETWEEN "
                    "timestamp '2024-03-01' AND timestamp '2024-03-07 23:59:59' GROUP BY 1 ORDER BY 1").fetchall()
    print(a, r, f"{time.time() - t:.1f}s", flush=True)
