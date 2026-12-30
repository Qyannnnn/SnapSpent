#!/bin/bash
# Read-only audit of the SnapSpend deployment. Changes nothing.
# Prints every setting the report relies on, so the report can be checked
# against the real account. No secret values are printed (SSM shows names and
# types only; the SNS e-mail is masked).
# Run in CloudShell: bash infra/audit.sh > audit.txt; cat audit.txt
export AWS_DEFAULT_REGION=us-east-1 AWS_PAGER=""
VPC=$(aws ec2 describe-vpcs --filters Name=tag:Name,Values=expense-vpc --query 'Vpcs[0].VpcId' --output text)
h(){ echo; echo "===== $1 ====="; }

h "ACCOUNT"; aws sts get-caller-identity --query Account --output text
h "VPC $VPC"; aws ec2 describe-vpcs --vpc-ids $VPC --query 'Vpcs[0].CidrBlock' --output text
h "SUBNETS"; aws ec2 describe-subnets --filters Name=vpc-id,Values=$VPC --query 'sort_by(Subnets,&CidrBlock)[].[Tags[?Key==`Name`]|[0].Value,SubnetId,CidrBlock,AvailabilityZone,MapPublicIpOnLaunch]' --output table
h "ROUTE TABLES"; for RT in $(aws ec2 describe-route-tables --filters Name=vpc-id,Values=$VPC --query 'RouteTables[].RouteTableId' --output text); do
  echo "-- $(aws ec2 describe-route-tables --route-table-ids $RT --query 'RouteTables[0].Tags[?Key==`Name`]|[0].Value' --output text) ($RT) subnets: $(aws ec2 describe-route-tables --route-table-ids $RT --query 'RouteTables[0].Associations[].SubnetId' --output text)"
  aws ec2 describe-route-tables --route-table-ids $RT --query 'RouteTables[0].Routes[].[DestinationCidrBlock||DestinationPrefixListId,GatewayId||NatGatewayId,State]' --output text; done
h "NAT GATEWAYS"; aws ec2 describe-nat-gateways --filter Name=vpc-id,Values=$VPC --query 'NatGateways[?State!=`deleted`].[NatGatewayId,State,SubnetId,ConnectivityType]' --output table
h "VPC ENDPOINTS"; aws ec2 describe-vpc-endpoints --filters Name=vpc-id,Values=$VPC --query 'VpcEndpoints[].[ServiceName,VpcEndpointType,State,length(RouteTableIds)]' --output table
h "ELASTIC IPS"; aws ec2 describe-addresses --query 'Addresses[].[PublicIp,AllocationId,AssociationId,Tags[?Key==`Name`]|[0].Value]' --output table
h "SECURITY GROUPS"; for SG in $(aws ec2 describe-security-groups --filters Name=vpc-id,Values=$VPC --query 'SecurityGroups[?GroupName!=`default`].GroupId' --output text); do
  N=$(aws ec2 describe-security-groups --group-ids $SG --query 'SecurityGroups[0].GroupName' --output text); echo "-- $N ($SG)"
  echo " inbound:";  aws ec2 describe-security-groups --group-ids $SG --query 'SecurityGroups[0].IpPermissions[].[IpProtocol,FromPort,ToPort,join(`,`,IpRanges[].CidrIp),join(`,`,UserIdGroupPairs[].GroupId)]' --output text | sed 's/[0-9]\{1,3\}\.[0-9]\{1,3\}\.[0-9]\{1,3\}\.[0-9]\{1,3\}\/32/x.x.x.x\/32/g'
  echo " outbound:"; aws ec2 describe-security-groups --group-ids $SG --query 'SecurityGroups[0].IpPermissionsEgress[].[IpProtocol,FromPort,ToPort,join(`,`,IpRanges[].CidrIp),join(`,`,UserIdGroupPairs[].GroupId)]' --output text; done
