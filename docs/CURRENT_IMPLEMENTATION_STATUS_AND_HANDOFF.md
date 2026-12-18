# Current Implementation Status And Handoff

This document supersedes older uploaded handoffs and stale repository notes. Newer repository code, schema, migrations, tests, and explicit decisions remain authoritative.

## Test.49 — Review, billing and service codes

Review still opens first. The queue uses compact status dots. Bill To shows
one choice per eligible payer, with an explicit choice if the saved setups
are ambiguous. A payer choice can apply to this session alone or become
the default for later visits with the same clients. Save Session is back
inside Session Details. Approval remains a separate decision.

Payments shows Billed, Received and Outstanding for finalized invoices in
the selected service month. Received includes applied credit and later
payments for those invoices. Earnings shows Earned, Still Owed and Total
Sessions by service date. Unpaid approved visits count toward Still Owed,
with separate amounts for those in drafts and those awaiting staging.
Only completed billable visits count as sessions.

Client profiles can store invoice service codes by duration. See
[the review workflow](REVIEW_WORKFLOW.md) and [the invoice template](INVOICE_TEMPLATE.md).
Existing drafts save field changes automatically. Print Draft Packet remains
on the invoice list. Migrations 029 and 030 are additive.

## Test.48 — Earnings and billing workflow

Review remains the opening screen. The [update guide](TEST_RELEASE_NOTES.md)
covers reporting, saved payers, duplicate clients, service codes and print copies.
Migration 028 is additive. [Packaging](PRODUCTION_PACKAGING.md) lists the
per-feature switches. Calendar recovery is now in Settings under Support and recovery.

## Test.47 — Month End and payments

See [the update guide](TEST_RELEASE_NOTES.md) for the five workflow changes. The
Month End review is read-only until the user selects an action. An unpaid balance
alone does not block completion. Calendar recovery retains its preview and backup.
Migration 027 adds explicit credit amounts to payments and allocations. Existing
unapplied amounts require review. Finalization checks the proposed credit again
inside the write transaction and freezes the invoice summary. For a single paid
visit, that same transaction isolates its line and leaves the other visits in draft.

## Test.44 — stable working directory after updates

The supplied sanitized diagnostic report identifies `FileNotFoundError` at
ReportLab's lazy configuration import (`rl_config._startUp`, `os.getcwd()`).
An update-started server inherited a folder inside an old app bundle; deleting
that bundle left the process without a working directory. This can break every
PDF preview/finalization in that process even when invoice readiness passes.
The same error signature was reproduced by removing a running subprocess's
inherited folder before its first PDF render. It is unrelated to a particular
client or recovered session.

The installed launcher now changes to the persistent Application Support
directory before starting Python. The detached update worker and its installer
also use an explicit stable job directory. Target: `v0.1.0-test.44`, package
`0.1.0.post44`; no database migration or record repair. An affected installation
can immediately recover by using the in-app Quit button and reopening the
installed app. Release Test.44 is published from clean source
`76f4a7c61d7b33452713d3b2de84206bd9362641` and promoted through the updater.

Focused launcher/updater regressions passed. An actual isolated Test.43-to-44
installer upgrade ran from the old app's Resources directory and removed the
previous app before requesting any PDF. A fourteen-line fictional invoice then
passed exact-PDF preview and finalization with a late-cancellation fee, prior
balance, and policy; repeated finalization reused the same number. Existing
approved charges, an older finalized invoice, payment/allocation, raw evidence,
and private configuration were preserved; database and pre-update backup
integrity passed. The public installer passed checksum, signature, disk-image,
manifest/hash, and privacy verification. Source CI passed. Installation on
Jordana's Mac remains the recipient acceptance step.

## Test.43 — late-cancellation recovery and every-row Review — November 2

Legacy titles such as `Alex Example 3 late cx charge` now retain the proposed
client and time with a late-cancellation attendance outcome and an unresolved
billing decision. Review preparation and sync repair matching candidate-only
records using preserved post-end evidence. Pending cancellation candidates are
included in Review and its counts. Every Sessions row can open in Review,
including excluded, approved, and legacy statuses. Opening preserves status;
explicit restore supports excluded candidate-only records transactionally, and
approved records retain guarded Edit Session. No schema migration is
required. Release `v0.1.0-test.43`, package version `0.1.0.post43`, is published
from clean source `732f50cd077df088bced3e531616ef398bc8f793` and promoted through
the built-in updater. Installation on Jordana's Mac remains a device step.
Focused cancellation recovery,
Sessions/Review navigation, restoration rollback, and HTTP contract tests pass.
An isolated copy of the supplied export recovered exactly one pending session;
existing sessions, raw evidence, and financial tables stayed unchanged.
The publicly downloaded installer passed checksum, signature, disk-image,
embedded-manifest/hash, runtime, and privacy verification. The packaged wheel's
focused recovery tests passed with the shipped offline dependencies.

