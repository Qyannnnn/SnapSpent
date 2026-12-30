"""Pages: dashboard, scan, confirm, expenses, budgets and CSV export."""
import csv
import io
import logging
import subprocess
import uuid
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import pymysql
from botocore.exceptions import BotoCoreError, ClientError
from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template,
                   request, url_for)

from . import aws, db, ocr
from .auth import login_required

bp = Blueprint("views", __name__)
log = logging.getLogger(__name__)
MAX_AMOUNT = Decimal("99999999.99")


# ------------------------------------------------------------------ helpers
def month_range(value):
    """'2026-12' -> (date(2026,12,1), date(2027,1,1)). Invalid/empty -> current month."""
    try:
        first = datetime.strptime(value or "", "%Y-%m").date()
    except ValueError:
        first = date.today().replace(day=1)
    nxt = date(first.year + (first.month == 12), first.month % 12 + 1, 1)
    return first, nxt


def user_categories(user_id):
    return db.query(
        "SELECT id, name, color, user_id FROM categories "
        "WHERE user_id IS NULL OR user_id = %s ORDER BY name",
        (user_id,),
    )


def owned_category(user_id, category_id):
    return db.query(
        "SELECT id, name FROM categories WHERE id = %s AND (user_id IS NULL OR user_id = %s)",
        (category_id, user_id), one=True,
    )


def owned_receipt(receipt_id):
    """Every lookup filters by the logged-in user, so users cannot read each other's data."""
    row = db.query("SELECT * FROM receipts WHERE id = %s AND user_id = %s", (receipt_id, g.user["id"]), one=True)
    if row is None:
        abort(404)
    return row


def owned_expense(expense_id):
    row = db.query("SELECT * FROM expenses WHERE id = %s AND user_id = %s", (expense_id, g.user["id"]), one=True)
    if row is None:
        abort(404)
    return row


def parse_expense_form(form, user_id):
    """Validate merchant, amount, date and category. Returns (values, errors)."""
    errors = []
    merchant = (form.get("merchant") or "").strip()
    if not 1 <= len(merchant) <= 100:
        errors.append("Enter the shop name (up to 100 characters).")
    try:
        amount = Decimal((form.get("amount") or "").replace(",", "").strip()).quantize(Decimal("0.01"))
        if not Decimal("0") < amount <= MAX_AMOUNT:
            raise InvalidOperation
    except (InvalidOperation, ValueError):
        amount = None
        errors.append("Enter an amount greater than RM 0.00.")
    expense_date = ocr.parse_date_input(form.get("expense_date"))
    if expense_date is None:
        errors.append("Enter a valid date.")
    category = None
    try:
        category = owned_category(user_id, int(form.get("category_id", "")))
    except ValueError:
        pass
    if category is None:
        errors.append("Choose a category.")
    values = {
        "merchant": merchant, "amount": amount, "expense_date": expense_date,
        "category_id": category["id"] if category else None,
    }
    return values, errors


def category_id_by_name(categories, name):
    for c in categories:
        if c["name"] == name:
            return c["id"]
    return None


# ------------------------------------------------------------------ dashboard
@bp.route("/")
def index():
    return redirect(url_for("views.dashboard") if g.user else url_for("auth.login"))


@bp.route("/dashboard")
@login_required
def dashboard():
    first, _ = month_range(request.args.get("month"))
    return render_template("dashboard.html", month=first.strftime("%Y-%m"), month_label=first.strftime("%B %Y"))


