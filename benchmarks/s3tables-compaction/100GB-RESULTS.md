# Results: 100 GB, compaction off (A) vs. on (B) / 实测结果：100 GB，关闭（A）与开启（B）compaction

Run date 2026-11-29, us-east-1. Raw data in [`results/`](results/).
运行日期 2026-11-29，us-east-1；原始数据见 [`results/`](results/)。

## English

### Setup as measured

| | A: compaction disabled | B: compaction default (auto / binpack, 512 MB target) |
|---|---|---|
| Written | 04:20–04:29 UTC, one EMR Serverless Spark job (EMR 7.12, 32 executors), identical rows | same job, same rows |
| Files after load | 102,400 × 1.00 MB (avg 1,046,501 B) | 102,400 × 1.00 MB |
| Compaction | none (`status: disabled` set before data landed) | **ran at 07:38:42 UTC, 3 h 10 min after the load committed** |
| Files at query time | 102,400 × 1.00 MB | **200 × 484.5 MB** |

S3 Tables gives no way to trigger compaction on demand. In this run the first post-load compaction started more than three hours after the write. A pipeline that reads right after writing will hit the small-file layout during that window.

### Athena: 10 concurrent × 4 queries × 5 rounds per table, arms alternated (400 queries, 0 failures)

| Query | Arm | P50 total s | P95 total s | P50 planning s | GB scanned / query | P50 vs A |
|---|---|---:|---:|---:|---:|---:|
| Q1 full scan, all columns | A | 21.76 | 52.42 | 1.55 | 99.44 | |
| | B | **10.21** | **25.07** | 0.24 | 94.55 | **-53%** |
| Q2 aggregate, 3 columns | A | 17.09 | 40.42 | 1.40 | 13.42 | |
| | B | 13.86 | 26.56 | 0.23 | 8.37 | -19% |
| Q3 one-week time filter | A | **3.09** | **4.80** | 0.76 | **0.11** | |
| | B | 6.67 | 15.75 | 0.21 | 3.18 | **+116%** |
| Q4 group-by top-20 | A | 13.53 | 29.43 | 1.52 | 4.57 | |
| | B | 8.39 | 30.45 | 0.19 | 4.49 | -38% |

Pre-compaction A/A baseline (one query each on the two still-identical tables): the same query differed by up to 126% between runs (`results/baseline_precompaction_*.json`). Treat any single-run comparison as noise.

### CloudWatch S3 Tables request metrics, load-test window 07:41–08:08 UTC

| Metric (sum) | A | B | B vs A |
|---|---:|---:|---:|
| GetRequests | 15,468,123 | 10,247,607 | -34% |
| GETs per query (÷ 200) | ~77,300 | ~51,200 | |
| BytesDownloaded | 16.19 TB | 6.46 TB | **-60%** |
| 5xxErrors | 2 | 0 | |
| 4xxErrors | 0 | 0 | |

No query failed and no throttling surfaced in Athena. At 100 GB and 10-way concurrency, the S3 Tables request rate stayed below the level that produces visible 503s: 2 server errors out of 15.5 M requests, all retried transparently.

### DuckDB 2.0.1 on the EC2 host (4 vCPU, 16 GB, `memory_limit=3GB`), 1 run per query

| Query | A s | B s | B vs A |
|---|---:|---:|---:|
| Q1 | 409.2 | 217.1 | -47% |
| Q2 | 814.5 | 92.8 | **-89%** |
| Q3 | **15.6** | 25.1 | +61% |
| Q4 | 367.0 | 120.5 | -67% |

DuckDB was run with `ATTACH '<bucket arn>' (TYPE iceberg, ENDPOINT_TYPE s3_tables)`, the same method as duckdb-scenarios-explorer scenario 09. One process on one host has far less parallelism than Athena, so the small-file penalty shows up much more strongly: Q2 took 13.6 minutes on A against 1.5 minutes on B. The first attempt at 2-way concurrency without a memory limit reached 8.1 GB RSS and was stopped; set `memory_limit` when you run this.

### EMR Serverless Spark: same 4 queries, 5 rounds, one job per table (run 2026-11-29 15:41–16:07 UTC)

`07_run_emr_queries.sh`: emr-7.12.0, 32 executors × 4 vCPU, dynamic allocation off, Iceberg catalog cache off. Each job runs one warm-up `count(*)` and then the 4 queries one after another, so each query gets the whole cluster. Raw data: `results/emr_query_{a,b}_20261129T154102*.json`.

| Query | A P50 s | A P95 s | B P50 s | B P95 s | P50 B vs A |
|---|---:|---:|---:|---:|---:|
| Q1 full scan | 40.06 | 92.86 | **20.33** | 35.36 | **-49%** |
| Q2 aggregate | 84.94 | 108.26 | **12.51** | 28.08 | **-85%** |
| Q3 time filter | 2.60 | 3.41 | 2.72 | 4.33 | +4% |
| Q4 top-20 | 36.23 | 62.05 | **7.89** | 9.45 | **-78%** |

| | A: 102,400 files | B: 200 files | B vs A |
|---|---:|---:|---:|
| Job wall time (21 queries) | 997 s | 330 s | -67% |
| Billed vCPU-hours | 35.18 | 10.84 | -69% |
| Billed memory GB-hours | 140.72 | 43.34 | -69% |
| **EMR cost** ($0.052624/vCPU-h, $0.0057785/GB-h) | **$2.66** | **$0.82** | **-69%** |
| Cost per query | $0.133 | $0.041 | |
| S3 Tables GetRequests (CloudWatch, job window) | 3,317,835 | 299,016 | **-91%** |
| GETs per query (÷ 21 incl. warm-up) | ~158,000 | ~14,200 | |
| BytesDownloaded | 1.93 TB | 2.16 TB | +12% |
| 5xxErrors | 1 | 0 | |

- **On a time-billed engine, compaction cuts query cost as well as latency.** EMR billed 69% less compute for the same 21 queries. On Athena the per-TB bill stayed flat (5.74 vs 5.40 TB). This is the case predicted in point 4 of the cost model.
- **GETs fell 91% on Spark, against 34% on Athena.** Spark reads the footer and the column chunks of each 1 MB file in separate requests: about 1.5 GETs per small file per query (3.32 M GETs ÷ 21 queries ÷ 102,400 files). On a 485 MB file it made about 71 GETs per query, about 7 MB per request. (An earlier version of this page said "32 GETs per small file per scan"; 32 is the total per file across all 21 queries, not per query.)
- **Spark did not lose on the selective query** (+4%, within noise), while Athena (+116%) and DuckDB (+61%) did. Spark splits the 485 MB files into 128 MB splits and still skips row groups by Parquet statistics. Bytes downloaded were 12% higher on B, which fits that less effective pruning.
- No query failed. A had 1 server error out of 3.3 M requests, which was retried.

### Cross-engine comparison: Q1–Q4 on Athena, DuckDB and EMR Serverless

The three engines ran the same `queries.sql` against the same two tables, but under different conditions. Compare them on the **direction and size of the compaction effect** within each engine, and on rough engine ranking. Small differences in absolute seconds are not meaningful.

| | Athena | EMR Serverless Spark | DuckDB on EC2 |
|---|---|---|---|
| Compute | Managed, serverless (capacity not visible) | 32 executors × 4 vCPU = 128 vCPU | 1 process, 4 vCPU, 16 GB, `memory_limit=3GB` |
| Concurrency | 10 queries at a time | 1 query at a time | 1 query at a time |
| Samples per query and table | 50 | 5 | 1 |
| Billing | $5 per TB scanned | vCPU-hours + GB-hours | EC2 instance time |

**P50 latency in seconds, A (102,400 × 1 MB) → B (200 × 485 MB), and change**

| Query | Athena | EMR Serverless Spark | DuckDB |
|---|---|---|---|
| Q1 full scan, all columns | 21.76 → **10.21** (-53%) | 40.06 → 20.33 (-49%) | 409.2 → 217.1 (-47%) |
| Q2 aggregate, 3 columns | 17.09 → 13.86 (-19%) | 84.94 → **12.51** (-85%) | 814.5 → 92.8 (-89%) |
| Q3 one-week time filter | 3.09 → 6.67 (**+116%**) | 2.60 → **2.72** (+4%) | 15.6 → 25.1 (**+61%**) |
| Q4 group-by top-20 | 13.53 → 8.39 (-38%) | 36.23 → **7.89** (-78%) | 367.0 → 120.5 (-67%) |

