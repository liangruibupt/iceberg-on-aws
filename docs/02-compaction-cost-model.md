# Compaction off vs. on: price-based cost model / 关闭与开启 compaction 的成本模型

Script: [`cost-model/s3tables_compaction_model.py`](../cost-model/s3tables_compaction_model.py) (stdlib only). Raw output: [`cost-model/results.md`](../cost-model/results.md).
脚本：[`cost-model/s3tables_compaction_model.py`](../cost-model/s3tables_compaction_model.py)（仅用标准库）。原始输出：[`cost-model/results.md`](../cost-model/results.md)。

## English

> **Correction (2026-12-01).** The first version of this model assumed Athena reads a 512 MB file in ~8 MB ranges (65 GETs per file) and reported a **-83%** saving on the S3 Tables side. The [100 GB benchmark](../benchmarks/s3tables-compaction/100GB-RESULTS.md) measured about **256 GETs per 485 MB file per query**, i.e. ~2 MB per request. With the measured value the saving is **-50%**, the total bill falls by 4.3% instead of 7.2%, and payback takes 5 days instead of 3. The tables below use the measured value.

**Scenario.** 1 TB of data written as 1 MB files (1,048,576 objects). Compaction rewrites it into 512 MB files (2,048 objects). 1,000 full-table scans per month on Athena. us-east-1 prices from [01](01-s3-tables-cost-components.md).

**Assumptions about requests** (the only inputs that are not list prices):
- A 1 MB Parquet file is read with **1 GET**: Trino, which Athena engine v3 is based on, reads files under `parquet.small-file-threshold` (default 3 MB) in one request. The 100 GB run measured 0.76 GETs per small file per query on Athena, averaged over a query set where some files are pruned, so 1 per full scan is consistent.
- A 512 MB file is read with **1 footer GET + one GET per ~2 MB**, so **257 GETs per file**. This is the measured value from the 100 GB run (10.25 M GETs ÷ 200 queries ÷ 200 files). The first version assumed 8 MB per read (Trino `parquet.max-buffer-size` default), which gave 65.
- After compaction the old 1 MB files stay billable for up to **18 days**: 5 days of snapshot retention, then 3 + 10 days of unreferenced file removal (defaults).
- Iceberg manifest and metadata reads are ignored; both tables pay them.

**Steady state per month**

| Item | A: no compaction | B: compacted | Change |
|---|---:|---:|---:|
| Storage | $27.14 | $27.14 | 0% |
| Object monitoring | $26.21 | $0.05 | -99.8% |
| GET requests (1.05 B vs 526 M) | $419.43 | $210.53 | -49.8% |
| Athena scan (1,000 TB) | $5,000.00 | $5,000.00 | 0% |
| **Total** | **$5,472.78** | **$5,237.72** | **-4.3%** |
| Total excluding Athena | $472.78 | $237.72 | **-49.7%** |

**First model vs. measured read size** (1,000 queries per month):

| Read size per GET | GETs per 512 MB file | B GET cost | B S3 Tables side | Saving vs A (excl. Athena) |
|---|---:|---:|---:|---:|
| 8 MB (first model) | 65 | $53.25 | $80.44 | -83.0% |
| 2 MB (measured, 100 GB run) | 257 | $210.53 | $237.72 | **-49.7%** |

**One-time cost of one compaction pass (table B)**: $2.10 for objects + $5.12 for bytes + $0.01 for new PUTs + $16.28 storage and $15.73 monitoring for the 18-day overlap = **$39.24**. At $235.06 saved per month it pays back in about **5 days** of query traffic. Both tables also pay $5.24 for the initial 1,048,576 PUTs.

**Sensitivity** (monthly saving of B over A, excluding Athena, measured read size):

| queries/month | 1 GET per small file | 2 GETs | 3 GETs |
|---:|---:|---:|---:|
| 100 | $47.05 | $89.00 | $130.94 |
| 1,000 | $235.06 | $654.49 | $1,073.92 |
| 10,000 | $2,115.12 | $6,309.43 | $10,503.73 |

**What the model says**
1. On a pure price basis compaction cuts the **S3 Tables side** of the bill by about half. Object monitoring almost disappears (-99.8%) and GETs halve. Storage does not change.
2. **Athena's per-TB price hides that saving**: a full scan reads the same bytes either way, so the total bill falls by only 4.3%. Compaction does not reduce bytes scanned. Partitioning, column pruning and sort / z-order compaction do.
3. The case for compaction on Athena is therefore mostly **latency and reliability** (1 M files means 1 M splits to plan and open, and request-rate throttling). The 100 GB run measured a 53% lower full-scan P50 on Athena.
4. If the engine is billed by time instead of bytes (EMR, or DuckDB on EC2), the $5,000 line disappears, the request-side lines make up most of the bill, and compute time itself falls. The 100 GB run measured **-69% query cost on EMR Serverless**.

**How the measured run compares with the model.** At 100 GB the measured GET reduction on Athena was **-34%** (15.47 M → 10.25 M for 200 queries), smaller than the model's -50%. The query set mixed full scans with column-pruned and filtered queries, which read fewer chunks per large file but still open every small file. On EMR Spark GETs fell **-91%**, because Spark makes about 1.5 GETs per small file and about 71 per 485 MB file (~7 MB per request). The GET saving therefore depends strongly on the engine's read size.

## 中文

