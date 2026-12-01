#!/usr/bin/env python3
"""S3 Tables cost model: small files without compaction vs. with compaction.

Scenario (from the task brief):
  * 1 TB of table data written as 1 MB data files  -> 1,048,576 objects
  * compaction rewrites them into ~512 MB files    -> 2,048 objects
  * 1,000 full-table-scan queries per month (Athena)

Prices: AWS Price List API, service AmazonS3 / AmazonAthena, regionCode us-east-1,
read 2026-11-29 (see docs/01-s3-tables-cost-components.md).

Request-count assumptions (the only non-price inputs) are explicit below and are
varied in the sensitivity table. Run:  python3 s3tables_compaction_model.py
"""
from __future__ import annotations

GB_PER_TB = 1024
MB_PER_TB = 1024 * 1024

# ---- us-east-1 unit prices (USD) -------------------------------------------
P = {
    "storage_gb_month": 0.0265,       # Tables-TimedStorage-ByteHrs, first 50 TB
    "put_per_1k": 0.005,              # Tables-Requests-Tier1 (PUT/COPY/POST/LIST)
    "get_per_1k": 0.0004,             # Tables-Requests-Tier2 (GET and all other)
    "monitor_per_1k_obj": 0.025,      # Tables-MonitoredObjects (per month)
    "compact_per_1k_obj": 0.002,      # Tables-CompactedObjects (binpack)
    "compact_per_gb": 0.005,          # Tables-ProcessedBytes (binpack)
    "athena_per_tb": 5.00,            # USE1-DataScannedInTB
}

# ---- scenario ----------------------------------------------------------------
DATA_TB = 1.0
SMALL_MB = 1
LARGE_MB = 512
QUERIES_PER_MONTH = 1000

# ---- request assumptions (per full scan) -------------------------------------
# Small file (1 MB): Trino/Athena reads a Parquet file below the small-file
# threshold (Trino default parquet.small-file-threshold = 3MB) in one request.
GETS_PER_SMALL_FILE = 1
# Large file (512 MB): 1 footer read + ranged reads. The first version assumed
# ~8 MB per read (Trino parquet.max-buffer-size default), i.e. 65 GETs per file.
# The 100 GB benchmark measured ~256 GETs per 485 MB file per Athena query
# (CloudWatch: 10.25 M GETs / 200 queries / 200 files), i.e. ~2 MB per read.
# RANGE_MB = 2 uses the measured value; MODEL_RANGE_MB keeps the old assumption
# for comparison.
RANGE_MB = 2
MODEL_RANGE_MB = 8
# Days the pre-compaction files stay billable after compaction, until snapshot
# expiration (default max snapshot age 120 h = 5 d) plus unreferenced file
# removal (default 3 d to mark noncurrent + 10 d to delete) -> up to ~18 days.
OVERLAP_DAYS = 18


def objects(file_mb: float) -> int:
    return int(DATA_TB * MB_PER_TB / file_mb)


def gets_per_scan(file_mb: float, gets_small: int = GETS_PER_SMALL_FILE,
                  range_mb: float = RANGE_MB) -> int:
    n = objects(file_mb)
    if file_mb <= 3:
        return n * gets_small
    return n * (1 + int(file_mb / range_mb))


def monthly(file_mb: float, queries: int = QUERIES_PER_MONTH,
            gets_small: int = GETS_PER_SMALL_FILE, range_mb: float = RANGE_MB) -> dict:
    gb = DATA_TB * GB_PER_TB
    n = objects(file_mb)
    g = gets_per_scan(file_mb, gets_small, range_mb) * queries
    return {
        "objects": n,
        "storage": gb * P["storage_gb_month"],
        "monitoring": n / 1000 * P["monitor_per_1k_obj"],
        "get_requests": g / 1000 * P["get_per_1k"],
        "athena_scan": DATA_TB * queries * P["athena_per_tb"],
        "gets_per_month": g,
    }


