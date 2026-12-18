# Jordana Billing v0.1.0-test.49

Controlled beta, package version `0.1.0.post49`.

## What’s new

- **Review** opens with a shorter status display. **Save Session** is back in Session Details. Approval is still a separate step.
- **Bill To** lists each saved payer once. Choose **This session only** for an exception or **This and future sessions** to set the usual payer for the same client or group. Self pay works the same way. Earlier bills stay unchanged.
- **Clients** lets you save optional service codes by session length. A matching code replaces both the session type and minutes on invoices and receipts. Clear it for one visit to use standard billing.
- **Payments** shows Billed, Received and Outstanding for the selected service month. Payments and credits count toward the bills they cover, even when paid later.
- **Earnings & Reports** shows Earned, Still Owed and Total Sessions for the selected period. Still Owed includes unpaid approved visits and shows how much is in drafts.
- **Draft invoices** save changes automatically. The footer has Add Sessions, Print Exact PDF and Review and Finalize. Print several drafts together from the invoice list.

Save any open work, then choose **Check for Updates → Update and restart**.

# Jordana Billing v0.1.0-test.48

Controlled beta, package version `0.1.0.post48`.

## What’s new

- Review still opens first. In **Earnings & Reports**, see year-to-date totals, compare two months or years, and open the visits and payments behind each number.
- **Bill to** remembers saved payers. Choose Self pay or a saved payer for each visit.
- In **Clients**, an optional invoice service code replaces the standard wording for future individual visits. You can change it for one visit in Review.
- Invoices and receipts show **Total Due**, **Amount Paid**, the balance and any credit for future visits. **Print Updated Layout** uses the original saved details.
- Find an invoice by number, client or payer. Mark it sent after you deliver it. Payments separates money received from credit applied.
- To combine duplicate clients, open the duplicate, select **Merge duplicate clients** and check the record to keep. A merge has no one-click undo.
- Calendar recovery is now in **Settings → Support and recovery**.

Use **Check for Updates → Update and restart** in the installed app.

# Jordana Billing v0.1.0-test.47

Controlled beta, package version `0.1.0.post47`.

## What’s new

- Open **Month End** to review one service month. Start with the items that need attention. You can open a draft or check an appointment directly from the list.
- The separate Reconciliation tab has moved to **Month End → Advanced calendar recovery**. Use it if a visit appears missing or duplicated.
- When a client overpays, enter the full payment and choose **Keep as credit**. If you already recorded the amount due, use **Payments → Record Credit** for only the unrecorded extra. The next invoice for that Bill To shows the credit and applies it when finalized. You can hold it for later.
- After approving a paid visit, choose **Print Paid Invoice** or **Print Receipt**. You can also find the visit under **Payments → Paid**. Other visits stay on their draft.
- Choose the service period from a dropdown in Invoices and Payments.

Use **Check for Updates → Update and restart** in the installed app.

# Jordana Billing v0.1.0-test.46

Controlled beta, package version `0.1.0.post46`.

- Jordana Billing reaches Review faster. The queue prepares the visible page after calendar reconciliation, and the launcher checks for database migrations once.
- Quit can close the app while it is waiting for Google Sheets. A sync that is already saving to SQLite finishes before shutdown.
- Updates show download, verification, and installation progress. The installer prepares the replacement runtime before restarting the app.

Use **Check for Updates → Update and restart**.

# Jordana Billing v0.1.0-test.45

Controlled beta, package version `0.1.0.post45`.

- **Sessions → Add Session** records a past appointment as **Manually entered** and opens it in Review. Confirm the clients, Bill To, and actual charge before approving it for invoicing.
- **Sessions** shows one centered action when available. **Send to Review** opens an eligible unclassified appointment. **Return to Review** reopens an eligible excluded or approved session. Work on sessions already in Review from the Review Queue.
- Review keeps the open session selected after the queue refreshes. A saved client confirmation or explicit **Send to Review** takes precedence over automatic title classification for appointments with past calendar evidence.
- **Record Payment** uses the date, amount, and method entered on the invoice form. Its default date follows Eastern time.

