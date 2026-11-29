# S3 Tables cost components / S3 Tables 成本构成

Prices: AWS Price List API (`aws pricing get-products --service-code AmazonS3`, `regionCode=us-east-1`), read 2026-11-29. The [S3 pricing page](https://aws.amazon.com/s3/pricing/) (Tables tab) has the same numbers and worked examples.
价格来源：AWS Price List API（us-east-1，2026-11-29 读取），与 S3 定价页 Tables 页签一致。

## English

| # | Component | Billing usage type | us-east-1 price | Billed on |
|---|---|---|---|---|
| 1 | Storage (Standard) | `Tables-TimedStorage-ByteHrs` | $0.0265 / GB-month (first 50 TB), $0.0253 (next 450 TB), $0.0242 (over 500 TB) | All bytes in the table bucket, **including files no longer referenced by the current snapshot until maintenance deletes them** |
| 2 | Storage (Intelligent-Tiering) | `Tables-TimedStorage-INT-FA/IA/AIA-ByteHrs` | FA $0.0265, IA $0.0144, AIA $0.0046 / GB-month | Tables created with the Intelligent-Tiering storage class |
| 3 | PUT / COPY / POST / LIST requests | `Tables-Requests-Tier1` | $0.005 / 1,000 | Every data, manifest and metadata file a writer commits |
| 4 | GET and all other requests | `Tables-Requests-Tier2` | $0.0004 / 1,000 | Every footer / range read by Athena, EMR, Spark, DuckDB, PyIceberg |
| 5 | Object monitoring | `Tables-MonitoredObjects` | $0.025 / 1,000 objects / month | Number of objects stored. **This is the line item that punishes small files** |
| 6 | Compaction, binpack | `Tables-CompactedObjects` + `Tables-ProcessedBytes` | $0.002 / 1,000 objects + $0.005 / GB processed | Charged only when compaction runs (on by default) |
| 7 | Compaction, sort or z-order | `Tables-SortCompactedObjects` + `Tables-SortProcessedBytes` | $0.002 / 1,000 objects + $0.01 / GB | When the table's compaction strategy is sort / z-order |
| 8 | Replication | `Tables-Replication-TableUpdates` + PUTs + inter-Region transfer | $0.01 / 1,000 table updates; $0.02 / GB us-west-2 to us-east-1 | Only with S3 Tables replication |
| 9 | Migration (Hive to S3 Tables) | sync fee + PUTs | $0.002 / 1,000 source objects per sync; first 500 syncs within 3 months free | Only with the managed migration feature |

Not billed by S3 Tables, but always part of the bill:

- **Query engine**: Athena $5.00 / TB scanned (`USE1-DataScannedInTB`, 10 MB minimum per query); EMR / EMR Serverless / Glue by compute time; Redshift Spectrum by TB scanned; DuckDB on EC2 by instance time.
- **Snapshot expiration and unreferenced file removal**: the maintenance jobs themselves carry no separate fee, but until they delete old files those files keep paying storage (1) and monitoring (5). Defaults: snapshots kept 120 hours (minimum 1 snapshot); unreferenced files marked noncurrent after 3 days and deleted 10 days later.
- **CloudWatch, Lake Formation, Glue Data Catalog integration, KMS**: by their own prices.

What drives the bill in practice:

1. **File count drives monitoring and GETs.** 1 TB at 1 MB costs $26.21 per month to monitor; at 512 MB it costs $0.05.
2. **The query engine usually dominates.** One full scan of 1 TB on Athena costs $5, which is more than a whole month of compaction.
3. **Compaction is cheap but not free**, and it temporarily doubles storage until old files are removed (see [the model](02-compaction-cost-model.md)).

## 中文

| # | 计费项 | 账单 usage type | us-east-1 单价 | 计费依据 |
|---|---|---|---|---|
| 1 | 存储（Standard） | `Tables-TimedStorage-ByteHrs` | 前 50 TB $0.0265/GB-月；接下来 450 TB $0.0253；500 TB 以上 $0.0242 | 表桶里的全部字节，**包括已不被当前快照引用、但维护作业还没删掉的旧文件** |
| 2 | 存储（智能分层） | `Tables-TimedStorage-INT-FA/IA/AIA-ByteHrs` | FA $0.0265、IA $0.0144、AIA $0.0046 /GB-月 | 使用 Intelligent-Tiering 存储类的表 |
| 3 | PUT/COPY/POST/LIST 请求 | `Tables-Requests-Tier1` | $0.005/千次 | 写入方提交的每个数据、manifest、metadata 文件 |
| 4 | GET 及其他请求 | `Tables-Requests-Tier2` | $0.0004/千次 | Athena、EMR、Spark、DuckDB、PyIceberg 读 footer 和分段读取 |
| 5 | 对象监控费 | `Tables-MonitoredObjects` | $0.025/千个对象/月 | 按存储的对象个数计费，**小文件主要在这一项吃亏** |
| 6 | Compaction（binpack） | `Tables-CompactedObjects` + `Tables-ProcessedBytes` | $0.002/千个对象 + $0.005/GB | 只在 compaction 运行时收费（默认开启） |
| 7 | Compaction（sort / z-order） | `Tables-SortCompactedObjects` + `Tables-SortProcessedBytes` | $0.002/千个对象 + $0.01/GB | 表的 compaction 策略为 sort / z-order 时 |
| 8 | 复制 | `Tables-Replication-TableUpdates` + PUT + 跨区域流量 | $0.01/千次表更新；us-west-2 到 us-east-1 $0.02/GB | 只在启用 S3 Tables 复制时 |
| 9 | 迁移（Hive 到 S3 Tables） | 同步费 + PUT | 每次同步 $0.002/千个源对象；3 个月内前 500 次同步免费 | 只在使用托管迁移功能时 |

S3 Tables 本身不收、但账单上一定会出现的：

- **查询引擎**：Athena $5.00/TB 扫描量（每次查询最少按 10 MB 计）；EMR / EMR Serverless / Glue 按计算时长；Redshift Spectrum 按扫描 TB；EC2 上的 DuckDB 按实例时长。
- **快照过期和未引用文件清理**：维护作业本身不单独收费，但旧文件被删除之前，仍按第 1 项和第 5 项收费。默认：快照保留 120 小时（至少保留 1 个）；未引用文件 3 天后标记为 noncurrent，再过 10 天删除。
- **CloudWatch、Lake Formation、Glue Data Catalog 集成、KMS**：各自按自己的价格。

实际决定账单的是：

1. **文件个数决定监控费和 GET 次数。** 1 TB 用 1 MB 文件存，每月监控费 $26.21；用 512 MB 文件存只要 $0.05。
2. **查询引擎通常是大头。** 在 Athena 上全表扫一次 1 TB 要 $5，比一整个月的 compaction 费用还高。
3. **Compaction 便宜但不免费**，而且在旧文件删除前会让存储量临时翻倍（见[成本模型](02-compaction-cost-model.md)）。
