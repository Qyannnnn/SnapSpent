"""Health checks and the load-test endpoint.

/health        Shallow check for the ALB target group (process alive only). A short RDS
               blip must not mark every instance unhealthy and make the ASG replace them all.
/health/deep   Checks the whole pipeline from this instance: RDS query, S3 write/read/delete,
               and Tesseract. Used by loadtest/check_pipeline.sh (test T1).
/loadtest/ocr  Runs OCR on the posted image without writing to S3 or RDS. Used by
               loadtest/loadtest.py to create real CPU load for the scale-out test (T3).
Both test endpoints need the X-Test-Token header (LOADTEST_TOKEN from SSM).
"""
import hmac
import logging
import time

from flask import Blueprint, abort, current_app, jsonify, request

from . import aws, db, ocr

bp = Blueprint("health", __name__)
log = logging.getLogger(__name__)


def _require_token():
    expected = current_app.config.get("LOADTEST_TOKEN") or ""
    supplied = request.headers.get("X-Test-Token", "")
    if not expected or not hmac.compare_digest(expected, supplied):
        abort(403)


def _where():
    return {"instance": current_app.config["INSTANCE_ID"], "az": current_app.config["AVAILABILITY_ZONE"]}


@bp.route("/health")
def health():
    return jsonify(status="ok", **_where())


@bp.route("/health/deep")
def health_deep():
    _require_token()
    checks = {}
    ok = True

    start = time.perf_counter()
    try:
        users = db.query("SELECT COUNT(*) AS n FROM users", one=True)["n"]
        checks["database"] = {"ok": True, "users": users, "ms": round((time.perf_counter() - start) * 1000)}
    except Exception as exc:
        ok = False
        checks["database"] = {"ok": False, "error": type(exc).__name__}
        log.exception("deep health: database failed")

    start = time.perf_counter()
    key = f"healthcheck/{current_app.config['INSTANCE_ID']}.txt"
    payload = f"pipeline check {time.time()}".encode()
    try:
        aws.put_object(key, payload, "text/plain")
        body = aws.s3().get_object(Bucket=current_app.config["S3_BUCKET"], Key=key)["Body"].read()
        aws.delete_object(key)
        if body != payload:
            raise ValueError("S3 returned different bytes")
        checks["s3"] = {"ok": True, "ms": round((time.perf_counter() - start) * 1000)}
    except Exception as exc:
        ok = False
        checks["s3"] = {"ok": False, "error": type(exc).__name__}
        log.exception("deep health: S3 failed")

    try:
        checks["ocr"] = {"ok": True, "version": ocr.tesseract_version()}
    except Exception as exc:
        ok = False
        checks["ocr"] = {"ok": False, "error": type(exc).__name__}

    return jsonify(status="ok" if ok else "degraded", checks=checks, **_where()), (200 if ok else 503)


@bp.route("/loadtest/ocr", methods=["POST"])
def loadtest_ocr():
    _require_token()
    upload = request.files.get("receipt")
    data = upload.read() if upload else b""
    if not data:
        abort(400)
    try:
        ocr.inspect_image(data)
    except ocr.InvalidImage:
        abort(400)
    parsed, _, ocr_ms = ocr.process_receipt(
        data, lang=current_app.config["OCR_LANG"], timeout=current_app.config["OCR_TIMEOUT_SECONDS"])
    aws.put_metrics([("OCRLatency", ocr_ms, "Milliseconds")])
    return jsonify(ocr_ms=ocr_ms, amount=str(parsed["amount"]) if parsed["amount"] is not None else None, **_where())