def one_time() -> dict:
    gb = DATA_TB * GB_PER_TB
    n_small, n_large = objects(SMALL_MB), objects(LARGE_MB)
    return {
        "initial_put_small_files": n_small / 1000 * P["put_per_1k"],
        "compaction_objects": n_small / 1000 * P["compact_per_1k_obj"],
        "compaction_bytes": gb * P["compact_per_gb"],
        "compaction_put_new_files": n_large / 1000 * P["put_per_1k"],
        "overlap_storage": gb * P["storage_gb_month"] * OVERLAP_DAYS / 30,
        "overlap_monitoring": n_small / 1000 * P["monitor_per_1k_obj"] * OVERLAP_DAYS / 30,
    }


def fmt(x: float) -> str:
    return f"${x:,.2f}"


def main() -> None:
    a, b = monthly(SMALL_MB), monthly(LARGE_MB)
    rows = ["storage", "monitoring", "get_requests", "athena_scan"]
    print("## Steady-state monthly cost (1 TB, 1,000 full scans/month, us-east-1)\n")
    print("| Item | A: no compaction (1 MB x 1,048,576) | B: compacted (512 MB x 2,048) | B vs A |")
    print("|---|---:|---:|---:|")
    for r in rows:
        d = (b[r] - a[r]) / a[r] * 100 if a[r] else 0
        print(f"| {r} | {fmt(a[r])} | {fmt(b[r])} | {d:+.1f}% |")
    ta, tb = sum(a[r] for r in rows), sum(b[r] for r in rows)
    print(f"| **total** | **{fmt(ta)}** | **{fmt(tb)}** | **{(tb-ta)/ta*100:+.1f}%** |")
    xa, xb = ta - a["athena_scan"], tb - b["athena_scan"]
    print(f"| total excl. Athena scan | {fmt(xa)} | {fmt(xb)} | {(xb-xa)/xa*100:+.1f}% |")
    print(f"\nGET requests per month: A {a['gets_per_month']:,} vs B {b['gets_per_month']:,}")

    o = one_time()
    print("\n## One-time cost of compacting once (B only)\n")
    print("| Item | Cost |\n|---|---:|")
    for k, v in o.items():
        print(f"| {k} | {fmt(v)} |")
    comp = sum(v for k, v in o.items() if k != "initial_put_small_files")
    print(f"| **compaction total (excl. initial write, both tables pay it)** | **{fmt(comp)}** |")
    saving = xa - xb
    print(f"\nMonthly saving excluding Athena: {fmt(saving)}; payback of one-time "
          f"compaction cost: {comp / saving * 30:.1f} days")

    print("\n## Sensitivity: monthly saving of B vs A, excluding Athena scan\n")
    print("| queries/month | 1 GET per small file | 2 GETs | 3 GETs |")
    print("|---:|---:|---:|---:|")
    for q in (100, 1000, 10000):
        cells = []
        for g in (1, 2, 3):
            ma, mb = monthly(SMALL_MB, q, g), monthly(LARGE_MB, q, g)
            sa = ma["storage"] + ma["monitoring"] + ma["get_requests"]
            sb = mb["storage"] + mb["monitoring"] + mb["get_requests"]
            cells.append(fmt(sa - sb))
        print(f"| {q:,} | " + " | ".join(cells) + " |")

    print("\n## Old assumption vs measured: GETs per 512 MB file, 1,000 queries/month\n")
    print("| Read size per GET | GETs per large file | B GET cost | B S3 Tables side | Saving vs A (excl. Athena) |")
    print("|---|---:|---:|---:|---:|")
    for label, rmb in ((f"{MODEL_RANGE_MB} MB (first model)", MODEL_RANGE_MB),
                       (f"{RANGE_MB} MB (measured, 100 GB run)", RANGE_MB)):
        mb = monthly(LARGE_MB, range_mb=rmb)
        sb = mb["storage"] + mb["monitoring"] + mb["get_requests"]
        print(f"| {label} | {1 + int(LARGE_MB / rmb)} | {fmt(mb['get_requests'])} | "
              f"{fmt(sb)} | {(sb - xa) / xa * 100:+.1f}% |")


if __name__ == "__main__":
    main()
