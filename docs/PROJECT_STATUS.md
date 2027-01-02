# ASAA — Enterprise Project Integration Platform — Project Status

**Review date:** 2026-12-14  
**Reporting window:** 2026-12-13 00:00–23:59 Asia/Kolkata  
**Working branch:** new  
**Code evidence head before this documentation update:** eaae659db2fff6f2f879dcfdff4c956a1672d815

## Testing status — 2026-12-30

This is the current status. Older sections below are kept as history. Results come from the organization-wide test audit of 2026-12-29, the releases of 2026-12-30 and the CI runs named here. Feature counts come from [CAPABILITY-REGISTER.md](CAPABILITY-REGISTER.md); they were not recounted on 2026-12-29.

| Measure | Result |
|---|---|
| Release on `main` | `8921aaa2` (2026-12-30); later commits change documentation only |
| Live on | API on Render, web on Vercel |
| Automated tests | In CI on the released commit: API 1,017 passed, 30 skipped; web 225 passed; browser end-to-end 167 passed, 67 skipped across Chromium, Firefox, WebKit and two phone profiles; 0 failed. The PostgreSQL job runs the API tests again: 1,030 passed, 17 skipped |
| Coverage | API 90%, web 50% of statements (measured on 2026-12-29, before the newest features) |
| CI | API quality 52719511538, PostgreSQL 52719511458, Web 52719511557: all passed |
| Features | 41 implemented with passing tests, 37 partly built, 4 built but awaiting live verification, 40 not built (122 rows) |

### Finalised

On `main`, covered by checks, and confirmed working where it runs.

- Single sign-on through the `asaa1229` Auth0 organization: the owner signed in at 15:58 UTC and `/api/v1/me` answered 200.
- Reading suppliers, purchase requests, customers, invoices, receipts, expenses and timesheets with the ASAA Owner role: all seven answered 200.
- Public pages, health and readiness on the live site.

### Implemented and tested

On `main` with passing automated tests. Not yet confirmed by use on the live system.

- Attendance corrections can no longer create overlapping work records (409).
- A rejected timesheet can no longer be resubmitted over another for the same period (409).
- The 41 Implemented rows in the capability register, including the general ledger.
- Load and spike runs of the API.

### Tested in a real browser on 2026-12-29, released the same day

Run against a local copy with temporary data and three separate test users, at 1280 px and 375 px. Released to `main` as `d78ffd40` on 2026-12-29. The owner confirmed on the live site that adding an employee works and that Payables and Receivables load; the full workflows have not been repeated there.

- People: add an employee with a job role and department, promotion, onboarding, leave, shift, roster and asset.
- Payables: supplier, purchase request, purchase order, goods receipt, supplier invoice, match, approval, payment batch and recorded payment.
- Receivables: customer, invoice, receipt, allocation, credit note, debit note, refund, dispute, statement and ageing.
- Fixed: the receipts list returned a server error as soon as one receipt had nothing allocated to it.

`ASAA_AP_AP_MATCH_TOLERANCE_AMOUNT` is set to 0.00 on the live server (2026-12-29), so a supplier invoice must match its order exactly. The organization time zone still has to be saved under Organization & entities before ageing reports work. Payment batches and refunds each need three different people.

### Per-page creation and time zones, released 2026-12-30

On `main` as `072e60ad`. Tested with a local copy in a real browser (all 73 pages at 1280 and 375 px, and saving an employee, engagement, service, project and meeting). Not yet repeated signed in on the live site.

- "Create new" offers only the records of the current page. HR pages add the other HR records, the overview lists everything by area, and pages with nothing to create have no button. What the account may not use is left out.
- New forms for services and client engagements, which the API already supported; projects need an engagement.
- Employees can have their own time zone, suggested from the work location (migration `0036`). It decides the attendance day; without one the organization's zone applies. Only known zones are accepted.
- The organization profile proposes a time zone. Editing a saved profile was refused by the server because unknown fields were sent; fixed.
- Editing a second employee without an employee code caused a server error; fixed.
- Forms used the UTC date, which is the previous day in India before 05:30; they now use the local date, and HR date checks use the organization's.
- Calendar & meetings has a call planner, and meeting records store a start time, length and zone.
- Links in organization invitation e-mails now complete sign-in to the right organization.

