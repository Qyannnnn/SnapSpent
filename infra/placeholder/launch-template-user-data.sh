#!/bin/bash
# Launch template (expense-lt) version 1 user data, used with the placeholder AMI.
# Reads the instance ID and AZ from the instance metadata service with an IMDSv2
# token and shows them on the home page, so refreshing the ALB URL proves that
# requests are spread across both Availability Zones.
T=$(curl -sX PUT http://169.254.169.254/latest/api/token -H "X-aws-ec2-metadata-token-ttl-seconds: 300")
ID=$(curl -s -H "X-aws-ec2-metadata-token: $T" http://169.254.169.254/latest/meta-data/instance-id)
AZ=$(curl -s -H "X-aws-ec2-metadata-token: $T" http://169.254.169.254/latest/meta-data/placement/availability-zone)
echo "<h1>SnapSpend</h1><p>Instance: $ID</p><p>AZ: $AZ</p>" > /var/www/html/index.html
