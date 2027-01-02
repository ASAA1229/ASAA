# ASAA Capability Register

**Measured:** 2026-12-20 on branch `fix-erp-capability-register` (cut from `new` at `88136e7`, plus the general ledger added in the same change).
**Benchmarks:** SAP S/4HANA, Oracle ERP Cloud and Dynamics 365 (FIN, SCM, MFG); Workday and Keka (HR, PAY, including Indian statutory payroll); Salesforce and Zoho One (CRM); ServiceNow and Jira (ITSM, PRJ); the same suites for GRC, BI and platform services.
**Relation to other docs:** [ENTERPRISE_CAPABILITY_BACKLOG.md](ENTERPRISE_CAPABILITY_BACKLOG.md) is the target backlog (epics), and [EPIC_STATUS.md](EPIC_STATUS.md) holds the earlier epic-score baseline. This register is the row-level evidence view. It does not replace either of them, and its percentage is separate from the 55.0% epic baseline.

## Rules used

- **Implemented**: code is on the branch and automated tests that exercise it pass locally (see "Test evidence"). Live-environment and UAT acceptance are still open for every row. Implemented does not mean production-accepted.
- **Partial**: some of the capability exists in code and tests, but the benchmark capability is not complete. A generic governed register (`/api/v1/registers/{type}`: versioned records with maker-checker review) counts as **Partial** for a domain module, because it stores records but has no domain logic.
- **Missing**: no code. Docs, UI wording or registry entries alone do not count.
- **Needs Verification**: code exists, but its acceptance depends on something these tests cannot show (a live identity provider, a hosted deployment, Jenkins).
- **Broken**: code exists and fails. No row is Broken at this measurement.
- **Planned**: not used in this measurement. Unbuilt rows are Missing, whatever the docs say.
- Priority: P0 blocks other modules or correctness, P1 is core benchmark breadth, P2 is expected breadth, and P3 is advanced or niche.

## Test evidence (this measurement)

| Suite | Command | Result |
|---|---|---|
| API (SQLite) | `python -m pytest -q` in `apps/ap-api` | 847 passed, 28 skipped, 2 failed. The 2 failures (`test_smoke_and_load_scripts.py`) came from a machine-wide `ASAA_AP_JWT_JWKS_URL` leaking into the spawned API. They fail the same way on unmodified `new` and pass (6/6) with that variable unset |
| API (PostgreSQL 19, local scratch instance) | `ASAA_AP_POSTGRES_TEST_URL=... pytest -k "postgres or migration or ledger"`, then `alembic downgrade -1` and `alembic upgrade head` | 38 passed, 1 skipped; downgrade 0035 to 0034 and re-upgrade succeeded |
| Web unit | `npm test` (node --test + vitest) | 7/7 node tests; vitest 15 files / 107 tests passed |
| Lint / build | `npm run lint`, `npm run build` | pass / pass |
| E2E (Playwright) | not run in this measurement | not evidenced here |

## Register

