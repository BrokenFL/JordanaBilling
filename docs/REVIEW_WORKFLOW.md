# Review Workflow

Calendar and Google Sheet rows are source evidence. Review decisions live in SQLite. Normal review never edits or deletes raw calendar snapshots.

## Routine Review

The visible workflow is:

1. Participants
2. Bill To
3. Duration
4. Session type
5. derived time category
6. Rate
7. Payment Handling
8. Approve

Routine review does not expose backend Client / Family Account fields, account codes, household labels, or membership roles.

Calendar-presence, identity, and duplicate-billing warnings are reversible
queue warnings. They never silently change approval, billability, payment, or
the raw calendar evidence. When later positive calendar evidence resolves a
presence warning, the warning closes automatically.

A legacy suppression recovery can return a post-session-evidenced appointment
to the normal queue, but it never approves it, creates an invoice line, or
overwrites its raw evidence. A duration/end-time conflict remains a warning,
not a chosen billable session.

## Participants

Participants are permanent people connected to the session as attendees.

Parser-proposed names may appear before saving, but display alone does not create a person. **Save Client(s)** is the confirmation boundary.

- Exact unique active-person matches may be linked.
- A new person requires confirmed first and last names.
- Incomplete or ambiguous names remain reviewable text.
- Person codes are created only after complete names are confirmed.
- Saving an empty participant list intentionally clears attendance.
- **Send to Review** and saved client confirmations take precedence over automatic non-client title classification for past appointments with calendar evidence. Billing still requires approval.
- Exactly one confirmed participant may create or update an approved calendar alias.
- Multi-person titles never create one combined person or alias.

### Unresolved-Client Refresh Behavior

When a session has an unknown or unresolved client, the system shows safe
fallback defaults (e.g., Standard 60 duration) until the client identity is
confirmed. This is expected workflow behavior, not a parser defect:

1. An unknown/unresolved client appears with a safe fallback.
2. The user confirms and saves the client identity via **Save Client(s)**.
3. After a manual refresh, the system recognizes the confirmed client.
4. The correct session duration, time category, and related defaults are
   then applied.

A future UX improvement may automatically reparse/refresh the session
immediately after client confirmation so the user does not need a manual
refresh. This improvement is not yet implemented.

## Bill To

Bill To is the person or organization responsible for receiving and paying the invoice. Bill To does not have to be a participant.

An existing deliberate session payer is preserved. Valid relationship defaults may be suggested for unapproved sessions, but ambiguous payer choices remain unresolved. Automatic matching never creates a billing party, and approved sessions are never silently reassigned.

### Organization Bill To Eligibility

Bill to offers Self pay for a single confirmed participant and a button for each active saved payer covering every confirmed participant. A saved payer uses the exact relationship and billing party IDs. Self pay detaches the visit from the relationship and leaves the saved choice available. Payment Handling and payment method remain separate.

`refresh_candidate_suggestions` auto-assigns the relationship default account/billing-party to a session only when:
- the session has no account_id and no billing_party_id, and
- the session is not approved, and
- exactly one active relationship covers all confirmed participants.

Deliberate session-specific Bill To, approved session Bill To, and finalized invoice snapshots are never overwritten. Unrelated organizations are never offered.

### Invoice Delivery Contact

The billing relationship editor has two visibly separate sections:

1. **Save invoices under** — filing owner only (payer, organization, covered clients, or an explicitly selected active person from the people directory).
2. **Billing delivery** — Send invoice to, with existing-person search, Add invoice contact form, preferred delivery method, and delivery email/phone/address fields.

The delivery contact is separate from Bill To, payer, Participants, covered clients, and filing owner.