## Test.42 release — October 3

Session Log, Client Sessions, and Client Summary now honor saved approval over
stale calendar candidate classification. Read-only verification of the supplied
October 3 database found 111 September approved sessions, all included by the
corrected query; the prior filter returned 108. All 427 approvals in 2026 are
included. No source database, approved charge, invoice, or payment was changed.

Adds **Reports → Monthly Calendar Comparison** and the separate signed
**Jordana Monthly Calendar Export** iPhone Shortcut. The Shortcut exports timed
events from every available calendar for a full Eastern month, excluding all-day
events. The app compares that CSV with approved sessions, keeps uncertain and
duplicate records reviewable, and provides calendar, approved-log, and comparison
downloads. The feature requires no schema migration or sync credentials.

Package version `0.1.0.post42` is published from clean source commit
`bed7ad690525d6d5a008efe0da21516b22b1387e` and promoted in the built-in updater.
The downloaded installer passed checksum, signature, embedded-hash, source-identity,
and privacy verification; source CI passed. An isolated Test.41-to-Test.42 update
downloaded the published asset, created a protected verified backup, preserved
approvals, actual charges, finalized invoices, payments, raw calendar records and
configuration, and restarted with the correct build. The corrected reports and
monthly comparison passed after restart. Jordana's actual Mac installation and
first iPhone run remain device acceptance steps. See `MONTHLY_CALENDAR_REVIEW.md`.

## Test.41 release preparation — September 17

Adds a separately numbered, linked corrected receipt for an explicitly entered
session-type display correction on a paid finalized invoice. The original
invoice/PDF, payment allocation, paid status, and earlier receipts remain
unchanged. Invoice and receipt tables give long service labels more room; narrow
app views scroll sideways and extreme printed values wrap in full. The additive
`026_corrected_receipts` migration is backed up before installation on an
existing database. See `TEST_RELEASE_NOTES.md` and `INVOICE_LIFECYCLE.md`.

## Test.40 release preparation — September 10

Prevents a second person-linked billing setup for the same client, blocks an
in-use setup from being deactivated, and provides an audited repair for the
legacy active/inactive duplicate pattern found in the supplied database. Waived
cancellations now remain visible as `$0.00` invoice lines. Paid-at-session
sessions now stage to invoice lines and carry their existing payment allocation,
so the invoice preserves both the charge and the payment.

## Test.39 release preparation — September 10

Repairs unbilled approvals tied to retired payers using one active, confirmed
relationship established before approval. Financially linked sessions are
protected. Pending approval validates active payers, Month Close checks draft
coverage, and editable draft labels deduplicate repeated person UUIDs. Sync
applies the guarded repair; installation and update delivery remain manual.

## Test.38 release preparation — September 10

Month Close now uses the importer's identity resolution, including stored aliases
and canonical calendar matching. It no longer reports an existing record as
missing merely because its original candidate key differs from a later capture.
Historical capture checks require post-session evidence and include backfill
windows. Session review uses the same queue as Review, including candidate-only
appointments. These report changes are read-only. The automatic update feed
remains disabled; installation is manual.

## Test.37 release — September 10

Zoom parsing, historical candidate-only Review routing, targeted existing-record
repair, and maintainer-controlled update notices/installation are implemented.
The release also fixes redundant per-action reconciliation and button feedback,
and repairs proven automatic exclusions from the old parser. The automatic update
feed remains disabled. See `TEST_RELEASE_NOTES.md` and `SOFTWARE_UPDATES.md`.

## Release Baseline

- **Application and release baseline reviewed:** `179da1fe14ac1fd56ed1e6b939b34fafe7299760`
- **Documentation state reviewed before this reconciliation:** `fd9031b5fb694ddc138a939f6b2c0c98b2c98b46`
- **Migration head:** `026_corrected_receipts`
- **Latest recorded local unit baseline:** 3,108 tests completed, 3,096 passed, 12 skipped, 0 failures on Python 3.14.4 using the exact installer dependencies; temporary-database acceptance passed
- **Current test release target:** `v0.1.0-test.42`
- **Current release artifact:** recorded in the GitHub release and `release_manifest.json`
- **Current package/application version:** `0.1.0.post42`
- **Release status:** verified controlled beta published and promoted through the built-in updater; recipient device acceptance remains pending
- **Prior test release:** `v0.1.0-test.41` remains available for rollback reference