# ------------------------------------------------------------------ scan + confirm
@bp.route("/scan", methods=["GET", "POST"])
@login_required
def scan():
    if request.method == "GET":
        return render_template("scan.html")

    upload = request.files.get("receipt")
    data = upload.read() if upload else b""
    if not data:
        flash("Choose a receipt photo first.", "error")
        return redirect(url_for("views.scan"))
    try:
        ext = ocr.inspect_image(data)
    except ocr.InvalidImage as exc:
        flash(str(exc), "error")
        return redirect(url_for("views.scan"))

    user_id = g.user["id"]
    key = f"receipts/{user_id}/{uuid.uuid4().hex}.{ext}"
    try:
        aws.put_object(key, data, aws.CONTENT_TYPES[ext])
    except (BotoCoreError, ClientError):
        log.exception("S3 upload failed for %s", key)
        flash("We could not save the photo right now. Please try again.", "error")
        return redirect(url_for("views.scan"))

    parsed, text, ocr_ms = {"merchant": None, "amount": None, "date": None}, "", None
    try:
        parsed, text, ocr_ms = ocr.process_receipt(
            data, lang=current_app.config["OCR_LANG"], timeout=current_app.config["OCR_TIMEOUT_SECONDS"])
    except (subprocess.SubprocessError, OSError):
        log.exception("OCR failed for %s", key)
        flash("We could not read this receipt. Please fill in the details yourself.", "warning")

    try:
        receipt_id = db.execute(
            "INSERT INTO receipts (user_id, s3_key, ocr_text, ocr_merchant, ocr_amount, ocr_date, ocr_ms, processed_by) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (user_id, key, text[:60000], parsed["merchant"], parsed["amount"], parsed["date"], ocr_ms,
             current_app.config["INSTANCE_ID"]),
        )
        db.commit()
    except pymysql.MySQLError:
        db.rollback()
        log.exception("Saving receipt row failed; removing %s from S3", key)
        try:
            aws.delete_object(key)
        except (BotoCoreError, ClientError):
            log.exception("Cleanup of %s failed", key)
        flash("We could not save the receipt right now. Please try again.", "error")
        return redirect(url_for("views.scan"))

    if ocr_ms is not None:
        aws.put_metrics([
            ("OCRLatency", ocr_ms, "Milliseconds"),
            ("ReceiptsProcessed", 1, "Count"),
            ("OCRNoAmountFound", 0 if parsed["amount"] is not None else 1, "Count"),
        ])
    log.info("receipt %s user=%s ocr_ms=%s amount=%s", receipt_id, user_id, ocr_ms, parsed["amount"])
    return redirect(url_for("views.confirm_receipt", receipt_id=receipt_id))


@bp.route("/receipts/<int:receipt_id>/confirm", methods=["GET", "POST"])
@login_required
def confirm_receipt(receipt_id):
    receipt = owned_receipt(receipt_id)
    existing = db.query("SELECT id FROM expenses WHERE receipt_id = %s", (receipt_id,), one=True)
    if existing:
        return redirect(url_for("views.edit_expense", expense_id=existing["id"]))
    categories = user_categories(g.user["id"])

    if request.method == "POST":
        values, errors = parse_expense_form(request.form, g.user["id"])
        if not errors:
            try:
                db.execute(
                    "INSERT INTO expenses (user_id, category_id, receipt_id, merchant, amount, expense_date) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    (g.user["id"], values["category_id"], receipt_id, values["merchant"],
                     values["amount"], values["expense_date"]),
                )
                db.commit()
            except pymysql.err.IntegrityError:
                db.rollback()
                flash("This receipt has already been saved.", "warning")
                return redirect(url_for("views.expenses"))
            flash(f"Saved RM {values['amount']:,.2f} at {values['merchant']}.", "success")
            return redirect(url_for("views.dashboard"))
        for e in errors:
            flash(e, "error")
        form = request.form
    else:
        suggested = ocr.suggest_category(receipt["ocr_merchant"], receipt["ocr_text"] or "")
        form = {
            "merchant": receipt["ocr_merchant"] or "",
            "amount": f"{receipt['ocr_amount']:.2f}" if receipt["ocr_amount"] is not None else "",
            "expense_date": (receipt["ocr_date"] or date.today()).isoformat(),
            "category_id": str(category_id_by_name(categories, suggested or "Others") or ""),
        }
    return render_template("confirm.html", receipt=receipt, form=form, categories=categories)


@bp.route("/receipts/<int:receipt_id>/discard", methods=["POST"])
@login_required
def discard_receipt(receipt_id):
    receipt = owned_receipt(receipt_id)
    if db.query("SELECT id FROM expenses WHERE receipt_id = %s", (receipt_id,), one=True):
        flash("This receipt belongs to a saved expense.", "error")
        return redirect(url_for("views.expenses"))
    db.execute("DELETE FROM receipts WHERE id = %s AND user_id = %s", (receipt_id, g.user["id"]))
    db.commit()
    try:
        aws.delete_object(receipt["s3_key"])   # versioning keeps a copy for 30 days
    except (BotoCoreError, ClientError):
        log.exception("Deleting %s from S3 failed", receipt["s3_key"])
    flash("Receipt discarded.", "success")
    return redirect(url_for("views.scan"))


@bp.route("/receipts/<int:receipt_id>/image")
@login_required
def receipt_image(receipt_id):
    receipt = owned_receipt(receipt_id)             # ownership check before signing
    return redirect(aws.presigned_get_url(receipt["s3_key"]))


