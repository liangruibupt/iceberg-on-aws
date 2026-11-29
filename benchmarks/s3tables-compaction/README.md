# S3 Tables: small files with compaction off vs. on / 小文件场景下关闭与开启 compaction 的实测

**Status: harness written, not yet run.** No AWS resources have been created for this benchmark. Results will be added in a follow-up PR.
**状态：测试脚本已写好，尚未运行。** 本测试还没有创建任何 AWS 资源，结果会在后续 PR 中补充。

The price-only model is in [docs/02-compaction-cost-model.md](../../docs/02-compaction-cost-model.md). This benchmark measures what the model cannot: latency, throttling and the real request counts.
只按单价的推算见 [docs/02](../../docs/02-compaction-cost-model.md)；本实测量化模型算不出的部分：延迟、限流和真实请求次数。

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
| 0 | `config.env` → `config.local.env` | Region, scale (`DATA_GB`), Athena output, EMR role |
| 1 | `01_setup.sh` | Create both table buckets and namespace, enable request metrics, tag `arm=A/B`. Then two console clicks: enable the AWS analytics integration (Athena catalog `s3tablescatalog`) and activate the cost allocation tags |
| 2 | `02_run_writer.sh` | EMR Serverless Spark: create empty tables, **disable compaction on A**, then append identical ~1 MB files to both (`02_spark_write_small_files.py`, S3 Tables Iceberg REST catalog with SigV4) |
| 3 | `03_wait_compaction.py` | Poll `get-table-maintenance-job-status` on B until compaction succeeds after the load, then confirm file counts and average size of A and B from `"$files"` |
| 4 | `04_athena_loadtest.py` | Concurrent Athena runs of `queries.sql` (Q1 full scan, Q2 column-pruned aggregate, Q3 time filter, Q4 top-N) on A and B, alternating arms each round. Reports P50/P95 total and planning time, GB scanned, failures |
| 5 | `05_duckdb_query.py` | Same queries with DuckDB on EC2, attached through the S3 Tables Iceberg REST catalog. This is the pattern of [duckdb-scenarios-explorer scenario 09](https://github.com/liangruibupt/duckdb-scenarios-explorer/tree/main/scenarios/09_iceberg) (`cloud_s3tables.py`) |
| 6 | `06_collect_metrics.py` | CloudWatch request metrics per bucket for the run window (request counts, 5xx / 503), and Cost Explorer by usage type (`Tables-MonitoredObjects`, `Tables-CompactedObjects`, `Tables-ProcessedBytes`, `Tables-Requests-Tier1/2`, Athena `DataScannedInTB`) |
| 9 | `99_teardown.sh` | Delete tables, namespaces, buckets; stop the EMR app |

Cost Explorer has no usage type literally named `TablesMonitoring` or `TablesCompaction`; the billing names are `Tables-MonitoredObjects`, `Tables-CompactedObjects` and `Tables-ProcessedBytes`.

### Scale and estimated cost

Default concurrency 10 × 4 queries × 5 rounds = 200 Athena queries per table, 400 in total. Athena is the largest item because every query scans up to the full table.

| `DATA_GB` | Small files | Athena (≤ 400 × size × $5/TB) | EMR Serverless writer | S3 Tables (storage, requests, monitoring, compaction, 1 month) | Estimated total |
|---:|---:|---:|---:|---:|---:|
| 10 (default) | 10,240 | ≤ $20 | ~$2–5 | < $2 | **~$25** |
| 100 | 102,400 | ≤ $200 | ~$10–20 | ~$10 | **~$220** |
| 1,024 | 1,048,576 | ≤ $2,000 | ~$80–150 | ~$100 | **~$2,200+** |

Q2–Q4 read fewer columns, so real Athena spend is lower than the bound. At 1 TB, reduce `ROUNDS`/`CONCURRENCY` first.

### Known gaps to verify on the first run
- The Spark REST catalog settings assume the EMR Iceberg runtime bundles the AWS SigV4 classes.
- `ROWS_PER_FILE` is a first estimate; step 3 prints the real average file size.
- The CloudWatch namespace for S3 Tables request metrics is discovered at run time, not hard-coded.

## 中文

### 设计
- 两张表数据完全相同：同一个 Spark 作业、同一个随机种子、约 1 MB 的文件。
- A 在写入任何数据之前**关闭 compaction**；B 保持默认（开启，目标 512 MB）。
- A、B 放在**两个不同的表桶**里，因为 CloudWatch 请求指标按表桶开启，成本分配标签也按桶打，这样能把两边的请求数和费用干净地分开。

### 步骤
1. `01_setup.sh`：创建两个表桶和 namespace，开启请求指标，打 `arm=A/B` 标签。之后需要在控制台点两下：开启与 AWS 分析服务的集成（Athena 才能看到 `s3tablescatalog`），以及激活成本分配标签。
2. `02_run_writer.sh`：EMR Serverless Spark 先建空表，**关闭 A 的 compaction**，再向两张表追加相同的约 1 MB 文件。
3. `03_wait_compaction.py`：轮询 B 的维护作业状态，直到写入后的 compaction 成功，再用 `"$files"` 元数据表核对 A、B 的文件数和平均大小。
4. `04_athena_loadtest.py`：Athena 并发跑 `queries.sql`（Q1 全列全表扫描、Q2 列裁剪聚合、Q3 时间过滤、Q4 Top-N），每轮交替 A、B。输出 P50/P95 总耗时和规划耗时、扫描量、失败数。
5. `05_duckdb_query.py`：同一组查询用 EC2 上的 DuckDB 跑，通过 S3 Tables Iceberg REST catalog 直接读表，沿用 [duckdb-scenarios-explorer 场景 09](https://github.com/liangruibupt/duckdb-scenarios-explorer/tree/main/scenarios/09_iceberg) 的 `cloud_s3tables.py` 写法。
6. `06_collect_metrics.py`：按表桶取压测时间窗内的 CloudWatch 请求指标（请求数、5xx/503），以及 Cost Explorer 按 usage type 拆分的费用。注意账单里没有字面上叫 `TablesMonitoring`、`TablesCompaction` 的 usage type，实际名称是 `Tables-MonitoredObjects`、`Tables-CompactedObjects`、`Tables-ProcessedBytes`。
7. `99_teardown.sh`：删除表、namespace、表桶，停止 EMR 应用。

### 规模与预估费用
见上方英文表格：10 GB 约 $25（默认），100 GB 约 $220，1 TB 约 $2,200 以上。Athena 是最大的一项，因为每次查询最多扫全表；1 TB 规模时建议先调小 `ROUNDS` 和 `CONCURRENCY`。

### 首次运行时要验证的点
- Spark REST catalog 配置假设 EMR 自带的 Iceberg runtime 包含 AWS SigV4 相关类。
- `ROWS_PER_FILE` 是初始估计值，第 3 步会打印真实的平均文件大小。
- S3 Tables 请求指标的 CloudWatch namespace 在运行时自动发现，没有写死。
