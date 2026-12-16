"""In-memory print copies. Never create an invoice, receipt, sequence or payment."""

import json

from .billing_options import enabled
from .invoice_pdf import _generate_invoice_pdf_bytes
from .invoice_rendering import payment_summary, _invoice_payment_summary
from .invoice_services import get_invoice
from .receipt_services import get_payment_receipt
from .receipt_pdf import receipt_bytes


def invoice_copy(conn, invoice_id):
    if not enabled("copies"):
        raise ValueError("Updated copies are off.")
    result = get_invoice(conn, invoice_id, sync_draft_delivery=False)
    invoice, render = result["invoice"], result["render_model"]
    if invoice["status"] != "finalized":
        raise ValueError("Choose an issued, active invoice.")
    summary = render.get("account_summary")
    if not render.get("payment_summary") and summary and summary.get("current_invoice_paid_cents"):
        # Legacy invoices froze the amount applied but not necessarily the full tender.
        display = _invoice_payment_summary({**summary, "payment_details": []}, historical_copy=True)
        if display:
            display["rows"] = [("Amount Applied" if k == "Amount Paid" else k, v) for k, v in display["rows"]]
            render["payment_summary"] = display
    number = invoice["invoice_number"]
    return _generate_invoice_pdf_bytes(
        invoice,
        result["lines"],
        render_model=render,
        page_footer_label=f"Invoice {number} · Copy as issued",
        doc_title=f"Invoice {number} · Copy",
        document_title="INVOICE",
    )


def receipt_copy(conn, payment_id):
    if not enabled("copies"):
        raise ValueError("Updated copies are off.")
    record = get_payment_receipt(conn, payment_id)
    if not record:
        raise ValueError("Create a receipt before printing a copy.")
    snapshot = json.loads(record["snapshot_json"])
    if not snapshot.get("payment_summary"):
        rows = snapshot.get("allocations") or []
        # Only reconstruct a balance when every relevant line was frozen.
        complete = bool(rows) and all(
            type(r.get("remaining_balance_cents")) is int and type(r.get("amount_cents")) is int for r in rows
        )
        for invoice in {r.get("invoice_id") for r in rows if r.get("invoice_id")}:
            included = [r for r in rows if r.get("invoice_id") == invoice]
            expected = conn.execute(
                "SELECT invoice_line_item_id FROM invoice_line_items WHERE invoice_id=?", (invoice,)
            ).fetchall()
            if any(r.get("invoice_number") for r in included):
                complete = (
                    complete
                    and bool(expected)
                    and {r[0] for r in expected} == {r.get("invoice_line_item_id") for r in included}
                )
        if len({r.get("session_id") for r in rows}) != len(rows):
            complete = False
        balance = sum(r["remaining_balance_cents"] for r in rows) if complete else 0
        due = sum(r["amount_cents"] for r in rows) + balance if complete else 0
        held = snapshot.get("credit_cents") or 0
        info = payment_summary(
            due=due,
            received=snapshot["amount_cents"],
            balance=balance,
            credit=held,
            unapplied=max(0, (snapshot.get("unapplied_cents") or 0) - held),
            methods=[
                {
                    "method": snapshot.get("payment_method") or "",
                    "reference": snapshot.get("reference_number"),
                }
            ],
        )
        if not complete:
            info["rows"] = [r for r in info["rows"] if r[0] != "Total Due"]
            info["balance_display"] = "Unknown"
            info["note"] = info["note"].replace("Paid in full", "Payment received")
            info["note"] += ". Original balance unavailable."
        snapshot["payment_summary"] = info
    return receipt_bytes(snapshot, copy=True)
