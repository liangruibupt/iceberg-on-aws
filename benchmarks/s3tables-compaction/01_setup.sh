#!/usr/bin/env bash
# Create two table buckets (A: compaction off, B: default on), the namespace,
# enable per-bucket request metrics, and tag the buckets for cost allocation.
# Tables themselves are created by the Spark writer (02); 02b disables A's compaction.
set -euo pipefail
cd "$(dirname "$0")"
source config.env; [ -f config.local.env ] && source config.local.env

for B in "$BUCKET_A" "$BUCKET_B"; do
  arn=$(aws s3tables create-table-bucket --region "$REGION" --name "$B" \
          --query arn --output text 2>/dev/null) || \
  arn=$(aws s3tables list-table-buckets --region "$REGION" --prefix "$B" \
          --query 'tableBuckets[0].arn' --output text)
  echo "$B -> $arn"
  aws s3tables create-namespace --region "$REGION" --table-bucket-arn "$arn" \
      --namespace "$NAMESPACE" >/dev/null 2>&1 || true
  # Request metrics are billed as CloudWatch custom metrics; 1-minute granularity.
  aws s3tables put-table-bucket-metrics-configuration --region "$REGION" --table-bucket-arn "$arn"
  arm=$([ "$B" = "$BUCKET_A" ] && echo A || echo B)
  aws s3tables tag-resource --region "$REGION" --resource-arn "$arn" \
      --tags "bench=s3tables-compaction,arm=$arm" || true
done

cat <<EOF

Next (manual, once per account/Region):
  1. S3 console -> Table buckets -> "Enable integration" with AWS analytics services,
     so Athena sees the catalog "s3tablescatalog/<bucket>".
  2. Billing console -> Cost allocation tags -> activate "bench" and "arm"
     (takes up to 24 h to appear in Cost Explorer).
EOF
