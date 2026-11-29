#!/usr/bin/env python3
"""Concurrent Athena load test against table A and table B.

For each table: ROUNDS rounds; in each round every query in queries.sql is submitted
CONCURRENCY times in parallel. Records Athena-reported timings, bytes scanned and
failures (e.g. S3 SlowDown / 503 surfaced as query errors), and writes
results/athena_<ts>.json plus a P50/P95 summary table.
"""
from __future__ import annotations
import concurrent.futures as cf, datetime as dt, json, pathlib
from common import cfg, athena_query, pct

c = cfg()
CONC, ROUNDS = int(c["CONCURRENCY"]), int(c["ROUNDS"])
QUERIES = [l.strip() for l in (pathlib.Path(__file__).parent / "queries.sql").read_text().splitlines()
           if l.strip() and not l.startswith("--")]
ARMS = {"A": c["BUCKET_A"], "B": c["BUCKET_B"]}

runs, t0 = [], dt.datetime.utcnow()
for rnd in range(ROUNDS):
    for arm, bucket in ARMS.items():          # alternate arms every round to spread time-of-day effects
        for qi, q in enumerate(QUERIES, 1):
            sql = q.format(t=f'"{c["NAMESPACE"]}"."{c["TABLE"]}"').rstrip(";")
            with cf.ThreadPoolExecutor(CONC) as ex:
                futs = [ex.submit(athena_query, sql, f"s3tablescatalog/{bucket}") for _ in range(CONC)]
                for f in futs:
                    _, st = f.result()
                    runs.append({"round": rnd, "arm": arm, "query": f"Q{qi}", **st})
            print(f"round {rnd} {arm} Q{qi} done")
t1 = dt.datetime.utcnow()

out = pathlib.Path("results"); out.mkdir(exist_ok=True)
fn = out / f"athena_{t0:%Y%m%dT%H%M%S}.json"
fn.write_text(json.dumps({"start": t0.isoformat() + "Z", "end": t1.isoformat() + "Z",
                          "concurrency": CONC, "rounds": ROUNDS, "runs": runs}, indent=1, default=str))

print("\n| Query | Arm | n ok / n | P50 total s | P95 total s | P50 planning s | GB scanned / query | Δ P50 vs A |")
print("|---|---|---:|---:|---:|---:|---:|---:|")
for qi in range(1, len(QUERIES) + 1):
    base = None
    for arm in ARMS:
        rs = [r for r in runs if r["arm"] == arm and r["query"] == f"Q{qi}"]
        ok = [r for r in rs if r["state"] == "SUCCEEDED"]
        p50 = pct([r["total_ms"] for r in ok], 50)
        p95 = pct([r["total_ms"] for r in ok], 95)
        pl = pct([r["planning_ms"] for r in ok], 50)
        gb = pct([r["scanned_bytes"] for r in ok], 50)
        base = p50 if arm == "A" else base
        delta = f"{(p50 - base) / base * 100:+.1f}%" if arm == "B" and base and p50 else ""
        f = lambda x, d=1000: f"{x / d:.2f}" if x is not None else "n/a"
        print(f"| Q{qi} | {arm} | {len(ok)}/{len(rs)} | {f(p50)} | {f(p95)} | {f(pl)} | {f(gb, 2**30)} | {delta} |")
fails = [r for r in runs if r["state"] != "SUCCEEDED"]
print(f"\nfailures: {len(fails)}" + "".join(f"\n  {r['arm']} {r['query']}: {r['reason'][:160]}" for r in fails[:10]))
print(f"saved {fn}")
