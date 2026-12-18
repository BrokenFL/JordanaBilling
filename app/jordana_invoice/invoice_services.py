from __future__ import annotations

import os
import re
import subprocess
import sqlite3
from datetime import date, datetime, timedelta
from itertools import combinations
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .calendar_identity import canonical_datetime, canonical_structural_parts, has_complete_structural_identity
from .calendar_warnings import upsert_calendar_warning
from .invoice_rendering import (
    CANCELLATION_POLICY_TEXT,
    build_invoice_render_model,
    format_month_label,
    resolve_logo_path,
)
from .invoice_names import format_invoice_person_name
from .invoice_pdf import generate_invoice_pdf
from .billing_options import delivery
from .payment_services import allocate_invoice_funds_locked, available_credits
from .csv_reports import refresh_reports_after_commit
from .service_catalog import learn_service, list_services
from .session_types import get_user_facing_session_label
from .util import json_dumps, new_id, normalize_payment_status, now_iso, stable_hash
from .db import DatabaseBusyError, _get_db_path_from_conn, is_operational_db_path


def init_db(_conn: sqlite3.Connection) -> None:
    """No-op; schema migrations run explicitly at startup via migrate_database()."""
    pass


DELIVERY_METHODS = {"email", "mail", "both", "unresolved"}
INVOICE_STATUSES = {"draft", "finalized", "void"}
INVOICE_DATE_TIMEZONE = ZoneInfo("America/New_York")
PAYMENT_LINKED_DRAFT_SKIP_REASON = (
    "A duplicate billing setup has payment-linked draft work. "
    "It cannot be repaired automatically."
)


def _invoice_date_from_finalized_at(finalized_at: str) -> str:
    """Return the customer-facing invoice date for a finalized timestamp."""
    parsed = datetime.fromisoformat(str(finalized_at).replace("Z", "+00:00"))
    return parsed.astimezone(INVOICE_DATE_TIMEZONE).date().isoformat()


def _backup_operational_database_before(conn: sqlite3.Connection, reason: str) -> None:
    db_path = _get_db_path_from_conn(conn)
    if db_path is None or not db_path.exists() or not is_operational_db_path(db_path):
        return
    from .backups import create_verified_backup

    create_verified_backup(db_path, reason=reason)


def _present_text(value: Any) -> str:
    return str(value or "").strip()


def _billing_party_invoice_name(
    conn: sqlite3.Connection,
    party: sqlite3.Row | dict[str, Any] | None,
) -> str:
    if not party:
        return ""
    billing_name = _present_text(_row_get(party, "billing_name"))
    person_id = _present_text(_row_get(party, "person_id"))
    if not person_id:
        return billing_name
    person = conn.execute(
        "SELECT display_name, use_dr_on_invoices FROM people WHERE person_id = ?",
        (person_id,),
    ).fetchone()
    if not person or not person["use_dr_on_invoices"]:
        return billing_name
    display_name = _present_text(person["display_name"])
    titled_name = format_invoice_person_name(display_name, True)
    normalized_billing = " ".join(billing_name.casefold().split())
    eligible_names = {
        " ".join(display_name.casefold().split()),
        " ".join(titled_name.casefold().split()),
    }
    return titled_name if normalized_billing in eligible_names else billing_name


def _invoice_render_party(
    conn: sqlite3.Connection,
    party: sqlite3.Row | dict[str, Any] | None,
) -> dict[str, Any] | None:
    if not party:
        return None
    result = dict(party)
    result["invoice_display_name"] = _billing_party_invoice_name(conn, party)
    return result


def _billing_address_complete(party: sqlite3.Row | dict[str, Any] | None) -> bool:
    if not party:
        return False
    return all(
        _present_text(party.get(field) if isinstance(party, dict) else party[field])
        for field in ("billing_address_line_1", "billing_city", "billing_state", "billing_postal_code")
    )


def get_business_profile(conn: sqlite3.Connection) -> dict[str, Any] | None:
    init_db(conn)
    row = conn.execute("SELECT * FROM business_profile WHERE active = 1 LIMIT 1").fetchone()
    return dict(row) if row else None


def save_business_profile(conn: sqlite3.Connection, data: dict[str, Any]) -> dict[str, Any]:
    init_db(conn)
    now = now_iso()
    existing = conn.execute("SELECT * FROM business_profile WHERE active = 1 LIMIT 1").fetchone()
    profile_id = existing["business_profile_id"] if existing else new_id()
    fields = (
        "business_name", "provider_display_name", "credentials_display", "address_line_1", "address_line_2",
        "city", "state", "postal_code", "phone", "email", "payee_name", "payment_address_line_1",
        "payment_address_line_2", "payment_city", "payment_state", "payment_postal_code", "zelle_recipient", "logo_path",
        "logo_contains_business_details", "show_email_below_logo", "invoice_total_label", "invoice_number_format",
        "insurance_ein", "insurance_npi", "insurance_sw",
    )
    values = {field: data.get(field, existing[field] if existing else None) for field in fields}
    if not str(values["business_name"] or "").strip():
        raise ValueError("Business name is required.")
    values["invoice_total_label"] = values["invoice_total_label"] or "TOTAL DUE"
    values["invoice_number_format"] = values["invoice_number_format"] or "YYYY-NNNN"
    values["logo_contains_business_details"] = 1 if values["logo_contains_business_details"] else 0
    values["show_email_below_logo"] = 1 if values["show_email_below_logo"] else 0
    if existing:
        assignments = ", ".join(f"{field} = ?" for field in fields)
        conn.execute(f"UPDATE business_profile SET {assignments}, updated_at = ? WHERE business_profile_id = ?", (*[values[f] for f in fields], now, profile_id))
        action = "updated"
    else:
        conn.execute(
            f"INSERT INTO business_profile (business_profile_id, {', '.join(fields)}, active, created_at, updated_at) VALUES (?, {', '.join('?' for _ in fields)}, 1, ?, ?)",
            (profile_id, *[values[f] for f in fields], now, now),
        )
        action = "created"
    _audit(conn, "business_profile", profile_id, action, {"changed_fields": sorted(data)})
    conn.commit()
    return get_business_profile(conn) or {}


def _invoice_paid_cents(conn: sqlite3.Connection, invoice_id: str) -> int:
    return conn.execute(
        """
        SELECT COALESCE(SUM(pa.amount_cents), 0)
        FROM payment_allocations pa
        JOIN payments p ON p.payment_id = pa.payment_id
        JOIN invoice_line_items li ON li.invoice_line_item_id = pa.invoice_line_item_id
        WHERE li.invoice_id = ? AND pa.status = 'active' AND p.status = 'posted'
        """,
        (invoice_id,),
    ).fetchone()[0]


def _invoice_has_payment_history(conn: sqlite3.Connection, invoice_id: str) -> bool:
    """Return whether money has ever been allocated to this invoice's sessions.

    Correction/replacement is intentionally stricter than the live balance
    calculation: a reversed allocation or a voided payment still represents
    financial history that must not be detached from the original invoice.
    """
    row = conn.execute(
        """
        SELECT 1
        FROM payment_allocations pa
        JOIN invoice_line_items li
          ON li.invoice_line_item_id = pa.invoice_line_item_id
          OR li.source_session_id = pa.session_id
        WHERE li.invoice_id = ?
        LIMIT 1
        """,
        (invoice_id,),
    ).fetchone()
    return row is not None


def _invoice_line_has_payment_history(
    conn: sqlite3.Connection,
    line: sqlite3.Row | dict[str, Any],
) -> bool:
    """Return whether a draft line has any payment history attached to it.

    Payment allocations may be linked to a line after staging, or may still be
    pre-staging allocations linked only to the source session.  A source
    payment can also exist before its allocation is repaired.  All three cases
    protect the line from being moved between payer-owned drafts.
    """
    line_id = line["invoice_line_item_id"]
    session_id = line["source_session_id"]
    return conn.execute(
        """
        SELECT 1
        FROM payment_allocations
        WHERE invoice_line_item_id = ?
           OR session_id = ?
        UNION ALL
        SELECT 1
        FROM payments
        WHERE source_session_id = ?
        LIMIT 1
        """,
        (line_id, session_id, session_id),
    ).fetchone() is not None


def _payment_linked_draft_lines(
    conn: sqlite3.Connection,
    invoice_id: str,
) -> list[sqlite3.Row]:
    lines = conn.execute(
        "SELECT * FROM invoice_line_items WHERE invoice_id = ? ORDER BY sort_order",
        (invoice_id,),
    ).fetchall()
    return [line for line in lines if _invoice_line_has_payment_history(conn, line)]


def _invoice_excluded_session_invoice_ids(
    conn: sqlite3.Connection,
    invoice_id: str,
) -> set[str]:
    """Return active invoice IDs intentionally allowed for a draft's lines."""
    ids = {invoice_id}
    row = conn.execute(
        "SELECT correction_of_invoice_id FROM invoices WHERE invoice_id = ?",
        (invoice_id,),
    ).fetchone()
    if row and row["correction_of_invoice_id"]:
        ids.add(row["correction_of_invoice_id"])
    return ids


def _invoice_period_month(invoice: dict[str, Any]) -> str:
    """Return the invoice's service-period month when it can be identified."""
    billing_month = str(invoice.get("billing_month") or "").strip()
    if billing_month:
        return billing_month
    period_start = str(invoice.get("billing_period_start") or "").strip()
    period_end = str(invoice.get("billing_period_end") or "").strip()
    return _derive_billing_month(period_start, period_end) or ""


def _invoice_is_prior(candidate: dict[str, Any], current: dict[str, Any]) -> bool:
    """Order invoices by service period before customer-facing invoice date.

    Finalization assigns the displayed invoice date. It can therefore be later
    than the date on a draft for a newer service month. Service-period ordering
    prevents that display-date change from hiding a genuine prior balance.
    Same-period supplements and legacy/overlapping periods retain the prior
    deterministic finalization/date ordering.
    """
    candidate_month = _invoice_period_month(candidate)
    current_month = _invoice_period_month(current)
    if candidate_month and current_month and candidate_month != current_month:
        return candidate_month < current_month

    candidate_start = str(candidate.get("billing_period_start") or "").strip()
    candidate_end = str(candidate.get("billing_period_end") or "").strip()
    current_start = str(current.get("billing_period_start") or "").strip()
    current_end = str(current.get("billing_period_end") or "").strip()
    if candidate_end and current_start and candidate_end < current_start:
        return True
    if candidate_start and current_end and candidate_start > current_end:
        return False

    candidate_sequence = int(candidate.get("supplement_sequence") or 0)
    current_sequence = int(current.get("supplement_sequence") or 0)
    if candidate_month and candidate_month == current_month and candidate_sequence != current_sequence:
        return candidate_sequence < current_sequence

    candidate_date = str(candidate.get("invoice_date") or "")
    current_date = str(current.get("invoice_date") or "")
    candidate_finalized_at = str(candidate.get("finalized_at") or "")
    current_finalized_at = str(current.get("finalized_at") or "")

    if candidate_date < current_date:
        return True
    if candidate_date > current_date:
        # A finalized same-period invoice is prior to an open supplement even
        # when finalization assigned it a later customer-facing date.
        return bool(candidate_finalized_at and not current_finalized_at)
    if candidate_finalized_at and not current_finalized_at:
        return True
    if candidate_finalized_at and current_finalized_at:
        if candidate_finalized_at != current_finalized_at:
            return candidate_finalized_at < current_finalized_at
        return str(candidate.get("invoice_id") or "") < str(current.get("invoice_id") or "")
    return False


def calculate_invoice_account_summary(conn: sqlite3.Connection, invoice_id: str, *,
                                      preview_credit: bool = False) -> dict[str, Any]:
    """Calculate the account summary values for a given invoice.

    This computes:
      - current_invoice_total_cents (Current Charges)
      - current_invoice_paid_cents (Payments Applied to Current Invoice)
      - current_invoice_balance_cents (Current Invoice Balance)
      - prior_unpaid_balance_cents (Prior Unpaid Balance)
      - total_amount_due_cents (TOTAL AMOUNT DUE)
      - prior_invoices (List of prior unpaid invoices: id, number, date, remaining_balance_cents)
    """
    invoice_row = conn.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
    if not invoice_row:
        raise ValueError("Invoice was not found.")
    invoice = dict(invoice_row)
    status = invoice["status"]
    correction_parent_id = invoice.get("correction_of_invoice_id")

    current_total = int(invoice["total_cents"] or 0)
    current_paid = _invoice_paid_cents(conn, invoice_id)
    current_balance = max(current_total - current_paid, 0)

    if status == "void":
        current_balance = 0

    # Retrieve the billing party to determine the billing responsibility
    party_row = conn.execute("SELECT * FROM billing_parties WHERE billing_party_id = ?", (invoice["bill_to_party_id"],)).fetchone()
    if not party_row:
        return {
            "version": 1,
            "current_invoice_total_cents": current_total,
            "current_invoice_paid_cents": current_paid,
            "current_invoice_balance_cents": current_balance,
            "prior_unpaid_balance_cents": 0,
            "total_amount_due_cents": current_balance,
            "credit_applied_cents": 0,
            "available_credit_cents": 0,
            "prior_invoices": [],
        }
    party = dict(party_row)

    # Query potential candidate invoices for prior balance (finalized and non-void)
    if party["billing_party_type"] == "person" and party["person_id"]:
        # Person-linked: match any invoice addressed to any billing party for the same person
        candidates_rows = conn.execute(
            """
            SELECT DISTINCT i.*
            FROM invoices i
            JOIN billing_parties bp ON bp.billing_party_id = i.bill_to_party_id
            WHERE bp.person_id = ? AND bp.billing_party_type = 'person'
              AND i.status = 'finalized'
            """,
            (party["person_id"],),
        ).fetchall()
    else:
        # Organization-linked: match only invoices with the exact same billing_party_id
        candidates_rows = conn.execute(
            """
            SELECT i.*
            FROM invoices i
            WHERE i.bill_to_party_id = ?
              AND i.status = 'finalized'
            """,
            (invoice["bill_to_party_id"],),
        ).fetchall()

    prior_invoices = []
    prior_unpaid_cents = 0

    for row in candidates_rows:
        cand = dict(row)
        cand_id = cand["invoice_id"]

        # 1. Skip the current invoice itself and, while a correction is being
        # edited, its still-finalized parent. The parent is being replaced by
        # this draft and must not appear as a second prior charge.
        if cand_id == invoice_id or cand_id == correction_parent_id:
            continue

        # 2. Check whether the candidate's service period precedes this one.
        if not _invoice_is_prior(cand, invoice):
            continue

        # Calculate dynamic remaining balance for the candidate
        paid = _invoice_paid_cents(conn, cand_id)
        total = int(cand["total_cents"] or 0)
        remaining = max(total - paid, 0)

        if remaining > 0:
            prior_invoices.append({
                "invoice_id": cand_id,
                "invoice_number": cand["invoice_number"],
                "invoice_date": cand["invoice_date"],
                "remaining_balance_cents": remaining,
                "_sort_key": (
                    _invoice_period_month(cand),
                    str(cand.get("billing_period_start") or ""),
                    int(cand.get("supplement_sequence") or 0),
                    str(cand.get("invoice_date") or ""),
                    str(cand.get("finalized_at") or ""),
                    cand_id,
                ),
            })
            prior_unpaid_cents += remaining

    # Sort prior invoices: oldest first
    prior_invoices.sort(key=lambda x: x["_sort_key"])
    for item in prior_invoices:
        del item["_sort_key"]

    total_amount_due = current_balance + prior_unpaid_cents
    # Freeze only customer-facing payment details. A credit allocation is
    # not another payment by the method used on the original visit.
    payments = conn.execute("""
        SELECT p.payment_id, p.method, p.reference_number, p.source_type, p.credit_cents AS excess,
               SUM(a.credit_cents) AS credit, SUM(a.amount_cents-a.credit_cents) AS direct
        FROM payment_allocations a
        JOIN payments p ON p.payment_id=a.payment_id AND p.status='posted'
        JOIN invoice_line_items l ON l.invoice_line_item_id=a.invoice_line_item_id
        WHERE l.invoice_id=? AND a.status='active'
        GROUP BY p.payment_id ORDER BY p.received_at, p.created_at, p.payment_id""", (invoice_id,)).fetchall()

    credits = available_credits(conn, invoice["bill_to_party_id"])
    # A paid visit and another visit can share a draft. Any excess used on
    # that same invoice is part of Amount Paid, not a prior payment as well.
    proposed_by_payment = {}
    if preview_credit:
        left = current_balance
        for credit in credits:
            use = min(credit["available_cents"], left)
            proposed_by_payment[credit["payment_id"]] = use
            left -= use
            if not left:
                break
    return {
        "version": 1,
        "current_invoice_total_cents": current_total,
        "current_invoice_paid_cents": current_paid,
        "current_invoice_balance_cents": current_balance,
        "prior_unpaid_balance_cents": prior_unpaid_cents,
        "total_amount_due_cents": total_amount_due,
        "credit_applied_cents": sum(row["credit"] for row in payments),
        "payment_details": [
            {"method": row["method"], "reference": row["reference_number"],
             "excess_cents": row["excess"],
             "applied_here_cents": row["credit"] + proposed_by_payment.get(row["payment_id"], 0)}
            for row in payments if row["direct"]
        ],
        "available_credit_cents": sum(c["available_cents"] for c in credits),
        "prior_invoices": prior_invoices,
    }


def _derive_payment_status(status: str, paid_cents: int, total_cents: int) -> str:
    if status == "void":
        return "void"
    balance = max(total_cents - paid_cents, 0)
    if balance == 0:
        return "paid"
    if paid_cents == 0:
        return "unpaid"
    return "partially_paid"


def _invoice_line_order_sql() -> str:
    return """
        ORDER BY
          li.service_date ASC,
          COALESCE(s.start_at, li.service_date || 'T00:00:00') ASC,
          li.invoice_line_item_id ASC
    """


def invoice_line_rows(conn: sqlite3.Connection, invoice_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        f"""
        SELECT li.*, s.start_at AS source_start_at, s.candidate_id AS candidate_id
        FROM invoice_line_items li
        LEFT JOIN sessions s ON s.id = li.source_session_id
        WHERE li.invoice_id = ?
        {_invoice_line_order_sql()}
        """,
        (invoice_id,),
    ).fetchall()