After the update is offered, use **Check for Updates → Update and restart**. The installer preserves the existing database and configuration.

# Jordana Billing v0.1.0-test.44

Controlled-beta PDF reliability fix, package version `0.1.0.post44`.

## Changes

- Fixes PDF previews and invoice finalization failing after an in-app update
  with an unexpected error, despite passing invoice-readiness checks.
- The server starts from a persistent Application Support folder, so replacing
  the previous app or ejecting the installer cannot invalidate its working
  directory. The update worker and installer also use a stable job folder.
- The failure was reproduced at the PDF library's first import after deleting
  the inherited folder. Focused regressions render a real PDF after that folder
  is removed. Invoice values, numbering rules, and finalized history are intact.

## Install and recover

If PDF generation is currently failing, use **Quit** in the app and reopen
Jordana Billing from Applications. Then choose **Check for Updates → Update and
restart** once Test.44 is offered. Reopen the existing draft and finalize it;
no session re-entry, database replacement, or new Shortcut is required.

The verified update is delivered through the built-in updater.

# Jordana Billing v0.1.0-test.43

Controlled-beta update, package version `0.1.0.post43`. Delivery uses
**Check for Updates → Update and restart** after verified promotion.

## Changes

- Every **Sessions** row has a **Review** button, including excluded, approved,
  candidate-only, and older statuses. Opening preserves its saved status.
- Excluded raw records can be explicitly returned to Review even when no
  editable session was previously created. Failed restoration rolls back the
  complete promotion. Approved and financially protected records retain the
  guarded correction workflow.
- Titles such as `Alex Example 3 late cx charge` retain the proposed client and
  time as a late cancellation. Review preparation and sync recover previously
  stranded matching records from preserved post-end evidence, creating one
  pending session without approving a fee or generating an invoice.

## Recover a cancellation charge

Install the update while preserving the existing database and configuration.
Open Review or Sync Calendar, then open the recovered appointment. Confirm the
client and Bill To, keep **Late Cancellation**, choose **Bill full scheduled
fee** or **Custom fee**, verify the amount, and approve. The approved line stages
as a late-cancellation fee in the relevant month's draft invoice. No new
Shortcut, Sheet edit, database replacement, or schema migration is required.

Focused tests cover these changed paths and an isolated-copy recovery check.
Installation on Jordana's Mac remains a device acceptance step.

# Jordana Billing v0.1.0-test.42

Controlled beta update, package version `0.1.0.post42`. Delivery uses the
built-in updater after the published artifact is verified and promoted.

## Changes

- Approved sessions stay in **Session Log**, **Client Sessions**, and **Client
  Summary** even if an older or later calendar parse marks their candidate
  unresolved. Their saved durations and actual charges are used.
- **Reports → Monthly Calendar Comparison** compares a phone Calendar CSV with
  the month's approved sessions. Changed values, missing records, possible
  matches, and duplicates remain explicit for Jordana's manual review.
- Download the original Calendar CSV, Approved Session Log, and Comparison CSV
  directly from the comparison. No comparison data is imported or saved to the
  application database.
- The separate **Jordana Monthly Calendar Export** Shortcut exports every timed
  appointment from all available calendars for a selected Eastern month and
  excludes all-day events. It is supplied as a validated, signed `.shortcut`.
  Calendar notes, locations, and credentials are not exported.

## Install and verify

After promotion, choose **Check for Updates → Update and restart** in Jordana's
installed Mac app. The updater creates a verified database backup and preserves
the existing configuration and records. Regenerate the Session Log from
**Reports** after reopening. The verified DMG also supports manual installation.
Transfer the separate Shortcut to the iPhone, add it, allow the relevant calendars,
and run it for the month to compare. See `MONTHLY_CALENDAR_REVIEW.md` for setup,
monthly use, result meanings, and first-device acceptance checks.

## Verification

On the supplied October 3 database, the corrected report query includes all
111 September approved sessions; the prior filter included 108. All 427 approved
2026 sessions are included. These checks read the database without changing it.
Fictional temporary-database tests cover replay after approval, CSV validation,
timezone/month boundaries, duplicate preservation, uncertain matching, and the
guarded HTTP endpoint. Device installation and the actual iPhone export remain
separate from local tests and artifact verification. No schema migration is
introduced by this update.

