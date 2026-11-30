"""EMR Serverless Spark job: run queries.sql against ONE arm (catalog "a" or "b").

Each round runs every query CONCURRENCY times in parallel (threads in the driver,
Spark FAIR scheduler), the same pattern as 04_athena_loadtest.py. CONCURRENCY=1
runs queries one at a time, so each gets the whole cluster.

Catalog is configured on spark-submit by 07_run_emr_queries.sh (GlueCatalog on
s3tablescatalog, same as the writer). Results are printed as one JSON line
prefixed with "QUERY_RESULTS " to driver stdout.

Args: <arm a|b> <namespace> <table> <rounds> <s3 uri of queries.sql> [concurrency=1]
"""
import concurrent.futures as cf, json, sys, time
from pyspark.sql import SparkSession

arm, ns, tbl, rounds, qpath = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5]
conc = int(sys.argv[6]) if len(sys.argv) > 6 else 1
spark = SparkSession.builder.appName(f"iceberg-bench-query-{arm}").getOrCreate()
sc = spark.sparkContext

text = "\n".join(r.value for r in spark.read.text(qpath).collect())
queries = [l.strip().rstrip(";") for l in text.splitlines() if l.strip() and not l.startswith("--")]
ref = f"{arm}.{ns}.{tbl}"


def timed(rnd, qi, sql, slot):
    sc.setLocalProperty("spark.scheduler.pool", f"p{slot}")
    t0 = time.time()
    try:
        spark.sql(sql).collect()
        return {"round": rnd, "query": f"Q{qi}", "ms": (time.time() - t0) * 1000, "ok": True}
    except Exception as e:                           # noqa: BLE001
        return {"round": rnd, "query": f"Q{qi}", "ms": None, "ok": False, "err": str(e)[:300]}


runs = []
spark.sql(f"SELECT count(*) FROM {ref}").collect()      # warm-up: JVM, catalog, metadata
for rnd in range(rounds):
    for qi, q in enumerate(queries, 1):
        sql = q.format(t=ref)
        with cf.ThreadPoolExecutor(conc) as ex:
            for f in [ex.submit(timed, rnd, qi, sql, s) for s in range(conc)]:
                runs.append(f.result())
        print(f"round {rnd} {arm} Q{qi} {runs[-1]['ms']}", flush=True)

files = spark.sql(f"SELECT count(*) n FROM {ref}.files").collect()[0].n
print("QUERY_RESULTS " + json.dumps({
    "arm": arm.upper(), "rounds": rounds, "concurrency": conc, "data_files": files,
    "executors": sc.getConf().get("spark.executor.instances", "?"),
    "executor_cores": sc.getConf().get("spark.executor.cores", "?"),
    "runs": runs}), flush=True)