Bold marks the fastest engine on the compacted table B.

**How much faster the fastest engine was on each table**

| Query | Fastest on A (small files) | Fastest on B (compacted) |
|---|---|---|
| Q1 | Athena 21.8 s (EMR 1.8× slower, DuckDB 19× slower) | Athena 10.2 s (EMR 2.0×, DuckDB 21×) |
| Q2 | Athena 17.1 s (EMR 5.0×, DuckDB 48×) | EMR 12.5 s (Athena 1.1×, DuckDB 7.4×) |
| Q3 | EMR 2.6 s (Athena 1.2×, DuckDB 6.0×) | EMR 2.7 s (Athena 2.5×, DuckDB 9.2×) |
| Q4 | Athena 13.5 s (EMR 2.7×, DuckDB 27×) | EMR 7.9 s (Athena 1.1×, DuckDB 15×) |

**Cost per query**

| Query | Athena A → B (bytes scanned × $5/TB, 10 MB minimum) | EMR Serverless A → B | DuckDB |
|---|---|---|---|
| Q1 | $0.486 → $0.462 | per-query split not measured: job average $0.133 → $0.041 (21 queries incl. warm-up) | EC2 instance time only |
| Q2 | $0.066 → $0.041 | (same job average) | |
| Q3 | **$0.0006 → $0.016** (29× more) | (same job average) | |
| Q4 | $0.022 → $0.022 | (same job average) | |
| Q1–Q4 total | $0.574 → $0.540 (-6%) | ≈ $0.53 → $0.16 (-69%, from the job average × 4) | |

**What the comparison shows**
- **Compaction helps every engine on scans and aggregates (Q1, Q2, Q4).** The gain grows as the engine has less parallelism to absorb per-file overhead. Athena gained 19–53%, EMR 49–85%, and DuckDB 47–89%.
- **Athena is the least sensitive to small files.** It was the fastest engine on every scan query against table A, and its Q2 gain was only 19%. Its per-file overhead is spread across a large managed fleet and 10-way concurrency.
- **EMR Spark benefits most from compaction among the parallel engines**, and became the fastest engine on Q2, Q3 and Q4 against table B. It is also the only engine whose query cost fell sharply (-69%), because it bills by time.
- **The time-filter query (Q3) is where engines differ in kind.** Athena and DuckDB lost min/max file pruning after binpack and got slower: Athena by 116%, at 29× the scan cost. Spark kept its speed because it still skips row groups inside the large files.
- **DuckDB on a 4 vCPU host is 6–48× slower than the fastest engine** at 100 GB. It is not the engine for full scans at this size. It costs only instance time, and compaction reduces its query time the most.

### Why Athena is the least sensitive to small files, and why it also wins Q1 on table B

**1. Athena does the least work per small file (measured).** GETs per data file per query, from the CloudWatch totals:

| Engine | Per 1 MB small file (A) | Per 485 MB file (B) |
|---|---:|---:|
| Athena (15.47 M ÷ 200 queries, 10.25 M ÷ 200) | **0.76** | 256 (~2 MB per request) |
| EMR Spark (3.32 M ÷ 21, 0.30 M ÷ 21) | 1.54 | 71 (~7 MB per request) |

Athena reads a whole small file in one request: Trino reads Parquet files under `parquet.small-file-threshold` (3 MB) in one go, and Q3 prunes most files, so the average is below 1. Spark requests the footer and the column chunks separately.

**2. Athena's fixed per-query overhead is small (measured).** Median queue time was 0.10 s for every query. Planning 102,400 files took 1.40–1.55 s, and 0.19–0.24 s on 200 files. Almost all of the total is engine execution time.

**3. Athena spreads file opens over far more workers (inferred from throughput).** Engine throughput per query, measured while 10 queries ran at once:

| Query | A, GB/s per query | B, GB/s per query | B, 10 concurrent combined |
|---|---:|---:|---:|
| Q1 full scan (99.4 / 94.6 GB) | 4.6 | 9.5 | ~95 GB/s |
| Q2 aggregate (13.4 / 8.4 GB) | 0.8 | 0.6 | ~6 GB/s |

Even with 10 full scans sharing the service, each scan of 102,400 small files ran at 4.6 GB/s. The per-file round trips are hidden behind a large fleet. EMR has 128 vCPU and DuckDB 4 vCPU, so each core opens many files one after another and pays the latency in sequence. Athena does not publish its capacity, so this point is an inference from throughput, not a measurement of fleet size.

**Why Athena wins Q1 on B.** Q1 reads all 11 columns of ~95 GB, so it is bound by read and decode throughput. On table B each Athena Q1 ran at ~9.5 GB/s while sharing the service with 9 others; EMR ran it alone on 128 vCPU at ~4.7 GB/s (94.5 GB in 20.3 s). Athena also splits each 485 MB file into many ~2 MB ranged reads, so one file is read by many workers in parallel.

**Why EMR wins Q2–Q4 on B.** These queries read few columns and are not I/O-bound: Athena's Q2 on B processed only 0.6 GB/s and still took 13.7 s. The bottleneck is elsewhere in Athena's query stages. Our data does not show where (no per-stage statistics were collected), so that part is **not verified**. The margins are small: EMR 12.5 s vs Athena 13.9 s on Q2, and 7.9 s vs 8.4 s on Q4.

### Is the cross-engine comparison fair?

**Why the setups differ.**

| Setting | Athena | EMR Serverless | DuckDB | Reason |
|---|---|---|---|---|
| Concurrency | 10 | 1 | 1 | The original test plan asked for a concurrent load test on Athena, to look for throttling and 503s. EMR was added later to measure cost on a time-billed engine; on a fixed 128-vCPU cluster, running queries one at a time gives each query the whole cluster and a clean billed-time number. DuckDB at concurrency 2 reached 8.1 GB RSS on the 16 GB host and threatened other workloads, so it was rerun at 1 with `memory_limit=3GB` |
| Samples per query and table | 50 (10 concurrent × 5 rounds) | 5 (rounds), being rerun at 20 | 1 | Athena is fast and billed per query, so 50 samples were cheap. EMR was first run at 5 rounds to keep it short. One DuckDB round took about 45 minutes (Q2 on A alone took 13.6 min), so more rounds were not practical on this host |

**What is unfair.**
- **Compute is not matched.** Athena's capacity is not visible and is clearly much larger; EMR had 128 vCPU; DuckDB had 4 vCPU. Absolute latencies say as much about the compute given to each engine as about the engine.
- **Concurrency works against Athena.** Its P50 and P95 were measured with 10 queries sharing the service, while EMR and DuckDB ran one query at a time. Athena's single-query latency is probably lower than shown, so its numbers are conservative.
- **Samples are not matched.** With 1 DuckDB sample and 5 EMR samples, P95 is not comparable across engines (see the 20-round EMR rerun). One pre-compaction baseline showed single Athena runs differing by up to 126%.
- **Cost is not on the same basis.** Athena bills per TB, EMR per vCPU-hour and GB-hour, DuckDB per instance hour; DuckDB's instance cost was not measured per query.

**What still holds.**
- **The A-vs-B comparison within each engine is fair.** Both tables ran under the same engine, settings and time window, with arms alternated on Athena. The direction and size of the compaction effect per engine are the main result.
- **Large gaps between engines hold up**: DuckDB on 4 vCPU being 6–48× slower, and Q3 getting slower on Athena and DuckDB but not on Spark.
- **Small gaps do not**: EMR vs Athena on Q2 and Q4 on table B (about 10%) is within the noise of this setup.

**What a fair engine comparison would need:** the same concurrency (for example 1 and 10 on every engine), the same number of samples (20 or more), and either equal compute or an equal-cost budget per engine. For example, run Athena at concurrency 1 for 20 rounds (about 4.5 TB scanned, about $23), and run DuckDB on an instance sized to a comparable cost.