| ID | Capability | Benchmark | Evidence | Status | Gap | Priority | Depends on |
|---|---|---|---|---|---|---|---|
| ASAA-FIN-01 | Chart of accounts (types, header/postable hierarchy, activation) | SAP FI GL master, D365 main accounts | `apps/ap-api/src/asaa_ledger/`, `tests/test_general_ledger.py` | Implemented | No account groups/templates by country; no alternate (statutory) chart | P0 | - |
| ASAA-FIN-02 | Journal entries: balanced double entry, maker-checker posting, immutability, reversal | SAP FI document posting, Oracle GL journals | `asaa_ledger/api.py`, `tests/test_general_ledger.py`, DB check `ck_gl_line_one_side` (`tests/test_migration_0035_general_ledger.py`) | Implemented | No recurring or accrual journals; no attachment of source documents | P0 | FIN-01, FIN-03 |
| ASAA-FIN-03 | Accounting periods: open, close (blocked by drafts), reopen with reason | SAP posting periods, D365 fiscal calendars | `asaa_ledger/api.py` periods, `tests/test_general_ledger.py` | Implemented | No fiscal-year object, no year-end close or retained-earnings roll-forward, no per-module period status | P1 | FIN-01 |
| ASAA-FIN-04 | Trial balance and account ledger (running balance) | All ERP GL reporting | `GET /api/v1/gl/trial-balance`, `GET /api/v1/gl/accounts/{id}/ledger`, tests | Implemented | No comparative periods; no export | P0 | FIN-02 |
| ASAA-FIN-05 | Financial statements (income statement, balance sheet) | SAP/Oracle financial statement versions | `GET /api/v1/gl/financial-statements`, test `test_account_ledger_running_balance_and_financial_statements` | Partial | No cash-flow statement, statement layouts, comparatives or consolidation; earnings shown as accumulated, with no closing entries | P1 | FIN-02 |
| ASAA-FIN-06 | Automatic subledger posting (AP, AR, payroll and expenses to the GL) | SAP account determination, D365 posting profiles | none; journals carry `source_type`/`source_reference` only | Missing | Posting-rule mapping per transaction type and idempotent posting from each subledger event. Needs an owner accounting policy | P0 | FIN-02, owner accounting policy |
| ASAA-FIN-07 | Accounts payable: PO, goods receipt, 3-way match, supplier invoice, payment batches, ageing | SAP MM/FI-AP, Oracle Payables | `asaa_payables/`, `tests/test_business_domains.py`, `tests/test_acceptance_scenarios.py` | Implemented | No GL posting (FIN-06), withholding tax (FIN-12) or debit memos to suppliers | P0 | - |
| ASAA-FIN-08 | Accounts receivable: invoices, receipts, allocation, credit/debit notes, refunds, disputes, ageing, statements | SAP FI-AR, Oracle Receivables | `asaa_ap/ar_*.py`, `tests/test_ar.py`, `tests/test_ar_adjustments.py` | Implemented | No GL posting (FIN-06); no dunning (FIN-09) | P0 | - |
| ASAA-FIN-09 | Dunning and collections | SAP dunning, D365 collections | none (reminders exist only for project deadlines) | Missing | Dunning levels, letters and collection worklists | P2 | FIN-08 |
| ASAA-FIN-10 | Bank payments | SAP payment run, Oracle Payments | `asaa_banking/`, `tests/test_banking.py` | Partial | Dummy mode only (owner decision 2026-11-27); no real bank adapter or payment file formats | P2 | owner activation |
| ASAA-FIN-11 | Bank statement import and bank reconciliation | SAP bank statement, D365 bank reconciliation | none (the "reconciliation" report compares AR receipts with allocations only) | Missing | Statement import, matching rules, reconciliation workbench | P1 | FIN-02 |
| ASAA-FIN-12 | Tax engine (GST, TDS/withholding on vendor payments, e-invoicing) | SAP tax procedures, Oracle E-Business Tax | AP invoice has a manual `tax_total` only | Missing | Tax codes, GST CGST/SGST/IGST split, TDS sections, returns data | P1 | FIN-06, owner tax policy |
| ASAA-FIN-13 | Fixed assets (register, capitalization, depreciation, disposal) | SAP FI-AA, Oracle Assets | none (HR employee-asset custody is not accounting) | Missing | Asset master, depreciation books and methods, disposal posting | P1 | FIN-02 |
| ASAA-FIN-14 | Budgeting and budget versus actual | SAP BPC, Oracle EPM | `budget` register, `budget_variance` section in `asaa_reports/api.py`, `tests/test_workspace_batch3.py` | Partial | No budget control (commitment checks), versions or GL-based actuals | P1 | FIN-02 |
| ASAA-FIN-15 | Financial planning and forecasting | Oracle EPM, Anaplan-style | `scenario` register | Partial | No forecast model or driver-based planning | P2 | FIN-14 |
| ASAA-FIN-16 | Multi-currency: FX rates, revaluation, translation | All ERPs | currencies are kept separate in every report | Missing | Rate tables, realized/unrealized gain-loss, reporting currency | P2 | FIN-02 |
| ASAA-FIN-17 | Intercompany and consolidation | SAP Group Reporting, Oracle FCCS | none | Missing | Entities, intercompany matching, eliminations | P2 | FIN-21 |
| ASAA-FIN-18 | Accounting dimensions (cost centre, project) | SAP CO cost centres, D365 financial dimensions | journal lines carry free-text `cost_center`/`project_code` | Partial | No dimension master, validation or dimension reporting | P1 | FIN-02 |
| ASAA-FIN-19 | Cash management and treasury | SAP Cash Management | derived cash outlook (`asaa_reports`) | Partial | No cash position from bank, liquidity forecast or treasury deals | P2 | FIN-11 |
| ASAA-FIN-20 | Expense claims with policy, review and reimbursement record | SAP Concur, D365 expenses | `asaa_workforce_finance/`, `tests/test_workforce_finance.py` | Implemented | No card feeds or receipt OCR; reimbursement is recorded only | P1 | - |
| ASAA-FIN-21 | Legal-entity accounting (multiple companies per tenant) | SAP company codes, D365 legal entities | ledger is per organization only | Missing | Entity on every ledger object, per-entity periods and reports | P1 | FIN-01 |
| ASAA-FIN-22 | Close management and audit evidence | Oracle close manager, BlackLine | period close blocks Draft journals | Partial | Close checklist/tasks, sign-offs, reconciliation evidence | P2 | FIN-03 |
| ASAA-HR-01 | Employee master and directory | Workday HCM, Keka | `asaa_people/api.py`, `tests/test_people.py` | Implemented | - | P0 | - |
| ASAA-HR-02 | Employment lifecycle (join, transfer, promotion, history) | Workday business processes | `asaa_people/lifecycle.py`, `tests/test_people.py`, `tests/test_employment_department.py` | Implemented | - | P0 | - |
| ASAA-HR-03 | Onboarding (versioned templates, tasks, assignments) | Workday onboarding, Keka | `asaa_people/workflows.py`, tests in `tests/test_people.py` | Implemented | No candidate preboarding portal | P1 | - |
| ASAA-HR-04 | Offboarding (exit checklists, deprovisioning request) | Workday terminations | `asaa_people/workflows.py`, `tests/test_people.py`, `tests/test_identity_sync.py` | Implemented | No full-and-final settlement (PAY-13) | P1 | - |
| ASAA-HR-05 | Leave types, policy, accrual, requests, review | Keka leave, Workday absence | `asaa_people/leave_policy.py`, `tests/test_leave_policy.py` | Implemented | No comp-off or encashment | P1 | - |
| ASAA-HR-06 | Attendance, shifts, roster, holidays, overtime review, corrections | Keka attendance, Workday time tracking | `asaa_attendance/api.py`, `tests/test_business_domains.py`, `tests/test_acceptance_scenarios.py` | Implemented | No biometric/device integration or geo-fencing; the workspace is still marked partial in `inventory.json` | P1 | - |
| ASAA-HR-07 | Recruitment and ATS (requisitions, candidates, interviews, offers) | Workday Recruiting, Keka Hire | `vacancy` register only | Partial | Candidate pipeline, interview scheduling, scorecards, offers | P1 | - |
| ASAA-HR-08 | Performance management (goals, reviews, calibration) | Workday Performance, Keka PMS | `goal` register only | Partial | Review cycles, ratings, calibration, 360 feedback | P2 | - |
| ASAA-HR-09 | Learning management | Workday Learning | none | Missing | Courses, enrolments, completion, certifications | P2 | - |
| ASAA-HR-10 | Benefits administration | Workday Benefits | none | Missing | Plans, enrolment, eligibility, life events | P2 | - |
| ASAA-HR-11 | Employee self-service (payslips, declarations, profile changes) | Keka ESS, Workday mobile | My work page (own details and leave), timesheets, expenses, notification preferences; `asaa_people/self_service.py`, `tests/test_self_service.py` | Partial | No payslip view, tax declarations or profile-change requests | P1 | PAY-10 |
| ASAA-HR-12 | Employee documents and restricted access | Workday documents | `hr/employees/{id}/documents`, `tests/test_people.py` | Implemented | Metadata only; no file storage | P1 | - |
| ASAA-HR-13 | Employee asset custody | Keka assets | `hr/employees/{id}/assets`, `tests/test_people.py` | Implemented | - | P2 | - |
| ASAA-HR-14 | Workforce analytics | Workday People Analytics | `GET /api/v1/reports/headcount`, `tests/test_operational_reports.py` | Partial | Headcount only; no attrition, diversity or cost analytics | P2 | - |
| ASAA-HR-15 | Employee relations cases | ServiceNow HRSD | restricted `er_case` register | Partial | No case workflow beyond register review | P2 | - |
| ASAA-PAY-01 | Compensation records with independent approval | Workday Compensation | `asaa_people/api.py` payroll compensation, `tests/test_people.py` | Implemented | No salary structure templates (PAY-04) | P0 | - |
| ASAA-PAY-02 | Payroll periods, runs, entries, submit/approve/close | Keka payroll, SAP HCM payroll | `asaa_people/api.py`, `tests/test_people.py`, `tests/test_payroll_rules.py` | Implemented | Gross pay is entered, not computed from attendance and leave | P0 | - |
| ASAA-PAY-03 | Configurable deduction/contribution rules (rate, fixed, cap; approved sets) | Payroll rule engines | `asaa_people/payroll_rules.py`, `tests/test_payroll_rules.py` | Implemented | Bases are only gross or fixed; no slabs, wage ceilings on a component, or eligibility thresholds | P0 | - |
| ASAA-PAY-04 | Salary structures and components (basic, HRA, allowances, CTC breakdown) | Keka salary structures | none | Missing | Component definitions, formulas, CTC-to-gross derivation | P1 | PAY-01 |
| ASAA-PAY-05 | EPF/EPS (12% of PF wages, wage ceiling, ECR file) | Keka/greytHR India statutory | none: by design no statutory rate is built in (`payroll_rules.py` docstring) | Missing | Component-based PF wage, ceiling, employer EPS/EPF split, ECR export. Rates need owner/payroll-professional confirmation | P1 | PAY-04, PAY-03 slab/threshold support |
| ASAA-PAY-06 | ESI (eligibility threshold, employee/employer contribution, contribution periods) | Keka India statutory | none | Missing | Threshold eligibility, contribution-period rules, return data | P1 | PAY-04 |
| ASAA-PAY-07 | Professional Tax (state slabs, monthly/annual) | Keka India statutory | none | Missing | Slab basis in the rule engine, state master | P1 | PAY-03 slab support |
| ASAA-PAY-08 | TDS on salary (old/new regime, declarations, proofs, Form 16, 24Q) | Keka/greytHR | none | Missing | Annual projection, regime choice, declarations, challans and returns | P1 | PAY-04, HR-11 |
| ASAA-PAY-09 | LWF, gratuity, statutory bonus | India statutory | none | Missing | Rules, provisions and reports | P2 | PAY-04 |
| ASAA-PAY-10 | Payslips | All payroll suites | none | Missing | Payslip generation and ESS access | P1 | PAY-02 |
| ASAA-PAY-11 | Payroll accounting (journal to GL) | SAP HCM posting | `GET /api/v1/reports/payroll-summary` (totals only); GL now exists | Partial | Payroll-to-GL posting mapping (part of FIN-06) | P1 | FIN-06 |
| ASAA-PAY-12 | Salary disbursement (bank advice/file) | Keka payouts | banking is dummy mode only | Missing | Bank advice export; real payouts need owner activation | P2 | FIN-10 |
| ASAA-PAY-13 | Arrears, loans/advances, full-and-final settlement | Keka | none | Missing | Arrear computation, loan recovery schedules, F&F | P2 | PAY-04 |
| ASAA-SCM-01 | Supplier master, verification, status, duplicate detection | SAP Business Partner, Oracle Suppliers | `asaa_ap/service.py`, `tests/test_suppliers.py` | Implemented | No supplier portal or onboarding self-service | P0 | - |
| ASAA-SCM-02 | Purchase requisitions with approval | SAP MM PR, Coupa | `asaa_ap/purchase_requests.py`, `tests/test_purchase_requests.py` | Implemented | - | P0 | - |
| ASAA-SCM-03 | Purchase orders (review, issue, cancel) | SAP MM PO | `asaa_payables/api.py`, `tests/test_business_domains.py` | Implemented | No blanket/contract POs | P0 | - |
| ASAA-SCM-04 | Goods and service receipts | SAP MIGO | `asaa_payables/api.py`, `tests/test_business_domains.py` | Implemented | Receipts do not update stock (SCM-07) | P1 | - |
| ASAA-SCM-05 | Sourcing: RFQ, supplier quotations, comparison | SAP Ariba, Oracle Sourcing | none | Missing | RFQ, bid capture and award | P2 | SCM-01 |
| ASAA-SCM-06 | Supplier performance and risk scoring | SAP Ariba SLP | none | Missing | Scorecards, risk ratings | P2 | SCM-01 |
| ASAA-SCM-07 | Inventory: item master, stock ledger, movements, valuation | SAP IM, D365 inventory | `inventory_item` register only | Partial | Stock quantities, movements, valuation (FIFO/weighted average), reorder | P1 | FIN-02 |
| ASAA-SCM-08 | Warehouses, locations and bins | SAP EWM, D365 WMS | none | Missing | Warehouse/location master, transfers, picking | P1 | SCM-07 |
| ASAA-SCM-09 | Sales orders and order-to-cash | SAP SD, D365 sales | `order` register; AR invoices exist separately | Partial | Sales order lifecycle, delivery, invoice from order | P1 | SCM-07, FIN-08 |
| ASAA-SCM-10 | Logistics and shipping | SAP TM | `facility_request` register (not logistics) | Missing | Shipments, carriers, tracking | P3 | SCM-09 |
| ASAA-SCM-11 | Contract management with renewals | SAP Ariba Contracts, Salesforce Contracts | `contract` register with renewals endpoint, `tests/test_registers.py` | Partial | No clause library, obligations linkage or e-signature | P2 | - |
| ASAA-MFG-01 | Bill of materials | SAP PP, D365 production | none | Missing | BOM master and versions | P2 | SCM-07 |
| ASAA-MFG-02 | Production orders and routings | SAP PP | none (delivery work orders are service work, not manufacturing) | Missing | Routings, operations, production order lifecycle | P2 | MFG-01 |
| ASAA-MFG-03 | MRP | SAP MRP | none | Missing | Demand netting, planned orders | P3 | MFG-01, SCM-07 |
| ASAA-MFG-04 | Quality management (inspection, NCR, CAPA) | SAP QM | none | Missing | Inspection plans, non-conformance, CAPA | P2 | - |
| ASAA-MFG-05 | Plant maintenance | SAP PM | none | Missing | Equipment, maintenance orders | P3 | - |
| ASAA-CRM-01 | Customer accounts | Salesforce Accounts, Zoho CRM | AR customer master (`tests/test_ar.py`) and `account` register | Partial | No account hierarchy, ownership or 360 view | P1 | - |
| ASAA-CRM-02 | Contacts and relationships | Salesforce Contacts | none | Missing | Contact records linked to accounts | P1 | CRM-01 |
| ASAA-CRM-03 | Leads and qualification | Salesforce Leads | `lead` register | Partial | Lead scoring, conversion to account/opportunity | P1 | CRM-01 |
| ASAA-CRM-04 | Opportunity pipeline, stages, forecast | Salesforce Opportunities | none | Missing | Stages, probability, weighted forecast | P1 | CRM-01 |
| ASAA-CRM-05 | Quotes and CPQ | Salesforce CPQ, Zoho | `proposal` register | Partial | Price books, discount approval, quote lines | P2 | CRM-04 |
| ASAA-CRM-06 | Marketing campaigns | Salesforce Marketing, Zoho Campaigns | `campaign` register | Partial | Audiences, sends, attribution | P2 | CRM-02 |
| ASAA-CRM-07 | Customer feedback and satisfaction | Zoho Desk, Qualtrics | `feedback` register | Partial | Surveys, NPS/CSAT scoring | P3 | - |
| ASAA-CRM-08 | Activities (tasks, calls, meetings, email) | Salesforce Activities | `meeting` register | Partial | Activity timeline on account/contact | P2 | CRM-02 |
| ASAA-PRJ-01 | Engagements and projects (members, budget, archive) | Jira, MS Project, SAP PS | `asaa_delivery/projects.py`, `tests/test_projects_billing.py`, `tests/test_tasks_project_management.py` | Implemented | - | P0 | - |
| ASAA-PRJ-02 | Tasks: subtasks, dependencies, comments, attachments | Jira issues | `asaa_delivery/tasks.py`, `tests/test_tasks_project_management.py` | Implemented | No custom workflows or fields | P1 | - |
| ASAA-PRJ-03 | Milestones, acceptance and invoice linkage | SAP PS billing | `asaa_delivery/api.py`, `tests/test_projects_billing.py` | Implemented | - | P1 | - |
| ASAA-PRJ-04 | Timesheets with independent review | Workday Time, Jira Tempo | `asaa_workforce_finance/api.py`, `tests/test_workforce_finance.py` | Implemented | - | P1 | - |
| ASAA-PRJ-05 | Resource planning and capacity | MS Project, Kantata | none | Missing | Capacity, allocation, utilization | P2 | PRJ-01 |
| ASAA-PRJ-06 | Portfolio dashboards | Jira Align, Planview | `GET /api/v1/reports/project-status`, `tests/test_operational_reports.py` | Partial | No portfolio scoring or prioritization | P2 | - |
| ASAA-PRJ-07 | Agile boards, sprints, backlog | Jira Software | none | Missing | Boards, sprints, velocity | P2 | PRJ-02 |
| ASAA-PRJ-08 | Gantt and critical path | MS Project | none (dependencies only) | Missing | Scheduling engine | P3 | PRJ-02 |
| ASAA-PRJ-09 | Project costing and profitability | SAP PS, Kantata | budget amount, time summary | Partial | Cost actuals from GL, margin | P2 | FIN-06, FIN-18 |
| ASAA-ITSM-01 | Incident management | ServiceNow ITSM | `operational_incident`/`security_incident` governed registers | Partial | Assignment groups, priority matrix, SLA timers | P1 | ITSM-05 |
| ASAA-ITSM-02 | Service catalogue and request fulfilment | ServiceNow Service Catalog | delivery services with review/retire (`asaa_delivery/api.py`) | Partial | Request items, fulfilment tasks | P2 | - |
| ASAA-ITSM-03 | Problem management | ServiceNow Problem | none | Missing | Problem records, known errors | P2 | ITSM-01 |
| ASAA-ITSM-04 | Change management | ServiceNow Change | none | Missing | Change requests, CAB approval, risk | P2 | ITSM-06 |
| ASAA-ITSM-05 | SLA definitions and tracking | ServiceNow SLA | `sla` register | Partial | Timers, breach detection, escalation | P1 | - |
| ASAA-ITSM-06 | CMDB (configuration items and relationships) | ServiceNow CMDB | flat `environment`/`repository`/`release` registers | Missing | CI classes, relationships, impact analysis | P1 | - |
| ASAA-ITSM-07 | IT asset management | ServiceNow ITAM | HR asset custody only | Partial | Asset lifecycle, licences | P2 | ITSM-06 |
| ASAA-ITSM-08 | Knowledge base | ServiceNow Knowledge | governed `article` register | Partial | Search, linking to incidents | P2 | - |
| ASAA-GRC-01 | Audit trail | ServiceNow GRC, SAP GRC | `AuditEvent`, `tests/test_reports_and_audit_view.py`, `tests/test_route_policy_scan.py` | Implemented | No tamper-evident hashing | P0 | - |
| ASAA-GRC-02 | Risk register and controls | ServiceNow IRM | `risk`/`control` registers | Partial | Assessment scoring, control testing | P2 | - |
| ASAA-GRC-03 | Policy management | ServiceNow Policy | `policy` register | Partial | Acknowledgement campaigns | P2 | - |
| ASAA-GRC-04 | Compliance obligations | SAP GRC | `obligation` register | Partial | Obligation-to-control mapping | P2 | GRC-02 |
| ASAA-GRC-05 | Access reviews and recertification | SailPoint, SAP Access Control | `asaa_governance/administration.py`, `tests/test_administration.py` | Implemented | - | P1 | - |
| ASAA-GRC-06 | Delegation of authority and decision register | SAP GRC | `asaa_governance/authority.py`, `tests/test_authority_register.py` | Implemented | - | P1 | - |
| ASAA-GRC-07 | Segregation of duties (maker-checker on approvals) | SAP Access Control | maker-checker checks across modules; GL tests check maker != poster | Implemented | No cross-module SoD conflict matrix | P0 | - |
| ASAA-GRC-08 | Data retention and legal hold | ServiceNow, OpenText | `retention_rule` register, `scripts/purge_integration_events.py`, `tests/test_integration_retention.py` | Partial | Retention enforced for integration events only | P2 | - |
| ASAA-GRC-09 | Internal audit management | ServiceNow Audit | none | Missing | Audit engagements, findings | P2 | GRC-02 |
| ASAA-BI-01 | Operational reports (headcount, payroll summary, project status) | Workday reports | `asaa_reports/operational.py`, `tests/test_operational_reports.py` | Implemented | - | P1 | - |
| ASAA-BI-02 | Summary dashboard with lineage and freshness | Power BI | `asaa_reports/api.py`, `asaa_reports/lineage.py`, `tests/test_reports_and_audit_view.py` | Implemented | - | P1 | - |
| ASAA-BI-03 | Analytics: trends, review cycle times, working capital | SAP Analytics Cloud | `asaa_reports/analytics.py`, `tests/test_data_scopes.py` | Implemented | - | P2 | - |
| ASAA-BI-04 | Forecasting models | SAP Analytics Cloud | `scenario` register only | Missing | Statistical or driver models | P2 | FIN-15 |
| ASAA-BI-05 | Self-service report builder and export | Power BI, Zoho Analytics | none | Missing | Ad-hoc queries, CSV/XLSX export | P2 | - |
| ASAA-BI-06 | Executive dashboard | All suites | Overview workspace; unpaid customer invoices by age and requests waiting for a decision (`src/overviewData.js`) | Partial | GL-based KPIs | P2 | FIN-05 |
| ASAA-PLAT-01 | Authentication: OIDC/JWT verification, MFA claim enforcement | Okta/Entra | `asaa_ap/security.py`, `src/identity/`, `tests/test_security.py`, `tests/test_oidc_mfa_fake_provider.py` | Implemented | Tested against fakes and a local Keycloak only | P0 | - |
| ASAA-PLAT-02 | RBAC roles, assignments and data scopes | ServiceNow ACLs | `asaa_governance/authorization.py`, `scope.py`, `tests/test_authorization.py`, `tests/test_data_scopes.py` | Implemented | - | P0 | - |
| ASAA-PLAT-03 | Identity sync (Keycloak, SCIM) and login requests with Auth0 invitations | Workday-to-IdP provisioning | `asaa_identity/`, `tests/test_identity_sync.py`, `tests/test_scim_provider.py`, `tests/test_access_requests.py` | Needs Verification | Verified against fakes only; live IdP acceptance open | P1 | owner IdP |
| ASAA-PLAT-04 | Notifications (outbox, retry, templates, preferences) | ServiceNow notifications | `asaa_notifications/`, `tests/test_notifications.py` | Partial | Only the in-memory provider exists; no email/SMS delivery | P1 | owner provider choice |
| ASAA-PLAT-05 | Integration events, outbox, retry, ecosystem contracts | MuleSoft-style eventing | `asaa_integration/`, `contracts/ecosystem/v1/`, `tests/test_integration_*.py` | Implemented | GL events are not emitted yet | P1 | - |
| ASAA-PLAT-06 | Master data governance | SAP MDG | `asaa_governance/api.py`, `tests/test_master_data.py` | Implemented | - | P1 | - |
| ASAA-PLAT-07 | Organization profile and unit hierarchy | Workday org model | `asaa_governance/administration.py`, `tests/test_org_hierarchy.py` | Implemented | No legal-entity link to the ledger (FIN-21) | P0 | - |
| ASAA-PLAT-08 | Configurable workflow engine | ServiceNow Flow, Power Automate | approvals are coded per module; `workflow_definition` register | Partial | Configurable states, approval matrices, escalations | P1 | - |
| ASAA-PLAT-09 | Document management (storage, versions) | SharePoint, OpenText | `document` metadata register | Partial | Binary storage, versioning, preview | P2 | - |
| ASAA-PLAT-10 | Tenant isolation | All SaaS | organization filters in every query; cross-org tests (for example `test_other_organization_cannot_see_or_use_accounts_or_journals`) | Implemented | - | P0 | - |
| ASAA-PLAT-11 | Observability (structured logs, metrics, request IDs) | - | `asaa_ap/observability.py`, `tests/test_observability.py`, `monitoring/` | Implemented | No hosted monitoring evidenced | P1 | - |
| ASAA-PLAT-12 | Backup and restore | - | `scripts/backup_restore.py`, `tests/test_backup_restore.py` | Implemented | RPO/RTO drill not evidenced | P1 | - |
| ASAA-PLAT-13 | Hosted deployment (Render API, Vercel portal) | - | `render.yaml`, `vercel.json` | Needs Verification | No live API service evidenced (EPIC_STATUS 2026-12-19) | P1 | owner hosting |
| ASAA-PLAT-14 | Jenkins pipeline (port 8443) | - | `Jenkinsfile`, `Jenkinsfile.stack` | Needs Verification | Local Jenkins is down; no run evidenced | P2 | Jenkins host |
| ASAA-PLAT-15 | Global search | ServiceNow, Salesforce | none | Missing | Cross-module search index | P2 | - |
| ASAA-PLAT-16 | Responsive and accessible portal | - | `tests/e2e/responsive.spec.js`, `tests/e2e/polish.spec.js`, axe checks in `tests/ui/*` | Needs Verification | E2E not run in this measurement | P2 | - |

