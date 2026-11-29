#!/usr/bin/env bash
# 1) Spark "create" job -> empty tables A and B
# 2) disable compaction on A (B keeps the default: enabled, 512 MB target)
# 3) Spark "load" job -> identical ~1 MB files into both
set -euo pipefail
cd "$(dirname "$0")"
source config.env; [ -f config.local.env ] && source config.local.env

arn() { aws s3tables list-table-buckets --region "$REGION" --prefix "$1" --query 'tableBuckets[0].arn' --output text; }
ARN_A=$(arn "$BUCKET_A"); ARN_B=$(arn "$BUCKET_B")

aws s3 cp 02_spark_write_small_files.py "$CODE_S3"
APP=$(aws emr-serverless list-applications --region "$REGION" \
        --query "applications[?name=='$EMR_APP_NAME' && state!='TERMINATED'].id|[0]" --output text)
if [ "$APP" = "None" ]; then
  APP=$(aws emr-serverless create-application --region "$REGION" --name "$EMR_APP_NAME" \
          --type SPARK --release-label "$EMR_RELEASE" \
          --auto-stop-configuration enabled=true,idleTimeoutMinutes=5 --query applicationId --output text)
fi

run() {  # $1 = mode
  local id
  id=$(aws emr-serverless start-job-run --region "$REGION" --application-id "$APP" \
        --execution-role-arn "$EMR_EXEC_ROLE_ARN" --name "iceberg-bench-$1" \
        --job-driver "{\"sparkSubmit\":{\"entryPoint\":\"${CODE_S3}02_spark_write_small_files.py\",
          \"entryPointArguments\":[\"$1\",\"$ARN_A\",\"$ARN_B\",\"$NAMESPACE\",\"$TABLE\",\"$DATA_GB\",\"$ROWS_PER_FILE\",\"$REGION\"],
          \"sparkSubmitParameters\":\"--conf spark.jars=/usr/share/aws/iceberg/lib/iceberg-spark3-runtime.jar --conf spark.executor.instances=8\"}}" \
        --query jobRunId --output text)
  echo "job $1: $id"
  while :; do
    s=$(aws emr-serverless get-job-run --region "$REGION" --application-id "$APP" --job-run-id "$id" --query jobRun.state --output text)
    case $s in SUCCESS) echo "job $1 SUCCESS"; return 0;; FAILED|CANCELLED) echo "job $1 $s"; return 1;; esac
    sleep 30
  done
}

run create
aws s3tables put-table-maintenance-configuration --region "$REGION" \
  --table-bucket-arn "$ARN_A" --namespace "$NAMESPACE" --name "$TABLE" \
  --type icebergCompaction --value '{"status":"disabled"}'
echo "A compaction:"; aws s3tables get-table-maintenance-configuration --region "$REGION" \
  --table-bucket-arn "$ARN_A" --namespace "$NAMESPACE" --name "$TABLE" --query 'configuration.icebergCompaction'
date -u +%FT%TZ > .load_started_at
run load