### EMR Serverless Spark at 128 vCPU, 20 rounds (run 2026-11-30 03:10–04:30 UTC)

The 5-round EMR run above gave too few samples for P95. This rerun used the same setup (32 executors × 4 vCPU, concurrency 1) for 20 rounds. Round 0 is excluded as warm-up, leaving 19 samples per query and table. Raw data: `results/emr_query_{a,b}_20261130T031053*.json`.

| Query | A P50 s | A P95 s | B P50 s | B P95 s | P50 B vs A | P95 B vs A |
|---|---:|---:|---:|---:|---:|---:|
| Q1 full scan | 37.60 | 50.24 | 19.46 | 22.46 | -48% | -55% |
| Q2 aggregate | 69.11 | 86.87 | 11.33 | 35.74 | -84% | -59% |
| Q3 time filter | 2.29 | 2.70 | 2.52 | 5.74 | +10% | +113% |
| Q4 top-20 | 33.14 | 58.72 | 7.25 | 32.91 | -78% | -44% |

EMR cost: A $9.10 (3,321 s), B $3.09 (1,154 s), 80 queries each. With 19 samples, P95 tells a different story from P50 on Q3: the median barely moves, but the slowest runs on B are twice as slow as on A.

### Fair engine comparison (run 2026-11-30 04:31–09:25 UTC)

This run closes the gaps listed in "Is the cross-engine comparison fair?" above. Script: `run_fair.sh`; summary: `09_fair_summary.py`; output: `results/fair_summary.md` and `results/fair_*`.

| | Athena | EMR Serverless Spark | DuckDB |
|---|---|---|---|
| Compute | Managed, capacity not visible | 16 executors × 4 vCPU = **64 vCPU** (x86) | EC2 c7gn.16xlarge, **64 vCPU** (Graviton3E), 128 GiB, 200 Gbps, `memory_limit=100GB` |
| Concurrency levels | 1 and 10 | 1 and 10 (threads in the driver, FAIR scheduler) | 1 and 10 (one cursor per thread) |
| Samples per query, table and level | 20 at concurrency 1 (21 rounds, round 0 dropped); 10 at concurrency 10 (1 round) | same | same |
| Order | first | third | second (the first attempt failed and was rerun after EMR) |

Engines ran one after another, so no two engines shared the table buckets' request rate. 5xx errors over the whole window: 2 on A out of 35.1 M GETs, 1 on B out of 10.8 M.

**Concurrency 1: P50 / P95 seconds (20 samples)**

| Query | Table | Athena | EMR (64 vCPU) | DuckDB (64 vCPU) |
|---|---|---|---|---|
| Q1 full scan | A | **20.46** / 44.79 | 73.59 / 78.82 | 21.88 / **35.25** |
| | B | **9.54** / 30.70 | 35.58 / 37.58 | 14.59 / **16.45** |
| Q2 aggregate | A | **15.31** / **30.92** | 116.20 / 136.86 | 33.05 / 57.32 |
| | B | 12.45 / 26.44 | 21.75 / 44.61 | **4.06** / **5.53** |
| Q3 time filter | A | 3.07 / 4.51 | 2.99 / 28.43 | **0.85** / **1.92** |
| | B | 9.49 / 15.93 | 3.81 / 5.76 | **1.29** / **1.62** |
| Q4 top-20 | A | **14.24** / 39.99 | 62.59 / 64.72 | 18.83 / **22.26** |
| | B | 14.43 / 30.63 | 12.76 / 14.65 | **3.36** / **3.53** |

**Concurrency 10: P50 / P95 seconds (10 samples)**

| Query | Table | Athena | EMR (64 vCPU) | DuckDB (64 vCPU) |
|---|---|---|---|---|
| Q1 full scan | A | **23.91** / **46.77** | 785.85 / 789.18 | 79.88 / 113.44 |
| | B | **10.39** / **29.44** | 368.33 / 371.74 | 66.96 / 104.76 |
| Q2 aggregate | A | **18.87** / **28.47** | 1130.41 / 1138.22 | 107.87 / 176.04 |
| | B | 14.52 / 33.71 | 203.83 / 204.06 | **12.48** / **13.29** |
| Q3 time filter | A | 3.19 / 4.43 | 15.15 / 25.63 | **1.25** / **1.45** |
| | B | 6.35 / 15.16 | 26.42 / 26.68 | **1.87** / **2.28** |
| Q4 top-20 | A | **14.33** / **23.52** | 662.27 / 696.01 | 62.96 / 82.75 |
| | B | **10.91** / **23.95** | 105.03 / 108.44 | 19.00 / 28.15 |

Bold marks the lowest P50 and the lowest P95 in each row.

**Compaction effect per engine, concurrency 1, P50 change from A to B**

| Query | Athena | EMR (64 vCPU) | DuckDB (64 vCPU) |
|---|---:|---:|---:|
| Q1 | -53% | -52% | -33% |
| Q2 | -19% | -81% | **-88%** |
| Q3 | **+209%** | +27% | +52% |
| Q4 | +1% | -80% | -82% |

**Cost per query**

| Engine | Concurrency 1 | Concurrency 10 | How it is counted |
|---|---:|---:|---|
| Athena | $0.139 | $0.139 | Bytes scanned × $5/TB, 10 MB minimum |
| EMR Serverless (64 vCPU) | $0.063 | $0.062 | Billed vCPU-hours and GB-hours of the job ÷ queries, including job start-up |
| DuckDB (64 vCPU) | $0.014 | $0.005 | Query time × $3.9936/h. The instance ran 46 min in total (with ~5 min of setup) for $3.06, against $2.69 counted per query |

**What the fair run shows**
1. **At concurrency 1 with equal compute, DuckDB beat EMR on every query, by 2.4–5.4×** (for example Q1 on A: 21.9 s vs 73.6 s). It and Athena were each the fastest engine on 4 of the 8 query-table pairs: DuckDB on Q2–Q4 of table B and Q3 of table A, Athena on Q1 of both tables and on Q2 and Q4 of table A. On the 4 vCPU host earlier, DuckDB was the slowest; the difference was mostly compute.
2. **Athena is the only engine whose latency barely changes from concurrency 1 to 10** (Q1 on A: 20.5 s → 23.9 s). Its capacity grows with the load. EMR and DuckDB have fixed capacity: EMR's Q1 on A got 10.7× slower (73.6 s → 786 s) as 10 copies shared 64 vCPU, and DuckDB's 3.7× slower (21.9 s → 79.9 s). Under concurrency, Athena was fastest on 5 of the 8 pairs; DuckDB still won Q2 on B and Q3 on both tables.
3. **Athena's P95 is often 2–3× its P50, even at concurrency 1** (Q4 on A: 14.2 s P50, 40.0 s P95). DuckDB and EMR have tight P95 on a dedicated machine. Athena is a shared service, and its tail is wider.
4. **The compaction findings hold under fair conditions.** Q2 and Q4 gain 80–88% on EMR and DuckDB. Q3 gets slower on every engine, including Spark this time (+27%). The earlier 128 vCPU runs showed +4% and +10%.
5. **On cost per query, DuckDB is the cheapest**, about 10× cheaper than Athena at concurrency 1, but only while the instance is kept busy. Athena costs the same per query at any concurrency and has no idle cost. EMR costs about half of Athena here.

**Still not perfectly fair**
- **CPU and network differ** between EMR (x86 executors, network bandwidth not published) and DuckDB (Graviton3E, 200 Gbps). Matching vCPU count does not match everything. The 2.4–5.4× DuckDB advantage mixes engine design (one vectorized process, no task scheduling or shuffle between nodes) with hardware, and this run cannot separate the two.
- **Athena's capacity is still not visible**, so it is compared on cost and concurrency behaviour, not on equal compute.
- **Engines ran at different times** (about 5 hours in total), so service-side load may differ between them.
- **10 samples at concurrency 10** give a weaker P95 than the 20 samples at concurrency 1.

**Why EMR has 128 vCPU in one run and 64 vCPU in the other**

