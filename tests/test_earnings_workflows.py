"""Fictional billing examples in a disposable SQLite database."""

from io import BytesIO
from pathlib import Path
import json
import unittest
from unittest.mock import patch

from pypdf import PdfReader
import test_month_end_credits as scenarios
from jordana_invoice import billing_options as controls, review_services as svc
from jordana_invoice import payment_services as pay, invoice_services as invoices
from jordana_invoice.earnings import earnings, payment_statement
from jordana_invoice.financial_summary import get_financial_summary
from jordana_invoice.receipt_services import create_payment_receipt
from jordana_invoice.print_copies import receipt_copy, invoice_copy


def pdf_text(body):
    return " ".join(" ".join(p.extract_text() for p in PdfReader(BytesIO(body)).pages).split())


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.f = scenarios.CreditTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.conn = self.f.conn
        self.person = self.f.fixture.person["person_id"]

    def paid(self):
        self.f.approve("2026-04-06", "175.00", 2500)
        pid = pay.available_credits(self.conn)[0]["payment_id"]
        paid = self.f.finalize("", paid_visit_payment_id=pid)
        receipt = create_payment_receipt(self.conn, pid, pdf_root=self.f.root / "Receipts")
        return pid, paid["invoice"], receipt["receipt"]

    def test_applied_credit_is_not_a_second_payment(self):
        pid, april, receipt = self.paid()
        june = self.f.approve("2026-06-29")
        self.f.finalize(june)
        self.assertEqual(self.f.available(), 0)
        a = earnings(self.conn, "2026-04-01", "2026-04-30")
        b = earnings(self.conn, "2026-06-01", "2026-06-30")
        self.assertEqual(
            (a["earned"], a["collected"], a["owed"], a["count"], a["average"]), (15000, 17500, 0, 1, 15000)
        )
        self.assertEqual((b["earned"], b["collected"], b["owed"]), (15000, 0, 12500))
        applied = pay.list_all_payments(self.conn, billing_month="2026-06")
        self.assertEqual(
            [(r["amount_applied_cents"], r["period_credit_cents"]) for r in applied], [(2500, 2500)]
        )
        self.assertEqual(pay.list_all_payments(self.conn, billing_month="2026-06", by_received=True), [])
        y = earnings(self.conn, "2026-01-01", "2026-12-31")
        summary = get_financial_summary(self.conn, all_months=True)
        self.assertEqual(summary["payments_applied_cents"], 17500)
        self.assertEqual(summary["payments_received_for_month_cents"], y["collected"])
        self.assertEqual(summary["outstanding_cents"], y["owed"])
        account = payment_statement(self.conn, self.person)[0]
        self.assertEqual(
            (account["credit"], account["rows"][-1]["net"], account["applied"][0]["cents"]), (0, 12500, 2500)
        )
        self.assertIn("$25.00", pdf_text(receipt_copy(self.conn, pid)))
        self.assertFalse(earnings(self.conn, "2025-01-01", "2025-01-31")["has_data"])
        with self.assertRaises(ValueError):
            earnings(self.conn, "2026-02-29", "2026-03-01")

    def test_service_code_replaces_wording_and_print_copies_are_frozen(self):
        result = self.f.post(
            f"/api/people/{self.person}", display_name="Avery Stone", invoice_service_code="DEMO-SVC"
        )
        self.assertEqual(result["status"], 200)
        pid, inv, receipt = self.paid()
        self.assertEqual(inv["total_cents"], 15000)
        files = [Path(x["pdf_path"]) for x in (inv, receipt)]
        originals = [p.read_bytes() for p in files]
        svc.update_person(self.conn, self.person, {"invoice_service_code": "OTHER-SVC"})
        before = self.conn.total_changes
        for original, copy, number in zip(
            originals,
            [invoice_copy(self.conn, inv["invoice_id"]), receipt_copy(self.conn, pid)],
            [inv["invoice_number"], receipt["receipt_number"]],
        ):
            for document in (original, copy):
                content = pdf_text(document)
                self.assertIn("DEMO-SVC", content)
                self.assertNotIn("Psychotherapy Session", content)
                self.assertNotIn("OTHER-SVC", content)
                self.assertIn(number, content)
                self.assertIn("Total Due $150.00", content)
                self.assertIn("Amount Paid $175.00", content)
        self.assertEqual(before, self.conn.total_changes)
        self.assertEqual([p.read_bytes() for p in files], originals)

    def test_legacy_receipt_keeps_original_payment(self):
        pid, inv, receipt = self.paid()
        old = json.loads(receipt["snapshot_json"])
        old.pop("payment_summary", None)
        with patch(
            "jordana_invoice.print_copies.get_payment_receipt",
            return_value={"snapshot_json": json.dumps(old)},
        ):
            content = pdf_text(receipt_copy(self.conn, pid))
            self.assertIn("Amount Paid $175.00", content)
            self.assertIn(receipt["receipt_number"], content)
            self.assertIn("Total Due $150.00", content)

    def test_service_code_override_and_explicit_clear(self):
        svc.update_person(self.conn, self.person, {"invoice_service_code": "DEMO-SVC"})
        self.assertEqual(
            svc.get_person_record(self.conn, self.person)["person"]["invoice_service_code"], "DEMO-SVC"
        )
        for index, code in enumerate(("DEMO-ALT", "")):
            day = "2026-03-0" + str(index + 1)
            client = self.f.fixture
            cid = client._import_candidate(day, "Avery Stone | 60 | Office", day + "T10:00:00-04:00")
            payload = scenarios.fixtures.approval_payload(self.person, self.f.payer)
            payload.update(code_default="DEMO-SVC", code_client_id=self.person, visit_service_code=code)
            response = client._approve_via_http(cid, json.dumps(payload).encode())
            self.assertEqual(response["status"], 200)
            line = self.conn.execute(
                "SELECT description_snapshot FROM invoice_line_items WHERE service_date=?", (day,)
            ).fetchone()[0]
            self.assertIn(code or "Psychotherapy Session", line)
        self.assertEqual(
            svc.get_person_record(self.conn, self.person)["person"]["invoice_service_code"], "DEMO-SVC"
        )

    def test_delivery_log_does_not_modify_invoice(self):
        invoice = self.f.approve("2026-05-06")
        info = {"method": "email", "sent_on": "2026-06-01"}
        with self.assertRaises(ValueError):
            controls.mark_delivery(self.conn, invoice, info)
        self.f.finalize(invoice)
        row = lambda: tuple(
            self.conn.execute("SELECT * FROM invoices WHERE invoice_id=?", (invoice,)).fetchone()
        )
        before = row()
        response = self.f.post(f"/api/invoices/{invoice}/delivery-record", **info)
        self.assertEqual(response["status"], 200)
        self.assertEqual(controls.delivery(self.conn, invoice), info)
        records = invoices.list_invoice_records(self.conn, search="Stone")["items"]
        self.assertEqual(records[0]["delivery"], info)
        controls.mark_delivery(self.conn, invoice, {"method": "clear"})
        self.assertIsNone(controls.delivery(self.conn, invoice))
        self.assertEqual(before, row())

    def test_merge_preview_blocks_conflicts_and_preserves_billing(self):
        pid, inv, receipt = self.paid()
        other = svc.create_person(self.conn, "Averi Stone")["person_id"]
        svc.update_person(self.conn, self.person, {"invoice_service_code": "DEMO-A"})
        svc.update_person(self.conn, other, {"invoice_service_code": "DEMO-B"})
        preview = svc.merge_preview(self.conn, other, self.person)
        self.assertTrue(preview["blockers"])
        self.assertEqual(preview["records"][1]["available_credit_cents"], 2500)
        with self.assertRaises(ValueError):
            svc.merge_people(self.conn, other, self.person)
        svc.update_person(self.conn, other, {"invoice_service_code": ""})
        svc.merge_people(self.conn, other, self.person)
        self.assertEqual(svc.get_person_record(self.conn, other)["person"]["invoice_service_code"], "DEMO-A")
        self.assertEqual(self.f.available(), 2500)
        self.assertEqual(
            svc.get_person_record(self.conn, self.person)["person"]["merged_into_person_id"], other
        )
        self.assertEqual(payment_statement(self.conn, other)[0]["credit"], 2500)
        self.assertIn("Avery Stone", pdf_text(receipt_copy(self.conn, pid)))

    def test_disable_features_keeps_data(self):
        svc.update_person(self.conn, self.person, {"invoice_service_code": "DEMO-SVC"})
        with patch.dict(
            "os.environ", {"JORDANA_DISABLED_FEATURES": "merge, service_codes, copies, delivery, earnings"}
        ):
            self.assertFalse(controls.options()["earnings"])
            self.assertTrue(controls.options()["statements"])
            pid, inv, receipt = self.paid()
            self.assertNotIn("DEMO-SVC", pdf_text(Path(inv["pdf_path"]).read_bytes()))
            with self.assertRaises(ValueError):
                receipt_copy(self.conn, pid)
            with self.assertRaises(ValueError):
                controls.mark_delivery(self.conn, inv["invoice_id"], {"method": "clear"})
            with self.assertRaises(ValueError):
                svc.merge_preview(self.conn, self.person, "other")
        self.assertEqual(controls.client_code(self.conn, [{"person_id": self.person}]), "DEMO-SVC")
        self.assertIn(receipt["receipt_number"], pdf_text(receipt_copy(self.conn, pid)))

    def test_ledger_and_csv_use_open_amounts(self):
        from jordana_invoice import appointment_ledger as ledger, csv_reports as reports

        def rows(month, status):
            return ledger.list_appointment_ledger_rows(
                self.conn, ledger.LedgerFilters(date_range=month, payment_status=status)
            )

        self.paid()
        self.assertEqual(rows("2026-04", "unpaid"), [])
        self.assertEqual(len(rows("2026-04", "settled")), 1)
        june = self.f.approve("2026-06-16")
        self.assertEqual(len(rows("2026-06", "draft")), 1)
        self.f.finalize(june)
        self.assertEqual(rows("2026-06", "partial")[0]["invoice_id"], june)
        self.assertEqual(rows("2026-06", "settled"), [])
        summary = reports.build_summary_rows(reports.build_session_rows(self.conn, 2026))
        self.assertEqual(sum(float(r["unpaid_amount"]) for r in summary), 125.0)

    def test_merge_preview_must_be_current_and_backup_must_succeed(self):
        other = svc.create_person(self.conn, "Averi Stone")["person_id"]
        check = svc.merge_preview(self.conn, self.person, other)
        svc.update_person(self.conn, other, {"invoice_service_code": "DEMO-A"})
        with self.assertRaisesRegex(ValueError, "records changed"):
            svc.merge_people(self.conn, self.person, other, preview_token=check["preview_token"])
        import os

        with (
            patch.dict(os.environ, {"JORDANA_DATABASE_PATH": self.f.fixture.db_path}),
            patch("jordana_invoice.backups.create_verified_backup", side_effect=OSError("Unavailable")),
        ):
            with self.assertRaises(OSError):
                svc.merge_people(self.conn, self.person, other)
        self.assertTrue(svc.get_person_record(self.conn, other)["person"]["active"])

    def test_saved_code_reopens_for_same_client_only(self):
        svc.update_person(self.conn, self.person, {"invoice_service_code": "DEMO-A"})
        client = self.f.fixture
        cid = client._import_candidate("2026-04-09", "Avery Stone | 60 | Office", "2026-04-09T10:00:00-04:00")
        svc.save_relationship_section(
            self.conn,
            cid,
            {"participants": [{"person_id": self.person, "display_name": "Avery Stone", "is_primary": True}]},
        )
        svc.save_billing_section(self.conn, cid, {"bill_to_person_id": self.person, "detach_account": True})
        payload = scenarios.fixtures.approval_payload(self.person, self.f.payer)
        payload.update(code_default="DEMO-A", code_client_id=self.person, visit_service_code="DEMO-B")
        result = self.f.post(f"/api/review/candidates/{cid}/save-session", **payload)
        self.assertEqual(result["status"], 200)
        s = svc.get_review_candidate(self.conn, cid)["session"]
        self.assertEqual((s["invoice_service_code"], s["service_code_client_id"]), ("DEMO-B", self.person))
        self.assertEqual(controls.approved_code(self.conn, s, [{"person_id": self.person}], {}), "DEMO-B")
        self.assertEqual(
            controls.approved_code(self.conn, s, [{"person_id": self.person}, {"person_id": "other"}], {}), ""
        )
        with self.assertRaisesRegex(ValueError, "client changed"):
            controls.approved_code(self.conn, s, [{"person_id": "other"}], payload)
        self.assertEqual(
            controls.approved_code(
                self.conn, {**s, "appointment_status": "no_show"}, [{"person_id": self.person}], payload
            ),
            "",
        )
        self.assertEqual(
            controls.approved_code(
                self.conn, {**s, "billing_session_type": "custom"}, [{"person_id": self.person}], payload
            ),
            "",
        )