# Jordana Billing v0.1.0-test.41

This controlled beta adds a separate corrected receipt for a session-type
display error on a paid, finalized invoice. Package version `0.1.0.post41`.

## Changes

- In **Payments**, open a posted payment and choose **Correct Session Type on
  Receipt**. Select the affected invoice session, explicitly choose the corrected
  type or enter a short custom label, provide an administrative reason, review
  the preview, and create the separately numbered PDF.
- The corrected receipt links to its source invoice and earlier receipt when
  present. The finalized invoice and PDF, payment allocations, paid status,
  original receipt, and earlier corrected versions remain unchanged. No second
  charge or payment is created. The release adds the additive database migration
  `026_corrected_receipts`; the installer backs up an existing database before
  migration.
- Long session labels remain on one line where they fit in the app, print
  preview, and PDFs. Narrow app tables scroll sideways; exceptionally long
  values wrap in full in printed documents.

This receipt can document a label correction for reimbursement. If a payer
requires a changed invoice, that needs a separately reviewed invoice workflow.
The app never infers diagnosis codes from session information.

## Install and verify

After the maintainer verifies and promotes this release, Jordana can use
**Check for Updates** and **Update and restart**, or install the verified DMG
with the existing configuration and database. Open a posted payment with a
finalized invoice to inspect the correction controls. Do not use real client
records for a test correction. A successful GitHub publication or update offer
does not by itself confirm installation on Jordana's Mac.

## Validation

Focused correction, migration, HTTP, and layout regressions use fictional
records and temporary databases. The release artifact must pass checksum,
disk-image, signature, embedded-file, and privacy checks before promotion.

# Jordana Billing v0.1.0-test.40

Prevents duplicate client billing setups, repairs the existing draft-only payer
split, and makes waived and paid-at-session billing events visible on invoices.
Package version `0.1.0.post40`.

## Changes

- A client can have only one person-linked billing setup. Add and reactivate
  actions now direct Jordana to edit the existing setup instead of creating a
  second one.
- A billing setup cannot be deactivated while an active billing relationship,
  draft invoice, or approved unfinalized session still depends on it.
- Client Details offers an audited **Repair Duplicate Setup** action for legacy
  duplicates. It moves safe draft/session references to the active setup,
  merges matching monthly drafts, and preserves finalized invoices, payments,
  and the inactive historical record.
- Waived late, ordinary, timely, and no-show cancellations stage as explicit
  `$0.00` invoice lines with a `Fee Waived` description. Month Close reports a
  missing waived line instead of hiding it.
- Paid-at-session approvals now stage the normal session charge and attach the
  already recorded payment to that invoice line. The invoice shows the charge,
  payment applied, and correct remaining balance; repeated staging is
  idempotent.

## Supplied-data verification

On a temporary copy of the supplied database, the duplicate-payer repair moved
five approved sessions and two draft references to the active billing setup,
producing one consolidated draft for each affected service month. No finalized
invoice or payment history was changed. The same copy staged all eight
paid-at-session records and linked all eight existing payments to their invoice
lines. All three existing waived cancellations remained present. SQLite
integrity and foreign-key checks passed; the supplied source file remained
unchanged.

# Jordana Billing v0.1.0-test.39

Fixes approved sessions failing to reach a draft when an older saved bill-to
record has been deactivated. Package version `0.1.0.post39`.

## Changes

- Pending sessions can resolve a retired payer to one unambiguous active billing
  relationship covering their confirmed participants. Inactive payers no longer
  pass approval validation just because an ID is saved.
- Sync repairs unbilled approved sessions with an inactive payer only when one
  active replacement relationship was already established before approval.
  Ambiguous replacements require review. Approved charges and durations remain
  unchanged. Any invoice or payment link prevents this automatic repair.