| Run | EMR setup | Purpose |
|---|---|---|
| 20 rounds at 128 vCPU | 32 executors × 4 vCPU, concurrency 1 | Add P95 to the earlier 5-round EMR run. The setup was kept identical to that run, and only the number of rounds changed, so the new P95 lines up with the earlier P50 |
| Fair comparison at 64 vCPU | 16 executors × 4 vCPU, concurrency 1 and 10 | Give EMR and DuckDB equal compute. DuckDB runs on one machine; c7gn.16xlarge (64 vCPU, 200 Gbps) was chosen, and EMR was reduced to 64 vCPU to match |

64 vCPU was a choice, not a limit. Single instances with 128 vCPU exist, for example c6in.32xlarge (128 vCPU, 256 GiB, 200 Gbps, Intel Ice Lake, $7.2576/h in us-east-1 from the Price List API). 64 vCPU was used to keep the run inside the benchmark budget, since it halves both the EMR and the DuckDB cost, and to keep 200 Gbps networking for DuckDB's S3 reads.

**DuckDB at 64 vCPU vs EMR at 128 vCPU (concurrency 1, P50 seconds, A / B).** The two runs together show how far DuckDB's lead goes:

| Query | EMR 128 vCPU (20 rounds) | DuckDB 64 vCPU (fair run) |
|---|---|---|
| Q1 | 37.6 / 19.5 | **21.9** / **14.6** |
| Q2 | 69.1 / 11.3 | **33.1** / **4.1** |
| Q3 | 2.29 / 2.52 | **0.85** / **1.29** |
| Q4 | 33.1 / 7.3 | **18.8** / **3.4** |

DuckDB with half the vCPU was faster on all 8 query-table pairs. The two runs were about an hour apart, so treat this as an indication rather than a controlled result. EMR scales close to linearly between the two sizes: Q1 on A took 73.6 s at 64 vCPU and 37.6 s at 128 vCPU. EMR at 128 vCPU was not run at concurrency 10.

A comparison with both engines at 128 vCPU (DuckDB on c6in.32xlarge, EMR at concurrency 1 and 10) would cost about $20. The tables were deleted after this run, so it would also mean rewriting both tables and waiting about 3 hours for compaction on B.

### Findings

1. **Compaction helps scans, as expected.** Athena P50 fell 53% on the full scan, and P95 fell by about half. Planning time fell from about 1.5 s to 0.2 s, because the planner handles 200 files instead of 102,400.
2. **Compaction made the selective query slower on Athena (+116%) and DuckDB (+61%)**. Spark was unaffected (+4%). The data was written in `pickup_ts` order, so each 1 MB file covered a narrow time range and Iceberg min/max pruning skipped almost everything: 0.11 GB scanned. Binpack merged those files into 485 MB files that each span a wide time range, and pruning had little left to skip: 3.18 GB scanned. **If you filter on a column, define a sort order so `auto` compaction uses `sort`**, which costs $0.01/GB instead of $0.005, or partition on that column.
3. **The request saving is smaller than the price model assumed.** Athena used about 250 ranged GETs per 485 MB file (~2 MB per GET), not the 65 the model assumed with ~8 MB ranges. GETs fell 34%, not the 87% the first model predicted. The model has since been corrected to the measured read size ([docs/02](../../docs/02-compaction-cost-model.md)): it now predicts -50% for GETs and -50% for the S3 Tables side (was -83%). Bytes downloaded fell 60%, because Athena reads a whole small file in one request even when only 3 columns are needed.
4. **Bytes billed by Athena barely moved**: 5.74 TB on A vs 5.40 TB on B across 200 queries each. The model's point stands: on Athena, compaction pays off in time, not in scan dollars.
5. **On EMR Serverless, which bills by time, compaction cut query cost by 69%** ($2.66 to $0.82 for 21 queries) and GETs by 91%. Whether compaction saves money depends on how the engine bills: time-billed engines save, per-TB engines mostly do not.

### What this run cost

| Item | Amount | Source |
|---|---:|---|
| Athena, all runs incl. baseline (11.37 TB scanned) | $56.85 | sum of `DataScannedInBytes` × $5/TB |
| EMR Serverless query benchmark (A $2.66 + B $0.82) | $3.48 | `billedResourceUtilization` |
| S3 Tables GETs during the EMR query run (3.62 M) | ~$1.45 | CloudWatch × $0.0004/1k |
| S3 Tables GETs during the load test (25.7 M) | ~$10.29 | CloudWatch × $0.0004/1k |
| Compaction of B (102,400 objects, 100 GB) | ~$0.70 | price list (estimate) |
| EMR Serverless writer (9 job runs, 22.68 vCPU-h, 90.72 GB-h) | ~$1.72 | `billedResourceUtilization`, see below |
| Storage + monitoring (200 GB, ~205 k objects), per month | ~$5.30 + $5.12 (A's 102,400 objects plus B's pre-compaction files until they are deleted) | price list (estimate) |

#### EMR Serverless was used only to write the data

Application `iceberg-bench-writer`, emr-7.12.0, x86. It auto-stops after 5 min idle, so a stopped application costs nothing. Usage is each job's `billedResourceUtilization`. Prices for us-east-1: $0.052624 per vCPU-hour from the Price List API (`USE1-EMR-SERVERLESS-vCPUHours`), and $0.0057785 per GB-hour from the public list price.

| Job | Duration | vCPU-hours | Memory GB-hours | Cost |
|---|---:|---:|---:|---:|
| load (2 × 102,400 files, 32 executors) | 475 s | 16.01 | 64.06 | $1.21 |
| create (empty tables) | 69 s | 2.21 | 8.84 | $0.17 |
| calibrate × 2 (successful) | 70 s each | 0.42 | 1.70 | $0.03 |
| 5 failed debugging runs (catalog setup) | 55–984 s | 4.03 | 16.12 | $0.31 |
| **Total** | | **22.68** | **90.72** | **≈ $1.72** |

Writing 200 GB as 204,800 small files took 8 minutes and cost about $1.21. The writer is a negligible part of the bill compared with the queries.

Cost Explorer splits by usage type (`Tables-MonitoredObjects`, `Tables-CompactedObjects`, `Tables-ProcessedBytes`, `Tables-Requests-Tier1/2`) arrive about 24 h after usage; run `python3 06_collect_metrics.py --cost 2026-11-29 2026-11-30` and add the table here. Activate the `bench` / `arm` cost allocation tags first if you want per-arm cost.

## 中文

### 实测条件

| | A：关闭 compaction | B：默认 compaction（auto / binpack，目标 512 MB） |
|---|---|---|
| 写入 | 04:20–04:29 UTC，由一个 EMR Serverless Spark 作业写入（EMR 7.12，32 个 executor），行完全相同 | 同一个作业、相同的行 |
| 写入后的文件 | 102,400 × 1.00 MB（平均 1,046,501 字节） | 102,400 × 1.00 MB |
| Compaction | 无（在数据写入之前设置了 `status: disabled`） | **在 07:38:42 UTC 运行，比写入提交晚 3 小时 10 分钟** |
| 查询时的文件 | 102,400 × 1.00 MB | **200 × 484.5 MB** |

S3 Tables 无法按需触发 compaction。这次运行中，写入后的第一次 compaction 在写入完成三个多小时后才开始。写完马上就读的数据管道，在这段时间里读到的仍是小文件布局。

### Athena：每张表 10 并发 × 4 个查询 × 5 轮，两边交替运行（共 400 个查询，0 失败）

| 查询 | 表 | P50 总耗时 秒 | P95 总耗时 秒 | P50 规划耗时 秒 | 每次扫描 GB | P50 相比 A |
|---|---|---:|---:|---:|---:|---:|
| Q1 全列全表扫描 | A | 21.76 | 52.42 | 1.55 | 99.44 | |
| | B | **10.21** | **25.07** | 0.24 | 94.55 | **-53%** |
| Q2 聚合，3 列 | A | 17.09 | 40.42 | 1.40 | 13.42 | |
| | B | 13.86 | 26.56 | 0.23 | 8.37 | -19% |
| Q3 一周时间过滤 | A | **3.09** | **4.80** | 0.76 | **0.11** | |
| | B | 6.67 | 15.75 | 0.21 | 3.18 | **+116%** |
| Q4 group-by Top-20 | A | 13.53 | 29.43 | 1.52 | 4.57 | |
| | B | 8.39 | 30.45 | 0.19 | 4.49 | -38% |

