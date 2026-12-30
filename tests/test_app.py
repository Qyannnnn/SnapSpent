"""End-to-end tests: real MySQL, mocked S3 (moto), real Tesseract.

Covers register/login, upload -> S3 -> OCR -> RDS, confirm, budgets, dashboard API,
CSV export to S3, user isolation, CSRF, health checks and the load-test endpoint.
"""
import io
from datetime import date
from decimal import Decimal

from conftest import BUCKET, TOKEN, csrf, register


def login(client, email, password="password123"):
    token = csrf(client, "/login")
    return client.post("/login", data={"csrf_token": token, "email": email, "password": password})


def upload(client, data, name="receipt.png"):
    token = csrf(client, "/scan")
    return client.post("/scan", data={"csrf_token": token, "receipt": (io.BytesIO(data), name)},
                       content_type="multipart/form-data")


def one(conn, sql, args=()):
    with conn.cursor() as cur:
        cur.execute(sql, args)
        return cur.fetchone()


# ------------------------------------------------------------------ auth
def test_register_login_logout(client, db_conn):
    r = register(client)
    assert r.status_code == 302 and r.headers["Location"].endswith("/dashboard")
    row = one(db_conn, "SELECT email, password_hash FROM users")
    assert row[0] == "aina@example.com"
    assert row[1].startswith("scrypt:") and "password123" not in row[1]

    token = csrf(client, "/dashboard")
    client.post("/logout", data={"csrf_token": token})
    assert client.get("/dashboard").status_code == 302          # redirected to login

    assert "Wrong email or password" in login(client, "aina@example.com", "nope").get_data(as_text=True)
    assert login(client, "aina@example.com").status_code == 302


def test_duplicate_email_rejected(client):
    register(client)
    client.post("/logout", data={"csrf_token": csrf(client, "/dashboard")})
    r = register(client)
    assert r.status_code == 200
    assert "already exists" in r.get_data(as_text=True)


def test_post_without_csrf_token_is_rejected(client):
    r = client.post("/login", data={"email": "x@example.com", "password": "whatever"})
    assert r.status_code == 400


# ------------------------------------------------------------------ main pipeline
def test_scan_confirm_dashboard_export(client, db_conn, s3, sample_receipt):
    register(client)

    # 1. upload: photo goes to S3, OCR result goes to RDS
    r = upload(client, sample_receipt)
    assert r.status_code == 302 and "/confirm" in r.headers["Location"]
    receipt = one(db_conn, "SELECT id, s3_key, ocr_amount, ocr_merchant, ocr_date, ocr_ms, processed_by FROM receipts")
    receipt_id, key, amount, merchant, ocr_date, ocr_ms, processed_by = receipt
    assert key.startswith("receipts/") and key.endswith(".png")
    assert amount == Decimal("58.30") and "MAJU JAYA" in merchant and ocr_date == date(2026, 12, 14)
    assert ocr_ms > 0 and processed_by
    head = s3.head_object(Bucket=BUCKET, Key=key)
    assert head["ServerSideEncryption"] == "AES256"
    assert head["ContentLength"] == len(sample_receipt)

    # 2. confirm page is pre-filled; the image link is a pre-signed S3 URL
    page = client.get(f"/receipts/{receipt_id}/confirm").get_data(as_text=True)
    assert 'value="58.30"' in page and 'value="2026-12-14"' in page
    img = client.get(f"/receipts/{receipt_id}/image")
    assert img.status_code == 302
    assert "X-Amz-Signature" in img.headers["Location"] and "X-Amz-Expires=300" in img.headers["Location"]

    groceries = one(db_conn, "SELECT id FROM categories WHERE name = 'Groceries' AND user_id IS NULL")[0]
    r = client.post(f"/receipts/{receipt_id}/confirm", data={
        "csrf_token": csrf(client, f"/receipts/{receipt_id}/confirm"),
        "merchant": "Maju Jaya", "amount": "58.30", "expense_date": "2026-12-14", "category_id": groceries,
    })
    assert r.status_code == 302
    exp = one(db_conn, "SELECT amount, receipt_id, merchant FROM expenses")
    assert exp == (Decimal("58.30"), receipt_id, "Maju Jaya")
    # confirming twice redirects to the existing expense instead of duplicating it
    assert "/edit" in client.get(f"/receipts/{receipt_id}/confirm").headers["Location"]

    # 3. budgets + dashboard API (aggregate queries)
    r = client.post("/budgets", data={"csrf_token": csrf(client, "/budgets"), f"limit_{groceries}": "50"})
    assert r.status_code == 302
    data = client.get("/api/summary?month=2026-12").get_json()
    assert data["month_total"] == 58.30
    assert data["budget_total"] == 50.0
    assert data["budgets"] == [{"name": "Groceries", "color": "#22c55e", "limit": 50.0, "spent": 58.3}]
    assert data["by_category"][0]["name"] == "Groceries"
    assert data["monthly"][-1] == {"month": "Dec 2026", "total": 58.3} and len(data["monthly"]) == 6

    # 4. CSV export: file in S3 exports/, history row in RDS, pre-signed download
    r = client.post("/export", data={"csrf_token": csrf(client, "/export"), "scope": "month", "month": "2026-12"})
    assert r.status_code == 302 and "X-Amz-Signature" in r.headers["Location"]
    export_key, rows = one(db_conn, "SELECT s3_key, row_count FROM exports")
    assert export_key.startswith("exports/") and "expenses_2026-12_" in export_key and rows == 1
    body = s3.get_object(Bucket=BUCKET, Key=export_key)["Body"].read().decode("utf-8-sig")
    assert body.splitlines() == ["date,merchant,category,amount_rm,from_receipt",
                                 "2026-12-14,Maju Jaya,Groceries,58.30,yes"]


