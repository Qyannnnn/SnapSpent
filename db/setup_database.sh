#!/usr/bin/env bash
# Create the tables, default categories and the least-privilege app user on RDS.
# Run ON THE BUILDER INSTANCE after setup_golden_ami.sh, because only instances in
# expense-app-sg can reach the database (temporarily add expense-app-sg to the builder):
#
#   sudo bash /opt/snapspent/db/setup_database.sh
#
# Reads DB_HOST, DB_NAME and the app password from SSM; asks for the RDS admin password.
# Safe to run again (CREATE TABLE IF NOT EXISTS, idempotent seed, ALTER USER).
set -euo pipefail

REGION="${AWS_REGION:-us-east-1}"
PREFIX="${SSM_PREFIX:-/expense-tracker}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CA="${DB_SSL_CA:-/opt/snapspent/certs/rds-global-bundle.pem}"

ssm() { /opt/snapspent/venv/bin/python - "$1" <<'PY'
import sys, boto3, os
name = os.environ.get("PREFIX", "/expense-tracker") + "/" + sys.argv[1]
c = boto3.client("ssm", region_name=os.environ.get("REGION", "us-east-1"))
print(c.get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"])
PY
}
export PREFIX REGION

DB_HOST=$(ssm DB_HOST)
DB_NAME=$(ssm DB_NAME)
APP_PW=$(ssm DB_PASSWORD)
echo "Database: $DB_NAME on $DB_HOST (TLS, CA $CA)"
read -r -s -p "RDS admin password: " ADMIN_PW; echo

MYSQL=(mysql --host="$DB_HOST" --user=admin --ssl-mode=VERIFY_IDENTITY --ssl-ca="$CA")
export MYSQL_PWD="$ADMIN_PW"

"${MYSQL[@]}" -e "CREATE DATABASE IF NOT EXISTS \`$DB_NAME\` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;"
"${MYSQL[@]}" "$DB_NAME" < "$HERE/schema.sql"
sed -e "s/__APP_PASSWORD__/${APP_PW//\//\\/}/g" -e "s/__DB_NAME__/$DB_NAME/g" "$HERE/create_app_user.sql" \
    | "${MYSQL[@]}"
unset MYSQL_PWD

echo "Tables and row counts:"
MYSQL_PWD="$APP_PW" mysql --host="$DB_HOST" --user=expense_app --ssl-mode=VERIFY_IDENTITY --ssl-ca="$CA" \
    "$DB_NAME" < "$HERE/row_counts.sql"
echo "OK: expense_app can log in over TLS and read every table."
