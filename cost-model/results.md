## Steady-state monthly cost (1 TB, 1,000 full scans/month, us-east-1)

| Item | A: no compaction (1 MB x 1,048,576) | B: compacted (512 MB x 2,048) | B vs A |
|---|---:|---:|---:|
| storage | $27.14 | $27.14 | +0.0% |
| monitoring | $26.21 | $0.05 | -99.8% |
| get_requests | $419.43 | $53.25 | -87.3% |
| athena_scan | $5,000.00 | $5,000.00 | +0.0% |
| **total** | **$5,472.78** | **$5,080.44** | **-7.2%** |
| total excl. Athena scan | $472.78 | $80.44 | -83.0% |

GET requests per month: A 1,048,576,000 vs B 133,120,000

## One-time cost of compacting once (B only)

| Item | Cost |
|---|---:|
| initial_put_small_files | $5.24 |
| compaction_objects | $2.10 |
| compaction_bytes | $5.12 |
| compaction_put_new_files | $0.01 |
| overlap_storage | $16.28 |
| overlap_monitoring | $15.73 |
| **compaction total (excl. initial write, both tables pay it)** | **$39.24** |

Monthly saving excluding Athena: $392.35; payback of one-time compaction cost: 3.0 days

## Sensitivity: monthly saving of B vs A, excluding Athena scan

| queries/month | 1 GET per small file | 2 GETs | 3 GETs |
|---:|---:|---:|---:|
| 100 | $62.78 | $104.72 | $146.67 |
| 1,000 | $392.35 | $811.78 | $1,231.21 |
| 10,000 | $3,687.99 | $7,882.29 | $12,076.60 |