def test_invalid_upload_is_rejected_and_nothing_stored(client, db_conn, s3):
    register(client)
    r = upload(client, b"%PDF-1.4 not an image", name="receipt.pdf")
    assert r.status_code == 302 and r.headers["Location"].endswith("/scan")
    assert one(db_conn, "SELECT COUNT(*) FROM receipts")[0] == 0
    assert s3.list_objects_v2(Bucket=BUCKET).get("KeyCount", 0) == 0


def test_discard_receipt_removes_row_and_object(client, db_conn, s3, sample_receipt):
    register(client)
    upload(client, sample_receipt)
    receipt_id, key = one(db_conn, "SELECT id, s3_key FROM receipts")
    r = client.post(f"/receipts/{receipt_id}/discard", data={"csrf_token": csrf(client, f"/receipts/{receipt_id}/confirm")})
    assert r.status_code == 302
    assert one(db_conn, "SELECT COUNT(*) FROM receipts")[0] == 0
    assert s3.list_objects_v2(Bucket=BUCKET).get("KeyCount", 0) == 0


def test_manual_expense_edit_delete_and_validation(client, db_conn):
    register(client)
    other = one(db_conn, "SELECT id FROM categories WHERE name = 'Others'")[0]
    token = csrf(client, "/expenses/new")
    bad = client.post("/expenses/new", data={"csrf_token": token, "merchant": "", "amount": "-5",
                                             "expense_date": "nope", "category_id": other})
    text = bad.get_data(as_text=True)
    assert "Enter the shop name" in text and "greater than RM 0.00" in text and "valid date" in text

    client.post("/expenses/new", data={"csrf_token": token, "merchant": "Grab", "amount": "12.5",
                                      "expense_date": "2026-12-20", "category_id": other})
    expense_id, amount = one(db_conn, "SELECT id, amount FROM expenses")
    assert amount == Decimal("12.50")
    client.post(f"/expenses/{expense_id}/edit", data={"csrf_token": token, "merchant": "Grab", "amount": "13.00",
                                                      "expense_date": "2026-12-20", "category_id": other})
    assert one(db_conn, "SELECT amount FROM expenses")[0] == Decimal("13.00")
    client.post(f"/expenses/{expense_id}/delete", data={"csrf_token": token})
    assert one(db_conn, "SELECT COUNT(*) FROM expenses")[0] == 0


