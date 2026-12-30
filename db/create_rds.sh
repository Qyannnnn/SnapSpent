#!/usr/bin/env bash
# Create the SnapSpend RDS for MySQL instance in the existing VPC (run in AWS CloudShell
# or anywhere the AWS CLI has the Learner Lab credentials).
#
#   bash db/create_rds.sh
#
# Uses the DB subnet group expense-db-subnets and security group expense-db-sg (3306 from
# expense-app-sg only) that were created with the VPC. Settings follow the design document:
# db.t3.micro, 20 GiB gp3 without storage autoscaling, Single-AZ in us-east-1a, encrypted,
# not publicly accessible, automated backups kept for 1 day.
#
# Engine: MySQL 8.4 LTS. RDS MySQL 8.0 left standard support on 31 July 2026, so a new
# 8.0 instance would be billed for RDS Extended Support (per vCPU-hour, more than the
# instance itself). Extended Support is also disabled explicitly below.
set -euo pipefail

REGION="${AWS_REGION:-us-east-1}"
DB_ID="${DB_ID:-expense-db}"
DB_NAME="${DB_NAME:-snapspent}"
SUBNET_GROUP="${SUBNET_GROUP:-expense-db-subnets}"
SG_NAME="${SG_NAME:-expense-db-sg}"

SG_ID=$(aws ec2 describe-security-groups --region "$REGION" \
    --filters "Name=group-name,Values=$SG_NAME" --query 'SecurityGroups[0].GroupId' --output text)
[[ "$SG_ID" == sg-* ]] || { echo "Security group $SG_NAME not found" >&2; exit 1; }

ENGINE_VERSION=$(aws rds describe-db-engine-versions --region "$REGION" --engine mysql \
    --query "DBEngineVersions[?starts_with(EngineVersion, '8.4.')].EngineVersion | [-1]" --output text)
echo "Engine: MySQL $ENGINE_VERSION   Subnet group: $SUBNET_GROUP   Security group: $SG_ID"

read -r -s -p "Choose the RDS admin password (8+ chars, no / @ \" or spaces): " ADMIN_PW; echo
[[ ${#ADMIN_PW} -ge 8 ]] || { echo "Password too short" >&2; exit 1; }

aws rds create-db-instance --region "$REGION" \
    --db-instance-identifier "$DB_ID" \
    --engine mysql --engine-version "$ENGINE_VERSION" \
    --engine-lifecycle-support open-source-rds-extended-support-disabled \
    --db-instance-class db.t3.micro \
    --allocated-storage 20 --storage-type gp3 \
    --master-username admin --master-user-password "$ADMIN_PW" \
    --db-name "$DB_NAME" \
    --db-subnet-group-name "$SUBNET_GROUP" \
    --vpc-security-group-ids "$SG_ID" \
    --availability-zone "${REGION}a" \
    --no-multi-az --no-publicly-accessible \
    --storage-encrypted \
    --backup-retention-period 1 \
    --preferred-backup-window 18:00-18:30 \
    --copy-tags-to-snapshot \
    --no-deletion-protection \
    --tags Key=Project,Value=SnapSpend \
    --query 'DBInstance.DBInstanceStatus' --output text

echo "Waiting for $DB_ID to become available (about 5 to 10 minutes)..."
aws rds wait db-instance-available --region "$REGION" --db-instance-identifier "$DB_ID"
ENDPOINT=$(aws rds describe-db-instances --region "$REGION" --db-instance-identifier "$DB_ID" \
    --query 'DBInstances[0].Endpoint.Address' --output text)
echo
echo "RDS endpoint: $ENDPOINT"
echo "Next: bash deploy/create_ssm_params.sh   (it picks up this endpoint automatically)"
