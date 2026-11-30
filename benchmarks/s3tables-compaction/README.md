# S3 Tables: small files with compaction off vs. on / 小文件场景下关闭与开启 compaction 的实测

## What was actually run / 实际执行的测试

| Scenario | Status | Results |
|---|---|---|
| **100 GB** (`DATA_GB=100`): 102,400 × 1 MB files per table, A compaction off vs. B on; queried with Athena, DuckDB and EMR Serverless Spark | **Executed end to end on 2026-11-29, us-east-1** | **[100GB-RESULTS.md](100GB-RESULTS.md)** |
| **100 GB, fair engine comparison**: Athena, EMR Serverless (64 vCPU) and DuckDB on EC2 c7gn.16xlarge (64 vCPU), each at concurrency 1 (20 samples) and 10 (10 samples); plus EMR at 128 vCPU for 20 rounds | **Executed on 2026-11-30, us-east-1** (`run_fair.sh`, `09_fair_summary.py`) | [100GB-RESULTS.md → Fair engine comparison](100GB-RESULTS.md#fair-engine-comparison-run-2026-11-30-0431-0925-utc) |
| 10 GB and 1 TB | Not run. The rows for them in the cost table below are estimates only | – |

| 场景 | 状态 | 结果 |
|---|---|---|
| **100 GB**（`DATA_GB=100`）：每张表 102,400 个 1 MB 文件，A 关闭 compaction、B 开启；分别用 Athena、DuckDB 和 EMR Serverless Spark 查询 | **已于 2026-11-29 在 us-east-1 完整执行** | **[100GB-RESULTS.md](100GB-RESULTS.md)** |
| **100 GB 公平引擎对比**：Athena、EMR Serverless（64 vCPU）和 EC2 c7gn.16xlarge 上的 DuckDB（64 vCPU），每个引擎都跑 1 并发（20 个样本）和 10 并发（10 个样本）；另加 128 vCPU 的 EMR 20 轮 | **已于 2026-11-30 在 us-east-1 执行**（`run_fair.sh`、`09_fair_summary.py`） | [100GB-RESULTS.md → 公平的引擎对比](100GB-RESULTS.md#公平的引擎对比运行于-2026-11-30-0431-0925-utc) |
| 10 GB 和 1 TB | 未执行。下面费用表中这两行只是估算 | – |

The price-only model is in [docs/02-compaction-cost-model.md](../../docs/02-compaction-cost-model.md). This benchmark measures what the model cannot: latency, throttling and the real request counts.
只按单价的推算见 [docs/02](../../docs/02-compaction-cost-model.md)。本实测量化模型算不出的部分：延迟、限流和真实请求次数。

## English

### Design

| | Table A | Table B |
|---|---|---|
| Table bucket | `iceberg-bench-a-nocompact` | `iceberg-bench-b-compact` |
| Compaction | **disabled** before any data lands | default (enabled, 512 MB target) |
| Data | identical: same Spark job, same seed, ~1 MB files | identical |

Two **separate table buckets** are used so that CloudWatch request metrics (configured per bucket) and cost allocation tags split A from B cleanly.

### Steps

| Step | Script | What it does |
|---|---|---|
| 0 | `config.env` → `config.local.env` | Region, scale (`DATA_GB`), Athena output, EMR role, DuckDB memory limit |
| 1 | `01_setup.sh` | Create both table buckets and namespace, enable request metrics, tag `arm=A/B`. Two one-time account steps follow: enable the AWS analytics integration (Glue catalog `s3tablescatalog`, which Athena and EMR use) and activate the cost allocation tags |
| 2 | `02_run_writer.sh` | EMR Serverless Spark: create empty tables, **disable compaction on A**, then append identical ~1 MB files to both (`02_spark_write_small_files.py`). `02_run_writer.sh calibrate` writes 20 test files and prints the `ROWS_PER_FILE` that gives 1 MB |
| 3 | `03_wait_compaction.py` | Poll `get-table-maintenance-job-status` on B until compaction succeeds after the load, then confirm file counts and average size of A and B from `"$files"` |
| 4 | `04_athena_loadtest.py` | Concurrent Athena runs of `queries.sql` (Q1 full scan, Q2 column-pruned aggregate, Q3 time filter, Q4 top-N) on A and B, alternating arms each round. Reports P50/P95 total and planning time, GB scanned, failures |
| 5 | `05_duckdb_query.py` | Same queries with DuckDB on EC2, attached through the S3 Tables Iceberg REST catalog. This is the pattern of [duckdb-scenarios-explorer scenario 09](https://github.com/liangruibupt/duckdb-scenarios-explorer/tree/main/scenarios/09_iceberg) (`cloud_s3tables.py`). `duckdb_smoke.py` checks the attach with one small query |
| 6 | `06_collect_metrics.py` | CloudWatch request metrics per bucket for a run window (request counts, 5xx / 503), and Cost Explorer by usage type (`Tables-MonitoredObjects`, `Tables-CompactedObjects`, `Tables-ProcessedBytes`, `Tables-Requests-Tier1/2`, Athena `DataScannedInTB`) |
| 7 | `07_run_emr_queries.sh` | Same queries on EMR Serverless Spark, one job per arm (`07_spark_query.py`), so each arm's billed vCPU-hours come from its own job |
| 8 | `08_summarize_emr.py` | P50/P95 per query and arm, plus billed usage and cost of the two EMR query jobs |
| 10 | `10_duckdb_ec2.sh` | `launch`: start an EC2 instance (default c7gn.16xlarge, 64 vCPU) that runs `05_duckdb_query.py` at concurrency 1 and 10 from user-data, uploads results to S3 under a per-run prefix and terminates itself (hard stop after 6 h). `wait`: download the results |
| – | `run_fair.sh` | Fair cross-engine run: Athena, DuckDB on EC2 and EMR (16 executors = 64 vCPU), each at concurrency 1 (21 rounds, round 0 dropped) and 10 (1 round × 10). Stages run one after another and leave markers in `fair_state/`, so a rerun resumes |
| 9 | `09_fair_summary.py` | P50/P95 per engine, query, table and concurrency, plus cost per query, from the fair run |
| – | `status.sh` | One-shot progress report: latest EMR jobs, compaction config and status of A and B |
| 9 | `99_teardown.sh` | Delete tables, namespaces, buckets; stop the EMR app |

Cost Explorer has no usage type literally named `TablesMonitoring` or `TablesCompaction`; the billing names are `Tables-MonitoredObjects`, `Tables-CompactedObjects` and `Tables-ProcessedBytes`.

### Scale and estimated cost

Default concurrency 10 × 4 queries × 5 rounds = 200 Athena queries per table, 400 in total. Athena is the largest item because every query scans up to the full table.

| `DATA_GB` | Small files | Athena (≤ 400 × size × $5/TB) | EMR Serverless writer | S3 Tables (storage, requests, monitoring, compaction, 1 month) | Estimated total |
|---:|---:|---:|---:|---:|---:|
| 10 (default) | 10,240 | ≤ $20 | ~$2–5 | < $2 | **~$25** (estimate, not run) |
| 100 | 102,400 | ≤ $200 | ~$10–20 | ~$10 | **~$220** estimated; **~$75 actual** |
| 1,024 | 1,048,576 | ≤ $2,000 | ~$80–150 | ~$100 | **~$2,200+** (estimate, not run) |

These are pre-run estimates. Q2–Q4 read fewer columns, so real Athena spend is lower than the bound. At 1 TB, reduce `ROUNDS`/`CONCURRENCY` first. The 100 GB run actually cost about $75 in total (see [100GB-RESULTS.md](100GB-RESULTS.md#what-this-run-cost)).

### Lessons from the first run
- **EMR Serverless cannot reach the S3 Tables REST endpoint** (`s3tables.<region>.amazonaws.com`) when the application has no VPC, so the connection times out. On EMR, a `RESTCatalog` pointed at the Glue Iceberg REST endpoint was still loaded as `GlueCatalog`. What works: `GlueCatalog` with `glue.id=<account>:s3tablescatalog/<table bucket>`, passed as `--conf` on spark-submit. Settings made in the SparkSession builder were ignored.
- `ROWS_PER_FILE` must be calibrated: the first estimate of 12,000 rows gave 0.6 MB files. 20,766 rows gives about 1 MB.
- The CloudWatch namespace for S3 Tables request metrics is `AWS/S3/Tables`; the script discovers it at run time.
- Set a DuckDB `memory_limit`: two concurrent 100 GB scans without it reached 8.1 GB RSS on a 16 GB host.
- Compaction on B started 3 h 10 min after the load. There is no API to trigger it.

## 中文

### 设计

| | 表 A | 表 B |
|---|---|---|
| 表桶 | `iceberg-bench-a-nocompact` | `iceberg-bench-b-compact` |
| Compaction | 在写入任何数据之前**关闭** | 默认（开启，目标 512 MB） |
| 数据 | 完全相同：同一个 Spark 作业、同一个随机种子、约 1 MB 的文件 | 完全相同 |

A、B 放在**两个不同的表桶**里，因为 CloudWatch 请求指标按表桶配置，成本分配标签也按桶打，这样能把两边的请求数和费用干净地分开。

### 步骤

| 步骤 | 脚本 | 作用 |
|---|---|---|
| 0 | `config.env` → `config.local.env` | 区域、规模（`DATA_GB`）、Athena 输出位置、EMR 角色、DuckDB 内存上限 |
| 1 | `01_setup.sh` | 创建两个表桶和 namespace，开启请求指标，打 `arm=A/B` 标签。之后还有两个账号级的一次性操作：开启与 AWS 分析服务的集成（Glue catalog `s3tablescatalog`，Athena 和 EMR 都通过它访问），以及激活成本分配标签 |
| 2 | `02_run_writer.sh` | EMR Serverless Spark：先建空表，**关闭 A 的 compaction**，再向两张表追加相同的约 1 MB 文件（`02_spark_write_small_files.py`）。`02_run_writer.sh calibrate` 会写 20 个测试文件，并打印能得到 1 MB 文件的 `ROWS_PER_FILE` |
| 3 | `03_wait_compaction.py` | 轮询 B 的 `get-table-maintenance-job-status`，直到写入后的 compaction 成功，再用 `"$files"` 元数据表核对 A、B 的文件数和平均大小 |
| 4 | `04_athena_loadtest.py` | 在 A、B 上用 Athena 并发跑 `queries.sql`（Q1 全表扫描、Q2 列裁剪聚合、Q3 时间过滤、Q4 Top-N），每轮交替 A、B。输出 P50/P95 总耗时和规划耗时、扫描量、失败数 |
| 5 | `05_duckdb_query.py` | 同一组查询用 EC2 上的 DuckDB 跑，通过 S3 Tables Iceberg REST catalog 直接读表，沿用 [duckdb-scenarios-explorer 场景 09](https://github.com/liangruibupt/duckdb-scenarios-explorer/tree/main/scenarios/09_iceberg) 的 `cloud_s3tables.py` 写法。`duckdb_smoke.py` 用一个小查询检查 attach 是否正常 |
| 6 | `06_collect_metrics.py` | 按表桶取某个运行时间窗内的 CloudWatch 请求指标（请求数、5xx/503），以及 Cost Explorer 按 usage type 拆分的费用（`Tables-MonitoredObjects`、`Tables-CompactedObjects`、`Tables-ProcessedBytes`、`Tables-Requests-Tier1/2`、Athena `DataScannedInTB`） |
| 7 | `07_run_emr_queries.sh` | 同一组查询在 EMR Serverless Spark 上跑，每张表一个作业（`07_spark_query.py`），这样每张表的计费 vCPU-小时都来自它自己的作业 |
| 8 | `08_summarize_emr.py` | 按查询和表统计 P50/P95，并汇总两个 EMR 查询作业的计费用量和费用 |
| 10 | `10_duckdb_ec2.sh` | `launch`：启动一台 EC2 实例（默认 c7gn.16xlarge，64 vCPU），通过 user-data 以 1 和 10 并发运行 `05_duckdb_query.py`，把结果上传到 S3 中本次运行专用的前缀下，然后自行终止（6 小时后强制关机）。`wait`：下载结果 |
| – | `run_fair.sh` | 公平的跨引擎运行：Athena、EC2 上的 DuckDB 和 EMR（16 个 executor = 64 vCPU），每个引擎都跑 1 并发（21 轮，剔除第 0 轮）和 10 并发（1 轮 × 10）。各阶段依次运行，并在 `fair_state/` 留下标记，重跑时会从中断处继续 |
| 9 | `09_fair_summary.py` | 根据公平运行的结果，按引擎、查询、表和并发统计 P50/P95，以及每个查询的费用 |
| – | `status.sh` | 一次性进度报告：最近的 EMR 作业、A 和 B 的 compaction 配置与状态 |
| 9 | `99_teardown.sh` | 删除表、namespace、表桶，停止 EMR 应用 |

Cost Explorer 里没有字面上叫 `TablesMonitoring` 或 `TablesCompaction` 的 usage type，账单中的实际名称是 `Tables-MonitoredObjects`、`Tables-CompactedObjects` 和 `Tables-ProcessedBytes`。

### 规模与预估费用

默认是 10 并发 × 4 个查询 × 5 轮，每张表 200 个 Athena 查询，共 400 个。Athena 是最大的一项，因为每个查询最多会扫全表。

| `DATA_GB` | 小文件数 | Athena（≤ 400 × 数据量 × $5/TB） | EMR Serverless 写入 | S3 Tables（存储、请求、监控、compaction，1 个月） | 预估合计 |
|---:|---:|---:|---:|---:|---:|
| 10（默认） | 10,240 | ≤ $20 | ~$2–5 | < $2 | **~$25**（估算，未执行） |
| 100 | 102,400 | ≤ $200 | ~$10–20 | ~$10 | 估算 **~$220**；**实际约 $75** |
| 1,024 | 1,048,576 | ≤ $2,000 | ~$80–150 | ~$100 | **~$2,200+**（估算，未执行） |

这些是运行前的估算。Q2–Q4 读的列更少，所以 Athena 的实际花费低于上限。1 TB 规模时建议先调小 `ROUNDS` 和 `CONCURRENCY`。100 GB 这次实际总共花了约 $75（见 [100GB-RESULTS.md](100GB-RESULTS.md#本次花费)）。

### 首次运行的经验
- **没有配置 VPC 的 EMR Serverless 访问不到 S3 Tables 的 REST endpoint**（`s3tables.<region>.amazonaws.com`），连接会超时。在 EMR 上，指向 Glue Iceberg REST endpoint 的 `RESTCatalog` 仍会被加载成 `GlueCatalog`。可行的做法是：使用 `GlueCatalog`，设置 `glue.id=<account>:s3tablescatalog/<表桶>`，并通过 spark-submit 的 `--conf` 传入。在 SparkSession builder 里设置的参数会被忽略。
- `ROWS_PER_FILE` 必须先校准：最初估计的 12,000 行只得到 0.6 MB 的文件，20,766 行约为 1 MB。
- S3 Tables 请求指标的 CloudWatch namespace 是 `AWS/S3/Tables`，脚本在运行时自动发现。
- DuckDB 要设置 `memory_limit`：不设上限时，两个并发的 100 GB 扫描在 16 GB 内存的主机上占到 8.1 GB RSS。
- B 的 compaction 在写入完成 3 小时 10 分钟后才开始，没有 API 可以手动触发。
