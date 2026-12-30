"""AWS integration: S3 storage, CloudWatch custom metrics and EC2 instance metadata.

boto3 picks up short-lived credentials from the instance role (LabInstanceProfile)
through IMDSv2, so no access keys exist in the code or on disk.
"""
import logging
import threading
import urllib.request

import boto3
from botocore.config import Config as BotoConfig
from flask import current_app

log = logging.getLogger(__name__)

CONTENT_TYPES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp", "csv": "text/csv"}


# ---------------------------------------------------------------- clients
def _clients():
    app = current_app._get_current_object()
    cache = app.extensions.setdefault("snapspent_aws", {})
    if "s3" not in cache:
        region = app.config["AWS_REGION"]
        s3_kwargs = dict(
            region_name=region,
            config=BotoConfig(
                signature_version="s3v4",
                s3={"addressing_style": "virtual"},
                connect_timeout=3, read_timeout=10, retries={"max_attempts": 3},
            ),
        )
        if app.config.get("S3_ENDPOINT_URL"):
            s3_kwargs["endpoint_url"] = app.config["S3_ENDPOINT_URL"]
        cache["s3"] = boto3.client("s3", **s3_kwargs)
        cache["cloudwatch"] = boto3.client(
            "cloudwatch", region_name=region,
            config=BotoConfig(connect_timeout=2, read_timeout=3, retries={"max_attempts": 1}),
        )
    return cache


def s3():
    return _clients()["s3"]


# ---------------------------------------------------------------- S3
def put_object(key, body, content_type):
    """Upload with server-side encryption (SSE-S3, AES-256)."""
    s3().put_object(
        Bucket=current_app.config["S3_BUCKET"],
        Key=key,
        Body=body,
        ContentType=content_type,
        ServerSideEncryption="AES256",
    )


def delete_object(key):
    s3().delete_object(Bucket=current_app.config["S3_BUCKET"], Key=key)


def presigned_get_url(key, download_name=None):
    """A GET link that expires after PRESIGNED_URL_SECONDS (5 minutes by default)."""
    params = {"Bucket": current_app.config["S3_BUCKET"], "Key": key}
    if download_name:
        params["ResponseContentDisposition"] = f'attachment; filename="{download_name}"'
    return s3().generate_presigned_url(
        "get_object", Params=params, ExpiresIn=current_app.config["PRESIGNED_URL_SECONDS"]
    )


# ---------------------------------------------------------------- CloudWatch
def put_metrics(metrics):
    """Send custom metrics in a background thread so a slow CloudWatch call never delays a user.

    metrics: list of (name, value, unit), e.g. [("OCRLatency", 412, "Milliseconds")].
    """
    if not current_app.config["METRICS_ENABLED"]:
        return
    client = _clients()["cloudwatch"]
    namespace = current_app.config["METRICS_NAMESPACE"]
    data = [{"MetricName": n, "Value": float(v), "Unit": u} for n, v, u in metrics]

    def _send():
        try:
            client.put_metric_data(Namespace=namespace, MetricData=data)
        except Exception:  # metrics must never break the app
            log.warning("put_metric_data failed", exc_info=True)

    threading.Thread(target=_send, daemon=True).start()


# ---------------------------------------------------------------- instance metadata
def instance_identity():
    """Return (instance_id, availability_zone) via IMDSv2, or local fallbacks off EC2."""
    base = "http://169.254.169.254/latest"
    try:
        token_req = urllib.request.Request(
            f"{base}/api/token", method="PUT",
            headers={"X-aws-ec2-metadata-token-ttl-seconds": "300"},
        )
        token = urllib.request.urlopen(token_req, timeout=1).read().decode()
        headers = {"X-aws-ec2-metadata-token": token}

        def _get(path):
            req = urllib.request.Request(f"{base}/meta-data/{path}", headers=headers)
            return urllib.request.urlopen(req, timeout=1).read().decode()

        return _get("instance-id"), _get("placement/availability-zone")
    except Exception:
        import socket
        return socket.gethostname()[:50], "local"
