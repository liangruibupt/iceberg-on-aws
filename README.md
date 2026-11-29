# Apache Iceberg on AWS / AWS 上的 Apache Iceberg

Notes, cost models and reproducible benchmarks for running Apache Iceberg on AWS, with a focus on **Amazon S3 Tables**. Companion to the AWS Prescriptive Guidance [Using Apache Iceberg on AWS](https://docs.aws.amazon.com/prescriptive-guidance/latest/apache-iceberg-on-aws/introduction.html).

围绕在 AWS 上使用 Apache Iceberg 的笔记、成本模型和可复现的测试，重点是 **Amazon S3 Tables**。配套阅读：AWS 规范性指导 [Using Apache Iceberg on AWS](https://docs.aws.amazon.com/prescriptive-guidance/latest/apache-iceberg-on-aws/introduction.html)。

## Contents / 目录

| Path | English | 中文 |
|---|---|---|
| [docs/01-s3-tables-cost-components.md](docs/01-s3-tables-cost-components.md) | Every S3 Tables billing line with its us-east-1 price and billing usage type | S3 Tables 每一项计费、us-east-1 单价和账单 usage type |
| [docs/02-compaction-cost-model.md](docs/02-compaction-cost-model.md) | Price-based model: 1 TB in 1 MB files, compaction off vs. on, 1,000 full scans/month | 按单价推算：1 TB、1 MB 小文件、关闭与开启 compaction、每月 1,000 次全表扫描 |
| [cost-model/](cost-model/) | The model script (stdlib Python) and its output | 模型脚本（仅用标准库）和输出 |
| [benchmarks/s3tables-compaction/](benchmarks/s3tables-compaction/) | Live A/B benchmark harness: Spark small-file writer, compaction wait, Athena and DuckDB concurrent load tests, CloudWatch and Cost Explorer collection | 实测 A/B 测试脚本：Spark 小文件写入、等待 compaction、Athena 与 DuckDB 并发压测、CloudWatch 和 Cost Explorer 采集 |

## Headline so far / 目前的结论

From the price model (1 TB, 1 MB files vs. 512 MB, 1,000 full scans per month on Athena, us-east-1):

| | No compaction | Compacted | Change |
|---|---:|---:|---:|
| S3 Tables side (storage + monitoring + GETs) | $472.78 | $80.44 | **-83%** |
| Including Athena scans ($5,000 either way) | $5,472.78 | $5,080.44 | -7% |

- Compaction costs about $39 once, including the 18-day period when old and new files are both stored, and pays back in about 3 days.
- The saving comes from GET requests and object monitoring; storage itself does not change.
- On Athena, per-TB scan pricing hides most of the saving, so the main case for compaction there is latency and throttling. The live benchmark measures that.

按单价推算（同上场景）：

- S3 Tables 侧费用（存储、监控、GET）从 $472.78 降到 $80.44，**降低 83%**；算上 Athena 扫描费（两边都是 $5,000），总账单只降 7%。
- 一次 compaction 约 $39（包含新旧文件同时存储的 18 天），约 3 天回本。
- 节省来自 GET 请求和对象监控费，存储费本身不变。
- 在 Athena 上，按 TB 计费会掩盖大部分节省，所以开 compaction 的主要理由是延迟和限流。这部分由实测来量化。

## Conventions / 约定
- Prices come from the AWS Price List API, with the date they were read. Assumptions are written next to the numbers they affect.
- No account IDs, endpoints or credentials are committed.
- 价格来自 AWS Price List API 并注明读取日期；假设写在受影响的数字旁边；仓库不提交账号 ID、endpoint 和凭证。

## License
MIT
