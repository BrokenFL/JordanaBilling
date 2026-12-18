"""Test.49 regression examples use only synthetic people, rates and codes."""
import json
import sqlite3
import unittest
from pathlib import Path

from jordana_invoice import billing_options, db, invoice_services, review_services
from jordana_invoice.earnings import earnings
from jordana_invoice.financial_summary import get_financial_summary
from jordana_invoice.invoice_pdf import generate_draft_pdf_bytes, generate_draft_packet_pdf_bytes
from jordana_invoice.invoice_rendering import build_print_preview_html
from jordana_invoice.print_copies import invoice_copy
from jordana_invoice.receipt_services import create_payment_receipt
import test_month_end_credits as scenarios
from test_earnings_workflows import pdf_text


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.f = scenarios.CreditTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.conn = self.f.conn
        self.person = self.f.fixture.person["person_id"]

    def codes(self, **codes):
        result = self.f.post(f"/api/people/{self.person}", invoice_service_codes=codes, display_name="Avery Stone")
        self.assertEqual(result["status"], 200, result["payload"].get("error"))

    def visit(self, day, minutes=60, **options):
        client = self.f.fixture
        cid = client._import_candidate(day, f"Avery Stone | {minutes} | Office", f"{day}T10:00:00-04:00")
        payload = scenarios.fixtures.approval_payload(self.person, self.f.payer)
        custom = minutes not in (30, 60, 90, 120)
        payload.update(approved_duration_minutes=minutes, duration_choice="custom" if custom else str(minutes),
                       custom_duration_minutes=minutes if custom else None, **options)
        return client._approve_via_http(cid, json.dumps(payload).encode())

    def test_selected_month_excludes_other_months_and_includes_drafts_only_on_earnings(self):
        first = self.f.approve("2026-04-03")
        self.f.finalize(first)
        second = self.f.approve("2026-05-04")
        self.f.finalize(second)
        for inv, amount in [(first, 15000), (second, 5000)]:
            result = self.f.post(f"/api/invoices/{inv}/payments", amount_cents=amount,
                                 payment_method="cash", payment_date="2026-05-11")
            self.assertEqual(result["status"], 200)
        self.f.approve("2026-05-14")
        self.f.approve("2026-05-18", "150.00")
        for month, billed, received, owed in [("04", 15000, 15000, 0), ("05", 15000, 5000, 10000)]:
            report = get_financial_summary(self.conn, f"2026-{month}")
            self.assertEqual((report["total_invoiced_cents"], report["received_on_invoices_cents"],
                              report["outstanding_cents"]), (billed, received, owed))
        r = earnings(self.conn, "2026-05-01", "2026-05-31")
        self.assertEqual((r["earned"], r["owed"], r["count"], r["draft_owed"], r["unstaged_owed"]),
                         (45000, 25000, 3, 15000, 0))
        self.assertEqual(earnings(self.conn, "2026-05-14", "2026-05-14")["owed"], 15000)

    def test_unstaged_charge_is_owed_but_not_a_draft(self):
        from unittest.mock import patch
        with patch("jordana_invoice.review_server.stage_approved_sessions_to_monthly_drafts",
                   side_effect=ValueError("Test staging interrupted")):
            self.f.approve("2026-05-14")
        r = earnings(self.conn, "2026-05-01", "2026-05-31")
        self.assertEqual((r["owed"], r["draft_owed"], r["unstaged_owed"]), (15000, 0, 15000))

    def test_duration_map_prints_exact_codes_and_keeps_frozen_lengths(self):
        self.codes(**{"30": "DEMO-A", "60": "DEMO-B", "90": "DEMO-C", "45": "DEMO-D"})
        for day, length in enumerate((30, 60, 90, 45), 1):
            result = self.visit(f"2026-05-0{day}", length)
            self.assertEqual(result["status"], 200, result["payload"].get("error"))
        invoice_id = self.conn.execute("SELECT invoice_id FROM invoices").fetchone()[0]
        draft = invoice_services.get_invoice(self.conn, invoice_id)
        lines = draft["lines"]
        self.assertEqual([row["duration_minutes"] for row in lines], [30, 60, 90, 45])
        self.assertTrue(all(row["code_only"] for row in lines))
        html = build_print_preview_html(draft["invoice"], lines)
        self.assertNotIn("<th>Duration</th>", html)
        pdf = generate_draft_pdf_bytes(draft["invoice"], lines, render_model=draft["render_model"])
        packet = generate_draft_packet_pdf_bytes([(draft["invoice"], lines, draft["render_model"])])
        final = self.f.finalize(invoice_id)
        self.codes(**{"60": "DEMO-CHANGED"})
        for body in (pdf, packet, Path(final["invoice"]["pdf_path"]).read_bytes(), invoice_copy(self.conn, invoice_id)):
            txt = pdf_text(body)
            for code in ("DEMO-A", "DEMO-B", "DEMO-C", "DEMO-D"):
                self.assertIn(code, txt)
            for hidden in ("Duration", "60 min", "30 min", "Psychotherapy Session", "DEMO-CHANGED"):
                self.assertNotIn(hidden, txt)

    def test_mixed_invoice_hides_minutes_only_on_matching_lines(self):
        self.codes(**{"90": "DEMO-C"})
        self.assertEqual(self.visit("2026-05-01", 90)["status"], 200)
        invoice_id = self.f.approve("2026-05-04")
        txt = self.f.document(self.f.finalize(invoice_id))
        for label in ("Duration", "DEMO-C", "60 min", "Psychotherapy Session"):
            self.assertIn(label, txt)
        self.assertNotIn("90 min", txt)

    def test_paid_at_session_receipt_and_copy_hide_duration(self):
        self.codes(**{"60": "DEMO-B"})
        self.f.approve("2026-04-06", "175.00", 2500)
        pid = self.conn.execute("SELECT payment_id FROM payments").fetchone()[0]
        receipt = create_payment_receipt(self.conn, pid, pdf_root=self.f.root / "Receipts")["receipt"]
        from jordana_invoice.print_copies import receipt_copy
        for body in [Path(receipt["pdf_path"]).read_bytes(), receipt_copy(self.conn, pid)]:
            self.assertIn("DEMO-B", pdf_text(body))
            self.assertNotIn("60 min", pdf_text(body))
            self.assertNotIn("Duration", pdf_text(body))

    def test_stale_code_rejected_and_unmapped_length_accepts_a_one_time_code(self):
        self.codes(**{"30": "DEMO-A"})
        result = self.visit("2026-05-01", 60, code_minutes=30, code_default="DEMO-A", visit_service_code="DEMO-A")
        self.assertEqual(result["status"], 400)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM invoices").fetchone()[0], 0)
        response = self.visit("2026-05-03", 60, code_minutes=60, code_default="", visit_service_code="DEMO-ONCE")
        self.assertEqual(response["status"], 200)
        self.assertEqual(response["payload"]["session"]["invoice_service_code"], "DEMO-ONCE")
        self.assertEqual(billing_options.client_code(self.conn,[{"person_id":self.person}],60), "")

    def test_existing_standard_draft_can_finalize_after_profile_code_added(self):
        draft = self.f.approve("2026-05-04")
        self.codes(**{"60": "DEMO-60"})
        self.assertTrue(invoice_services.validate_invoice_readiness(self.conn, draft)["ready"])
        text = self.f.document(self.f.finalize(draft))
        self.assertIn("Psychotherapy Session", text)
        self.assertIn("60 min", text)
        self.assertNotIn("DEMO-60", text)

    def test_clear_matching_code_save_then_approve_keeps_standard_billing_for_this_visit(self):
        self.codes(**{"60": "DEMO-60"})
        client = self.f.fixture
        cid = client._import_candidate("clear", "Avery Stone | 60 | Office", "2026-05-04T10:00:00-04:00")
        payload = scenarios.fixtures.approval_payload(self.person, self.f.payer)
        saved = self.f.post(f"/api/review/candidates/{cid}/save-session", **payload, code_minutes=60,
                            code_client_id=self.person, code_default="DEMO-60", visit_service_code="")
        self.assertEqual(saved["status"], 200, saved["payload"].get("error"))
        self.assertEqual(saved["payload"]["session"]["invoice_service_code"], "")
        approved = client._approve_via_http(cid, json.dumps(payload).encode())
        self.assertEqual(approved["status"], 200, approved["payload"].get("error"))
        self.assertIsNone(approved["payload"]["session"]["invoice_service_code"])
        draft = self.conn.execute("SELECT invoice_id FROM invoices").fetchone()[0]
        text = self.f.document(self.f.finalize(draft))
        self.assertIn("Psychotherapy Session", text)
        self.assertIn("60 min", text)
        self.assertNotIn("DEMO-60", text)
        self.assertEqual(self.visit("2026-06-01")["payload"]["session"]["invoice_service_code"], "DEMO-60")

    def test_unmapped_or_blank_code_uses_standard_receipt(self):
        self.codes(**{"30": "DEMO-30", "60": "   "})
        response = self.visit("2026-04-06", 60, code_minutes=60, code_default="", visit_service_code="",
                              payment_status="paid_at_session", payment_date="2026-04-06",
                              payment_method="cash", amount_received="150.00")
        self.assertEqual(response["status"], 200, response["payload"].get("error"))
        pid = self.conn.execute("SELECT payment_id FROM payments").fetchone()[0]
        receipt = create_payment_receipt(self.conn, pid, pdf_root=self.f.root / "Receipts")["receipt"]
        text = pdf_text(Path(receipt["pdf_path"]).read_bytes())
        self.assertIn("Psychotherapy Session", text)
        self.assertIn("60 min", text)
        self.assertNotIn("DEMO-30", text)

    def test_draft_save_is_revision_checked_and_browser_delete_disabled(self):
        draft = self.f.approve("2026-05-04")
        revision = invoice_services.get_invoice(self.conn, draft)["invoice"]["revision"]
        route = f"/api/invoices/{draft}"
        ok = self.f.post(route, expected_revision=revision, delivery_method="mail")
        self.assertEqual(ok["status"], 200)
        self.assertEqual(self.f.post(route, expected_revision=revision, delivery_method="email")["status"], 400)
        self.assertEqual(self.f.post(route + "/delete-draft")["status"], 403)
        self.assertEqual(invoice_services.get_invoice(self.conn, draft)["invoice"]["delivery_method"], "mail")

    def test_single_and_shared_relationships_have_one_exact_match_per_visit(self):
        payer = review_services.create_person(self.conn, "Alex Demo")["person_id"]
        other = review_services.create_person(self.conn, "Riley Demo")["person_id"]
        for people in [[self.person], [self.person, other]]:
            review_services.setup_billing_relationship(self.conn, dict(
                payer_kind="client", payer_person_id=payer, covered_client_ids=people))
        for people in [[self.person], [self.person, other]]:
            choices = review_services.eligible_bill_to_options(self.conn, [{"person_id": p} for p in people])
            self.assertEqual(sum(bool(o.get("exact_clients")) for o in choices if o["person_id"] == payer), 1)

    def alternate(self, name="Riley Demo", covered=None):
        payer = review_services.create_person(self.conn, name)["person_id"]
        setup = review_services.setup_billing_relationship(self.conn, dict(
            payer_kind="client", payer_person_id=payer, covered_client_ids=covered or [self.person]))
        return dict(account_id=setup["account_id"], billing_party_id=setup["billing_party_id"],
                    participants=[{"person_id": self.person}], use_saved_relationship=True)

    def pending(self, day):
        cid = self.f.fixture._import_candidate(day, "Avery Stone | 60 | Office", f"{day}T10:00:00-04:00")
        return cid, review_services.get_review_candidate(self.conn, cid)["session"]

    def choose(self, cid, choice=None, future=False):
        path = "save-relationship" if choice else "save-billing"
        fields = choice or dict(bill_to_person_id=self.person, detach_account=True,
                                participants=[{"person_id": self.person}])
        response = self.f.post(f"/api/review/candidates/{cid}/{path}", **fields, use_for_future_sessions=future)
        self.assertEqual(response["status"], 200, response["payload"].get("error"))
        return response["payload"]["session"]

    def test_future_payer_existing_queue_and_one_time_self_pay(self):
        first, second = self.alternate(), self.alternate("Morgan Demo")
        cid, _ = self.pending("2026-05-02")
        waiting, _ = self.pending("2026-05-05")
        self.choose(cid, first, future=True)
        self.assertEqual(review_services.get_review_candidate(self.conn, waiting)["session"]["account_id"], first["account_id"])
        self.assertEqual(self.pending("2026-05-01")[1]["billing_party_id"], self.f.payer)
        self.assertEqual(self.choose(waiting)["billing_party_id"], self.f.payer)
        later, visit = self.pending("2026-05-06")
        self.assertEqual(visit["account_id"], first["account_id"])
        self.assertEqual(self.choose(later, second)["account_id"], second["account_id"])
        self.assertEqual(self.pending("2026-05-07")[1]["account_id"], first["account_id"])
        self.choose(cid, second, future=True)
        self.assertEqual(review_services.get_review_candidate(self.conn, waiting)["session"]["billing_party_id"], self.f.payer)
        self.assertEqual(self.pending("2026-05-08")[1]["account_id"], second["account_id"])

    def test_self_pay_can_become_usual_and_a_one_time_approval_does_not_teach_a_payer(self):
        alt = self.alternate()
        first, _ = self.pending("2026-05-02")
        self.choose(first, alt)
        payload = scenarios.fixtures.approval_payload(self.person, alt["billing_party_id"])
        payload["account_id"] = alt["account_id"]
        response = self.f.fixture._approve_via_http(first, json.dumps(payload).encode())
        self.assertEqual(response["status"], 200, response["payload"].get("error"))
        self.assertFalse(self.conn.execute("SELECT 1 FROM calendar_aliases WHERE account_id=?", (alt["account_id"],)).fetchone())
        cid, item = self.pending("2026-05-03")
        self.assertEqual(item["billing_party_id"], self.f.payer)
        self.choose(cid, alt, future=True)
        next_cid, item = self.pending("2026-05-04")
        self.assertEqual(item["billing_party_id"], alt["billing_party_id"])
        self.choose(next_cid, future=True)
        self.assertEqual(self.pending("2026-05-05")[1]["billing_party_id"], self.f.payer)
        self.assertEqual(review_services.get_review_candidate(self.conn, first)["session"]["billing_party_id"], alt["billing_party_id"])

    def test_future_choice_requires_current_clients_and_valid_coverage(self):
        alt = self.alternate()
        cid, _ = self.pending("2026-05-02")
        path = f"/api/review/candidates/{cid}/"
        for bad in ("true", 1):
            self.assertEqual(self.f.post(path+"save-relationship", **alt, use_for_future_sessions=bad)["status"], 400)
        self.assertEqual(self.f.post(path+"save-billing", participants=[], bill_to_person_id=self.person,
                                     use_for_future_sessions=True)["status"], 400)
        self.assertFalse(self.conn.execute("SELECT 1 FROM review_payer_defaults").fetchone())
        self.choose(cid, alt, future=True)
        self.conn.execute("UPDATE client_accounts SET active=0 WHERE account_id=?", (alt["account_id"],))
        self.conn.commit()
        self.assertNotEqual(self.pending("2026-05-03")[1]["billing_party_id"], alt["billing_party_id"])

    def test_shared_payer_default_is_scoped_to_exact_clients(self):
        other = review_services.create_person(self.conn, "Taylor Demo")["person_id"]
        group = self.alternate(covered=[self.person, other])
        self.alternate("Morgan Demo", covered=[self.person, other])
        group["participants"].append({"person_id": other})
        def joint(day):
            cid = self.f.fixture._import_candidate(day, "Avery Stone & Taylor Demo | 60 | Office", f"{day}T10:00:00-04:00")
            review_services.save_relationship_section(self.conn, cid, {"participants": group["participants"]})
            return cid
        self.choose(joint("2026-05-01"), group, future=True)
        self.assertEqual(self.pending("2026-05-02")[1]["billing_party_id"], self.f.payer)
        group["participants"].reverse()
        pair = review_services.get_review_candidate(self.conn, joint("2026-05-03"))
        self.assertEqual(pair["session"]["account_id"], group["account_id"])

    def test_changing_clients_cannot_extend_a_prefilled_payers_coverage(self):
        alt = self.alternate()
        other = review_services.create_person(self.conn, "Taylor Demo")["person_id"]
        self.choose(self.pending("2026-05-01")[0], alt, future=True)
        cid, visit = self.pending("2026-05-02")
        self.assertEqual(visit["account_id"], alt["account_id"])
        updated = review_services.save_relationship_section(self.conn, cid, {
            "account_id": visit["account_id"], "billing_party_id": visit["billing_party_id"],
            "participants": [{"person_id": self.person}, {"person_id": other}],
        })
        self.assertIsNone(updated["session"]["account_id"])
        self.assertIsNone(updated["session"]["billing_party_id"])
        self.assertFalse(self.conn.execute("SELECT 1 FROM account_members WHERE account_id=? AND person_id=?",
                                           (alt["account_id"], other)).fetchone())

    def test_upgrade_preserves_legacy_settings(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        self.addCleanup(conn.close)
        conn.execute("CREATE TABLE people(invoice_service_code TEXT)")
        conn.execute("INSERT INTO people VALUES('DEMO-OLD')")
        conn.execute("CREATE TABLE sessions(id TEXT,review_status TEXT,invoice_service_code TEXT)")
        conn.execute("INSERT INTO sessions VALUES('s','approved','DEMO-OLD')")
        conn.execute("CREATE TABLE invoices(invoice_id TEXT,status TEXT)")
        conn.execute("INSERT INTO invoices VALUES('d','draft'),('f','finalized')")
        conn.execute("CREATE TABLE invoice_line_items(duration_minutes INTEGER,invoice_id TEXT,source_session_id TEXT,description_snapshot TEXT)")
        conn.execute("INSERT INTO invoice_line_items VALUES(60,'d','s','DEMO-OLD'),(60,'f','s','DEMO-OLD')")
        db._apply_migration_029(conn)
        db._apply_migration_029(conn)
        self.assertEqual(tuple(conn.execute("SELECT * FROM people").fetchone()), ("DEMO-OLD", None))
        self.assertEqual(conn.execute("SELECT duration_minutes,code_only FROM invoice_line_items ORDER BY invoice_id").fetchall()[0]["code_only"], 1)
        self.assertEqual(tuple(conn.execute("SELECT duration_minutes,code_only FROM invoice_line_items WHERE invoice_id='f'").fetchone()), (60,0))