## Architecture

Apple Calendar → iPhone Shortcut → Google Apps Script → Google Sheets raw staging/audit → Python sync/import → local SQLite → review UI → approved sessions → invoice preview/finalization → payment tracking.

Source responsibilities:

- Apple Calendar and Google Sheets preserve source evidence.
- SQLite is the operational application database.
- CSV reports, invoice PDFs, receipt PDFs, and other exports are derived outputs.
- Raw calendar evidence is never edited or deleted by the application.
- Approved rates, approved Bill To values, finalized invoices, and payment history are never silently recalculated.

## Current Product Status

The application is ready for a supervised real-world beta using Jordana's June invoices. The core workflow is implemented and has been exercised on a test Mac. The remaining work is primarily acceptance evidence, minor workflow polish, packaging maintenance, and later accounting enhancements.

This is not yet a final production declaration. Brooke should remain available during the first June billing cycle, maintain verified backups, and stop if any data-preservation or invoice-integrity issue appears.

## Implemented Scope

### Calendar And Review

- Authenticated Apps Script sync with initial-full and incremental cursor behavior
- Raw snapshot preservation and duplicate event-version collapse
- Conservative calendar shorthand parsing and source-calendar classification
- Review queue with independent saves for Participants, Bill To, and Session Draft
- Candidate-to-session promotion with idempotent repeated saves
- Approval single-submit protection
- Review overlay cleanup, stale-state removal, focus restoration, and success confirmation
- Invoice-staging warnings treated separately from successful approval
- Duplicate resolution using **Confirm Duplicate & Next**
- Billing relationship wizard with payer and covered-client separation
- Active duplicate prevention and deactivation/reactivation rather than destructive deletion
- Audited normalization and relationship persistence

### People, Billing Relationships, And Rates

- Permanent UUID primary keys
- Human-readable person and account codes as secondary identifiers
- Payer, covered clients, Participants, Bill To, filing owner, and delivery contact remain separate concepts
- Organization and person payers
- Full people-directory search for filing owners and invoice delivery contacts
- Inline creation with duplicate-person safeguards
- Effective-dated global, person, exact participant-combination, and billing-relationship rate rules
- Session-only and future-rule scopes
- Approved session rate snapshots remain frozen

### Invoices

- Monthly invoice staging by Bill To and billing month
- Draft invoice editing with optimistic revision locking
- Canonical invoice render model drives the in-app HTML preview, exact draft/finalization PDF previews, and final PDF
- Two-step finalization with transaction-safe numbering
- Repeated finalize requests return the existing immutable invoice rather than renumbering or regenerating it
- Finalized invoice snapshots and PDFs remain immutable
- Filing-owner selection and client/month folder organization
- Filing owner supports organization, payer, covered client, or another explicitly selected active person
- Draft filing-owner overrides do not rewrite relationship defaults
- Draft Bill To, File invoice under, delivery scope, and line/session correction controls are inline in the invoice workspace
- Draft packet PDF printing is available for selected draft invoices and is side-effect free
- Finalization readiness errors can route to missing billing email/address fixes and return to the invoice
- Prior unpaid balances and frozen account-summary snapshots
- Optional invoice-specific insurance coding entered deliberately by Jordana
- Void and reissue workflow
- Searchable invoice library
- Waived cancellation, late-cancellation, timely-cancellation, and no-show lines persist as explicit $0.00 invoice lines without permitting arbitrary zero-dollar invoice lines

### Payments

- Payment ledger and allocations
- Paid-at-session approval workflow with idempotent payment creation/allocation and invoice-line linkage
- Available-funds application
- Allocation reversal and payment voiding
- Correction history
- Manual immutable receipt generation
- Separately linked corrected receipt versions for explicit session-type display corrections on paid finalized invoices
- Outstanding, Paid, and All Payments views with shared Invoice Period filtering and first-name sorting
- Shared invoice/payment financial-summary calculations
- Read-only historical paid-at-session analyzer and CLI
- Service-month payment and outstanding totals, independent of cash-received date
- Receipts filed under the invoice service month even when paid later
- Month Close screen with narrow calendar-to-receipt reconciliation

### Packaging And Installation

- Native no-Terminal setup app
- Versioned DMG and matching checksum
- Embedded offline wheelhouse and release manifest
- Private runtime inside the installed application
- Private config and SQLite data under Application Support
- User-facing reports, invoices, and receipts under Documents
- Daily launch does not use Git, pip, PyPI, editable installs, or dependency repair
- Missing production database is treated as an error rather than silently creating a blank replacement
- Port ownership and database-integrity checks
- Existing app bundle preserved as `.previous` until a replacement verifies
- Automatic rollback of the app bundle when final installation verification fails
- Private Application Support data remains outside app-bundle replacement and rollback

