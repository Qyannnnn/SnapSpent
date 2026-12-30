# Rolling replacement: placeholder AMI to golden AMI

Run on 30-31 Dec 2026. Learner Lab denies `autoscaling:StartInstanceRefresh` (service control policy), so launch template version 2 (ExpenseTrackerAMI-v1) was rolled out by hand: terminate one instance, wait until its replacement is healthy, then terminate the other. The ASG uses launch template version Latest, so every replacement came from version 2.

| Time (MYT) | Event (ASG activity history) |
|---|---|
| 23:42:30 | ASG scaled 0 to 2 by `infra/session-start.sh` (placeholder instances i-05bec4e0dd7ab45a5 in 1a, i-0a7c2879ab5084de6 in 1b) |
| 23:55:59 | i-0a7c2879ab5084de6 (1b) terminated |
| 23:56:01 | Replacement i-06100b411d7201c3e (1b) launched from the golden AMI |
| 23:59:02 | Logger started (CloudShell, 1 request per second to `/health`) |
| 00:01:55 to 00:02:03 | i-05bec4e0dd7ab45a5 (1a) shutting down: 4 x HTTP 502 and 1 timeout while the ALB still routed to it |
| 00:02:04 | ASG took i-05bec4e0dd7ab45a5 out of service |
| 00:02:06 | Replacement i-08057dcee775d5d3e (1a) launched from the golden AMI |
| 00:03:15 | First response from i-08057dcee775d5d3e; both AZs serving the real app |
| 00:04:00 | Logger stopped |

Result: 290 requests, 285 OK (98.3%). The placeholder answers `/health` with `ok`; the real app answers with its instance ID and AZ, so the log shows each server switching over.

Improvement: deregister a target from `expense-tg` (or wait for its 30 s deregistration delay) before terminating it, so the ALB stops sending it requests first. A real instance refresh does this automatically.

Logger used (CloudShell):

```
while true; do echo "$(TZ=Asia/Kuala_Lumpur date +%H:%M:%S) $(curl -s -m 2 -o /tmp/b -w '%{http_code}' http://expense-alb-1992791467.us-east-1.elb.amazonaws.com/health) $(head -c 150 /tmp/b | tr -d '\n')"; sleep 1; done | tee rolling_log.txt
```