- Existing draft lines are preserved when a retired payer needs investigation.
- Month Close includes a separate Draft coverage check for approved sessions
  missing from every active invoice, with missing/inactive payer reasons.
  Paid-at-session and other non-invoice sessions do not trigger this warning.
- Draft participant labels list the same person UUID once. This prevents a
  duplicate saved participant row from repeating a name; it does not change
  charges, approved participant records, or finalized invoice snapshots.
- Approval warnings clearly identify invoice staging that still needs attention.

## Install and verify

Quit Jordana Billing and run **Install Jordana Billing.app** from the DMG,
preserving the existing database and configuration. Reopen the app and run
**Sync Calendar**, then inspect the affected payer's draft and Month Close.
No replacement Shortcut is needed. Test.37 and Test.38 fixes are included.
Automatic update offers remain disabled; use this manual installer.

## Validation

Focused billing, approval, sync, invoice, and Month Close tests cover the changes.
Supplied-data testing recovered one unbilled session into the existing correct
payer draft exactly once. All 341 approved session charges and statuses, finalized
and void invoice history, payment history, raw calendar evidence, people, and
billing relationships were preserved. Repeated sync created no duplicate line.
No private database or client evidence is included in the release.

# Jordana Billing v0.1.0-test.38

This update fixes false missing-calendar warnings in Month Close. Package version:
`0.1.0.post38`. Apple Silicon macOS; Python 3.14.x.

## What changed

- Month Close uses the same calendar identity matching as import, including aliases
  and equivalent timezone representations. An existing appointment is no longer
  reported as missing because a later capture has a different candidate key.
- Past-evidence checks include historical backfill windows and require capture
  after the appointment ended. Real unlinked records remain visible, with accurate
  counts above 50 items.
- Session review includes candidate-only appointments and follows the normal
  Review eligibility rules, avoiding false passes and obsolete-event warnings.
- The changes only read the database. They do not create, approve, exclude, or
  modify sessions, invoices, payments, or raw calendar evidence.

## Installation

Quit Jordana Billing, open the DMG, and run **Install Jordana Billing.app** using
her existing installation, database, and configuration. Reopen Month Close and
select the month again. No replacement Shortcut or calendar backfill is needed
for this reporting fix. Test.37 approval-speed and Zoom fixes remain included.
Automatic update offers remain disabled; this release uses the manual installer.

## Verification

Focused Month Close and identity/Review regression tests and disposable-database
acceptance cover the changes. On the supplied database, all 42 false missing-record
warnings cleared, while the separate invoice-coverage warning remained. The entire
database was unchanged by report generation. Real missing-record fixtures still
produce warnings. Release artifacts include no private database or client evidence.

# Jordana Billing v0.1.0-test.37

This controlled test release updates Test.36 and preserves the existing private
SQLite database, configuration, invoices, payments, and raw calendar history.
Package version: `0.1.0.post37`. Apple Silicon macOS; Python 3.14.x.

## What changed

- **Faster approval:** routine list refreshes no longer replay the full calendar
  history. Reconciliation reads manual decisions once instead of scanning the
  audit log for each appointment. A supplied-data benchmark reduced that step
  from 3.2 seconds to 0.16 seconds; browser approval completed in 274 ms on the
  development Mac. Timing on other Macs may differ.
- **Visible button feedback:** approval, client creation/confirmation, and future
  client-rate saves show a busy label, prevent duplicate clicks, and recover for
  retry after an error. Approval success is retained if a later list refresh fails.
- **Zoom appointments:** recognized as client appointments with their calendar
  start time, explicit session length or default 60 minutes, and Zoom method.
- **Recover prior parser exclusions:** pending appointments automatically excluded
  solely because their title was unresolved can return to Review when the parser
  now recognizes them. Human exclusions and financially linked records remain
  protected. Opening Review also runs the targeted repair using existing local
  evidence, so a fresh download is not needed for that recovery.
- **Keep uncertain appointments reviewable:** unsupported trailing text does not
  erase a promoted appointment or its participants. Recognizable historical
  candidate-only appointments appear in Review; future-only and personal entries
  stay outside the normal queue.