## Release Target

The current controlled-beta release target is Test.41:

```text
JordanaBilling-v0.1.0-test.41-<commit>-macos-arm64.dmg
```

Release facts are recorded in the GitHub release, `.sha256` asset, and artifact
`release_manifest.json` after publication.

- Release label: `v0.1.0-test.41`
- Python package/application version: `0.1.0.post41`
- Build ID: embedded in the wheel and exposed by `/api/build-info`
- Source tree dirty: false
- Builder Python: 3.14.4
- Required Python family: 3.14.x
- Architecture: arm64
- DMG checksum verification: required before publication
- `hdiutil verify`: required before publication
- Private-file scan: no `.env`, SQLite, or PDF files found in release payload
- `contains_private_data`: false
- Wheelhouse includes exact `jordana_invoice-0.1.0.post41` app wheel and explicit `Pillow` runtime support required by ReportLab PDF rendering
- Local browser smoke testing: required before publication
- Focused tests pass for Quit, installer/update behavior, build identity, report filtering, June reconciliation, weekday column, weekend/evening rate matching, Edit Session, billing relationship deletion/archive, self-pay edit, SSL handling, and write-token messaging

### Month Close And Service-Month Accounting In test.35

1. **Dedicated Month Close** — one screen checks capture-run proof, past raw evidence, canonical UTC duplicates, unresolved sessions, finalized invoice coverage, payment allocations, and receipt filing.
2. **Quiet schedule changes** — future-only events and ordinary edited-event history are informational. Only `past_3_days` evidence is expected to become a billing candidate.
3. **Service-month totals** — Invoices shows Total Billable and Total Invoiced; Payments shows Payments Applied and Outstanding for the selected service month.
4. **Receipt filing** — a receipt follows the oldest invoice service month represented by its allocations, not the date cash arrived.
5. **No new Shortcut** — the existing v3 Shortcut already sends aggregate completion counts. Redeploying the existing Apps Script Web App makes `Run_Log` proof available to the backend.

### Calendar Reliability And Client Presentation In test.34

The refreshed Test.34 installer is an application-only refinement. The existing
v3 Calendar Sync Shortcut remains compatible and does not require replacement.

1. **Evidence-gated billing** — future rows remain raw scheduling evidence;
   only post-session past capture can create billing candidates.
2. **Quiet schedule movement and window aging** — a future appointment that is
   moved before it occurs creates no candidate, while a post-session candidate
   is never removed or warned merely because it later ages out of the rolling
   capture window.
3. **Canonical duplicate protection and reversible recovery** — repeated
   captures, offset variants, and supported legacy recovery are handled without
   rewriting finalized history.
4. **Optional Dr. invoice title** — a Client Details checkbox controls `Dr.` on
   editable/new invoice names while keeping calendar identity and finalized
   snapshots unchanged.

### Billing Improvements In test.33

1. **Service-period prior balances** — an unpaid earlier service month remains in
   a newer invoice's prior balance even if the earlier invoice was finalized
   later; later service months remain excluded.
2. **Finalization-preview parity** — Review & Finalize receives the same account
   summary used by the draft and exact-PDF preview paths.
3. **Single-line PDF dates** — the Date column fits every English long-form
   month name without reducing the Service column.

### Billing And Client Improvements In test.31

1. **Canonical JavaScript invoice preview** — the draft editor, Review & Finalize, and finalized/void invoice preview cards remain JavaScript-rendered but now use the current canonical invoice layout and render model, including the correct header, Bill To block, Service table, totals, prior-invoice dates, Zelle details, and notes.

### Billing And Client Improvements In test.30

1. **Correction-draft balance fix** — correction drafts exclude their still-finalized parent invoice from prior unpaid balance calculations, preventing the parent’s current charges from appearing a second time as a prior balance.

### Billing And Client Improvements In test.29

1. **Finalization-derived invoice date** — the customer-facing invoice date is assigned from `finalized_at` in `America/New_York`, draft previews show `Assigned when finalized`, and corrected replacement invoices receive their own finalization date without rewriting the original finalized history.

### Billing And Client Improvements In test.28

1. **Optional cancellation policy** — a finalization checkbox controls the exact approved plain-text policy at the bottom of each invoice, and finalized policy snapshots remain frozen.
2. **Late-cancellation billing** — Review exposes a dedicated editable custom-fee field, refreshes full fee from the confirmed client's Rate Card rule, and retains the saved billing choice through final approval.
3. **Client rename and duplicate merge** — UUID-linked draft/future billing can be corrected while finalized invoice and receipt history remains unchanged.
4. **Correct & Replace Invoice** — corrections use a linked replacement draft and atomically void the original only when the replacement finalizes safely.
5. **Calendar shorthand recovery** — titles ending in a duration unit such as `30 min` become reviewable client sessions, and sync repairs matching candidate-only records from preserved raw evidence.

