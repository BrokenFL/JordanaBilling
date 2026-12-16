// Common controls for the billing views. Review remains the entry point.
function rememberBillingMonth(month) {
  state.hasPeriod = true;
  state.financialSummary.month = state.payments.billingMonth = state.invoiceLibrary.billingMonth = month;
  state.invoiceLibrary.offset = 0;
  if (month) state.monthClose.month = month;
  const dates = $("sessionsDateFilter");
  if (month && ![...dates.options].some((o) => o.value === month))
    dates.add(new Option(monthLabelFromYearMonth(month), month));
  dates.value = month || "all";
  $("ageFilter").value = "";
}

function daysSinceIssued(item) {
  if (!item.invoice_date) return null;
  const days = (Date.parse(easternToday()) - Date.parse(item.invoice_date.slice(0, 10))) / 86400000;
  return Number.isFinite(days) ? Math.max(days, 0) : null;
}
function invoiceAge(item) {
  const days = daysSinceIssued(item);
  return days === null ? "" : days + " day" + (days === 1 ? "" : "s") + " since issue";
}
function filterByAge(rows) {
  const pick = $("ageFilter"),
    value = pick.value;
  const group = (row) => {
    const n = daysSinceIssued(row);
    return n === null ? "unknown" : String(Math.min(3, Math.floor(n / 30)));
  };
  pick.replaceChildren(new Option("All ages (" + rows.length + ")", ""));
  ["0–29 days", "30–59 days", "60–89 days", "90+ days", "Date unknown"].forEach((label, i) => {
    const key = i === 4 ? "unknown" : String(i);
    const matching = rows.filter((row) => group(row) === key);
    if (matching.length)
      pick.add(
        new Option(
          label +
            " (" +
            matching.length +
            ") · " +
            dollars(matching.reduce((s, r) => s + r.balance_cents, 0)),
          key,
        ),
      );
  });
  pick.value = [...pick.options].some((o) => o.value === value) ? value : "";
  pick.onchange = () => {
    closePaymentWorkspace();
    renderOutstandingInvoices(rows);
  };
  return pick.value ? rows.filter((r) => group(r) === pick.value) : rows;
}

function deliveryPanel(i, entry) {
  if (!featureOn("delivery") || i.status !== "finalized") return "";
  const methods = { email: "Email", mail: "Mail", in_person: "In person", other: "Other" };
  return `<details class="sent-panel"><summary>${entry ? "Sent " + fmt(entry.sent_on) + " · " + fmt(methods[entry.method]) : "Mark as sent"}</summary>
    <p class="help">Records how you sent the invoice. Nothing will be sent by the app.</p>
    <div class="income-tools"><label class="field">Sent on<input id="sentOn" type="date" max="${easternToday()}" value="${escapeAttr(entry?.sent_on || easternToday())}"></label>
    <label class="field">How<select id="sentHow"><option value="">Select</option>${Object.entries(methods)
      .map(
        ([key, label]) =>
          `<option value="${key}" ${key === entry?.method ? "selected" : ""}>${label}</option>`,
      )
      .join("")}</select></label>
    <button type="button" id="saveSent">Save</button>${entry ? '<button id="clearSent">Clear sent date</button>' : ""}</div></details>`;
}
function bindDelivery(i) {
  if (!$("saveSent")) return;
  const save = async (method) => {
    if (!method || (method !== "clear" && (!$("sentOn").value || !$("sentOn").checkValidity())))
      return alert("Choose a valid date and how this invoice was sent.");
    const btn = $("saveSent");
    btn.disabled = true;
    try {
      await api(`/api/invoices/${i.invoice_id}/delivery-record`, {
        method: "POST",
        body: JSON.stringify({ method, sent_on: $("sentOn").value }),
      });
      await loadInvoices();
      await openInvoice(i.invoice_id);
    } catch (e) {
      alert("Could not update the sent date. Check the invoice and try again.");
    } finally {
      btn.disabled = false;
    }
  };
  $("saveSent").onclick = () => save($("sentHow").value);
  if ($("clearSent")) $("clearSent").onclick = () => save("clear");
}