- **Prepared update notices:** the app can check a maintainer-controlled feed and
  offer Update and restart / Later. The feed remains disabled. This release uses
  the normal manual installer; automated installation still requires isolated-Mac
  end-to-end validation before an offer is promoted.

## Installation

Quit Jordana Billing, open the DMG, and run **Install Jordana Billing.app** using
the existing installation and database. Then open Review and run Sync Calendar.
Keep the existing database; raw calendar exports cannot replace saved billing decisions.
No replacement Shortcut is needed for these app fixes.

## Verification

Affected Python and browser-behavior tests, disposable-database acceptance, and
privacy/Git safety checks are required. Supplied-data recovery preserved all 325
approved sessions, invoice/payment tables, people/accounts and raw evidence;
repeat sync produced the same Review list. Actual browser checks covered approval,
client creation, future-rate save, and the recovered Zoom appointment.

Build identity and file hashes are embedded in `release_manifest.json`. Checksum,
disk-image integrity, embedded file checks and strict bundle signatures must pass
before publication; published assets are downloaded and reverified afterward.
No private database or client evidence is included in the release.

## Month Close And Service-Month Accounting In test.35

1. **Month Close screen** — verifies capture-run transfer counts, past calendar evidence, canonical UTC duplicates, unresolved sessions, finalized invoice coverage, payment allocations, and receipt filing for one service month.
2. **No random moved-event warnings** — future-only snapshots and ordinary edited-event history remain informational; only `past_3_days` evidence is expected to reach billing review.
3. **Clear financial cards** — Invoices shows Total Billable and Total Invoiced. Payments shows Payments Applied and Outstanding, all attributed to the selected service month.
4. **Correct receipt folders** — receipts follow the oldest invoice service month represented by the payment allocations, not the later payment date.
5. **Existing Shortcut remains valid** — the v3 Shortcut already sends the required aggregate counts. The existing Apps Script Web App must be redeployed so sync can copy `Run_Log` proof into SQLite.

## Calendar Reliability And Client Presentation In test.34

This refreshed Test.34 build narrows only the backend absence behavior. The
existing v3 `Jordana Calendar Sync` Shortcut remains compatible and does not
need to be replaced before its first run.

1. **Past evidence is required for billing** — normal capture uses three days
   back and two days ahead. Future rows are retained as scheduling evidence but
   cannot create billing candidates until a post-session past capture exists.
2. **Moved appointments and window aging stay quiet** — future-only appointments
   create no billing candidate. Once post-session past evidence creates a
   candidate, later absence from the rolling window neither excludes it nor
   creates a routine Review warning.
3. **Duplicate identity safeguards** — canonical UTC event identity prevents
   repeated captures and timezone-offset variants from creating duplicate
   sessions or draft invoice lines.
4. **Reversible calendar recovery** — month-scoped dry-run/apply tooling can
   restore only records supported by preserved post-session evidence, while
   protecting finalized invoices and recording reversible recovery actions.
5. **Faster staged-sheet sync** — Apps Script pagination reads only the cursor
   columns globally and fetches selected rows in blocks, avoiding the prior
   timeout on the full snapshot history.
6. **Optional Dr. invoice title** — Client Details now includes a checkbox that
   adds `Dr.` to that client's Bill To and participant names on editable/new
   invoices without changing calendar matching, custom delivery-contact names,
   filing folders, or finalized history.

## Billing Improvements In test.33

1. **Prior balances follow the service period** — an unpaid invoice for an
   earlier billing month remains a prior balance on the newer draft even when
   the older invoice was finalized later and therefore has a later displayed
   invoice date. Later service periods are never pulled backward as prior
   balances, and same-period supplements retain deterministic ordering.

2. **Review & Finalize shows the same balance** — the confirmation preview now
   receives the account summary already calculated for the draft, keeping HTML,
   exact-PDF preview, and finalization rendering aligned.

3. **Service dates stay on one line** — the PDF Date column now fits every
   English long-form month name at the actual Times body font and padding,
   including August, September, November, and December dates. The Service
   column retains its prior width.

