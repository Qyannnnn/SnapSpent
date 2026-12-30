#!/bin/bash
# Launch template user data for instances started from ExpenseTrackerAMI.
# Writes only the region and the SSM path: the app reads every other setting,
# including the DB password and Flask secret key, from SSM Parameter Store
# with the instance role (LabInstanceProfile). No secrets live here.
set -euo pipefail

install -d -m 755 /etc/snapspent
cat > /etc/snapspent/snapspent.env <<'EOF'
AWS_REGION=us-east-1
SSM_PREFIX=/expense-tracker
EOF
chmod 644 /etc/snapspent/snapspent.env

systemctl daemon-reload
systemctl restart snapspent
systemctl restart nginx
