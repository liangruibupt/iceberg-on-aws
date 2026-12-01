## Steady-state monthly cost (1 TB, 1,000 full scans/month, us-east-1)

| Item | A: no compaction (1 MB x 1,048,576) | B: compacted (512 MB x 2,048) | B vs A |
|---|---:|---:|---:|
| storage | $27.14 | $27.14 | +0.0% |
| monitoring | $26.21 | $0.05 | -99.8% |
| get_requests | $419.43 | $210.53 | -49.8% |
| athena_scan | $5,000.00 | $5,000.00 | +0.0% |
| **total** | **$5,472.78** | **$5,237.72** | **-4.3%** |
| total excl. Athena scan | $472.78 | $237.72 | -49.7% |

GET requests per month: A 1,048,576,000 vs B 526,336,000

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

Monthly saving excluding Athena: $235.06; payback of one-time compaction cost: 5.0 days

## Sensitivity: monthly saving of B vs A, excluding Athena scan

| queries/month | 1 GET per small file | 2 GETs | 3 GETs |
|---:|---:|---:|---:|
| 100 | $47.05 | $89.00 | $130.94 |
| 1,000 | $235.06 | $654.49 | $1,073.92 |
| 10,000 | $2,115.12 | $6,309.43 | $10,503.73 |

## Old assumption vs measured: GETs per 512 MB file, 1,000 queries/month

| Read size per GET | GETs per large file | B GET cost | B S3 Tables side | Saving vs A (excl. Athena) |
|---|---:|---:|---:|---:|
| 8 MB (first model) | 65 | $53.25 | $80.44 | -83.0% |
| 2 MB (measured, 100 GB run) | 257 | $210.53 | $237.72 | -49.7% |
