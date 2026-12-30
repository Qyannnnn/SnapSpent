#!/bin/bash
# Creates the two RDS alarms once expense-db exists.
# Run in the Learner Lab terminal or CloudShell: bash infra/create-rds-alarms.sh
set -euo pipefail
export AWS_DEFAULT_REGION=us-east-1
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
TOPIC=arn:aws:sns:us-east-1:${ACCOUNT}:expense-alerts
DB=expense-db

aws cloudwatch put-metric-alarm \
  --alarm-name expense-rds-cpu \
  --alarm-description "RDS CPU above 80% for 5 minutes" \
  --namespace AWS/RDS --metric-name CPUUtilization \
  --dimensions Name=DBInstanceIdentifier,Value=$DB \
  --statistic Average --period 300 --evaluation-periods 1 \
  --threshold 80 --comparison-operator GreaterThanThreshold \
  --alarm-actions "$TOPIC"

aws cloudwatch put-metric-alarm \
  --alarm-name expense-rds-storage \
  --alarm-description "RDS free storage below 2 GB" \
  --namespace AWS/RDS --metric-name FreeStorageSpace \
  --dimensions Name=DBInstanceIdentifier,Value=$DB \
  --statistic Minimum --period 300 --evaluation-periods 1 \
  --threshold 2147483648 --comparison-operator LessThanThreshold \
  --alarm-actions "$TOPIC"

aws cloudwatch describe-alarms --alarm-name-prefix expense-rds \
  --query 'MetricAlarms[].[AlarmName,StateValue]' --output table
