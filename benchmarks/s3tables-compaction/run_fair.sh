#!/usr/bin/env bash
# Fair cross-engine comparison. Same queries, same tables, same concurrency levels
# (1 and 10), same sample counts (conc 1: 20 measured rounds + 1 warm-up round;
# conc 10: 1 round x 10 = 10 samples), matched compute for EMR and DuckDB
# (64 vCPU each). Engines run one after another so they never share the table
# buckets' request rate. Each stage leaves a marker in fair_state/ and is skipped
# on rerun, so the script can be restarted after an interruption.
set -uo pipefail
cd "$(dirname "$0")"
PY=../../.venv/bin/python
mkdir -p fair_state results
mark() { touch "fair_state/$1"; echo "$(date -u +%FT%TZ) stage $1 done"; }
done_() { [ -f "fair_state/$1" ]; }

# 0. let the earlier 20-round EMR run (128 vCPU) finish first
if ! done_ 0_emr20; then
  until ls results/emr_query_b_20261130T*[0-9].json >/dev/null 2>&1; do sleep 60; done
  mark 0_emr20
fi

athena() {  # $1 conc  $2 rounds  $3 label
  CONCURRENCY=$1 ROUNDS=$2 $PY -u 04_athena_loadtest.py > "results/$3.log" 2>&1 || return 1
  f=$(grep -o 'results/athena_[0-9T]*.json' "results/$3.log" | tail -1)
  mv "$f" "results/$3_$(basename "$f")"
}
done_ 1_athena_c1  || { athena 1 21 fair_athena_c1  && mark 1_athena_c1  || exit 1; }
done_ 2_athena_c10 || { athena 10 1 fair_athena_c10 && mark 2_athena_c10 || exit 1; }

if ! done_ 3_duckdb; then
  [ -f .duckdb_instance_id ] || ./10_duckdb_ec2.sh launch
  ./10_duckdb_ec2.sh wait && mark 3_duckdb || exit 1
fi

done_ 4_emr_c1  || { EMR_EXECUTORS=16 EMR_QUERY_ROUNDS=21 EMR_QUERY_CONCURRENCY=1  RUN_LABEL=fair_emr_c1  ./07_run_emr_queries.sh && mark 4_emr_c1  || exit 1; }
done_ 5_emr_c10 || { EMR_EXECUTORS=16 EMR_QUERY_ROUNDS=1  EMR_QUERY_CONCURRENCY=10 RUN_LABEL=fair_emr_c10 ./07_run_emr_queries.sh && mark 5_emr_c10 || exit 1; }
echo "ALL STAGES DONE"
