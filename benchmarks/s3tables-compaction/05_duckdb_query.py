#!/usr/bin/env python3
"""Same query set with DuckDB, reading A and B in place through the S3 Tables
Iceberg REST catalog. Based on duckdb-scenarios-explorer scenario 09
(scenarios/09_iceberg/cloud_s3tables.py: ATTACH '<arn>' (TYPE iceberg, ENDPOINT_TYPE s3_tables)).

Runs on the EC2 instance itself, so there is no per-TB charge: cost = instance time
+ S3 Tables GET requests. Concurrency: CONCURRENCY threads, each with its own cursor.
Writes results/duckdb_<ts>.json and a P50/P95 table.
"""
from __future__ import annotations
import concurrent.futures as cf, datetime as dt, json, pathlib, time
import duckdb
from common import cfg, bucket_arn, pct

c = cfg()
CONC, ROUNDS = int(c["CONCURRENCY"]), int(c["ROUNDS"])
QUERIES = [l.strip() for l in (pathlib.Path(__file__).parent / "queries.sql").read_text().splitlines()
           if l.strip() and not l.startswith("--")]

con = duckdb.connect()
# Cap memory: 2 concurrent 100 GB scans reached 8 GB RSS on a 16 GB host without a limit.
con.execute(f"SET memory_limit='{c.get('DUCKDB_MEMORY_LIMIT', '3GB')}'")
con.execute("SET preserve_insertion_order=false")
con.execute("INSTALL httpfs; LOAD httpfs; INSTALL aws; LOAD aws; INSTALL iceberg; LOAD iceberg;")
con.execute(f"CREATE OR REPLACE SECRET s3 (TYPE s3, PROVIDER credential_chain, REGION '{c['REGION']}')")
for arm, b in (("a", c["BUCKET_A"]), ("b", c["BUCKET_B"])):
    con.execute(f"ATTACH '{bucket_arn(b)}' AS {arm} (TYPE iceberg, ENDPOINT_TYPE s3_tables)")


def timed(sql: str) -> float:
    cur = con.cursor()
    t = time.perf_counter()
    cur.execute(sql).fetchall()
    return (time.perf_counter() - t) * 1000


runs = []
for rnd in range(ROUNDS):
    for arm in ("A", "B"):
        for qi, q in enumerate(QUERIES, 1):
            sql = q.format(t=f"{arm.lower()}.{c['NAMESPACE']}.{c['TABLE']}").rstrip(";")
            with cf.ThreadPoolExecutor(CONC) as ex:
                for f in [ex.submit(timed, sql) for _ in range(CONC)]:
                    try:
                        runs.append({"round": rnd, "arm": arm, "query": f"Q{qi}", "ms": f.result(), "ok": True})
                    except Exception as e:          # noqa: BLE001 - record and continue
                        runs.append({"round": rnd, "arm": arm, "query": f"Q{qi}", "ms": None, "ok": False, "err": str(e)[:300]})
            print(f"round {rnd} {arm} Q{qi} done")

out = pathlib.Path("results"); out.mkdir(exist_ok=True)
fn = out / f"duckdb_{dt.datetime.utcnow():%Y%m%dT%H%M%S}.json"
fn.write_text(json.dumps({"duckdb": duckdb.__version__, "concurrency": CONC, "runs": runs}, indent=1))
print("\n| Query | Arm | ok / n | P50 s | P95 s | Δ P50 vs A |\n|---|---|---:|---:|---:|---:|")
for qi in range(1, len(QUERIES) + 1):
    base = None
    for arm in ("A", "B"):
        rs = [r for r in runs if r["arm"] == arm and r["query"] == f"Q{qi}"]
        ms = [r["ms"] for r in rs if r["ok"]]
        p50, p95 = pct(ms, 50), pct(ms, 95)
        base = p50 if arm == "A" else base
        d = f"{(p50 - base) / base * 100:+.1f}%" if arm == "B" and base and p50 else ""
        print(f"| Q{qi} | {arm} | {len(ms)}/{len(rs)} | {p50/1000 if p50 else 0:.2f} | {p95/1000 if p95 else 0:.2f} | {d} |")
print(f"saved {fn}")
