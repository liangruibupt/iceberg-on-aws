# Apache Iceberg on AWS / AWS 上的 Apache Iceberg

Notes, cost models and reproducible benchmarks for running Apache Iceberg on AWS, with a focus on **Amazon S3 Tables**. Companion to the AWS Prescriptive Guidance [Using Apache Iceberg on AWS](https://docs.aws.amazon.com/prescriptive-guidance/latest/apache-iceberg-on-aws/introduction.html).

围绕在 AWS 上使用 Apache Iceberg 的笔记、成本模型和可复现的测试，重点是 **Amazon S3 Tables**。配套阅读：AWS 规范性指导 [Using Apache Iceberg on AWS](https://docs.aws.amazon.com/prescriptive-guidance/latest/apache-iceberg-on-aws/introduction.html)。

## Contents / 目录

| Path | English | 中文 |
|---|---|---|
| [docs/01-s3-tables-cost-components.md](docs/01-s3-tables-cost-components.md) | Every S3 Tables billing line with its us-east-1 price and billing usage type | S3 Tables 每一项计费、us-east-1 单价和账单 usage type |
| [docs/02-compaction-cost-model.md](docs/02-compaction-cost-model.md) | Price-based model: 1 TB in 1 MB files, compaction off vs. on, 1,000 full scans/month | 按单价推算：1 TB、1 MB 小文件、关闭与开启 compaction、每月 1,000 次全表扫描 |
| [cost-model/](cost-model/) | The model script (stdlib Python) and its output | 模型脚本（仅用标准库）和输出 |
| [benchmarks/s3tables-compaction/](benchmarks/s3tables-compaction/) | Live A/B benchmark harness (Spark small-file writer, compaction wait, Athena / DuckDB / EMR Serverless load tests, CloudWatch and Cost Explorer). **Executed at 100 GB**: results in [100GB-RESULTS.md](benchmarks/s3tables-compaction/100GB-RESULTS.md) | 实测 A/B 测试脚本（Spark 小文件写入、等待 compaction、Athena / DuckDB / EMR Serverless 压测、CloudWatch 和 Cost Explorer 采集）。**已在 100 GB 规模实际执行**，结果见 [100GB-RESULTS.md](benchmarks/s3tables-compaction/100GB-RESULTS.md) |

## Headline so far / 目前的结论

From the price model (1 TB, 1 MB files vs. 512 MB, 1,000 full scans per month on Athena, us-east-1):

| | No compaction | Compacted | Change |
|---|---:|---:|---:|
| S3 Tables side (storage + monitoring + GETs) | $472.78 | $80.44 | **-83%** |
| Including Athena scans ($5,000 either way) | $5,472.78 | $5,080.44 | -7% |

- Compaction costs about $39 once, including the 18-day period when old and new files are both stored, and pays back in about 3 days.
- The saving comes from GET requests and object monitoring; storage itself does not change.
- On Athena, per-TB scan pricing hides most of the saving, so the main case for compaction there is latency and throttling. The live benchmark measures that.

Measured at 100 GB (102,400 × 1 MB files vs. 200 × 485 MB after compaction, us-east-1, [100GB-RESULTS.md](benchmarks/s3tables-compaction/100GB-RESULTS.md)):

| Engine | Full-scan P50, no compaction → compacted | Query cost |
|---|---:|---|
| Athena | 21.8 s → 10.2 s (-53%) | Flat: 5.74 vs 5.40 TB scanned |
| EMR Serverless Spark | 40.1 s → 20.3 s (-49%) | **-69%** ($2.66 → $0.82 for 21 queries) |
| DuckDB on EC2 | 409 s → 217 s (-47%) | Instance time only |

- A one-week time-filter query got **slower** after compaction on Athena (+116%) and DuckDB (+61%), because binpack broke write-order min/max pruning. Define a sort order if you filter on a column.
- Compaction ran 3 h 10 min after the load; there is no API to trigger it.

按单价推算（同上场景）：

- S3 Tables 侧费用（存储、监控、GET）从 $472.78 降到 $80.44，**降低 83%**；算上 Athena 扫描费（两边都是 $5,000），总账单只降 7%。
- 一次 compaction 约 $39（包含新旧文件同时存储的 18 天），约 3 天回本。
- 节省来自 GET 请求和对象监控费，存储费本身不变。
- 在 Athena 上，按 TB 计费会掩盖大部分节省，所以开 compaction 的主要理由是延迟和限流。这部分由实测来量化。

100 GB 实测结果（102,400 个 1 MB 文件 vs. compaction 后 200 个 485 MB 文件，us-east-1，见 [100GB-RESULTS.md](benchmarks/s3tables-compaction/100GB-RESULTS.md)）：

| 引擎 | 全表扫描 P50，未 compaction → 已 compaction | 查询费用 |
|---|---:|---|
| Athena | 21.8 秒 → 10.2 秒（-53%） | 基本不变：扫描 5.74 TB 对 5.40 TB |
| EMR Serverless Spark | 40.1 秒 → 20.3 秒（-49%） | **-69%**（21 个查询从 $2.66 降到 $0.82） |
| EC2 上的 DuckDB | 409 秒 → 217 秒（-47%） | 只有实例时长 |

- 按一周时间范围过滤的查询，在 compaction 后反而**变慢**：Athena +116%，DuckDB +61%，因为 binpack 破坏了按写入顺序形成的 min/max 剪枝。如果经常按某列过滤，应定义 sort order。
- compaction 在写入完成 3 小时 10 分钟后才运行，没有 API 可以手动触发。

## Conventions / 约定
- Prices come from the AWS Price List API, with the date they were read. Assumptions are written next to the numbers they affect.
- No account IDs, endpoints or credentials are committed.
- 价格来自 AWS Price List API 并注明读取日期；假设写在受影响的数字旁边；仓库不提交账号 ID、endpoint 和凭证。

## License
MIT