### Bug Fixes Inherited from test.22

1. **Confirmed client rate reconciliation** — Every sync preserves UUID-backed confirmed participants on pending sessions and evaluates the rate card with the confirmed client, participant combination, and billing-relationship scope. Client-specific rules therefore take precedence over the global standard rate.
2. **Upgrade/no-new-rows rate reconciliation** — An empty incremental sync refreshes pending suggested rates from the current confirmed rate scope, correcting stale global suggestions without modifying raw snapshots or approved charges.
3. **Automatic-match rate refresh** — Exact-name and approved-alias matching immediately refresh a pending session's suggested rate after attaching the recognized client.

### Bug Fixes In test.21

1. **Review-after-session safeguard preserved** — Future sessions remain outside actionable Review and approval stays blocked until the scheduled end time.
2. **Ended-only removal reconciliation** — Calendar absence excludes only pending appointments whose scheduled end has passed; future and same-day appointments wait for later evidence.
3. **Overlapping-batch presence protection** — An event in either current overlapping capture batch remains active; it is removed only when every newest-run covering batch omits it.

### Bug Fixes In test.20

1. **Blank-boundary calendar reconciliation** — The importer derives definite inclusive coverage from a canonical capture label plus `captured_at` when the current Shortcut leaves `window_start` and `window_end` blank. Unknown labels remain non-covering.
2. **Upgrade/no-new-rows reconciliation** — A sync that imports no new raw rows still rechecks pending candidates against preserved evidence, so installing this release can safely suppress already-imported removed occurrences.

### Bug Fixes In test.19

1. **Sanitized Report Issue diagnostics** — Review can create a local support bundle with operational build/schema/request context while excluding client names, clinical content, raw calendar data, invoices, receipts, logs, and the live database.
2. **Calendar snapshot reconciliation** — Pending candidates are excluded when the newest complete successful raw snapshot batch that explicitly covers their appointment date omits them. Raw evidence and approved sessions remain unchanged.

### Bug Fixes In test.18

1. **Approved-session Edit Session recovery** — `Edit Session` from an unfinalized draft invoice can return an approved session to Review and remove its draft line. If an interrupted prior edit already left the session in Review while the draft line remained, the same action cleans up the stale draft line instead of erroring.
2. **Draft invoice snapshot refresh** — Reapproving an edited session refreshes existing draft invoice lines from the current approved session values, preventing stale amount, duration, participant, service, appointment-treatment, or description values from remaining on draft invoices.
3. **Fred Colin June 8 regression check** — the supplied Jordana backup was checked with a temporary copy to verify this path.

### Bug Fixes In test.17

1. **Brett Barakett / Peter Grossman billing cleanup** — Changing Bill To detaches stale archived Billing Relationship account links when the selected billing party no longer matches that relationship. Archived account links no longer block invoice staging when the session has an explicit valid Bill To.
2. **Erroneous Billing Relationship deletion** — Mistaken archived relationships can be deleted when they have no protected account-specific billing history. Stale unfinalized session links and relationship-specific aliases are cleaned up safely; finalized invoices, payments, receipts, and true protected history still force archive.
3. **Service-period invoice lists** — Invoice, client, organization, and payment list surfaces show the service period rather than invoice number/date. Invoice number/date remain stored internally and on the invoice document.
4. **Draft invoice Review workflow** — Draft invoice line editing routes linked sessions back to Review through `Edit Session`; the old limited line editor is no longer used.
5. **Draft invoice deletion** — True draft invoices can be deleted from the draft editor, removing draft line items without deleting underlying sessions.
6. **Customer-facing invoice cleanup** — Invoice PDF footers/page-number footer labels are removed, and recipient blocks no longer show `Via Email` or `Via Mail`.
7. **Billing Relationship ordering and display** — Billing Relationships sort by payer last name and first name, and inactive archived account members no longer leak into active payer rows.

### Bug Fixes In test.15

