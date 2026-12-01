# Apache Iceberg on AWS / AWS 上的 Apache Iceberg

Notes, cost models and reproducible benchmarks for running Apache Iceberg on AWS, with a focus on **Amazon S3 Tables**. Companion to the AWS Prescriptive Guidance [Using Apache Iceberg on AWS](https://docs.aws.amazon.com/prescriptive-guidance/latest/apache-iceberg-on-aws/introduction.html).

围绕在 AWS 上使用 Apache Iceberg 的笔记、成本模型和可复现的测试，重点是 **Amazon S3 Tables**。配套阅读：AWS 规范性指导 [Using Apache Iceberg on AWS](https://docs.aws.amazon.com/prescriptive-guidance/latest/apache-iceberg-on-aws/introduction.html)。

## Contents / 目录

| Path | English | 中文 |
|---|---|---|
| [docs/01-s3-tables-cost-components.md](docs/01-s3-tables-cost-components.md) | Every S3 Tables billing line with its us-east-1 price and billing usage type | S3 Tables 每一项计费、us-east-1 单价和账单 usage type |
| [docs/02-compaction-cost-model.md](docs/02-compaction-cost-model.md) | Price-based model: 1 TB in 1 MB files, compaction off vs. on, 1,000 full scans/month. Corrected with the GET count measured at 100 GB | 按单价推算：1 TB、1 MB 小文件、关闭与开启 compaction、每月 1,000 次全表扫描。已按 100 GB 实测的 GET 次数修正 |
| [cost-model/](cost-model/) | The model script (stdlib Python) and its output | 模型脚本（仅用标准库）和输出 |
| [benchmarks/s3tables-compaction/](benchmarks/s3tables-compaction/) | Live A/B benchmark harness (Spark small-file writer, compaction wait, Athena / DuckDB / EMR Serverless load tests, CloudWatch and Cost Explorer). **Executed at 100 GB**, including a fair engine comparison: results in [100GB-RESULTS.md](benchmarks/s3tables-compaction/100GB-RESULTS.md) | 实测 A/B 测试脚本（Spark 小文件写入、等待 compaction、Athena / DuckDB / EMR Serverless 压测、CloudWatch 和 Cost Explorer 采集）。**已在 100 GB 规模实际执行**，包括公平的引擎对比，结果见 [100GB-RESULTS.md](benchmarks/s3tables-compaction/100GB-RESULTS.md) |

## English

### Headline: price model (1 TB, estimate)

1 TB stored as 1 MB files vs. 512 MB files, 1,000 full scans per month on Athena, us-east-1. GETs per large file use the value measured in the 100 GB run (~2 MB per request), not the first model's 8 MB assumption.

| | No compaction | Compacted | Change |
|---|---:|---:|---:|
| S3 Tables side (storage + monitoring + GETs) | $472.78 | $237.72 | **-50%** |
| Including Athena scans ($5,000 either way) | $5,472.78 | $5,237.72 | -4.3% |

- Compaction costs about $39 once, including the 18-day period when old and new files are both stored, and pays back in about 5 days.
- The saving comes from object monitoring (-99.8%) and GET requests (-50%); storage itself does not change.
- The first version of the model reported -83% because it assumed 65 GETs per 512 MB file; the 100 GB run measured about 257. See [docs/02](docs/02-compaction-cost-model.md).
- On Athena, per-TB scan pricing hides most of the saving, so the main case for compaction there is latency and throttling.

### Headline: measured at 100 GB, fair engine comparison

102,400 × 1 MB files (table A, compaction off) vs. 200 × 485 MB files after compaction (table B), us-east-1. Every engine ran the same queries at concurrency 1 (20 samples, warm-up discarded) and 10 (10 samples). EMR Serverless had 64 vCPU (16 executors × 4) and DuckDB ran on EC2 c7gn.16xlarge (64 vCPU). Athena's capacity is not visible. Details and remaining caveats: [100GB-RESULTS.md → Fair engine comparison](benchmarks/s3tables-compaction/100GB-RESULTS.md#fair-engine-comparison-run-2026-11-30-0431-0925-utc).

**Concurrency 1, P50 seconds, table A → table B (change)**

| Query | Athena | EMR Serverless (64 vCPU) | DuckDB (64 vCPU) |
|---|---|---|---|
| Q1 full scan | 20.5 → 9.5 (-53%) | 73.6 → 35.6 (-52%) | 21.9 → 14.6 (-33%) |
| Q2 aggregate | 15.3 → 12.5 (-19%) | 116.2 → 21.8 (-81%) | 33.1 → 4.1 (-88%) |
| Q3 one-week time filter | 3.1 → 9.5 (**+209%**) | 3.0 → 3.8 (**+27%**) | 0.85 → 1.29 (**+52%**) |
| Q4 top-20 | 14.2 → 14.4 (+1%) | 62.6 → 12.8 (-80%) | 18.8 → 3.4 (-82%) |

| | Athena | EMR Serverless (64 vCPU) | DuckDB (64 vCPU) |
|---|---|---|---|
| Q1 on table A, concurrency 1 → 10 | 20.5 → 23.9 s (1.2×) | 73.6 → 786 s (10.7×) | 21.9 → 79.9 s (3.7×) |
| Cost per query, concurrency 1 | $0.139 | $0.063 | $0.014 |

- **Compaction sped up Q1 and Q2 on every engine** (19–88%). Q4 got about 80% faster on EMR and DuckDB but did not change on Athena (+1%).
- **It made the time-filter query slower on every engine**, because binpack merged files written in time order and broke min/max pruning. Define a sort order on columns you filter by.
- **With equal compute at concurrency 1, DuckDB beat EMR on every query by 2.4–5.4×.** DuckDB and Athena were each fastest on 4 of the 8 query-table pairs.
- **Only Athena kept its latency at concurrency 10**; EMR and DuckDB have fixed capacity and slowed down 10.7× and 3.7×.
- **Athena's P95 is often 2–3× its P50** even at concurrency 1; the dedicated engines have tighter tails.
- **On cost, compaction saves money only on time-billed engines.** EMR query cost fell 69% in the first run (21 queries, $2.66 → $0.82); Athena's scan bill barely moved (5.74 vs 5.40 TB).
- Measured GET reduction: -34% on Athena (smaller than the model's -50%), -91% on EMR.
- Compaction ran 3 h 10 min after the load; there is no API to trigger it.
- Not run: 10 GB and 1 TB. Their figures in the benchmark README are estimates only.

## 中文

### 结论一：单价模型（1 TB，估算）

1 TB 数据分别以 1 MB 和 512 MB 文件存储，每月在 Athena 上跑 1,000 次全表扫描，us-east-1。每个大文件的 GET 次数使用 100 GB 实测得到的值（每次约 2 MB），不再使用第一版模型的 8 MB 假设。

| | 未 compaction | 已 compaction | 变化 |
|---|---:|---:|---:|
| S3 Tables 侧（存储 + 监控 + GET） | $472.78 | $237.72 | **-50%** |
| 算上 Athena 扫描费（两边都是 $5,000） | $5,472.78 | $5,237.72 | -4.3% |

- 一次 compaction 约 $39（包含新旧文件同时存储的 18 天），约 5 天回本。
- 节省来自对象监控费（-99.8%）和 GET 请求（-50%），存储费本身不变。
- 模型第一版得出 -83%，是因为假设每个 512 MB 文件只要 65 次 GET；100 GB 实测约为 257 次。见 [docs/02](docs/02-compaction-cost-model.md)。
- 在 Athena 上，按 TB 计费会掩盖大部分节省，所以开 compaction 的主要理由是延迟和限流。

### 结论二：100 GB 实测，公平的引擎对比

表 A 是 102,400 个 1 MB 文件（关闭 compaction），表 B 是 compaction 后的 200 个 485 MB 文件，us-east-1。每个引擎都用同样的查询，跑 1 并发（20 个样本，剔除预热）和 10 并发（10 个样本）。EMR Serverless 为 64 vCPU（16 个 executor × 4），DuckDB 运行在 EC2 c7gn.16xlarge（64 vCPU）上，Athena 的容量不可见。详细数据和仍存在的不公平之处：[100GB-RESULTS.md → 公平的引擎对比](benchmarks/s3tables-compaction/100GB-RESULTS.md#公平的引擎对比运行于-2026-11-30-0431-0925-utc)。

**1 并发，P50 秒，表 A → 表 B（变化）**

| 查询 | Athena | EMR Serverless（64 vCPU） | DuckDB（64 vCPU） |
|---|---|---|---|
| Q1 全表扫描 | 20.5 → 9.5（-53%） | 73.6 → 35.6（-52%） | 21.9 → 14.6（-33%） |
| Q2 聚合 | 15.3 → 12.5（-19%） | 116.2 → 21.8（-81%） | 33.1 → 4.1（-88%） |
| Q3 一周时间过滤 | 3.1 → 9.5（**+209%**） | 3.0 → 3.8（**+27%**） | 0.85 → 1.29（**+52%**） |
| Q4 Top-20 | 14.2 → 14.4（+1%） | 62.6 → 12.8（-80%） | 18.8 → 3.4（-82%） |

| | Athena | EMR Serverless（64 vCPU） | DuckDB（64 vCPU） |
|---|---|---|---|
| 表 A 的 Q1，1 并发 → 10 并发 | 20.5 → 23.9 秒（1.2 倍） | 73.6 → 786 秒（10.7 倍） | 21.9 → 79.9 秒（3.7 倍） |
| 每个查询的费用，1 并发 | $0.139 | $0.063 | $0.014 |

- **compaction 让所有引擎的 Q1 和 Q2 都变快**（19–88%）。Q4 在 EMR 和 DuckDB 上快了约 80%，在 Athena 上没有变化（+1%）。
- **compaction 让所有引擎的时间过滤查询都变慢**，因为 binpack 把按时间顺序写入的文件合并后，min/max 剪枝失效。经常按某列过滤时，应在该列上定义 sort order。
- **算力相同、1 并发时，DuckDB 在每个查询上都比 EMR 快 2.4–5.4 倍。** 8 个“查询 × 表”组合中，DuckDB 和 Athena 各有 4 个最快。
- **只有 Athena 在 10 并发下保持住了延迟**；EMR 和 DuckDB 容量固定，分别慢了 10.7 倍和 3.7 倍。
- **即使在 1 并发下，Athena 的 P95 也常常是 P50 的 2–3 倍**；独占算力的引擎长尾更窄。
- **从费用看，compaction 只在按时间计费的引擎上省钱。** 第一轮实测中 EMR 的查询费用降低 69%（21 个查询从 $2.66 降到 $0.82）；Athena 的扫描费几乎不变（5.74 TB 对 5.40 TB）。
- 实测 GET 减少量：Athena -34%（小于模型的 -50%），EMR -91%。
- compaction 在写入完成 3 小时 10 分钟后才运行，没有 API 可以手动触发。
- 未执行：10 GB 和 1 TB。测试 README 里这两档的数字只是估算。

## Conventions / 约定

### English
- Prices come from the AWS Price List API, with the date they were read. Assumptions are written next to the numbers they affect.
- No account IDs, endpoints or credentials are committed.

### 中文
- 价格来自 AWS Price List API，并注明读取日期。假设写在受影响的数字旁边。
- 仓库不提交账号 ID、endpoint 和凭证。

## License
MIT
