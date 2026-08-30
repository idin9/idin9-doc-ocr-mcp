"""Lightweight multi-user web UI for human review of low-confidence invoices."""

from __future__ import annotations

import json
import os
from typing import Optional

from flask import (
    Flask,
    redirect,
    render_template_string,
    request,
    url_for,
)

from .config import settings
from .storage.db import Database

db = Database()
app = Flask(__name__)

LIST_TPL = """
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>idin9 Review Queue</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
</head>
<body class="bg-light">
<nav class="navbar navbar-dark bg-dark">
  <div class="container">
    <span class="navbar-brand mb-0 h1">idin9-doc-ocr-mcp &mdash; Review Queue</span>
  </div>
</nav>
<div class="container py-4">
  {% if not rows %}
    <div class="alert alert-success">No invoices awaiting review. Queue is clear.</div>
  {% else %}
    <p class="text-muted">{{ rows|length }} invoice(s) need confirmation.</p>
    <table class="table table-striped table-hover bg-white shadow-sm">
      <thead>
        <tr>
          <th>ID</th><th>Invoice #</th><th>Supplier</th><th>Capture %</th>
          <th>Created</th><th></th>
        </tr>
      </thead>
      <tbody>
      {% for r in rows %}
        <tr>
          <td>{{ r.id }}</td>
          <td>{{ r.invoice_number or '—' }}</td>
          <td>{{ r.supplier_name or '—' }}</td>
          <td>
            <span class="badge bg-warning text-dark">{{ r.capture_rate }}</span>
          </td>
          <td>{{ r.created_at }}</td>
          <td><a class="btn btn-sm btn-primary" href="{{ url_for('review_detail', invoice_id=r.id) }}">Review</a></td>
        </tr>
      {% endfor %}
      </tbody>
    </table>
  {% endif %}
</div>
</body>
</html>
"""

DETAIL_TPL = """
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Review #{{ row.id }}</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
</head>
<body class="bg-light">
<nav class="navbar navbar-dark bg-dark">
  <div class="container">
    <a class="navbar-brand mb-0 h1" href="{{ url_for('review_list') }}">&larr; Queue</a>
  </div>
</nav>
<div class="container py-4">
  <div class="card shadow-sm mb-3">
    <div class="card-body">
      <h5 class="card-title">Invoice #{{ row.id }} &mdash; {{ row.invoice_number or 'unknown' }}</h5>
      <span class="badge bg-warning text-dark">capture {{ row.capture_rate }}%</span>
      <span class="badge bg-secondary">status {{ row.status }}</span>
      <p class="text-muted mt-2 mb-0">File: {{ row.file_path }}</p>
    </div>
  </div>

  <form method="post" class="card shadow-sm mb-3">
    <div class="card-body">
      <h6>Reviewer</h6>
      <input class="form-control mb-3" name="reviewer" value="{{ reviewer }}" placeholder="Your name" required>

      <h6>Header</h6>
      <div class="row g-2 mb-3">
        <div class="col-md-4"><label class="form-label">Invoice #</label><input class="form-control" name="invoiceNumber" value="{{ d.invoiceNumber or '' }}"></div>
        <div class="col-md-4"><label class="form-label">Date</label><input class="form-control" name="invoiceDate" value="{{ d.invoiceDate or '' }}"></div>
        <div class="col-md-4"><label class="form-label">Currency</label><input class="form-control" name="currency" value="{{ d.currency or '' }}"></div>
      </div>

      <h6>Supplier</h6>
      <div class="row g-2 mb-3">
        <div class="col-md-5"><label class="form-label">Name</label><input class="form-control" name="supplier_name" value="{{ d.supplier.name or '' }}"></div>
        <div class="col-md-4"><label class="form-label">Tax ID</label><input class="form-control" name="supplier_taxId" value="{{ d.supplier.taxId or '' }}"></div>
        <div class="col-md-3"><label class="form-label">Address</label><input class="form-control" name="supplier_address" value="{{ d.supplier.address or '' }}"></div>
      </div>

      <h6>Buyer</h6>
      <div class="row g-2 mb-3">
        <div class="col-md-5"><label class="form-label">Name</label><input class="form-control" name="buyer_name" value="{{ d.buyer.name or '' }}"></div>
        <div class="col-md-4"><label class="form-label">Tax ID</label><input class="form-control" name="buyer_taxId" value="{{ d.buyer.taxId or '' }}"></div>
        <div class="col-md-3"><label class="form-label">Address</label><input class="form-control" name="buyer_address" value="{{ d.buyer.address or '' }}"></div>
      </div>

      <h6>Summary</h6>
      <div class="row g-2 mb-3">
        <div class="col-md-4"><label class="form-label">Sub Total</label><input class="form-control" name="subTotal" value="{{ d.summary.subTotal or '' }}"></div>
        <div class="col-md-4"><label class="form-label">Tax</label><input class="form-control" name="taxTotal" value="{{ d.summary.taxTotal or '' }}"></div>
        <div class="col-md-4"><label class="form-label">Grand Total</label><input class="form-control" name="grandTotal" value="{{ d.summary.grandTotal or '' }}"></div>
      </div>

      <h6>Notes</h6>
      <textarea class="form-control mb-3" name="notes" rows="2" placeholder="Optional review notes"></textarea>

      <div class="d-flex gap-2">
        <button class="btn btn-success" name="action" value="confirm">Confirm as correct</button>
        <button class="btn btn-danger" name="action" value="reject">Reject as bad</button>
      </div>
    </div>
  </form>

  <div class="card shadow-sm">
    <div class="card-header">Extracted raw text</div>
    <div class="card-body"><pre class="mb-0" style="white-space:pre-wrap;">{{ row.raw_text }}</pre></div>
  </div>
</div>
</body>
</html>
"""