compaction 之前的 A/A 基线（在两张仍完全相同的表上各跑一次每个查询）：同一个查询两次运行最多相差 126%（`results/baseline_precompaction_*.json`）。任何只跑一次的对比都应视为噪声。

### CloudWatch S3 Tables 请求指标，压测时间窗 07:41–08:08 UTC

| 指标（合计） | A | B | B 相比 A |
|---|---:|---:|---:|
| GetRequests | 15,468,123 | 10,247,607 | -34% |
| 每个查询的 GET 数（÷ 200） | ~77,300 | ~51,200 | |
| BytesDownloaded | 16.19 TB | 6.46 TB | **-60%** |
| 5xxErrors | 2 | 0 | |
| 4xxErrors | 0 | 0 | |

没有查询失败，Athena 也没有表现出限流。在 100 GB、10 并发的规模下，S3 Tables 的请求速率没有达到会出现可见 503 的程度：1,550 万次请求中只有 2 个服务端错误，都已被透明重试。

### DuckDB 2.0.1，在 EC2 主机上运行（4 vCPU、16 GB、`memory_limit=3GB`），每个查询跑 1 次

| 查询 | A 秒 | B 秒 | B 相比 A |
|---|---:|---:|---:|
| Q1 | 409.2 | 217.1 | -47% |
| Q2 | 814.5 | 92.8 | **-89%** |
| Q3 | **15.6** | 25.1 | +61% |
| Q4 | 367.0 | 120.5 | -67% |

DuckDB 通过 `ATTACH '<bucket arn>' (TYPE iceberg, ENDPOINT_TYPE s3_tables)` 读表，与 duckdb-scenarios-explorer 场景 09 的写法相同。单机单进程的并行度远低于 Athena，所以小文件的影响明显得多：Q2 在 A 上用了 13.6 分钟，在 B 上只要 1.5 分钟。第一次用 2 并发、不设内存上限运行时，进程内存（RSS）达到 8.1 GB，被我停掉了。运行这套脚本时请设置 `memory_limit`。

### EMR Serverless Spark：同样 4 个查询、5 轮，每张表一个作业（运行于 2026-11-29 15:41–16:07 UTC）

`07_run_emr_queries.sh`：emr-7.12.0，32 个 executor × 4 vCPU，关闭动态分配，关闭 Iceberg catalog 缓存。每个作业先跑一次预热的 `count(*)`，再依次跑 4 个查询，这样每个查询都能用上整个集群。原始数据：`results/emr_query_{a,b}_20261129T154102*.json`。

| 查询 | A P50 秒 | A P95 秒 | B P50 秒 | B P95 秒 | P50 B 相比 A |
|---|---:|---:|---:|---:|---:|
| Q1 全表扫描 | 40.06 | 92.86 | **20.33** | 35.36 | **-49%** |
| Q2 聚合 | 84.94 | 108.26 | **12.51** | 28.08 | **-85%** |
| Q3 时间过滤 | 2.60 | 3.41 | 2.72 | 4.33 | +4% |
| Q4 Top-20 | 36.23 | 62.05 | **7.89** | 9.45 | **-78%** |

| | A：102,400 个文件 | B：200 个文件 | B 相比 A |
|---|---:|---:|---:|
| 作业总耗时（21 个查询） | 997 秒 | 330 秒 | -67% |
| 计费 vCPU-小时 | 35.18 | 10.84 | -69% |
| 计费内存 GB-小时 | 140.72 | 43.34 | -69% |
| **EMR 费用**（$0.052624/vCPU-小时，$0.0057785/GB-小时） | **$2.66** | **$0.82** | **-69%** |
| 每个查询的费用 | $0.133 | $0.041 | |
| S3 Tables GetRequests（CloudWatch，作业时间窗） | 3,317,835 | 299,016 | **-91%** |
| 每个查询的 GET 数（÷ 21，含预热） | ~158,000 | ~14,200 | |
| BytesDownloaded | 1.93 TB | 2.16 TB | +12% |
| 5xxErrors | 1 | 0 | |

- **在按时间计费的引擎上，compaction 同时降低查询费用和延迟。** 同样 21 个查询，EMR 计费的计算量少了 69%。Athena 按 TB 计费，扫描量基本不变（5.74 TB 对 5.40 TB）。这正是成本模型第 4 点预测的情况。
- **Spark 上 GET 请求少了 91%，Athena 上只少了 34%。** Spark 对每个 1 MB 文件分别请求 footer 和各列数据块：每个查询每个小文件约 1.5 次 GET（332 万次 GET ÷ 21 个查询 ÷ 102,400 个文件）。对 485 MB 的文件，每个查询约 71 次 GET，每次约 7 MB。（本页早先的版本写的是“每次扫描每个小文件约 32 次 GET”，32 其实是 21 个查询合计对每个文件的 GET 数，不是每个查询的。）
- **Spark 在选择性查询上没有变慢**（+4%，在噪声范围内），而 Athena（+116%）和 DuckDB（+61%）都变慢了。Spark 把 485 MB 的文件切成 128 MB 的 split，仍能按 Parquet 统计信息跳过 row group。B 的下载字节数多了 12%，与剪枝效果变弱相符。
- 没有查询失败。A 在 330 万次请求中有 1 个服务端错误，已重试。

### 引擎横向对比：Q1–Q4 在 Athena、DuckDB 和 EMR Serverless 上的表现

三个引擎对同样两张表跑的是同一个 `queries.sql`，但运行条件不同。应比较的是**每个引擎内部 compaction 带来的变化方向和幅度**，以及引擎之间的大致排序；绝对秒数上的小差别没有意义。

| | Athena | EMR Serverless Spark | EC2 上的 DuckDB |
|---|---|---|---|
| 计算资源 | 托管、无服务器（看不到具体容量） | 32 个 executor × 4 vCPU = 128 vCPU | 1 个进程，4 vCPU，16 GB，`memory_limit=3GB` |
| 并发 | 同时 10 个查询 | 一次 1 个查询 | 一次 1 个查询 |
| 每个查询每张表的样本数 | 50 | 5 | 1 |
| 计费方式 | 每 TB 扫描量 $5 | vCPU-小时 + GB-小时 | EC2 实例时长 |

**P50 延迟（秒），A（102,400 × 1 MB）→ B（200 × 485 MB），及变化幅度**

| 查询 | Athena | EMR Serverless Spark | DuckDB |
|---|---|---|---|
| Q1 全列全表扫描 | 21.76 → **10.21**（-53%） | 40.06 → 20.33（-49%） | 409.2 → 217.1（-47%） |
| Q2 聚合，3 列 | 17.09 → 13.86（-19%） | 84.94 → **12.51**（-85%） | 814.5 → 92.8（-89%） |
| Q3 一周时间过滤 | 3.09 → 6.67（**+116%**） | 2.60 → **2.72**（+4%） | 15.6 → 25.1（**+61%**） |
| Q4 group-by Top-20 | 13.53 → 8.39（-38%） | 36.23 → **7.89**（-78%） | 367.0 → 120.5（-67%） |

加粗的是在 compaction 后的表 B 上最快的引擎。

**每张表上最快的引擎，以及其他引擎慢多少**

| 查询 | 表 A（小文件）上最快 | 表 B（已 compaction）上最快 |
|---|---|---|
| Q1 | Athena 21.8 秒（EMR 慢 1.8 倍，DuckDB 慢 19 倍） | Athena 10.2 秒（EMR 2.0 倍，DuckDB 21 倍） |
| Q2 | Athena 17.1 秒（EMR 5.0 倍，DuckDB 48 倍） | EMR 12.5 秒（Athena 1.1 倍，DuckDB 7.4 倍） |
| Q3 | EMR 2.6 秒（Athena 1.2 倍，DuckDB 6.0 倍） | EMR 2.7 秒（Athena 2.5 倍，DuckDB 9.2 倍） |
| Q4 | Athena 13.5 秒（EMR 2.7 倍，DuckDB 27 倍） | EMR 7.9 秒（Athena 1.1 倍，DuckDB 15 倍） |