- **Filing owner search**: The "Find existing person" button in Save invoices under searches the full active people directory via `/api/people?q=...`. Selecting a person stores `default_filing_owner_kind='person'` and `default_filing_owner_record_id=<person_id>` only. It does not alter payer identity, Bill To, invoice delivery, covered clients, or Participants.
- **Filing person creation**: The "Add filing person" form reuses the existing create-person duplicate safeguard, then stores the new active person as the relationship filing owner only.
- **Existing delivery person search**: The "Find existing person" button in Billing delivery searches the full active people directory via `/api/people?q=...`. Unrelated people are allowed here because this is delivery-contact selection, not payer selection. Selecting a person stores `delivery_contact_person_id` and does not alter payer identity, Bill To, filing owner, covered clients, or Participants.
- **New contact creation**: The "Add invoice contact" form includes first name, last name, display name, email, phone, and address fields (line 1, line 2, city, state, postal code). The existing `create_person` duplicate safeguard (case-insensitive display-name match) is reused. Save is transactional with the rest of the relationship update.
- **Organization payer**: The delivery contact person is linked via `delivery_contact_person_id` (canonical) and `person_id` (historical). The contact does not become a covered client, participant, payer, or Bill To.
- **Person payer**: The delivery contact person is linked via `delivery_contact_person_id`. The payer's `person_id` is preserved. The contact's delivery details (name, email, phone, address) are stored on the billing-party record.
- Delivery method, email, phone, and address persist on the billing party and are shown when the relationship is reopened.
- Future draft invoices inherit the delivery contact and delivery method from the billing party.
- Finalized invoices remain immutable; changing the relationship delivery contact affects future/unresolved drafts only.

### Saved payer choices

Bill To shows Self pay for a single confirmed client. Saved payers are grouped
by identity. A saved setup for the current visit is preserved. Otherwise an
exact match to the confirmed participants takes priority. Where two eligible
setups remain ambiguous, choose the correct setup before switching.

Select a payer and choose **This session only** to make a one-time change.
Choose **This and future sessions** to make that payer the usual choice for
the exact same client or group. Self pay works the same way. Cancel leaves
the selection alone. The default applies when later visits open for review,
including visits already in the queue. Earlier visits, explicit payer choices,
saved session drafts, approved visits, invoices and payments stay unchanged.
Jordana still reviews and approves each visit.

## Session Details

Use **Save Session** below the fields to keep changes before approval.
Choose **Approve Session** separately. To set up client codes, go to
**Clients → Client Details → Invoice service codes**. Enter the codes for
the lengths that apply. Use **Add another length** for other minute values.
Adding a mapping replaces the single Test.48 default. Service codes are
optional. A length with no matching code uses standard billing. In Review,
clear a suggested code to print the usual session type and duration for
just that visit. The client's saved defaults stay in place. Custom sessions
continue to use their separate custom fields.


The active duration choices are 30, 60, 90, 120, and Custom. Custom requires actual minutes.

The active billing session types are:

1. Psychotherapy Session
2. Psychotherapy Session / House Call
3. Psychotherapy Session / Weekend
4. Psychotherapy Session / Evening
5. Custom

Office, Phone, and FaceTime are source appointment methods, not selectable billing session types.

Time category is derived from the authoritative calendar date and start time as `standard`, `evening`, or `weekend`. It is not a normal editable field. Weekend overrides evening.

## Rate

A confirmed rate change must choose one scope:

- this session only
- future sessions for one person
- future joint sessions for the exact participant combination

Rate priority is:

1. session-specific approved override
2. exact participant-combination exception
3. person exception
4. billing-relationship exception
5. global or default rule

Approval permanently stores the charged rate. Later rate changes do not rewrite approved sessions.

## Payment Handling

The visible choices are:

- **Invoice billing** — after approval, the session is eligible for monthly draft invoice staging
- **Paid at session** — approval requires the received amount, payment date, and supported method; approval idempotently creates or validates one posted payment and allocation, stages the session charge, and applies the payment to the invoice line

