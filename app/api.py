"""JSON API used by the dashboard charts (aggregate SQL queries on RDS)."""
from datetime import date
from decimal import Decimal

from flask import Blueprint, g, jsonify, request

from . import db
from .auth import login_required
from .views import month_range

bp = Blueprint("api", __name__, url_prefix="/api")


def _months_back(first, count):
    """The `count` month starts ending at `first`, oldest first."""
    months = []
    y, m = first.year, first.month
    for _ in range(count):
        months.append(date(y, m, 1))
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return list(reversed(months))


@bp.route("/summary")
@login_required
def summary():
    user_id = g.user["id"]
    first, nxt = month_range(request.args.get("month"))
    months = _months_back(first, 6)

    monthly = db.query(
        "SELECT DATE_FORMAT(expense_date, '%%Y-%%m') AS ym, SUM(amount) AS total "
        "FROM expenses WHERE user_id = %s AND expense_date >= %s AND expense_date < %s "
        "GROUP BY ym ORDER BY ym",
        (user_id, months[0], nxt),
    )
    by_month = {r["ym"]: r["total"] for r in monthly}

    by_category = db.query(
        "SELECT c.name, c.color, SUM(e.amount) AS total FROM expenses e "
        "JOIN categories c ON c.id = e.category_id "
        "WHERE e.user_id = %s AND e.expense_date >= %s AND e.expense_date < %s "
        "GROUP BY c.id, c.name, c.color ORDER BY total DESC",
        (user_id, first, nxt),
    )

    budgets = db.query(
        "SELECT c.name, c.color, b.monthly_limit, COALESCE(SUM(e.amount), 0) AS spent "
        "FROM budgets b JOIN categories c ON c.id = b.category_id "
        "LEFT JOIN expenses e ON e.category_id = b.category_id AND e.user_id = b.user_id "
        "  AND e.expense_date >= %s AND e.expense_date < %s "
        "WHERE b.user_id = %s GROUP BY b.id, c.name, c.color, b.monthly_limit ORDER BY c.name",
        (first, nxt, user_id),
    )

    recent = db.query(
        "SELECT e.id, e.merchant, e.amount, e.expense_date, c.name AS category, c.color, e.receipt_id "
        "FROM expenses e JOIN categories c ON c.id = e.category_id "
        "WHERE e.user_id = %s ORDER BY e.expense_date DESC, e.id DESC LIMIT 5",
        (user_id,),
    )

    month_total = sum((r["total"] for r in by_category), Decimal("0"))
    budget_total = sum((r["monthly_limit"] for r in budgets), Decimal("0"))
    receipt_count = db.query(
        "SELECT COUNT(*) AS n FROM receipts WHERE user_id = %s AND created_at >= %s AND created_at < %s",
        (user_id, first, nxt), one=True,
    )["n"]

    money = lambda v: float(v)  # noqa: E731  (JSON numbers; values are DECIMAL(10,2))
    return jsonify({
        "month": first.strftime("%Y-%m"),
        "month_total": money(month_total),
        "budget_total": money(budget_total),
        "receipt_count": receipt_count,
        "monthly": [{"month": m.strftime("%b %Y"), "total": money(by_month.get(m.strftime("%Y-%m"), 0))}
                    for m in months],
        "by_category": [{"name": r["name"], "color": r["color"], "total": money(r["total"])} for r in by_category],
        "budgets": [{"name": r["name"], "color": r["color"], "limit": money(r["monthly_limit"]),
                     "spent": money(r["spent"])} for r in budgets],
        "recent": [{"id": r["id"], "merchant": r["merchant"], "amount": money(r["amount"]),
                    "date": r["expense_date"].isoformat(), "category": r["category"], "color": r["color"],
                    "has_receipt": r["receipt_id"] is not None} for r in recent],
    })
