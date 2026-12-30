"""Test fixtures: a real MySQL 8.0 database, a mocked S3 bucket (moto) and real Tesseract.

Set TEST_DB_HOST / TEST_DB_PORT / TEST_DB_USER / TEST_DB_PASSWORD to point at a MySQL
server where the user may create and drop the database `snapspent_test`.
"""
import os
import re
from pathlib import Path

import boto3
import pymysql
import pytest
from moto import mock_aws

ROOT = Path(__file__).resolve().parents[1]
DB_NAME = "snapspent_test"
BUCKET = "snapspent-test-bucket"
TOKEN = "test-token-123"
DB = dict(
    host=os.environ.get("TEST_DB_HOST", "127.0.0.1"),
    port=int(os.environ.get("TEST_DB_PORT", "3306")),
    user=os.environ.get("TEST_DB_USER", "snap_test"),
    password=os.environ.get("TEST_DB_PASSWORD", "snap_test_pw"),
)
TABLES = ["exports", "budgets", "expenses", "receipts", "categories", "users"]


def _conn(database=None):
    return pymysql.connect(database=database, autocommit=True, **DB)


@pytest.fixture(scope="session")
def database():
    conn = _conn()
    with conn.cursor() as cur:
        cur.execute(f"DROP DATABASE IF EXISTS `{DB_NAME}`")
        cur.execute(f"CREATE DATABASE `{DB_NAME}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci")
    conn.close()
    conn = _conn(DB_NAME)
    sql = (ROOT / "db" / "schema.sql").read_text()
    sql = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
    with conn.cursor() as cur:
        for statement in (s.strip() for s in sql.split(";")):
            if statement:
                cur.execute(statement)
    yield conn
    conn.close()


@pytest.fixture()
def db_conn(database):
    with database.cursor() as cur:
        cur.execute("SET FOREIGN_KEY_CHECKS = 0")
        for t in TABLES:
            if t == "categories":
                cur.execute("DELETE FROM categories WHERE user_id IS NOT NULL")
            else:
                cur.execute(f"TRUNCATE TABLE {t}")
        cur.execute("SET FOREIGN_KEY_CHECKS = 1")
    return database


@pytest.fixture()
def app(db_conn, monkeypatch):
    for var in ("SSM_PREFIX", "AWS_PROFILE"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    with mock_aws():
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket=BUCKET)
        from app import create_app
        application = create_app({
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "DB_HOST": DB["host"], "DB_PORT": DB["port"], "DB_USER": DB["user"],
            "DB_PASSWORD": DB["password"], "DB_NAME": DB_NAME, "DB_SSL_CA": "",
            "S3_BUCKET": BUCKET, "LOADTEST_TOKEN": TOKEN, "METRICS_ENABLED": False,
        })
        yield application


@pytest.fixture()
def s3(app):
    return boto3.client("s3", region_name="us-east-1")


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture(scope="session")
def sample_receipt():
    path = ROOT / "loadtest" / "sample_receipt.png"
    if not path.exists():
        import sys
        sys.path.insert(0, str(ROOT / "loadtest"))
        from make_sample_receipt import make_receipt
        make_receipt(path)
    return path.read_bytes()


CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


def csrf(client, path):
    html = client.get(path).get_data(as_text=True)
    return CSRF_RE.search(html).group(1)


def register(client, email="aina@example.com", name="Aina", password="password123"):
    token = csrf(client, "/register")
    return client.post("/register", data={
        "csrf_token": token, "email": email, "display_name": name,
        "password": password, "confirm": password,
    }, follow_redirects=False)
