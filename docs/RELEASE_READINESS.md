# Release Readiness — ASAA — Enterprise Project Integration Platform

**Review date:** 2026-12-14  
**Evidence branch/head:** new / eaae659db2fff6f2f879dcfdff4c956a1672d815  
**Overall assessment:** **NO-GO — automated validation is strong, but production and owner-acceptance gates remain open.**

## Update — 2026-12-30

**Not a full GO:** signed-in workflows and business acceptance are open. Version `8921aaa2` was promoted to `main` on 2026-12-30 with owner approval. It is live. Automated tests in CI: 1,409 passed, 0 failed, 97 skipped (API, web and browser). Automatic invitations and company e-mail are switched off. What is finalised, tested and still pending is listed in [PROJECT_STATUS.md](PROJECT_STATUS.md#testing-status--2026-12-30). Where the gate table below differs, this update is newer.

## Going back from migration 0038

Applies to the first release that contains data protection (`0038_data_protection`).

- **An older API image does not start on this database.** `scripts/render-start.sh` runs `alembic upgrade head` first, and an older image does not know revision `0038`, so it stops there. Redeploying the previous version on Render is therefore not a rollback by itself. Prefer a fix in a new version.
- **A downgrade deletes data.** `alembic downgrade 0037_access_requests` drops `privacy_notices`, `privacy_notice_acceptances`, `privacy_retention_periods`, `privacy_requests` and `privacy_legal_holds`. Legal holds, requests, their outcomes and the confirmations are then gone. The records that an erasure deleted do not come back either.

If going back cannot be avoided:

1. Stop changes: suspend the API service.
2. Back up the whole database (`python scripts/backup_restore.py backup`) and, separately, the five tables (`pg_dump --data-only --table='privacy_*'`). Check that both files can be read, and store them as securely as the database.
3. With the **new** version's code, run `alembic downgrade 0037_access_requests`.
4. Deploy the older version.
5. After upgrading again, load the five tables from the backup before anyone approves an erasure. Without them no legal hold blocks it.

Before the release, take the backup of step 2 as well, and note the version that is live.

| Gate | State | Evidence |
|---|---|---|
| Scope and requirements | PARTIALLY COMPLETE | Five epics are registered; complete acceptance mapping and scope freeze remain open. |
| Development | PARTIALLY COMPLETE | Core API/web/DB paths are exercised; enterprise domain and live integrations remain incomplete. |
| Automated testing | VERIFIED COMPLETE for current CI scope | API 49092116685, PostgreSQL 49092116750 and Web 49092116658 passed on the evidence head. |
| Automated dependency security | VERIFIED COMPLETE for current CI scope | API and web dependency audits passed in the above runs. External alert dashboard: NOT VERIFIED. |
| CI and artifact/rehearsal | VERIFIED COMPLETE for current CI scope | Deployment rehearsal 49092116725 passed and uploaded a result artifact. No production deployment occurred. |
| Operations and recovery | IMPLEMENTED BUT NOT VERIFIED | PostgreSQL backup/restore passed in CI; production monitoring, RPO/RTO and incident exercise remain open. |
| Rollback | NOT VERIFIED | Production rollback/recovery drill not evidenced. |
| Owner approval | NOT STARTED | No exact release-candidate approval evidence. |
| Jenkins | NOT VERIFIED | No connected Jenkins execution evidence was available. |

## Release decision

Do not release or deploy. The current new-head automated workflows pass, but production identity, business UAT, operations, recovery targets and owner approval are not complete. Promotion follows owner-controlled new → dev → main; no promotion was performed here.


## Monitoring addendum — 2026-12-15

**Current decision remains NO-GO.** No qualifying 2026-12-14 implementation or release evidence was found. Current PR #55 is open on `fix-render-blueprint` (head `6b02f794e8912822b817f8af585394694d6006f3`); Organization gates run 49382072596 passed, but application checks, actual deployment, runtime health and owner release approval are NOT VERIFIED. Existing production identity, business UAT, operations and recovery gates remain open.

## Monitoring addendum — 2026-12-16

**Decision remains NO-GO.** During 2026-12-15, PR #55 added a Render region setting and passed only Organization gates run 49382072596 (01:43 IST). The PR remains open; ASAA application CI, actual provisioning, deployment, runtime health and owner approval are NOT VERIFIED. No GitHub release or deployment occurred. Production identity, business UAT, operations, recovery targets and owner approval remain release gates.


## Code sync addendum — 2026-12-19

**Decision remains NO-GO.** PRs #55, #58, #59 and #62 merged into `new`; push CI on code head `08781dc` passed (Web 50388516545, API 50388516832, PostgreSQL 50388516630). The Render blueprint has not been connected, so no hosted deployment, runtime health or rollback is evidenced. The post-deploy smoke workflow (`release-smoke.yml`) exists but has no recorded run against a deployed API. Owner approval remains NOT STARTED.


## Monitoring addendum — 2026-12-19 (reporting window 2026-12-18)

**Decision remains NO-GO for a full ASAA platform release.** The static Vercel portal is deployed and READY (`dpl_GuoGBvjaCvkq9QANPmWJkWBTrGnu`, main SHA `7534969b`), and current-main API/Web/PostgreSQL CI passed. The Render API host and Auth0 development tenant are NOT VERIFIED for production use; the promotion head's API/PostgreSQL retention assertion failed, and promotion gates failed despite merges. Real identity-provider acceptance, business UAT, production operations/RPO/RTO, rollback, exact-candidate owner approval and Jenkins execution remain NOT VERIFIED. Nexus remains paused paid integration, not a blocker.
