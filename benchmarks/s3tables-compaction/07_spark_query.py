"""EMR Serverless Spark job: run queries.sql against ONE arm (catalog "a" or "b")
for ROUNDS rounds, queries one at a time so each gets the whole cluster.

Catalog is configured on spark-submit by 07_run_emr_queries.sh (GlueCatalog on
s3tablescatalog, same as the writer). Results are printed as one JSON line
prefixed with "QUERY_RESULTS " to driver stdout.

Args: <arm a|b> <namespace> <table> <rounds> <s3 uri of queries.sql>
"""
import json, sys, time
from pyspark.sql import SparkSession

arm, ns, tbl, rounds, qpath = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5]
spark = SparkSession.builder.appName(f"iceberg-bench-query-{arm}").getOrCreate()
sc = spark.sparkContext

text = "\n".join(r.value for r in spark.read.text(qpath).collect())
queries = [l.strip().rstrip(";") for l in text.splitlines() if l.strip() and not l.startswith("--")]
ref = f"{arm}.{ns}.{tbl}"

# Spark SQL spells Trino's timestamp literal the same way; length() works on strings.
runs = []
spark.sql(f"SELECT count(*) FROM {ref}").collect()      # warm-up: JVM, catalog, metadata
for rnd in range(rounds):
    for qi, q in enumerate(queries, 1):
        sql = q.format(t=ref)
        t0 = time.time()
        try:
            spark.sql(sql).collect()
            runs.append({"round": rnd, "query": f"Q{qi}", "ms": (time.time() - t0) * 1000, "ok": True})
        except Exception as e:                       # noqa: BLE001
            runs.append({"round": rnd, "query": f"Q{qi}", "ms": None, "ok": False, "err": str(e)[:300]})
        print(f"round {rnd} {arm} Q{qi} {runs[-1]['ms']}", flush=True)

files = spark.sql(f"SELECT count(*) n FROM {ref}.files").collect()[0].n
print("QUERY_RESULTS " + json.dumps({
    "arm": arm.upper(), "rounds": rounds, "data_files": files,
    "executors": sc.getConf().get("spark.executor.instances", "?"),
    "executor_cores": sc.getConf().get("spark.executor.cores", "?"),
    "runs": runs}), flush=True)