def _load_record(row: dict) -> dict:
    if row.get("extracted_json"):
        try:
            return json.loads(row["extracted_json"])
        except (ValueError, TypeError):
            return {}
    return {}


@app.route("/")
def index():
    return redirect(url_for("review_list"))


@app.route("/review")
def review_list():
    rows = db.list_reviews(limit=200)
    return render_template_string(LIST_TPL, rows=rows)


@app.route("/review/<int:invoice_id>", methods=["GET"])
def review_detail(invoice_id: int):
    row = db.get_record(invoice_id=invoice_id)
    if not row:
        return "Not found", 404
    reviewer = request.cookies.get("reviewer", "")
    data = _load_record(row)
    return render_template_string(DETAIL_TPL, row=row, d=data, reviewer=reviewer)


@app.route("/review/<int:invoice_id>", methods=["POST"])
def review_submit(invoice_id: int):
    action = request.form.get("action", "")
    reviewer = request.form.get("reviewer") or "anonymous"
    notes = request.form.get("notes")

    corrected: Optional[dict] = None
    if action == "confirm":
        corrected = {
            "invoiceNumber": request.form.get("invoiceNumber"),
            "invoiceDate": request.form.get("invoiceDate"),
            "currency": request.form.get("currency"),
            "supplier_name": request.form.get("supplier_name"),
            "supplier_taxId": request.form.get("supplier_taxId"),
            "buyer_name": request.form.get("buyer_name"),
            "buyer_taxId": request.form.get("buyer_taxId"),
            "capture_rate": 100.0,
        }
        try:
            row = db.get_record(invoice_id=invoice_id) or {}
            existing = (
                json.loads(row["extracted_json"]) if row.get("extracted_json") else {}
            )
            supplier = dict(existing.get("supplier", {}))
            buyer = dict(existing.get("buyer", {}))
            supplier.update(
                {
                    "name": corrected["supplier_name"],
                    "taxId": corrected["supplier_taxId"],
                    "address": request.form.get("supplier_address"),
                }
            )
            buyer.update(
                {
                    "name": corrected["buyer_name"],
                    "taxId": corrected["buyer_taxId"],
                    "address": request.form.get("buyer_address"),
                }
            )
            summary = dict(existing.get("summary", {}))
            summary.update(
                {
                    "subTotal": float(request.form.get("subTotal") or 0),
                    "taxTotal": float(request.form.get("taxTotal") or 0),
                    "grandTotal": float(request.form.get("grandTotal") or 0),
                }
            )
            merged = dict(existing)
            merged.update(
                {
                    "invoiceNumber": corrected["invoiceNumber"],
                    "invoiceDate": corrected["invoiceDate"],
                    "currency": corrected["currency"],
                    "supplier": supplier,
                    "buyer": buyer,
                    "summary": summary,
                }
            )
            corrected = merged
        except (ValueError, TypeError):
            pass

    db.apply_review(invoice_id, action, reviewer, notes=notes, corrected=corrected)
    response = redirect(url_for("review_list"))
    response.set_cookie("reviewer", reviewer, max_age=60 * 60 * 24 * 30)
    return response


def main() -> None:
    port = int(os.getenv("WEBUI_PORT", "8080"))
    app.run(host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