h "EBS ENCRYPTION BY DEFAULT"; aws ec2 get-ebs-encryption-by-default --output text
h "INSTANCES (not terminated)"; aws ec2 describe-instances --filters Name=instance-state-name,Values=pending,running,stopping,stopped --query 'Reservations[].Instances[].[Tags[?Key==`Name`]|[0].Value,InstanceId,State.Name,InstanceType,Placement.AvailabilityZone,ImageId,PublicIpAddress||`-`,IamInstanceProfile.Arn||`-`,MetadataOptions.HttpTokens]' --output table
h "AMIS OWNED"; aws ec2 describe-images --owners self --query 'Images[].[Name,ImageId,State,CreationDate]' --output table
h "LAUNCH TEMPLATE expense-lt"; aws ec2 describe-launch-templates --launch-template-names expense-lt --query 'LaunchTemplates[0].[DefaultVersionNumber,LatestVersionNumber]' --output text
aws ec2 describe-launch-template-versions --launch-template-name expense-lt --versions '$Latest' --query 'LaunchTemplateVersions[0].[VersionNumber,VersionDescription,LaunchTemplateData.ImageId,LaunchTemplateData.InstanceType,join(`,`,LaunchTemplateData.SecurityGroupIds||`[]`),LaunchTemplateData.IamInstanceProfile.Arn,LaunchTemplateData.MetadataOptions.HttpTokens,LaunchTemplateData.CreditSpecification.CpuCredits,LaunchTemplateData.Monitoring.Enabled,LaunchTemplateData.KeyName||`no-key`]' --output text
h "TARGET GROUP expense-tg"; TG=$(aws elbv2 describe-target-groups --names expense-tg --query 'TargetGroups[0].TargetGroupArn' --output text)
aws elbv2 describe-target-groups --target-group-arns $TG --query 'TargetGroups[0].[Protocol,Port,HealthCheckPath,HealthCheckIntervalSeconds,HealthCheckTimeoutSeconds,HealthyThresholdCount,UnhealthyThresholdCount,Matcher.HttpCode]' --output text
aws elbv2 describe-target-group-attributes --target-group-arn $TG --query 'Attributes[?Key==`deregistration_delay.timeout_seconds`||Key==`stickiness.enabled`].[Key,Value]' --output text
aws elbv2 describe-target-health --target-group-arn $TG --query 'TargetHealthDescriptions[].[Target.Id,TargetHealth.State]' --output text
h "LOAD BALANCER expense-alb"; aws elbv2 describe-load-balancers --names expense-alb --query 'LoadBalancers[0].[DNSName,Scheme,State.Code,join(`,`,AvailabilityZones[].SubnetId),join(`,`,SecurityGroups)]' --output text
LB=$(aws elbv2 describe-load-balancers --names expense-alb --query 'LoadBalancers[0].LoadBalancerArn' --output text)
aws elbv2 describe-listeners --load-balancer-arn $LB --query 'Listeners[].[Protocol,Port,DefaultActions[0].Type]' --output text
h "AUTO SCALING GROUP expense-asg"; aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names expense-asg --query 'AutoScalingGroups[0].[MinSize,DesiredCapacity,MaxSize,HealthCheckType,HealthCheckGracePeriod,LaunchTemplate.Version,VPCZoneIdentifier,DefaultInstanceWarmup]' --output text
aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names expense-asg --query 'AutoScalingGroups[0].Instances[].[InstanceId,AvailabilityZone,LifecycleState,HealthStatus,LaunchTemplate.Version]' --output text
aws autoscaling describe-policies --auto-scaling-group-name expense-asg --query 'ScalingPolicies[].[PolicyName,PolicyType,TargetTrackingConfiguration.TargetValue,EstimatedInstanceWarmup]' --output text
h "RDS expense-db"; aws rds describe-db-instances --db-instance-identifier expense-db --query 'DBInstances[0].[DBInstanceStatus,Engine,EngineVersion,DBInstanceClass,AllocatedStorage,StorageType,MultiAZ,StorageEncrypted,PubliclyAccessible,BackupRetentionPeriod,AvailabilityZone,DBSubnetGroup.DBSubnetGroupName,join(`,`,VpcSecurityGroups[].VpcSecurityGroupId)]' --output text
aws rds describe-db-snapshots --db-instance-identifier expense-db --query 'DBSnapshots[].[DBSnapshotIdentifier,SnapshotType,Status,SnapshotCreateTime]' --output text
h "S3 BUCKET"; B=expense-receipt-980373370431-us-east-1-an
aws s3api get-bucket-versioning --bucket $B --output text
aws s3api get-bucket-encryption --bucket $B --query 'ServerSideEncryptionConfiguration.Rules[0].ApplyServerSideEncryptionByDefault.SSEAlgorithm' --output text
aws s3api get-public-access-block --bucket $B --query 'PublicAccessBlockConfiguration' --output text
aws s3api get-bucket-policy --bucket $B --query Policy --output text | grep -o '"aws:SecureTransport":"[a-z]*"'
aws s3api get-bucket-lifecycle-configuration --bucket $B --query 'Rules[].[ID,Status]' --output text
echo "objects: $(aws s3 ls s3://$B --recursive | wc -l)"
h "SSM PARAMETERS (names and types only)"; aws ssm describe-parameters --parameter-filters Key=Name,Option=BeginsWith,Values=/expense-tracker/ --query 'Parameters[].[Name,Type]' --output text
h "SNS"; aws sns list-subscriptions --query 'Subscriptions[?contains(TopicArn,`expense-alerts`)].[Protocol,SubscriptionArn]' --output text | sed 's/:[0-9a-f-]\{36\}$/:<id>/'
h "CLOUDWATCH ALARMS"; aws cloudwatch describe-alarms --query 'MetricAlarms[].[AlarmName,StateValue,MetricName,Statistic,Period,EvaluationPeriods,ComparisonOperator,Threshold,length(AlarmActions)]' --output table
h "DASHBOARDS"; aws cloudwatch list-dashboards --query 'DashboardEntries[].DashboardName' --output text
h "ALB /health x6"; DNS=$(aws elbv2 describe-load-balancers --names expense-alb --query 'LoadBalancers[0].DNSName' --output text)
for i in 1 2 3 4 5 6; do curl -s -m 3 http://$DNS/health; echo; done
echo; echo "Audit finished $(TZ=Asia/Kuala_Lumpur date)"
