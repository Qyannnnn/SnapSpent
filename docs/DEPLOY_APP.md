# SnapSpend: application, database and storage deployment

Owner: Application Developer & Data Lead.
This guide picks up where the network build ends. These parts already exist in the Learner Lab:

| Resource | Name |
|---|---|
| VPC | `expense-vpc`: subnets `expense-public-1a/1b`, `expense-app-1a/1b`, `expense-db-1a/1b`, S3 gateway endpoint |
| Security groups | `expense-alb-sg`, `expense-app-sg`, `expense-db-sg` (3306 from app-sg only), `expense-builder-sg` (SSH from one IP) |
| S3 bucket | `expense-receipt-980373370431-us-east-1-an` (private, versioned, HTTPS only) |
| DB subnet group | `expense-db-subnets` |
| ALB + ASG | `http://expense-alb-1992791467.us-east-1.elb.amazonaws.com` (placeholder page) |

These steps add RDS, the SSM settings, the S3 lifecycle rules and the golden AMI, then swap the ASG from the placeholder page to SnapSpend.

Run **CloudShell** steps in the AWS console's CloudShell, after `git clone https://github.com/Qyannnnn/SnapSpent.git && cd SnapSpent`.
Run **Builder** steps over SSH on the temporary builder instance.

---

## Step 1: Create the RDS database (CloudShell, ~10 min)

```bash
bash db/create_rds.sh
```

This creates `expense-db` with **MySQL 8.4**, db.t3.micro, 20 GiB gp3, Single-AZ in us-east-1a, encryption on, no public access, 1-day automated backups, subnet group `expense-db-subnets` and SG `expense-db-sg`. Note the admin password you choose. It is not stored anywhere.

> **Why 8.4, not 8.0?** RDS MySQL 8.0 left standard support on 31 July 2026. A new 8.0 instance would be enrolled in RDS Extended Support, which is billed per vCPU-hour and costs more than the instance itself. The script also sets `--engine-lifecycle-support open-source-rds-extended-support-disabled` so this cannot happen by accident. The app works unchanged on 8.4.

## Step 2: Store the settings in SSM Parameter Store (CloudShell)

```bash
bash deploy/create_ssm_params.sh
```

This writes the following under `/expense-tracker/`:

| Parameter | Type | Value |
|---|---|---|
| `DB_HOST` | String | RDS endpoint, found automatically |
| `DB_PORT`, `DB_NAME`, `DB_USER` | String | `3306`, `snapspent`, `expense_app` |
| `S3_BUCKET` | String | `expense-receipt-980373370431-us-east-1-an` |
| `DB_PASSWORD` | SecureString | random, for the `expense_app` user |
| `SECRET_KEY` | SecureString | random, signs session cookies on every instance |
| `LOADTEST_TOKEN` | SecureString | random, protects `/health/deep` and `/loadtest/ocr` |

The script prints the load-test token at the end. Keep it for Steps 8 and 9.

## Step 3: S3 lifecycle rules (CloudShell)

```bash
BUCKET=expense-receipt-980373370431-us-east-1-an
aws s3api put-bucket-lifecycle-configuration --bucket $BUCKET \
    --lifecycle-configuration file://infra/s3-lifecycle.json
aws s3api get-bucket-lifecycle-configuration --bucket $BUCKET --query 'Rules[].ID'
```

| Rule | Effect |
|---|---|
| `receipts/` | Current photos kept; old (overwritten or deleted) versions removed after 30 days |
| `exports/` | CSV files deleted after 30 days |
| `healthcheck/` | Pipeline-check objects cleaned up after 1 day |
| All objects | Expired delete markers removed |

## Step 4: Launch the builder instance (console)

EC2 → Launch instance:

| Setting | Value |
|---|---|
| Name | `expense-builder` |
| AMI | Ubuntu Server 24.04 LTS (x86) |
| Type | t3.micro |
| Key pair | `vockey` (Learner Lab key, download `labsuser.pem` from AWS Details) |
| Subnet | `expense-public-1a`, auto-assign public IP **on** |
| Security groups | `expense-builder-sg` **and** `expense-app-sg` (app-sg is needed only to reach RDS in Step 5) |
| IAM instance profile | `LabInstanceProfile` |
| Advanced → Metadata | IMDSv2 required |

> **SSH source IP:** `expense-builder-sg` only allows SSH from `161.142.142.219/32`. Before connecting, open https://checkip.amazonaws.com. If it shows a different address (common on campus Wi-Fi or mobile data), edit the inbound rule to your new IP `/32`, or ask the Cloud Architect to do it.

```bash
chmod 400 labsuser.pem
ssh -i labsuser.pem ubuntu@<builder-public-ip>
```

## Step 5: Build the AMI contents and set up the database (Builder, ~10 min)

```bash
git clone https://github.com/Qyannnnn/SnapSpent.git && cd SnapSpent
sudo bash deploy/setup_golden_ami.sh          # nginx, Tesseract 5, venv, gunicorn, CloudWatch agent, RDS CA
sudo bash /opt/snapspent/db/setup_database.sh  # tables + 8 categories + expense_app user (asks for admin password)
```

`setup_database.sh` ends by logging in as `expense_app` over TLS and printing the row count of every table. If you get "Can't connect", the builder is missing `expense-app-sg`.

Test the app on the builder before you bake the AMI:

