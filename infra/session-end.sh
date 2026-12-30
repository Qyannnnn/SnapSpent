#!/bin/bash
# End of a work session: scale the ASG to 0, stop RDS, delete the NAT gateway
# and release its Elastic IP, so nothing is billed by the hour overnight.
# The ALB, S3 bucket, security groups and alarms stay.
# Run in the Learner Lab terminal: bash infra/session-end.sh
set -euo pipefail
export AWS_DEFAULT_REGION=us-east-1
NAT_NAME=expense-nat-public1-us-east-1a

aws autoscaling update-auto-scaling-group --auto-scaling-group-name expense-asg \
  --min-size 0 --desired-capacity 0
echo "ASG scaled to 0."

aws rds stop-db-instance --db-instance-identifier expense-db >/dev/null 2>&1 \
  && echo "RDS stopping (it restarts by itself after 7 days)." || echo "RDS already stopped."

NAT=$(aws ec2 describe-nat-gateways \
  --filter Name=tag:Name,Values=$NAT_NAME Name=state,Values=pending,available \
  --query 'NatGateways[0].NatGatewayId' --output text)
if [ "$NAT" = "None" ]; then
  echo "No NAT gateway to delete."
  exit 0
fi
ALLOC=$(aws ec2 describe-nat-gateways --nat-gateway-ids "$NAT" \
  --query 'NatGateways[0].NatGatewayAddresses[0].AllocationId' --output text)
aws ec2 delete-nat-gateway --nat-gateway-id "$NAT" >/dev/null
echo "Deleting NAT gateway $NAT..."
until [ "$(aws ec2 describe-nat-gateways --nat-gateway-ids "$NAT" --query 'NatGateways[0].State' --output text)" = "deleted" ]; do
  sleep 15
done
aws ec2 release-address --allocation-id "$ALLOC"
echo "NAT gateway deleted and Elastic IP released. Remember to click End Lab."
