#!/usr/bin/env python3
"""Summarize an EMR query run: P50/P95 per query and arm, plus billed usage and cost.

Usage: python3 08_summarize_emr.py <TS>     (TS as in results/emr_query_a_<TS>.json)
Prices: us-east-1 EMR Serverless, x86. vCPU from Price List API
(USE1-EMR-SERVERLESS-vCPUHours); memory is the public list price.
"""
import json, sys
from common import pct

VCPU_H, GB_H = 0.052624, 0.0057785
ts = sys.argv[1]
# SKIP_ROUNDS=N drops the first N rounds (cold JVM / first file listing) from P50/P95.
import os
SKIP = int(os.environ.get("SKIP_ROUNDS", "0"))
print(f"rounds skipped: {SKIP}")
base, cost = {}, {}
print("| Query | Arm | ok / n | P50 s | P95 s | P50 vs A |\n|---|---|---:|---:|---:|---:|")
data = {a: json.load(open(f"results/emr_query_{a}_{ts}.json")) for a in "ab"}
jobs = {a: json.load(open(f"results/emr_query_{a}_{ts}_job.json")) for a in "ab"}
for qi in sorted({r["query"] for r in data["a"]["runs"]}, key=lambda q: int(q[1:])):
    for a in "ab":
        rs = [r for r in data[a]["runs"] if r["query"] == qi and r["round"] >= SKIP]
        ms = [r["ms"] for r in rs if r["ok"]]
        p50, p95 = pct(ms, 50), pct(ms, 95)
        if a == "a":
            base[qi] = p50
        d = f"{(p50 - base[qi]) / base[qi] * 100:+.1f}%" if a == "b" and p50 and base[qi] else ""
        print(f"| {qi} | {a.upper()} | {len(ms)}/{len(rs)} | {p50 / 1000:.2f} | {p95 / 1000:.2f} | {d} |")
print("\n| Arm | data files | job wall s | billed vCPU-h | billed memory GB-h | cost USD | cost per query USD |")
print("|---|---:|---:|---:|---:|---:|---:|")
for a in "ab":
    b = jobs[a]["billed"]
    c = b["vCPUHour"] * VCPU_H + b["memoryGBHour"] * GB_H
    n = len(data[a]["runs"])
    print(f"| {a.upper()} | {data[a]['data_files']:,} | {jobs[a]['totalExecutionDurationSeconds']} | "
          f"{b['vCPUHour']:.2f} | {b['memoryGBHour']:.2f} | {c:.2f} | {c / n:.3f} |")
for a in "ab":
    print(f"{a.upper()} window: {data[a]['start']} .. {data[a]['end']}")