**每个查询的费用**

| 查询 | Athena A → B（扫描量 × $5/TB，最少按 10 MB 计） | EMR Serverless A → B | DuckDB |
|---|---|---|---|
| Q1 | $0.486 → $0.462 | 没有按单个查询拆分：作业平均 $0.133 → $0.041（21 个查询，含预热） | 只有 EC2 实例时长 |
| Q2 | $0.066 → $0.041 | （同上，作业平均） | |
| Q3 | **$0.0006 → $0.016**（贵了 29 倍） | （同上，作业平均） | |
| Q4 | $0.022 → $0.022 | （同上，作业平均） | |
| Q1–Q4 合计 | $0.574 → $0.540（-6%） | ≈ $0.53 → $0.16（-69%，按作业平均 × 4 计算） | |

**对比结论**
- **compaction 对所有引擎的扫描和聚合（Q1、Q2、Q4）都有帮助。** 引擎的并行度越低、越难摊薄每个文件的开销，收益越大：Athena 提升 19–53%，EMR 49–85%，DuckDB 47–89%。
- **Athena 对小文件最不敏感。** 在表 A 上，它是所有扫描类查询中最快的引擎，Q2 也只提升了 19%。它的单文件开销被大规模托管集群和 10 并发分摊掉了。
- **在两个并行引擎里，EMR Spark 从 compaction 中获益最多**，在表 B 上成为 Q2、Q3、Q4 最快的引擎。它也是唯一一个查询费用大幅下降（-69%）的引擎，因为它按时间计费。
- **时间过滤查询（Q3）上，各引擎的表现有本质差别。** binpack 之后，Athena 和 DuckDB 失去了文件级 min/max 剪枝，变慢了：Athena 慢 116%，扫描费用变成 29 倍。Spark 速度不变，因为它仍能跳过大文件内部的 row group。
- **4 vCPU 主机上的 DuckDB 在 100 GB 规模下比最快的引擎慢 6–48 倍**，不适合这个规模的全表扫描。它只花实例时长，而 compaction 对它查询时间的改善也最大。

### 为什么 Athena 对小文件最不敏感，以及为什么它在表 B 的 Q1 上也最快

**1. Athena 对每个小文件做的工作最少（实测）。** 根据 CloudWatch 合计数，每个查询对每个数据文件的 GET 次数：

| 引擎 | 每个 1 MB 小文件（A） | 每个 485 MB 文件（B） |
|---|---:|---:|
| Athena（1,547 万 ÷ 200 个查询，1,025 万 ÷ 200） | **0.76** | 256（每次约 2 MB） |
| EMR Spark（332 万 ÷ 21，30 万 ÷ 21） | 1.54 | 71（每次约 7 MB） |

Athena 一次请求就读完整个小文件：Trino 对小于 `parquet.small-file-threshold`（3 MB）的 Parquet 文件一次读完，而 Q3 又剪枝掉了大部分文件，所以平均值低于 1。Spark 则分别请求 footer 和各列数据块。

**2. Athena 每个查询的固定开销很小（实测）。** 所有查询的排队时间中位数都是 0.10 秒。规划 102,400 个文件用 1.40–1.55 秒，规划 200 个文件用 0.19–0.24 秒。总耗时几乎全部是引擎执行时间。

**3. Athena 把打开文件的工作分摊给多得多的 worker（根据吞吐推断）。** 10 个查询同时运行时，每个查询的引擎吞吐：

| 查询 | A，每个查询 GB/秒 | B，每个查询 GB/秒 | B，10 个并发合计 |
|---|---:|---:|---:|
| Q1 全表扫描（99.4 / 94.6 GB） | 4.6 | 9.5 | 约 95 GB/秒 |
| Q2 聚合（13.4 / 8.4 GB） | 0.8 | 0.6 | 约 6 GB/秒 |

即使 10 个全表扫描同时共享服务，每个扫描 102,400 个小文件的查询仍能达到 4.6 GB/秒。每个文件的往返延迟被大规模集群掩盖了。EMR 只有 128 vCPU，DuckDB 只有 4 vCPU，每个核要依次打开很多文件，延迟是串行累加的。Athena 没有公开它的容量，所以这一点是根据吞吐推断的，不是对集群规模的实测。

**为什么 Athena 在表 B 的 Q1 上最快。** Q1 读取约 95 GB 中全部 11 列，瓶颈是读取和解码的吞吐。在表 B 上，Athena 每个 Q1 在与另外 9 个查询共享服务的情况下仍有约 9.5 GB/秒；EMR 独占 128 vCPU 单独运行，约 4.7 GB/秒（20.3 秒读完 94.5 GB）。Athena 还把每个 485 MB 文件拆成许多约 2 MB 的分段读取，一个文件由很多 worker 并行读。

**为什么在表 B 上 EMR 赢了 Q2–Q4。** 这些查询只读少数几列，不受 I/O 限制：Athena 在 B 上跑 Q2 只处理了 0.6 GB/秒，仍然用了 13.7 秒。瓶颈在 Athena 查询阶段的其他地方，但我们的数据看不出具体在哪里（没有收集分阶段统计），所以这部分**未核实**。差距也很小：Q2 是 EMR 12.5 秒对 Athena 13.9 秒，Q4 是 7.9 秒对 8.4 秒。

### 这个横向对比公平吗？

**为什么三个引擎的设置不同。**

| 设置 | Athena | EMR Serverless | DuckDB | 原因 |
|---|---|---|---|---|
| 并发 | 10 | 1 | 1 | 最初的测试方案要求对 Athena 做并发压测，用来观察限流和 503。EMR 是后来为了测量按时间计费引擎的费用才加的；在固定 128 vCPU 的集群上一次跑一个查询，每个查询能独占整个集群，计费时间也干净。DuckDB 在 2 并发时进程占到 8.1 GB RSS，在 16 GB 的主机上影响到其他负载，所以改为 1 并发并设置 `memory_limit=3GB` 重跑 |
| 每个查询每张表的样本数 | 50（10 并发 × 5 轮） | 5（轮），正在以 20 轮重跑 | 1 | Athena 快，而且按查询计费，跑 50 个样本成本很低。EMR 第一次只跑 5 轮，是为了缩短时间。DuckDB 一轮大约 45 分钟（仅 A 表的 Q2 就用了 13.6 分钟），在这台主机上跑更多轮不现实 |

**不公平的地方。**
- **算力没有对齐。** Athena 的容量不可见，而且显然大得多；EMR 是 128 vCPU；DuckDB 是 4 vCPU。绝对延迟既反映引擎本身，也反映给它的算力。
- **并发设置对 Athena 不利。** Athena 的 P50 和 P95 是在 10 个查询共享服务时测的，EMR 和 DuckDB 一次只跑一个查询。Athena 单查询的延迟很可能比表中更低，所以它的数字是偏保守的。
- **样本数没有对齐。** DuckDB 只有 1 个样本，EMR 只有 5 个，P95 在引擎之间不可比（见 EMR 20 轮重跑）。compaction 之前的基线也显示，Athena 单次运行之间最多相差 126%。
- **费用口径不同。** Athena 按 TB 计费，EMR 按 vCPU-小时和 GB-小时，DuckDB 按实例时长，而 DuckDB 的实例费用没有按查询测量。

**仍然成立的结论。**
- **每个引擎内部 A 与 B 的对比是公平的。** 两张表在同一个引擎、同样设置、同一个时间窗内运行，Athena 上还交替执行。各引擎内 compaction 带来的变化方向和幅度，是这次测试的主要结论。
- **引擎之间的大差距成立**：4 vCPU 上的 DuckDB 慢 6–48 倍；Q3 在 Athena 和 DuckDB 上变慢、在 Spark 上没有。
- **小差距不成立**：表 B 上 Q2 和 Q4 的 EMR 与 Athena 之差（约 10%）在这套设置的噪声范围内。