1. **Review self-pay switch** — The Review Bill To section includes a direct Self pay action for single-client sessions. It saves the client as Bill To and detaches the stale session-level Billing Relationship/account link, so an archived or deleted shared relationship no longer keeps shadowing the review item.
2. **Billing Relationship switcher** — Change payer or shared billing opens the relationship wizard from Review instead of trapping the user in the old relationship record.
3. **Structured person selection** — Billing Relationship payer, recipient, delivery-contact, and covered-client searches show explicit Select/Add/Remove buttons so typed matches are easier to choose reliably.
4. **Covered-client edit refresh** — Adding or removing a covered client refreshes the originating Review candidate before returning, preventing removed names from lingering in the Review tab.
5. **Last-name-first list labels** — Invoice, payment, client, and Billing Relationship list views show person names as Last, First while the Review queue remains date-driven.

### Bug Fixes In test.14

1. **Static asset cache-busting** — CSS and JS assets are now served with mtime-based version query strings and `no-store` Cache-Control headers, preventing stale cached assets after updates.
2. **Inactive payer record conflict fix** — The billing relationship directory no longer reports a false payer-record-conflict warning when an inactive billing party exists alongside an active one for the same person.
3. **SELECT change-event handling** — Dropdown selects in the Review inspector and Rate Card now listen for `change` events in addition to `input` events via a shared `bindInputAndChange` helper, ensuring selections like billing type, duration, payment method, and attendance outcome are detected reliably.
4. **Inline invoice workspace at laptop widths** — The invoice workspace renders inline within the invoices view at laptop widths instead of as a modal sheet, with smooth scroll-to-top on reveal and no backdrop overlay.
5. **Paid-at-session Receipt button** — The paid-at-session summary in the Review inspector now includes a Receipt button that opens the payment detail view for the associated payment.

### Bug Fixes In test.13

14. **Paid-at-session review persistence and approval** — Approved paid-at-session sessions reload with a payment-ledger summary showing the stored amount, date, method, allocation state, and optional reference/admin fields. Completed paid-at-session reviews approve normally even when the cancellation-billing field is hidden; the backend normalizes that completed-session treatment to billable. If the paid-at-session detail form has already been saved and collapsed, approval reuses the stored payment detail instead of sending blank fields. Approval creates or validates one provenance-linked payment/allocation idempotently, stages the session charge, and links the payment to the invoice line.
15. **Chronological invoice line order** — Draft editor rows, in-app HTML previews, exact PDF previews, finalized PDFs, and canonical invoice serialization now order session lines by service date, source start time, and stable line UUID rather than import, approval, insertion, or row order.
16. **Model-backed HTML invoice preview restored** — Draft, finalization, and finalized/void invoice screens use a clean in-app HTML card built from the current canonical invoice render model. Exact PDF open/download/print actions remain available, and the stored PDF remains the official customer-facing artifact.
17. **Invoice and review layout polish** — The Review queue uses the required Status, Date, Day, Time, RAW CLIENT, Clients, Duration, Rate, Review order and shows the original raw calendar title in the RAW CLIENT column. The draft invoice editor separates Date and Participants. The invoice library exposes only Status and Service Period filters, dynamically lists current service periods, shows filtered Draft/Finalized counts and totals, and sorts by Bill To/client first name.
18. **Invoice header presentation** — Draft previews, finalization previews, and finalized PDFs show the invoice header as `INVOICE`, an unlabeled uppercase short invoice date, and an unlabeled invoice number or draft placeholder. Billing Period is not displayed in the invoice header.
19. **Payments period filtering** — The Payments screen now filters Outstanding, Paid, and All Payments by Invoice Period rather than invoice date. Outstanding and Paid invoice tables display Invoice Period, rows sort by Bill To/client first name, and paid-at-session posted payments appear in the Paid tab as session-payment rows. Current paid-at-session records also stage to invoice lines without changing finalized invoice history.
20. **Reports browser smoke** — `/reports` and `/api/reports` were verified in a real browser during release prep after the local debug session; report metadata loads and cards render.
21. **Beta invoice polish** — Draft invoices can be batch-printed as a draft packet, edited inline for Bill To/File Under/delivery scope, and corrected back to linked approved sessions only with an explicit reason. Finalization repair actions return to the same invoice after missing billing contact details are saved.
22. **Verified backup workflow** — App-launch daily backup, manual backup, migration backup, operational sync/rebuild backup, and finalization/void backup paths now use the verified backup module with manifests, retention, optional private-config copy, and optional secondary copy.

### Bug Fixes In test.12

1. **Duplicate Billing Relationships display suppression** — The Billing Relationships directory no longer shows an implicit/session-derived self-pay row alongside an existing canonical active Billing Relationship for the same person. One visible active row is shown per actual Billing Relationship. Canonical account wins: when a canonical active account exists, the shadowed implicit row is suppressed while the Edit action and canonical `account_id` are preserved. No data merge, cleanup, or account creation is performed. The defect was display-only; no real duplicate active `client_accounts` rows existed.

