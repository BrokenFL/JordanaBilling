// The default view is one year-to-date summary. Comparison is optional.
const billingFeatures = window.__JORDANA_FEATURES__ || {};
const featureOn = (name) => billingFeatures[name] !== false;
let earningsSequence = 0;
const dollars = (cents) =>
  cents == null
    ? "—"
    : new Intl.NumberFormat("en-US", {
        currency: "USD",
        style: "currency",
      }).format(cents / 100);

function earningsRange(mode, value, today) {
  const year = Number(value.slice(0, 4));
  const pad = (n) => String(n).padStart(2, "0");
  const last = (y, m) => new Date(Date.UTC(y, m, 0)).getUTCDate();
  if (mode === "month") return [value + "-01", value + "-" + last(year, Number(value.slice(5)))];
  if (mode === "quarter") {
    const end = Number(value.slice(-1)) * 3;
    return [year + "-" + pad(end - 2) + "-01", year + "-" + pad(end) + "-" + last(year, end)];
  }
  if (mode === "ytd") {
    const month = Number(today.slice(5, 7));
    return [
      year + "-01-01",
      year + "-" + pad(month) + "-" + pad(Math.min(Number(today.slice(-2)), last(year, month))),
    ];
  }
  return [year + "-01-01", year + "-12-31"];
}

