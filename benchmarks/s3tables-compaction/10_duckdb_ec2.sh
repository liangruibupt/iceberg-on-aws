#!/usr/bin/env bash
# Run 05_duckdb_query.py on a dedicated EC2 instance sized to match EMR's executors
# (default c7gn.16xlarge: 64 vCPU Graviton3E, 128 GiB, 200 Gbps). The instance runs
# the benchmark from user-data, uploads results to S3 and terminates itself; no SSH
# or SSM is used. A hard shutdown after DUCKDB_MAX_HOURS (default 6) caps the cost.
#
#   ./10_duckdb_ec2.sh launch      # create role/profile if missing, upload code, start instance
#   ./10_duckdb_ec2.sh wait        # wait for DONE marker, download results into results/
set -euo pipefail
cd "$(dirname "$0")"
source config.env; [ -f config.local.env ] && source config.local.env
TYPE=${DUCKDB_INSTANCE_TYPE:-c7gn.16xlarge}
MAXH=${DUCKDB_MAX_HOURS:-6}
ROLE=iceberg-bench-duckdb-ec2
BKT=$(echo "$CODE_S3" | cut -d/ -f3)
# Each run writes under its own prefix, so old outputs never have to be deleted.
DUCKDB_RUN=${DUCKDB_RUN:-$(date -u +%Y%m%dT%H%M%S)}
[ -f .duckdb_run ] && [ "${1:-}" = wait ] && DUCKDB_RUN=$(cat .duckdb_run)
PREFIX="s3://$BKT/fair/duckdb/$DUCKDB_RUN"
ACCT=$(aws sts get-caller-identity --query Account --output text)

role() {
  if ! aws iam get-role --role-name $ROLE >/dev/null 2>&1; then
    aws iam create-role --role-name $ROLE --assume-role-policy-document \
      '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ec2.amazonaws.com"},"Action":"sts:AssumeRole"}]}' >/dev/null
    aws iam put-role-policy --role-name $ROLE --policy-name iceberg-bench --policy-document "{
      \"Version\":\"2012-10-17\",\"Statement\":[
       {\"Effect\":\"Allow\",\"Action\":\"s3tables:*\",\"Resource\":[\"arn:aws:s3tables:$REGION:$ACCT:bucket/iceberg-bench-*\",\"arn:aws:s3tables:$REGION:$ACCT:bucket/iceberg-bench-*/table/*\"]},
       {\"Effect\":\"Allow\",\"Action\":\"s3tables:ListTableBuckets\",\"Resource\":\"*\"},
       {\"Effect\":\"Allow\",\"Action\":[\"s3:GetObject\",\"s3:PutObject\",\"s3:ListBucket\"],\"Resource\":[\"arn:aws:s3:::$BKT\",\"arn:aws:s3:::$BKT/*\"]}]}"
    aws iam create-instance-profile --instance-profile-name $ROLE >/dev/null
    aws iam add-role-to-instance-profile --instance-profile-name $ROLE --role-name $ROLE
    sleep 15   # instance profile propagation
  fi
}

launch() {
  role
  for f in common.py 05_duckdb_query.py queries.sql config.env config.local.env; do
    aws s3 cp "$f" "$PREFIX/code/$f" --quiet
  done
  echo "$DUCKDB_RUN" > .duckdb_run
  cat > /tmp/iceberg-bench-userdata.sh <<EOF
#!/bin/bash
exec > /var/log/iceberg-bench.log 2>&1
set -x
shutdown -h +$((MAXH * 60))
export AWS_REGION=$REGION AWS_DEFAULT_REGION=$REGION HOME=/root
dnf install -y python3.11 python3.11-pip   # AL2023's default python3.9 has no duckdb 2.x wheel
mkdir -p /opt/bench && cd /opt/bench
aws s3 cp --recursive $PREFIX/code/ .
python3.11 -m venv v && v/bin/pip install -q duckdb==2.0.1 boto3 && v/bin/python -c 'import duckdb; print(duckdb.__version__)'
nproc; free -g
CONCURRENCY=1 ROUNDS=21 DUCKDB_MEMORY_LIMIT=100GB v/bin/python -u 05_duckdb_query.py > c1.log 2>&1
for f in results/duckdb_*.json; do mv "\$f" "results/fair_duckdb_c1_\$(basename \$f)"; done
aws s3 cp --recursive results $PREFIX/out/results/; aws s3 cp c1.log $PREFIX/out/
CONCURRENCY=10 ROUNDS=1 DUCKDB_MEMORY_LIMIT=100GB v/bin/python -u 05_duckdb_query.py > c10.log 2>&1
for f in results/duckdb_*.json; do mv "\$f" "results/fair_duckdb_c10_\$(basename \$f)"; done
aws s3 cp --recursive results $PREFIX/out/results/; aws s3 cp c10.log $PREFIX/out/
aws s3 cp /var/log/iceberg-bench.log $PREFIX/out/
echo done | aws s3 cp - $PREFIX/out/DONE
shutdown -h now
EOF
  AMI=$(aws ssm get-parameter --region "$REGION" --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64 --query Parameter.Value --output text)
  aws ec2 run-instances --region "$REGION" --image-id "$AMI" --instance-type "$TYPE" \
    --iam-instance-profile Name=$ROLE --instance-initiated-shutdown-behavior terminate \
    --user-data file:///tmp/iceberg-bench-userdata.sh \
    --metadata-options HttpTokens=required \
    --block-device-mappings 'DeviceName=/dev/xvda,Ebs={VolumeSize=30,VolumeType=gp3,DeleteOnTermination=true}' \
    --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=iceberg-bench-duckdb},{Key=bench,Value=s3tables-compaction}]" \
    --query 'Instances[0].InstanceId' --output text | tee .duckdb_instance_id
}

wait_done() {
  until aws s3 ls "$PREFIX/out/DONE" >/dev/null 2>&1; do
    st=$(aws ec2 describe-instances --region "$REGION" --instance-ids "$(cat .duckdb_instance_id)" \
          --query 'Reservations[0].Instances[0].State.Name' --output text 2>/dev/null || echo unknown)
    echo "$(date -u +%H:%M) instance $st"
    case $st in terminated|shutting-down) aws s3 ls "$PREFIX/out/DONE" >/dev/null 2>&1 || { echo "instance ended without DONE"; aws s3 cp "$PREFIX/out/" results/fair_duckdb_partial/ --recursive || true; exit 1; };; esac
    sleep 120
  done
  mkdir -p results
  aws s3 cp --recursive "$PREFIX/out/results/" results/ --quiet || true
  ls results/fair_duckdb_c1_*.json results/fair_duckdb_c10_*.json >/dev/null 2>&1 || { echo "DONE but no DuckDB result files; see $PREFIX/out/iceberg-bench.log"; exit 1; }
  aws s3 cp "$PREFIX/out/c1.log" results/fair_duckdb_c1.log --quiet
  aws s3 cp "$PREFIX/out/c10.log" results/fair_duckdb_c10.log --quiet
  ls results | grep fair_duckdb
}

case "${1:-}" in launch) launch;; wait) wait_done;; *) echo "usage: $0 launch|wait"; exit 2;; esac
