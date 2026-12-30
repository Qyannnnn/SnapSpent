# Failover test (infrastructure event)

Run on 29 Dec 2026 with the placeholder AMI, ASG at 2 instances (one per AZ).

| Time (MYT) | Event |
|---|---|
| 23:37:35 | Logger started, every request 200 |
| about 23:40:02 | Instance i-0d6c7a64b589ace7f (us-east-1a) terminated in the console |
| 23:40:03 to 23:40:31 | 8 of the requests failed (ERR), alternating with 200 from us-east-1b, until the ALB stopped routing to the dead target |
| 23:40:32 onward | Every request 200, served by us-east-1b |
| 23:41:10 | ASG marked the instance unhealthy and took it out of service |
| 23:41:12 | ASG launched replacement i-0be23b4acafff8fe3 in us-east-1a |
| 23:47:12 | Logger stopped: replacement healthy, both targets serving |

Result: 445 requests, 8 failed (1.8%), all within the first 29 seconds. No manual action was needed. `failover_log.txt` is the raw log.