4. **Read-only production-data verification** — the reported July-to-August
   cases were rechecked against the supplied database in immutable mode. No
   operational database, finalized invoice, PDF, payment, or raw calendar
   evidence was changed.

## Billing And Client Improvements In test.31

1. **Canonical JavaScript invoice preview** — the draft editor, Review & Finalize, and finalized/void invoice preview cards remain JavaScript-rendered, but now use the current canonical invoice layout and render model. Header placement, Bill To, Service lines, totals, prior-invoice dates, Zelle details, notes, and responsive layout now match the invoice presentation.

2. **Shared current invoice data presentation** — normal invoices show the current total directly, while prior-balance/payment rows appear only when the invoice model contains those adjustments. The PDF renderer was not changed by this fix.

## Billing And Client Improvements In test.30

1. **Correction-draft prior-balance fix** — correction drafts no longer count their still-finalized parent invoice as a prior unpaid invoice. This prevents the parent’s current charges from being duplicated in the editable correction draft while preserving the original finalized history.

2. **Paid-history protection** — the regression coverage confirms that a fully paid older invoice remains excluded from the correction draft’s prior balance.

## Billing And Client Improvements In test.29

1. **Finalization-derived invoice date** — the finalized invoice header date now comes from the invoice's `finalized_at` timestamp in `America/New_York`, never from a draft's arbitrary date. Draft previews display `Assigned when finalized`.
2. **Corrected replacement dates** — a corrected replacement invoice receives the date it is finalized, while the original finalized/void invoice and its PDF remain frozen.

## Billing And Client Improvements In test.28

1. **Optional cancellation policy** — Finalize Invoice includes an `Include Cancellation Policy` checkbox beside insurance coding. When selected, the exact approved policy appears as plain text at the bottom of the preview and PDF without a box, border, or shading. Finalization freezes the selected policy text historically.
2. **Late-cancellation billing repair** — Session Review exposes a dedicated custom-fee input, refreshes full scheduled fee from the confirmed client's current Rate Card rule, preserves the saved billing choice when the editor collapses, and permits normal final approval.
3. **Client renaming** — Correcting a client name updates UUID-linked sessions, billing relationships, account names, and draft invoice snapshots while preserving finalized and void invoice history.
4. **Explicit duplicate-client merge** — Client records can search for a duplicate and explicitly choose the record to keep. UUID-linked sessions, memberships, billing parties, aliases, eligible rate rules, and draft filing ownership move transactionally; finalized invoices and receipts remain frozen.
5. **Correct & Replace Invoice** — A finalized invoice can be corrected through a linked replacement draft. Finalizing the replacement voids the original atomically, preserves audit history, and blocks unsafe replacement when protected payment history exists.
6. **Calendar shorthand recovery** — Titles such as `Example Client 1 30 min` import as 30-minute client sessions. An empty sync safely repairs matching candidate-only records from preserved raw evidence without modifying that evidence or existing reviewed sessions.

## Reliability Improvements Inherited from test.26

1. **Calendar freshness warning** — A global warning appears when no successful sync exists, the timestamp cannot be verified, or the newest successful calendar sync is more than 18 hours old. It clears after a successful sync refreshes dashboard status.
2. **Persistent sanitized error history** — Up to 200 warning/error fingerprints survive app restarts in a permission-restricted rotating JSONL file. Only timestamps, route templates, status codes, exception types, and safe source signatures persist; messages, client data, calendar text, database content, and full paths are excluded.
3. **Sessions inbox archive** — Sessions supports checkboxes, select-all-visible, bulk archive, Current/Archived/All filters, and bulk restore. Archiving changes only ledger visibility and never changes approval, classification, rates, payments, invoices, or raw evidence.
4. **Stronger support reports** — Reports includes an on-demand sanitized Diagnostics JSON download with system health, database quick-check, sync health, and privacy-safe failure signatures.

## Bug Fixes Inherited from test.25

