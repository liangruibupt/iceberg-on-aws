#!/usr/bin/env python3
"""Summarize the fair cross-engine run (run_fair.sh).

Reads results/fair_{athena,duckdb,emr}_{c1,c10}_*.json. Concurrency 1 drops the
warm-up round 0, leaving 20 samples per query and table; concurrency 10 keeps its
single round of 10. Prints P50/P95 per engine, query, table, plus cost per query.
"""
from __future__ import annotations
import glob, json
from common import pct

VCPU_H, GB_H, DUCK_H, ATHENA_TB = 0.052624, 0.0057785, 3.9936, 5.0


def load(engine: str, conc: str):
    """Return (samples{(arm,query)->[ms]}, cost_usd_total, n_queries)."""
    s: dict = {}
    cost, nq = 0.0, 0
    if engine == "athena":
        for f in glob.glob(f"results/fair_athena_{conc}_athena_*.json"):
            for r in json.load(open(f))["runs"]:
                if conc == "c1" and r["round"] == 0:
                    continue
                nq += 1
                cost += (max(r["scanned_bytes"] or 0, 10 * 2**20)) / 2**40 * ATHENA_TB
                if r["state"] == "SUCCEEDED":
                    s.setdefault((r["arm"], r["query"]), []).append(r["total_ms"])
    elif engine == "duckdb":
        for f in glob.glob(f"results/fair_duckdb_{conc}_*.json"):
            d = json.load(open(f))
            for r in d["runs"]:
                if conc == "c1" and r["round"] == 0:
                    continue
                nq += 1
                if r["ok"]:
                    s.setdefault((r["arm"], r["query"]), []).append(r["ms"])
            # instance cost apportioned by the measured wall time of the queries
            cost += sum(r["ms"] or 0 for r in d["runs"] if not (conc == "c1" and r["round"] == 0)) \
                / (1 if conc == "c1" else 10) / 3.6e6 * DUCK_H
    else:
        for arm in "ab":
            for f in glob.glob(f"results/fair_emr_{conc}_{arm}_*[0-9].json"):
                d = json.load(open(f))
                job = json.load(open(f.replace(".json", "_job.json")))["billed"]
                runs = d["runs"]
                # job cost shared over all executions in the job (incl. the warm-up round)
                c = job["vCPUHour"] * VCPU_H + job["memoryGBHour"] * GB_H
                keep = [r for r in runs if not (conc == "c1" and r["round"] == 0)]
                cost += c * len(keep) / max(len(runs), 1)
                nq += len(keep)
                for r in keep:
                    if r["ok"]:
                        s.setdefault((arm.upper(), r["query"]), []).append(r["ms"])
    return s, cost, nq


engines = [("athena", "Athena"), ("emr", "EMR Serverless (64 vCPU)"), ("duckdb", "DuckDB (64 vCPU)")]
for conc, label in (("c1", "concurrency 1, 20 samples"), ("c10", "concurrency 10, 10 samples")):
    data = {e: load(e, conc) for e, _ in engines}
    print(f"\n### {label}\n")
    print("| Query | Table | " + " | ".join(f"{n} P50 s | {n} P95 s" for _, n in engines) + " |")
    print("|---|---|" + "---:|---:|" * len(engines))
    for q in ("Q1", "Q2", "Q3", "Q4"):
        for arm in "AB":
            cells = []
            for e, _ in engines:
                v = data[e][0].get((arm, q), [])
                p50, p95 = pct(v, 50), pct(v, 95)
                cells.append(f"{p50/1000:.2f}" if p50 else "n/a")
                cells.append(f"{p95/1000:.2f} (n={len(v)})" if p95 else "n/a")
            print(f"| {q} | {arm} | " + " | ".join(cells) + " |")
    print("\n| Engine | queries | total cost USD | cost per query USD |\n|---|---:|---:|---:|")
    for e, n in engines:
        _, c, nq = data[e]
        print(f"| {n} | {nq} | {c:.2f} | {c / nq if nq else 0:.4f} |")
