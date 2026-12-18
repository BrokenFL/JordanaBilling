"""Resolve Bill To preferences and retired payers by client identity."""
import json

from .calendar_identity import utc_datetime
from .util import new_id, now_iso


def _participant_key(participants):
    ids = {p.get("person_id") for p in participants}
    if not ids or not all(ids) or len(ids) != len(participants) or any(p.get("is_proposed") for p in participants):
        return None
    return json.dumps(sorted(ids))


def current_payer_allowed(conn, participants, party_id, account_id, service_date):
    """A group preference never expands to other members of a shared account."""
    if not service_date or not _participant_key(participants):
        return False
    ids = [p["person_id"] for p in participants]
    marks = ",".join("?" for _ in ids)
    if not account_id:
        return bool(conn.execute(f"""
            SELECT 1 FROM billing_parties bp JOIN people p ON p.person_id=bp.person_id
            WHERE bp.billing_party_id=? AND bp.billing_party_type='person'
              AND bp.active=1 AND p.active=1 AND p.person_id IN ({marks})
        """, (party_id, *ids)).fetchone())
    count = conn.execute(f"""
        SELECT COUNT(DISTINCT m.person_id) FROM account_members m
        JOIN people p ON p.person_id=m.person_id AND p.active=1
        JOIN client_accounts a ON a.account_id=m.account_id AND a.active=1
        JOIN billing_parties bp ON bp.billing_party_id=a.default_billing_party_id AND bp.active=1
        LEFT JOIN people payer ON payer.person_id=bp.person_id
        WHERE a.account_id=? AND bp.billing_party_id=? AND m.person_id IN ({marks})
          AND (bp.billing_party_type!='person' OR payer.active=1)
          AND (m.effective_from IS NULL OR m.effective_from<=?)
          AND (m.effective_through IS NULL OR m.effective_through>=?)
    """, (account_id, party_id, *ids, service_date, service_date)).fetchone()[0]
    return count == len(ids)


def remember_payer(conn, session, participants, party_id, account_id):
    start = utc_datetime(session["start_at"])
    if not start or not current_payer_allowed(conn, participants, party_id, account_id, session["session_date"]):
        raise ValueError("Check the clients, payer and session date before saving a future payer.")
    conn.execute("""INSERT INTO review_payer_defaults
        (default_id, participant_key, effective_at, source_session_id, billing_party_id, account_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (new_id(), _participant_key(participants), start.isoformat(), session["id"], party_id, account_id, now_iso()))


def payer_for_later_visit(conn, session, participants):
    if session["review_status"] in ("approved", "excluded"):
        return None
    key = _participant_key(participants)
    start = utc_datetime(session["start_at"])
    if not key or not start:
        return None
    # Newer instructions supersede older ones only from the selected visit onward.
    rule = conn.execute("""SELECT * FROM review_payer_defaults
        WHERE participant_key=? AND effective_at<? ORDER BY rowid DESC LIMIT 1""",
        (key, start.isoformat())).fetchone()
    if not rule or (rule["billing_party_id"] == session["billing_party_id"]
                    and rule["account_id"] == session["account_id"]):
        return None
    # Preserve choices made before and after the preference feature was added.
    protected = conn.execute("""SELECT 1 WHERE
        EXISTS (SELECT 1 FROM audit_log WHERE entity_type='session' AND entity_id=:id AND action IN
            ('billing_section_saved','saved_payer_selected','interpretation_saved','session_draft_saved'))
        OR EXISTS (SELECT 1 FROM invoice_line_items WHERE source_session_id=:id)
        OR EXISTS (SELECT 1 FROM payments WHERE source_session_id=:id)
        OR EXISTS (SELECT 1 FROM payment_allocations WHERE session_id=:id)
        """, {"id": session["id"]}).fetchone()
    if protected or not current_payer_allowed(conn, participants, rule["billing_party_id"],
                                               rule["account_id"], session["session_date"]):
        return None
    return rule


def replacement_for_inactive_payer(conn, session, participants, *, configured_before=None):
    payer = conn.execute("SELECT active FROM billing_parties WHERE billing_party_id=?",
                         (session["billing_party_id"],)).fetchone()
    # Never replace a deliberately selected active payer, or invent a missing one.
    if not payer or payer["active"]:
        return None
    people = {p.get("person_id") for p in participants}
    if not session["session_date"] or not people or any(not person for person in people) or any(p.get("is_proposed") for p in participants):
        return None
    marks = ",".join("?" for _ in people)
    rows = conn.execute(f"""
        SELECT ca.account_id, ca.default_billing_party_id AS billing_party_id,
               ca.created_at, am.created_at AS member_created_at, am.person_id
        FROM client_accounts ca
        JOIN billing_parties bp ON bp.billing_party_id=ca.default_billing_party_id
        JOIN account_members am ON am.account_id=ca.account_id
        WHERE ca.active=1 AND bp.active=1 AND am.person_id IN ({marks})
          AND (am.effective_from IS NULL OR am.effective_from <= ?)
          AND (am.effective_through IS NULL OR am.effective_through >= ?)
    """, (*people, session["session_date"], session["session_date"])).fetchall()
    cutoff = utc_datetime(configured_before) if configured_before else None
    if configured_before and cutoff is None:
        return None
    groups = {}
    for row in rows:
        if cutoff:
            timestamps = [utc_datetime(row[k]) for k in ("created_at", "member_created_at")]
            if any(t is None or t > cutoff for t in timestamps):
                continue
        key = (row["account_id"], row["billing_party_id"])
        groups.setdefault(key, set()).add(row["person_id"])
    matches = [key for key, covered in groups.items() if covered == people]
    if len(matches) != 1:
        return None
    account_id, billing_party_id = matches[0]
    return {"account_id": account_id, "billing_party_id": billing_party_id}
