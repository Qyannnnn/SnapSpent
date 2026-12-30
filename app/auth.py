"""Registration, login and logout.

Passwords are hashed with scrypt (Werkzeug). Login state is a signed session cookie
(HttpOnly, SameSite=Lax) whose key comes from SSM, so every instance behind the ALB
accepts it and no sticky sessions are needed.
"""
import functools
import re

import pymysql
from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from . import db

bp = Blueprint("auth", __name__)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# A real hash for a password nobody has: lets failed logins for unknown emails take the same time.
_DUMMY_HASH = generate_password_hash("not-a-real-password")


def load_current_user():
    user_id = session.get("user_id")
    g.user = None
    if user_id is not None:
        g.user = db.query("SELECT id, email, display_name FROM users WHERE id = %s", (user_id,), one=True)
        if g.user is None:
            session.clear()


def login_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("user") is None:
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def _safe_next(target):
    return target if target and target.startswith("/") and not target.startswith("//") else url_for("views.dashboard")


@bp.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("views.dashboard"))
    form = {"email": "", "display_name": ""}
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        name = request.form.get("display_name", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm", "")
        form = {"email": email, "display_name": name}
        errors = []
        if not EMAIL_RE.match(email) or len(email) > 255:
            errors.append("Enter a valid email address.")
        if not 1 <= len(name) <= 100:
            errors.append("Enter your name (up to 100 characters).")
        if len(password) < 8:
            errors.append("Password must be at least 8 characters.")
        if password != confirm:
            errors.append("Passwords do not match.")
        if not errors:
            try:
                user_id = db.execute(
                    "INSERT INTO users (email, display_name, password_hash) VALUES (%s, %s, %s)",
                    (email, name, generate_password_hash(password)),
                )
                db.commit()
            except pymysql.err.IntegrityError:
                db.rollback()
                errors.append("An account with this email already exists.")
            else:
                session.clear()
                session.permanent = True
                session["user_id"] = user_id
                flash(f"Welcome to SnapSpend, {name}!", "success")
                return redirect(url_for("views.dashboard"))
        for e in errors:
            flash(e, "error")
    return render_template("register.html", form=form)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("views.dashboard"))
    email = ""
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = db.query("SELECT id, password_hash FROM users WHERE email = %s", (email,), one=True)
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session.permanent = True
            session["user_id"] = user["id"]
            return redirect(_safe_next(request.args.get("next")))
        if not user:
            check_password_hash(_DUMMY_HASH, password)
        flash("Wrong email or password.", "error")
    return render_template("login.html", email=email)


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have logged out.", "success")
    return redirect(url_for("auth.login"))
