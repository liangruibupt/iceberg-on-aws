# Compaction off vs. on: price-based cost model / 关闭与开启 compaction 的成本模型

Script: [`cost-model/s3tables_compaction_model.py`](../cost-model/s3tables_compaction_model.py) (stdlib only). Raw output: [`cost-model/results.md`](../cost-model/results.md).

## English

**Scenario.** 1 TB of data written as 1 MB files (1,048,576 objects). Compaction rewrites it into 512 MB files (2,048 objects). 1,000 full-table scans per month on Athena. us-east-1 prices from [01](01-s3-tables-cost-components.md).

**Assumptions about requests** (the only inputs that are not list prices):
- A 1 MB Parquet file is read with **1 GET**: Trino, which Athena engine v3 is based on, reads files under `parquet.small-file-threshold` (default 3 MB) in one request.
- A 512 MB file is read with **1 footer GET + one GET per ~8 MB range** (Trino `parquet.max-buffer-size` default 8 MB), so 65 GETs per file for a scan of all columns.
- After compaction the old 1 MB files stay billable for up to **18 days**: 5 days of snapshot retention, then 3 + 10 days of unreferenced file removal (defaults).
- Iceberg manifest and metadata reads are ignored; both tables pay them.

**Steady state per month**

| Item | A: no compaction | B: compacted | Change |
|---|---:|---:|---:|
| Storage | $27.14 | $27.14 | 0% |
| Object monitoring | $26.21 | $0.05 | -99.8% |
| GET requests (1.05 B vs 133 M) | $419.43 | $53.25 | -87.3% |
| Athena scan (1,000 TB) | $5,000.00 | $5,000.00 | 0% |
| **Total** | **$5,472.78** | **$5,080.44** | **-7.2%** |
| Total excluding Athena | $472.78 | $80.44 | **-83.0%** |

**One-time cost of one compaction pass (table B)**: $2.10 for objects + $5.12 for bytes + $0.01 for new PUTs + $16.28 storage and $15.73 monitoring for the 18-day overlap = **$39.24**. It pays back in about **3 days** of query traffic. Both tables also pay $5.24 for the initial 1,048,576 PUTs.

**Sensitivity** (monthly saving of B over A, excluding Athena):

| queries/month | 1 GET per small file | 2 GETs | 3 GETs |
|---:|---:|---:|---:|
| 100 | $62.78 | $104.72 | $146.67 |
| 1,000 | $392.35 | $811.78 | $1,231.21 |
| 10,000 | $3,687.99 | $7,882.29 | $12,076.60 |

**What the model says**
1. On a pure price basis compaction cuts the **storage-side** bill by about 83%. Almost all of the saving comes from GET requests and object monitoring, not storage.
2. **Athena's per-TB price hides that saving**: a full scan reads the same bytes either way, so the total bill falls by only 7%. Compaction does not reduce bytes scanned. Partitioning, column pruning and sort / z-order compaction do.
3. The case for compaction on Athena is therefore mostly **latency and reliability** (1 M files means 1 M splits to plan and open, and request-rate throttling). The live test in [`benchmarks/s3tables-compaction`](../benchmarks/s3tables-compaction/) measures those.
4. If the engine is billed by time instead of bytes (EMR, or DuckDB on EC2), the $5,000 line disappears. The request-side lines then make up most of the bill, and compaction's share of the saving grows accordingly.

## 中文

**场景**：1 TB 数据以 1 MB 文件写入（1,048,576 个对象）；compaction 合并成 512 MB 文件（2,048 个对象）；每月在 Athena 上跑 1,000 次全表扫描。单价见 [01](01-s3-tables-cost-components.md)（us-east-1）。

**请求次数的假设**（模型里唯一不是官方单价的输入）：
- 1 MB 的 Parquet 文件按 **1 次 GET** 读完：Athena 引擎 v3 基于 Trino，Trino 对小于 `parquet.small-file-threshold`（默认 3 MB）的文件一次读完。
- 512 MB 文件按 **1 次 footer GET + 每约 8 MB 一次分段 GET** 计（Trino `parquet.max-buffer-size` 默认 8 MB），全列扫描时每个文件 65 次 GET。
- compaction 之后，旧的 1 MB 文件最多还要计费 **18 天**：快照保留 5 天，之后未引用文件清理再要 3 + 10 天（均为默认值）。
- Iceberg manifest 和 metadata 的读取忽略不计，两张表都要付这部分。

**稳态月成本**

| 项目 | A：关闭 compaction | B：已 compaction | 变化 |
|---|---:|---:|---:|
| 存储 | $27.14 | $27.14 | 0% |
| 对象监控费 | $26.21 | $0.05 | -99.8% |
| GET 请求（10.5 亿次 vs 1.33 亿次） | $419.43 | $53.25 | -87.3% |
| Athena 扫描（1,000 TB） | $5,000.00 | $5,000.00 | 0% |
| **合计** | **$5,472.78** | **$5,080.44** | **-7.2%** |
| 不含 Athena 的合计 | $472.78 | $80.44 | **-83.0%** |

**一次 compaction 的一次性成本（表 B）**：对象费 $2.10 + 字节费 $5.12 + 新文件 PUT $0.01 + 18 天重叠期的存储 $16.28 和监控费 $15.73，合计 **$39.24**。按上面的查询量，约 **3 天**回本。两张表另外都要付初次写入 1,048,576 次 PUT 的 $5.24。

**敏感性**（B 相对 A 的月节省，不含 Athena）：见上方英文表格，数字相同。

**结论**
1. 只按单价算，compaction 能把**存储侧**费用降低约 83%，节省几乎全部来自 GET 请求和对象监控费，存储费本身不变。
2. **Athena 按 TB 收费会掩盖这部分节省**：全表扫描两边读的字节数一样，所以总账单只降 7%。compaction 不减少扫描量；分区、列裁剪和 sort / z-order compaction 才会减少。
3. 所以在 Athena 上做 compaction，主要收益在**延迟和稳定性**：100 万个文件就意味着 100 万个 split 要规划和打开，还容易触发请求限流。这部分由 [`benchmarks/s3tables-compaction`](../benchmarks/s3tables-compaction/) 的实测来量化。
4. 如果引擎按时间而不是按字节收费（EMR，或 EC2 上的 DuckDB），$5,000 这一行就没有了，请求侧费用会成为账单的主要部分，compaction 带来的节省占比也随之提高。