```bash
sudo bash /opt/snapspent/deploy/user-data.sh    # same script the launch template runs
curl -s localhost/health
TOKEN=$(aws ssm get-parameter --name /expense-tracker/LOADTEST_TOKEN --with-decryption --query Parameter.Value --output text)
curl -s -H "X-Test-Token: $TOKEN" localhost/health/deep    # database, s3 and ocr should all be "ok": true
```

To click through the UI, open a tunnel from your laptop with `ssh -i labsuser.pem -L 8080:localhost:80 ubuntu@<builder-ip>`, then browse to http://localhost:8080.

## Step 6: Create the golden AMI (console)

1. On the builder, clean up: `sudo systemctl stop snapspent && sudo rm -f /etc/snapspent/snapspent.env && sudo truncate -s 0 /var/log/snapspent/*.log`
2. EC2 → select `expense-builder` → **Instance state → Stop**.
3. **Actions → Image and templates → Create image**. Name it `ExpenseTrackerAMI-v1` and keep the 8 GiB gp3 encrypted root volume.
4. When the AMI is **Available**, terminate the builder. Keep a note of the AMI ID for Step 7.

## Step 7: Point the Auto Scaling group at the new AMI (Cloud Architect)

Create a new version of the launch template used by the ASG:

| Setting | Value |
|---|---|
| AMI | `ExpenseTrackerAMI-v1` |
| Instance type | t3.micro, credit specification **Unlimited** |
| Security group | `expense-app-sg` only |
| IAM instance profile | `LabInstanceProfile` |
| Metadata | IMDSv2 required, hop limit 1 |
| Detailed monitoring | Enabled |
| User data | contents of `deploy/user-data.sh` |

Then set it as the default version and run **ASG → Instance refresh** (minimum healthy 50 %, warm-up 120 s). The target group health check stays `GET /health` on port 80. A deregistration delay of 30 s is enough.

## Step 8: Check it works (CloudShell or laptop)

```bash
ALB=http://expense-alb-1992791467.us-east-1.elb.amazonaws.com
curl -s $ALB/health                                  # run several times: instance and az change
bash loadtest/check_pipeline.sh $ALB <LOADTEST_TOKEN> 20     # test T1
```

Open the ALB URL in a phone browser, register, and scan a receipt. Each page footer shows which instance and AZ served it.

---

## Evaluation tests owned by this role

| ID | How | Evidence to keep |
|---|---|---|
| T1 Pipeline | `check_pipeline.sh` as above: 20/20 OK from both AZs | `pipeline_check_*.log` |
| T2 End-to-end | Register, scan 3 real receipts, correct one, set budgets, export a CSV | Screenshots; S3 console showing `receipts/<id>/` and `exports/<id>/`; `SELECT * FROM receipts` from the builder |
| T3 Scale-out | `python3 loadtest/loadtest.py --url $ALB --token <token> --threads 8 --minutes 12 --csv t3.csv` | Console output (instances count grows), CloudWatch ASG CPU graph, ASG activity history, `t3.csv` |
| T4 Scale-in | Stop the load test, wait about 15 min | ASG activity history returning to 2 instances |
| T6 Restore | `bash backup/rds_restore_test.sh` on a helper instance (see below) | `restore_test_*.log` with matching row counts and restore time |

**Helper instance for T6 or database queries:** launch one t3.micro from `ExpenseTrackerAMI-v1` in `expense-public-1a` with `expense-builder-sg` and `expense-app-sg` and `LabInstanceProfile`. It already has the AWS CLI, the MySQL client and the RDS CA bundle. Do **not** add user data, so the app doesn't start. Terminate it afterwards.

`loadtest.py` posts `loadtest/sample_receipt.png` to `/loadtest/ocr`, which runs real Tesseract OCR but writes nothing to S3 or RDS. To load-test with your own receipt photo, pass `--image my_receipt.jpg`.

## Backup policy

| Data | Backup | Recovery |
|---|---|---|
| RDS | Automated daily backups, 1-day retention, point-in-time restore. Manual snapshot before each demo (`rds_restore_test.sh` makes one) | Restore to a new instance, then update `/expense-tracker/DB_HOST` in SSM and run an ASG instance refresh |
| S3 | Versioning; old versions kept 30 days | Restore a previous object version |
| App servers | Golden AMI + this repo | ASG replaces failed instances; rebuild the AMI with Steps 4 to 6 |
| Settings | SSM parameters, `create_ssm_params.sh` | Re-run the script (it keeps existing secrets) |

## Updating the code

Push to GitHub, then repeat Steps 4 to 7 with `ExpenseTrackerAMI-v2`. A **new** launch template version plus an instance refresh replaces the servers one at a time with no downtime.

## End of session (saves the budget)

```bash
aws rds stop-db-instance --db-instance-identifier expense-db      # storage still billed; RDS restarts itself after 7 days
```

The Cloud Architect scales the ASG to 0 and deletes the NAT gateway. At the start of the next session, run `aws rds start-db-instance --db-instance-identifier expense-db` first.

## Note for the least-privilege IAM policy

On top of `receipts/*` and `exports/*`, the app needs `s3:PutObject`, `s3:GetObject` and `s3:DeleteObject` on `healthcheck/*` for `/health/deep`. It also needs `cloudwatch:PutMetricData` for the namespaces `ExpenseTracker` (app) and `ExpenseTracker/EC2` (CloudWatch agent), and `logs:*` on `/expense-tracker/*`.