# ------------------------------------------------------------------ expenses
@bp.route("/expenses")
@login_required
def expenses():
    show_all = request.args.get("month") == "all"
    first, nxt = month_range(request.args.get("month"))
    sql = ("SELECT e.id, e.merchant, e.amount, e.expense_date, e.receipt_id, c.name AS category, c.color "
           "FROM expenses e JOIN categories c ON c.id = e.category_id WHERE e.user_id = %s")
    args = [g.user["id"]]
    if not show_all:
        sql += " AND e.expense_date >= %s AND e.expense_date < %s"
        args += [first, nxt]
    rows = db.query(sql + " ORDER BY e.expense_date DESC, e.id DESC", args)
    total = sum((r["amount"] for r in rows), Decimal("0"))
    return render_template("expenses.html", rows=rows, total=total, show_all=show_all,
                           month=first.strftime("%Y-%m"), month_label=first.strftime("%B %Y"))


@bp.route("/expenses/new", methods=["GET", "POST"])
@login_required
def new_expense():
    categories = user_categories(g.user["id"])
    if request.method == "POST":
        values, errors = parse_expense_form(request.form, g.user["id"])
        if not errors:
            db.execute(
                "INSERT INTO expenses (user_id, category_id, merchant, amount, expense_date) VALUES (%s, %s, %s, %s, %s)",
                (g.user["id"], values["category_id"], values["merchant"], values["amount"], values["expense_date"]),
            )
            db.commit()
            flash(f"Saved RM {values['amount']:,.2f} at {values['merchant']}.", "success")
            return redirect(url_for("views.expenses"))
        for e in errors:
            flash(e, "error")
        form = request.form
    else:
        form = {"merchant": "", "amount": "", "expense_date": date.today().isoformat(),
                "category_id": str(category_id_by_name(categories, "Others") or "")}
    return render_template("expense_form.html", form=form, categories=categories, title="Add expense", expense=None)


@bp.route("/expenses/<int:expense_id>/edit", methods=["GET", "POST"])
@login_required
def edit_expense(expense_id):
    expense = owned_expense(expense_id)
    categories = user_categories(g.user["id"])
    if request.method == "POST":
        values, errors = parse_expense_form(request.form, g.user["id"])
        if not errors:
            db.execute(
                "UPDATE expenses SET category_id = %s, merchant = %s, amount = %s, expense_date = %s "
                "WHERE id = %s AND user_id = %s",
                (values["category_id"], values["merchant"], values["amount"], values["expense_date"],
                 expense_id, g.user["id"]),
            )
            db.commit()
            flash("Expense updated.", "success")
            return redirect(url_for("views.expenses", month=values["expense_date"].strftime("%Y-%m")))
        for e in errors:
            flash(e, "error")
        form = request.form
    else:
        form = {"merchant": expense["merchant"], "amount": f"{expense['amount']:.2f}",
                "expense_date": expense["expense_date"].isoformat(), "category_id": str(expense["category_id"])}
    return render_template("expense_form.html", form=form, categories=categories, title="Edit expense", expense=expense)


@bp.route("/expenses/<int:expense_id>/delete", methods=["POST"])
@login_required
def delete_expense(expense_id):
    owned_expense(expense_id)
    db.execute("DELETE FROM expenses WHERE id = %s AND user_id = %s", (expense_id, g.user["id"]))
    db.commit()
    flash("Expense deleted.", "success")
    return redirect(url_for("views.expenses"))


