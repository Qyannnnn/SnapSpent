#!/usr/bin/env bash
# Test T6: prove the RDS backup works by restoring it and comparing row counts.
# Run ON THE BUILDER INSTANCE (or any instance in expense-app-sg with the AWS CLI),
# because only expense-app-sg may reach port 3306.
#
#   bash backup/rds_restore_test.sh            # snapshot -> restore -> compare -> delete restore
#   KEEP_RESTORE=1 bash backup/rds_restore_test.sh   # keep the restored instance to inspect it
#
# Steps: 1) manual snapshot of expense-db  2) restore it to expense-db-restore-test with the
# same subnet group, security group and class  3) count rows in every table on both
# databases  4) delete the restored instance (the manual snapshot is kept for the demo).
# The restored instance runs for about 15 to 25 minutes, costing roughly USD 0.01.
set -euo pipefail

REGION="${AWS_REGION:-us-east-1}"
SRC="${DB_ID:-expense-db}"
DST="${SRC}-restore-test"
SNAP="${SRC}-manual-$(date +%Y%m%d-%H%M)"
CA="${DB_SSL_CA:-/opt/snapspent/certs/rds-global-bundle.pem}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG="restore_test_$(date +%Y%m%d_%H%M%S).log"
exec > >(tee -a "$LOG") 2>&1
ts() { date +%H:%M:%S; }

read -r -s -p "RDS admin password: " ADMIN_PW; echo
export MYSQL_PWD="$ADMIN_PW"
info=$(aws rds describe-db-instances --region "$REGION" --db-instance-identifier "$SRC" \
    --query 'DBInstances[0].[Endpoint.Address,DBSubnetGroup.DBSubnetGroupName,VpcSecurityGroups[0].VpcSecurityGroupId,DBInstanceClass,DBName]' \
    --output text)
read -r SRC_HOST SUBNETS SG CLASS DB_NAME <<<"$info"
counts() { mysql --host="$1" --user=admin --ssl-mode=VERIFY_IDENTITY --ssl-ca="$CA" -N "$DB_NAME" < "$HERE/db/row_counts.sql"; }

echo "$(ts) Source $SRC ($SRC_HOST), class $CLASS, subnet group $SUBNETS, SG $SG"
echo "$(ts) Row counts on source:"; counts "$SRC_HOST" | tee /tmp/src_counts.txt

echo "$(ts) 1/4 Creating manual snapshot $SNAP"
aws rds create-db-snapshot --region "$REGION" --db-instance-identifier "$SRC" --db-snapshot-identifier "$SNAP" >/dev/null
aws rds wait db-snapshot-available --region "$REGION" --db-snapshot-identifier "$SNAP"
echo "$(ts) Snapshot available"

echo "$(ts) 2/4 Restoring to $DST"
start=$(date +%s)
aws rds restore-db-instance-from-db-snapshot --region "$REGION" \
    --db-instance-identifier "$DST" --db-snapshot-identifier "$SNAP" \
    --db-instance-class "$CLASS" --db-subnet-group-name "$SUBNETS" --vpc-security-group-ids "$SG" \
    --no-multi-az --no-publicly-accessible \
    --engine-lifecycle-support open-source-rds-extended-support-disabled \
    --backup-retention-period 0 --tags Key=Project,Value=SnapSpend Key=Purpose,Value=restore-test >/dev/null
aws rds wait db-instance-available --region "$REGION" --db-instance-identifier "$DST"
DST_HOST=$(aws rds describe-db-instances --region "$REGION" --db-instance-identifier "$DST" \
    --query 'DBInstances[0].Endpoint.Address' --output text)
echo "$(ts) Restored in $(( ($(date +%s) - start) / 60 )) min: $DST_HOST"

echo "$(ts) 3/4 Row counts on restored copy:"; counts "$DST_HOST" | tee /tmp/dst_counts.txt
if diff -u /tmp/src_counts.txt /tmp/dst_counts.txt; then
    echo "$(ts) PASS: every table has the same row count"
    result=0
else
    echo "$(ts) FAIL: row counts differ (data written after the snapshot also shows here)"
    result=1
fi

if [[ "${KEEP_RESTORE:-0}" != 1 ]]; then
    echo "$(ts) 4/4 Deleting $DST (snapshot $SNAP is kept)"
    aws rds delete-db-instance --region "$REGION" --db-instance-identifier "$DST" \
        --skip-final-snapshot --delete-automated-backups >/dev/null
fi
unset MYSQL_PWD
echo "$(ts) Log saved to $LOG"
exit $result