## Summary

Counts are computed from the rows above (`python` count over the Status column; see "Verification log").

| Status | Rows |
|---|---:|
| Implemented | 41 |
| Partial | 37 |
| Missing | 40 |
| Needs Verification | 4 |
| Broken | 0 |
| Planned | 0 |
| **Total** | **122** |

| Area | Implemented | Partial | Missing | Needs Verification | Total |
|---|---:|---:|---:|---:|---:|
| FIN | 7 | 7 | 8 | 0 | 22 |
| HR | 8 | 5 | 2 | 0 | 15 |
| PAY | 3 | 1 | 9 | 0 | 13 |
| SCM | 4 | 3 | 4 | 0 | 11 |
| MFG | 0 | 0 | 5 | 0 | 5 |
| CRM | 0 | 6 | 2 | 0 | 8 |
| PRJ | 4 | 2 | 3 | 0 | 9 |
| ITSM | 0 | 5 | 3 | 0 | 8 |
| GRC | 4 | 4 | 1 | 0 | 9 |
| BI | 3 | 1 | 2 | 0 | 6 |
| PLAT | 8 | 3 | 1 | 4 | 16 |

**Verified completion (this measurement): 41 / 122 = 33.6%** of benchmark rows are Implemented (code plus passing automated tests). Counting a Partial row as half gives (41 + 37 x 0.5) / 122 = 48.8%. That second figure is shown only for comparison and is not the verified number.

