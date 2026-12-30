#!/usr/bin/env bash
# Build the SnapSpend golden AMI on a temporary Ubuntu 24.04 builder instance.
#
#   git clone https://github.com/Qyannnnn/SnapSpent.git && cd SnapSpent
#   sudo bash deploy/setup_golden_ami.sh
#
# Installs: nginx, Tesseract 5, Python venv + app, gunicorn (systemd), CloudWatch agent,
# and the RDS CA bundle for TLS. The app service starts only when user data has written
# /etc/snapspent/snapspent.env (AWS_REGION + SSM_PREFIX), so the AMI holds no secrets.
# Re-running the script is safe; it updates the app code in place.
set -euo pipefail

if [[ $EUID -ne 0 ]]; then echo "Run with sudo." >&2; exit 1; fi
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_HOME=/opt/snapspent
export DEBIAN_FRONTEND=noninteractive
export NEEDRESTART_MODE=a          # no interactive "restart services?" prompt on Ubuntu 24.04

wait_for_apt() {   # a new Ubuntu instance runs unattended-upgrades in the background
    while fuser /var/lib/dpkg/lock-frontend /var/lib/dpkg/lock /var/lib/apt/lists/lock >/dev/null 2>&1; do
        echo "    waiting for background package updates to finish..."; sleep 10
    done
}

echo "==> 1/7 OS packages"
wait_for_apt
apt-get update -q
apt-get upgrade -y -q
apt-get install -y -q nginx tesseract-ocr tesseract-ocr-eng python3-venv python3-pip \
    mysql-client-core-8.0 curl unzip rsync
tesseract --version | head -1

echo "==> 1b/7 AWS CLI (used by the backup/restore test and for debugging)"
command -v aws >/dev/null || snap install aws-cli --classic

echo "==> 2/7 Service user and folders"
id snapspent >/dev/null 2>&1 || useradd --system --home "$APP_HOME" --shell /usr/sbin/nologin snapspent
install -d -o root -g root -m 755 "$APP_HOME" "$APP_HOME/certs" /etc/snapspent
install -d -o snapspent -g snapspent -m 750 /var/log/snapspent

echo "==> 3/7 Application code"
rsync -a --delete --exclude '__pycache__' "$REPO_DIR/app/" "$APP_HOME/app/"
install -m 644 "$REPO_DIR/wsgi.py" "$REPO_DIR/requirements.txt" "$APP_HOME/"
rsync -a --delete "$REPO_DIR/deploy/" "$APP_HOME/deploy/"
rsync -a --delete "$REPO_DIR/db/" "$APP_HOME/db/"
git -C "$REPO_DIR" rev-parse --short HEAD > "$APP_HOME/VERSION" 2>/dev/null || date +%Y%m%d%H%M > "$APP_HOME/VERSION"

echo "==> 4/7 Python virtual environment"
[[ -d "$APP_HOME/venv" ]] || python3 -m venv "$APP_HOME/venv"
"$APP_HOME/venv/bin/pip" install -q --upgrade pip
"$APP_HOME/venv/bin/pip" install -q -r "$APP_HOME/requirements.txt"

echo "==> 5/7 RDS CA bundle (TLS to the database)"
curl -fsSL https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem -o "$APP_HOME/certs/rds-global-bundle.pem"
chmod 644 "$APP_HOME/certs/rds-global-bundle.pem"

echo "==> 6/7 nginx + gunicorn (systemd)"
install -m 644 "$REPO_DIR/deploy/nginx-snapspent.conf" /etc/nginx/sites-available/snapspent
ln -sf /etc/nginx/sites-available/snapspent /etc/nginx/sites-enabled/snapspent
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl enable nginx
systemctl restart nginx
install -m 644 "$REPO_DIR/deploy/snapspent.service" /etc/systemd/system/snapspent.service
systemctl daemon-reload
systemctl enable snapspent

echo "==> 7/7 CloudWatch agent (memory, disk, application logs)"
if ! command -v /opt/aws/amazon-cloudwatch-agent/bin/amazon-cloudwatch-agent-ctl >/dev/null; then
    curl -fsSL https://amazoncloudwatch-agent.s3.amazonaws.com/ubuntu/amd64/latest/amazon-cloudwatch-agent.deb -o /tmp/cwagent.deb
    wait_for_apt
    dpkg -i -E /tmp/cwagent.deb
    rm -f /tmp/cwagent.deb
fi
install -m 644 "$REPO_DIR/deploy/cloudwatch-agent.json" /opt/aws/amazon-cloudwatch-agent/etc/amazon-cloudwatch-agent.json
/opt/aws/amazon-cloudwatch-agent/bin/amazon-cloudwatch-agent-ctl -a fetch-config -m ec2 -s \
    -c file:/opt/aws/amazon-cloudwatch-agent/etc/amazon-cloudwatch-agent.json
systemctl enable amazon-cloudwatch-agent

# Clean up so every instance launched from the AMI starts fresh.
rm -f /etc/snapspent/snapspent.env
truncate -s 0 /var/log/snapspent/*.log 2>/dev/null || true
apt-get clean

echo
echo "Golden AMI build finished (app version $(cat $APP_HOME/VERSION))."
echo "Optional test on this builder:  sudo bash $APP_HOME/deploy/user-data.sh && curl -s localhost/health"
echo "Then: stop the builder and create the AMI 'ExpenseTrackerAMI' from it (see docs/DEPLOY_APP.md)."