async function showEarnings() {
  if (!featureOn("earnings")) return;
  const panel = $("earningsPanel");
  panel.hidden = false;
  if (panel.childElementCount && panel.dataset.asOf === easternToday()) {
    if (!panel.refresh) return;
    const month = state.financialSummary.month;
    if (
      $("incomeMode").value === "month" &&
      month &&
      [...$("incomePeriod").options].some((o) => o.value === month)
    )
      $("incomePeriod").value = month;
    return panel.refresh();
  }
  const today = easternToday(),
    year = Number(today.slice(0, 4));
  panel.dataset.asOf = today;
  panel.innerHTML = `<div class="income-tools">
    <label class="field">Period<select id="incomeMode"><option value="ytd">Year to date</option>
      <option value="month">Month</option><option value="quarter">Quarter</option>
      <option value="year">Full year</option><option value="range">Custom dates</option></select></label>
    <label class="field" id="incomeFor">Show<select id="incomePeriod"></select></label>
    <label class="field" id="incomeVs">Compare with<select id="incomeCompare"></select></label>
    <label class="field" id="incomeFromLabel" hidden>From<input type="date" id="incomeFrom" value="${today.slice(0, 4)}-01-01"></label>
    <label class="field" id="incomeToLabel" hidden>Through<input type="date" id="incomeTo" value="${today}"></label>
    </div><div id="incomeResults" aria-live="polite"></div>`;
  const mode = $("incomeMode"),
    period = $("incomePeriod"),
    compare = $("incomeCompare");
  let months = [];
  try {
    months = (await api("/api/service-months")).months || [];
  } catch (_) {}
  const earliest = Math.min(
    year - 4,
    ...months.map((m) => Number(m.slice(0, 4))).filter((y) => y > 1900 && y <= year),
  );
  const changeMode = () => {
    const range = mode.value === "range";
    $("incomeFromLabel").hidden = $("incomeToLabel").hidden = !range;
    $("incomeFor").hidden = $("incomeVs").hidden = range;
    period.replaceChildren();
    const add = (v, s) => period.add(new Option(s, v));
    for (let y = mode.value === "year" ? year - 1 : year; y >= earliest; y--) {
      if (mode.value === "month") {
        for (let m = 12; m > 0; m--) {
          const key = y + "-" + String(m).padStart(2, "0");
          if (key <= today.slice(0, 7)) add(key, monthLabelFromYearMonth(key));
        }
      } else if (mode.value === "quarter") {
        for (let q = 4; q > 0; q--)
          if (y < year || q <= Math.ceil(Number(today.slice(5, 7)) / 3)) add(y + "Q" + q, "Q" + q + " " + y);
      } else add(String(y), String(y));
    }
    if (mode.value === "month" && [...period.options].some((o) => o.value === state.financialSummary.month))
      period.value = state.financialSummary.month;
    compare.replaceChildren(new Option("No comparison", ""));
    for (const opt of period.options) compare.add(new Option(opt.text, opt.value));
    if (mode.value === "month") rememberBillingMonth(period.value);
    return panel.refresh();
  };
  const metrics = [
    ["earned", "Earned"],
    ["collected", "Collected"],
    ["owed", "Still owed"],
    ["count", "Visits"],
    ["average", "Average fee"],
  ];
  const amount = (k, v) => (k === "count" ? String(v) : dollars(v));
  const delta = (k, a, b) => {
    if (a == null || b == null) return "—";
    const d = a - b;
    return (
      (d > 0 ? "+" : "") +
      amount(k, d) +
      (b > 0 && d ? " (" + (d > 0 ? "+" : "") + ((100 * d) / b).toFixed(1) + "%)" : "")
    );
  };
  panel.refresh = async () => {
    const seq = ++earningsSequence,
      output = $("incomeResults");
    const custom = mode.value === "range";
    for (const opt of compare.options) opt.disabled = opt.value === period.value;
    if (compare.value === period.value) compare.value = "";
    const primary = custom
      ? [$("incomeFrom").value, $("incomeTo").value]
      : earningsRange(mode.value, period.value, today);
    const other = compare.value && !custom ? earningsRange(mode.value, compare.value, today) : null;
    if (!primary[0] || !primary[1] || primary[0] > primary[1]) {
      output.textContent = "Choose a valid date range.";
      return;
    }
    const load = ([start, end]) => api("/api/earnings?" + new URLSearchParams({ start, end }));
    output.textContent = "Calculating…";
    try {
      const [a, prior] = await Promise.all([load(primary), other ? load(other) : null]);
      if (seq !== earningsSequence) return;
      const b = prior?.has_data ? prior : null;
      const label = (d) =>
        new Date(d + "T12:00:00").toLocaleDateString("en-US", {
          month: "short",
          day: "numeric",
          year: "numeric",
        });
      const span = (r) => label(r.start) + " – " + label(r.end);
      const header = custom ? "Selected period" : period.selectedOptions[0].text;
      const second = b ? compare.selectedOptions[0].text : "";
      const sections = { earned: 0, collected: 1, owed: 2, count: 0, average: 0 };
      const renderLine = ([key, name]) =>
        `<tr><th scope="row"><button class="income-link" data-metric="${sections[key]}" title="View supporting records">${name}</button></th><td>${amount(key, a[key])}</td>${b ? `<td>${amount(key, b[key])}</td><td>${a.has_data ? delta(key, a[key], b[key]) : "—"}</td>` : ""}</tr>`;
      output.innerHTML = `<p class="help">${span(a)}${b ? " compared with " + span(b) : ""}</p>
        ${prior && !b ? '<p class="income-alert">No records for the comparison period yet.</p>' : ""}
        ${!a.has_data ? '<p class="income-alert">No approved charges or payments for this period yet.</p>' : ""}
        <div class="table-scroll-wrap"><table class="review-table income-table"><thead><tr><th>Summary</th><th>${header}</th>
        ${b ? `<th>${second}</th><th>Change</th>` : ""}</tr></thead><tbody>${metrics.map(renderLine).join("")}</tbody></table></div>
        <p class="help">Earned uses approved charges by visit date. Collected uses payment dates. Still owed is the current open balance on finalized bills for those visits. Visits and average fee exclude cancellations.</p>
        ${[a, b]
          .filter(Boolean)
          .map(
            (
              r,
            ) => `${r.pending ? `<p class="income-alert">${b ? span(r) + " · " : ""}${r.pending} visit${r.pending === 1 ? " needs" : "s need"} review. Totals may change.</p>` : ""}
          ${r.unbilled ? `<p class="income-alert">${b ? span(r) + " · " : ""}${dollars(r.unbilled)} awaiting an invoice. Excluded from Still owed.</p>` : ""}`,
          )
          .join("")}
        ${a.credit ? `<p>Credit available now across all periods &nbsp; <strong>${dollars(a.credit)}</strong></p>` : ""}
        <div class="income-tools"><button id="incomeDetailsBtn">View details</button><button id="incomeExport">Download summary</button></div>
        <div id="incomeDetailRows" hidden></div>
        ${earningsFollowUp(a)}`;
      bindFollowUp(output);
      const displayDetails = (only = null) => {
        const target = $("incomeDetailRows");
        target.hidden = false;
        $("incomeDetailsBtn").textContent = "Hide details";
        target.innerHTML = [a, b]
          .filter(Boolean)
          .map((r) => {
            const methods = {};
            r.receipts.forEach((p) => (methods[p.method] = (methods[p.method] || 0) + p.cents));
            return `<h3>${span(r)}</h3>${[
              ["Approved charges", r.visits],
              ["Payments received", r.receipts],
              ["Open invoices", r.outstanding],
              ["Awaiting an invoice", r.awaiting],
            ]
              .map(([title, rows], index) =>
                only !== null && only !== index
                  ? ""
                  : !rows.length
                    ? `<p>${title} · No records</p>`
                    : `<h4>${title}</h4>
          ${
            title === "Payments received"
              ? `<p>${Object.entries(methods)
                  .map(([k, v]) => escapeHtml(paymentMethodLabel(k)) + " " + dollars(v))
                  .join(" · ")}</p>`
              : ""
          }
          <table class="review-table"><tbody>${rows.map((v) => `<tr><td>${escapeHtml(v.day || "")}</td><td>${fmt(v.name)}</td><td>${fmt(v.invoice_number || v.payer || paymentMethodLabel(v.method))}</td><td>${dollars(v.cents)}</td></tr>`).join("")}</tbody></table>`,
              )
              .join("")}`;
          })
          .join("");
      };
      $("incomeDetailsBtn").onclick = () => {
        if ($("incomeDetailRows").hidden) return displayDetails();
        $("incomeDetailRows").hidden = true;
        $("incomeDetailsBtn").textContent = "View details";
      };
      output.querySelectorAll("[data-metric]").forEach(
        (btn) =>
          (btn.onclick = () => {
            displayDetails(Number(btn.dataset.metric));
            $("incomeDetailsBtn").scrollIntoView({ block: "nearest" });
            $("incomeDetailRows").scrollIntoView({ block: "nearest" });
          }),
      );
      $("incomeExport").onclick = () => {
        const rows = [
          ["Period", span(a), ...(b ? [span(b), "Change"] : [])],
          ...metrics.map(([k, name]) => [
            name,
            amount(k, a[k]),
            ...(b ? [amount(k, b[k]), a.has_data ? delta(k, a[k], b[k]) : "—"] : []),
          ]),
          ["Visits needing review", a.pending, ...(b ? [b.pending] : [])],
          ["Awaiting invoice", dollars(a.unbilled), ...(b ? [dollars(b.unbilled)] : [])],
          ["Credit now (all periods)", dollars(a.credit)],
        ];
        const csv = rows
          .map((row) => row.map((v) => '"' + String(v).replaceAll('"', '""') + '"').join(","))
          .join("\r\n");
        const el = document.createElement("a");
        el.href = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
        el.download = "Earnings-" + a.start + "-" + a.end + ".csv";
        el.click();
        setTimeout(() => URL.revokeObjectURL(el.href), 1000);
      };
    } catch (error) {
      if (seq === earningsSequence) output.textContent = "Could not load earnings. Please check the period.";
    }
  };
  mode.onchange = changeMode;
  period.onchange = () => {
    if (mode.value === "month") rememberBillingMonth(period.value);
    panel.refresh();
  };
  compare.onchange = $("incomeFrom").onchange = $("incomeTo").onchange = panel.refresh;
  await changeMode();
}
