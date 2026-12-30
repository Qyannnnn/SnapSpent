# Security groups

The groups are chained by security group ID, not by IP address, so instances launched by Auto Scaling get the right access automatically.

| Group | ID | Direction | Port | Source / destination | Why |
|---|---|---|---|---|---|
| expense-alb-sg | sg-097aff2145c841e87 | Inbound | 80 | 0.0.0.0/0 | Public users reach the app only through the ALB |
| expense-app-sg | sg-00e16115a21608ff9 | Inbound | 80 | expense-alb-sg | Web traffic only from the load balancer. No SSH rule |
| expense-app-sg | | Outbound | 443 | 0.0.0.0/0 | HTTPS to S3, SSM Parameter Store, CloudWatch and package mirrors |
| expense-app-sg | | Outbound | 3306 | expense-db-sg | MySQL queries to RDS |
| expense-db-sg | sg-01c8e9be755d1abde | Inbound | 3306 | expense-app-sg | Only app servers can open a database connection |
| expense-builder-sg | sg-01e7b01f539b871df | Inbound | 22 | team members' public IPs (/32) | SSH to the temporary AMI builder only |

Notes:
- The team IP addresses are kept out of this public repository on purpose.
- Security group names cannot start with `sg-`, so the groups use the `expense-` prefix.
- The app servers have no public IP and no key pair. Setup is done only on the builder, which is removed after the AMI is made.