Payment Handling is separate from appointment status and cancelled or no-show billing treatment.
For completed sessions, the hidden cancellation-billing field is treated as
`billable` during save and approval, so a fully completed Paid at session
review can approve normally. If the paid-at-session detail form has already
been saved and collapsed, approval reuses the stored amount, date, method,
reference, and administrative note instead of submitting blank payment fields.

After a paid-at-session approval, reopening or reloading the approved session
shows the stored paid-at-session state from the payment ledger, including the
posted amount, date, method, active allocation total, and reference/admin fields
when present. The review UI does not recreate payments for display; repeated
approval validates or repairs the existing provenance-linked payment/allocation
instead of creating duplicates.

The legacy paid-at-session backfill analyzer remains dry-run only. Historical backfill apply is not implemented.

## Cancelled And No-Show Sessions

Cancelled and no-show appointments remain preserved and reviewable. They require a separate billing-treatment decision:

- `billable`
- `not_billable`
- `waived`
- `unresolved`

Late cancellation supports an additional `bill_full_fee` and `custom_fee` treatment.
Candidate-only late cancellations remain visible in Review while awaiting that
decision. Every row in Sessions has a **Review** button, regardless of status,
classification, or whether an editable session exists. Opening shows that same
record without approving it or clearing an exclusion. Excluded records can be
deliberately returned to Review, including candidate-only records; approved
records use the guarded **Edit Session** action. Their saved values are visible
in a disabled form until the explicit recovery action succeeds. Finalized
invoice and payment protections still apply. **Send to Review** also remains
available for pending candidate-only records, including `needs_billing_treatment`.
Review preparation and sync also recover previously stranded, recognizable
late-cancellation titles from preserved post-end calendar evidence, including a
trailing `charge`. Recovery creates at most one pending session, preserves raw
evidence, and skips existing sessions and approved or excluded decisions.
Attendance Outcome and Cancellation Billing are visible in the main Session
Details grid. Choosing `bill_full_fee` restores the preserved scheduled session
rate; choosing `custom_fee` requires a positive entered amount; choosing `waived`
sets the charge to `$0.00`.

When billing treatment is `waived`, the approved rate is `$0.00` and the waiver persists through save, reload, approval, invoice staging, and finalization as an explicit `Fee Waived` line. A `not_billable` cancellation remains preserved but does not stage to an invoice. The rate card suggestion may still show the standard fee informationally, but it never replaces the saved zero. Zero rates for ordinary billable sessions, full-fee cancellations, or custom-fee cancellations remain invalid.

Calendar start time is authoritative. Parsed title time remains evidence and may create a warning.

## Section-Level Saves

The focused overlay uses independent actions:

- **Save Client(s)**
- **Save Bill To**
- **Save Session Draft**
- **Approve Session**

No section save approves a session.

A candidate-only record may not have a session yet. The first valid section save promotes it into exactly one session. Later saves and approval reuse that same candidate-to-session link.

After a successful save, dependent payer, rate, unresolved-field, checklist, and readiness suggestions refresh while unrelated unsaved browser fields are preserved.

On failure, the overlay stays open, the action re-enables, a sanitized error is shown, and stale browser state is not presented as saved.

See `docs/SECTION_LEVEL_SAVES.md` for the complete contract.

## Approval

Approval validates participants, Bill To, duration, one of the five session types, derived time category, actual charged rate, Payment Handling, and any required cancelled/no-show or paid-at-session details.

### Future-Appointment Gating

Future appointments may be opened and reviewed. Jordana may confirm Participants, Bill To, duration, session type, time category, rate, and payment status. The Approve action remains disabled until the event end time has passed. The backend enforces the same rule even if the frontend is bypassed.

- The actual event end timestamp in the configured Eastern timezone is used, not only the calendar date.
- The UI shows a message such as: `This appointment is scheduled for July 1 at 3:00 PM. It can be approved after the session ends.`
- Once the end time passes, the item becomes approvable without recreating it.
- Already-approved future sessions from prior versions are preserved with their audit history.

