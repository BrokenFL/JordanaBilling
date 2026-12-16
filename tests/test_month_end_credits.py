"""Fictional records only. Exercise Test.47 against disposable databases."""
import json
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfReader
import test_approval_staging as fixtures
import test_month_close as calendar_fixtures
from jordana_invoice import db, invoice_services as invoices, payment_services as payments
from jordana_invoice.financial_summary import get_financial_summary
from jordana_invoice.month_close import get_month_close_report
from jordana_invoice.receipt_services import preview_payment_receipt


class CreditTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ApprovalStagingTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.conn = self.fixture.conn
        self.payer = self.fixture.party["billing_party_id"]
        self.root = self.fixture.root / "Invoices"
        self.reports = patch.dict("os.environ", {"JORDANA_INVOICES_DIR":str(self.root),
                                                 "JORDANA_REPORTS_DIR":str(self.fixture.root / "Reports")})
        self.reports.start()
        self.addCleanup(self.reports.stop)

    def approve(self, day, received=None, credit=0):
        cid = self.fixture._import_candidate(day, "Avery Stone | 60 | Office", f"{day}T10:00:00-04:00")
        payload = fixtures.approval_payload(self.fixture.person["person_id"], self.payer)
        if received:
            payload.update(payment_status="paid_at_session", payment_date=day, payment_method="cash",
                           amount_received=received, confirmed_credit_cents=credit)
        self.last_approval = (cid, json.dumps(payload).encode())
        response = self.fixture._approve_via_http(*self.last_approval)
        self.assertEqual(response["status"], 200, response["payload"].get("error"))
        sid = response["payload"]["session"]["id"]
        line = self.conn.execute("SELECT invoice_id FROM invoice_line_items WHERE source_session_id=?", (sid,)).fetchone()
        return line[0] if line else None

    def post(self, path, **kwargs):
        handler, result = self.fixture._handler(path, body=json.dumps(kwargs).encode())
        handler.do_POST()
        return result

    def credit(self, cents, key="unique"):
        return self.post("/api/credits", billing_party_id=self.payer, amount_cents=cents, payment_date="2026-04-28",
                         payment_method="check", request_id=key)

    def available(self):
        return sum(c["available_cents"] for c in payments.available_credits(self.conn, self.payer))

    def finalize(self, inv, **kwargs):
        return invoices.finalize_invoice(self.conn, inv, pdf_root=self.root, **kwargs)

    def document(self, final):
        return " ".join(page.extract_text() for page in PdfReader(final["invoice"]["pdf_path"]).pages)

    def test_overpayment_requires_explicit_amount_and_spends_once(self):
        first = self.approve("2026-04-08")
        old = self.finalize(first)
        path = Path(old["invoice"]["pdf_path"])
        original = path.read_bytes()
        params = dict(amount_cents=20000, payment_method="cash", payment_date="2026-04-10")
        endpoint = f"/api/invoices/{first}/payments"
        self.assertEqual(self.post(endpoint, **params)["status"], 400)
        self.assertEqual(self.post(endpoint, **params, confirmed_credit_cents=1)["status"], 400)
        response = self.post(endpoint, **params, confirmed_credit_cents=5000)
        self.assertEqual(response["status"], 200)
        pid = response["payload"]["payment"]["payment_id"]
        self.assertEqual(preview_payment_receipt(self.conn, pid)["snapshot"]["credit_cents"], 5000)
        self.assertEqual(self.available(), 5000)
        self.assertEqual(get_financial_summary(self.conn, "2026-04")["payments_received_for_month_cents"], 20000)
        next_id = self.approve("2026-05-08")
        quote = invoices.preview_finalization(self.conn, next_id)
        self.assertEqual(quote["render_model"]["account_summary"]["current_invoice_balance_cents"], 10000)
        self.assertEqual(self.available(), 5000)
        final = self.finalize(next_id, expected_credit_cents=5000)
        self.assertEqual(self.finalize(next_id)["invoice"]["invoice_number"], final["invoice"]["invoice_number"])
        self.assertEqual(self.available(), 0)
        self.assertEqual(final["invoice"]["balance_cents"], 10000)
        self.assertIn("Previous Credit Applied", self.document(final))
        self.assertIn("-$50.00", self.document(final))
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(get_financial_summary(self.conn, "2026-05")["payments_received_for_month_cents"], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM payments").fetchone()[0], 1)
        self.assertEqual(get_financial_summary(self.conn, "2026-05")["payments_applied_cents"], 5000)
        late = preview_payment_receipt(self.conn, pid)["snapshot"]["payment_summary"]
        self.assertEqual(dict(late["rows"]), {"Total Due": "$150.00", "Amount Paid": "$200.00",
                                              "Credit Applied to Later Visits": "$50.00"})
        self.assertEqual(late["credit_display"], "")
        self.assertEqual(late["balance_display"], "$0.00")
        invoices.void_invoice(self.conn, next_id, "Fictional correction")
        self.assertEqual(self.available(), 5000)

    def test_held_credit_and_partial_carryover_after_restart(self):
        self.assertEqual(self.credit(19500)["status"], 200)
        self.assertEqual(self.credit(19500)["status"], 400)
        first = self.approve("2026-04-12")
        skip = invoices.preview_finalization(self.conn, first, data={"apply_credit":False})
        self.assertEqual(skip["render_model"]["account_summary"]["credit_applied_cents"], 0)
        self.assertEqual(self.finalize(first, apply_credit=False)["invoice"]["paid_cents"], 0)
        self.assertEqual(self.available(), 19500)
        second = self.approve("2026-05-12")
        self.assertEqual(self.finalize(second)["invoice"]["paid_cents"], 15000)
        self.assertEqual(self.available(), 4500)
        reopened = db.connect(self.fixture.db_path)
        self.addCleanup(reopened.close)
        self.assertEqual(payments.available_credits(reopened, self.payer)[0]["available_cents"], 4500)
        self.assertFalse(payments.available_credits(reopened, "different-payer"))
        third = self.approve("2026-06-12")
        self.assertEqual(self.finalize(third)["invoice"]["balance_cents"], 10500)
        self.assertEqual(self.available(), 0)

    def test_preview_change_and_pdf_failure_do_not_spend_credit(self):
        draft = self.approve("2026-05-08")
        self.credit(5000)
        with self.assertRaisesRegex(ValueError, "credit changed"):
            self.finalize(draft, expected_credit_cents=0)
        with patch("jordana_invoice.invoice_services.generate_invoice_pdf", side_effect=OSError):
            with self.assertRaises(OSError):
                self.finalize(draft)
        self.assertEqual(self.available(), 5000)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM payment_allocations").fetchone()[0], 0)
        self.assertEqual(invoices.get_invoice(self.conn, draft)["invoice"]["status"], "draft")

    def test_paid_and_unpaid_visits_do_not_double_count_same_invoice_overpayment(self):
        self.credit(2500)
        draft = self.approve("2026-05-09")
        self.assertEqual(self.approve("2026-05-11", "200.00", 5000), draft)
        preview = invoices.preview_finalization(self.conn, draft)["render_model"]["payment_summary"]
        self.assertEqual(dict(preview["rows"]), {"Current Charges": "$300.00",
                         "Previous Credit Applied": "-$25.00", "Total Due": "$275.00", "Amount Paid": "$200.00"})
        self.assertEqual(preview["balance_display"], "$75.00")
        self.assertEqual(preview["credit_display"], "")
        self.assertEqual(self.available(), 7500)
        final = self.finalize(draft)
        self.assertEqual(final["render_model"]["payment_summary"], preview)
        self.assertEqual(self.available(), 0)

    def test_print_single_visit_retry_and_mixed_month(self):
        original = self.approve("2026-05-09")
        self.assertEqual(self.approve("2026-05-11", "200.00", 5000), original)
        pid = payments.available_credits(self.conn)[0]["payment_id"]
        action = f"/api/payments/{pid}/paid-invoice"
        self.assertEqual(self.post(action, confirmed=False)["status"], 400)
        with patch("jordana_invoice.invoice_services.generate_invoice_pdf", side_effect=OSError):
            with self.assertRaises(OSError):
                self.finalize("", paid_visit_payment_id=pid)
        self.assertEqual(len(invoices.get_invoice(self.conn, original)["lines"]), 2)
        response = self.post(action, confirmed=True)
        self.assertEqual(response["status"], 200)
        final = response["payload"]
        self.assertEqual(len(final["lines"]), 1)
        self.assertEqual(final["invoice"]["balance_cents"], 0)
        self.assertIn("Paid in full by Cash", self.document(final))
        self.assertIn("Total Due $150.00 Amount Paid $200.00", " ".join(self.document(final).split()))
        self.assertIn("Balance Due $0.00 Credit for Future Visits $50.00", " ".join(self.document(final).split()))
        self.assertNotIn("Please make checks", self.document(final))
        self.assertEqual(self.post(action, confirmed=True)["payload"]["invoice"]["invoice_id"],
                         final["invoice"]["invoice_id"])
        remaining = invoices.get_invoice(self.conn, original)
        self.assertEqual(len(remaining["lines"]), 1)
        self.assertEqual(remaining["invoice"]["status"], "draft")
        self.assertEqual(self.finalize(original)["invoice"]["balance_cents"], 10000)
        self.assertEqual(self.fixture._approve_via_http(*self.last_approval)["status"], 200)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM payments").fetchone()[0], 1)

    def test_paid_visit_after_staging_warning(self):
        with patch("jordana_invoice.review_server.stage_approved_sessions_to_monthly_drafts", side_effect=OSError):
            self.assertIsNone(self.approve("2026-05-15", "150.00"))
        pid = self.conn.execute("SELECT payment_id FROM payments").fetchone()[0]
        response = self.post(f"/api/payments/{pid}/paid-invoice", confirmed=True)
        self.assertEqual(response["status"], 200, response["payload"].get("error"))
        self.assertEqual(response["payload"]["invoice"]["balance_cents"], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM payment_allocations").fetchone()[0], 1)

    def test_same_display_name_is_not_the_same_payer(self):
        other = fixtures.create_billing_party(self.conn, {"billing_name": "Avery Stone"})
        original = self.payer
        self.payer = other["billing_party_id"]
        self.assertNotEqual(self.payer, original)
        self.assertEqual(self.credit(3500)["status"], 200)
        self.payer = original
        draft = self.approve("2026-05-03")
        self.assertEqual(self.finalize(draft)["invoice"]["balance_cents"], 15000)
        self.assertEqual(payments.available_credits(self.conn, other["billing_party_id"])[0]["available_cents"], 3500)

    def test_manual_application_charges_credit_once_and_reversal_restores_only_credit(self):
        draft = self.approve("2026-05-03")
        self.finalize(draft)
        pid = self.credit(3500)["payload"]["payment_id"]
        detail = payments.get_payment_detail_view(self.conn, pid)
        self.assertEqual(detail["invoice_choices"][0]["invoice_id"], draft)
        endpoint = f"/api/payments/{pid}/apply-funds"
        request = dict(invoice_id=draft, amount_cents=1000, idempotency_key="apply-once")
        allocation = self.post(endpoint, **request)["payload"]["allocations"][0]
        self.assertEqual(self.post(endpoint, **request)["status"], 400)
        self.assertEqual(self.available(), 2500)
        payments.reverse_allocation(self.conn, allocation["allocation_id"], reason="Test reversal")
        self.assertEqual(self.available(), 3500)
        payments.create_payment(self.conn, billing_party_id=self.payer, amount_cents=800, received_at="2026-05-04")
        self.assertEqual(self.available(), 3500)

    def test_unfinalized_paid_visit_counts_once_in_month_end(self):
        self.approve("2026-05-04", "200.00", 5000)
        self.approve("2026-05-05")
        report = get_month_close_report(self.conn, "2026-05")
        self.assertEqual(report["financial_summary"]["payments_applied_cents"], 15000)
        self.assertEqual(report["financial_summary"]["available_credit_cents"], 5000)
        check = next(c for c in report["checks"] if c["id"] == "invoice_coverage")
        self.assertEqual(check["count"], 1)


class UpgradeAndMonthTests(unittest.TestCase):
    def test_legacy_funds_never_become_credit(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.sqlite3"
            conn = sqlite3.connect(path)
            conn.row_factory = sqlite3.Row
            for name in ("payments", "payment_allocations"):
                conn.execute(f"CREATE TABLE {name}(amount_cents INTEGER)")
                conn.execute(f"INSERT INTO {name} VALUES (4321)")
            db._apply_migration_027(conn)
            db._apply_migration_027(conn)
            for name in ("payments", "payment_allocations"):
                self.assertEqual(tuple(conn.execute(f"SELECT * FROM {name}").fetchone()), (4321,0))
            conn.close()

    def test_one_missing_draft_one_action_and_waiting_sync(self):
        month = calendar_fixtures.MonthCloseTests()
        month.setUp()
        self.addCleanup(month.tearDown)
        month.active_payer()
        session = month.approved_month_session()
        month.complete_closing_sweep()
        result = get_month_close_report(month.conn, "2026-07", today=date(2026,8,6))
        self.assertEqual(result["blocker_count"], 1)
        month.active_invoice_line(session, status="finalized")
        month.conn.execute("UPDATE calendar_capture_runs SET completed_at='2026-07-31T10:00:00-04:00'")
        result = get_month_close_report(month.conn, "2026-07", today=date(2026,8,2))
        self.assertEqual(result["status"], "in_progress")
