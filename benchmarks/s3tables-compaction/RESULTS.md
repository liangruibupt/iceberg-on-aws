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
- **GETs fell 91% on Spark, against 34% on Athena.** Spark opens each 1 MB file as its own split with several requests (footer, column chunks), so it made about 32 GETs per small file per scan. On compacted files it reads larger ranges.
- **Spark did not lose on the selective query** (+4%, within noise), while Athena (+116%) and DuckDB (+61%) did. Spark splits the 485 MB files into 128 MB splits and still skips row groups by Parquet statistics. Bytes downloaded were 12% higher on B, which fits that less effective pruning.
- No query failed. A had 1 server error out of 3.3 M requests, which was retried.

### Findings

1. **Compaction helps scans, as expected.** Athena P50 fell 53% on the full scan, and P95 fell by about half. Planning time fell from about 1.5 s to 0.2 s, because the planner handles 200 files instead of 102,400.
2. **Compaction made the selective query slower on Athena (+116%) and DuckDB (+61%)**. Spark was unaffected (+4%). The data was written in `pickup_ts` order, so each 1 MB file covered a narrow time range and Iceberg min/max pruning skipped almost everything: 0.11 GB scanned. Binpack merged those files into 485 MB files that each span a wide time range, and pruning had little left to skip: 3.18 GB scanned. **If you filter on a column, define a sort order so `auto` compaction uses `sort`**, which costs $0.01/GB instead of $0.005, or partition on that column.
3. **The request saving is smaller than the price model assumed.** Athena used about 250 ranged GETs per 485 MB file (~2 MB per GET), not the 65 the model assumed with ~8 MB ranges. GETs fell 34%, not 87%. Bytes downloaded fell 60%, because Athena reads a whole small file in one request even when only 3 columns are needed.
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
- A、B 由同一个 EMR Serverless Spark 作业在 04:20–04:29 UTC 写入，行完全相同。写完后两张表都是 102,400 个 1.00 MB 的文件。
- A 在写入前关闭了 compaction。B 的 compaction **在 07:38:42 才运行，比写入完成晚了 3 小时 10 分钟**，运行后变成 200 个平均 484.5 MB 的文件。
- S3 Tables 不能手动触发 compaction。写完马上读的作业，在这段时间里读到的就是小文件布局。

### Athena（每张表 10 并发 × 4 个查询 × 5 轮，两边交替跑，共 400 个查询，0 失败）
见上方英文表格。要点：
- 全表扫描 P50 下降 53%（21.8 秒到 10.2 秒），P95 也大约减半。
- 查询规划时间从约 1.5 秒降到 0.2 秒。
- 按时间过滤的选择性查询反而**变慢 116%**，扫描量从 0.11 GB 增加到 3.18 GB。
- 写入前在两张还相同的表上各跑了一次基线，同一个查询两次结果最多相差 126%，所以单次对比没有参考价值。

### CloudWatch 请求指标（07:41–08:08）
- GET 请求从 1,547 万降到 1,025 万，**少 34%**。
- 下载字节从 16.19 TB 降到 6.46 TB，**少 60%**。
- A 有 2 个 5xx，B 为 0。在 100 GB、10 并发的规模下没有出现可见的 503 限流。

### DuckDB（EC2 上 4 vCPU、16 GB、内存上限 3 GB，每个查询跑 1 次）
- 单机并行度远不如 Athena，小文件的影响更明显：Q2 在 A 上 13.6 分钟，在 B 上 1.5 分钟（**-89%**）；Q1 -47%，Q4 -67%。
- 选择性查询 Q3 同样变慢（+61%）。
- 第一次用 2 并发、不设内存上限跑时，进程占到 8.1 GB 被我停掉了。用这套脚本时请设置 `memory_limit`。

### EMR Serverless Spark（同样 4 个查询，5 轮，每张表一个作业，32 个 executor × 4 vCPU）
数字见上方英文表格。要点：
- P50 延迟：全表扫描 -49%（40.1 秒到 20.3 秒），聚合 -85%（84.9 秒到 12.5 秒），Top-N -78%；时间过滤 +4%，在噪声范围内。
- **按计算时长计费的引擎上，compaction 同时降低延迟和费用。** 同样 21 个查询，作业耗时从 997 秒降到 330 秒，计费 vCPU-小时从 35.18 降到 10.84，EMR 费用从 $2.66 降到 $0.82（**-69%**）。Athena 按扫描 TB 计费，费用几乎不变。这正是成本模型第 4 点预测的情况。
- **GET 请求少了 91%**（332 万次对 30 万次），远多于 Athena 上的 34%。原因是 Spark 把每个 1 MB 文件当作一个 split 单独打开，每次扫描每个小文件约 32 次 GET。
- Spark 上选择性查询没有变慢：它把 485 MB 文件切成 128 MB 的 split，并且仍能按 Parquet 统计信息跳过 row group。B 的下载字节数多了 12%，说明剪枝还是变弱了一些。
- 没有查询失败。A 有 1 个 5xx 错误，已自动重试。

### 结论
1. compaction 对扫描类查询有效：延迟降低约一半，规划时间降到原来的约 1/7。
2. **compaction 会破坏按写入顺序形成的 min/max 剪枝。** 数据按 `pickup_ts` 顺序写入时，每个小文件只覆盖很窄的时间段。binpack 把它们合成跨度很大的 485 MB 文件后，过滤查询能跳过的文件就少了很多。经常按某列过滤的表，应在表上定义 sort order，让 `auto` 策略改用 sort compaction（$0.01/GB），或者按该列分区。
3. **请求次数的节省小于单价模型的估计。** Athena 读一个 485 MB 文件用了约 250 次分段 GET（每次约 2 MB），不是模型假设的 65 次，所以 GET 只少了 34%，不是 87%。下载量少了 60%，是因为小文件即使只需要 3 列也会被整个读完。
4. **Athena 按 TB 计费的扫描量几乎不变**（5.74 TB 对 5.40 TB）。和模型的结论一致：在 Athena 上，compaction 主要节省时间，不节省扫描费。

### 本次花费
- Athena 共扫描 11.37 TB，约 $56.85。
- 压测期间 GET 请求约 $10.3。
- B 的 compaction 约 $0.7（估算）。
- EMR Serverless 只用来写数据：9 个作业共 22.68 vCPU-小时、90.72 GB-小时，约 $1.72。其中正式写入 2 × 102,400 个文件只用了 8 分钟、约 $1.21；5 个调试失败的作业约 $0.31。明细见上方英文表格。
- 按 usage type 拆分的费用要等约 24 小时后才能在 Cost Explorer 里看到，届时运行 `06_collect_metrics.py --cost` 补到这里。
