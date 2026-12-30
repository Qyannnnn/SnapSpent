# SnapSpend: receipt-scanning expense tracker on AWS

CSC3074 Cloud Computing final group project. Users photograph a receipt. Tesseract OCR on EC2 reads the shop, date and total, the user checks them, and the expense is saved. The dashboard shows monthly and per-category spending against budgets, and expenses can be exported to CSV.

**Live URL (when the lab is running):** http://expense-alb-1992791467.us-east-1.elb.amazonaws.com

## Architecture

```
Browser ──HTTP──> ALB (expense-alb, 2 AZs) ──> ASG of t3.micro (ExpenseTrackerAMI)
                                                  nginx :80 -> gunicorn (3 workers) -> Flask
                                                  │  Tesseract OCR (CPU drives Auto Scaling)
                     S3 gateway endpoint <────────┤  receipts/ and exports/ (SSE-S3, versioned)
                     RDS MySQL 8.4 (TLS) <────────┤  6 tables, expense_app least-privilege user
                     SSM Parameter Store <────────┤  DB password, secret key (SecureString)
                     CloudWatch <─────────────────┘  OCRLatency, memory/disk, app logs
```

| Core service | How SnapSpend uses it |
|---|---|
| **EC2 (VM)** | Golden AMI with nginx, gunicorn, Flask and Tesseract 5. Instance role `LabInstanceProfile`, so there are no access keys |
| **S3** | Receipt photos `receipts/{user}/{uuid}.ext` and CSV exports `exports/{user}/…csv`. Private bucket; users get 5-minute pre-signed links after an ownership check |
| **RDS** | MySQL 8.4 on db.t3.micro. Six tables: `users`, `categories`, `receipts`, `expenses`, `budgets`, `exports` (see `db/schema.sql`) |

## Repository layout

| Path | Contents |
|---|---|
| `app/` | Flask app: `auth.py` (scrypt passwords, signed cookie), `views.py` (scan, confirm, expenses, budgets, export), `api.py` (dashboard JSON), `ocr.py` (pre-processing + Tesseract + total/date/shop parsing), `aws.py` (S3, CloudWatch, IMDSv2), `health.py`, `config.py` (env + SSM) |
| `db/` | `schema.sql`, `create_app_user.sql`, `create_rds.sh`, `setup_database.sh`, `row_counts.sql` |
| `deploy/` | `setup_golden_ami.sh`, nginx, gunicorn, systemd, CloudWatch agent config, `user-data.sh`, `create_ssm_params.sh` |
| `infra/` | S3 bucket policy (HTTPS only) and lifecycle rules |
| `loadtest/` | `loadtest.py` (T3/T4), `check_pipeline.sh` (T1), sample receipt |
| `backup/` | `rds_restore_test.sh` (T6: snapshot, restore, compare row counts) |
| `tests/` | pytest suite: real MySQL, mocked S3 (moto), real Tesseract |
| `docs/DEPLOY_APP.md` | Step-by-step deployment of the app, database and storage |

## Endpoints

| Path | Purpose |
|---|---|
| `/register`, `/login`, `/logout` | Accounts |
| `/dashboard`, `/api/summary?month=YYYY-MM` | Charts: 6 months, by category, budgets, recent |
| `/scan` → `/receipts/<id>/confirm` | Upload → S3 → OCR → check and save |
| `/expenses`, `/expenses/new`, `/expenses/<id>/edit` | List, manual entry, edit, delete |
| `/budgets`, `/categories` | Monthly limits and custom categories |
| `/export`, `/exports/<id>/download` | CSV to S3, pre-signed download |
| `/health` | Shallow check for the ALB target group |
| `/health/deep` | RDS + S3 + Tesseract check (header `X-Test-Token`) |
| `/loadtest/ocr` | OCR only, for load tests (header `X-Test-Token`) |

## Security in the application

- Passwords are hashed with scrypt. Sessions use a signed, HttpOnly, SameSite=Lax cookie, and the key comes from SSM, so no sticky sessions are needed.
- Every form has a CSRF token. Every SQL query is parameterised.
- Every receipt, expense and export lookup filters by the logged-in user, and an automated test covers this.
- Uploads are capped at 8 MB in Flask and 10 MB in nginx, and only real JPG, PNG and WEBP files are accepted (Pillow verifies them).
- The DB user `expense_app` has SELECT, INSERT, UPDATE and DELETE only, with REQUIRE SSL. The app verifies the RDS certificate.
- S3 objects are written with SSE-S3, and the bucket denies non-HTTPS requests.
- gunicorn runs as an unprivileged systemd user with a read-only filesystem.

## Run the tests locally

You need Python 3.12+, MySQL 8.x and Tesseract 5 (`sudo apt install tesseract-ocr mysql-server`).

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
sudo mysql -e "CREATE USER 'snap_test'@'127.0.0.1' IDENTIFIED BY 'snap_test_pw'; GRANT ALL ON snapspent_test.* TO 'snap_test'@'127.0.0.1';"
pytest            # 28 tests
```

## Deploy

See [docs/DEPLOY_APP.md](docs/DEPLOY_APP.md).

## Team

| Member | Role |
|---|---|
| Yap Qiao Yan | Cloud Architect & Security Lead: VPC, security groups, IAM, ALB/ASG, CloudWatch alarms, failover test |
| Teh Kai Xin | Application Developer & Data Lead: Flask app and OCR, RDS schema and setup, S3 integration and CSV export, golden AMI, backup policy and restore test, load testing |

## Attribution and AI disclosure

Third-party software: Flask, Werkzeug, Flask-WTF, PyMySQL, boto3, Pillow, gunicorn (BSD/MIT/Apache 2.0), Tesseract OCR (Apache 2.0) and Chart.js 4.4.1 (MIT, vendored in `app/static/vendor/`). Tests use pytest and moto.

AI tools (Claude by Anthropic) helped write the application code, scripts and documentation in this repository, as permitted by the brief. This use is also disclosed in the project report.
