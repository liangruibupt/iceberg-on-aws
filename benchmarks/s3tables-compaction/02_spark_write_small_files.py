"""EMR Serverless Spark job for the compaction benchmark.

  mode=create : create empty tables A and B (so A's compaction can be disabled
                before any data lands -- see 02_run_writer.sh)
  mode=load   : append the SAME deterministic synthetic data as ~1 MB files to both

Catalog: S3 Tables Iceberg REST endpoint with SigV4. Submit with
  --conf spark.jars=/usr/share/aws/iceberg/lib/iceberg-spark3-runtime.jar
Args: <mode> <bucket_arn_a> <bucket_arn_b> <namespace> <table> <data_gb> <rows_per_file> <region>
"""
import sys
from pyspark.sql import SparkSession, functions as F

mode, arn_a, arn_b, ns, tbl, data_gb, rows_per_file, region = sys.argv[1:9]
n_files = int(float(data_gb) * 1024)          # ~1 MB each
n_rows = n_files * int(rows_per_file)

b = SparkSession.builder.appName(f"iceberg-bench-{mode}")
for cat, arn in (("a", arn_a), ("b", arn_b)):
    p = f"spark.sql.catalog.{cat}"
    b = (b.config(p, "org.apache.iceberg.spark.SparkCatalog")
          .config(f"{p}.type", "rest")
          .config(f"{p}.uri", f"https://s3tables.{region}.amazonaws.com/iceberg")
          .config(f"{p}.warehouse", arn)
          .config(f"{p}.rest.sigv4-enabled", "true")
          .config(f"{p}.rest.signing-name", "s3tables")
          .config(f"{p}.rest.signing-region", region))
spark = (b.config("spark.sql.extensions",
                  "org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions")
          .getOrCreate())

SCHEMA = """vendor_id int, pickup_ts timestamp, passenger_count int, trip_distance double,
  pu_location_id int, do_location_id int, payment_type int, fare_amount double,
  tip_amount double, total_amount double, note string"""
PROPS = """'format-version'='2', 'write.target-file-size-bytes'='1048576',
  'write.distribution-mode'='none', 'write.parquet.row-group-size-bytes'='1048576'"""

if mode == "create":
    for cat in ("a", "b"):
        spark.sql(f"CREATE NAMESPACE IF NOT EXISTS {cat}.{ns}")
        spark.sql(f"CREATE TABLE IF NOT EXISTS {cat}.{ns}.{tbl} ({SCHEMA}) USING iceberg TBLPROPERTIES ({PROPS})")
        print(f"[{cat}] created {ns}.{tbl}")
    sys.exit(0)

# Taxi-like rows (close to duckdb-scenarios-explorer scenario 09 nyc.trips), fixed seeds.
df = (spark.range(n_rows)
      .select(
          (F.col("id") % 3).cast("int").alias("vendor_id"),
          F.expr("timestamp('2024-01-01') + make_interval(0,0,0,0,0,0, id % 31536000)").alias("pickup_ts"),
          (F.rand(1) * 6).cast("int").alias("passenger_count"),
          F.round(F.rand(2) * 30, 2).alias("trip_distance"),
          (F.rand(3) * 265).cast("int").alias("pu_location_id"),
          (F.rand(4) * 265).cast("int").alias("do_location_id"),
          (F.rand(5) * 5).cast("int").alias("payment_type"),
          F.round(F.rand(6) * 80, 2).alias("fare_amount"),
          F.round(F.rand(7) * 15, 2).alias("tip_amount"),
          F.lit(0.0).alias("total_amount"),
          F.sha2(F.col("id").cast("string"), 256).alias("note"))     # incompressible filler
      .withColumn("total_amount", F.round(F.col("fare_amount") + F.col("tip_amount") + 3.5, 2))
      .repartition(n_files)                                         # one task -> one file
      .cache())
df.count()

for cat in ("a", "b"):
    df.writeTo(f"{cat}.{ns}.{tbl}").append()
    r = spark.sql(f"SELECT count(*) n, avg(file_size_in_bytes) avg_b FROM {cat}.{ns}.{tbl}.files").collect()[0]
    print(f"[{cat}] data files={r.n} avg_bytes={int(r.avg_b)}")
