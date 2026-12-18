"""Read-only earnings and statements. All arithmetic stays in integer cents."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .payment_services import available_credits


def today_eastern():
    return datetime.now(ZoneInfo("America/New_York")).date()


def range_dates(start, end):
    try:
        a, b = date.fromisoformat(start), date.fromisoformat(end)
        if a > b or a.isoformat() != start or b.isoformat() != end:
            raise ValueError
        return start, (b + timedelta(days=1)).isoformat()
    except (ValueError, TypeError, OverflowError):
        raise ValueError("Choose a valid start and end date.") from None


# Summing ledger entries by line avoids counting credits again when they are used.
ACTIVE_PAID = """
    SELECT a.invoice_line_item_id AS line, SUM(a.amount_cents) AS paid
    FROM payment_allocations a JOIN payments p ON p.payment_id=a.payment_id
    WHERE a.status='active' AND p.status='posted'
    GROUP BY a.invoice_line_item_id
"""


def earnings(conn, start, end):
    start, stop = range_dates(start, end)
    today = today_eastern().isoformat()
    from .billing_options import enabled
    from .parser import recognizable_appointment_title
    from .review_services import list_candidate_only_rows

    visits = [
        dict(r)
        for r in conn.execute(
            """
        SELECT s.session_date AS day, s.appointment_status AS outcome, s.candidate_id,
               (SELECT i.invoice_id FROM invoice_line_items l JOIN invoices i ON i.invoice_id=l.invoice_id
                WHERE l.source_session_id=s.id AND i.status IN ('draft','finalized') ORDER BY i.status DESC LIMIT 1) AS invoice_id,
               COALESCE(s.rate_cents_snapshot,s.approved_rate_cents,0) AS cents,
               bp.billing_name AS payer,
               (SELECT group_concat(COALESCE(p.display_name,sp.participant_name),', ')
                FROM session_participants sp LEFT JOIN people p ON sp.person_id=p.person_id
                WHERE sp.session_id=s.id) AS name,
               EXISTS(SELECT 1 FROM invoice_line_items l JOIN invoices i ON i.invoice_id=l.invoice_id
                      WHERE l.source_session_id=s.id AND i.status='finalized') AS billed,
               (SELECT COALESCE(SUM(a.amount_cents),0) FROM payment_allocations a
                JOIN payments p ON p.payment_id=a.payment_id
                WHERE a.session_id=s.id AND p.status='posted' AND a.status='active') AS paid
        FROM sessions s LEFT JOIN billing_parties bp ON bp.billing_party_id=s.billing_party_id
        WHERE s.session_date>=? AND s.session_date<? AND s.session_date<=?
          AND s.review_status='approved' AND s.billable_status NOT IN ('excluded','nonbillable')
          AND s.appointment_status!='scheduled' AND COALESCE(s.billing_treatment,'')!='waived'
          AND (s.appointment_status NOT IN ('cancelled','no_show','timely_cancellation','late_cancellation')
               OR s.billing_treatment IN ('billable','bill_full_fee','custom_fee'))
        ORDER BY s.session_date,s.start_at,s.id""",
            (start, stop, today),
        )
    ]
    receipts = [
        dict(r)
        for r in conn.execute(
            """
        SELECT substr(p.received_at,1,10) AS day,bp.billing_name AS name,p.method,
               p.amount_cents AS cents,p.payment_id
        FROM payments p JOIN billing_parties bp USING(billing_party_id)
        WHERE p.status='posted' AND p.received_at>=? AND p.received_at<?
        ORDER BY p.received_at,p.created_at,p.payment_id""",
            (start, stop),
        )
    ]
    # A range may cover only part of an invoice. Count only its dated services.
    invoices = [
        dict(r)
        for r in conn.execute(
            f"""
        SELECT i.invoice_id,i.invoice_number,i.invoice_date AS day,bp.billing_name AS name,
               (SELECT sent_on FROM invoice_delivery_events e WHERE e.invoice_id=i.invoice_id
                ORDER BY e.rowid DESC LIMIT 1) AS sent_on,
               SUM(max(0,l.line_amount_cents-COALESCE(a.paid,0))) AS cents,
               SUM(l.line_amount_cents) AS charges
        FROM invoices i JOIN billing_parties bp ON bp.billing_party_id=i.bill_to_party_id
        JOIN invoice_line_items l ON i.invoice_id=l.invoice_id
        LEFT JOIN ({ACTIVE_PAID}) a ON a.line=l.invoice_line_item_id
        WHERE i.status='finalized' AND l.service_date>=? AND l.service_date<?
        GROUP BY i.invoice_id ORDER BY i.invoice_date,i.invoice_number""",
            (start, stop),
        )
    ]
    pending = [
        dict(r)
        for r in conn.execute(
            """
        SELECT s.candidate_id,s.session_date AS day, s.proposed_client_name AS name
        FROM sessions s JOIN calendar_event_candidates c ON c.id=s.candidate_id
        WHERE s.session_date>=? AND s.session_date<? AND datetime(COALESCE(s.end_at,s.start_at))<=datetime('now')
          AND s.review_status NOT IN ('approved','excluded')
          AND c.calendar_review_state NOT IN ('future_only','absent','manual_exclusion','nonclient')
        ORDER BY s.start_at""",
            (start, stop),
        )
    ]
    pending.extend(
        dict(candidate_id=r["candidate_id"], day=r["date"], name=r["suggested_client"])
        for r in list_candidate_only_rows(conn, actionable_only=True)
        if start <= r["date"] < stop and recognizable_appointment_title(r["raw_title"])
    )
    unsent = [i for i in invoices if not i["sent_on"]] if enabled("delivery") else []
    outstanding = [i for i in invoices if i["cents"]]
    unbilled = [
        {**v, "cents": v["cents"] - v["paid"]} for v in visits if not v["billed"] and v["paid"] < v["cents"]
    ]
    completed = [v for v in visits if v["outcome"] == "completed"]

    def total(rows):
        return sum(r["cents"] for r in rows)

    return dict(
        start=start,
        end=end,
        has_data=bool(visits or invoices),
        earned=total(visits),
        collected=total(receipts),
        owed=total(outstanding) + total(unbilled),
        draft_owed=total(v for v in unbilled if v["invoice_id"]),
        unstaged_owed=total(v for v in unbilled if not v["invoice_id"]),
        pending=len(pending),
        review=pending,
        no_delivery_date=unsent,
        unbilled=total(unbilled),
        count=len(completed),
        average=(total(completed) + len(completed) // 2) // len(completed) if completed else None,
        invoiced=sum(r["charges"] for r in invoices),
        visits=visits,
        receipts=receipts,
        outstanding=outstanding,
        awaiting=unbilled,
        credit=sum(c["available_cents"] for c in available_credits(conn)),
    )


def payment_statement(conn, person_id):
    """Keep each Bill To separate. No historical snapshot is rewritten."""
    parties = [
        dict(r)
        for r in conn.execute(
            """
        SELECT DISTINCT bp.billing_party_id AS id,bp.billing_name AS name
        FROM billing_parties bp WHERE (bp.person_id=? AND bp.billing_party_type='person')
        OR EXISTS(SELECT 1 FROM session_participants sp JOIN sessions s ON s.id=sp.session_id
                  WHERE sp.person_id=? AND s.billing_party_id=bp.billing_party_id AND s.review_status='approved')
        ORDER BY bp.billing_name,bp.billing_party_id""",
            (person_id, person_id),
        )
    ]
    for party in parties:
        pid = party["id"]
        rows = [
            dict(r)
            for r in conn.execute(
                """
            SELECT i.invoice_date AS day, i.invoice_number AS label, i.total_cents AS charge,
                   0 AS received, i.invoice_id, NULL AS payment_id, i.created_at AS stamp
            FROM invoices i WHERE i.status='finalized' AND i.bill_to_party_id=?
            UNION ALL
            SELECT s.session_date,'Paid visit',s.rate_cents_snapshot,0,NULL,NULL,s.created_at
            FROM sessions s WHERE s.billing_party_id=? AND s.review_status='approved'
              AND s.payment_status='paid_at_session'
              AND NOT EXISTS (SELECT 1 FROM invoice_line_items l JOIN invoices i USING(invoice_id)
                              WHERE l.source_session_id=s.id AND i.status='finalized')
              AND EXISTS (SELECT 1 FROM payment_allocations a JOIN payments p USING(payment_id)
                          WHERE a.session_id=s.id AND a.status='active' AND p.status='posted')
            UNION ALL
            SELECT substr(received_at,1,10),method,0,amount_cents,NULL,payment_id,created_at
            FROM payments WHERE billing_party_id=? AND status='posted'
            ORDER BY day,stamp""",
                (pid, pid, pid),
            )
        ]
        if not rows:
            continue
        running = 0
        for row in rows:
            running += (row["charge"] or 0) - row["received"]
            row["net"] = running
            if row["payment_id"]:
                row["receipt"] = bool(
                    conn.execute(
                        "SELECT 1 FROM payment_receipts WHERE payment_id=?", (row["payment_id"],)
                    ).fetchone()
                )
        party["rows"] = rows
        party["credit"] = sum(c["available_cents"] for c in available_credits(conn, pid))
        party["applied"] = [
            dict(r)
            for r in conn.execute(
                """
            SELECT i.invoice_number, SUM(a.credit_cents) AS cents FROM payment_allocations a
            JOIN payments p USING(payment_id) JOIN invoice_line_items l USING(invoice_line_item_id)
            JOIN invoices i USING(invoice_id) WHERE p.billing_party_id=? AND p.status='posted'
            AND a.status='active' AND a.credit_cents>0 AND i.status='finalized'
            GROUP BY i.invoice_id ORDER BY i.invoice_date""",
                (pid,),
            )
        ]
    return [party for party in parties if party.get("rows")]
