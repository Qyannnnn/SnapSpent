# Load balancer and Auto Scaling

| Resource | Settings |
|---|---|
| Target group `expense-tg` | Instance targets, HTTP 80, health check `GET /health` every 15 s, timeout 5 s, healthy/unhealthy thresholds 2, success code 200, deregistration delay 30 s |
| ALB `expense-alb` | Internet-facing, expense-public-1a and expense-public-1b, `expense-alb-sg`, HTTP listener 80 forwarding to `expense-tg`. DNS: expense-alb-1992791467.us-east-1.elb.amazonaws.com |
| Launch template `expense-lt` | v1: `ExpenseTrackerAMI-placeholder`, t3.micro, `expense-app-sg`, `LabInstanceProfile`, detailed monitoring, no key pair, user data `infra/placeholder/launch-template-user-data.sh`. Next version: `ExpenseTrackerAMI-v1` with `deploy/user-data.sh`, IMDSv2 required, credit specification Unlimited |
| ASG `expense-asg` | expense-app-1a and expense-app-1b, min 2 / desired 2 / max 4, attached to `expense-tg`, EC2 + ELB health checks, 120 s grace period, tag Name=expense-app |
| Scaling policy `cpu-50` | Target tracking, average CPU 50%, instance warm-up 120 s |

## Switching from the placeholder to the real app

1. Launch templates, `expense-lt`, Actions, Modify template (create new version) with the settings above, then set it as the default. The ASG uses version Latest.
2. Learner Lab denies `autoscaling:StartInstanceRefresh`, so replace the instances by hand: terminate one, wait until its replacement is Healthy in `expense-tg`, then terminate the other. See `tests/rolling-replacement/`.

## Why these values

- Minimum 2 keeps one instance in each AZ, so losing an instance or an AZ does not take the app down.
- CPU 50% leaves headroom on a small t3.micro, because each OCR request causes a CPU spike.
- 120 s warm-up and grace period: the app is already baked into the AMI, so a new instance boots and passes health checks quickly.
- ELB health checks also replace an instance whose app has crashed while the VM is still running.