function mergeComparison(check) {
  const columns = [
    ["name", "Client"],
    ["code", "Client ID"],
    ["visits", "Visits"],
    ["invoices", "Invoices"],
    ["payments", "Payments"],
    ["current_balance_cents", "Balance"],
    ["available_credit_cents", "Credit"],
    ["service", "Service code"],
    ["rates", "Rates"],
    ["groups", "Billing relationships"],
  ];
  const show = (r, k) =>
    k.endsWith("_cents")
      ? dollars(r[k])
      : k === "rates"
        ? r.rates.map(dollars).join(", ") || "—"
        : k === "groups"
          ? fmt(r.groups.join(", "))
          : escapeHtml(String(r[k] ?? "")) || "—";
  return `<table class="review-table"><thead><tr><th></th><th>Keep</th><th>Merge into it</th></tr></thead>
    <tbody>${columns.map(([k, title]) => `<tr><th>${title}</th>${check.records.map((r) => `<td>${show(r, k)}</td>`).join("")}</tr>`).join("")}</tbody></table>
    ${check.blockers.length ? check.blockers.map((s) => `<p class="income-alert">${fmt(s)}</p>`).join("") : "<p>The duplicate will become inactive. Only merge records for the same person. There is no one-click undo.</p>"}`;
}
async function warnSimilarClient(name) {
  if (!featureOn("merge")) return true;
  const parts = name.trim().toLowerCase().split(/\s+/);
  const matches = (await api("/api/similar-clients?name=" + encodeURIComponent(name))).filter((p) => {
    const tokens = p.display_name.toLowerCase().split(/\s+/);
    return tokens[0][0] === parts[0][0] && (parts.length === 1 || tokens.at(-1) === parts.at(-1));
  });
  if (!matches.length) return true;
  return confirm(
    "Possible match already in Clients\n\n" +
      matches.map((p) => p.display_name + " " + (p.person_code || "")).join("\n") +
      "\n\nChoose Cancel to check the existing record. Choose OK only if this is a different client.",
  );
}
async function showStatement(personId, el) {
  el.textContent = "Loading…";
  try {
    const { parties } = await api(`/api/people/${personId}/statement`);
    el.innerHTML = parties.length
      ? parties
          .map(
            (p) => `<h4>Bill to · ${fmt(p.name)}</h4>
      <p class="help">All activity for this payer, including other clients they pay for. Net is charges less payments to that date. Credit available now ${dollars(p.credit)}.</p>
      <div class="table-scroll-wrap"><table class="review-table"><thead><tr><th>Date</th><th>Activity</th><th>Charges</th><th>Received</th><th>Net</th></tr></thead>
      <tbody>${p.rows
        .map(
          (r) => `<tr><td>${fmt(r.day)}</td><td>${
            r.invoice_id
              ? `<a target="_blank" rel="noopener" href="/api/invoices/${encodeURIComponent(r.invoice_id)}/final-pdf">${fmt(r.label)}</a>`
              : r.payment_id
                ? fmt(paymentMethodLabel(r.label)) +
                  (r.receipt
                    ? ` · <a target="_blank" rel="noopener" href="/api/payments/${encodeURIComponent(r.payment_id)}/receipt-pdf">Receipt</a>`
                    : "")
                : fmt(r.label)
          }</td>
      <td>${r.charge ? dollars(r.charge) : "—"}</td><td>${r.received ? dollars(r.received) : "—"}</td><td>${dollars(r.net)}</td></tr>`,
        )
        .join("")}</tbody></table></div>
      ${p.applied.map((r) => `<p>${dollars(r.cents)} of earlier credit used on ${fmt(r.invoice_number)}</p>`).join("")}`,
          )
          .join("")
      : "No charges or payments yet.";
  } catch (e) {
    el.textContent = "Could not load account activity.";
  }
}

function settlementLabel(value) {
  return (
    {
      settled: "Paid",
      partial: "Partially paid",
      unpaid: "Unpaid",
      unbilled: "Awaiting invoice",
      draft: "Draft",
      pending: "Needs review",
      waived: "Waived",
      excluded: "Excluded",
    }[value] || "Check visit"
  );
}
function reviewReason(item) {
  if (item.status === "approved") return "Approved";
  if (item.status === "excluded") return "Excluded";
  if (item.status === "ready_for_approval") return "Ready";
  const reason = {
    needs_person_match: "Match client",
    needs_participants: "Check clients",
    needs_duration: "Check time",
    needs_service_mode: "Visit type",
    needs_account: "Check payer",
    needs_payment_status: "Payment",
    needs_billing_treatment: "Check fee",
  }[item.status];
  if (reason) return reason;
  if (item.status === "needs_rate") return "Check rate";
  if (item.status === "needs_classification") return "Identify visit";
  if (item.status === "needs_billing_party") return "Check payer";
  if (!item.suggested_client) return "Check client";
  if (!item.duration_minutes) return "Check time";
  if (item.rate == null || item.rate === "") return "Check rate";
  return "Check visit";
}

function earningsFollowUp(r) {
  const groups = [
    ["Needs review", r.review],
    ["Awaiting invoice", r.awaiting],
    ["No sent date recorded", r.no_delivery_date],
    ["Still owed", r.outstanding],
  ];
  if (!groups.some(([, rows]) => rows?.length)) return "";
  return `<details class="client-action"><summary>Follow-up for this period</summary>
    ${groups
      .filter(([, rows]) => rows.length)
      .map(
        ([name, rows]) => `<h4>${name} (${rows.length})</h4>
      ${rows
        .map(
          (item) => `<div class="follow-up-row"><span>${fmt(item.day)} · ${fmt(item.name || "Check visit")}
      ${item.invoice_number ? " · " + fmt(item.invoice_number) : ""}
      ${name === "No sent date recorded" ? "" : item.cents != null ? " · " + dollars(item.cents) : ""}
      ${name === "Still owed" ? " · " + invoiceAge({ invoice_date: item.day }) + (item.sent_on ? " · Sent " + fmt(item.sent_on) : "") : ""}</span>
      ${
        item.invoice_id
          ? `<button class="mini" data-follow-invoice="${escapeAttr(item.invoice_id)}">Open invoice</button>`
          : `<button class="mini" data-follow-visit="${escapeAttr(item.candidate_id)}">Open visit</button>`
      }</div>`,
        )
        .join("")}`,
      )
      .join("")}
    </details>`;
}
function bindFollowUp(panel) {
  panel.querySelectorAll("[data-follow-invoice]").forEach(
    (b) =>
      (b.onclick = async () => {
        history.pushState({}, "", "/invoices");
        $("invoiceSearch").value = $("invoiceStatusFilter").value = "";
        await showInvoices();
        await openInvoice(b.dataset.followInvoice);
      }),
  );
  panel.querySelectorAll("[data-follow-visit]").forEach(
    (b) =>
      (b.onclick = () => {
        history.pushState({}, "", "/review");
        openSessionRowInReview(b.dataset.followVisit);
      }),
  );
}