### Pages by role, logins for new employees and company e-mail, released 2026-12-30

On `main` as `cdc12b03`. Tested with a local copy in a real browser (each role opens every page of its menu at 1280 and 375 px, and one run from hiring to a manager's leave decision). On the live site, the portal loads without errors, the sign-in button reaches the identity provider, and the new endpoints refuse requests without a login. **Not yet tried signed in on the live site.** Automatic invitations are tested against a fake Auth0 only and are not connected to the real one.

- The menu, the overview and the quick actions show only what the signed-in role includes. This is presentation: the API still checks every request. The preview without sign-in still shows everything.
- Seven roles, defined in `asaa_identity/access_roles.py`: Employee, Manager, HR, Receivables, Payables, Finance, Approver. The eight Auth0 roles, Owner included, were created or updated from that list on 2026-12-30 and read back to confirm. People already signed in get the change at their next sign-in.
- My work: own details, leave requests and balances. My team: direct reports (from the employment record) with leave, timesheet and expense decisions. HR permissions for leave cover everyone, so employees and managers have separate ones.
- Logins & roles: HR asks for a login while adding an employee. The Employee role needs no approval; every other role and every role change needs the owner. Nobody decides about their own access, and the Owner role cannot be given out.
- With Auth0 connected, invitations, role changes and the removal of leavers happen by themselves. **Off until the settings in `.env.example` are set**; until then approved requests wait.
- Company e-mail addresses (`first.last@company-domain`): **paused**. The owner enters the domain and turns it on under Logins & roles. ASAA makes the address, not the mailbox.
- Migration `0037` adds two tables.

### Clearer screens and real overview figures, released 2026-12-30

On `main` as `8921aaa2`. Tested with a local copy in a real browser as five roles. The live pages load without errors at 1280 and 375 px. Not yet tried signed in on the live site.

- Text is at least 12 px, with clearer fields, status colours and spacing. On phones, tables become labelled cards.
- The overview shows unpaid customer invoices by how late they are. This replaced an illustrative chart that was not based on records.
- The bell counts the requests that wait for the signed-in person's decision and opens them. Help explains the open page, and "On this page" jumps to a section.
- Lists loaded 50 records without saying so; they now load up to 200, and the overview says when there may be more.

### Data protection, implemented, not released

Tested locally on SQLite and PostgreSQL and in a real browser at 1280 and 375 px. **No privacy notice is shown until the owner has completed, reviewed and published the text.** Nothing here is legal advice.

- Privacy notice (`/api/v1/privacy`, page Privacy & data retention): HR edits a draft, only the owner publishes it, every version is numbered, and each person's confirmation is recorded. A new version asks everybody again. The confirmation shows that the notice was given; it is not consent.
- My work: a person asks for a copy, a correction or erasure of their own data and follows the answer.
- Export: HR downloads everything ASAA holds about one employee as a file, checks it and hands it over. Other people's ids and legal holds are left out.
- Erasure: one person sends it, another one approves it; the person concerned can do neither. It is refused while a legal hold is active, while the person works here, or while a login, expense claim or payroll run is still open. Name, contact details, sign-in link and messages are always erased. Payroll, time and finance records are never deleted, only unlinked from the name; notes in them are cleared, except the text that proves a payment or purchase. Documents, employment, leave and attendance records are deleted only after a retention period that the owner has set. The day the person left is kept until the last of these periods has passed. The result lists what was kept, why, and where text can still name the person.
- Nobody answers their own request or exports their own data: notes in a copy can be about other people, so a colleague checks it first.
- Not covered: the account at the login provider, files that a document, receipt or task points at and links that are kept, the text of paid claims, purchases, tasks and comments, database backups, names typed into register entries, the audit trail, legal holds or the erasure decision, and people who are customers or suppliers. The page lists these for each erasure, except customers and suppliers.
- Migration `0038` adds five tables. Going back to an older version needs care: see [RELEASE_READINESS.md](RELEASE_READINESS.md#going-back-from-migration-0038). New permissions are in `asaa_identity/access_roles.py`; the Auth0 roles need them before the page works. Reading and confirming the notice needs no permission.

### Implemented, testing pending

- Creating, approving and changing records while signed in to the live site.
- The menu and pages of each role, signed in on the live site.
- Automatic invitations against the real Auth0. Whether the current Auth0 plan allows the connection is not confirmed.
- HR, payroll, supplier, receivables and reconciliation acceptance by the business owner.
- An endurance (long-duration) load run.
- The rows marked Needs Verification in the capability register.
- Code scanning and Dependabot alerts: both are off, an owner setting.
- A rollback drill in production.

### Not implemented or not complete

- 40 benchmark capabilities, mostly manufacturing, payroll and finance rows, and the unfinished parts of 37 more.

## Progress

**Current evidence-based progress: 55.0%** across five registered epics.

Scoring: VERIFIED COMPLETE = 1.00; IMPLEMENTED BUT NOT VERIFIED = 0.75; PARTIALLY COMPLETE = 0.50; NOT STARTED = 0; BLOCKED = 0. Each registered epic is equally weighted. Progress is an implementation-coverage indicator, not release approval.

Calculation: (4 × 0.50 + 1 × 0.75) / 5 = 55.0%. Previous estimates are historical and are not comparable to this evidence-based baseline.

## Component status

| Epic | State | Evidence / remaining acceptance |
|---|---|---|
| ASAA-EPIC-01 — Enterprise platform foundation | PARTIALLY COMPLETE | API, web and PostgreSQL integration suites pass; enterprise identity, complete domain coverage and production operation remain open. |
| ASAA-EPIC-02 — People and organizational operations | PARTIALLY COMPLETE | API and PostgreSQL tests pass; real identity-provider, HR/payroll UAT and operational acceptance remain unverified. |
| ASAA-EPIC-03 — Finance and business operations | PARTIALLY COMPLETE | API quality and database integration pass; finance workflow acceptance and business UAT are not evidenced. |
| ASAA-EPIC-04 — Integration and governance | PARTIALLY COMPLETE | Ecosystem registry integration for CONFIGURATION/CLOUD and request-ID propagation merged; full consumer runtime acceptance remains open. |
| ASAA-EPIC-05 — Quality, delivery and operational readiness | IMPLEMENTED BUT NOT VERIFIED | Current CI, dependency audit, E2E, migration, backup/restore and deployment rehearsal pass; production rollout, RPO/RTO and owner acceptance are absent. |

## Previous-day activity — 13 December

- GitHub activity: 7 commits on new; 5 merged PRs (#50–#54).
- PR #54 merged from fix-ecosystem-registry-tracing into new at 14:50:55 IST. Merge commit: eaae659db2fff6f2f879dcfdff4c956a1672d815. Change: register CONFIGURATION and CLOUD in the ecosystem and forward X-Request-ID on status probes.
- PRs #50–#53 also merged during the reporting window for baseline documentation and branch synchronization. PR #50's change-control check failed because owner-authorized-promotion was absent; see governance risk below.
- No issues or PRs remain open in the current snapshot.

## CI evidence

All four current new-head workflows passed on code head eaae659db2fff6f2f879dcfdff4c956a1672d815:

- API quality: run 49092116685 — PASS; API compile/tests, migration upgrade/downgrade and Python dependency audit.
- PostgreSQL integration: run 49092116750 — PASS; complete API/integration suite, migrations, backup/restore, readiness and load budget.
- Web CI: run 49092116658 — PASS; lint, identity transport tests, accessibility tests, production build, dependency audit and browser E2E.
- Deployment rehearsal: run 49092116725 — PASS; rehearsal result artifact uploaded. This is not a production deployment.

The reporting-window Actions query returned 12 runs: 9 success and 3 failure. The failures were Organization gates/change-control checks on earlier promotion/baseline PRs, not failures of the four current new-head application workflows. PR #50's run 49018605116 failed because the new-to-dev promotion lacked the required owner authorization label and its body omitted required sections.

## Current-state snapshot

- Repository: public, unarchived; default branch main.
- Standard branches present: fix, test, new, dev, main.
- Branch heads at code-evidence snapshot before this documentation-only update: main da2e57c10b849215a4750ec04507e26710a403a4; dev 832af1ee549696bd7040f124baee8bccd7565fe4; new eaae659db2fff6f2f879dcfdff4c956a1672d815; fix and test both 8f50711d4bcd8f06dbc3820c1127ac7616f0d302.
- Open issues: 0. Open PRs: 0. GitHub releases: none.
- Automated dependency audits passed on the current new head. Dependabot/code-scanning alert dashboard access was not available in this inspection: NOT VERIFIED.
- Detailed branch-protection rules and mandatory review/status-check enforcement: NOT VERIFIED.
- Jenkins execution: NOT VERIFIED; no connected Jenkins evidence was available.
- No deployment or release was recorded.

## Highest-impact remaining work

1. Complete identity/SSO/MFA integration and real-user acceptance.
2. Finish finance and people workflow UAT with named business acceptance evidence.
3. Verify ecosystem consumers end-to-end, including Configuration and CLOUD service discovery.
4. Define production monitoring, secrets, RPO/RTO, restore ownership and incident procedures.
5. Obtain release approval for an exact candidate after all mandatory gates pass.

Branch promotion remains owner-controlled and is not a project blocker. Paid Nexus integration remains intentionally paused and is not a blocker. No promotion, merge, deployment, setting change or implementation change was performed by this monitoring update.


## Monitoring addendum — 2026-12-15

**Previous-day window:** 2026-12-14 00:00–23:59 Asia/Kolkata. No qualifying commits, merges, PR/issue changes or Actions runs were found in that window. The application-code evidence head remains `f21c7d0ff29a4ce4712d82b30f2bc62799d6210a`; the `new` branch now contains this monitoring addendum as documentation-only commits. No application-code change was detected. The 55.0% score and all five epic states remain unchanged.

**Current-state snapshot (2026-12-15 08:17 IST):** PR #55 is open from `fix-render-blueprint` to `new`, head `6b02f794e8912822b817f8af585394694d6006f3`, adding the Singapore region to the Render blueprint. It was created on 2026-12-15 at 01:43 IST, outside the reporting window. Organization gates run 49382072596 passed; this is not an application deployment or runtime verification. No release or deployment is recorded.

## Monitoring addendum — 2026-12-16

**Reporting window:** 2026-12-15 00:00–23:59 Asia/Kolkata. Five documentation-only commits advanced `new` from application evidence head `f21c7d0ff29a4ce4712d82b30f2bc62799d6210a` to `e38b2ad1bbc882037f148bf2de788440fa2eea26`. Comparison confirms only `docs/EPIC_STATUS.md`, `docs/PENDING_WORK_REGISTER.md`, `docs/PROJECT_STATUS.md` and `docs/RELEASE_READINESS.md` changed. No application implementation commit, issue update or merge occurred.

PR #55 was opened at 01:43 IST from `fix-render-blueprint`, head `6b02f794e8912822b817f8af585394694d6006f3`; it adds the Singapore region to the Render blueprint. Organization gates run 49382072596 passed at 01:43 IST. No ASAA application CI, deployment or runtime check ran on this PR or final documentation head. The 55.0% score and all five epic states remain unchanged.

**Current-state snapshot (2026-12-16 08:50 IST):** PR #55 remains open; no issues are open. The standard branches remain present. No GitHub release or deployment is recorded; Jenkins and detailed branch-rule enforcement remain NOT VERIFIED.


## Code sync addendum — 2026-12-19

Code merged into `new` since evidence head `eaae659` (all four PRs are now merged; PR #55 is no longer open):

- PR #55 (merged 2026-12-17 01:50 IST, `ec2acdb`): Render Blueprint on the free plan in the Singapore region, next to the Neon database. Pull-request runs on `ec2acdb` (2026-12-18, 50360722018 and 50360722069) failed API quality and PostgreSQL integration; PR #58 then fixed a date-dependent retention test (the link between the two was not verified from the job logs).
- PR #58 (2026-12-19 01:18 IST, `353828b`): retention CLI test creates its recent event relative to today.
- PR #59 (2026-12-19 01:33 IST, `7955eba`): SSO accepts an issuer that ends with a slash.
- PR #62 (2026-12-19 02:37 IST, `08781dc`): Render starts the API through `apps/ap-api/scripts/render-start.sh`.

On code head `08781dc`, push runs ASAA Web CI 50388516545, API quality 50388516832 and PostgreSQL integration 50388516630 passed. Organization gates failed on the PRs for #55, #59 and #62 (change-control); deployment rehearsal did not run (no `deploy/` change). No deployment, release or live Render service is evidenced.

The 55.0% score and the five epic states are unchanged: none of these changes crosses an acceptance threshold. The repository now has seven GitHub workflows (Web CI, API quality, PostgreSQL integration, monitoring rules, deployment rehearsal, post-deploy smoke test, Organization gates); see `README.md`. A root `README.md` documents setup, commands and the API surface.


## Monitoring addendum — 2026-12-19 (reporting window 2026-12-18)

- Previous-day activity was limited to opening PR #56 (`new → dev`) and PR #57 (`dev → main`) at 23:58 IST. No commits, issue changes, merges, releases or deployments occurred within the 2026-12-18 window. PRs #56/#57 merged on 2026-12-19 at 00:45–00:46 IST, outside the window.
- CI started in the final minute on `new` SHA `ec2acdb956055eb9bb45b76169e55d1d6a35a21a`: Web CI #174 / run 50360722139 passed; API quality #271 / run 50360722018 and PostgreSQL integration #142 / run 50360722069 failed the same retention CLI assertion (expected “removed 1 event(s)”; actual “removed 2 event(s) from 1 organization(s)”; 827/837 passed, 27/17 skipped). These test results finalized after midnight IST. Organization gates #49/#50 (runs 50360723104/50360728116) failed for missing `owner-authorized-promotion` and incomplete PR body sections.
- Current snapshot (2026-12-19): `new` head `70709882` (documentation capability backlog; no Actions run on this exact SHA), `dev` head `049fa960`, `main` head `7534969b`. Current-main API quality #286 / run 50395695927, Web CI #188 / run 50395695720 and PostgreSQL integration #157 / run 50395695736 passed at 03:20–03:26 IST. Vercel production deployment `dpl_GuoGBvjaCvkq9QANPmWJkWBTrGnu` is READY on main at 03:20 IST; preview `dpl_4SaNTPaUkdFBGC7HTzGThetrAc9w` was READY on dev at 23:58 IST.
- PRs #63/#64 merged to dev/main on 2026-12-19 at 03:12/03:20 IST, after the reporting window; Organization gates #57/#58 failed, and their current labels are empty. This is a confirmed change-control exception; exact classic branch-protection settings remain NOT VERIFIED.
- Vercel production client configuration points to `asaa-api.onrender.com` and an Auth0 development tenant. The Render blueprint states that no service is created until the owner connects it; API runtime and production identity configuration are NOT VERIFIED. Overall progress remains 55.0%; full release remains NO-GO.