### Bug Fixes In test.11

1. **Weekday column in Review queue** — Review queue now shows a short weekday abbreviation (Mon–Sun) as a visual reminder for weekend sessions.
2. **Weekend/evening custom-rate matching** — Manually selecting a weekend or evening billing session type now correctly propagates the `time_category` to rate suggestion, matching person exceptions and participant-combination exceptions at the correct tier.
3. **Custom rate creation** — New custom rates save immediately to SQLite, appear in the rate list, persist after refresh, and participate in Review rate matching.
4. **Edit Session (no reason required)** — Eligible approved sessions show an Edit Session button. Clicking it moves the session back to Review with no prompt. Preserved: participants, Bill To, Billing Relationship, duration, session type, time category, approved rate, payment status. Draft invoice line is removed and the draft total recalculated atomically. A system audit entry is written. Blocked cases return a sanitized reason without partial changes.
5. **Billing Relationship delete/archive** — Unused relationships without billing history may be permanently deleted. Relationships with protected billing history are archived; historical invoices and approved records retain their references.
6. **Self-pay Edit** — Self-pay rows now show Edit. Clicking it opens the canonical account editor, initializing the relationship on first access through the existing duplicate-safe setup service.
7. **Billing Relationships dedicated route** — The sidebar Billing Relationships nav item now uses `#billing-relationships` and keeps its active state. It does not fall back to Clients.
8. **Canonical relationship access** — All entry points (Billing Relationships page, payer person, covered-client person, Review modal, self-pay row) resolve to the same canonical `account_id`.
9. **Review relationship deep-linking** — Open Billing Relationship Record from Review initializes the canonical relationship when none is already stored and opens the account editor directly. Close/save returns to the same Review session.
10. **Active-tab preservation** — Closing or saving editors returns to the originating tab (Clients, Billing Relationships, person record, or Review) rather than defaulting to Review.
11. **Write-token messaging** — Missing or expired write token returns `Write access expired. Refresh Jordana Billing and try again.` instead of a generic `Forbidden.`.
12. **SSL blank-env handling** — Blank `SSL_CERT_FILE` and `REQUESTS_CA_BUNDLE` values are treated as unset before sync requests. Valid nonblank paths are preserved.
13. **Signing/notarization preparation** — `scripts/sign_and_notarize_release.sh` added for supervised Developer ID signing. Included in the release payload via `build_release.sh`.

### Bug Fixes Inherited from test.10

1. **Composite cursor ordering fix** — sync cursor comparison now correctly handles rows with equal `ingested_at` values by using `snapshot_key` as a tiebreaker.
2. **Flaky test fix** — `test_07_health_endpoint` now includes a kill fallback on timeout.

### Bug Fixes Inherited from test.9

1. **In-app Quit** — visible sidebar Quit safely stops sync work and the local server.
2. **Installer stale-runtime hardening** — installation reads and force-reinstalls the exact app wheel from the manifest, verifies payload and installed file checksums, imports installed build info, launches the app, and confirms the running server build ID.
3. **Rollback-safe updates** — an already-running Jordana Billing server is coordinated before replacement, unrelated port owners are refused, and the prior app/runtime is restored if verification fails.
4. **June reconciliation workflow** — dry-run/apply is verified for missing sessions, extra sessions, possible duplicates, edited event versions, excluded/non-client billing issues, and approved-session warnings. Missing recovered rows appear in Review and Sessions while unresolved/excluded rows stay out of client reports and invoice staging.
5. **Report filtering** — client-facing session exports exclude unresolved and excluded rows; All Appointments remains the complete audit ledger.

### Prior Test Releases

`v0.1.0-test.14` was built from commit `e31e0e2`. test.15 supersedes test.14 for installation and update testing.

`v0.1.0-test.13` was built from commit `5436468`. test.14 supersedes test.13 for installation and update testing.

`v0.1.0-test.11` was built from commit `7bcb8d3`. test.12 supersedes test.11 for installation and update testing.

`v0.1.0-test.10` was built from commit `424cda3`.

`v0.1.0-test.8` was built from commit `d97d6babc2278bd1e19fbc36319d65acce24fbb4`. Its DMG payload was correct, but supervised installation showed that stale installed runtime code could remain when multiple releases shared package version `0.1.0`. test.10 superseded test.8.

`v0.1.0-test.7` was built from commit `179da1fe14ac1fd56ed1e6b939b34fafe7299760` but was never published.

The prior installed-smoke baseline remains `v0.1.0-test.6` from commit `0dec58b6bf5ab35e2d48600b57fec83a477e304d`, which preserved existing private configuration and SQLite data during the brooketest upgrade installation and passed the major Billing Relationship, filing-owner, delivery-contact, invoice, and data-preservation workflows.