> **更正（2026-12-01）。** 这个模型的第一版假设 Athena 读取 512 MB 文件时每次读约 8 MB（每个文件 65 次 GET），得出 S3 Tables 侧费用降低 **83%**。[100 GB 实测](../benchmarks/s3tables-compaction/100GB-RESULTS.md)的结果是**每个查询对每个 485 MB 文件约 256 次 GET**，也就是每次约 2 MB。按实测值计算，节省为 **-50%**，总账单降幅从 7.2% 变为 4.3%，回本时间从 3 天变为 5 天。下面的表格都使用实测值。

**场景**：1 TB 数据以 1 MB 文件写入（1,048,576 个对象）；compaction 合并成 512 MB 文件（2,048 个对象）；每月在 Athena 上跑 1,000 次全表扫描。单价见 [01](01-s3-tables-cost-components.md)（us-east-1）。

**请求次数的假设**（模型里唯一不是官方单价的输入）：
- 1 MB 的 Parquet 文件按 **1 次 GET** 读完：Athena 引擎 v3 基于 Trino，Trino 对小于 `parquet.small-file-threshold`（默认 3 MB）的文件一次读完。100 GB 实测中 Athena 每个查询对每个小文件平均 0.76 次 GET，这是在部分文件被剪枝的查询组合上的平均值，与全表扫描时 1 次相符。
- 512 MB 文件按 **1 次 footer GET + 每约 2 MB 一次 GET** 计，即**每个文件 257 次 GET**。这是 100 GB 实测得到的值（1,025 万次 GET ÷ 200 个查询 ÷ 200 个文件）。第一版按每次 8 MB（Trino `parquet.max-buffer-size` 默认值）假设，得到的是 65 次。
- compaction 之后，旧的 1 MB 文件最多还要计费 **18 天**：快照保留 5 天，之后未引用文件清理再要 3 + 10 天（均为默认值）。
- Iceberg manifest 和 metadata 的读取忽略不计，两张表都要付这部分。

**稳态月成本**

| 项目 | A：关闭 compaction | B：已 compaction | 变化 |
|---|---:|---:|---:|
| 存储 | $27.14 | $27.14 | 0% |
| 对象监控费 | $26.21 | $0.05 | -99.8% |
| GET 请求（10.5 亿次 vs 5.26 亿次） | $419.43 | $210.53 | -49.8% |
| Athena 扫描（1,000 TB） | $5,000.00 | $5,000.00 | 0% |
| **合计** | **$5,472.78** | **$5,237.72** | **-4.3%** |
| 不含 Athena 的合计 | $472.78 | $237.72 | **-49.7%** |

**第一版模型与实测读取粒度的对比**（每月 1,000 个查询）：

| 每次 GET 读取量 | 每个 512 MB 文件的 GET 数 | B 的 GET 费用 | B 的 S3 Tables 侧费用 | 相比 A 的节省（不含 Athena） |
|---|---:|---:|---:|---:|
| 8 MB（第一版模型） | 65 | $53.25 | $80.44 | -83.0% |
| 2 MB（100 GB 实测） | 257 | $210.53 | $237.72 | **-49.7%** |

**一次 compaction 的一次性成本（表 B）**：对象费 $2.10 + 字节费 $5.12 + 新文件 PUT $0.01 + 18 天重叠期的存储 $16.28 和监控费 $15.73，合计 **$39.24**。按每月节省 $235.06 计算，约 **5 天**回本。两张表另外都要付初次写入 1,048,576 次 PUT 的 $5.24。

**敏感性**（B 相对 A 的月节省，不含 Athena，使用实测读取粒度）：

| 每月查询数 | 每个小文件 1 次 GET | 2 次 GET | 3 次 GET |
|---:|---:|---:|---:|
| 100 | $47.05 | $89.00 | $130.94 |
| 1,000 | $235.06 | $654.49 | $1,073.92 |
| 10,000 | $2,115.12 | $6,309.43 | $10,503.73 |

**结论**
1. 只按单价算，compaction 能把 **S3 Tables 侧**费用降低约一半：对象监控费几乎归零（-99.8%），GET 减半，存储费不变。
2. **Athena 按 TB 收费会掩盖这部分节省**：全表扫描两边读的字节数一样，所以总账单只降 4.3%。compaction 不减少扫描量；分区、列裁剪和 sort / z-order compaction 才会减少。
3. 所以在 Athena 上做 compaction，主要收益在**延迟和稳定性**：100 万个文件就意味着 100 万个 split 要规划和打开，还容易触发请求限流。100 GB 实测中 Athena 全表扫描的 P50 降低了 53%。
4. 如果引擎按时间而不是按字节收费（EMR，或 EC2 上的 DuckDB），$5,000 这一行就没有了，请求侧费用成为账单的主要部分，计算时间本身也会减少。100 GB 实测中 **EMR Serverless 的查询费用降低了 69%**。

**实测与模型的对比。** 100 GB 实测中 Athena 的 GET 只减少了 **34%**（200 个查询从 1,547 万次降到 1,025 万次），小于模型的 -50%。查询组合里除了全表扫描，还有列裁剪和带过滤的查询：它们对每个大文件读的数据块更少，但每个小文件仍然要打开一次。EMR Spark 上 GET 减少了 **91%**，因为 Spark 对每个小文件约 1.5 次 GET，对每个 485 MB 文件约 71 次（每次约 7 MB）。所以 GET 能省多少，很大程度上取决于引擎每次读取的数据量。
