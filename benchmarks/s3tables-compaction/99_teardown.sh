#!/usr/bin/env bash
# Delete the benchmark tables, namespaces and table buckets, and stop the EMR app.
# Destructive: run it yourself after copying the results you need.
set -euo pipefail
cd "$(dirname "$0")"
source config.env; [ -f config.local.env ] && source config.local.env
for B in "$BUCKET_A" "$BUCKET_B"; do
  arn=$(aws s3tables list-table-buckets --region "$REGION" --prefix "$B" --query 'tableBuckets[0].arn' --output text)
  [ "$arn" = "None" ] && continue
  aws s3tables delete-table --region "$REGION" --table-bucket-arn "$arn" --namespace "$NAMESPACE" --name "$TABLE" || true
  aws s3tables delete-namespace --region "$REGION" --table-bucket-arn "$arn" --namespace "$NAMESPACE" || true
  aws s3tables delete-table-bucket-metrics-configuration --region "$REGION" --table-bucket-arn "$arn" || true
  aws s3tables delete-table-bucket --region "$REGION" --table-bucket-arn "$arn"
  echo "deleted $B"
done
APP=$(aws emr-serverless list-applications --region "$REGION" --query "applications[?name=='$EMR_APP_NAME'].id|[0]" --output text)
[ "$APP" != "None" ] && aws emr-serverless stop-application --region "$REGION" --application-id "$APP" && \
  echo "stopped EMR Serverless app $APP (delete it with: aws emr-serverless delete-application --application-id $APP)"