# ------------------------------------------------------------------ isolation
def test_users_cannot_see_each_others_data(app, db_conn, sample_receipt):
    a, b = app.test_client(), app.test_client()
    register(a, "a@example.com", "A")
    upload(a, sample_receipt)
    receipt_id = one(db_conn, "SELECT id FROM receipts")[0]
    other = one(db_conn, "SELECT id FROM categories WHERE name = 'Others'")[0]
    a.post(f"/receipts/{receipt_id}/confirm", data={
        "csrf_token": csrf(a, f"/receipts/{receipt_id}/confirm"), "merchant": "Shop",
        "amount": "10", "expense_date": "2026-12-01", "category_id": other})
    expense_id = one(db_conn, "SELECT id FROM expenses")[0]

    register(b, "b@example.com", "B")
    assert b.get(f"/receipts/{receipt_id}/confirm").status_code == 404
    assert b.get(f"/receipts/{receipt_id}/image").status_code == 404
    assert b.get(f"/expenses/{expense_id}/edit").status_code == 404
    assert b.post(f"/expenses/{expense_id}/delete", data={"csrf_token": csrf(b, "/dashboard")}).status_code == 404
    assert b.get("/api/summary?month=2026-12").get_json()["month_total"] == 0
    assert "Shop" not in b.get("/expenses?month=all").get_data(as_text=True)
    # a user's own custom category is not usable by someone else
    a.post("/categories", data={"csrf_token": csrf(a, "/budgets"), "name": "Pets", "color": "#123456"})
    pets = one(db_conn, "SELECT id FROM categories WHERE name = 'Pets'")[0]
    r = b.post("/expenses/new", data={"csrf_token": csrf(b, "/expenses/new"), "merchant": "Vet", "amount": "5",
                                      "expense_date": "2026-12-01", "category_id": pets})
    assert "Choose a category" in r.get_data(as_text=True)


def test_deleting_user_cascades(client, db_conn, sample_receipt):
    register(client)
    upload(client, sample_receipt)
    with db_conn.cursor() as cur:
        cur.execute("DELETE FROM users")
    for table in ("receipts", "expenses", "budgets", "exports"):
        assert one(db_conn, f"SELECT COUNT(*) FROM {table}")[0] == 0
    assert one(db_conn, "SELECT COUNT(*) FROM categories")[0] == 8       # defaults stay


# ------------------------------------------------------------------ health + load test
def test_health_endpoints(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.get_json()["status"] == "ok"
    assert client.get("/health/deep").status_code == 403
    deep = client.get("/health/deep", headers={"X-Test-Token": TOKEN})
    body = deep.get_json()
    assert deep.status_code == 200, body
    assert body["checks"]["database"]["ok"] and body["checks"]["s3"]["ok"] and body["checks"]["ocr"]["ok"]


def test_loadtest_endpoint(client, db_conn, sample_receipt):
    assert client.post("/loadtest/ocr").status_code == 403
    r = client.post("/loadtest/ocr", headers={"X-Test-Token": TOKEN},
                    data={"receipt": (io.BytesIO(sample_receipt), "r.png")}, content_type="multipart/form-data")
    assert r.status_code == 200 and r.get_json()["amount"] == "58.30"
    assert one(db_conn, "SELECT COUNT(*) FROM receipts")[0] == 0         # no data written


def test_upload_limit(client):
    register(client)
    big = b"x" * (8 * 1024 * 1024 + 10)
    r = client.post("/scan", data={"csrf_token": csrf(client, "/scan"), "receipt": (io.BytesIO(big), "big.jpg")},
                    content_type="multipart/form-data")
    assert r.status_code == 413


# ------------------------------------------------------------------ TLS to the database
def test_database_connection_uses_tls_with_given_ca(app, monkeypatch):
    """Regression: the RDS CA bundle must actually be used (it was ignored once)."""
    import os
    import pytest
    from app import db
    ca = os.environ.get("TEST_DB_SSL_CA")
    if not ca:
        pytest.skip("set TEST_DB_SSL_CA to the MySQL server's CA file to run this test")
    app.config.update(DB_SSL_CA=ca, DB_SSL_VERIFY_IDENTITY=False)   # local certs have no hostname
    with app.app_context():
        cipher = db.query("SHOW STATUS LIKE 'Ssl_cipher'", one=True)["Value"]
    assert cipher.startswith("TLS")
