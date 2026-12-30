"""Configuration loading.

Locally (and in tests) every setting comes from environment variables.
On EC2, user data writes only AWS_REGION and SSM_PREFIX to /etc/snapspent/snapspent.env;
the app then reads the rest (including secrets) from SSM Parameter Store with the
instance role, so no password is stored in the AMI, the launch template or the code.

SSM parameter names are the setting names under the prefix, for example
/expense-tracker/DB_HOST or /expense-tracker/DB_PASSWORD (SecureString).
"""
import logging
import os

log = logging.getLogger(__name__)

# Settings that may come from SSM. Anything not found keeps its env/default value.
SSM_KEYS = (
    "DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD",
    "S3_BUCKET", "SECRET_KEY", "LOADTEST_TOKEN",
)

DEFAULTS = {
    "AWS_REGION": "us-east-1",
    "DB_HOST": "127.0.0.1",
    "DB_PORT": "3306",
    "DB_NAME": "snapspent",
    "DB_USER": "expense_app",
    "DB_PASSWORD": "",
    "DB_SSL_CA": "",                 # path to the RDS CA bundle; empty = no TLS (local dev only)
    "S3_BUCKET": "",
    "S3_ENDPOINT_URL": "",           # only for local testing against an S3 emulator
    "SECRET_KEY": "",
    "LOADTEST_TOKEN": "",
    "METRICS_ENABLED": "false",      # CloudWatch custom metrics (true on EC2)
    "METRICS_NAMESPACE": "ExpenseTracker",
    "OCR_TIMEOUT_SECONDS": "30",
    "OCR_LANG": "eng",
    "PRESIGNED_URL_SECONDS": "300",  # 5 minutes
    "SESSION_COOKIE_SECURE": "false",  # the ALB listener is HTTP only (no ACM cert in Learner Lab)
    "LOG_FILE": "",
}


def _truthy(value):
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _load_from_ssm(prefix, region):
    """Return {NAME: value} for every parameter under prefix (decrypted)."""
    import boto3
    from botocore.config import Config as BotoConfig

    client = boto3.client(
        "ssm", region_name=region,
        config=BotoConfig(connect_timeout=3, read_timeout=5, retries={"max_attempts": 3}),
    )
    values = {}
    paginator = client.get_paginator("get_parameters_by_path")
    for page in paginator.paginate(Path=prefix.rstrip("/"), WithDecryption=True, Recursive=False):
        for param in page["Parameters"]:
            name = param["Name"].rsplit("/", 1)[-1]
            values[name] = param["Value"]
    return values


def load_settings(overrides=None):
    """Build the Flask config dict: defaults < environment < SSM < explicit overrides."""
    settings = dict(DEFAULTS)
    for key in DEFAULTS:
        if key in os.environ:
            settings[key] = os.environ[key]
    settings["SSM_PREFIX"] = os.environ.get("SSM_PREFIX", "")

    if settings["SSM_PREFIX"]:
        found = _load_from_ssm(settings["SSM_PREFIX"], settings["AWS_REGION"])
        for key in SSM_KEYS:
            if key in found:
                settings[key] = found[key]
        missing = [k for k in ("DB_HOST", "DB_PASSWORD", "S3_BUCKET", "SECRET_KEY") if k not in found]
        if missing:
            log.warning("SSM prefix %s is missing: %s", settings["SSM_PREFIX"], ", ".join(missing))

    if overrides:
        settings.update(overrides)

    if not settings["SECRET_KEY"]:
        raise RuntimeError("SECRET_KEY is not set (env var or SSM parameter).")

    settings["DB_PORT"] = int(settings["DB_PORT"])
    settings["OCR_TIMEOUT_SECONDS"] = int(settings["OCR_TIMEOUT_SECONDS"])
    settings["PRESIGNED_URL_SECONDS"] = int(settings["PRESIGNED_URL_SECONDS"])
    settings["METRICS_ENABLED"] = _truthy(settings["METRICS_ENABLED"])
    settings["SESSION_COOKIE_SECURE"] = _truthy(settings["SESSION_COOKIE_SECURE"])
    return settings