1. **Safe review reconciliation** — Review refresh uses an authenticated write endpoint for ended calendar reconciliation; GET endpoints remain read-only while removed appointments are still suppressed before the queue is displayed.
2. **Existing-client selection** — Review search returns and displays stable client codes, searches by name or code, and excludes archived clients so same-name records can be distinguished reliably.
3. **Guarded duplicate archival** — Unused duplicate clients can be archived without deletion, but only after sessions and active billing relationships are reassigned. Approved identities are never rewritten.
4. **Billing Relationship inactive visibility** — Inactive person-linked accounts remain available in the Inactive directory without leaking their members into the active payer record.
5. **Joint-rate safety** — A partially resolved multi-client session cannot receive one confirmed participant's solo rate exception prematurely.
6. **Personal/Admin cleanup** — Bulk Personal/Admin archive is an authenticated, transactional write operation that leaves approved sessions unchanged.
7. **Paid-at-session invoice cleanup** — Empty zero-dollar invoice drafts are removed after paid-at-session staging while payment and receipt evidence remains intact.

## Current Calendar Safety Update

1. **Post-session billing evidence** — v3 normal Shortcut payloads use
   past_3_days plus a short next_2_days health window. Future rows remain raw
   schedule evidence until the event appears in a post-end past capture.
2. **Targeted absence handling** — Future-only rows remain raw evidence if an
   appointment is moved before it occurs. Post-session candidates persist when
   they age out of the rolling window, without exclusion or routine warning;
   the upgrade retires any broad presence warning created by an earlier Test.34
   build.
3. **Timezone-safe identity and invoice staging** — Canonical UTC identity
   prevents two offset renderings of one event from becoming two candidates or
   draft lines. Ambiguous existing records are warned, not silently merged.
4. **Scoped legacy repair** — The new `calendar-recovery` dry run identifies
   only legacy-hidden candidates with post-end past-capture evidence, exact
   timezone-offset duplicates, and exact editable-draft duplicate lines. Apply
   requires a month and explicit confirmation, creates a verified private
   backup, never auto-approves or invoices a restored session, and records
   reversible action state.

## Bug Fixes Inherited from test.22

1. **Confirmed client rate reconciliation** — Calendar sync preserves confirmed UUID-backed participants on unapproved sessions and evaluates the rate card with client, participant-combination, and billing-relationship scope before the global standard rate.
2. **Upgrade/no-new-rows rate reconciliation** — An incremental sync with no new raw snapshots refreshes stale pending rate suggestions. Raw evidence and approved charges remain unchanged.
3. **Automatic-match rate refresh** — Exact-name and approved-alias client matching immediately refreshes the pending session's suggested rate.

## Bug Fixes Inherited from test.21

1. **Review-after-session safeguard preserved** — Future sessions remain hidden from the actionable Review Queue and cannot be approved until their scheduled end time passes.
2. **Ended-only removal reconciliation** — Calendar absence can suppress only an unapproved appointment whose end time has passed; future and same-day appointments remain available for a later capture.
3. **Overlapping-batch presence protection** — When the current run's past and future windows overlap, an event present in either covering batch remains active. It is removed only when absent from every current covering batch.

## Bug Fixes Inherited from test.20

1. **Blank-boundary calendar reconciliation** — Calendar snapshot reconciliation now derives the documented inclusive date range from `captured_at` plus a canonical `past_3_days`, `past_7_days`, `next_7_days`, or `next_2_days` label when the Shortcut leaves explicit boundaries blank. Unknown labels remain non-covering.
2. **Upgrade/no-new-rows reconciliation** — An incremental sync with no new raw rows now rechecks pending candidates against preserved evidence, so a newly installed release can suppress already-imported removed occurrences without modifying raw snapshots.

## Bug Fixes Inherited from test.19

1. **Report Issue diagnostics** — The Review app can create a sanitized local diagnostics bundle for a reported error. It captures only operational build/schema/request context and deliberately excludes client names, clinical content, raw calendar data, invoices, receipts, logs, and the live database.
2. **Calendar snapshot reconciliation** — A pending calendar candidate is excluded when the newest complete, successful raw snapshot batch that explicitly covers its appointment date omits it. Raw snapshot evidence remains untouched; incomplete, failed, malformed, non-covering, and approved records are protected.

