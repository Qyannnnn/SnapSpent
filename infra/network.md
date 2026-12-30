# Network design (expense-vpc)

Built by Member 1 (Cloud Architect) in us-east-1 with the console's "VPC and more" option, then renamed to match the 11 Dec Architecture Document.

## VPC

| Item | Value |
|---|---|
| VPC | `expense-vpc` (vpc-01cf486a3f4722bbb), 10.0.0.0/16, DNS hostnames and resolution on |
| Internet Gateway | `expense-igw` |
| NAT gateway | `expense-nat-public1-us-east-1a`, zonal, in `expense-public-1a`, with one Elastic IP. Created at the start of each session and deleted at the end (`infra/session-start.sh`, `infra/session-end.sh`) |
| S3 endpoint | `expense-vpce-s3`, gateway type, attached to the four private route tables |

## Subnets

| Subnet | ID | CIDR | AZ | Tier |
|---|---|---|---|---|
| expense-public-1a | subnet-0549fd57223bfa3d2 | 10.0.0.0/24 | us-east-1a | ALB node, NAT gateway, temporary builder |
| expense-public-1b | subnet-0f0ab4ef9bb6849de | 10.0.2.0/24 | us-east-1b | ALB node |
| expense-app-1a | subnet-069f48228005744e2 | 10.0.1.0/24 | us-east-1a | App servers (ASG) |
| expense-app-1b | subnet-0e8ec61710b0bdc5e | 10.0.3.0/24 | us-east-1b | App servers (ASG) |
| expense-db-1a | subnet-0877c499968ddf7a7 | 10.0.4.0/24 | us-east-1a | RDS primary |
| expense-db-1b | subnet-0143eacbc211c0cf7 | 10.0.5.0/24 | us-east-1b | DB subnet group standby slot |

Auto-assign public IPv4 is on for the two public subnets only.

## Route tables

| Route table | Subnets | Routes |
|---|---|---|
| expense-rtb-public | public-1a, public-1b | local, 0.0.0.0/0 to expense-igw |
| expense-rtb-private1-us-east-1a | app-1a | local, 0.0.0.0/0 to NAT, S3 prefix list to endpoint |
| expense-rtb-private2-us-east-1b | app-1b | local, 0.0.0.0/0 to NAT, S3 prefix list to endpoint |
| expense-rtb-private3-us-east-1a | db-1a | local, S3 prefix list to endpoint (NAT route removed) |
| expense-rtb-private4-us-east-1b | db-1b | local, S3 prefix list to endpoint (NAT route removed) |

The wizard adds a NAT route to every private route table. It was removed from the two DB route tables so the database has no path to or from the internet. While the NAT gateway is deleted between sessions, the app route tables show the 0.0.0.0/0 route as Blackhole; `session-start.sh` points it at the new NAT.

## DB subnet group

`expense-db-subnets`: expense-db-1a and expense-db-1b.

## Cost decision

One NAT gateway costs about USD 0.045 per hour, even when idle. The design uses one instead of one per AZ and deletes it between sessions. If us-east-1a failed, servers in us-east-1b would lose outbound internet access but would still serve users, reach S3 through the gateway endpoint and reach RDS inside the VPC.
