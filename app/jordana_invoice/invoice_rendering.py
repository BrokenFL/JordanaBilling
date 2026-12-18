from __future__ import annotations

import base64
import mimetypes
from datetime import date
from pathlib import Path
from typing import Any


STATIC_DIR = Path(__file__).parent / "static"
DEFAULT_LOGO_PATH = STATIC_DIR / "assets" / "jordana-logo.png"


def resolve_logo_path(*raw_paths: str | None) -> str | None:
    for raw_path in raw_paths:
        configured = str(raw_path or "").strip()
        if configured:
            path = Path(configured).expanduser()
            if path.is_file():
                return str(path)
    if DEFAULT_LOGO_PATH.is_file():
        return str(DEFAULT_LOGO_PATH)
    return None


def logo_data_uri(*raw_paths: str | None) -> str | None:
    resolved = resolve_logo_path(*raw_paths)
    if not resolved:
        return None
    path = Path(resolved)
    if not path.is_file():
        return None
    mime_type, _ = mimetypes.guess_type(path.name)
    if not mime_type:
        mime_type = "application/octet-stream"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def format_long_date(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        parsed = date.fromisoformat(text[:10])
    except (TypeError, ValueError):
        return text
    return parsed.strftime("%B %d, %Y")


def format_invoice_header_date(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        parsed = date.fromisoformat(text[:10])
    except (TypeError, ValueError):
        return text
    return f"{parsed.strftime('%b').upper()} {parsed.day}, {parsed.year}"


def format_month_label(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) == 7 and text[4] == "-":
        try:
            year = int(text[:4])
            month = int(text[5:7])
            parsed = date(year, month, 1)
        except (TypeError, ValueError):
            return text
        return parsed.strftime("%B %Y")
    try:
        parsed = date.fromisoformat(text[:10])
    except (TypeError, ValueError):
        return text
    return parsed.strftime("%B %Y")


def format_billing_period(
    billing_month: Any,
    billing_period_start: Any,
    billing_period_end: Any,
) -> str:
    month_label = format_month_label(billing_month)
    if month_label:
        return month_label

    start_text = str(billing_period_start or "").strip()
    end_text = str(billing_period_end or "").strip()
    if not start_text or not end_text:
        return ""
    try:
        start = date.fromisoformat(start_text[:10])
        end = date.fromisoformat(end_text[:10])
    except (TypeError, ValueError):
        return " - ".join(part for part in (start_text, end_text) if part)

    start_label = start.strftime("%B %Y")
    end_label = end.strftime("%B %Y")
    if start_label == end_label:
        return start_label
    return f"{start_label} - {end_label}"


def compact_address_lines(
    line1: Any,
    line2: Any,
    city: Any,
    state: Any,
    postal_code: Any,
) -> list[str]:
    lines: list[str] = []
    if str(line1 or "").strip():
        lines.append(str(line1).strip())
    if str(line2 or "").strip():
        lines.append(str(line2).strip())
    locality_parts = [str(value).strip() for value in (city, state) if str(value or "").strip()]
    locality = ", ".join(locality_parts)
    postal = str(postal_code or "").strip()
    if postal:
        locality = f"{locality} {postal}".strip() if locality else postal
    if locality:
        lines.append(locality)
    return lines


def split_snapshot_lines(value: Any) -> list[str]:
    return [line.strip() for line in str(value or "").splitlines() if line.strip()]


def _payment_compact_line(
    address_line_1: Any,
    address_line_2: Any,
    city: Any,
    state: Any,
    postal_code: Any,
    phone: Any,
) -> str:
    address_parts = compact_address_lines(address_line_1, address_line_2, city, state, postal_code)
    compact_parts: list[str] = []
    if len(address_parts) >= 3:
        compact_parts.append(" ".join(address_parts[:2]).strip())
        compact_parts.append(address_parts[2])
    else:
        compact_parts.extend(address_parts)
    phone_text = str(phone or "").strip()
    if phone_text:
        compact_parts.append(phone_text)
    return " · ".join(part for part in compact_parts if part)


def _provider_display_line(provider_name: Any, credentials: Any) -> str:
    name = str(provider_name or "").strip()
    suffix = str(credentials or "").strip()
    if not name:
        return suffix
    if not suffix:
        return name
    suffix_pattern = suffix.casefold().replace(".", "")
    normalized_name = name.casefold().replace(".", "")
    if normalized_name.endswith(suffix_pattern):
        return name
    return f"{name}, {suffix}"


def display_invoice_number(invoice_number: Any, status: Any) -> str:
    if str(invoice_number or "").strip():
        return str(invoice_number).strip()
    if str(status or "") == "draft":
        return "Assigned when finalized"
    return ""


CANCELLATION_POLICY_TEXT = (
    "Cancellation Policy: Cancellations received less than 24 hours prior to "
    "scheduled appointment time are billed at the rate of the full session."
)


def _build_cancellation_policy(
    invoice: dict[str, Any],
    finalization_payload: dict[str, Any] | None,
) -> str | None:
    if str(invoice.get("status") or "") in ("finalized", "void"):
        if not int(invoice.get("cancellation_policy_included") or 0):
            return None
        return str(invoice.get("cancellation_policy_text_snapshot") or "").strip() or None
    payload = finalization_payload or {}
    return CANCELLATION_POLICY_TEXT if payload.get("cancellation_policy_included") else None


def _build_insurance_coding(
    invoice: dict[str, Any],
    profile: dict[str, Any],
    insurance_coding_payload: dict[str, Any] | None,
) -> list[dict[str, str]] | None:
    """Build the insurance coding block for the render model.

    For finalized invoices, reads from frozen snapshot columns.
    For drafts, uses the temporary finalization payload plus live profile settings.
    Returns a list of 4 line dicts or None when insurance coding is not included.
    """
    status = str(invoice.get("status") or "")
    if status in ("finalized", "void"):
        if not int(invoice.get("insurance_coding_included") or 0):
            return None
        diagnosis = str(invoice.get("insurance_diagnosis_code_snapshot") or "").strip()
        ein = str(invoice.get("insurance_ein_snapshot") or "").strip()
        npi = str(invoice.get("insurance_npi_snapshot") or "").strip()
        sw = str(invoice.get("insurance_sw_snapshot") or "").strip()
        if not diagnosis:
            return None
        return [
            {"label": "Diagnosis Code", "value": diagnosis},
            {"label": "EIN", "value": ein},
            {"label": "NPI", "value": npi},
            {"label": "SW", "value": sw},
        ]

    payload = insurance_coding_payload or {}
    if not payload.get("insurance_coding_included"):
        return None
    diagnosis = str(payload.get("insurance_diagnosis_code") or "").strip()
    ein = str(profile.get("insurance_ein") or "").strip()
    npi = str(profile.get("insurance_npi") or "").strip()
    sw = str(profile.get("insurance_sw") or "").strip()
    if not diagnosis:
        return None
    return [
        {"label": "Diagnosis Code", "value": diagnosis},
        {"label": "EIN", "value": ein},
        {"label": "NPI", "value": npi},
        {"label": "SW", "value": sw},
    ]


def build_invoice_render_model(
    invoice: dict[str, Any],
    lines: list[dict[str, Any]],
    *,
    business_profile: dict[str, Any] | None = None,
    billing_party: dict[str, Any] | None = None,
    account_summary: dict[str, Any] | None = None,
    insurance_coding_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    profile = business_profile or {}
    party = billing_party or {}

    logo_path = resolve_logo_path(invoice.get("logo_reference_snapshot"), profile.get("logo_path"))
    logo_uri = logo_data_uri(invoice.get("logo_reference_snapshot"), profile.get("logo_path"))
    business_address_lines = split_snapshot_lines(invoice.get("business_address_snapshot")) or compact_address_lines(
        profile.get("address_line_1"),
        profile.get("address_line_2"),
        profile.get("city"),
        profile.get("state"),
        profile.get("postal_code"),
    )
    bill_to_address_lines = split_snapshot_lines(invoice.get("bill_to_address_snapshot")) or compact_address_lines(
        party.get("billing_address_line_1"),
        party.get("billing_address_line_2"),
        party.get("billing_city"),
        party.get("billing_state"),
        party.get("billing_postal_code"),
    )
    _raw_delivery = str(invoice.get("delivery_method") or "").strip()
    delivery_method = _raw_delivery if _raw_delivery in ("email", "mail", "both") else str(party.get("preferred_delivery_method") or "unresolved").strip()
    if delivery_method not in ("email", "mail", "both"):
        delivery_method = "unresolved"
    bill_to_email = str(invoice.get("bill_to_email_snapshot") or party.get("billing_email") or "").strip()

    provider_line = _provider_display_line(
        invoice.get("provider_name_snapshot") or profile.get("provider_display_name"),
        invoice.get("credentials_snapshot") or profile.get("credentials_display"),
    )
    sender_lines = [
        value for value in [
            provider_line,
            *business_address_lines,
            str(invoice.get("business_phone_snapshot") or profile.get("phone") or "").strip(),
        ]
        if value
    ]

    bill_to_lines = [str(
        invoice.get("bill_to_name_snapshot")
        or party.get("invoice_display_name")
        or party.get("billing_name")
        or ""
    ).strip()]
    if delivery_method in {"mail", "both"}:
        bill_to_lines.extend(bill_to_address_lines)
    if delivery_method in {"email", "both"} and bill_to_email:
        bill_to_lines.append(bill_to_email)
    bill_to_lines = [value for value in bill_to_lines if value]

    payee_name = str(invoice.get("payee_name_snapshot") or profile.get("payee_name") or "").strip()
    payment_snapshot_lines = split_snapshot_lines(invoice.get("payment_address_snapshot"))
    if payment_snapshot_lines and payee_name and payment_snapshot_lines[0] == payee_name:
        payment_snapshot_lines = payment_snapshot_lines[1:]
    if payment_snapshot_lines:
        # The bottom payment block intentionally omits the phone number; it
        # already appears in the upper-left provider block via sender_lines.
        payment_address_lines = [part for part in payment_snapshot_lines if part]
    else:
        payment_address_lines = compact_address_lines(
            profile.get("payment_address_line_1"),
            profile.get("payment_address_line_2"),
            profile.get("payment_city"),
            profile.get("payment_state"),
            profile.get("payment_postal_code"),
        )
    zelle_snapshot = str(invoice.get("zelle_recipient_snapshot") or "").strip()
    zelle_recipient = zelle_snapshot
    if not zelle_recipient and str(invoice.get("status") or "") == "draft":
        zelle_recipient = str(profile.get("zelle_recipient") or "").strip()

    ordered_lines = sorted(
        lines,
        key=lambda line: (
            str(line.get("service_date") or ""),
            str(line.get("source_start_at") or line.get("start_at") or ""),
            str(line.get("invoice_line_item_id") or ""),
        ),
    )
    rendered_lines = []
    for line in ordered_lines:
        rendered_lines.append({
            "service_date_display": format_long_date(line.get("service_date")),
            "participants_display": line.get("participants_snapshot") or "",
            "description_display": line.get("description_snapshot") or line.get("service_name_snapshot") or "",
            "code_only": bool(line.get("code_only")),
            "duration_display": "" if line.get("code_only") else (
                f"{int(line['duration_minutes'])} min"
                if line.get("duration_minutes") is not None
                else "-"
            ),
            "amount_display": money(line.get("line_amount_cents")),
        })

    summary_model = None
    if account_summary:
        credit = int(account_summary.get("credit_applied_cents") or 0)
        held = int(account_summary.get("available_credit_cents") or 0)
        paid = int(account_summary.get("current_invoice_paid_cents") or 0)
        summary_model = {
            "payment_details": account_summary.get("payment_details"),
            "credit_applied_cents": credit,
            "available_credit_cents": held,
            "credit_applied_display": money(credit),
            "available_credit_display": money(held),
            "direct_payment_display": money(paid - credit),
            "current_invoice_total_cents": account_summary.get("current_invoice_total_cents", 0),
            "current_invoice_paid_cents": account_summary.get("current_invoice_paid_cents", 0),
            "current_invoice_balance_cents": account_summary.get("current_invoice_balance_cents", 0),
            "prior_unpaid_balance_cents": account_summary.get("prior_unpaid_balance_cents", 0),
            "total_amount_due_cents": account_summary.get("total_amount_due_cents", 0),

            # Displays
            "current_invoice_total_display": money(account_summary.get("current_invoice_total_cents", 0)),
            "current_invoice_paid_display": money(account_summary.get("current_invoice_paid_cents", 0)),
            "current_invoice_balance_display": money(account_summary.get("current_invoice_balance_cents", 0)),
            "prior_unpaid_balance_display": money(account_summary.get("prior_unpaid_balance_cents", 0)),
            "total_amount_due_display": money(account_summary.get("total_amount_due_cents", 0)),

            "prior_invoices": account_summary.get("prior_invoices", []),
        }

    insurance_coding = _build_insurance_coding(invoice, profile, insurance_coding_payload)
    cancellation_policy = _build_cancellation_policy(invoice, insurance_coding_payload)

    invoice_date_display = (
        "Assigned when finalized"
        if str(invoice.get("status") or "") == "draft"
        else format_invoice_header_date(invoice.get("invoice_date"))
    )

    return {
        "logo_path": logo_path,
        "logo_data_uri": logo_uri,
        "sender_lines": sender_lines,
        "bill_to_lines": bill_to_lines,
        "invoice_number_display": display_invoice_number(invoice.get("invoice_number"), invoice.get("status")),
        "invoice_date_display": invoice_date_display,
        "billing_period_display": format_billing_period(
            invoice.get("billing_month"),
            invoice.get("billing_period_start"),
            invoice.get("billing_period_end"),
        ),
        "lines": rendered_lines,
        "suppress_payment_instructions": bool(summary_model and summary_model["current_invoice_paid_cents"] > 0
                                              and summary_model["total_amount_due_cents"] == 0),
        "payment_title": "Please make checks payable to:",
        "payment_name": payee_name,
        "payment_lines": [value for value in payment_address_lines if value],
        "payment_zelle_line": (
            f"Or pay via Zelle: {zelle_recipient}"
            if zelle_recipient
            else ("Or pay via Zelle: Not configured" if str(invoice.get("status") or "") == "draft" else "")
        ),
        "payment_zelle_title": "Or pay via Zelle:",
        "payment_zelle_value": (
            zelle_recipient
            if zelle_recipient
            else ("Not configured" if str(invoice.get("status") or "") == "draft" else "")
        ),
        "payment_account_name_line": "",
        "notes": str(invoice.get("notes") or "").strip(),
        "total_label": str(invoice.get("total_label_snapshot") or profile.get("invoice_total_label") or "TOTAL DUE"),
        "total_display": money(invoice.get("total_cents")),
        "account_summary": summary_model,
        "payment_summary": _invoice_payment_summary(summary_model),
        "insurance_coding": insurance_coding,
        "cancellation_policy": cancellation_policy,
    }


def payment_method_label(value: str) -> str:
    return {"zelle": "Zelle", "ach": "ACH"}.get(value, str(value or "").title())


def payment_summary(*, due: int, received: int, balance: int, credit: int,
                    methods: list[dict[str, Any]], charges: int | None = None,
                    prior: int = 0, applied: int = 0, unapplied: int = 0,
                    credit_used_later: int = 0) -> dict[str, Any]:
    """One presentation for PDFs and previews. Credit held never increases the amount due."""
    rows = []
    if charges is not None and (prior or applied or not received):
        rows.append(("Current Charges", money(charges)))
    if prior:
        rows.append(("Prior Unpaid Balance", money(prior)))
    if applied:
        rows.append(("Previous Credit Applied", "-" + money(applied)))
    if received:
        rows.extend([("Total Due", money(due)), ("Amount Paid", money(received))])
    if credit_used_later:
        rows.append(("Credit Applied to Later Visits", money(credit_used_later)))
    if unapplied:
        rows.append(("Unapplied Amount", money(unapplied)))

    labels = []
    for detail in methods:
        method = detail["method"]
        label = payment_method_label(method)
        reference = str(detail.get("reference") or "").strip()
        if reference:
            if method == "check":
                label += " #" + reference.lstrip("#")
            else:
                label += " (Ref. " + reference + ")"
        if label and label not in labels:
            labels.append(label)
    note = "Paid in full" if balance == 0 else "Payment received"
    if labels:
        note += " by " + ", ".join(labels)
    if applied and not received:
        note = "Paid in full with account credit" if not balance else ""
    return {
        "rows": rows,
        "note": note if received or applied else "",
        "balance_display": money(balance),
        "credit_display": money(credit) if credit else "",
    }


def _invoice_payment_summary(summary: dict[str, Any] | None, *, historical_copy: bool = False) -> dict[str, Any] | None:
    # Issued invoices without payment details retain their original layout.
    if not summary or summary.get("payment_details") is None:
        return None
    methods = summary["payment_details"]
    applied = summary["credit_applied_cents"]
    held = summary["available_credit_cents"]
    if not (methods or applied or held or historical_copy and summary.get("current_invoice_paid_cents")):
        return None
    direct = summary["current_invoice_paid_cents"] - applied
    balance = summary["total_amount_due_cents"]
    # A paid visit can include money retained for later, in addition to the
    # portion settling the visit. Never add that money to the invoice balance.
    excess = sum(item["excess_cents"] for item in methods)
    applied -= sum(item.get("applied_here_cents", 0) for item in methods)
    return payment_summary(
        due=summary["current_invoice_total_cents"] + summary["prior_unpaid_balance_cents"] - applied,
        received=direct + excess, balance=balance, credit=held, methods=methods,
        charges=summary["current_invoice_total_cents"], prior=summary["prior_unpaid_balance_cents"],
        applied=applied,
    )


def invoice_summary_rows(summary: dict[str, Any]) -> list[tuple[str, str]]:
    rows = [("Current Charges", summary["current_invoice_total_display"])]
    if summary["current_invoice_paid_cents"] > summary.get("credit_applied_cents", 0):
        rows.append(("Payments Applied", "-" + summary.get("direct_payment_display", summary["current_invoice_paid_display"])))
    if summary.get("credit_applied_cents"):
        rows.append(("Previous Credit Applied", "-" + summary["credit_applied_display"]))
    if summary["current_invoice_paid_cents"]:
        rows.append(("Current Invoice Balance", summary["current_invoice_balance_display"]))
    if summary.get("prior_unpaid_balance_cents"):
        rows.append(("Prior Unpaid Balance", summary["prior_unpaid_balance_display"]))
    if summary.get("available_credit_cents"):
        rows.append(("Credit Held for Future Visits", summary["available_credit_display"]))
    return rows


def money(cents: Any) -> str:
    return f"${int(cents or 0) / 100:,.2f}"


def _esc(value: Any) -> str:
    return str(value or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


PRINT_ONE_LINE_FALLBACK_LENGTH = 52
PRINT_ONE_LINE_FALLBACK_WORD_LENGTH = 26


def _print_cell_class(value: Any, role: str) -> str:
    """Choose an explicit print fallback for unusually long values.

    Ordinary service and participant labels are kept on one line by the
    print-preview stylesheet. Extremely long values get a wrapping class so
    they remain fully readable instead of overflowing or being clipped.
    """
    text = " ".join(str(value or "").split())
    longest_word = max((len(word) for word in text.split()), default=0)
    suffix = (
        " print-cell-wrap-fallback"
        if len(text) > PRINT_ONE_LINE_FALLBACK_LENGTH
        or longest_word > PRINT_ONE_LINE_FALLBACK_WORD_LENGTH
        else ""
    )
    return f"{role}-cell{suffix}"


def build_print_preview_html(
    invoice: dict[str, Any],
    lines: list[dict[str, Any]],
    *,
    business_profile: dict[str, Any] | None = None,
    billing_party: dict[str, Any] | None = None,
    account_summary: dict[str, Any] | None = None,
    insurance_coding_payload: dict[str, Any] | None = None,
) -> str:
    """Build a self-contained HTML print-preview page with a DRAFT watermark.

    This function is purely read-only: it does not write to the database,
    generate PDFs, assign invoice numbers, or change any state.
    """
    render = build_invoice_render_model(
        invoice, lines,
        business_profile=business_profile,
        billing_party=billing_party,
        account_summary=account_summary,
        insurance_coding_payload=insurance_coding_payload,
    )
    logo_html = ""
    if render.get("logo_data_uri"):
        logo_html = f'<img src="{_esc(render["logo_data_uri"])}" alt="Logo" style="max-width:1.25in;max-height:0.87in;">'
    sender_lines = "".join(f"<div>{_esc(line)}</div>" for line in (render.get("sender_lines") or []) if line)
    bill_to_lines = "".join(f"<div>{_esc(line)}</div>" for line in (render.get("bill_to_lines") or []) if line)
    show_duration = not render.get("lines") or any(not ln.get("code_only") for ln in render["lines"])
    duration_header = "<th>Duration</th>" if show_duration else ""
    label_span = 4 if show_duration else 3
    line_rows = "".join(
        f"<tr><td>{_esc(ln.get('service_date_display'))}</td>"
        f"<td class=\"{_print_cell_class(ln.get('participants_display'), 'participants')}\">"
        f"{_esc(ln.get('participants_display'))}</td>"
        f"<td class=\"{_print_cell_class(ln.get('description_display'), 'service')}\">"
        f"{_esc(ln.get('description_display'))}</td>"
        + (f"<td>{_esc(ln.get('duration_display'))}</td>" if show_duration else "") +
        f"<td style=\"text-align:right\">{_esc(ln.get('amount_display'))}</td></tr>"
        for ln in (render.get("lines") or [])
    )
    payment_lines_html = "".join(f"<div>{_esc(line)}</div>" for line in (render.get("payment_lines") or []))
    zelle_html = f"<div>{_esc(render.get('payment_zelle_line'))}</div>" if render.get("payment_zelle_line") else ""
    notes_html = f"<div class=\"notes\"><b>Notes:</b> {_esc(render.get('notes'))}</div>" if render.get("notes") else ""
    insurance_html = ""
    insurance_coding = render.get("insurance_coding")
    if insurance_coding:
        insurance_lines_html = "".join(
            f'<div>{_esc(item["label"])}: {_esc(item["value"])}</div>'
            for item in insurance_coding
        )
        insurance_html = f'<div class="insurance-coding">{insurance_lines_html}</div>'
    policy_html = (
        f'<div class="cancellation-policy">{_esc(render.get("cancellation_policy"))}</div>'
        if render.get("cancellation_policy") else ""
    )

    summary_rows_html = ""
    prior_note_html = ""
    summary = render.get("account_summary")
    if summary and (summary.get("prior_unpaid_balance_cents") or summary.get("current_invoice_paid_cents") or summary.get("available_credit_cents")):
        has_prior = summary.get("prior_unpaid_balance_cents", 0) > 0
        payment = render.get("payment_summary")
        rows = payment["rows"] if payment else invoice_summary_rows(summary)
        due_label = "PAID IN FULL" if render.get("suppress_payment_instructions") else "TOTAL AMOUNT DUE"
        for label, amount in rows:
            summary_rows_html += (
                f'<tr><td colspan="{label_span}" style="text-align:right">{_esc(label)}</td>'
                f'<td style="text-align:right">{_esc(amount)}</td></tr>'
            )
        if payment:
            summary_rows_html += (
                f'<tr class="balance"><td colspan="2">{_esc(payment["note"])}</td>'
                f'<td colspan="2">Balance Due</td><td>{_esc(payment["balance_display"])}</td></tr>'
            )
            if payment["credit_display"]:
                summary_rows_html += (
                    f'<tr class="credit"><td colspan="{label_span}">Credit for Future Visits</td>'
                    f'<td>{_esc(payment["credit_display"])}</td></tr>'
                )
        else:
            summary_rows_html += (
                f'<tr style="border-top:1pt solid #102A43;border-bottom:none;">'
                f'<td colspan="{label_span}" style="text-align:right;font-weight:bold;font-size:13pt;padding:9px 5px;border-bottom:none;">{due_label}</td>'
                f'<td style="text-align:right;font-weight:bold;font-size:13pt;padding:9px 5px;border-bottom:none;">'
                f'{_esc(summary["total_amount_due_display"])}</td></tr>'
            )

        prior_list = summary.get("prior_invoices") or []
        if prior_list and has_prior:
            if len(prior_list) == 1:
                item = prior_list[0]
                prior_note_html = (
                    f'<div style="margin-top:4px;font-size:8pt;color:#42526A;">'
                    f'Includes prior invoice {_esc(item["invoice_number"])} dated {format_long_date(item["invoice_date"])} '
                    f'&mdash; {money(item["remaining_balance_cents"])} remaining</div>'
                )
            else:
                items_html = "".join(
                    f'<div>Invoice {_esc(item["invoice_number"])} &middot; {format_long_date(item["invoice_date"])} '
                    f'&mdash; {money(item["remaining_balance_cents"])} remaining</div>'
                    for item in prior_list
                )
                prior_note_html = (
                    f'<div style="margin-top:4px;font-size:8pt;color:#42526A;line-height:1.4;">'
                    f'<strong style="color:#102A43;">Prior unpaid invoices:</strong>'
                    f'{items_html}</div>'
                )
    else:
        summary_rows_html = (
            f'<tr style="border-top:1pt solid #102A43;border-bottom:none;">'
            f'<td colspan="{label_span}" style="text-align:right;font-weight:bold;font-size:13pt;padding:9px 5px;border-bottom:none;">'
            f'{_esc(render.get("total_label") or "TOTAL DUE")}</td>'
            f'<td style="text-align:right;font-weight:bold;font-size:13pt;padding:9px 5px;border-bottom:none;">'
            f'{_esc(render.get("total_display"))}</td></tr>'
        )

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Invoice Print Preview — DRAFT</title>
<style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{ font-family: Helvetica, Arial, sans-serif; font-size: 9pt; color: #102A43; padding: 0.55in; }}
  .draft-watermark {{ position: fixed; top: 50%; left: 50%; transform: translate(-50%,-50%) rotate(-30deg);
    font-size: 72pt; font-weight: bold; color: rgba(200,80,80,0.15); z-index: 9999;
    pointer-events: none; white-space: nowrap; letter-spacing: 8px; }}
  .draft-banner {{ background: #fee; border: 1px solid #c33; color: #c33; padding: 6px 12px;
    text-align: center; font-weight: bold; margin-bottom: 16px; }}
  .print-btn-row {{ margin-bottom: 16px; }}
  .print-btn {{ padding: 6px 18px; font-size: 11pt; cursor: pointer; }}
  .invoice-header {{ display: flex; justify-content: space-between; margin-bottom: 20px; }}
  .invoice-header-left {{ max-width: 3.5in; }}
  .invoice-header-left img {{ margin-bottom: 4px; }}
  .invoice-header-right {{ text-align: right; }}
  .invoice-header-right h1 {{ font-size: 26pt; color: #102A43; }}
  .invoice-header-right div {{ font-size: 8pt; color: #42526A; margin-top: 2px; }}
  .bill-to {{ margin-bottom: 18px; }}
  .bill-to strong {{ font-size: 8pt; color: #526171; }}
  table {{ width: 100%; border-collapse: collapse; margin-bottom: 14px; table-layout: fixed; }}
  .invoice-print-table th:nth-child(1), .invoice-print-table td:nth-child(1) {{ width: 1.38in; }}
  .invoice-print-table th:nth-child(2), .invoice-print-table td:nth-child(2) {{ width: 1.12in; }}
  .invoice-print-table th:nth-child(3), .invoice-print-table td:nth-child(3) {{ width: 3.15in; }}
  .invoice-print-table th:nth-child(4), .invoice-print-table td:nth-child(4) {{ width: 0.85in; }}
  .invoice-print-table th:nth-child(5), .invoice-print-table td:nth-child(5) {{ width: 1.00in; }}
  th {{ background: #EAF0F6; color: #102A43; font-size: 8pt; text-align: left; padding: 7px 5px;
    border-bottom: 0.8pt solid #9FB3C8; }}
  td {{ padding: 7px 5px; border-bottom: 0.3pt solid #D9E2EC; vertical-align: top; }}
  .invoice-print-table .participants-cell, .invoice-print-table .service-cell {{ white-space: nowrap; }}
  .invoice-print-table .print-cell-wrap-fallback {{ white-space: normal; overflow-wrap: anywhere; word-break: break-word; }}
  .total-row {{ display: flex; justify-content: flex-end; margin-bottom: 18px; }}
  .total-row table {{ width: auto; }}
  .total-row td {{ border-top: 1pt solid #102A43; padding: 9px 0; font-weight: bold; font-size: 13pt; }}
  .balance td, .credit td {{ font-weight: bold; text-align: right; }}
  .balance td {{ border-top: 1pt solid #102A43; font-size: 12pt; }}
  .balance td:first-child {{ text-align: left; font: italic 10pt Georgia, serif; overflow-wrap: anywhere; }}
  .credit td {{ color: #126353; background: #eff7f4; print-color-adjust: exact; }}
  .payment-section {{ margin-top: 10px; }}
  .payment-section b {{ font-size: 9pt; }}
  .insurance-coding {{ margin-top: 14px; font-size: 9pt; line-height: 1.3; }}
  .insurance-coding div {{ margin: 0; padding: 0; }}
  .notes {{ margin-top: 14px; font-size: 9pt; }}
  .cancellation-policy {{ margin-top: 14px; font-size: 9pt; line-height: 1.35; }}
  @media print {{ .print-btn-row, .draft-banner {{ display: none; }} .draft-watermark {{ color: rgba(200,80,80,0.08); }} }}
</style></head><body>
  <div class="draft-banner">DRAFT — NOT FINAL</div>
  <div class="draft-watermark">DRAFT</div>
  <div class="print-btn-row"><button class="print-btn" onclick="window.print()">Print</button></div>
    <div class="invoice-header">
    <div class="invoice-header-left">{logo_html}{sender_lines}</div>
    <div class="invoice-header-right">
      <h1>INVOICE</h1>
      <div>{_esc(render.get('invoice_date_display'))}</div>
      <div>{_esc(render.get('invoice_number_display'))}</div>
    </div>
  </div>
  <div class="bill-to"><strong>BILL TO</strong>{bill_to_lines}</div>
  <table class="invoice-print-table"><thead><tr><th>Date</th><th>Participants</th><th>Service</th>{duration_header}<th style="text-align:right">Amount</th></tr></thead>
  <tbody>{line_rows}{summary_rows_html}</tbody></table>
  {prior_note_html}
  <div class="payment-section" {'hidden' if render.get("suppress_payment_instructions") else ''}>
    <b>{_esc(render.get('payment_title') or 'Please make all checks payable to:')}</b>
    <div>{_esc(render.get('payment_name') or '')}</div>
    {payment_lines_html}{zelle_html}
  </div>
  {insurance_html}
  {notes_html}
  {policy_html}
</body></html>"""
