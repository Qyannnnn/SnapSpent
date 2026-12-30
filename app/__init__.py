"""SnapSpend: receipt-scanning expense tracker (CSC3074 Cloud Computing final project)."""
import logging
from datetime import timedelta
from logging.handlers import WatchedFileHandler

from flask import Flask, g, render_template, request
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.middleware.proxy_fix import ProxyFix

from . import aws, db
from .config import load_settings

csrf = CSRFProtect()
MAX_UPLOAD_BYTES = 8 * 1024 * 1024     # 8 MB in Flask; nginx allows 10 MB


def _setup_logging(app):
    fmt = logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
    handler = WatchedFileHandler(app.config["LOG_FILE"]) if app.config.get("LOG_FILE") else logging.StreamHandler()
    handler.setFormatter(fmt)
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)


def create_app(overrides=None):
    app = Flask(__name__)
    app.config.update(load_settings(overrides))
    app.config.update(
        MAX_CONTENT_LENGTH=MAX_UPLOAD_BYTES,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        WTF_CSRF_TIME_LIMIT=None,       # token lives as long as the session
    )
    _setup_logging(app)

    # Browser -> ALB -> nginx -> gunicorn: two proxies append to X-Forwarded-For.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=2, x_proto=1)

    instance_id, az = aws.instance_identity()
    app.config["INSTANCE_ID"] = instance_id
    app.config["AVAILABILITY_ZONE"] = az

    db.init_app(app)
    csrf.init_app(app)

    from .auth import bp as auth_bp, load_current_user
    from .views import bp as views_bp
    from .api import bp as api_bp
    from .health import bp as health_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(views_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(health_bp)
    csrf.exempt(health_bp)

    app.before_request(load_current_user)

    @app.context_processor
    def inject_globals():
        return {
            "current_user": g.get("user"),
            "served_by": app.config["INSTANCE_ID"],
            "served_az": app.config["AVAILABILITY_ZONE"],
        }

    @app.errorhandler(CSRFError)
    def csrf_error(e):
        return render_template("error.html", code=400, message="Your form expired. Please go back and try again."), 400

    @app.errorhandler(413)
    def too_large(e):
        return render_template("error.html", code=413, message="That file is too large. The limit is 8 MB."), 413

    @app.errorhandler(404)
    def not_found(e):
        return render_template("error.html", code=404, message="Page not found."), 404

    @app.errorhandler(500)
    def server_error(e):
        app.logger.exception("Unhandled error on %s %s", request.method, request.path)
        return render_template("error.html", code=500, message="Something went wrong. Please try again."), 500

    app.logger.info("SnapSpend started on %s (%s), db=%s, bucket=%s",
                    instance_id, az, app.config["DB_HOST"], app.config["S3_BUCKET"])
    return app
