#!/bin/bash
# User data for the placeholder builder (Ubuntu 24.04, expense-public-1a).
# Installs nginx with a /health route so the ALB, target group and ASG could be
# built and failover-tested before the real app AMI was ready. The AMI made from
# this instance was ExpenseTrackerAMI-placeholder. stress-ng is for CPU tests.
apt-get update -y
apt-get install -y nginx stress-ng
cat > /etc/nginx/sites-available/default <<'NGINX'
server {
  listen 80 default_server;
  root /var/www/html;
  location = /health { default_type text/plain; return 200 "ok\n"; }
  location / { try_files $uri /index.html; }
}
NGINX
systemctl enable nginx
systemctl restart nginx
