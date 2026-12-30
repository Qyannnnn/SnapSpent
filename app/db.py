"""MySQL access with PyMySQL.

One connection per request (opened lazily, closed at teardown). Every query uses
parameters, never string building, so user input cannot change the SQL.
When DB_SSL_CA is set the connection uses TLS and verifies the RDS certificate.
"""
import pymysql
from flask import current_app, g


def _connect():
    cfg = current_app.config
    kwargs = dict(
        host=cfg["DB_HOST"],
        port=cfg["DB_PORT"],
        user=cfg["DB_USER"],
        password=cfg["DB_PASSWORD"],
        database=cfg["DB_NAME"],
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=False,
        connect_timeout=5,
        read_timeout=15,
        write_timeout=15,
    )
    if cfg.get("DB_SSL_CA"):
        # Pass the CA as ssl_ca, not inside an ssl={...} dict: when ssl_verify_* is also
        # given, PyMySQL replaces the dict and would fall back to the system CA store,
        # which does not contain the RDS root ("self-signed certificate in chain").
        kwargs["ssl_ca"] = cfg["DB_SSL_CA"]
        kwargs["ssl_verify_cert"] = True
        kwargs["ssl_verify_identity"] = cfg.get("DB_SSL_VERIFY_IDENTITY", True)
    return pymysql.connect(**kwargs)


def get_db():
    if "db" not in g:
        g.db = _connect()
    return g.db


def close_db(exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        try:
            if exc is not None:
                conn.rollback()
        finally:
            conn.close()


def query(sql, args=None, one=False):
    with get_db().cursor() as cur:
        cur.execute(sql, args or ())
        rows = cur.fetchall()
    if one:
        return rows[0] if rows else None
    return rows


def execute(sql, args=None):
    """Run an INSERT/UPDATE/DELETE inside the request transaction. Returns lastrowid."""
    with get_db().cursor() as cur:
        cur.execute(sql, args or ())
        return cur.lastrowid


def commit():
    get_db().commit()


def rollback():
    get_db().rollback()


def init_app(app):
    app.teardown_appcontext(close_db)
