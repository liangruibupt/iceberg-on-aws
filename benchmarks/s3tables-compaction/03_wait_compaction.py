#!/usr/bin/env python3
"""Poll table B's maintenance job status until a compaction run finishes after the
load, then print file counts for A and B from Athena's "$files" metadata table.

Usage: python3 03_wait_compaction.py   (reads config.env / config.local.env)
"""
from __future__ import annotations
import datetime as dt, pathlib, time
import boto3
from common import cfg, bucket_arn, athena_query

c = cfg()
s3t = boto3.client("s3tables", region_name=c["REGION"])
arn_b = bucket_arn(c["BUCKET_B"])
started = dt.datetime.fromisoformat(pathlib.Path(".load_started_at").read_text().strip().replace("Z", "+00:00"))


def status() -> dict:
    r = s3t.get_table_maintenance_job_status(tableBucketARN=arn_b, namespace=c["NAMESPACE"], name=c["TABLE"])
    return r["status"].get("icebergCompaction", {})


def file_stats(bucket: str) -> tuple[int, float]:
    sql = (f'SELECT count(*), avg(file_size_in_bytes)/1048576.0 FROM '
           f'"{c["NAMESPACE"]}"."{c["TABLE"]}$files"')
    rows, _ = athena_query(sql, catalog=f"s3tablescatalog/{bucket}")
    return int(rows[0][0]), float(rows[0][1])


while True:
    s = status()
    last = s.get("lastRunTimestamp")
    print(dt.datetime.utcnow().strftime("%H:%M:%S"), s.get("status"), last, s.get("failureMessage", ""))
    if s.get("status") == "Successful" and last and last > started:
        n, mb = file_stats(c["BUCKET_B"])
        print(f"B after compaction: {n:,} files, avg {mb:,.1f} MB")
        if mb >= 64:          # compaction may run in several passes; wait until files are large
            break
    time.sleep(300)

n, mb = file_stats(c["BUCKET_A"])
print(f"A (compaction disabled): {n:,} files, avg {mb:,.2f} MB")
