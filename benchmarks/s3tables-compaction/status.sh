#!/usr/bin/env bash
# One-shot progress report: EMR writer jobs, compaction config/status for A and B.
cd "$(dirname "$0")"
R=us-east-1
APP=$(aws emr-serverless list-applications --region $R --query "applications[?name=='iceberg-bench-writer'].id|[0]" --output text)
echo "## EMR jobs (latest 3)"
aws emr-serverless list-job-runs --region $R --application-id "$APP" --max-results 3 \
  --query 'jobRuns[].[name,state,createdAt,updatedAt]' --output text
for b in iceberg-bench-a-nocompact iceberg-bench-b-compact; do
  arn=$(aws s3tables list-table-buckets --region $R --prefix $b --query 'tableBuckets[0].arn' --output text)
  echo "## $b"
  aws s3tables get-table-maintenance-configuration --region $R --table-bucket-arn "$arn" --namespace bench --name trips \
    --query 'configuration.icebergCompaction.status' --output text 2>&1 | sed 's/^/compaction config: /'
  aws s3tables get-table-maintenance-job-status --region $R --table-bucket-arn "$arn" --namespace bench --name trips \
    --query 'status.icebergCompaction' --output json 2>&1 | tr -d '\n ' ; echo
done