## Bug Fixes Inherited from test.18

1. **Approved-session Edit Session recovery** — `Edit Session` from an unfinalized draft invoice can return an approved session to Review and remove its draft invoice line. If a prior interrupted edit already left the session in Review while the draft line remained, the same action now cleans up that stale draft line instead of erroring.
2. **Draft invoice snapshot refresh** — Reapproving an edited session now refreshes existing draft invoice lines from the current approved session values. Draft invoices no longer keep stale amount, duration, participant, service, appointment-treatment, or description snapshots when the source session is corrected before finalization.
3. **Fred Colin June 8 regression coverage** — The release was checked against the supplied Jordana database backup using a temporary copy. The June 8 Fred Colin draft-invoice edit path returns to Review and restages with refreshed draft values.

## Bug Fixes Inherited from test.17

1. **Brett Barakett / Peter Grossman billing cleanup** — Changing Bill To now detaches stale archived Billing Relationship account links when the selected billing party no longer matches that relationship. Archived account links no longer block invoice staging when the session has an explicit valid Bill To.
2. **Erroneous Billing Relationship deletion** — Mistaken archived relationships can be deleted when they have no protected account-specific billing history. Stale unfinalized session links and relationship-specific aliases are cleaned up safely; finalized invoices, payments, receipts, and true protected history still force archive.
3. **Invoice lists show service period only** — Invoice, client, organization, and payment list surfaces now show the service period, such as `June 2026`, instead of invoice number and invoice date. The invoice number/date remain stored internally and on the actual invoice document.
4. **Draft invoice Edit Session workflow** — Draft invoice line editing now routes linked sessions back to Review through `Edit Session`, removing the draft line and recalculating totals instead of using the old limited line editor.
5. **Draft invoice deletion** — True draft invoices can be deleted from the draft editor. This removes draft line items without deleting the underlying sessions. Finalized invoices remain void-only.
6. **Invoice PDF footer removal** — Repeated page footers and page-number footer labels were removed from invoice PDFs.
7. **Recipient block cleanup** — Customer-facing invoice and receipt recipient blocks no longer display `Via Email` or `Via Mail`; they show only the recipient name plus applicable address and email details.
8. **Billing Relationship ordering and display** — Billing Relationships sort by payer last name and first name, and inactive archived account members no longer leak into active payer rows.

## Bug Fixes Inherited from test.15

1. **Review self-pay switch** — Review can switch a single-client session to Self pay and detach the stale session-level Billing Relationship/account link.
2. **Billing Relationship switcher** — Change payer or shared billing opens the relationship wizard from Review.
3. **Structured person selection** — Billing Relationship searches show explicit Select/Add/Remove actions.
4. **Covered-client edit refresh** — Covered-client changes refresh the originating Review candidate before returning.
5. **Last-name-first list labels** — Invoice, payment, client, and Billing Relationship list views show person names as Last, First while Review stays date-driven.

## Installation Notes

- The DMG is not notarized. Gatekeeper may require right-click Open.
- Python 3.14.x must be available for the one-time installer because the release wheelhouse is built for that Python family.
- The installer preserves existing private config, SQLite data, reports, invoices, and receipts outside the app bundle.
- Do not transfer private production data through GitHub.

## Controlled Beta Conditions

Install on Jordana's Mac only when:

- Brooke has retained a verified source database backup.
- The private `.env` and operational SQLite database are transferred separately and securely.
- Transfer checksums and SQLite integrity pass.
- Brooke is present for installation and the first complete smoke path.
- Jordana reviews every session and invoice before approval or finalization.
- The prior working installation and source backup remain available until the billing cycle completes successfully.

## Known Limitations

Not included in this release:

- credits, refunds, or write-offs
- formal reconciliation or month close
- automated multi-invoice payment allocation
- production historical paid-at-session backfill
- polished management dashboard
- notarized installer
- bundled Python runtime

## Privacy

No private configuration, operational database, credentials, invoices, receipts,
reports, logs, real client data, or real diagnosis codes are included in the
release artifact.

Private production data must never move through GitHub or a release asset.
