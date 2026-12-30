#!/usr/bin/env bash
# Store the app settings in SSM Parameter Store under /expense-tracker/.
# Run in AWS CloudShell (or anywhere the AWS CLI has the Learner Lab credentials):
#
#   bash deploy/create_ssm_params.sh
#
# Secrets (DB_PASSWORD, SECRET_KEY, LOADTEST_TOKEN) are SecureString, encrypted with the
# AWS-managed key aws/ssm. Existing SECRET_KEY / LOADTEST_TOKEN values are kept unless
# ROTATE=1, because a new SECRET_KEY logs every user out.
set -euo pipefail

REGION="${AWS_REGION:-us-east-1}"
PREFIX="${SSM_PREFIX:-/expense-tracker}"
DB_ID="${DB_ID:-expense-db}"
BUCKET="${S3_BUCKET:-expense-receipt-980373370431-us-east-1-an}"

put() {  # name value type
    aws ssm put-parameter --region "$REGION" --name "$PREFIX/$1" --value "$2" --type "$3" --overwrite >/dev/null
    echo "  set $PREFIX/$1 ($3)"
}
exists() { aws ssm get-parameter --region "$REGION" --name "$PREFIX/$1" >/dev/null 2>&1; }
random() { python3 -c "import secrets; print(secrets.token_urlsafe($1))"; }

DB_HOST=$(aws rds describe-db-instances --region "$REGION" --db-instance-identifier "$DB_ID" \
    --query 'DBInstances[0].Endpoint.Address' --output text 2>/dev/null || true)
if [[ -z "$DB_HOST" || "$DB_HOST" == "None" ]]; then
    read -r -p "RDS endpoint (DB_HOST): " DB_HOST
fi

echo "Writing parameters to $PREFIX in $REGION"
put DB_HOST "$DB_HOST" String
put DB_PORT 3306 String
put DB_NAME snapspent String
put DB_USER expense_app String
put S3_BUCKET "$BUCKET" String

if ! exists DB_PASSWORD || [[ "${ROTATE:-0}" == 1 ]]; then
    put DB_PASSWORD "$(random 24)" SecureString
    echo "  NOTE: run db/setup_database.sh (again) so the expense_app user gets this password."
fi
if ! exists SECRET_KEY || [[ "${ROTATE:-0}" == 1 ]]; then put SECRET_KEY "$(random 48)" SecureString; fi
if ! exists LOADTEST_TOKEN || [[ "${ROTATE:-0}" == 1 ]]; then put LOADTEST_TOKEN "$(random 24)" SecureString; fi

echo
aws ssm get-parameters-by-path --region "$REGION" --path "$PREFIX" \
    --query 'Parameters[].[Name,Type]' --output table
echo "The load-test token (keep private):"
aws ssm get-parameter --region "$REGION" --name "$PREFIX/LOADTEST_TOKEN" --with-decryption \
    --query Parameter.Value --output text
