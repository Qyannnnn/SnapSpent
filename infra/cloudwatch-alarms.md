# CloudWatch alarms

All alarms notify the SNS topic `expense-alerts` (email subscription confirmed).

| Alarm | Metric | Condition | Created |
|---|---|---|---|
| expense-high-cpu | ASG average CPUUtilization | above 80% for 3 minutes | console |
| expense-unhealthy-hosts | expense-tg UnHealthyHostCount | 1 or more for 2 minutes | console |
| expense-alb-5xx | ALB HTTPCode_ELB_5XX_Count (Sum) | more than 5 in 5 minutes | console |
| expense-rds-cpu | RDS CPUUtilization | above 80% for 5 minutes | `infra/create-rds-alarms.sh` |
| expense-rds-storage | RDS FreeStorageSpace | below 2 GB | `infra/create-rds-alarms.sh` |
| TargetTracking AlarmHigh / AlarmLow | ASG CPU | made by the cpu-50 policy | automatic |

Dashboard `expense-dashboard`: ASG CPU, GroupInServiceInstances, ALB RequestCount with TargetResponseTime, HealthyHostCount.

Observed in practice: while the ASG was at 0 between sessions, requests to the ALB returned 503 and `expense-alb-5xx` emailed the team. During the failover test, `expense-unhealthy-hosts` stayed OK because the unhealthy period lasted only one 1-minute datapoint, while the alarm needs two.