**要做公平的引擎对比，需要：** 相同的并发（例如每个引擎都跑 1 和 10）、相同的样本数（20 个以上），以及相同的算力或相同的费用预算。例如：Athena 以 1 并发跑 20 轮（约扫描 4.5 TB，约 $23），DuckDB 换到费用相当的实例上跑。

### EMR Serverless Spark，128 vCPU，20 轮（运行于 2026-11-30 03:10–04:30 UTC）

上面 5 轮的 EMR 结果样本太少，算不出可靠的 P95。这次重跑用相同设置（32 个 executor × 4 vCPU，1 并发）跑了 20 轮，第 0 轮作为预热剔除，每个查询每张表剩 19 个样本。原始数据：`results/emr_query_{a,b}_20261130T031053*.json`。

| 查询 | A P50 秒 | A P95 秒 | B P50 秒 | B P95 秒 | P50 B 相比 A | P95 B 相比 A |
|---|---:|---:|---:|---:|---:|---:|
| Q1 全表扫描 | 37.60 | 50.24 | 19.46 | 22.46 | -48% | -55% |
| Q2 聚合 | 69.11 | 86.87 | 11.33 | 35.74 | -84% | -59% |
| Q3 时间过滤 | 2.29 | 2.70 | 2.52 | 5.74 | +10% | +113% |
| Q4 Top-20 | 33.14 | 58.72 | 7.25 | 32.91 | -78% | -44% |

EMR 费用：A $9.10（3,321 秒），B $3.09（1,154 秒），每张表 80 个查询。有了 19 个样本，Q3 的 P95 和 P50 结论不同：中位数几乎不变，但 B 上最慢的那几次是 A 的两倍。

### 公平的引擎对比（运行于 2026-11-30 04:31–09:25 UTC）

这次运行补上了上面“这个横向对比公平吗？”里列出的缺口。脚本：`run_fair.sh`；汇总：`09_fair_summary.py`；输出：`results/fair_summary.md` 和 `results/fair_*`。

| | Athena | EMR Serverless Spark | DuckDB |
|---|---|---|---|
| 算力 | 托管服务，容量不可见 | 16 个 executor × 4 vCPU = **64 vCPU**（x86） | EC2 c7gn.16xlarge，**64 vCPU**（Graviton3E），128 GiB，200 Gbps，`memory_limit=100GB` |
| 并发档位 | 1 和 10 | 1 和 10（driver 内多线程，FAIR 调度） | 1 和 10（每个线程一个 cursor） |
| 每个查询、每张表、每个档位的样本数 | 1 并发 20 个（跑 21 轮，剔除第 0 轮）；10 并发 10 个（1 轮） | 相同 | 相同 |
| 顺序 | 第一 | 第三 | 第二（第一次失败，在 EMR 之后重跑） |

各引擎依次运行，任何两个引擎都没有同时占用表桶的请求速率。整个时间窗内的 5xx 错误：A 在 3,510 万次 GET 中有 2 个，B 在 1,080 万次中有 1 个。

**1 并发：P50 / P95 秒（20 个样本）**

| 查询 | 表 | Athena | EMR（64 vCPU） | DuckDB（64 vCPU） |
|---|---|---|---|---|
| Q1 全表扫描 | A | **20.46** / 44.79 | 73.59 / 78.82 | 21.88 / **35.25** |
| | B | **9.54** / 30.70 | 35.58 / 37.58 | 14.59 / **16.45** |
| Q2 聚合 | A | **15.31** / **30.92** | 116.20 / 136.86 | 33.05 / 57.32 |
| | B | 12.45 / 26.44 | 21.75 / 44.61 | **4.06** / **5.53** |
| Q3 时间过滤 | A | 3.07 / 4.51 | 2.99 / 28.43 | **0.85** / **1.92** |
| | B | 9.49 / 15.93 | 3.81 / 5.76 | **1.29** / **1.62** |
| Q4 Top-20 | A | **14.24** / 39.99 | 62.59 / 64.72 | 18.83 / **22.26** |
| | B | 14.43 / 30.63 | 12.76 / 14.65 | **3.36** / **3.53** |

**10 并发：P50 / P95 秒（10 个样本）**

| 查询 | 表 | Athena | EMR（64 vCPU） | DuckDB（64 vCPU） |
|---|---|---|---|---|
| Q1 全表扫描 | A | **23.91** / **46.77** | 785.85 / 789.18 | 79.88 / 113.44 |
| | B | **10.39** / **29.44** | 368.33 / 371.74 | 66.96 / 104.76 |
| Q2 聚合 | A | **18.87** / **28.47** | 1130.41 / 1138.22 | 107.87 / 176.04 |
| | B | 14.52 / 33.71 | 203.83 / 204.06 | **12.48** / **13.29** |
| Q3 时间过滤 | A | 3.19 / 4.43 | 15.15 / 25.63 | **1.25** / **1.45** |
| | B | 6.35 / 15.16 | 26.42 / 26.68 | **1.87** / **2.28** |
| Q4 Top-20 | A | **14.33** / **23.52** | 662.27 / 696.01 | 62.96 / 82.75 |
| | B | **10.91** / **23.95** | 105.03 / 108.44 | 19.00 / 28.15 |

加粗的是每行中最小的 P50 和最小的 P95。

**1 并发下，各引擎 compaction 前后的 P50 变化（A → B）**

| 查询 | Athena | EMR（64 vCPU） | DuckDB（64 vCPU） |
|---|---:|---:|---:|
| Q1 | -53% | -52% | -33% |
| Q2 | -19% | -81% | **-88%** |
| Q3 | **+209%** | +27% | +52% |
| Q4 | +1% | -80% | -82% |

**每个查询的费用**

| 引擎 | 1 并发 | 10 并发 | 计算方式 |
|---|---:|---:|---|
| Athena | $0.139 | $0.139 | 扫描量 × $5/TB，最少按 10 MB 计 |
| EMR Serverless（64 vCPU） | $0.063 | $0.062 | 作业计费的 vCPU-小时和 GB-小时 ÷ 查询数，含作业启动时间 |
| DuckDB（64 vCPU） | $0.014 | $0.005 | 查询时间 × $3.9936/小时。实例总共运行 46 分钟（含约 5 分钟安装），实际 $3.06，按查询分摊的是 $2.69 |

**公平对比的结论**
1. **算力相同、1 并发时，DuckDB 在每个查询上都比 EMR 快 2.4–5.4 倍**（例如 A 表 Q1：21.9 秒对 73.6 秒）。在 8 个“查询 × 表”组合中，DuckDB 和 Athena 各有 4 个是最快的：DuckDB 是 B 表的 Q2–Q4 和 A 表的 Q3，Athena 是两张表的 Q1，以及 A 表的 Q2 和 Q4。之前在 4 vCPU 主机上 DuckDB 是最慢的，差别主要来自算力。
2. **Athena 是唯一一个从 1 并发到 10 并发延迟几乎不变的引擎**（A 表 Q1：20.5 秒 → 23.9 秒），它的容量会随负载扩展。EMR 和 DuckDB 的容量是固定的：10 个副本共享 64 vCPU 时，EMR 的 A 表 Q1 慢了 10.7 倍（73.6 秒 → 786 秒），DuckDB 慢了 3.7 倍（21.9 秒 → 79.9 秒）。在并发场景下，8 个组合中 Athena 有 5 个最快；DuckDB 仍然赢了 B 表的 Q2 和两张表的 Q3。
3. **即使在 1 并发下，Athena 的 P95 也常常是 P50 的 2–3 倍**（A 表 Q4：P50 14.2 秒，P95 40.0 秒）。DuckDB 和 EMR 运行在独占的机器上，P95 很稳定。Athena 是共享服务，长尾更宽。
4. **在公平条件下，compaction 的结论依然成立。** Q2 和 Q4 在 EMR 和 DuckDB 上提升 80–88%。Q3 在所有引擎上都变慢，这次 Spark 也变慢了（+27%），而之前在 128 vCPU 上是 +4% 和 +10%。
5. **按每个查询的费用，DuckDB 最便宜**，1 并发时约为 Athena 的 1/10，但前提是实例一直有活干。Athena 在任何并发下每个查询的费用都一样，也没有空闲成本。EMR 的费用大约是 Athena 的一半。