_VALID_SORT_FIELDS = {
    "invoice_date": "i.invoice_date",
    "invoice_number": "i.invoice_number",
    "total_cents": "i.total_cents",
    "created_at": "i.created_at",
    "bill_to_name": "bp.billing_name",
    "bill_to_last_name": "bp.billing_name",
    "billing_month": "i.billing_month",
}


def _invoice_service_period_key(record: dict[str, Any]) -> str:
    billing_month = str(record.get("billing_month") or "").strip()
    if billing_month:
        return billing_month
    start = str(record.get("billing_period_start") or "").strip()
    return start[:7] if len(start) >= 7 else ""


def _last_name_sort_key(record: dict[str, Any]) -> tuple[str, str, str]:
    name = str(
        record.get("bill_to_name_snapshot")
        or record.get("current_bill_to_name")
        or ""
    ).strip()
    parts = name.casefold().split()
    last = parts[-1] if parts else ""
    first = " ".join(parts[:-1])
    return (last, first, name.casefold(), str(record.get("invoice_id") or ""))


def _status_totals(records: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    totals = {
        "draft": {"count": 0, "total_cents": 0},
        "finalized": {"count": 0, "total_cents": 0},
    }
    for record in records:
        status = record.get("status")
        if status not in totals:
            continue
        totals[status]["count"] += 1
        totals[status]["total_cents"] += int(record.get("total_cents") or 0)
    return totals


def _sanitize_path_part(value: Any, fallback: str = "Unknown") -> str:
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", str(value or "").strip())
    text = re.sub(r"\s+", " ", text).strip(" .")
    return text or fallback


def _row_get(row: sqlite3.Row | dict[str, Any], key: str, default: Any = None) -> Any:
    if isinstance(row, sqlite3.Row):
        return row[key] if key in row.keys() else default
    return row.get(key, default)


def _month_folder_label(invoice: sqlite3.Row | dict[str, Any]) -> str:
    billing_month = str(_row_get(invoice, "billing_month") or "").strip()
    if billing_month:
        try:
            parsed = date(int(billing_month[:4]), int(billing_month[5:7]), 1)
            return parsed.strftime("%B %Y")
        except (TypeError, ValueError):
            pass
    period_start = str(_row_get(invoice, "billing_period_start") or "").strip()
    try:
        parsed = date.fromisoformat(period_start[:10])
    except (TypeError, ValueError):
        return _sanitize_path_part(billing_month or period_start, "Unknown Month")
    return parsed.strftime("%B %Y")


def _filing_owner_key(filing_owner: dict[str, Any]) -> tuple[str, str]:
    kind = str(filing_owner.get("owner_kind") or filing_owner.get("filing_owner_kind") or "person").strip() or "person"
    record_id = str(
        filing_owner.get("owner_id")
        or filing_owner.get("filing_owner_record_id")
        or filing_owner.get("person_id")
        or ""
    ).strip()
    return kind, record_id


def _existing_filing_folder_for_owner(conn: sqlite3.Connection, root: Path, owner_kind: str, owner_id: str) -> Path | None:
    rows = conn.execute(
        """
        SELECT pdf_path
        FROM invoices
        WHERE status IN ('finalized', 'void')
          AND (
            (filing_owner_kind = ? AND filing_owner_record_id = ?)
            OR (? = 'person' AND filing_owner_person_id = ?)
          )
          AND pdf_path IS NOT NULL
        ORDER BY finalized_at DESC, updated_at DESC
        """,
        (owner_kind, owner_id, owner_kind, owner_id),
    ).fetchall()
    for row in rows:
        try:
            resolved = Path(row["pdf_path"]).expanduser().resolve(strict=False)
            rel = resolved.relative_to(root.resolve(strict=False))
        except (OSError, ValueError):
            continue
        if len(rel.parts) >= 3 and not re.fullmatch(r"\d{4}", rel.parts[1]):
            return root / rel.parts[0]
    return None


def _plain_filing_folder_owned_by_different_owner(conn: sqlite3.Connection, folder_name: str, owner_kind: str, owner_id: str) -> bool:
    rows = conn.execute(
        """
        SELECT DISTINCT filing_owner_kind, filing_owner_record_id, filing_owner_person_id, filing_owner_display_name_snapshot
        FROM invoices
        WHERE status IN ('finalized', 'void')
          AND filing_owner_display_name_snapshot IS NOT NULL
        """,
    ).fetchall()
    for row in rows:
        row_kind = row["filing_owner_kind"] or ("person" if row["filing_owner_person_id"] else "")
        row_id = row["filing_owner_record_id"] or row["filing_owner_person_id"] or ""
        if row_kind == owner_kind and row_id == owner_id:
            continue
        if _sanitize_path_part(row["filing_owner_display_name_snapshot"]) == folder_name:
            return True
    return False


def _filing_owner_folder(conn: sqlite3.Connection, root: Path, filing_owner: dict[str, Any]) -> Path:
    owner_kind, owner_id = _filing_owner_key(filing_owner)
    display_name = _sanitize_path_part(filing_owner.get("display_name"), owner_id or "Unknown Client")
    disambiguator = _sanitize_path_part(filing_owner.get("person_code") or filing_owner.get("display_name"), display_name)
    existing = _existing_filing_folder_for_owner(conn, root, owner_kind, owner_id)
    if existing:
        return existing
    plain = root / display_name
    if _plain_filing_folder_owned_by_different_owner(conn, display_name, owner_kind, owner_id):
        return root / f"{display_name} [{disambiguator}]"
    if plain.exists():
        return root / f"{display_name} [{disambiguator}]"
    return plain


def _client_invoice_folder_for_pdf(root: Path, resolved_pdf: Path) -> Path:
    try:
        rel = resolved_pdf.relative_to(root)
    except ValueError:
        return resolved_pdf.parent
    if len(rel.parts) >= 3:
        return root / rel.parts[0]
    return resolved_pdf.parent


def _eligible_filing_clients(conn: sqlite3.Connection, invoice_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT DISTINCT p.person_id, p.display_name, p.person_code
        FROM invoice_line_items li
        JOIN session_participants sp ON sp.session_id = li.source_session_id
        JOIN people p ON p.person_id = sp.person_id
        WHERE li.invoice_id = ? AND p.active = 1
        ORDER BY p.display_name, p.person_id
        """,
        (invoice_id,),
    ).fetchall()
    clients = {row["person_id"]: dict(row) for row in rows}
    payer = conn.execute(
        """
        SELECT p.person_id, p.display_name, p.person_code
        FROM invoices i
        JOIN billing_parties bp ON bp.billing_party_id = i.bill_to_party_id
        JOIN people p ON p.person_id = bp.person_id
        WHERE i.invoice_id = ? AND p.active = 1
        """,
        (invoice_id,),
    ).fetchone()
    if payer:
        clients[payer["person_id"]] = dict(payer)
    return sorted(clients.values(), key=lambda row: (row.get("display_name") or "", row.get("person_id") or ""))


def _person_owner(row: sqlite3.Row | dict[str, Any], *, source_role: str) -> dict[str, Any]:
    person_id = _row_get(row, "person_id")
    return {
        "owner_kind": "person",
        "owner_id": person_id,
        "person_id": person_id,
        "person_code": _row_get(row, "person_code"),
        "display_name": _row_get(row, "display_name"),
        "source_role": source_role,
    }


def _billing_party_owner(row: sqlite3.Row | dict[str, Any], *, source_role: str) -> dict[str, Any]:
    billing_party_id = _row_get(row, "billing_party_id")
    display_name = _row_get(row, "organization_name") or _row_get(row, "billing_name")
    return {
        "owner_kind": "billing_party",
        "owner_id": billing_party_id,
        "billing_party_id": billing_party_id,
        "display_name": display_name,
        "source_role": source_role,
    }


def _active_person_owner(conn: sqlite3.Connection, person_id: str, *, source_role: str) -> dict[str, Any] | None:
    person_id = str(person_id or "").strip()
    if not person_id:
        return None
    row = conn.execute(
        "SELECT person_id, display_name, person_code FROM people WHERE person_id = ? AND active = 1",
        (person_id,),
    ).fetchone()
    if not row:
        return None
    return _person_owner(row, source_role=source_role)


def _eligible_filing_owners(conn: sqlite3.Connection, invoice_id: str) -> list[dict[str, Any]]:
    invoice = conn.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
    if not invoice:
        return []
    owners: dict[tuple[str, str], dict[str, Any]] = {}
    party = conn.execute(
        "SELECT * FROM billing_parties WHERE billing_party_id = ? AND active = 1",
        (invoice["bill_to_party_id"],),
    ).fetchone()
    if party and party["billing_party_type"] == "organization":
        owner = _billing_party_owner(party, source_role="billing_organization")
        owners[(owner["owner_kind"], owner["owner_id"])] = owner
    if party and party["person_id"]:
        payer = conn.execute(
            "SELECT person_id, display_name, person_code FROM people WHERE person_id = ? AND active = 1",
            (party["person_id"],),
        ).fetchone()
        if payer:
            owner = _person_owner(payer, source_role="payer")
            owners[(owner["owner_kind"], owner["owner_id"])] = owner
    for client in _eligible_filing_clients(conn, invoice_id):
        owner = _person_owner(client, source_role="covered_client")
        owners[(owner["owner_kind"], owner["owner_id"])] = owner
    for relationship in _relationship_defaults_for_invoice(conn, dict(invoice)):
        default_kind = relationship["default_filing_owner_kind"] or ("person" if relationship["default_filing_owner_person_id"] else None)
        default_id = relationship["default_filing_owner_record_id"] or relationship["default_filing_owner_person_id"]
        if default_kind == "person" and default_id:
            owner = _active_person_owner(conn, default_id, source_role="filing_person")
            if owner:
                owners[(owner["owner_kind"], owner["owner_id"])] = owner
        rows = conn.execute(
            """
            SELECT p.person_id, p.display_name, p.person_code
            FROM account_members am
            JOIN people p ON p.person_id = am.person_id
            WHERE am.account_id = ? AND p.active = 1
            ORDER BY p.display_name, p.person_id
            """,
            (relationship["account_id"],),
        ).fetchall()
        for row in rows:
            owner = _person_owner(row, source_role="covered_client")
            owners[(owner["owner_kind"], owner["owner_id"])] = owner
    return sorted(owners.values(), key=lambda row: (row.get("display_name") or "", row.get("owner_kind") or "", row.get("owner_id") or ""))


def _relationship_defaults_for_invoice(conn: sqlite3.Connection, invoice: dict[str, Any]) -> list[sqlite3.Row]:
    eligible_ids = {client["person_id"] for client in _eligible_filing_clients(conn, invoice["invoice_id"])}
    if not eligible_ids:
        return []
    rows = conn.execute(
        """
        SELECT ca.*
        FROM client_accounts ca
        WHERE ca.active = 1 AND ca.default_billing_party_id = ?
        ORDER BY ca.updated_at DESC, ca.created_at DESC
        """,
        (invoice["bill_to_party_id"],),
    ).fetchall()
    matches = []
    for row in rows:
        member_ids = {
            member["person_id"]
            for member in conn.execute(
                "SELECT person_id FROM account_members WHERE account_id = ?",
                (row["account_id"],),
            ).fetchall()
        }
        if eligible_ids.issubset(member_ids):
            matches.append(row)
    return matches


def resolve_invoice_filing_owner(conn: sqlite3.Connection, invoice_id: str) -> dict[str, Any]:
    invoice_row = conn.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
    if not invoice_row:
        raise ValueError("Invoice was not found.")
    invoice = dict(invoice_row)
    eligible = _eligible_filing_clients(conn, invoice_id)
    eligible_owners = _eligible_filing_owners(conn, invoice_id)
    eligible_ids = {client["person_id"] for client in eligible}
    eligible_owner_map = {
        (owner["owner_kind"], owner["owner_id"]): owner
        for owner in eligible_owners
    }
    stored_id = invoice.get("filing_owner_person_id")
    stored_kind = invoice.get("filing_owner_kind") or ("person" if stored_id else None)
    stored_record_id = invoice.get("filing_owner_record_id") or stored_id
    party = conn.execute(
        "SELECT * FROM billing_parties WHERE billing_party_id = ?",
        (invoice["bill_to_party_id"],),
    ).fetchone()
    selected = None
    source = "unresolved"
    message = ""

    if stored_record_id and stored_kind:
        selected = eligible_owner_map.get((stored_kind, stored_record_id))
        if selected:
            source = "invoice_selection"
        elif invoice["status"] in ("finalized", "void"):
            if stored_kind == "billing_party" and stored_record_id:
                selected = {
                    "owner_kind": "billing_party",
                    "owner_id": stored_record_id,
                    "billing_party_id": stored_record_id,
                    "display_name": invoice.get("filing_owner_display_name_snapshot"),
                }
                source = "finalized_snapshot"
            elif stored_id:
                selected = {
                    "owner_kind": "person",
                    "owner_id": stored_id,
                    "person_id": stored_id,
                    "person_code": invoice.get("filing_owner_person_code_snapshot"),
                    "display_name": invoice.get("filing_owner_display_name_snapshot"),
                }
                source = "finalized_snapshot"
            else:
                message = "Selected filing client is no longer eligible for this draft."
        else:
            message = "Selected filing client is no longer eligible for this draft."

    relationships = _relationship_defaults_for_invoice(conn, invoice)
    if not selected:
        default_keys = []
        for relationship in relationships:
            default_kind = relationship["default_filing_owner_kind"] or ("person" if relationship["default_filing_owner_person_id"] else None)
            default_id = relationship["default_filing_owner_record_id"] or relationship["default_filing_owner_person_id"]
            if default_kind and default_id and (default_kind, default_id) in eligible_owner_map:
                default_keys.append((default_kind, default_id))
        unique_defaults = sorted(set(default_keys))
        if len(unique_defaults) == 1:
            selected = eligible_owner_map[unique_defaults[0]]
            source = "relationship_default"

    if not selected and party and party["billing_party_type"] == "organization":
        selected = eligible_owner_map.get(("billing_party", party["billing_party_id"]))
        if selected:
            source = "billing_organization"

    if not selected and party and party["person_id"]:
        selected = eligible_owner_map.get(("person", party["person_id"]))
        if selected:
            source = "bill_to_client" if party["person_id"] in eligible_ids else "payer"

    if not selected and len(eligible_owners) == 1:
        selected = eligible_owners[0]
        source = "single_eligible_owner"

    if not selected and len(eligible_owners) > 1:
        message = "Choose where this invoice should be filed."
    elif not selected and not eligible_owners:
        message = "Add at least one connected filing owner before choosing where to file this invoice."

    return {
        "selected": selected,
        "eligible_clients": eligible,
        "eligible_owners": eligible_owners,
        "source": source,
        "required": invoice["status"] == "draft",
        "message": message,
    }


def update_invoice_filing_owner(
    conn: sqlite3.Connection,
    invoice_id: str,
    person_id: str | None = None,
    *,
    owner_kind: str | None = None,
    owner_id: str | None = None,
    expected_revision: int | None = None,
) -> dict[str, Any]:
    _draft(conn, invoice_id)
    resolution = resolve_invoice_filing_owner(conn, invoice_id)
    eligible_owners = {
        (owner["owner_kind"], owner["owner_id"]): owner
        for owner in resolution["eligible_owners"]
    }
    requested_kind = str(owner_kind or "").strip()
    requested_id = str(owner_id or "").strip()
    legacy_person_id = str(person_id or "").strip()
    if not requested_kind and legacy_person_id:
        requested_kind = "person"
        requested_id = legacy_person_id
    chosen = eligible_owners.get((requested_kind, requested_id)) if requested_kind and requested_id else None
    if requested_id and not chosen:
        raise ValueError("File invoice under must be one of the eligible connected filing owners.")
    chosen_kind = chosen["owner_kind"] if chosen else None
    chosen_id = chosen["owner_id"] if chosen else None
    chosen_person_id = chosen.get("person_id") if chosen_kind == "person" else None
    conn.execute("BEGIN IMMEDIATE")
    try:
        locked = _draft(conn, invoice_id)
        if expected_revision is not None and locked["revision"] != expected_revision:
            raise ValueError("This draft changed. Reopen the invoice before making edits.")
        conn.execute(
            """
            UPDATE invoices
            SET filing_owner_kind = ?,
                filing_owner_record_id = ?,
                filing_owner_person_id = ?,
                revision = revision + 1,
                updated_at = ?
            WHERE invoice_id = ?
            """,
            (chosen_kind, chosen_id, chosen_person_id, now_iso(), invoice_id),
        )
        _audit(conn, "invoice", invoice_id, "filing_owner_selected", {
            "filing_owner_kind": chosen_kind,
            "filing_owner_record_id": chosen_id,
            "filing_owner_person_id": chosen_person_id,
        })
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return get_invoice(conn, invoice_id)


def trusted_invoice_document_action(
    conn: sqlite3.Connection,
    invoice_id: str,
    action: str,
    *,
    pdf_root: str | Path | None = None,
) -> dict[str, Any]:
    if action not in {"open_pdf", "show_in_finder", "open_client_folder"}:
        raise ValueError("Unsupported invoice document action.")
    row = conn.execute(
        "SELECT status, pdf_path, filing_owner_person_id FROM invoices WHERE invoice_id = ?",
        (invoice_id,),
    ).fetchone()
    if not row:
        raise ValueError("Invoice was not found.")
    if row["status"] not in ("finalized", "void"):
        raise ValueError("Only finalized or void invoices have stored document actions.")
    pdf_text = str(row["pdf_path"] or "").strip()
    if not pdf_text:
        raise ValueError("No PDF file is stored for this invoice.")
    pdf_path = Path(pdf_text).expanduser()
    root = Path(pdf_root or os.getenv("JORDANA_INVOICES_DIR", "Invoices")).expanduser()
    try:
        resolved_pdf = pdf_path.resolve(strict=False)
        resolved_root = root.resolve(strict=False)
        resolved_pdf.relative_to(resolved_root)
    except (OSError, ValueError):
        raise ValueError("Stored invoice path is outside the configured invoice folder.")
    if not resolved_pdf.is_file():
        raise ValueError("The PDF file for this invoice is missing from the expected location.")
    args = ["open", str(resolved_pdf)]
    if action == "show_in_finder":
        args = ["open", "-R", str(resolved_pdf)]
    elif action == "open_client_folder":
        target = _client_invoice_folder_for_pdf(resolved_root, resolved_pdf)
        if not target.is_dir():
            raise ValueError("The client invoice folder is missing.")
        args = ["open", str(target)]
    subprocess.run(args, check=True)
    return {"ok": True, "action": action}


def list_invoice_records(
    conn: sqlite3.Connection,
    *,
    status: str | None = None,
    search: str | None = None,
    bill_to_party_id: str | None = None,
    participant_person_id: str | None = None,
    payment_status: str | None = None,
    invoice_date_from: str | None = None,
    invoice_date_to: str | None = None,
    billing_month: str | None = None,
    service_period_from: str | None = None,
    service_period_to: str | None = None,
    sort_by: str = "bill_to_last_name",
    sort_dir: str = "asc",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    init_db(conn)
    conditions: list[str] = []
    params: list[Any] = []

    if status in INVOICE_STATUSES:
        conditions.append("i.status = ?")
        params.append(status)

    search_text = (search or "").strip()
    if search_text:
        conditions.append("""(i.invoice_number LIKE ? OR bp.billing_name LIKE ? OR i.bill_to_name_snapshot LIKE ?
            OR EXISTS(SELECT 1 FROM invoice_line_items x WHERE x.invoice_id=i.invoice_id AND x.participants_snapshot LIKE ?))""")
        params.extend([f"%{search_text}%"] * 4)

    if bill_to_party_id:
        conditions.append("i.bill_to_party_id = ?")
        params.append(bill_to_party_id)

    if participant_person_id:
        conditions.append(
            "i.invoice_id IN ("
            " SELECT DISTINCT li.invoice_id FROM invoice_line_items li"
            " JOIN session_participants sp ON sp.session_id = li.source_session_id"
            " WHERE sp.person_id = ?)"
        )
        params.append(participant_person_id)

    if invoice_date_from:
        conditions.append("i.invoice_date >= ?")
        params.append(invoice_date_from)

    if invoice_date_to:
        conditions.append("i.invoice_date <= ?")
        params.append(invoice_date_to)

    if billing_month:
        conditions.append("COALESCE(NULLIF(TRIM(i.billing_month), ''), substr(i.billing_period_start, 1, 7)) = ?")
        params.append(billing_month)

    if service_period_from:
        conditions.append("i.billing_period_start >= ?")
        params.append(service_period_from)

    if service_period_to:
        conditions.append("i.billing_period_end <= ?")
        params.append(service_period_to)

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

    sort_col = _VALID_SORT_FIELDS.get(sort_by, "bp.billing_name")
    sort_direction = "DESC" if (sort_dir or "desc").lower() == "desc" else "ASC"
    # Secondary sort for deterministic newest-first invoice library display.
    secondary = "i.invoice_number DESC" if sort_col != "i.invoice_number" else "i.created_at DESC"

    rows = conn.execute(
        f"""
        SELECT i.*, bp.billing_name AS current_bill_to_name,
               bp.billing_party_type AS bill_to_type,
               bp.person_id AS bill_to_person_id,
               bill_to_person.first_name AS bill_to_first_name,
               bill_to_person.last_name AS bill_to_last_name,
               fp.display_name AS filing_owner_current_name,
               fp.person_code AS filing_owner_current_code,
               COUNT(DISTINCT li.invoice_line_item_id) AS line_count,
               GROUP_CONCAT(DISTINCT li.participants_snapshot) AS participants_display
        FROM invoices i
        JOIN billing_parties bp ON bp.billing_party_id = i.bill_to_party_id
        LEFT JOIN people bill_to_person ON bill_to_person.person_id = bp.person_id
        LEFT JOIN people fp ON fp.person_id = i.filing_owner_person_id
        LEFT JOIN invoice_line_items li ON li.invoice_id = i.invoice_id
        {where}
        GROUP BY i.invoice_id
        ORDER BY {sort_col} {sort_direction}, {secondary}, i.created_at DESC, i.invoice_id DESC
        """,
        params,
    ).fetchall()

    # Enrich with payment info and post-filter by payment_status
    enriched: list[dict[str, Any]] = []
    for row in rows:
        record = dict(row)
        invoice_id = record["invoice_id"]
        paid_cents = _invoice_paid_cents(conn, invoice_id)
        total_cents = int(record.get("total_cents") or 0)
        balance_cents = max(total_cents - paid_cents, 0)
        record["paid_cents"] = paid_cents
        record["balance_cents"] = balance_cents
        record["payment_status"] = _derive_payment_status(record["status"], paid_cents, total_cents)
        record["filing_owner_display"] = (
            record.get("filing_owner_display_name_snapshot")
            or record.get("filing_owner_current_name")
            or ""
        )
        # Deduplicate participant names from the concatenated snapshot
        raw_participants = record.get("participants_display") or ""
        if raw_participants:
            seen: list[str] = []
            for name in raw_participants.split(","):
                name = name.strip()
                if name and name not in seen:
                    seen.append(name)
            record["participants_display"] = ", ".join(seen)
        else:
            record["participants_display"] = ""
        record["service_period"] = _invoice_service_period_key(record)
        enriched.append(record)

    # Post-filter by payment_status (derived field)
    valid_payment_statuses = {"paid", "unpaid", "partially_paid", "void"}
    if payment_status and payment_status in valid_payment_statuses:
        enriched = [r for r in enriched if r["payment_status"] == payment_status]

    if sort_by in {"bill_to_first_name", "bill_to_last_name"}:
        reverse = (sort_dir or "asc").lower() == "desc"
        enriched.sort(key=_last_name_sort_key, reverse=reverse)

    total = len(enriched)
    status_totals = _status_totals(enriched)
    draft_month_map: dict[str, dict[str, Any]] = {}
    for record in enriched:
        if record.get("status") != "draft":
            continue
        month = str(record.get("billing_month") or "").strip() or "Unassigned"
        entry = draft_month_map.setdefault(
            month,
            {"billing_month": month, "draft_count": 0, "total_cents": 0},
        )
        entry["draft_count"] += 1
        entry["total_cents"] += int(record.get("total_cents") or 0)
    draft_month_totals = sorted(
        draft_month_map.values(),
        key=lambda item: item["billing_month"],
        reverse=True,
    )
    month_rows = conn.execute(
        """
        SELECT DISTINCT COALESCE(NULLIF(TRIM(billing_month), ''), substr(billing_period_start, 1, 7)) AS billing_month
        FROM invoices
        WHERE COALESCE(NULLIF(TRIM(billing_month), ''), substr(billing_period_start, 1, 7)) IS NOT NULL
          AND TRIM(COALESCE(NULLIF(TRIM(billing_month), ''), substr(billing_period_start, 1, 7))) != ''
        ORDER BY billing_month DESC
        """
    ).fetchall()
    service_period_options = [
        {"value": row["billing_month"], "label": format_month_label(row["billing_month"])}
        for row in month_rows
    ]

    # Paginate
    if limit > 0:
        page_items = enriched[offset:offset + limit]
    else:
        page_items = enriched[offset:]

    for item in page_items:
        if item["status"] == "finalized":
            item["delivery"] = delivery(conn, item["invoice_id"])

    return {
        "items": page_items,
        "total": total,
        "limit": limit,
        "offset": offset,
        "draft_month_totals": draft_month_totals,
        "billing_month_options": [row["billing_month"] for row in month_rows],
        "service_period_options": service_period_options,
        "status_totals": status_totals,
    }


def get_invoice(conn: sqlite3.Connection, invoice_id: str, *, sync_draft_delivery: bool = True, apply_credit: bool = True) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
    if not row:
        raise ValueError("Invoice was not found.")
    if sync_draft_delivery and row["status"] == "draft":
        synchronize_draft_delivery_method(conn, invoice_id)
        row = conn.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
    lines = invoice_line_rows(conn, invoice_id)
    current_profile = conn.execute("SELECT * FROM business_profile WHERE active = 1 LIMIT 1").fetchone()
    current_party = conn.execute("SELECT * FROM billing_parties WHERE billing_party_id = ?", (row["bill_to_party_id"],)).fetchone()
    profile = dict(current_profile) if current_profile and row["status"] == "draft" else None
    party = _invoice_render_party(conn, current_party)
    invoice = dict(row)
    line_dicts = [dict(line) for line in lines]
    paid_cents = _invoice_paid_cents(conn, invoice_id)
    total_cents = int(invoice.get("total_cents") or 0)
    invoice["paid_cents"] = paid_cents
    invoice["balance_cents"] = max(total_cents - paid_cents, 0)
    if invoice["status"] == "void":
        invoice["balance_cents"] = 0
    invoice["payment_status"] = _derive_payment_status(invoice["status"], paid_cents, total_cents)
    filing = resolve_invoice_filing_owner(conn, invoice_id)
    invoice["filing_owner_display"] = (
        invoice.get("filing_owner_display_name_snapshot")
        or (filing.get("selected") or {}).get("display_name")
        or ""
    )
    if invoice.get("correction_of_invoice_id"):
        parent = conn.execute(
            "SELECT invoice_id, invoice_number, status FROM invoices WHERE invoice_id = ?",
            (invoice["correction_of_invoice_id"],),
        ).fetchone()
        invoice["correction_parent_invoice"] = dict(parent) if parent else None
    else:
        invoice["correction_parent_invoice"] = None
    replacement = conn.execute(
        """
        SELECT invoice_id, invoice_number, status
        FROM invoices
        WHERE correction_of_invoice_id = ? AND status IN ('draft', 'finalized')
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (invoice_id,),
    ).fetchone()
    invoice["replacement_invoice"] = dict(replacement) if replacement else None
    invoice["has_payment_history"] = _invoice_has_payment_history(conn, invoice_id)
    invoice["correction_available"] = (
        invoice["status"] == "finalized" and not invoice["has_payment_history"]
    )
    invoice["correction_block_reason"] = (
        "This invoice cannot be corrected because payment history is attached to it."
        if invoice["status"] == "finalized" and invoice["has_payment_history"]
        else None
    )
    if invoice["status"] in ("finalized", "void") and invoice.get("pdf_path"):
        version = invoice.get("pdf_sha256") or invoice.get("updated_at") or invoice_id
        invoice["final_pdf_url"] = f"/api/invoices/{invoice_id}/final-pdf?v={version}"
    bill_to_options = _draft_bill_to_options(conn, invoice_id, invoice) if invoice["status"] == "draft" else []

    # 1. Parse and validate as_finalized_summary snapshot if finalized
    as_finalized_summary = None
    if invoice["status"] in ("finalized", "void"):
        snapshot_str = invoice.get("account_summary_snapshot")
        if snapshot_str:
            import json
            try:
                snapshot = json.loads(snapshot_str)
                if isinstance(snapshot, dict) and snapshot.get("version") == 1:
                    required_keys = {
                        "current_invoice_total_cents",
                        "current_invoice_paid_cents",
                        "current_invoice_balance_cents",
                        "prior_unpaid_balance_cents",
                        "total_amount_due_cents",
                        "prior_invoices",
                    }
                    if required_keys.issubset(snapshot.keys()) and isinstance(snapshot["prior_invoices"], list):
                        as_finalized_summary = snapshot
            except Exception:
                as_finalized_summary = None

    # 2. Construct dynamic current status of this selected invoice
    current_status = {
        "current_invoice_total_cents": total_cents,
        "current_invoice_paid_cents": paid_cents,
        "current_invoice_balance_cents": invoice["balance_cents"],
    }

    # 3. Compute dynamic summary for draft, or use snapshot for finalized
    if invoice["status"] == "draft":
        effective_summary = calculate_invoice_account_summary(conn, invoice_id, preview_credit=apply_credit)
        # Previews never spend funds. Revalidate under the finalization lock.
        available = effective_summary["available_credit_cents"]
        proposed = min(available, effective_summary["current_invoice_balance_cents"]) if apply_credit else 0
        effective_summary["credit_applied_cents"] += proposed
        effective_summary["available_credit_cents"] -= proposed
        effective_summary["current_invoice_paid_cents"] += proposed
        effective_summary["current_invoice_balance_cents"] -= proposed
        effective_summary["total_amount_due_cents"] -= proposed
        invoice["available_credit_cents"] = available
        invoice["proposed_credit_cents"] = proposed
        invoice["apply_credit"] = apply_credit
    else:
        effective_summary = as_finalized_summary

    return {
        "invoice": invoice,
        "lines": line_dicts,
        "business_profile": profile,
        "billing_party": party,
        "bill_to_options": bill_to_options,
        "filing_owner": filing,
        "as_finalized_summary": as_finalized_summary,
        "delivery": delivery(conn, invoice_id) if invoice["status"] == "finalized" else None,
        "current_status": current_status,
        "render_model": build_invoice_render_model(
            invoice,
            line_dicts,
            business_profile=dict(current_profile) if current_profile else None,
            billing_party=party,
            account_summary=effective_summary,
        ),
    }


def _draft_bill_to_options(conn: sqlite3.Connection, invoice_id: str, invoice: dict[str, Any]) -> list[dict[str, Any]]:
    linked_rows = conn.execute(
        """
        SELECT DISTINCT bp.*
        FROM invoice_line_items li
        JOIN sessions s ON s.id = li.source_session_id
        JOIN billing_parties bp ON bp.billing_party_id = s.billing_party_id
        WHERE li.invoice_id = ? AND bp.active = 1
        ORDER BY LOWER(bp.billing_name), bp.billing_party_id
        """,
        (invoice_id,),
    ).fetchall()
    options: list[dict[str, Any]] = []
    seen: set[str] = set()

    current_id = invoice.get("bill_to_party_id")
    if current_id:
        current = conn.execute(
            "SELECT * FROM billing_parties WHERE billing_party_id = ?",
            (current_id,),
        ).fetchone()
        if current:
            options.append(dict(current))
            seen.add(current["billing_party_id"])

    for row in linked_rows:
        if row["billing_party_id"] in seen:
            continue
        options.append(dict(row))
        seen.add(row["billing_party_id"])
    return options


def eligible_sessions(
    conn: sqlite3.Connection,
    billing_party_id: str | None = None,
    period_start: str | None = None,
    period_end: str | None = None,
) -> list[dict[str, Any]]:
    init_db(conn)
    filters = ["1=1"]
    params: list[Any] = []
    if billing_party_id:
        filters.append("s.billing_party_id = ?")
        params.append(billing_party_id)
    if period_start:
        filters.append("s.session_date >= ?")
        params.append(period_start)
    if period_end:
        filters.append("s.session_date <= ?")
        params.append(period_end)
    rows = conn.execute(
        f"""
        SELECT s.*, bp.billing_name,
          GROUP_CONCAT(COALESCE(p.display_name, sp.participant_name), ' & ') AS participants
        FROM sessions s
        LEFT JOIN billing_parties bp ON bp.billing_party_id = s.billing_party_id
        LEFT JOIN session_participants sp ON sp.session_id = s.id
        LEFT JOIN people p ON p.person_id = sp.person_id
        WHERE {' AND '.join(filters)}
        GROUP BY s.id ORDER BY s.session_date, s.start_at
        """, params
    ).fetchall()
    result = []
    for row in rows:
        reasons = invoice_ineligibility_reasons(conn, row)
        item = dict(row)
        item["eligible"] = not reasons
        item["ineligibility_reasons"] = reasons
        result.append(item)
    return result


def invoice_ineligibility_reasons(
    conn: sqlite3.Connection,
    session: sqlite3.Row | dict[str, Any],
    excluding_invoice_id: str | None = None,
    excluding_invoice_ids: set[str] | None = None,
) -> list[str]:
    s = dict(session)
    reasons = []
    if s.get("review_status") != "approved": reasons.append("Session is not approved")
    count = conn.execute("SELECT COUNT(*) FROM session_participants WHERE session_id = ?", (s["id"],)).fetchone()[0]
    if not count: reasons.append("Participants are not confirmed")
    if not s.get("billing_party_id"): reasons.append("Bill-to party is not confirmed")
    elif not conn.execute("SELECT 1 FROM billing_parties WHERE billing_party_id=? AND active=1",
                          (s["billing_party_id"],)).fetchone():
        reasons.append("Bill-to party is inactive or missing; confirm an active payer")
    if s.get("approved_rate_cents") is None and s.get("rate_cents_snapshot") is None: reasons.append("Approved charged amount is missing")
    amount = s.get("rate_cents_snapshot") if s.get("rate_cents_snapshot") is not None else s.get("approved_rate_cents")
    if amount is not None and int(amount) < 0: reasons.append("Approved amount cannot be negative")
    if s.get("appointment_status") == "scheduled": reasons.append("Future scheduled session is not invoice eligible")
    if s.get("billable_status") in {"excluded", "nonbillable"}: reasons.append("Session is excluded or nonbillable")
    if normalize_payment_status(s.get("payment_status")) == "paid_at_session":
        charge_cents = s.get("rate_cents_snapshot")
        if charge_cents is None:
            charge_cents = s.get("approved_rate_cents")
        paid_rows = conn.execute(
            """
            SELECT p.payment_id, p.billing_party_id, p.amount_cents - p.credit_cents AS amount_cents,
                   pa.allocation_id, pa.session_id, pa.invoice_line_item_id,
                   pa.amount_cents AS allocation_amount_cents
            FROM payments p
            LEFT JOIN payment_allocations pa
              ON pa.payment_id = p.payment_id AND pa.status = 'active' AND pa.credit_cents = 0
            WHERE p.source_type = 'paid_at_session_backfill'
              AND p.source_session_id = ?
              AND p.status = 'posted'
            """,
            (s["id"],),
        ).fetchall()
        valid_paid_record = (
            len(paid_rows) == 1
            and paid_rows[0]["allocation_id"]
            and paid_rows[0]["billing_party_id"] == s.get("billing_party_id")
            and charge_cents is not None
            and int(paid_rows[0]["amount_cents"] or 0) == int(charge_cents)
            and paid_rows[0]["session_id"] == s["id"]
            and int(paid_rows[0]["allocation_amount_cents"] or 0) == int(charge_cents)
        )
        if not valid_paid_record:
            reasons.append("Paid-at-session payment record is missing or does not match the approved session")
    if s.get("appointment_status") in {"cancelled", "no_show", "timely_cancellation"} and s.get("billing_treatment") not in {"billable", "waived"}:
        reasons.append("Cancelled, timely-cancellation, or no-show session requires explicit invoice treatment")
    if s.get("appointment_status") == "late_cancellation" and s.get("billing_treatment") not in {"bill_full_fee", "custom_fee", "waived"}:
        reasons.append("Late cancellation requires explicit billing treatment")
    params: list[Any] = [s["id"]]
    excluded_ids = set(excluding_invoice_ids or set())
    if excluding_invoice_id:
        excluded_ids.add(excluding_invoice_id)
    invoice_filter = ""
    if excluded_ids:
        placeholders = ", ".join("?" for _ in excluded_ids)
        invoice_filter = f"AND i.invoice_id NOT IN ({placeholders})"
        params.extend(sorted(excluded_ids))
    attached = conn.execute(
        f"""SELECT i.status FROM invoice_line_items li JOIN invoices i ON i.invoice_id = li.invoice_id
        WHERE li.source_session_id = ? AND i.status IN ('draft','finalized') {invoice_filter} LIMIT 1""", params
    ).fetchone()
    if attached: reasons.append("Session is already attached to an active invoice")
    return reasons


def _last_day_of_month(year: int, month: int) -> date:
    if month == 12:
        return date(year, 12, 31)
    from datetime import timedelta
    return date(year, month + 1, 1) - timedelta(days=1)


def _derive_billing_month(start: str, end: str) -> str | None:
    """Return YYYY-MM if start..end is exactly one complete calendar month, else None."""
    try:
        d_start = date.fromisoformat(start[:10])
        d_end = date.fromisoformat(end[:10])
    except (ValueError, TypeError):
        return None
    if d_start.day != 1:
        return None
    if d_start.year != d_end.year or d_start.month != d_end.month:
        return None
    if d_end != _last_day_of_month(d_start.year, d_start.month):
        return None
    return f"{d_start.year:04d}-{d_start.month:02d}"


def create_invoice_draft(conn: sqlite3.Connection, data: dict[str, Any]) -> dict[str, Any]:
    init_db(conn)
    billing_party_id = str(data.get("bill_to_party_id") or "")
    party = conn.execute("SELECT * FROM billing_parties WHERE billing_party_id = ? AND active = 1", (billing_party_id,)).fetchone()
    if not party: raise ValueError("Select an active bill-to party.")

    billing_month = str(data.get("billing_month") or "").strip() or None
    start = str(data.get("billing_period_start") or "")
    end = str(data.get("billing_period_end") or "")

    if billing_month:
        # Validate YYYY-MM format
        try:
            bm_year, bm_mon = billing_month.split("-")
            bm_year_i, bm_mon_i = int(bm_year), int(bm_mon)
            if bm_mon_i < 1 or bm_mon_i > 12:
                raise ValueError
        except (ValueError, TypeError):
            raise ValueError("billing_month must be in YYYY-MM format.")
        derived_start = date(bm_year_i, bm_mon_i, 1).isoformat()
        derived_end = _last_day_of_month(bm_year_i, bm_mon_i).isoformat()
        if start and end:
            if start != derived_start or end != derived_end:
                raise ValueError(
                    f"billing_period_start/end ({start} to {end}) do not match "
                    f"billing_month {billing_month} ({derived_start} to {derived_end})."
                )
        start, end = derived_start, derived_end
    else:
        if not start or not end or start > end:
            raise ValueError("A valid billing period is required.")
        billing_month = _derive_billing_month(start, end)

    requested = str(data.get("delivery_method") or "").strip()
    if requested and requested not in DELIVERY_METHODS:
        raise ValueError("Invalid delivery method.")
    if requested in ("email", "mail", "both"):
        method = requested
    else:
        method = str(party["preferred_delivery_method"] or "unresolved")
        if method not in DELIVERY_METHODS:
            method = "unresolved"
    supplement_sequence = int(data.get("supplement_sequence") or 0)
    if supplement_sequence < 0:
        raise ValueError("supplement_sequence cannot be negative.")
    invoice_id, now = new_id(), now_iso()
    conn.execute(
        """INSERT INTO invoices (
          invoice_id, status, bill_to_party_id, billing_period_start, billing_period_end,
          billing_month, supplement_sequence,
          invoice_date, delivery_method, notes, created_at, updated_at
        ) VALUES (?, 'draft', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (invoice_id, billing_party_id, start, end, billing_month, supplement_sequence,
         data.get("invoice_date") or date.today().isoformat(), method, data.get("notes"), now, now),
    )
    _audit(conn, "invoice", invoice_id, "draft_created", {"bill_to_party_id": billing_party_id, "billing_month": billing_month})
    conn.commit()
    session_ids = data.get("session_ids") or []
    if session_ids:
        try:
            add_sessions_to_draft(conn, invoice_id, session_ids)
        except Exception:
            conn.execute("DELETE FROM audit_log WHERE entity_type = 'invoice' AND entity_id = ?", (invoice_id,))
            conn.execute("DELETE FROM invoices WHERE invoice_id = ?", (invoice_id,))
            conn.commit()
            raise
    result = get_invoice(conn, invoice_id)
    warning = refresh_reports_after_commit(conn)
    if warning:
        result["report_warning"] = warning
    return result


def start_invoice_correction(conn: sqlite3.Connection, invoice_id: str, reason: str) -> dict[str, Any]:
    """Create an editable correction draft for an unpaid finalized invoice.

    The original invoice stays finalized until the correction draft is
    successfully finalized. This keeps abandoning a correction safe while
    allowing the draft editor to reuse its existing correction controls.
    """
    reason = str(reason or "").strip()
    if not reason:
        raise ValueError("A correction reason is required.")

    try:
        conn.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError as error:
        if "locked" in str(error).lower():
            raise DatabaseBusyError(
                "Cannot start invoice correction: database is locked by another operation. "
                "Please retry in a moment."
            ) from error
        raise

    try:
        original = conn.execute(
            "SELECT * FROM invoices WHERE invoice_id = ?",
            (invoice_id,),
        ).fetchone()
        if not original:
            raise ValueError("Invoice was not found.")
        if original["status"] != "finalized":
            raise ValueError("Only a finalized invoice can be corrected.")
        if _invoice_has_payment_history(conn, invoice_id):
            raise ValueError(
                "This invoice cannot be corrected because payment history is attached to it."
            )

        existing = conn.execute(
            """
            SELECT invoice_id
            FROM invoices
            WHERE correction_of_invoice_id = ? AND status = 'draft'
            LIMIT 1
            """,
            (invoice_id,),
        ).fetchone()
        if existing:
            conn.commit()
            return get_invoice(conn, existing["invoice_id"])

        draft_id = new_id()
        now = now_iso()
        conn.execute(
            """
            INSERT INTO invoices (
              invoice_id, status, bill_to_party_id, billing_period_start,
              billing_period_end, invoice_date, currency, adjustment_cents,
              delivery_method, notes, filing_owner_kind, filing_owner_record_id,
              filing_owner_person_id, filing_owner_person_code_snapshot,
              filing_owner_display_name_snapshot, billing_month,
              supplement_sequence, correction_of_invoice_id, correction_reason,
              created_at, updated_at
            ) VALUES (
              ?, 'draft', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            """,
            (
                draft_id,
                original["bill_to_party_id"],
                original["billing_period_start"],
                original["billing_period_end"],
                original["invoice_date"],
                original["currency"],
                original["adjustment_cents"],
                original["delivery_method"],
                original["notes"],
                original["filing_owner_kind"],
                original["filing_owner_record_id"],
                original["filing_owner_person_id"],
                original["filing_owner_person_code_snapshot"],
                original["filing_owner_display_name_snapshot"],
                original["billing_month"],
                original["supplement_sequence"],
                invoice_id,
                reason,
                now,
                now,
            ),
        )

        line_fields = (
            "source_session_id", "sort_order", "service_date", "participants_snapshot",
            "service_catalog_id", "service_name_snapshot", "billing_session_type_snapshot",
            "time_category_snapshot", "appointment_status_snapshot", "billing_treatment_snapshot",
            "scheduled_rate_cents_snapshot", "duration_minutes", "description_snapshot",
            "custom_service_description_snapshot", "custom_service_code_snapshot", "code_only", "quantity",
            "unit_amount_cents", "line_amount_cents",
        )
        placeholders = ", ".join("?" for _ in line_fields)
        for line in invoice_line_rows(conn, invoice_id):
            conn.execute(
                f"""
                INSERT INTO invoice_line_items (
                  invoice_line_item_id, invoice_id, {', '.join(line_fields)}, created_at, updated_at
                ) VALUES (?, ?, {placeholders}, ?, ?)
                """,
                (
                    new_id(), draft_id,
                    *[line[field] for field in line_fields],
                    now, now,
                ),
            )
        _recalculate(conn, draft_id)
        _audit(conn, "invoice", invoice_id, "correction_started", {
            "correction_draft_id": draft_id,
            "reason": reason,
        })
        _audit(conn, "invoice", draft_id, "correction_draft_created", {
            "correction_of_invoice_id": invoice_id,
            "original_invoice_number": original["invoice_number"],
            "reason": reason,
        })
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    result = get_invoice(conn, draft_id)
    warning = refresh_reports_after_commit(conn)
    if warning:
        result["report_warning"] = warning
    return result


def calendar_source_identity_for_session(
    conn: sqlite3.Connection,
    session: sqlite3.Row | dict[str, Any],
) -> str | None:
    """Return a privacy-safe identity for a session's underlying calendar event.

    A stable calendar-event identifier is preferred.  If it is unavailable,
    use an exact canonical structural identity (title, UTC start/end, duration,
    calendar) only when all fields are present.  Conflicting stable identifiers
    intentionally return None so the caller can leave the case reviewable.
    """

    candidate_id = str(session["candidate_id"] or "")
    if candidate_id:
        aliases = conn.execute(
            """
            SELECT alias_type, alias_value
            FROM candidate_identity_aliases
            WHERE candidate_id = ?
              AND alias_type = 'calendar_event_id'
            """,
            (candidate_id,),
        ).fetchall()
        event_ids = {str(row["alias_value"]) for row in aliases if row["alias_type"] == "calendar_event_id"}
        if len(event_ids) == 1:
            return "calendar_event_id:" + next(iter(event_ids))
        if len(event_ids) > 1:
            return None
    if not has_complete_structural_identity(session):
        return None
    return "structural:" + stable_hash("|".join(canonical_structural_parts(session)))


def equivalent_session_in_invoice(
    conn: sqlite3.Connection,
    invoice_id: str,
    session: sqlite3.Row | dict[str, Any],
) -> sqlite3.Row | None:
    """Find a different draft line with the same confirmed source event."""

    source_identity = calendar_source_identity_for_session(conn, session)
    if not source_identity:
        return None
    source_session_id = str(session["id"])
    lines = conn.execute(
        """
        SELECT li.invoice_line_item_id, li.source_session_id, s.*
        FROM invoice_line_items li
        JOIN sessions s ON s.id = li.source_session_id
        WHERE li.invoice_id = ?
        """,
        (invoice_id,),
    ).fetchall()
    for line in lines:
        if line["source_session_id"] == source_session_id:
            continue
        if calendar_source_identity_for_session(conn, line) == source_identity:
            return line
    return None


def _warn_duplicate_calendar_identity(
    conn: sqlite3.Connection,
    *,
    invoice_id: str,
    session: sqlite3.Row | dict[str, Any],
) -> None:
    candidate_id = str(session["candidate_id"] or "")
    if not candidate_id:
        return
    upsert_calendar_warning(
        conn,
        candidate_id=candidate_id,
        session_id=str(session["id"]),
        warning_code="duplicate_billing_identity_warning",
        reason=(
            "A session with the same confirmed calendar identity is already "
            "in this draft invoice. The duplicate was not added."
        ),
        new_value=f"draft:{invoice_id}",
    )


def _assert_no_equivalent_session_in_invoice(
    conn: sqlite3.Connection,
    invoice_id: str,
    session: sqlite3.Row | dict[str, Any],
) -> None:
    if equivalent_session_in_invoice(conn, invoice_id, session):
        _warn_duplicate_calendar_identity(conn, invoice_id=invoice_id, session=session)
        raise ValueError("A session with the same confirmed calendar identity is already included in this draft.")


def _insert_line_item(conn: sqlite3.Connection, invoice_id: str, session: sqlite3.Row | dict[str, Any], order: int) -> None:
    """Insert a single invoice line item from a session, reusing existing snapshot logic."""
    _assert_no_equivalent_session_in_invoice(conn, invoice_id, session)
    session_id = session["id"]
    values = _line_item_snapshot_values(conn, session)
    now = now_iso()
    line_item_id = new_id()
    conn.execute(
        """INSERT INTO invoice_line_items (
          invoice_line_item_id, invoice_id, source_session_id, sort_order, service_date,
          participants_snapshot, service_catalog_id, service_name_snapshot, billing_session_type_snapshot,
          time_category_snapshot, appointment_status_snapshot, billing_treatment_snapshot,
          scheduled_rate_cents_snapshot, duration_minutes, description_snapshot,
          custom_service_description_snapshot, custom_service_code_snapshot, code_only, quantity,
          unit_amount_cents, line_amount_cents, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)""",
        (
            line_item_id, invoice_id, session_id, order,
            values["service_date"], values["participants_snapshot"],
            values["service_catalog_id"], values["service_name_snapshot"],
            values["billing_session_type_snapshot"], values["time_category_snapshot"],
            values["appointment_status_snapshot"], values["billing_treatment_snapshot"],
            values["scheduled_rate_cents_snapshot"], values["duration_minutes"],
            values["description_snapshot"], values["custom_service_description_snapshot"],
            values["custom_service_code_snapshot"], values["code_only"], values["unit_amount_cents"],
            values["line_amount_cents"], now, now,
        ),
    )
    if normalize_payment_status(session["payment_status"]) == "paid_at_session":
        invoice = conn.execute(
            "SELECT bill_to_party_id FROM invoices WHERE invoice_id = ?",
            (invoice_id,),
        ).fetchone()
        allocations = conn.execute(
            """
            SELECT pa.allocation_id, p.billing_party_id
            FROM payment_allocations pa
            JOIN payments p ON p.payment_id = pa.payment_id
            WHERE pa.session_id = ?
              AND pa.status = 'active'
              AND pa.invoice_line_item_id IS NULL
              AND p.status = 'posted'
              AND p.source_type = 'paid_at_session_backfill'
            """,
            (session_id,),
        ).fetchall()
        if len(allocations) != 1 or allocations[0]["billing_party_id"] != invoice["bill_to_party_id"]:
            raise ValueError(
                "Paid-at-session payment could not be linked to the invoice because its billing record is inconsistent."
            )
        conn.execute(
            "UPDATE payment_allocations SET invoice_line_item_id = ?, updated_at = ? WHERE allocation_id = ?",
            (line_item_id, now, allocations[0]["allocation_id"]),
        )
        _audit(
            conn,
            "payment_allocation",
            allocations[0]["allocation_id"],
            "paid_at_session_allocation_linked_to_invoice",
            {"session_id": session_id, "invoice_line_item_id": line_item_id},
        )


def _line_item_snapshot_values(conn: sqlite3.Connection, session: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    session_id = session["id"]
    catalog = learn_service(conn, session["service_mode"] or "Other")
    participants = _participant_names(conn, session_id)
    service_name = catalog["display_name"]
    code = session["invoice_service_code"] if "invoice_service_code" in session.keys() else None
    description = code or _service_description(session, service_name)
    amount = session["rate_cents_snapshot"] if session["rate_cents_snapshot"] is not None else session["approved_rate_cents"]
    billing_type = session["billing_session_type"] if "billing_session_type" in session.keys() else None
    custom_desc = session["custom_service_description"] if "custom_service_description" in session.keys() else None
    custom_code = session["custom_service_code"] if "custom_service_code" in session.keys() else None
    return {
        "service_date": session["session_date"],
        "participants_snapshot": participants,
        "service_catalog_id": catalog["service_catalog_id"],
        "service_name_snapshot": service_name,
        "billing_session_type_snapshot": billing_type,
        "time_category_snapshot": session["time_category"],
        "appointment_status_snapshot": session["appointment_status"],
        "billing_treatment_snapshot": session["billing_treatment"],
        "scheduled_rate_cents_snapshot": session["scheduled_rate_cents_snapshot"] if "scheduled_rate_cents_snapshot" in session.keys() else None,
        "duration_minutes": session["approved_duration_minutes"] or session["duration_minutes"],
        "description_snapshot": description,
        "custom_service_description_snapshot": custom_desc,
        "custom_service_code_snapshot": custom_code,
        "code_only": int(bool(code)),
        "unit_amount_cents": amount,
        "line_amount_cents": amount,
    }


def _refresh_draft_line_from_session(
    conn: sqlite3.Connection,
    line: sqlite3.Row,
    session: sqlite3.Row | dict[str, Any],
) -> bool:
    values = _line_item_snapshot_values(conn, session)
    changed = any(line[key] != value for key, value in values.items())
    if not changed:
        return False
    assignments = ", ".join(f"{key} = ?" for key in values)
    conn.execute(
        f"UPDATE invoice_line_items SET {assignments}, updated_at = ? WHERE invoice_line_item_id = ?",
        (*values.values(), now_iso(), line["invoice_line_item_id"]),
    )
    return True


def refresh_correction_draft_lines_for_session(
    conn: sqlite3.Connection,
    session_id: str,
) -> list[str]:
    """Refresh replacement-draft lines after their session is re-approved.

    Correction drafts intentionally are not part of routine monthly staging.
    This explicit helper updates only an already-linked open replacement draft;
    it never changes the finalized parent invoice or its frozen PDF/snapshots.
    The caller owns the transaction.
    """
    session = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
    if not session or session["review_status"] != "approved":
        return []
    rows = conn.execute(
        """
        SELECT li.*, i.invoice_id
        FROM invoice_line_items li
        JOIN invoices i ON i.invoice_id = li.invoice_id
        JOIN invoices parent ON parent.invoice_id = i.correction_of_invoice_id
        WHERE li.source_session_id = ?
          AND i.status = 'draft'
          AND i.correction_of_invoice_id IS NOT NULL
          AND parent.status = 'finalized'
        ORDER BY i.invoice_id, li.sort_order, li.invoice_line_item_id
        """,
        (session_id,),
    ).fetchall()
    invoice_ids: list[str] = []
    for line in rows:
        invoice_id = line["invoice_id"]
        if invoice_id not in invoice_ids:
            invoice_ids.append(invoice_id)
        _refresh_draft_line_from_session(conn, line, session)
    for invoice_id in invoice_ids:
        _recalculate(conn, invoice_id)
        conn.execute(
            "UPDATE invoices SET revision = revision + 1, updated_at = ? WHERE invoice_id = ? AND status = 'draft'",
            (now_iso(), invoice_id),
        )
        _audit(
            conn,
            "invoice",
            invoice_id,
            "correction_draft_line_refreshed_after_approval",
            {"source_session_id": session_id},
        )
    return invoice_ids


def remove_correction_draft_lines_for_session(
    conn: sqlite3.Connection,
    session_id: str,
    *,
    reason: str,
) -> list[str]:
    """Remove only replacement-draft lines after an excluded correction session.

    Routine drafts are deliberately excluded. This prevents an excluded
    appointment from remaining billable in the replacement while leaving the
    historical parent invoice fully intact. The caller owns the transaction.
    """
    rows = conn.execute(
        """
        SELECT li.invoice_line_item_id, i.invoice_id, i.correction_of_invoice_id
        FROM invoice_line_items li
        JOIN invoices i ON i.invoice_id = li.invoice_id
        JOIN invoices parent ON parent.invoice_id = i.correction_of_invoice_id
        WHERE li.source_session_id = ?
          AND i.status = 'draft'
          AND i.correction_of_invoice_id IS NOT NULL
          AND parent.status = 'finalized'
        ORDER BY i.invoice_id, li.sort_order, li.invoice_line_item_id
        """,
        (session_id,),
    ).fetchall()
    parent_ids = sorted({row["correction_of_invoice_id"] for row in rows if row["correction_of_invoice_id"]})
    for parent_id in parent_ids:
        if _invoice_has_payment_history(conn, parent_id):
            raise ValueError(
                "This correction draft cannot be edited because payment history is attached to its original invoice."
            )
    invoice_ids: list[str] = []
    for row in rows:
        invoice_id = row["invoice_id"]
        if invoice_id not in invoice_ids:
            invoice_ids.append(invoice_id)
        conn.execute(
            "DELETE FROM invoice_line_items WHERE invoice_line_item_id = ? AND invoice_id = ?",
            (row["invoice_line_item_id"], invoice_id),
        )
    for invoice_id in invoice_ids:
        _recalculate(conn, invoice_id)
        conn.execute(
            "UPDATE invoices SET revision = revision + 1, updated_at = ? WHERE invoice_id = ? AND status = 'draft'",
            (now_iso(), invoice_id),
        )
        _audit(
            conn,
            "invoice",
            invoice_id,
            "correction_draft_line_removed_for_excluded_session",
            {"source_session_id": session_id, "reason": reason},
        )
    return invoice_ids


def add_sessions_to_draft(conn: sqlite3.Connection, invoice_id: str, session_ids: list[str]) -> dict[str, Any]:
    invoice = _draft(conn, invoice_id)
    # Detect same-event selections before opening the write transaction so the
    # warning survives the rejected manual add and appears in normal Review.
    for session_id in session_ids:
        session = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if session and equivalent_session_in_invoice(conn, invoice_id, session):
            _warn_duplicate_calendar_identity(conn, invoice_id=invoice_id, session=session)
            conn.commit()
            raise ValueError("A session with the same confirmed calendar identity is already included in this draft.")
    conn.execute("BEGIN IMMEDIATE")
    try:
        order = conn.execute("SELECT COALESCE(MAX(sort_order), -1) + 1 FROM invoice_line_items WHERE invoice_id = ?", (invoice_id,)).fetchone()[0]
        for session_id in session_ids:
            duplicate = conn.execute("SELECT 1 FROM invoice_line_items WHERE invoice_id = ? AND source_session_id = ?", (invoice_id, session_id)).fetchone()
            if duplicate: raise ValueError("Session is already included in this draft.")
            session = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
            if not session: raise ValueError("Source session was not found.")
            if session["billing_party_id"] != invoice["bill_to_party_id"]: raise ValueError("All invoice sessions must use the selected bill-to party.")
            reasons = invoice_ineligibility_reasons(
                conn,
                session,
                excluding_invoice_ids=_invoice_excluded_session_invoice_ids(conn, invoice_id),
            )
            if reasons: raise ValueError("Session is not invoice eligible: " + "; ".join(reasons))
            if session["session_date"] < invoice["billing_period_start"] or session["session_date"] > invoice["billing_period_end"]:
                raise ValueError("Session is outside the invoice billing period.")
            _insert_line_item(conn, invoice_id, session, order)
            order += 1
        _recalculate(conn, invoice_id)
        conn.execute("UPDATE invoices SET revision = revision + 1, updated_at = ? WHERE invoice_id = ?", (now_iso(), invoice_id))
        _audit(conn, "invoice", invoice_id, "sessions_added", {"session_ids": session_ids})
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    result = get_invoice(conn, invoice_id)
    warning = refresh_reports_after_commit(conn)
    if warning:
        result["report_warning"] = warning
    return result


def update_invoice_draft(conn: sqlite3.Connection, invoice_id: str, data: dict[str, Any]) -> dict[str, Any]:
    _draft(conn, invoice_id)
    conn.execute("BEGIN IMMEDIATE")
    try:
        locked = _draft(conn, invoice_id)
        if "expected_revision" in data and data["expected_revision"] != locked["revision"]:
            raise ValueError("This draft changed. Reopen the invoice before making edits.")
        method = data.get("delivery_method")
        if method is not None and method not in DELIVERY_METHODS: raise ValueError("Invalid delivery method.")
        delivery_scope = str(data.get("delivery_method_scope") or "invoice_only").strip()
        if delivery_scope not in {"invoice_only", "billing_details"}:
            raise ValueError("Invalid delivery method scope.")
        fields = {key: data[key] for key in ("invoice_date", "billing_period_start", "billing_period_end", "delivery_method", "notes", "adjustment_cents") if key in data}
        if "bill_to_party_id" in data:
            bill_to_party_id = str(data.get("bill_to_party_id") or "").strip()
            party = conn.execute(
                "SELECT * FROM billing_parties WHERE billing_party_id = ? AND active = 1",
                (bill_to_party_id,),
            ).fetchone()
            if not party:
                raise ValueError("Select an active bill-to party.")
            mismatch = conn.execute(
                """
                SELECT 1
                FROM invoice_line_items li
                JOIN sessions s ON s.id = li.source_session_id
                WHERE li.invoice_id = ? AND COALESCE(s.billing_party_id, '') != ?
                LIMIT 1
                """,
                (invoice_id, bill_to_party_id),
            ).fetchone()
            if mismatch:
                raise ValueError("Bill To cannot change while draft lines are linked to sessions billed to another party.")
            fields["bill_to_party_id"] = bill_to_party_id
        if "billing_period_start" in fields or "billing_period_end" in fields:
            row = conn.execute("SELECT billing_period_start, billing_period_end FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
            new_start = fields.get("billing_period_start", row["billing_period_start"])
            new_end = fields.get("billing_period_end", row["billing_period_end"])
            fields["billing_month"] = _derive_billing_month(str(new_start), str(new_end))
        if fields:
            fields["updated_at"] = now_iso()
            conn.execute(f"UPDATE invoices SET {', '.join(f'{k} = ?' for k in fields)} WHERE invoice_id = ?", (*fields.values(), invoice_id))
        if method in ("email", "mail", "both", "unresolved") and delivery_scope == "billing_details":
            invoice = conn.execute("SELECT bill_to_party_id FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
            if not invoice or not invoice["bill_to_party_id"]:
                raise ValueError("Bill-to party is missing or not found.")
            conn.execute(
                "UPDATE billing_parties SET preferred_delivery_method = ?, updated_at = ? WHERE billing_party_id = ?",
                (method, now_iso(), invoice["bill_to_party_id"]),
            )
        for index, item in enumerate(data.get("lines") or []):
            line_id = item.get("invoice_line_item_id")
            if not line_id: continue
            updates = {"sort_order": item.get("sort_order", index), "updated_at": now_iso()}
            for key in ("description_snapshot", "duration_minutes"):
                if key in item: updates[key] = item[key]
            conn.execute(f"UPDATE invoice_line_items SET {', '.join(f'{k} = ?' for k in updates)} WHERE invoice_line_item_id = ? AND invoice_id = ?", (*updates.values(), line_id, invoice_id))
        _recalculate(conn, invoice_id)
        conn.execute("UPDATE invoices SET revision = revision + 1, updated_at = ? WHERE invoice_id = ?", (now_iso(), invoice_id))
        _audit(conn, "invoice", invoice_id, "draft_updated", {"changed_fields": sorted(data)})
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    result = get_invoice(conn, invoice_id)
    warning = refresh_reports_after_commit(conn)
    if warning:
        result["report_warning"] = warning
    return result


def remove_line_from_draft(conn: sqlite3.Connection, invoice_id: str, line_id: str) -> dict[str, Any]:
    _draft(conn, invoice_id)
    conn.execute("BEGIN IMMEDIATE")
    try:
        cursor = conn.execute("DELETE FROM invoice_line_items WHERE invoice_id = ? AND invoice_line_item_id = ?", (invoice_id, line_id))
        if not cursor.rowcount: raise ValueError("Invoice line was not found.")
        _recalculate(conn, invoice_id)
        conn.execute("UPDATE invoices SET revision = revision + 1, updated_at = ? WHERE invoice_id = ?", (now_iso(), invoice_id))
        _audit(conn, "invoice", invoice_id, "line_removed", {"invoice_line_item_id": line_id})
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    result = get_invoice(conn, invoice_id)
    warning = refresh_reports_after_commit(conn)
    if warning:
        result["report_warning"] = warning
    return result


def delete_invoice_draft(conn: sqlite3.Connection, invoice_id: str) -> dict[str, Any]:
    """Delete an unfinalized draft invoice and its draft line items."""
    invoice = _draft(conn, invoice_id)
    blockers: list[str] = []
    if invoice["invoice_number"] or invoice["finalized_at"] or invoice["voided_at"]:
        blockers.append("invoice has finalized numbering or lifecycle history")
    if invoice["pdf_path"] or invoice["pdf_sha256"]:
        blockers.append("invoice has a stored PDF")
    if conn.execute(
        """
        SELECT 1
        FROM payment_allocations pa
        JOIN invoice_line_items li ON li.invoice_line_item_id = pa.invoice_line_item_id
        WHERE li.invoice_id = ?
        LIMIT 1
        """,
        (invoice_id,),
    ).fetchone():
        blockers.append("payment allocations are tied to this draft")
    if blockers:
        raise ValueError("Draft invoice cannot be deleted: " + "; ".join(blockers))

    line_count = conn.execute(
        "SELECT COUNT(*) FROM invoice_line_items WHERE invoice_id = ?",
        (invoice_id,),
    ).fetchone()[0]
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("DELETE FROM invoice_line_items WHERE invoice_id = ?", (invoice_id,))
        conn.execute("DELETE FROM invoices WHERE invoice_id = ? AND status = 'draft'", (invoice_id,))
        _audit(
            conn,
            "invoice",
            invoice_id,
            "draft_deleted",
            {
                "bill_to_party_id": invoice["bill_to_party_id"],
                "billing_month": invoice["billing_month"],
                "total_cents": invoice["total_cents"],
                "line_count": line_count,
            },
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    warning = refresh_reports_after_commit(conn)
    result = {
        "ok": True,
        "action": "deleted",
        "invoice_id": invoice_id,
        "line_count": line_count,
        "message": "Draft invoice deleted.",
    }
    if warning:
        result["report_warning"] = warning
    return result


def _session_month(session_date: str | None) -> str | None:
    """Extract YYYY-MM from a session date string, or None if invalid."""
    if not session_date:
        return None
    try:
        d = date.fromisoformat(str(session_date)[:10])
        return f"{d.year:04d}-{d.month:02d}"
    except (ValueError, TypeError):
        return None


def _consolidate_duplicate_payer_drafts(
    conn: sqlite3.Connection,
    *,
    skipped: list[dict[str, Any]] | None = None,
) -> int:
    """Merge safe draft invoices for duplicate person-linked billing parties.

    This helper is a transaction boundary immediately before monthly staging's
    per-party transactions.  Payment-linked drafts are left in place and
    reported to the caller because changing their payer would detach financial
    history from the payer that received it.  The helper returns the number of
    drafts actually consolidated; optional ``skipped`` receives reviewable
    payment-protection outcomes.
    """
    # Find persons with multiple active person-linked billing parties.
    dup_persons = conn.execute(
        """
        SELECT bp.person_id, COUNT(*) AS bp_count
        FROM billing_parties bp
        WHERE bp.active = 1 AND bp.person_id IS NOT NULL AND bp.billing_party_type = 'person'
        GROUP BY bp.person_id
        HAVING COUNT(*) > 1
        """
    ).fetchall()

    # Staging must be able to open its own BEGIN IMMEDIATE transaction below.
    # Close any setup transaction before returning as well as before starting
    # consolidation, including the repoint-only case that used to leak it.
    if conn.in_transaction:
        conn.commit()
    if not dup_persons:
        return 0

    conn.execute("BEGIN IMMEDIATE")
    consolidated = 0
    pending_skips: list[dict[str, Any]] = []
    try:
        for row in dup_persons:
            person_id = row["person_id"]
            # Get all active billing parties for this person, ordered by account reference count.
            parties = conn.execute(
                """
                SELECT bp.*,
                  (SELECT COUNT(*) FROM client_accounts ca
                   WHERE ca.default_billing_party_id = bp.billing_party_id AND ca.active = 1) AS acct_count
                FROM billing_parties bp
                WHERE bp.active = 1 AND bp.person_id = ? AND bp.billing_party_type = 'person'
                ORDER BY acct_count DESC, bp.updated_at DESC
                """,
                (person_id,),
            ).fetchall()

            canonical_id = parties[0]["billing_party_id"]
            redundant_ids = [p["billing_party_id"] for p in parties[1:]]

            for r_id in redundant_ids:
                # Find draft invoices for the redundant billing party.
                r_drafts = conn.execute(
                    "SELECT * FROM invoices WHERE bill_to_party_id = ? AND status = 'draft' "
                    "AND correction_of_invoice_id IS NULL",
                    (r_id,),
                ).fetchall()
                for r_draft in r_drafts:
                    bm = r_draft["billing_month"]
                    if not bm:
                        continue

                    # A source draft is an atomic unit.  Do not move any of its
                    # lines when one line has payment history, because doing so
                    # would transfer the payment-linked line to another payer
                    # or make its invoice impossible to delete safely.
                    protected_lines = _payment_linked_draft_lines(conn, r_draft["invoice_id"])
                    if protected_lines:
                        pending_skips.append(
                            {
                                "invoice_id": r_draft["invoice_id"],
                                "billing_party_id": r_id,
                                "billing_month": bm,
                                "canonical_billing_party_id": canonical_id,
                                "source_session_ids": [
                                    line["source_session_id"]
                                    for line in protected_lines
                                    if line["source_session_id"]
                                ],
                                "reason": PAYMENT_LINKED_DRAFT_SKIP_REASON,
                            }
                        )
                        continue

                    # Find the canonical draft for the same month.
                    canonical_draft = conn.execute(
                        "SELECT * FROM invoices WHERE bill_to_party_id = ? AND billing_month = ? "
                        "AND status = 'draft' AND correction_of_invoice_id IS NULL",
                        (canonical_id, bm),
                    ).fetchone()
                    if not canonical_draft:
                        # Repointing an unlinked draft is safe, but still counts
                        # as consolidation and is audited.
                        conn.execute(
                            "UPDATE invoices SET bill_to_party_id = ?, updated_at = ? WHERE invoice_id = ?",
                            (canonical_id, now_iso(), r_draft["invoice_id"]),
                        )
                        _audit(
                            conn,
                            "invoice",
                            r_draft["invoice_id"],
                            "duplicate_payer_draft_repointed_for_staging",
                            {
                                "old_billing_party_id": r_id,
                                "canonical_billing_party_id": canonical_id,
                                "billing_month": bm,
                            },
                        )
                        consolidated += 1
                        continue

                    # Move unlinked lines from the redundant draft to the
                    # canonical draft.  Duplicate source-session lines are
                    # discarded from the redundant draft before its invoice is
                    # deleted; payment-linked duplicates were preflighted above.
                    r_lines = conn.execute(
                        "SELECT * FROM invoice_line_items WHERE invoice_id = ? ORDER BY sort_order",
                        (r_draft["invoice_id"],),
                    ).fetchall()
                    for line in r_lines:
                        already = conn.execute(
                            "SELECT 1 FROM invoice_line_items WHERE invoice_id = ? AND source_session_id = ?",
                            (canonical_draft["invoice_id"], line["source_session_id"]),
                        ).fetchone()
                        session = conn.execute(
                            "SELECT * FROM sessions WHERE id = ?",
                            (line["source_session_id"],),
                        ).fetchone()
                        if already:
                            conn.execute(
                                "DELETE FROM invoice_line_items WHERE invoice_line_item_id = ?",
                                (line["invoice_line_item_id"],),
                            )
                        elif session and equivalent_session_in_invoice(
                            conn,
                            canonical_draft["invoice_id"],
                            session,
                        ):
                            _warn_duplicate_calendar_identity(
                                conn,
                                invoice_id=canonical_draft["invoice_id"],
                                session=session,
                            )
                            conn.execute(
                                "DELETE FROM invoice_line_items WHERE invoice_line_item_id = ?",
                                (line["invoice_line_item_id"],),
                            )
                        else:
                            order = conn.execute(
                                "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM invoice_line_items WHERE invoice_id = ?",
                                (canonical_draft["invoice_id"],),
                            ).fetchone()[0]
                            conn.execute(
                                "UPDATE invoice_line_items SET invoice_id = ?, sort_order = ? WHERE invoice_line_item_id = ?",
                                (canonical_draft["invoice_id"], order, line["invoice_line_item_id"]),
                            )
                    # Recalculate canonical draft totals.
                    _recalculate(conn, canonical_draft["invoice_id"])
                    conn.execute(
                        "UPDATE invoices SET revision = revision + 1, updated_at = ? WHERE invoice_id = ?",
                        (now_iso(), canonical_draft["invoice_id"]),
                    )
                    # Delete the now-empty redundant draft.
                    conn.execute("DELETE FROM invoices WHERE invoice_id = ?", (r_draft["invoice_id"],))
                    _audit(
                        conn,
                        "invoice",
                        r_draft["invoice_id"],
                        "consolidated_into_canonical_draft",
                        {"canonical_invoice_id": canonical_draft["invoice_id"], "billing_month": bm},
                    )
                    consolidated += 1

        conn.commit()
    except Exception:
        conn.rollback()
        raise

    if skipped is not None:
        skipped.extend(pending_skips)
    return consolidated


def _find_or_create_monthly_draft(
    conn: sqlite3.Connection,
    billing_party_id: str,
    billing_month: str,
    *,
    party_row: sqlite3.Row | None = None,
) -> tuple[sqlite3.Row, bool]:
    """Find an existing open monthly draft for (party, month) or create one.

    Returns (draft_row, created_bool).
    """
    draft = conn.execute(
        "SELECT * FROM invoices WHERE bill_to_party_id = ? AND billing_month = ? "
        "AND status = 'draft' AND correction_of_invoice_id IS NULL",
        (billing_party_id, billing_month),
    ).fetchone()
    if draft:
        return draft, False

    if party_row is None:
        party_row = conn.execute(
            "SELECT * FROM billing_parties WHERE billing_party_id = ? AND active = 1",
            (billing_party_id,),
        ).fetchone()
    if not party_row:
        raise ValueError(f"No active billing party found for {billing_party_id}")

    bm_year, bm_mon = billing_month.split("-")
    bm_year_i, bm_mon_i = int(bm_year), int(bm_mon)
    start = date(bm_year_i, bm_mon_i, 1).isoformat()
    end = _last_day_of_month(bm_year_i, bm_mon_i).isoformat()

    seq_row = conn.execute(
        "SELECT COALESCE(MAX(supplement_sequence), -1) + 1 AS next_seq "
        "FROM invoices WHERE bill_to_party_id = ? AND billing_month = ?",
        (billing_party_id, billing_month),
    ).fetchone()
    supplement_sequence = seq_row["next_seq"]

    method = str(party_row["preferred_delivery_method"] or "unresolved")
    if method not in DELIVERY_METHODS:
        method = "unresolved"

    invoice_id, now = new_id(), now_iso()
    conn.execute(
        """INSERT INTO invoices (
          invoice_id, status, bill_to_party_id, billing_period_start, billing_period_end,
          billing_month, supplement_sequence,
          invoice_date, delivery_method, notes, created_at, updated_at
        ) VALUES (?, 'draft', ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)""",
        (invoice_id, billing_party_id, start, end, billing_month, supplement_sequence,
         date.today().isoformat(), method, now, now),
    )
    _audit(conn, "invoice", invoice_id, "draft_created_staging",
           {"bill_to_party_id": billing_party_id, "billing_month": billing_month,
            "supplement_sequence": supplement_sequence})
    return conn.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone(), True


def repair_unbilled_inactive_payers(conn, session_ids=None):
    """Repair only unbilled approvals with one established active replacement.

    Every invoice/payment-linked record stays untouched, including void history.
    A replacement relationship must already have existed at approval time.
    """
    from .billing_resolution import replacement_for_inactive_payer
    rows = conn.execute("""SELECT s.* FROM sessions s
        JOIN billing_parties bp ON bp.billing_party_id=s.billing_party_id
        WHERE s.review_status='approved' AND bp.active=0
          AND s.payment_status!='paid_at_session'
          AND s.billable_status NOT IN ('excluded','nonbillable')
          AND NOT EXISTS(SELECT 1 FROM invoice_line_items li WHERE li.source_session_id=s.id)
          AND NOT EXISTS(SELECT 1 FROM payments p WHERE p.source_session_id=s.id)
          AND NOT EXISTS(SELECT 1 FROM payment_allocations pa WHERE pa.session_id=s.id)
    """).fetchall()
    allowed = set(session_ids) if session_ids is not None else None
    repairs = []
    for session in rows:
        if allowed is not None and session["id"] not in allowed:
            continue
        approval = conn.execute("SELECT created_at FROM audit_log WHERE entity_id=? AND action='approved' ORDER BY created_at DESC LIMIT 1",
                                (session["id"],)).fetchone()
        if not approval:
            continue
        participants = [dict(p) for p in conn.execute("SELECT person_id FROM session_participants WHERE session_id=?", (session["id"],))]
        replacement = replacement_for_inactive_payer(conn, session, participants, configured_before=approval[0])
        if replacement:
            repairs.append((session, replacement))
    if repairs:
        _backup_operational_database_before(conn, "repair_inactive_unbilled_payers")
        with conn:
            for session, replacement in repairs:
                conn.execute("UPDATE sessions SET account_id=?, billing_party_id=?, updated_at=? WHERE id=?",
                    (replacement["account_id"], replacement["billing_party_id"], now_iso(), session["id"]))
                _audit(conn, "session", session["id"], "unbilled_inactive_payer_repaired", {
                    "old_account_id": session["account_id"], "old_billing_party_id": session["billing_party_id"],
                    **replacement, "reason": "Unique active relationship established before approval",
                })
    return len(repairs)


def stage_approved_sessions_to_monthly_drafts(
    conn: sqlite3.Connection,
    session_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Reconcile eligible approved sessions into monthly draft invoices.

    Idempotent: repeated calls produce the same correct result.

    Groups sessions by billing_party_id + calendar billing month, reuses
    existing open monthly drafts or creates supplemental drafts, moves
    stale draft lines whose session party or month changed, and removes
    lines whose session is no longer eligible.

    Returns a structured summary; does not expose private names.
    """
    init_db(conn)

    repaired_payers = repair_unbilled_inactive_payers(conn, session_ids)

    result: dict[str, Any] = {
        "drafts_created": 0,
        "drafts_reused": 0,
        "sessions_staged": 0,
        "sessions_already_staged": 0,
        "sessions_refreshed": 0,
        "sessions_moved": 0,
        "sessions_removed_ineligible": 0,
        "sessions_skipped": [],
        "errors": [],
        "drafts_consolidated": 0,
        "drafts_consolidation_skipped": [],
        "payer_links_repaired": repaired_payers,
    }

    # --- Step 0: Consolidate drafts for duplicate person-linked billing parties ---
    consolidation_skips: list[dict[str, Any]] = []
    result["drafts_consolidated"] = _consolidate_duplicate_payer_drafts(
        conn,
        skipped=consolidation_skips,
    )
    result["drafts_consolidation_skipped"] = consolidation_skips
    for skip in consolidation_skips:
        result["errors"].append(
            {
                "billing_party_id": skip["billing_party_id"],
                "billing_month": skip["billing_month"],
                "error": skip["reason"],
                "outcome": "skipped",
            }
        )

    # --- Step 1: Determine the set of (party, month) groups to process ---

    # From eligible approved sessions
    session_filter = ""
    params: list[Any] = []
    if session_ids is not None:
        if not session_ids:
            return result
        placeholders = ", ".join("?" for _ in session_ids)
        session_filter = f" AND s.id IN ({placeholders})"
        params = list(session_ids)

    all_sessions = conn.execute(
        f"""SELECT s.* FROM sessions s
        WHERE s.review_status = 'approved' AND s.billing_party_id IS NOT NULL
              AND s.session_date IS NOT NULL{session_filter}""",
        params,
    ).fetchall()

    groups: dict[tuple[str, str], None] = {}
    for s in all_sessions:
        bm = _session_month(s["session_date"])
        if not bm:
            result["sessions_skipped"].append({
                "session_id": s["id"], "reasons": ["Invalid or nonmonthly session date"],
            })
            continue
        groups[(s["billing_party_id"], bm)] = None

    # From existing monthly drafts (to check for stale lines)
    drafts = conn.execute(
        "SELECT * FROM invoices WHERE status = 'draft' AND billing_month IS NOT NULL "
        "AND correction_of_invoice_id IS NULL"
    ).fetchall()
    for d in drafts:
        groups[(d["bill_to_party_id"], d["billing_month"])] = None

    # --- Step 2: Process each (party, month) group in its own transaction ---

    for (party_id, billing_month) in sorted(groups.keys()):
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as error:
            if "locked" in str(error).lower():
                raise DatabaseBusyError(
                    "Cannot stage invoices: database is locked by another operation. "
                    "Please retry in a moment."
                ) from error
            raise

        try:
            # Look for existing draft without creating one yet
            existing_draft = conn.execute(
                "SELECT * FROM invoices WHERE bill_to_party_id = ? AND billing_month = ? "
                "AND status = 'draft' AND correction_of_invoice_id IS NULL",
                (party_id, billing_month),
            ).fetchone()

            # --- Stale line reconciliation (only if a draft exists) ---
            draft_id: str | None = None
            draft_created = False
            draft_changed = False

            if existing_draft:
                draft_id = existing_draft["invoice_id"]
                lines = conn.execute(
                    "SELECT * FROM invoice_line_items WHERE invoice_id = ? ORDER BY sort_order",
                    (draft_id,),
                ).fetchall()

                for line in lines:
                    session = conn.execute(
                        "SELECT * FROM sessions WHERE id = ?", (line["source_session_id"],)
                    ).fetchone()
                    if not session:
                        if _invoice_line_has_payment_history(conn, line):
                            result["sessions_skipped"].append({
                                "session_id": line["source_session_id"],
                                "reasons": [PAYMENT_LINKED_DRAFT_SKIP_REASON],
                            })
                            continue
                        conn.execute(
                            "DELETE FROM invoice_line_items WHERE invoice_line_item_id = ?",
                            (line["invoice_line_item_id"],),
                        )
                        result["sessions_removed_ineligible"] += 1
                        draft_changed = True
                        continue

                    session_month = _session_month(session["session_date"])
                    session_party = session["billing_party_id"]
                    is_wrong_party = session_party != party_id
                    is_wrong_month = session_month != billing_month

                    if is_wrong_party or is_wrong_month:
                        if _invoice_line_has_payment_history(conn, line):
                            result["sessions_skipped"].append({
                                "session_id": session["id"],
                                "reasons": [PAYMENT_LINKED_DRAFT_SKIP_REASON],
                            })
                            continue
                        conn.execute(
                            "DELETE FROM invoice_line_items WHERE invoice_line_item_id = ?",
                            (line["invoice_line_item_id"],),
                        )
                        draft_changed = True

                        reasons = invoice_ineligibility_reasons(conn, session)
                        if reasons:
                            result["sessions_removed_ineligible"] += 1
                            result["sessions_skipped"].append({
                                "session_id": session["id"], "reasons": reasons,
                            })
                        else:
                            target_party = session_party or party_id
                            target_month = session_month or billing_month
                            target_draft, target_created = _find_or_create_monthly_draft(
                                conn, target_party, target_month,
                            )
                            if target_created:
                                result["drafts_created"] += 1

                            already = conn.execute(
                                "SELECT 1 FROM invoice_line_items WHERE invoice_id = ? AND source_session_id = ?",
                                (target_draft["invoice_id"], session["id"]),
                            ).fetchone()
                            if not already and equivalent_session_in_invoice(conn, target_draft["invoice_id"], session):
                                _warn_duplicate_calendar_identity(
                                    conn,
                                    invoice_id=target_draft["invoice_id"],
                                    session=session,
                                )
                                result["sessions_skipped"].append({
                                    "session_id": session["id"],
                                    "reasons": ["Same confirmed calendar event is already staged in the target draft."],
                                })
                            elif not already:
                                order = conn.execute(
                                    "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM invoice_line_items WHERE invoice_id = ?",
                                    (target_draft["invoice_id"],),
                                ).fetchone()[0]
                                _insert_line_item(conn, target_draft["invoice_id"], session, order)
                                _recalculate(conn, target_draft["invoice_id"])
                                conn.execute(
                                    "UPDATE invoices SET revision = revision + 1, updated_at = ? WHERE invoice_id = ?",
                                    (now_iso(), target_draft["invoice_id"]),
                                )
                                result["sessions_moved"] += 1
                    else:
                        reasons = invoice_ineligibility_reasons(conn, session, excluding_invoice_id=draft_id)
                        if reasons:
                            if "Bill-to party is inactive or missing; confirm an active payer" in reasons:
                                # A retired payer needs an explicit billing correction;
                                # preserve an existing draft line while reporting it.
                                result["sessions_skipped"].append({"session_id": session["id"], "reasons": reasons})
                                continue
                            if _invoice_line_has_payment_history(conn, line):
                                result["sessions_skipped"].append({
                                    "session_id": session["id"],
                                    "reasons": [PAYMENT_LINKED_DRAFT_SKIP_REASON],
                                })
                                continue
                            conn.execute(
                                "DELETE FROM invoice_line_items WHERE invoice_line_item_id = ?",
                                (line["invoice_line_item_id"],),
                            )
                            result["sessions_removed_ineligible"] += 1
                            result["sessions_skipped"].append({
                                "session_id": session["id"], "reasons": reasons,
                            })
                            draft_changed = True
                        elif _refresh_draft_line_from_session(conn, line, session):
                            result["sessions_refreshed"] += 1
                            draft_changed = True

            # --- Find eligible sessions for this (party, month) ---
            add_filter = "billing_party_id = ? AND session_date IS NOT NULL"
            add_params: list[Any] = [party_id]
            if session_ids is not None:
                placeholders = ", ".join("?" for _ in session_ids)
                add_filter += f" AND id IN ({placeholders})"
                add_params.extend(session_ids)

            month_sessions = conn.execute(
                f"""SELECT * FROM sessions WHERE {add_filter}
                ORDER BY session_date, start_at""",
                add_params,
            ).fetchall()

            # Filter to this month and check eligibility
            eligible_new: list[sqlite3.Row] = []
            for session in month_sessions:
                sm = _session_month(session["session_date"])
                if sm != billing_month:
                    continue
                if draft_id:
                    already_in = conn.execute(
                        "SELECT 1 FROM invoice_line_items WHERE invoice_id = ? AND source_session_id = ?",
                        (draft_id, session["id"]),
                    ).fetchone()
                    if already_in:
                        reasons = invoice_ineligibility_reasons(conn, session, excluding_invoice_id=draft_id)
                        if not reasons:
                            result["sessions_already_staged"] += 1
                        continue
                reasons = invoice_ineligibility_reasons(conn, session)
                if reasons:
                    result["sessions_skipped"].append({
                        "session_id": session["id"], "reasons": reasons,
                    })
                    continue
                eligible_new.append(session)

            # Only create a draft if there are eligible sessions to add
            if not existing_draft and eligible_new:
                party_row = conn.execute(
                    "SELECT * FROM billing_parties WHERE billing_party_id = ? AND active = 1",
                    (party_id,),
                ).fetchone()
                draft_row, _ = _find_or_create_monthly_draft(
                    conn, party_id, billing_month, party_row=party_row,
                )
                draft_id = draft_row["invoice_id"]
                draft_created = True
                result["drafts_created"] += 1
            elif existing_draft:
                result["drafts_reused"] += 1

            # --- Add eligible sessions to the draft ---
            if draft_id and eligible_new:
                for session in eligible_new:
                    order = conn.execute(
                        "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM invoice_line_items WHERE invoice_id = ?",
                        (draft_id,),
                    ).fetchone()[0]
                    if equivalent_session_in_invoice(conn, draft_id, session):
                        _warn_duplicate_calendar_identity(conn, invoice_id=draft_id, session=session)
                        result["sessions_skipped"].append({
                            "session_id": session["id"],
                            "reasons": ["Same confirmed calendar event is already staged in this draft."],
                        })
                        continue
                    _insert_line_item(conn, draft_id, session, order)
                    result["sessions_staged"] += 1
                    draft_changed = True

            if draft_id and draft_changed:
                remaining_lines = conn.execute(
                    "SELECT COUNT(*) FROM invoice_line_items WHERE invoice_id = ?",
                    (draft_id,),
                ).fetchone()[0]
                if remaining_lines == 0:
                    # A paid-at-session or otherwise ineligible session can
                    # remove the final draft line.  Keep its payment/receipt
                    # history, but do not leave a misleading $0 invoice.
                    conn.execute("DELETE FROM invoices WHERE invoice_id = ? AND status = 'draft'", (draft_id,))
                    _audit(conn, "invoice", draft_id, "empty_draft_removed_by_staging",
                           {"billing_month": billing_month})
                else:
                    _recalculate(conn, draft_id)
                    conn.execute(
                        "UPDATE invoices SET revision = revision + 1, updated_at = ? WHERE invoice_id = ?",
                        (now_iso(), draft_id),
                    )
                    _audit(conn, "invoice", draft_id, "staging_reconciled",
                           {"billing_month": billing_month})

            conn.commit()
        except Exception as error:
            conn.rollback()
            result["errors"].append({
                "billing_party_id": party_id,
                "billing_month": billing_month,
                "error": str(error),
            })
            continue

    warning = refresh_reports_after_commit(conn)
    if warning:
        result["report_warning"] = warning
    return result


def validate_invoice_readiness(
    conn: sqlite3.Connection,
    invoice_id: str,
    *,
    expected_revision: int | None = None,
    insurance_coding_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """One authoritative readiness check for invoice finalization.

    Returns {"ready": bool, "errors": list[dict], "preview_revision": int}.
    Each error dict has "field" and "message" keys suitable for UI display.
    Does not raise on validation failures; callers decide how to handle.
    """
    _draft(conn, invoice_id)
    result = get_invoice(conn, invoice_id)
    invoice = result["invoice"]
    lines = result["lines"]
    errors: list[dict[str, str]] = []

    # 1. Bill-to party
    party = conn.execute(
        "SELECT * FROM billing_parties WHERE billing_party_id = ?", (invoice["bill_to_party_id"],)
    ).fetchone()
    if not party:
        errors.append({"field": "bill_to", "message": "Bill-to party is missing or not found."})
    elif not party["active"]:
        errors.append({"field": "bill_to", "message": "Bill-to party is no longer active."})

    # 2. At least one eligible invoice line
    if not lines:
        errors.append({"field": "lines", "message": "Add at least one eligible session before finalizing."})

    # 3. Valid positive line amounts (a waived cancellation is valid at $0.00)
    for line in lines:
        amount = line.get("line_amount_cents")
        is_waived_cancellation = (
            line.get("appointment_status_snapshot")
            in {"late_cancellation", "cancelled", "no_show", "timely_cancellation"}
            and line.get("billing_treatment_snapshot") == "waived"
        )
        if amount is None or int(amount) < 0 or (int(amount) == 0 and not is_waived_cancellation):
            errors.append({
                "field": "line_amount",
                "message": f"Line for {line['service_date']} has an invalid or non-positive amount.",
            })

    # 4. Active business profile
    profile = conn.execute("SELECT * FROM business_profile WHERE active = 1 LIMIT 1").fetchone()
    if not profile:
        errors.append({"field": "business_profile", "message": "Configure an active business profile before finalizing."})

    # 6. Required bill-to contact details for the selected delivery method
    delivery = invoice.get("delivery_method") or "unresolved"
    if party:
        if delivery == "unresolved":
            errors.append({
                "field": "delivery_method",
                "message": "Choose whether this invoice should be delivered by email, mail, or both before finalizing.",
            })
        if delivery in ("email", "both"):
            if not _present_text(party["billing_email"]):
                errors.append({
                    "field": "delivery_email",
                    "message": f"Add a billing email to the active billing setup for this payer. Email is required for {delivery} delivery.",
                })
        if delivery in ("mail", "both"):
            if not _billing_address_complete(party):
                errors.append({
                    "field": "delivery_address",
                    "message": f"Add a mailing address to the active billing setup for this payer. Street, city, state, and ZIP are required for {delivery} delivery.",
                })

    # 7. Required business / payee / payment-address details used on the invoice
    if profile:
        if not _present_text(profile["business_name"]):
            errors.append({"field": "business_name", "message": "Business name is required on the invoice."})
        if not _present_text(profile["payee_name"]):
            errors.append({"field": "payee_name", "message": "Payee name is required on the invoice."})
        if not _present_text(profile["payment_address_line_1"]):
            errors.append({"field": "payment_address", "message": "Payment address is required on the invoice."})
        if not _present_text(profile["zelle_recipient"]):
            errors.append({"field": "zelle_recipient", "message": "Invoice Settings must include a Zelle email or mobile number before finalizing."})

    # 8. Valid invoice number format. The finalization transaction derives the
    # year from its generated invoice date and allocates the next sequence.
    if profile:
        pattern = profile["invoice_number_format"] or "YYYY-NNNN"
        if "YYYY" not in pattern or "NNNN" not in pattern:
            errors.append({"field": "invoice_number", "message": "Invoice number format is invalid."})

    # 9. Any included session is no longer invoice-eligible
    for line in lines:
        session = conn.execute("SELECT * FROM sessions WHERE id = ?", (line["source_session_id"],)).fetchone()
        if not session:
            errors.append({"field": "session", "message": f"Source session for {line['service_date']} is missing."})
        else:
            reasons = invoice_ineligibility_reasons(
                conn,
                session,
                excluding_invoice_ids=_invoice_excluded_session_invoice_ids(conn, invoice_id),
            )
            if reasons:
                errors.append({
                    "field": "session",
                    "message": f"Session on {session['session_date']} is no longer eligible: {'; '.join(reasons)}",
                })
            elif session["session_date"] < invoice["billing_period_start"] or session["session_date"] > invoice["billing_period_end"]:
                errors.append({
                    "field": "session",
                    "message": f"Session on {session['session_date']} is outside the billing period.",
                })

    # 10. Preview revision is stale
    filing = resolve_invoice_filing_owner(conn, invoice_id)
    if not filing.get("selected"):
        errors.append({
            "field": "filing_owner",
            "message": filing.get("message") or "Choose which client this invoice should be filed under.",
        })

    # 11. Preview revision is stale
    if expected_revision is not None and invoice["revision"] != expected_revision:
        errors.append({"field": "revision", "message": "Invoice has changed since preview. Please review and try again."})

    # 12. Insurance coding validation
    if insurance_coding_payload and insurance_coding_payload.get("insurance_coding_included"):
        diagnosis = str(insurance_coding_payload.get("insurance_diagnosis_code") or "").strip()
        if not diagnosis:
            errors.append({"field": "insurance_diagnosis_code", "message": "Diagnosis Code is required when insurance coding is enabled."})
        if profile:
            if not _present_text(profile["insurance_ein"]):
                errors.append({"field": "insurance_ein", "message": "EIN is required in Invoice Settings when insurance coding is enabled."})
            if not _present_text(profile["insurance_npi"]):
                errors.append({"field": "insurance_npi", "message": "NPI is required in Invoice Settings when insurance coding is enabled."})
            if not _present_text(profile["insurance_sw"]):
                errors.append({"field": "insurance_sw", "message": "SW is required in Invoice Settings when insurance coding is enabled."})

    return {
        "ready": not errors,
        "errors": errors,
        "preview_revision": invoice["revision"],
    }


def synchronize_draft_delivery_method(conn: sqlite3.Connection, invoice_id: str, *, commit: bool = True) -> bool:
    """Resolve a stale unresolved/blank delivery_method on a draft invoice from the active billing setup.

    Only operates on draft invoices. Only fills in blank or 'unresolved' values —
    never overwrites a deliberate email/mail/both choice. Only uses the active billing party.
    Increments revision and writes audit exactly once when a real change occurs.
    Idempotent: repeated calls with no change produce no writes.

    When *commit* is False the caller manages the transaction (e.g. finalize_invoice).
    Returns True if a change was made.
    """
    invoice = conn.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
    if not invoice or invoice["status"] != "draft":
        return False
    current = str(invoice["delivery_method"] or "unresolved").strip()
    if current in ("email", "mail", "both"):
        return False
    party = conn.execute(
        "SELECT * FROM billing_parties WHERE billing_party_id = ? AND active = 1",
        (invoice["bill_to_party_id"],),
    ).fetchone()
    if not party:
        return False
    resolved = str(party["preferred_delivery_method"] or "unresolved").strip()
    if resolved not in ("email", "mail", "both"):
        return False
    conn.execute(
        "UPDATE invoices SET delivery_method = ?, revision = revision + 1, updated_at = ? WHERE invoice_id = ?",
        (resolved, now_iso(), invoice_id),
    )
    _audit(conn, "invoice", invoice_id, "delivery_method_synced", {
        "from": current,
        "to": resolved,
        "source": "active_billing_setup",
    })
    if commit:
        conn.commit()
    return True


def preview_finalization(conn: sqlite3.Connection, invoice_id: str, *, data: dict[str, Any] | None = None) -> dict[str, Any]:
    _draft(conn, invoice_id)
    result = get_invoice(conn, invoice_id, apply_credit=(data or {}).get("apply_credit", True))
    invoice = result["invoice"]
    lines = result["lines"]
    readiness = validate_invoice_readiness(
        conn, invoice_id,
        insurance_coding_payload=data,
    )
    profile = conn.execute("SELECT * FROM business_profile WHERE active = 1 LIMIT 1").fetchone()
    party = conn.execute("SELECT * FROM billing_parties WHERE billing_party_id = ?", (invoice["bill_to_party_id"],)).fetchone()
    render_party = _invoice_render_party(conn, party)
    finalization_payload = dict(data or {})
    return {
        "invoice": dict(invoice),
        "lines": [dict(line) for line in lines],
        "business_profile": dict(profile) if profile else None,
        "billing_party": render_party,
        "filing_owner": resolve_invoice_filing_owner(conn, invoice_id),
        "render_model": build_invoice_render_model(
            dict(invoice),
            [dict(line) for line in lines],
            business_profile=dict(profile) if profile else None,
            billing_party=render_party,
            account_summary=(result.get("render_model") or {}).get("account_summary"),
            insurance_coding_payload=finalization_payload,
        ),
        "preview_revision": invoice["revision"],
        "readiness": readiness,
        "duplicate_warnings": duplicate_billing_warnings(conn, invoice_id),
    }


def duplicate_billing_warnings(conn: sqlite3.Connection, invoice_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        f"""
        SELECT li.invoice_line_item_id, li.service_date, li.participants_snapshot,
               li.duration_minutes, li.line_amount_cents, li.source_session_id,
               s.start_at, s.end_at, s.candidate_id, s.raw_calendar_title,
               s.calendar_name
        FROM invoice_line_items li
        LEFT JOIN sessions s ON s.id = li.source_session_id
        WHERE li.invoice_id = ?
        {_invoice_line_order_sql()}
        """,
        (invoice_id,),
    ).fetchall()
    warnings: list[dict[str, Any]] = []
    for left, right in combinations([dict(row) for row in rows], 2):
        if left.get("service_date") != right.get("service_date"):
            continue
        left_session = next((row for row in rows if row["source_session_id"] == left.get("source_session_id")), None)
        right_session = next((row for row in rows if row["source_session_id"] == right.get("source_session_id")), None)
        same_source_event = bool(
            left_session
            and right_session
            and calendar_source_identity_for_session(conn, left_session)
            and calendar_source_identity_for_session(conn, left_session)
            == calendar_source_identity_for_session(conn, right_session)
        )
        same_start = bool(
            left.get("start_at")
            and right.get("start_at")
            and canonical_datetime(left["start_at"]) == canonical_datetime(right["start_at"])
        )
        overlapping = _line_times_overlap(left, right)
        matching = _substantially_matching_lines(left, right)
        if not (same_source_event or same_start or overlapping or matching):
            continue
        reason_parts = []
        if same_source_event:
            reason_parts.append("same confirmed calendar event")
        if same_start:
            reason_parts.append("same start time")
        elif overlapping:
            reason_parts.append("overlapping time")
        if matching:
            reason_parts.append("matching participants, duration, and amount")
        warnings.append({
            "date": left.get("service_date") or "",
            "reason": ", ".join(reason_parts) or "possible duplicate billing",
            "sessions": [_duplicate_warning_line(left), _duplicate_warning_line(right)],
        })
    return warnings


def _duplicate_warning_line(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "invoice_line_item_id": row.get("invoice_line_item_id"),
        "source_session_id": row.get("source_session_id"),
        "candidate_id": row.get("candidate_id"),
        "date": row.get("service_date") or "",
        "time": _time_label(row.get("start_at"), row.get("end_at")),
        "participants": row.get("participants_snapshot") or "",
        "duration_minutes": row.get("duration_minutes"),
        "amount_cents": row.get("line_amount_cents") or 0,
    }


def _substantially_matching_lines(left: dict[str, Any], right: dict[str, Any]) -> bool:
    return (
        _normalized_participants(left.get("participants_snapshot")) == _normalized_participants(right.get("participants_snapshot"))
        and int(left.get("duration_minutes") or 0) == int(right.get("duration_minutes") or 0)
        and int(left.get("line_amount_cents") or 0) == int(right.get("line_amount_cents") or 0)
    )


def _normalized_participants(value: Any) -> str:
    return " ".join(str(value or "").lower().replace("&", ",").replace(";", ",").split())


def _line_times_overlap(left: dict[str, Any], right: dict[str, Any]) -> bool:
    left_start = _parse_line_datetime(left.get("start_at"))
    right_start = _parse_line_datetime(right.get("start_at"))
    if not left_start or not right_start:
        return False
    left_end = _parse_line_datetime(left.get("end_at")) or (left_start + timedelta(minutes=int(left.get("duration_minutes") or 0)))
    right_end = _parse_line_datetime(right.get("end_at")) or (right_start + timedelta(minutes=int(right.get("duration_minutes") or 0)))
    return left_start < right_end and right_start < left_end


def _parse_line_datetime(value: Any) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def _time_label(start_at: Any, end_at: Any) -> str:
    start = str(start_at or "")
    end = str(end_at or "")
    start_label = start.split("T", 1)[1][:5] if "T" in start else ""
    end_label = end.split("T", 1)[1][:5] if "T" in end else ""
    if start_label and end_label:
        return f"{start_label}-{end_label}"
    return start_label or end_label


def _paid_visit_locked(conn: sqlite3.Connection, payment_id: str) -> str:
    """Find or isolate one fully paid visit inside the finalization transaction."""
    rows = conn.execute("""
        SELECT i.*, l.invoice_line_item_id, l.service_date, l.line_amount_cents,
               a.amount_cents AS allocated, p.amount_cents-p.credit_cents AS received
          FROM payments p JOIN payment_allocations a ON p.payment_id=a.payment_id
          JOIN invoice_line_items l ON l.invoice_line_item_id=a.invoice_line_item_id
          JOIN invoices i ON i.invoice_id=l.invoice_id
          JOIN sessions s ON s.id=l.source_session_id
         WHERE p.payment_id=? AND p.status='posted' AND p.source_type='paid_at_session_backfill'
           AND p.source_session_id=a.session_id AND a.session_id=l.source_session_id
           AND a.credit_cents=0 AND a.status='active' AND i.status IN ('draft','finalized')
           AND p.billing_party_id=i.bill_to_party_id AND p.billing_party_id=s.billing_party_id
           AND s.payment_status='paid_at_session' AND s.review_status='approved'
    """, (payment_id,)).fetchall()
    if not rows:
        # Approval may have succeeded while ordinary staging was unavailable.
        # Recover only a verified posted payment for this exact approved visit.
        session = conn.execute("""SELECT s.* FROM sessions s JOIN payments p ON p.source_session_id=s.id
            JOIN payment_allocations a ON a.payment_id=p.payment_id AND a.session_id=s.id
            WHERE p.payment_id=? AND p.status='posted' AND p.source_type='paid_at_session_backfill'
              AND a.status='active' AND a.invoice_line_item_id IS NULL AND a.credit_cents=0
              AND p.billing_party_id=s.billing_party_id AND s.payment_status='paid_at_session'""",
            (payment_id,)).fetchone()
        if session and not invoice_ineligibility_reasons(conn, session):
            target, now = new_id(), now_iso()
            conn.execute("""INSERT INTO invoices(invoice_id,bill_to_party_id,billing_period_start,
                billing_period_end,invoice_date,created_at,updated_at) VALUES (?,?,?,?,?,?,?)""",
                (target, session["billing_party_id"], session["session_date"], session["session_date"],
                 date.today().isoformat(), now, now))
            _insert_line_item(conn, target, session, 1)
            _recalculate(conn, target)
            _audit(conn, "invoice", target, "paid_visit_staged", {"session_id": session["id"]})
            return target
    if len(rows) != 1:
        raise ValueError("Open Month End to review the paid session and its invoice.")
    row = rows[0]
    original = row["invoice_id"]
    if row["status"] == "finalized":
        return original
    if (row["line_amount_cents"] != row["allocated"] or row["allocated"] != row["received"]
            or row["adjustment_cents"] or row["correction_of_invoice_id"]):
        raise ValueError("Review this draft in Invoices before printing.")
    if len(invoice_line_rows(conn, original)) == 1:
        return original
    # Preserve the line UUID and allocation. Roll back both drafts on failure.
    target, now = new_id(), now_iso()
    conn.execute("""INSERT INTO invoices
        (invoice_id,bill_to_party_id,billing_period_start,billing_period_end,invoice_date,
         delivery_method,filing_owner_kind,filing_owner_record_id,filing_owner_person_id,created_at,updated_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (target, row["bill_to_party_id"], row["service_date"], row["service_date"], row["invoice_date"],
         row["delivery_method"], row["filing_owner_kind"], row["filing_owner_record_id"],
         row["filing_owner_person_id"], now, now))
    conn.execute("UPDATE invoice_line_items SET invoice_id=?, sort_order=1, updated_at=? WHERE invoice_line_item_id=?",
                 (target, now, row["invoice_line_item_id"]))
    conn.execute("UPDATE invoices SET revision=revision+1 WHERE invoice_id=?", (original,))
    for key in (original, target):
        _recalculate(conn, key)
        _audit(conn, "invoice", key, "paid_visit_separated", {"original": original, "target": target,
               "line_id": row["invoice_line_item_id"]})
    return target


def finalize_invoice(
    conn: sqlite3.Connection,
    invoice_id: str,
    *,
    expected_revision: int | None = None,
    pdf_root: str | Path | None = None,
    insurance_coding_included: bool = False,
    insurance_diagnosis_code: str = "",
    cancellation_policy_included: bool = False,
    apply_credit: bool = True,
    expected_credit_cents: int | None = None,
    paid_visit_payment_id: str | None = None,
) -> dict[str, Any]:
    if not paid_visit_payment_id:
        existing = conn.execute("SELECT status, pdf_path FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
        if not existing:
            raise ValueError("Invoice was not found.")
        if existing["status"] == "finalized":
            if not existing["pdf_path"]:
                raise ValueError("No PDF file is stored for this invoice.")
            return get_invoice(conn, invoice_id)
        if existing["status"] != "draft":
            raise ValueError("Only a draft invoice can be finalized.")
    _backup_operational_database_before(conn, "invoice_finalization")
    try:
        conn.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError as error:
        if "locked" in str(error).lower():
            raise DatabaseBusyError(
                "Cannot finalize invoice: database is locked by another operation. "
                "Please retry in a moment."
            ) from error
        raise
    pdf_path: Path | None = None
    pdf_existed_before = False
    try:
        if paid_visit_payment_id:
            invoice_id = _paid_visit_locked(conn, paid_visit_payment_id)
            if conn.execute("SELECT status FROM invoices WHERE invoice_id=?", (invoice_id,)).fetchone()[0] == "finalized":
                conn.rollback()
                return get_invoice(conn, invoice_id)
        synchronize_draft_delivery_method(conn, invoice_id, commit=False)
        insurance_payload = {
            "insurance_coding_included": insurance_coding_included,
            "insurance_diagnosis_code": insurance_diagnosis_code,
            "cancellation_policy_included": cancellation_policy_included,
        }
        readiness = validate_invoice_readiness(conn, invoice_id, expected_revision=expected_revision, insurance_coding_payload=insurance_payload)
        if not readiness["ready"]:
            raise ValueError("; ".join(e["message"] for e in readiness["errors"]))
        invoice = conn.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
        correction_parent = None
        if invoice["correction_of_invoice_id"]:
            correction_parent = conn.execute(
                "SELECT * FROM invoices WHERE invoice_id = ?",
                (invoice["correction_of_invoice_id"],),
            ).fetchone()
            if not correction_parent or correction_parent["status"] != "finalized":
                raise ValueError("The original invoice is no longer available for correction.")
            if _invoice_has_payment_history(conn, correction_parent["invoice_id"]):
                raise ValueError(
                    "This invoice cannot be corrected because payment history is attached to it."
                )
        lines = invoice_line_rows(conn, invoice_id)
        profile = conn.execute("SELECT * FROM business_profile WHERE active = 1 LIMIT 1").fetchone()
        party = conn.execute("SELECT * FROM billing_parties WHERE billing_party_id = ?", (invoice["bill_to_party_id"],)).fetchone()
        filing = resolve_invoice_filing_owner(conn, invoice_id)
        filing_owner = filing.get("selected")
        if not filing_owner:
            raise ValueError(filing.get("message") or "Choose which client this invoice should be filed under.")
        now = now_iso()
        invoice_date = _invoice_date_from_finalized_at(now)
        number = _next_invoice_number(conn, int(invoice_date[:4]), profile["invoice_number_format"])
        snapshots = {
            "invoice_number": number,
            "invoice_date": invoice_date,
            "bill_to_name_snapshot": _billing_party_invoice_name(conn, party),
            "bill_to_email_snapshot": party["billing_email"],
            "bill_to_phone_snapshot": party["billing_phone"],
            "bill_to_address_snapshot": _address(party, "billing_"),
            "business_name_snapshot": profile["business_name"],
            "provider_name_snapshot": profile["provider_display_name"],
            "credentials_snapshot": profile["credentials_display"],
            "business_address_snapshot": _address(profile),
            "business_phone_snapshot": profile["phone"],
            "business_email_snapshot": profile["email"],
            "payee_name_snapshot": profile["payee_name"],
            "payment_address_snapshot": _address(profile, "payment_", include_name=profile["payee_name"]),
            "zelle_recipient_snapshot": _present_text(profile["zelle_recipient"]),
            "filing_owner_kind": filing_owner.get("owner_kind") or "person",
            "filing_owner_record_id": filing_owner.get("owner_id") or filing_owner.get("person_id"),
            "filing_owner_person_id": filing_owner.get("person_id"),
            "filing_owner_person_code_snapshot": filing_owner.get("person_code"),
            "filing_owner_display_name_snapshot": filing_owner.get("display_name"),
            "logo_reference_snapshot": resolve_logo_path(profile["logo_path"]),
            "logo_contains_business_details_snapshot": profile["logo_contains_business_details"],
            "show_email_below_logo_snapshot": profile["show_email_below_logo"],
            "total_label_snapshot": profile["invoice_total_label"],
            "number_format_snapshot": profile["invoice_number_format"],
            "insurance_coding_included": 1 if insurance_coding_included else 0,
            "insurance_diagnosis_code_snapshot": insurance_diagnosis_code.strip() if insurance_coding_included else None,
            "insurance_ein_snapshot": _present_text(profile["insurance_ein"]) if insurance_coding_included else None,
            "insurance_npi_snapshot": _present_text(profile["insurance_npi"]) if insurance_coding_included else None,
            "insurance_sw_snapshot": _present_text(profile["insurance_sw"]) if insurance_coding_included else None,
            "cancellation_policy_included": 1 if cancellation_policy_included else 0,
            "cancellation_policy_text_snapshot": (
                CANCELLATION_POLICY_TEXT if cancellation_policy_included else None
            ),
            "status": "finalized", "finalized_at": now, "updated_at": now,
        }
        conn.execute(f"UPDATE invoices SET {', '.join(f'{k} = ?' for k in snapshots)} WHERE invoice_id = ?", (*snapshots.values(), invoice_id))
        _recalculate(conn, invoice_id)

        if correction_parent:
            correction_reason = str(invoice["correction_reason"] or "Invoice correction").strip()
            replacement_reason = f"Corrected by replacement invoice {number}: {correction_reason}"
            cursor = conn.execute(
                """
                UPDATE invoices
                SET status = 'void', void_reason = ?, voided_at = ?, updated_at = ?
                WHERE invoice_id = ? AND status = 'finalized'
                """,
                (replacement_reason, now, now, correction_parent["invoice_id"]),
            )
            if cursor.rowcount != 1:
                raise ValueError("The original invoice changed before correction could be completed.")
            _audit(conn, "invoice", correction_parent["invoice_id"], "replaced_by_invoice", {
                "replacement_invoice_id": invoice_id,
                "replacement_invoice_number": number,
                "reason": correction_reason,
            })

        # Only exact Bill To IDs can share money. Oldest credit is used first.
        credits = available_credits(conn, invoice["bill_to_party_id"])
        balance = max(0, invoice["total_cents"] - _invoice_paid_cents(conn, invoice_id))
        if paid_visit_payment_id and balance:
            raise ValueError("Review this draft in Invoices before printing.")
        amount = min(balance, sum(c["available_cents"] for c in credits)) if apply_credit else 0
        if expected_credit_cents is not None and expected_credit_cents != amount:
            raise ValueError("Available credit changed. Update the preview before finalizing.")
        for credit in credits:
            if not amount:
                break
            use = min(amount, credit["available_cents"])
            allocate_invoice_funds_locked(conn, credit["payment_id"], invoice_id, use)
            amount -= use

        # Compute the frozen account summary and store it
        account_summary = calculate_invoice_account_summary(conn, invoice_id)
        if paid_visit_payment_id:
            # A single visit document must not request payment for earlier bills.
            account_summary.update(prior_invoices=[], prior_unpaid_balance_cents=0, total_amount_due_cents=0)
        import json
        summary_json = json.dumps(account_summary)
        conn.execute("UPDATE invoices SET account_summary_snapshot = ? WHERE invoice_id = ?", (summary_json, invoice_id))

        frozen = get_invoice(conn, invoice_id)
        root = Path(pdf_root or os.getenv("JORDANA_INVOICES_DIR", "Invoices"))
        client_folder = _filing_owner_folder(conn, root, filing_owner)
        month_folder = _sanitize_path_part(_month_folder_label(invoice), "Unknown Month")
        pdf_path = client_folder / month_folder / f"Invoice_{number}.pdf"
        pdf_existed_before = pdf_path.exists()
        if pdf_existed_before:
            raise ValueError("A finalized invoice PDF already exists at the target invoice location.")
        checksum = generate_invoice_pdf(frozen["invoice"], frozen["lines"], pdf_path, render_model=frozen["render_model"])
        conn.execute("UPDATE invoices SET pdf_path = ?, pdf_sha256 = ?, updated_at = ? WHERE invoice_id = ?", (str(pdf_path), checksum, now_iso(), invoice_id))
        _audit(conn, "invoice", invoice_id, "finalized", {"invoice_number": number, "pdf_sha256": checksum})
        if correction_parent:
            _audit(conn, "invoice", invoice_id, "correction_finalized", {
                "correction_of_invoice_id": correction_parent["invoice_id"],
                "original_invoice_number": correction_parent["invoice_number"],
                "reason": str(invoice["correction_reason"] or "Invoice correction").strip(),
            })
        conn.commit()
    except Exception:
        conn.rollback()
        if pdf_path and not pdf_existed_before and pdf_path.exists():
            pdf_path.unlink()
        raise
    result = get_invoice(conn, invoice_id)
    warning = refresh_reports_after_commit(conn)
    if warning:
        result["report_warning"] = warning
    return result


def void_invoice(conn: sqlite3.Connection, invoice_id: str, reason: str) -> dict[str, Any]:
    if not reason.strip(): raise ValueError("A void reason is required.")
    _backup_operational_database_before(conn, "invoice_void")
    try:
        conn.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError as error:
        if "locked" in str(error).lower():
            raise DatabaseBusyError(
                "Cannot void invoice: database is locked by another operation. "
                "Please retry in a moment."
            ) from error
        raise
    try:
        row = conn.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
        if not row or row["status"] != "finalized": raise ValueError("Only a finalized invoice can be voided.")
        open_correction = conn.execute(
            """
            SELECT invoice_id FROM invoices
            WHERE correction_of_invoice_id = ? AND status = 'draft'
            LIMIT 1
            """,
            (invoice_id,),
        ).fetchone()
        if open_correction:
            raise ValueError("Delete the open correction draft before voiding this invoice.")
        for a in conn.execute("""SELECT a.* FROM payment_allocations a
                JOIN invoice_line_items l ON a.invoice_line_item_id=l.invoice_line_item_id
                WHERE l.invoice_id=? AND a.status='active' AND a.credit_cents>0""", (invoice_id,)).fetchall():
            if a["credit_cents"] != a["amount_cents"]:
                raise ValueError("Reverse the mixed payment allocation before voiding this invoice.")
            conn.execute("""UPDATE payment_allocations SET status='reversed', reversed_at=?, reversal_reason=?,
                            updated_at=? WHERE allocation_id=?""", (now_iso(), reason, now_iso(), a["allocation_id"]))
            _audit(conn, "payment_allocation", a["allocation_id"], "credit_returned_on_void",
                   {"payment_id": a["payment_id"], "amount_cents": a["credit_cents"]})
        now = now_iso()
        conn.execute("UPDATE invoices SET status = 'void', void_reason = ?, voided_at = ?, updated_at = ? WHERE invoice_id = ?", (reason.strip(), now, now, invoice_id))
        _audit(conn, "invoice", invoice_id, "voided", {"reason": reason.strip(), "invoice_number": row["invoice_number"]})
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    result = get_invoice(conn, invoice_id)
    warning = refresh_reports_after_commit(conn)
    if warning:
        result["report_warning"] = warning
    return result


def _draft(conn: sqlite3.Connection, invoice_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
    if not row or row["status"] != "draft": raise ValueError("Only a draft invoice can be changed.")
    return row


def _recalculate(conn: sqlite3.Connection, invoice_id: str) -> None:
    subtotal = conn.execute("SELECT COALESCE(SUM(line_amount_cents), 0) FROM invoice_line_items WHERE invoice_id = ?", (invoice_id,)).fetchone()[0]
    adjustment = conn.execute("SELECT adjustment_cents FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()[0]
    conn.execute("UPDATE invoices SET subtotal_cents = ?, total_cents = ?, updated_at = ? WHERE invoice_id = ?", (subtotal, subtotal + adjustment, now_iso(), invoice_id))


def _next_invoice_number(conn: sqlite3.Connection, year: int, pattern: str) -> str:
    now = now_iso()
    conn.execute("INSERT INTO invoice_sequences (sequence_year, last_value, updated_at) VALUES (?, 0, ?) ON CONFLICT(sequence_year) DO NOTHING", (year, now))
    conn.execute("UPDATE invoice_sequences SET last_value = last_value + 1, updated_at = ? WHERE sequence_year = ?", (now, year))
    value = conn.execute("SELECT last_value FROM invoice_sequences WHERE sequence_year = ?", (year,)).fetchone()[0]
    return pattern.replace("YYYY", str(year)).replace("NNNN", f"{value:04d}")


def _participant_names(conn: sqlite3.Connection, session_id: str) -> str:
    rows = conn.execute(
        """SELECT sp.person_id, sp.session_participant_id,
                  COALESCE(p.display_name, sp.participant_name) AS name,
                  COALESCE(p.use_dr_on_invoices, 0) AS use_dr_on_invoices
           FROM session_participants sp
           LEFT JOIN people p ON p.person_id = sp.person_id
           WHERE sp.session_id = ?
           ORDER BY sp.created_at""",
        (session_id,),
    ).fetchall()
    names, seen = [], set()
    for row in rows:
        identity = row["person_id"] or row["session_participant_id"]
        if row["name"] and identity not in seen:
            names.append(format_invoice_person_name(row["name"], row["use_dr_on_invoices"]))
            seen.add(identity)
    return " & ".join(names)


def _service_description(session: sqlite3.Row, service_name: str) -> str:
    billing_type = session["billing_session_type"] if "billing_session_type" in session.keys() else None
    custom_desc = session["custom_service_description"] if "custom_service_description" in session.keys() else None
    appointment_status = session["appointment_status"] if "appointment_status" in session.keys() else None
    billing_treatment = session["billing_treatment"] if "billing_treatment" in session.keys() else None

    if billing_treatment == "waived":
        waived_descriptions = {
            "late_cancellation": "Late Cancellation - Fee Waived",
            "cancelled": "Cancelled Session - Fee Waived",
            "no_show": "No-Show - Fee Waived",
            "timely_cancellation": "Timely Cancellation - Fee Waived",
        }
        if appointment_status in waived_descriptions:
            return waived_descriptions[appointment_status]

    if billing_type == "custom" and custom_desc:
        return get_user_facing_session_label(billing_type, appointment_status, custom_desc)
    if billing_type:
        return get_user_facing_session_label(billing_type, appointment_status, custom_desc)

    category = session["time_category"]
    suffix = {"evening": "Evening", "weekend": "Weekend", "weekend_evening": "Weekend Evening"}.get(category)
    return f"{service_name} - {suffix}" if suffix else service_name


def _address(row: sqlite3.Row, prefix: str = "", include_name: str | None = None) -> str:
    values = []
    if include_name: values.append(include_name)
    line1 = row[f"{prefix}address_line_1"]
    line2 = row[f"{prefix}address_line_2"]
    city = row[f"{prefix}city"]
    state = row[f"{prefix}state"]
    postal = row[f"{prefix}postal_code"]
    if line1: values.append(line1)
    if line2: values.append(line2)
    locality = ", ".join(filter(None, [city, state]))
    if postal: locality = f"{locality} {postal}".strip()
    if locality: values.append(locality)
    return "\n".join(values)


def _audit(conn: sqlite3.Connection, entity_type: str, entity_id: str, action: str, details: dict[str, Any]) -> None:
    conn.execute("INSERT INTO audit_log (id, entity_type, entity_id, action, details, created_at) VALUES (?, ?, ?, ?, ?, ?)", (new_id(), entity_type, entity_id, action, json_dumps(details), now_iso()))


def update_invoice_line_item(
    conn: sqlite3.Connection,
    invoice_id: str,
    *,
    line_id: str,
    description: str,
    amount_cents: int,
    amount_scope: str,
    reason: str,
    expected_revision: int,
) -> dict[str, Any]:
    _draft(conn, invoice_id)
    conn.execute("BEGIN IMMEDIATE")
    try:
        invoice = conn.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
        if not invoice:
            raise ValueError("Invoice was not found.")
        if invoice["status"] != "draft":
            raise ValueError("Only a draft invoice can be changed.")
        if invoice["revision"] != expected_revision:
            raise ValueError("Invoice has changed. Please reload and try again.")

        line = conn.execute("SELECT * FROM invoice_line_items WHERE invoice_line_item_id = ?", (line_id,)).fetchone()
        if not line:
            raise ValueError("Invoice line was not found.")
        if line["invoice_id"] != invoice_id:
            raise ValueError("Line item does not belong to this invoice.")

        description = (description or "").strip()
        if not description:
            raise ValueError("Description must be non-empty.")

        if not isinstance(amount_cents, int) or amount_cents < 0:
            raise ValueError("Amount must be non-negative.")

        old_description = line["description_snapshot"]
        old_amount_cents = line["line_amount_cents"]
        amount_changed = (amount_cents != old_amount_cents)
        description_changed = description != (old_description or "")

        if amount_changed or (description_changed and amount_scope == "invoice_line_and_session"):
            if not reason or not reason.strip():
                raise ValueError("A correction reason is required when the linked session is changed.")
            if amount_scope not in ("invoice_line_only", "invoice_line_and_session"):
                raise ValueError("Invalid amount scope.")

        session_id = line["source_session_id"]
        if (amount_changed or description_changed) and amount_scope == "invoice_line_and_session":
            if not session_id:
                raise ValueError("Session-update scope is only available for lines linked to a session.")

        now = now_iso()
        # Update the line item
        conn.execute(
            """UPDATE invoice_line_items
               SET description_snapshot = ?, unit_amount_cents = ?, line_amount_cents = ?, updated_at = ?
               WHERE invoice_line_item_id = ? AND invoice_id = ?""",
            (description, amount_cents, amount_cents, now, line_id, invoice_id)
        )

        # Update backing session if applicable
        if amount_scope == "invoice_line_and_session" and session_id and (amount_changed or description_changed):
            session_updates = {
                "updated_at": now,
            }
            if amount_changed:
                session_updates["approved_rate_cents"] = amount_cents
                session_updates["rate_cents_snapshot"] = amount_cents
            if description_changed:
                session_updates["billing_session_type"] = "custom"
                session_updates["custom_service_description"] = description
            conn.execute(
                f"UPDATE sessions SET {', '.join(f'{k} = ?' for k in session_updates)} WHERE id = ?",
                (*session_updates.values(), session_id),
            )
            _audit(conn, "session", session_id, "updated_from_draft_invoice_line", {
                "invoice_id": invoice_id,
                "invoice_line_item_id": line_id,
                "changed_fields": [
                    field for field, changed in (
                        ("approved_rate_cents", amount_changed),
                        ("custom_service_description", description_changed),
                    ) if changed
                ],
                "reason": reason.strip(),
            })

        # Recalculate totals
        _recalculate(conn, invoice_id)

        # Increment revision
        conn.execute(
            "UPDATE invoices SET revision = revision + 1, updated_at = ? WHERE invoice_id = ?",
            (now, invoice_id)
        )

        # Log correction record
        if amount_changed or (description_changed and amount_scope == "invoice_line_and_session"):
            correction_id = new_id()
            conn.execute(
                """INSERT INTO invoice_line_item_corrections (
                    correction_id, invoice_id, invoice_line_item_id, source_session_id,
                    old_description, new_description, old_amount_cents, new_amount_cents,
                    correction_scope, reason, created_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (correction_id, invoice_id, line_id, session_id,
                 old_description, description, old_amount_cents, amount_cents,
                 amount_scope, reason or "", now)
            )

        # Audit
        _audit(conn, "invoice_line_item", line_id, "line_item_corrected", {
            "invoice_id": invoice_id,
            "old_description": old_description,
            "new_description": description,
            "old_amount_cents": old_amount_cents,
            "new_amount_cents": amount_cents,
            "correction_scope": amount_scope,
            "reason": reason
        })

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return get_invoice(conn, invoice_id)