During submission, the approval action is disabled.

For invoice billing:

1. approval commits first
2. monthly invoice staging is attempted
3. a staging warning never rolls back approval
4. the warning is shown separately

For paid at session:

1. approval commits the session and financial action transactionally
2. one payment and allocation are created or validated idempotently
3. staging links the allocation to the charge on the draft
4. **Print Paid Invoice** finalizes just this visit. **Print Receipt** opens the payment receipt.

After success, stale state clears, the overlay closes, the item refreshes or is removed, focus is restored, and confirmation appears. On genuine failure, the overlay remains open and controls re-enable.

## Return To Review For Approved Sessions

Approved sessions remain protected from casual edits. When an approved session
was approved with the wrong Participants, Bill To, Billing Relationship,
duration, session type, rate, payment status, or other review value, the
approved-session history views expose a guarded **Return to Review** action.
The visible button label is **Edit Session** because the user intent is to fix
that appointment; internally it uses the same return-to-review transition.

This is not a destructive unapprove shortcut. For an eligible unfinalized,
unsettled session, it records a system audit entry and moves only the selected
session back to `needs_review` without requiring a typed correction reason. The
current Participants, Bill To, Billing Relationship, duration, session type,
time category, approved rate, and payment status remain stored as the starting
point for correction. Jordana must review and approve the session again before
it can be billed.

Eligibility is intentionally narrow:

- A finalized invoice containing the session blocks Edit Session / Return to Review.
- A posted payment transaction tied directly to the session blocks it.
- Any payment allocation tied to the session blocks it.
- Any payment allocation tied to an invoice containing the session blocks it.
- Any finalized receipt tied to the session or related payment blocks it.
- A payment-status label alone does not block it. For example, a stored
  `paid_at_session` selection with no actual payment, allocation, or receipt can
  still be returned for correction.

An unpaid **Correction Draft** has one explicit exception. Its original invoice
remains finalized and immutable while the replacement is being prepared. From
that linked replacement draft only, **Edit Session** can return a line's source
session to Review after verifying the draft, original finalized invoice, and
session relationship, and confirming that no payment, allocation, or receipt
history exists. The replacement line stays in place while the session is under
review, so replacement finalization remains blocked until the session is either
reapproved (which refreshes that same replacement line) or marked nonbillable
(which removes only that replacement line). This never changes the original
invoice, stored PDF, number, or snapshots.

If the session exists only on a draft invoice, Edit Session / Return to Review removes that
session's draft line, recalculates that draft, and increments the draft
revision as part of the same transaction. Finalized invoices, payment history,
receipt history, other sessions, and unrelated Billing Relationships are not
changed. If any eligibility check fails, no partial state changes are made and
the UI reports the specific protected-history reason in sanitized language.

## Duplicate Resolution

The preferred action is **Confirm Duplicate & Next**.

Success persists the decision, closes the overlay, clears stale state, refreshes or removes the item, and opens the next unresolved item when supported. Failure keeps the overlay open and shows a sanitized error.

## Billing Relationships

Use **Add payer** from a client record or a visit with confirmed clients. Choose who receives the invoice, then review the recipient and covered clients together before saving. A new relationship started from a visit also selects the payer for that visit.

In the standalone directory, choose the payer, select covered clients and review the result. Changing payer type clears manual covered-client selections. Unresolved names never create new people.

Saving persists transactionally to SQLite. Approved sessions are never silently rewritten. Deactivation preserves history; permanent deletion is not implemented.

Closing, saving, deleting, archiving, or updating nested Clients and Billing
Relationships editors preserves the active main tab. Normal in-app actions
return to Clients or Billing Relationships rather than defaulting to Review;
Review opens only when Jordana explicitly chooses Review or uses a review-return
link.

### Responsive Panels

