"""Optional workflow controls and presentation-only client preferences."""

import json
import os
import re
from datetime import date

from .earnings import today_eastern
from .util import new_id, now_iso, json_dumps


def enabled(feature):
    return feature not in {s.strip() for s in os.getenv("JORDANA_DISABLED_FEATURES", "").split(",")}


def options():
    return {
        name: enabled(name)
        for name in ("earnings", "service_codes", "merge", "copies", "statements", "delivery", "saved_payers")
    }


def service_code(value):
    if value is None or (isinstance(value, str) and not value.strip()):
        return ""
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 /_-]{0,29}", value.strip()):
        raise ValueError("Enter only the service code, up to 30 letters, digits, spaces, slashes or hyphens.")
    return value.strip()


def duration_codes(entries):
    """Use exact minute lengths only. An empty mapping opts out."""
    if not isinstance(entries, dict) or len(entries) > 100:
        raise ValueError("Check the service codes and session lengths.")
    result = {}
    for key, value in entries.items():
        if not isinstance(key, str) or not re.fullmatch(r"[1-9][0-9]{0,3}", key) or int(key) > 1440:
            raise ValueError("Enter a session length between 1 and 1440 minutes.")
        code = service_code(value)
        if code:
            result[key] = code
    return result


def client_codes(conn, participants):
    if not enabled("service_codes") or len(participants) != 1 or not participants[0].get("person_id"):
        return {}, ""
    row = conn.execute(
        "SELECT invoice_service_codes, invoice_service_code FROM people WHERE person_id=? AND active=1",
        (participants[0]["person_id"],),
    ).fetchone()
    if not row:
        return {}, ""
    codes = json.loads(row[0] or "{}")
    # A Test.48 default is never a fallback for a different session length.
    return codes, "" if codes else row[1] or ""


def client_code(conn, participants, minutes=None):
    codes, legacy = client_codes(conn, participants)
    return codes.get(str(minutes), legacy)


def approved_code(conn, session, participants, payload):
    if session["appointment_status"] != "completed" or session["billing_session_type"] == "custom":
        return ""
    person_id = participants[0].get("person_id") if len(participants) == 1 else None
    if not enabled("service_codes"):
        return ""
    if payload.get("code_client_id", person_id) != person_id:
        raise ValueError("The client changed. Reopen the visit to check the service code.")
    codes, legacy = client_codes(conn, participants)
    minutes = session.get("approved_duration_minutes") or session.get("duration_minutes")
    default = codes.get(str(minutes), legacy)
    if payload.get("code_minutes", minutes) != minutes or payload.get("code_default", default) != default:
        raise ValueError("The default code changed. Reopen the visit to check the service code.")
    if not codes and not legacy:
        return ""
    if (session.get("service_code_client_id") == person_id and session.get("invoice_service_code") is not None
            and (not codes or session.get("service_code_minutes") == minutes)):
        default = session["invoice_service_code"]
    # An explicitly cleared field overrides even a matching profile default.
    return service_code(payload.get("visit_service_code", default))


def mark_delivery(conn, invoice_id, data):
    if not enabled("delivery"):
        raise ValueError("Delivery tracking is off.")
    method = data.get("method")
    if method not in ("email", "mail", "in_person", "other", "clear"):
        raise ValueError("Choose how the invoice was sent.")
    day = None
    if method != "clear":
        try:
            day = date.fromisoformat(str(data.get("sent_on", "")))
        except ValueError:
            raise ValueError("Choose the date sent.") from None
        if day > today_eastern():
            raise ValueError("The date sent cannot be in the future.")
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if not conn.execute(
            "SELECT 1 FROM invoices WHERE invoice_id=? AND status='finalized'", (invoice_id,)
        ).fetchone():
            raise ValueError("Select a finalized invoice.")
        now = now_iso()
        conn.execute(
            """INSERT INTO invoice_delivery_events
                     (event_id,invoice_id,sent_on,method,created_at) VALUES(?,?,?,?,?)""",
            (new_id(), invoice_id, day.isoformat() if day else None, method, now),
        )
        conn.execute(
            "INSERT INTO audit_log(id,entity_type,entity_id,action,details,created_at) VALUES(?,?,?,?,?,?)",
            (
                new_id(),
                "invoice",
                invoice_id,
                "delivery_recorded",
                json_dumps({"method": method, "date": str(day or "")}),
                now,
            ),
        )
    return {"ok": True}


def delivery(conn, invoice_id):
    if not enabled("delivery"):
        return None
    row = conn.execute(
        """SELECT sent_on,method FROM invoice_delivery_events WHERE invoice_id=?
                          ORDER BY rowid DESC LIMIT 1""",
        (invoice_id,),
    ).fetchone()
    return dict(row) if row and row["sent_on"] else None