**仍不完全公平的地方**
- **EMR 和 DuckDB 的 CPU 和网络不同**：EMR 是 x86 executor，网络带宽未公开；DuckDB 是 Graviton3E、200 Gbps。vCPU 数量对齐了，其他并没有全部对齐。DuckDB 快 2.4–5.4 倍，既有引擎设计的原因（单个向量化进程，没有节点间的任务调度和 shuffle），也有硬件的原因，这次运行无法把两者分开。
- **Athena 的容量仍然不可见**，所以它是按费用和并发表现来比的，不是按相同算力。
- **各引擎在不同时间运行**（前后约 5 小时），服务端负载可能不同。
- **10 并发只有 10 个样本**，P95 比 1 并发的 20 个样本更弱。

**为什么 EMR 在一次运行里是 128 vCPU，在另一次是 64 vCPU**

| 运行 | EMR 配置 | 目的 |
|---|---|---|
| 128 vCPU、20 轮 | 32 个 executor × 4 vCPU，1 并发 | 为之前 5 轮的 EMR 结果补上 P95。配置与那次完全相同，只增加了轮数，这样新的 P95 能和之前的 P50 对上 |
| 公平对比，64 vCPU | 16 个 executor × 4 vCPU，1 并发和 10 并发 | 让 EMR 和 DuckDB 的算力相同。DuckDB 运行在单机上，选用的 c7gn.16xlarge 是 64 vCPU、200 Gbps，于是把 EMR 降到 64 vCPU 与之对齐 |

64 vCPU 是一个选择，不是限制。单机 128 vCPU 的实例是有的，例如 c6in.32xlarge（128 vCPU、256 GiB、200 Gbps、Intel Ice Lake，us-east-1 价格 $7.2576/小时，来自 Price List API）。选择 64 vCPU，一是为了让这次运行不超出测试预算，因为 EMR 和 DuckDB 的费用都减半；二是为了让 DuckDB 读 S3 时保留 200 Gbps 的网络。

**64 vCPU 的 DuckDB 对比 128 vCPU 的 EMR（1 并发，P50 秒，A / B）。** 把两次运行放在一起，可以看出 DuckDB 的领先有多大：

| 查询 | EMR 128 vCPU（20 轮） | DuckDB 64 vCPU（公平运行） |
|---|---|---|
| Q1 | 37.6 / 19.5 | **21.9** / **14.6** |
| Q2 | 69.1 / 11.3 | **33.1** / **4.1** |
| Q3 | 2.29 / 2.52 | **0.85** / **1.29** |
| Q4 | 33.1 / 7.3 | **18.8** / **3.4** |

只用一半 vCPU 的 DuckDB，在全部 8 个“查询 × 表”组合上都更快。两次运行相隔约一小时，所以这只能作为参考，不是受控对比的结果。EMR 在两种规模之间基本线性扩展：A 表 Q1 在 64 vCPU 上是 73.6 秒，在 128 vCPU 上是 37.6 秒。128 vCPU 的 EMR 没有跑 10 并发。

如果要让两个引擎都用 128 vCPU 再对比一次（DuckDB 用 c6in.32xlarge，EMR 跑 1 并发和 10 并发），费用约 $20。由于这次运行结束后表已经删除，还需要重新写入两张表，并等待 B 的 compaction 完成（约 3 小时）。

### 结论

1. **compaction 对扫描类查询有效，符合预期。** Athena 全表扫描的 P50 下降 53%，P95 大约减半。规划时间从约 1.5 秒降到 0.2 秒，因为规划器要处理的文件从 102,400 个变成了 200 个。
2. **compaction 让选择性查询在 Athena（+116%）和 DuckDB（+61%）上变慢**，Spark 不受影响（+4%）。数据按 `pickup_ts` 顺序写入，每个 1 MB 文件只覆盖很窄的时间段，Iceberg 的 min/max 剪枝几乎能跳过所有文件：只扫描 0.11 GB。binpack 把这些文件合并成 485 MB 的大文件，每个文件跨越很长的时间段，剪枝能跳过的就很少了：扫描 3.18 GB。**如果经常按某一列过滤，应在表上定义 sort order，让 `auto` compaction 使用 `sort` 策略**（费用为 $0.01/GB，binpack 为 $0.005/GB），或者按这一列分区。
3. **请求次数的节省小于单价模型的假设。** Athena 读一个 485 MB 文件用了约 250 次分段 GET（每次约 2 MB），而模型按约 8 MB 一段假设为 65 次。所以 GET 只少了 34%，不是第一版模型预测的 87%。模型已按实测的读取粒度修正（[docs/02](../../docs/02-compaction-cost-model.md)）：现在预测 GET 减少 50%，S3 Tables 侧费用减少 50%（原为 -83%）。下载字节数少了 60%，因为小文件即使只需要 3 列，Athena 也会用一次请求读完整个文件。
4. **Athena 计费的扫描量几乎没变**：每张表 200 个查询，A 为 5.74 TB，B 为 5.40 TB。模型的结论依然成立：在 Athena 上，compaction 节省的是时间，不是扫描费。
5. **在按时间计费的 EMR Serverless 上，compaction 让查询费用降低 69%**（21 个查询从 $2.66 降到 $0.82），GET 减少 91%。compaction 能否省钱取决于引擎的计费方式：按时间计费的引擎能省，按 TB 计费的引擎大多省不了。

### 本次花费

| 项目 | 金额 | 来源 |
|---|---:|---|
| Athena，所有运行含基线（扫描 11.37 TB） | $56.85 | `DataScannedInBytes` 合计 × $5/TB |
| EMR Serverless 查询测试（A $2.66 + B $0.82） | $3.48 | `billedResourceUtilization` |
| EMR 查询测试期间的 S3 Tables GET（362 万次） | ~$1.45 | CloudWatch × $0.0004/千次 |
| Athena 压测期间的 S3 Tables GET（2,570 万次） | ~$10.29 | CloudWatch × $0.0004/千次 |
| B 的 compaction（102,400 个对象，100 GB） | ~$0.70 | 价目表（估算） |
| EMR Serverless 写入（9 个作业，22.68 vCPU-小时，90.72 GB-小时） | ~$1.72 | `billedResourceUtilization`，见下表 |
| 存储 + 监控（200 GB，约 20.5 万个对象），每月 | ~$5.30 + $5.12（A 的 102,400 个对象，加上 B 在删除前的 compaction 前旧文件） | 价目表（估算） |

#### EMR Serverless 只用来写数据

应用 `iceberg-bench-writer`，emr-7.12.0，x86。空闲 5 分钟后自动停止，停止状态下不产生费用。用量取自每个作业的 `billedResourceUtilization`。us-east-1 单价：vCPU 为 $0.052624/小时，来自 Price List API（`USE1-EMR-SERVERLESS-vCPUHours`）；内存为 $0.0057785/GB-小时，来自公开价目表。

| 作业 | 耗时 | vCPU-小时 | 内存 GB-小时 | 费用 |
|---|---:|---:|---:|---:|
| load（2 × 102,400 个文件，32 个 executor） | 475 秒 | 16.01 | 64.06 | $1.21 |
| create（建空表） | 69 秒 | 2.21 | 8.84 | $0.17 |
| calibrate × 2（成功） | 各 70 秒 | 0.42 | 1.70 | $0.03 |
| 5 个调试失败的作业（catalog 配置） | 55–984 秒 | 4.03 | 16.12 | $0.31 |
| **合计** | | **22.68** | **90.72** | **≈ $1.72** |

把 200 GB 写成 204,800 个小文件用了 8 分钟，约 $1.21。与查询费用相比，写入费用可以忽略。

Cost Explorer 按 usage type（`Tables-MonitoredObjects`、`Tables-CompactedObjects`、`Tables-ProcessedBytes`、`Tables-Requests-Tier1/2`）拆分的费用约在用量发生 24 小时后才出现。届时运行 `python3 06_collect_metrics.py --cost 2026-11-29 2026-11-30`，把表格补到这里。如果要按表（A/B）拆分费用，需要先激活 `bench` / `arm` 成本分配标签。