On screens at or below 1800px, the Billing Relationship editor, organization record, invoice editor, and payment workspace become fixed bounded sheets with opaque backgrounds, a shared dimmed backdrop (`#workspaceBackdrop`), body scroll locking, background inert/aria-hidden, focus restoration, internal scrolling, and Close buttons. The underlying page is not interactive while a sheet is open. At or below 760px, sheets expand to near-full-width with safe viewport margins. See [Billing Relationships](CLIENTS_AND_ACCOUNTS.md#responsive-panel-behavior) for details.

## Candidate Identity And Repair

Candidate identity resolution uses exact event ID, exact fingerprint, then conservative exact structural matching. Ambiguous identity remains in review. Raw snapshots and existing identity evidence are preserved.

### Calendar Event Revision Handling

The same appointment may be edited in Apple Calendar and arrive later with a changed title. The system uses the stable calendar event identifier to recognize revisions of the same event.

- Every raw snapshot is preserved for audit history.
- The newest valid snapshot becomes the current source evidence for the unresolved review candidate.
- Two revisions of the same event do not create two active operational sessions.
- Approved sessions are not silently overwritten.
- If an already-approved session's source event later changes, a visible source-change warning review item is created instead of rewriting approved values.
- Event absence from one capture window alone does not prove deletion/cancellation.
- Routine absence never creates a calendar-presence warning: future-only rows
  remain raw scheduling evidence, and post-session rows persist for Review when
  they later age out of the rolling capture window.
- The logic is additive, idempotent, and reversible.

### Ambiguous Title Review Routing

Ambiguous but recognizable calendar titles (e.g. `Leah Grossman 630 38`, `Sage Burkhead 4 zoom`, `Fred 60`) are routed to the Review Queue with safe participant guesses.

- The parser extracts a leading person name as a participant guess where confidence is high.
- Calendar event start/end timestamps remain authoritative; title time tokens are hints only.
- Unknown or conflicting trailing text is preserved as administrative review context (not clinical interpretation).
- Any unresolved, conflicting, or extra token routes the item into the Review Queue.
- No silent auto-approval occurs.
- No duplicate operational session is created.

Duplicate repair supports a sanitized dry-run, explicit apply, verified backup, idempotent application, and guarded reversal. Approved, invoiced, paid, audited, and raw-evidence records are protected. Reversal is refused after later edits make it unsafe.

After **Confirm Client(s)** saves a previously unresolved client, the review
screen refreshes the current candidate suggestions from the saved participants,
billing party, rate rules, and shorthand evidence. Jordana should still inspect
the refreshed duration, time category, service mode, billing treatment, and rate
before approval; the app must not silently approve the row.

Raw snapshot replay recovery is available in the app from the `Month End → Advanced calendar recovery`
screen and in the CLI through `calendar-reconcile`. The app requires a month
selection and a dry-run review before `Apply Safe Recovery` is enabled. Dry-run
reports missing sessions, extra sessions, possible duplicates, newer edited
event versions, excluded/non-client items affecting billing, and approved
records that require manual review. Apply mode creates and verifies a SQLite
backup, replays preserved raw snapshots without duplicating evidence, refreshes
pending records to the newest event version, and excludes pending sessions whose
latest evidence is no longer a client session. Approved sessions remain frozen;
later source changes create review warnings instead of changing approved
session values.

For the June 2026 recovery after installation, Jordana should open
`Month End → Advanced calendar recovery`, select `June 2026`, run `Dry Run`, review every bucket, then
click `Apply Safe Recovery` only if the summary is understood. Apply mode shows
`Safe Recovery Summary` plus a verified backup path. Missing recovered sessions
then appear in `Review Queue` as pending review rows and in `Sessions` when the
date filter includes June, for example `All dates` or `Previous month`.
Unresolved recovered rows and excluded/non-client rows do not appear in Client
Sessions reports, Session Log, Client Summary, or invoice staging until Jordana
resolves and approves them.

## Review Queue And Sessions

The Review Queue inspector bottom bar offers only `Approve` and `Exclude`.
Both actions disable while pending, close the overlay on success, clear the
selected record, refresh the queue, and show a small confirmation. Exclude means
the record is not a client session and must not appear in billing, invoices, or
Client Sessions reports.

The Review Queue offers Needs Review, Approved, and Excluded filters. Needs Review excludes approved and excluded records.

Use **Sessions → Add Session** for an appointment missing from the calendar.
Enter the date, start time in Eastern time, and duration. **Save and Open Review**
adds the session to the Review Queue and opens it for confirmation. Both screens
label the record **Manually entered**. Invoice eligibility starts with the same
explicit approval required for calendar sessions.

In the Sessions ledger, **Send to Review** promotes eligible unclassified
records. **Return to Review** reopens excluded sessions and approved sessions
that are eligible to be edited. Work on sessions already in Review from the
Review Queue. Use **Archive selected** to move rows from Current to Archived
and **Restore selected** to bring them back.

## Safety

All browser-visible errors are sanitized. User-controlled HTML is escaped. Write routes require the local write token and correct content type.

The UI must not expose SQL, stack traces, filesystem paths, credentials, API keys, or private internal diagnostics.

## Shared Overlay Manager

The review overlay, duplicate confirmation, restore candidate, and billing relationship wizard use a shared overlay lifecycle manager at `app/jordana_invoice/static/js/overlay_manager.js`. The manager coordinates focus capture/restoration, ARIA state, body scroll lock, keydown binding, and pending-state button disabling. Each workflow owns its own state object (`approvalState`, `duplicateState`, `restoreState`, `billingWizardState`) with `submitting` and `candidateId` fields. See `docs/UI_SPEC.md` for the full overlay manager specification.

## Related Documents

- `docs/UI_SPEC.md`
- `docs/SECTION_LEVEL_SAVES.md`
- `docs/CLIENTS_AND_ACCOUNTS.md`
- `docs/ALIAS_LEARNING.md`
- `docs/RATE_RULES.md`
- `docs/INVOICE_LIFECYCLE.md`
- `docs/SCHEMA_AUDIT.md`

## Test.36 historical Review rules

Normal Review uses post-end past-calendar evidence for every payload version.
Legacy future-only derived records remain preserved but inactive. A later
historical capture covering an unapproved event can retire an obsolete entry;
aging out of the rolling window cannot. Late cancellations stay eligible.
Manual exclusions override import parsing and survive repeated syncs.
Saved participants and approved aliases feed readiness after import.

Migration `025_historical_review` adds only `calendar_review_state` on candidates.
The authenticated Review reconciliation and sync paths populate it, including
no-new-row upgrades. Eligibility changes are audited, reversible from later
evidence, and never edit raw snapshots or protected financial records.
Missing/partial capture proof is handled conservatively: legacy batches use
their observed event span, and explicit date-picker batches cannot remove
observations beyond their demonstrated boundary coverage.

### Prepared Test.37: Zoom and unresolved historical appointments

Zoom is a distinct appointment method, equivalent to the other ordinary remote
methods for billing-type/rate matching. `Alex Example 1130 zoom` proposes the
calendar's actual start, 60 minutes, and Zoom. Explicit supported lengths win.

Default Review also includes historical candidate-only records with a leading
person-like name and valid title-time token even when other trailing text is
unresolved. This is a review-routing hint, never an approval or permanent person
creation. Obvious personal/admin reminders remain outside this route. Sessions
remains the broader ledger; its visibility does not imply approval or billing.

The combined session/candidate list is sorted and paginated together, so an
unresolved appointment is not lost after page one. Sync repairs previously
imported candidate-only Zoom entries, including when there are no new raw rows.
Approved/excluded records, manual exclusions and existing saved sessions are
preserved. Tests start from raw evidence and cover candidates without sessions.
