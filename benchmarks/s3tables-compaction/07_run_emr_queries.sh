#!/usr/bin/env bash
# Run the query set on EMR Serverless Spark, one job per arm (A then B), so each
# arm's billed vCPU-hours come from its own job. Saves per-job JSON under results/.
# Env overrides: EMR_QUERY_ROUNDS (default 5), EMR_EXECUTORS (default 32),
# EMR_QUERY_CONCURRENCY (default 1), RUN_LABEL (prefix for the result files).
set -euo pipefail
cd "$(dirname "$0")"
source config.env; [ -f config.local.env ] && source config.local.env
ROUNDS=${EMR_QUERY_ROUNDS:-5}
CONC=${EMR_QUERY_CONCURRENCY:-1}
LABEL=${RUN_LABEL:-emr_query}

arn() { aws s3tables list-table-buckets --region "$REGION" --prefix "$1" --query 'tableBuckets[0].arn' --output text; }
ACCT=$(arn "$BUCKET_A" | cut -d: -f5)
APP=$(aws emr-serverless list-applications --region "$REGION" \
        --query "applications[?name=='$EMR_APP_NAME' && state!='TERMINATED'].id|[0]" --output text)
aws s3 cp 07_spark_query.py "$CODE_S3" --quiet
aws s3 cp queries.sql "$CODE_S3" --quiet
mkdir -p results
TS=$(date -u +%Y%m%dT%H%M%S)
echo "TS=$TS label=$LABEL rounds=$ROUNDS concurrency=$CONC executors=${EMR_EXECUTORS:-32}"

for arm in a b; do
  bkt=$([ $arm = a ] && echo "$BUCKET_A" || echo "$BUCKET_B")
  p="--conf spark.sql.catalog.$arm"
  CONF="--conf spark.jars=/usr/share/aws/iceberg/lib/iceberg-spark3-runtime.jar"
  CONF+=" $p=org.apache.iceberg.spark.SparkCatalog $p.catalog-impl=org.apache.iceberg.aws.glue.GlueCatalog"
  CONF+=" $p.glue.id=$ACCT:s3tablescatalog/$bkt $p.io-impl=org.apache.iceberg.aws.s3.S3FileIO"
  CONF+=" $p.warehouse=${CODE_S3}unused-warehouse/ $p.cache-enabled=false"
  CONF+=" --conf spark.sql.extensions=org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions"
  CONF+=" --conf spark.executor.instances=${EMR_EXECUTORS:-32} --conf spark.dynamicAllocation.enabled=false --conf spark.scheduler.mode=FAIR"
  start=$(date -u +%FT%TZ)
  id=$(aws emr-serverless start-job-run --region "$REGION" --application-id "$APP" \
        --execution-role-arn "$EMR_EXEC_ROLE_ARN" --name "iceberg-bench-query-$arm" \
        --job-driver "{\"sparkSubmit\":{\"entryPoint\":\"${CODE_S3}07_spark_query.py\",
          \"entryPointArguments\":[\"$arm\",\"$NAMESPACE\",\"$TABLE\",\"$ROUNDS\",\"${CODE_S3}queries.sql\",\"$CONC\"],
          \"sparkSubmitParameters\":\"$CONF\"}}" \
        --configuration-overrides "{\"monitoringConfiguration\":{\"s3MonitoringConfiguration\":{\"logUri\":\"${CODE_S3}logs/\"}}}" \
        --query jobRunId --output text)
  echo "job query-$arm: $id"
  while :; do
    s=$(aws emr-serverless get-job-run --region "$REGION" --application-id "$APP" --job-run-id "$id" --query jobRun.state --output text)
    case $s in SUCCESS|FAILED|CANCELLED) break;; esac
    sleep 30
  done
  end=$(date -u +%FT%TZ)
  echo "job query-$arm $s"
  aws emr-serverless get-job-run --region "$REGION" --application-id "$APP" --job-run-id "$id" \
    --query 'jobRun.{state:state,totalExecutionDurationSeconds:totalExecutionDurationSeconds,billed:billedResourceUtilization,details:stateDetails}' \
    --output json > "results/${LABEL}_${arm}_${TS}_job.json"
  sleep 60   # driver logs land in S3 shortly after the job ends
  key=$(aws s3 ls --recursive "${CODE_S3}logs/applications/$APP/jobs/$id/" | grep 'SPARK_DRIVER/stdout' | awk '{print $4}' | head -1)
  bucket=$(echo "$CODE_S3" | cut -d/ -f3)
  aws s3 cp "s3://$bucket/$key" - | gunzip | grep '^QUERY_RESULTS ' | sed 's/^QUERY_RESULTS //' \
    | python3 -c "import json,sys; d=json.load(sys.stdin); d.update(start='$start', end='$end', job_run_id='$id'); print(json.dumps(d, indent=1))" \
    > "results/${LABEL}_${arm}_${TS}.json"
  [ "$s" = SUCCESS ] || exit 1
done
echo "saved results/${LABEL}_{a,b}_${TS}*.json"