This percentage is a different measure from the **55.0% epic baseline** in EPIC_STATUS.md (five epic scores averaged). Neither number means production acceptance: no row has live-environment or UAT evidence.

Of the 41 Implemented rows, four were added in this change (FIN-01 to FIN-04, the general ledger). Without them the register would read 37 / 122 = 30.3%.

## Top gaps (by dependency impact)

1. ASAA-FIN-06 automatic subledger-to-GL posting (P0). Every financial report and statement depends on it. It needs an owner accounting policy (account determination).
2. ASAA-PAY-04 salary structures and components (P1). PF, ESI, PT and TDS all depend on component-level wages.
3. ASAA-PAY-03 slab and threshold support in the rule engine, then PAY-05 to PAY-08 Indian statutory payroll (EPF, ESI, PT, TDS) (P1). Rates must be confirmed by a qualified payroll reviewer before use.
4. ASAA-FIN-12 tax engine (GST, TDS on vendor payments) (P1).
5. ASAA-FIN-11 bank statement import and reconciliation (P1).
6. ASAA-SCM-07 and SCM-08 inventory stock ledger and warehouses (P1). Blocks order-to-cash and manufacturing.
7. ASAA-FIN-13 fixed assets and depreciation (P1).
8. ASAA-CRM-02 and CRM-04 contacts and opportunity pipeline (P1).
9. ASAA-ITSM-06 CMDB and ITSM-01/05 incident SLA timers (P1).
10. ASAA-PLAT-08 configurable workflow engine (P1). Approvals are hand-coded per module today.

## Verification log

- 2026-12-20, local Windows, Python 3.12.10, pinned `constraints.txt`: results as in "Test evidence" above. New tests in this change: `tests/test_general_ledger.py` (20 cases), `tests/test_migration_0035_general_ledger.py` (SQLite, plus PostgreSQL when configured) and `tests/ui/ledger-workspace.test.jsx` (4 cases).
- GitHub Actions on `new` head `88136e7`: ASAA Web CI push run 50503850852 succeeded. On the previous code head `08781dc`, API quality, PostgreSQL integration and Web CI all succeeded. Organization gates fail on pull requests at the change-control step (owner label gate). That is a process gate, not a code defect.


## Evidence synchronization note — 2027-01-02

2027-01-02 documentation sync: latest main commit 50af0133. Existing capability classifications/counts are retained because the new PRs (#115, #114, #113) are open and do not establish merged capability acceptance. Reassess the enterprise inventory under issue #65 using implementation and test evidence.