# ------------------------------------------------------------------ budgets + categories
@bp.route("/budgets", methods=["GET", "POST"])
@login_required
def budgets():
    user_id = g.user["id"]
    categories = user_categories(user_id)
    if request.method == "POST":
        errors = []
        for c in categories:
            raw = (request.form.get(f"limit_{c['id']}") or "").replace(",", "").strip()
            if raw == "":
                db.execute("DELETE FROM budgets WHERE user_id = %s AND category_id = %s", (user_id, c["id"]))
                continue
            try:
                limit = Decimal(raw).quantize(Decimal("0.01"))
                if not Decimal("0") < limit <= MAX_AMOUNT:
                    raise InvalidOperation
            except InvalidOperation:
                errors.append(f"Budget for {c['name']} must be a number above 0.")
                continue
            db.execute(
                "INSERT INTO budgets (user_id, category_id, monthly_limit) VALUES (%s, %s, %s) AS new "
                "ON DUPLICATE KEY UPDATE monthly_limit = new.monthly_limit",
                (user_id, c["id"], limit),
            )
        if errors:
            db.rollback()
            for e in errors:
                flash(e, "error")
        else:
            db.commit()
            flash("Budgets saved.", "success")
            return redirect(url_for("views.budgets"))

    first, nxt = month_range(None)
    rows = db.query(
        "SELECT c.id, c.name, c.color, c.user_id, b.monthly_limit, "
        "  COALESCE((SELECT SUM(e.amount) FROM expenses e WHERE e.user_id = %s AND e.category_id = c.id "
        "            AND e.expense_date >= %s AND e.expense_date < %s), 0) AS spent "
        "FROM categories c LEFT JOIN budgets b ON b.category_id = c.id AND b.user_id = %s "
        "WHERE c.user_id IS NULL OR c.user_id = %s ORDER BY c.name",
        (user_id, first, nxt, user_id, user_id),
    )
    return render_template("budgets.html", rows=rows, month_label=first.strftime("%B %Y"))


@bp.route("/categories", methods=["POST"])
@login_required
def create_category():
    name = (request.form.get("name") or "").strip()
    color = (request.form.get("color") or "#64748b").strip()
    if not 1 <= len(name) <= 50:
        flash("Category name must be 1 to 50 characters.", "error")
    elif not (len(color) == 7 and color.startswith("#") and all(ch in "0123456789abcdefABCDEF" for ch in color[1:])):
        flash("Choose a valid colour.", "error")
    elif any(c["name"].lower() == name.lower() for c in user_categories(g.user["id"])):
        flash("You already have a category with that name.", "error")
    else:
        db.execute("INSERT INTO categories (user_id, name, color) VALUES (%s, %s, %s)", (g.user["id"], name, color))
        db.commit()
        flash(f"Category “{name}” added.", "success")
    return redirect(url_for("views.budgets"))


# ------------------------------------------------------------------ CSV export
@bp.route("/export", methods=["GET", "POST"])
@login_required
def export():
    user_id = g.user["id"]
    if request.method == "POST":
        scope = request.form.get("scope", "month")
        sql = ("SELECT e.expense_date, e.merchant, c.name AS category, e.amount, e.receipt_id "
               "FROM expenses e JOIN categories c ON c.id = e.category_id WHERE e.user_id = %s")
        args = [user_id]
        if scope == "all":
            label = "all"
        else:
            first, nxt = month_range(request.form.get("month"))
            label = first.strftime("%Y-%m")
            sql += " AND e.expense_date >= %s AND e.expense_date < %s"
            args += [first, nxt]
        rows = db.query(sql + " ORDER BY e.expense_date, e.id", args)

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["date", "merchant", "category", "amount_rm", "from_receipt"])
        for r in rows:
            writer.writerow([r["expense_date"].isoformat(), r["merchant"], r["category"],
                             f"{r['amount']:.2f}", "yes" if r["receipt_id"] else "no"])
        filename = f"expenses_{label}_{datetime.now().strftime('%Y%m%d%H%M%S')}.csv"
        key = f"exports/{user_id}/{filename}"
        try:
            aws.put_object(key, buf.getvalue().encode("utf-8-sig"), "text/csv")   # BOM: opens cleanly in Excel
        except (BotoCoreError, ClientError):
            log.exception("CSV upload failed")
            flash("We could not create the export right now. Please try again.", "error")
            return redirect(url_for("views.export"))
        db.execute("INSERT INTO exports (user_id, s3_key, row_count) VALUES (%s, %s, %s)", (user_id, key, len(rows)))
        db.commit()
        return redirect(aws.presigned_get_url(key, download_name=filename))

    history = db.query(
        "SELECT id, s3_key, row_count, created_at FROM exports WHERE user_id = %s ORDER BY created_at DESC, id DESC LIMIT 10",
        (user_id,),
    )
    return render_template("export.html", history=history, month=date.today().strftime("%Y-%m"))


@bp.route("/exports/<int:export_id>/download")
@login_required
def download_export(export_id):
    row = db.query("SELECT s3_key FROM exports WHERE id = %s AND user_id = %s", (export_id, g.user["id"]), one=True)
    if row is None:
        abort(404)
    return redirect(aws.presigned_get_url(row["s3_key"], download_name=row["s3_key"].rsplit("/", 1)[-1]))
