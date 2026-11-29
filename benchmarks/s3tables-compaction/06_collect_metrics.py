#!/usr/bin/env python3
"""Collect CloudWatch request metrics (per table bucket) for a load-test window and
Cost Explorer spend by usage type.

  python3 06_collect_metrics.py results/athena_<ts>.json      # CloudWatch window from the run file
  python3 06_collect_metrics.py --cost 2026-12-01 2026-12-05   # Cost Explorer (lags ~24 h)

CloudWatch: S3 Tables request metrics must be enabled per table bucket (01_setup.sh).
The metric namespace and names are discovered with list_metrics instead of being
hard-coded; the script prints what it found and sums GET/PUT/request counts and
5xx (503 SlowDown) errors per bucket.
"""
from __future__ import annotations
import datetime as dt, json, sys
import boto3
from common import cfg

c = cfg()
cw = boto3.client("cloudwatch", region_name=c["REGION"])


def bucket_metrics(bucket: str, start: dt.datetime, end: dt.datetime) -> dict:
    found = {}
    for ns in ("AWS/S3/Tables", "AWS/S3Tables", "AWS/S3"):
        for m in cw.get_paginator("list_metrics").paginate(Namespace=ns):
            for metric in m["Metrics"]:
                dims = {d["Name"]: d["Value"] for d in metric["Dimensions"]}
                if bucket not in dims.values():
                    continue
                pts = cw.get_metric_statistics(Namespace=ns, MetricName=metric["MetricName"],
                                               Dimensions=metric["Dimensions"], StartTime=start,
                                               EndTime=end, Period=60, Statistics=["Sum"])["Datapoints"]
                key = f"{ns}:{metric['MetricName']}:{','.join(f'{k}={v}' for k, v in dims.items() if v != bucket)}"
                found[key] = sum(p["Sum"] for p in pts)
    return found


def cost(start: str, end: str) -> None:
    ce = boto3.client("ce", region_name="us-east-1")
    r = ce.get_cost_and_usage(
        TimePeriod={"Start": start, "End": end}, Granularity="DAILY",
        Metrics=["UnblendedCost", "UsageQuantity"],
        Filter={"Dimensions": {"Key": "SERVICE", "Values": ["Amazon Simple Storage Service", "Amazon Athena", "Amazon EMR"]}},
        GroupBy=[{"Type": "DIMENSION", "Key": "USAGE_TYPE"}])
    agg: dict = {}
    for day in r["ResultsByTime"]:
        for g in day["Groups"]:
            u = g["Keys"][0]
            if "Tables" in u or "Athena" in u or "DataScanned" in u or "EMR" in u:
                a = agg.setdefault(u, [0.0, 0.0])
                a[0] += float(g["Metrics"]["UnblendedCost"]["Amount"])
                a[1] += float(g["Metrics"]["UsageQuantity"]["Amount"])
    print("| Usage type | Cost USD | Usage quantity |\n|---|---:|---:|")
    for u, (cst, q) in sorted(agg.items(), key=lambda x: -x[1][0]):
        print(f"| {u} | {cst:,.4f} | {q:,.2f} |")
    print("\nPer-arm split needs the 'arm' cost allocation tag activated (see 01_setup.sh).")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--cost"]:
        cost(sys.argv[2], sys.argv[3])
        sys.exit(0)
    run = json.load(open(sys.argv[1]))
    start = dt.datetime.fromisoformat(run["start"].rstrip("Z")) - dt.timedelta(minutes=2)
    end = dt.datetime.fromisoformat(run["end"].rstrip("Z")) + dt.timedelta(minutes=5)
    for arm, b in (("A", c["BUCKET_A"]), ("B", c["BUCKET_B"])):
        print(f"\n## {arm} ({b}) {start:%H:%M}-{end:%H:%M} UTC")
        for k, v in sorted(bucket_metrics(b, start, end).items()):
            print(f"  {k}: {v:,.0f}")
