"""Shared helpers: config loading, bucket ARN lookup, Athena execution, percentiles."""
from __future__ import annotations
import os, pathlib, re, time
import boto3

HERE = pathlib.Path(__file__).resolve().parent


def cfg() -> dict:
    out: dict = {}
    for name in ("config.env", "config.local.env"):
        p = HERE / name
        if p.exists():
            for line in p.read_text().splitlines():
                m = re.match(r"^([A-Z_]+)=([^#]*)", line.strip())
                if m:
                    out[m.group(1)] = m.group(2).strip()
    out.update({k: v for k, v in os.environ.items() if k in out})
    return out


_C = cfg()


def bucket_arn(name: str) -> str:
    s3t = boto3.client("s3tables", region_name=_C["REGION"])
    for b in s3t.list_table_buckets(prefix=name)["tableBuckets"]:
        if b["name"] == name:
            return b["arn"]
    raise SystemExit(f"table bucket {name} not found")


def athena_query(sql: str, catalog: str, database: str | None = None) -> tuple[list, dict]:
    """Run one query to completion. Returns (rows, stats) where stats holds the
    Athena-reported timings, bytes scanned and final state."""
    ath = boto3.client("athena", region_name=_C["REGION"])
    ctx = {"Catalog": catalog, "Database": database or _C["NAMESPACE"]}
    qid = ath.start_query_execution(
        QueryString=sql, QueryExecutionContext=ctx, WorkGroup=_C["ATHENA_WORKGROUP"],
        ResultConfiguration={"OutputLocation": _C["ATHENA_OUTPUT"]})["QueryExecutionId"]
    while True:
        q = ath.get_query_execution(QueryExecutionId=qid)["QueryExecution"]
        state = q["Status"]["State"]
        if state in ("SUCCEEDED", "FAILED", "CANCELLED"):
            break
        time.sleep(0.5)
    st = q.get("Statistics", {})
    stats = {"id": qid, "state": state,
             "reason": q["Status"].get("StateChangeReason", ""),
             "engine_ms": st.get("EngineExecutionTimeInMillis"),
             "total_ms": st.get("TotalExecutionTimeInMillis"),
             "queue_ms": st.get("QueryQueueTimeInMillis"),
             "planning_ms": st.get("QueryPlanningTimeInMillis"),
             "scanned_bytes": st.get("DataScannedInBytes")}
    rows = []
    if state == "SUCCEEDED":
        res = ath.get_query_results(QueryExecutionId=qid, MaxResults=100)
        rows = [[c.get("VarCharValue") for c in r["Data"]] for r in res["ResultSet"]["Rows"][1:]]
    return rows, stats


def pct(vals: list[float], p: float) -> float | None:
    v = sorted(x for x in vals if x is not None)
    if not v:
        return None
    k = (len(v) - 1) * p / 100
    f = int(k)
    return v[f] + (v[min(f + 1, len(v) - 1)] - v[f]) * (k - f)
