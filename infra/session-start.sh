#!/bin/bash
# Start of a work session: start RDS, recreate the NAT gateway, point the app
# route tables at it, and bring the ASG back to 2 instances.
# Run in the Learner Lab terminal: bash infra/session-start.sh
set -euo pipefail
export AWS_DEFAULT_REGION=us-east-1
PUBLIC_1A=subnet-0549fd57223bfa3d2
NAT_NAME=expense-nat-public1-us-east-1a

echo "Starting RDS (ignored if already running)..."
aws rds start-db-instance --db-instance-identifier expense-db >/dev/null 2>&1 || true

EXISTING=$(aws ec2 describe-nat-gateways \
  --filter Name=tag:Name,Values=$NAT_NAME Name=state,Values=pending,available \
  --query 'NatGateways[0].NatGatewayId' --output text)
if [ "$EXISTING" != "None" ]; then
  NAT=$EXISTING
  echo "NAT gateway already exists: $NAT"
else
  ALLOC=$(aws ec2 allocate-address --domain vpc \
    --tag-specifications 'ResourceType=elastic-ip,Tags=[{Key=Name,Value=expense-eip-us-east-1a}]' \
    --query AllocationId --output text)
  NAT=$(aws ec2 create-nat-gateway --subnet-id $PUBLIC_1A --allocation-id "$ALLOC" \
    --tag-specifications "ResourceType=natgateway,Tags=[{Key=Name,Value=$NAT_NAME}]" \
    --query NatGateway.NatGatewayId --output text)
  echo "Creating NAT gateway $NAT (about 2 minutes)..."
fi
aws ec2 wait nat-gateway-available --nat-gateway-ids "$NAT"

for RT_NAME in expense-rtb-private1-us-east-1a expense-rtb-private2-us-east-1b; do
  RTB=$(aws ec2 describe-route-tables --filters Name=tag:Name,Values=$RT_NAME \
    --query 'RouteTables[0].RouteTableId' --output text)
  aws ec2 replace-route --route-table-id "$RTB" --destination-cidr-block 0.0.0.0/0 --nat-gateway-id "$NAT" 2>/dev/null \
    || aws ec2 create-route --route-table-id "$RTB" --destination-cidr-block 0.0.0.0/0 --nat-gateway-id "$NAT" >/dev/null
  echo "$RT_NAME: 0.0.0.0/0 -> $NAT"
done

echo "Waiting for RDS to be available..."
aws rds wait db-instance-available --db-instance-identifier expense-db

aws autoscaling update-auto-scaling-group --auto-scaling-group-name expense-asg \
  --min-size 2 --desired-capacity 2 --max-size 4
echo "Done. ASG set to 2/2/4. Check the target group in about 3 minutes."