An earlier test.6 artifact built from commit `6c3dbab` using Python 3.11 was rejected and was not published or distributed. It must not be used.

## Controlled Beta Decision

The test.11 artifact may be installed on Jordana's Mac for a controlled June-invoice beta when all of the following are true:

1. Brooke has a verified backup of the source operational database.
2. The private `.env` and SQLite database are transferred separately through a direct or encrypted method.
3. Transfer checksums and `PRAGMA integrity_check` pass.
4. The Mac has the Python 3.14 family required by the release manifest.
5. Brooke is present for installation and the first operational smoke path.
6. Jordana reviews every session and invoice before approval or finalization.
7. The prior Mac and source backup remain intact until the new installation has completed the June billing cycle successfully.

The beta is not an authorization to delete the original operational database, source backup, or prior working installation.

## Beta Smoke Path

After installation:

1. Launch the installed app by double-clicking.
2. Confirm the existing database and private configuration were preserved.
3. Run Calendar Sync and confirm it does not duplicate snapshots or sessions.
4. Review one June session and save Participants, Bill To, and Session Draft.
5. Approve the session and confirm the overlay closes and the item cannot be submitted again.
6. Open the resulting draft invoice.
7. Review the canonical draft PDF.
8. Confirm filing owner, delivery method, line items, rates, and total.
9. Finalize one disposable or carefully verified invoice.
10. Open the stored canonical PDF from the expected client/month folder.
11. Record or apply a payment through the supported workflow.
12. Restart the Mac and confirm the same records remain visible.

## Known Beta Friction

### Unresolved Client Refresh

An unknown client may initially display safe fallback values such as Standard 60. After Jordana confirms and saves the client identity, she may need to refresh or reopen the session before the final duration, time category, and related defaults appear.

Do not approve the session until the refreshed values are visible and correct. Automatic reparse/refresh after client confirmation remains a future UX improvement.

### Delivery Is Not Automated

The application prepares and files invoices but does not send or track delivery by email or mail. Jordana must distribute finalized invoices outside the application.

## Remaining Narrow Follow-Up

### Before Final Production Declaration

1. Complete and record the full clean-Mac acceptance evidence: restart, duplicate launch, cross-user port ownership, unrelated port conflict, missing config, missing database, reinstall preservation, uninstall preservation, and rollback behavior.
2. Add the specific regression test proving a failed finalization rolls back a delivery-method auto-sync performed inside the same transaction.
3. Confirm the repository's sanitized GitHub Actions workflow is enabled and recording successful status checks on current pushes.
4. Implement automatic candidate reparse/refresh after client confirmation.
5. Reconcile any future documentation immediately after application or release changes.

### Later Enhancements, Not June-Beta Blockers

- Invoice email/mail sending and delivery tracking
- Credits, refunds, and write-offs
- Automated multi-invoice payment allocation
- Formal reconciliation and month-close workflow
- Historical paid-at-session apply mode
- Polished management dashboard
- Notarized installer
- Bundled Python runtime
- Formal client-versus-non-client schema distinction
- Automatic payer classification

## Privacy And Data Safety

Never commit or publish:

- live SQLite databases
- private `.env` files or credentials
- raw calendar exports or private spreadsheet exports
- invoices, receipts, reports, or payment records
- logs containing real names
- screenshots containing private information
- backups
- real diagnosis codes
- private branding or transfer packages

A production or beta handoff must preserve the operational SQLite database. Google Sheets can reconstruct raw calendar evidence, but it cannot reconstruct reviewed people, billing relationships, approved rates, invoices, payments, receipts, filing choices, or audit history.

## Verification Commands

From a clean development checkout:

```bash
PYTHONPATH=app .venv/bin/python -m unittest discover -s tests
scripts/run_acceptance_test.sh
scripts/git_safety_check.sh
scripts/privacy_check.sh
```

Acceptance imports must use the supplied temporary-database workflow and must never target the operational database casually.

## Start Of Future Development Round

Before changing code:

```bash
pwd
git status --short --branch
git rev-parse HEAD
git rev-parse origin/main
git log -1 --oneline
```

Then read `AGENTS.md`, this document, `docs/HANDOFF_TO_JORDANA_MAC.md`, `docs/PRIVATE_DATA_TRANSFER.md`, `docs/FRESH_INSTALL.md`, `docs/PRODUCTION_PACKAGING.md`, and `docs/TEST_MAC_ACCEPTANCE.md`.

Do not restart the architecture. Continue from the current implementation and choose the smallest safe change.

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
