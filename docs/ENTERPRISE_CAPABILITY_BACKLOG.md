# ASAA Enterprise Capability Backlog

**Purpose:** Evidence-driven capability map for the complete ASAA enterprise platform.  
**Baseline:** Existing ASAA `new` branch and current status registers.  
**Status vocabulary:** Existing / Partial / Planned / Not verified / Blocked / Verified.  
**Important:** This is a target backlog, not a claim that every listed capability is absent.

## A. Existing capability baseline discovered in the repository

| Area | Repository evidence | Initial assessment |
|---|---|---|
| Web portal | Vite + React app, administration and operations workspaces | Existing; full route/function audit required |
| API | FastAPI, SQLAlchemy, Alembic, PostgreSQL driver, JWT dependency | Existing foundation; security/identity acceptance open |
| People | PeopleWorkspace.jsx | Existing workspace; lifecycle and UAT gap assessment required |
| Payroll | PayrollWorkspace.jsx | Existing workspace; statutory and payroll correctness verification required |
| Procurement | ProcurementWorkspace.jsx | Existing workspace; sourcing and controls coverage to verify |
| Supplier | SupplierWorkspace.jsx | Existing workspace; supplier lifecycle/risk coverage to verify |
| Accounts receivable | ReceivablesWorkspace.jsx | Existing workspace; reconciliation/collections coverage to verify |
| Projects | ProjectsWorkspace.jsx and ProjectDetail.jsx | Existing workspace; portfolio/resource/cost coverage to verify |
| Workforce finance | WorkforceFinanceWorkspace.jsx | Existing workspace; domain overlap and canonical data ownership review |
| Registry | src/workspaces/registry.js and inventory.json | Existing workspace registry; governance and runtime consumer acceptance open |
| Tests | Vitest, Playwright, Node test, API test directories | Existing test foundation; coverage map required |
| Delivery | Jenkinsfiles, GitHub workflows, Vercel/Render/Netlify configuration | Existing delivery assets; live runtime and Jenkins verification open |

## B. Capability epics and acceptance backlog

### ASAA-ENT-001 — Enterprise platform foundation [P0]
- Organization hierarchy: tenant, legal entity, business unit, department, location, cost center.
- Canonical person/party identity and lifecycle.
- Identity federation, SSO, MFA, account recovery and session/device management.
- RBAC/ABAC, delegated administration and segregation of duties.
- Workflow/approval engine with versioning, delegation, escalation and SLA.
- Audit/event ledger with actor, subject, action, outcome, correlation ID and timestamps.
- Shared documents, notifications, search, API conventions and configuration.
- Tenant isolation tests and authorization-negative tests.

### ASAA-ENT-002 — HCM/HRMS expansion [P1, parallel]
- ATS/recruitment and candidate pipeline.
- Offer and preboarding workflows.
- Employee lifecycle, transfers, promotions, confirmation and separation.
- Attendance device integrations, shift rosters, overtime and exception handling.
- Leave policy engine, holiday calendars and accruals.
- Payroll components, statutory calculations, payroll run controls and reconciliation.
- Benefits, expense claims, reimbursements and employee loans/advances.
- Performance, goals, reviews, skills, learning and engagement.
- Employee/manager self-service, HR helpdesk and workforce analytics.
- Indian payroll compliance must be validated against current law and qualified payroll review before production use.

### ASAA-ENT-003 — ERP and financial management [P0/P1, parallel]
- Chart of accounts, dimensions and legal-entity accounting.
- General ledger, journal approval, posting, reversals and period close.
- AP invoice capture, 2/3-way matching, payment runs and supplier balances.
- AR billing, receipts, allocations, credit notes, dunning and collections.
- Bank/cash management and reconciliation.
- Fixed assets, capitalization, depreciation and disposal.
- Tax configuration, withholding and statutory reports.
- Budgeting, forecasting, scenario planning and variance analysis.
- Intercompany transactions and consolidation.
- Financial statements, audit evidence and close checklist.
- Double-entry invariants, currency precision and posting immutability tests.

### ASAA-ENT-004 — CRM and customer operations [P1, parallel]
- Leads, accounts, contacts, territories and ownership.
- Opportunity pipeline, stages, probability and forecasting.
- Quotes, pricing, discounts, contracts and renewals.
- Sales orders and handoff to fulfillment/finance.
- Customer service cases, queues, SLA, knowledge and escalation.
- Customer portal, consent, communications and account history.

### ASAA-ENT-005 — Procurement and supplier lifecycle [P1, parallel]
- Purchase requisitions, budgets and approval limits.
- RFQ/RFP, supplier invitations, bid comparison and award.
- Supplier onboarding, due diligence, risk, qualification and scorecards.
- Purchase orders, amendments, receipts and returns.
- Contract repository, renewals, obligations and expiry alerts.
- Invoice matching and AP handoff.
- Conflict-of-interest and segregation-of-duties controls.

### ASAA-ENT-006 — Supply chain and inventory [P1/P2, parallel]
- Product/service catalog, units of measure and item master.
- Warehouse/location/bin model and stock ledger.
- Receipts, issues, transfers, adjustments and cycle counts.
- Reservations, reorder points, replenishment and valuation.
- Demand planning, fulfillment, shipment, returns and traceability.
- Supplier lead times and inventory analytics.

### ASAA-ENT-007 — Project and portfolio management [P1, parallel]
- Project intake, scoring, portfolio prioritization and stage gates.
- WBS, milestones, dependencies, schedule and baseline.
- Resource capacity, allocation, timesheets and utilization.
- Project budgets, actuals, forecasts, billing and profitability.
- Risks, issues, decisions, changes and status reporting.
- Program/portfolio dashboards and benefits realization.

### ASAA-ENT-008 — ITSM/ITOM [P1/P2, parallel]
- Service catalog, incidents, service requests and knowledge.
- Problem management, root cause and known errors.
- Change/release management, approvals and change calendar.
- CMDB, asset lifecycle, ownership and dependency maps.
- Service-level objectives, on-call and escalation.
- Monitoring event ingestion and incident correlation.
- Configuration repository integration through approved contracts.

### ASAA-ENT-009 — GRC, audit and compliance [P1/P2]
- Policy library, acknowledgements and version history.
- Enterprise risk register, risk scoring and treatment.
- Control library, control owners, evidence and testing.
- Audit planning, findings, remediation and closure verification.
- Access reviews, SoD conflict detection and exceptions.
- Retention schedules, legal holds and compliance mapping.

### ASAA-ENT-010 — DMS/ECM [P1/P2]
- Document upload, metadata, classification and versioning.
- Access controls, sharing, retention and legal hold.
- Templates, generation, approval and e-signature adapter.
- Records disposition and complete access/download audit.
- Malware scanning and safe file preview.

### ASAA-ENT-011 — BI/EPM and analytics [P1/P2]
- Governed KPI definitions and semantic layer.
- Role-aware dashboards, drill-down and scheduled reports.
- Financial/operational planning, budgets and forecasts.
- Data quality, lineage and reconciliation.
- Export controls and audit of sensitive datasets.

### ASAA-ENT-012 — Manufacturing and quality [P2, gated]
- Bills of material, routings and work centers.
- Production planning, work orders and shop-floor execution.
- Material consumption, scrap and yield.
- Quality inspections, non-conformance and corrective actions.
- Lot/serial traceability and recall support.

### ASAA-ENT-013 — Integration platform [P0/P1]
- API catalog, OpenAPI contracts and version policy.
- Connector framework, webhooks, retries and dead-letter handling.
- Transactional outbox/inbox, idempotency and replay protection.
- Integration registry, health status, correlation IDs and audit.
- Optional Keka, Oracle Fusion, SAP, Microsoft and other adapters.
- Data mapping, conflict resolution and reconciliation dashboards.

### ASAA-ENT-014 — JARVIS enterprise intelligence [P1/P2]
- Permission-aware retrieval over ASAA records.
- Natural-language navigation and reporting.
- Drafting and summarization with source provenance.
- Workflow assistance and human-approved actions.
- Policy gateway, action-level approval and audit.
- No direct database bypass or privilege escalation.

### ASAA-ENT-015 — Security, reliability and operations [P0]
- Threat model and security baseline per module.
- Secrets/key management, encryption and rotation.
- SAST, dependency, container and secret scanning.
- Rate limiting, abuse detection and secure headers.
- Logs, metrics, traces, alerts and SLOs.
- Backup/restore, DR exercises and approved RPO/RTO.
- Incident response, operational runbooks and support ownership.
- Performance, load, resilience and recovery tests.

### ASAA-ENT-016 — Customer/tenant administration and commercial operations [P1/P2]
- Tenant onboarding, provisioning and offboarding.
- Plans, entitlements, feature flags and usage metering.
- Subscription/billing integration where commercially approved.
- Customer support, status communication and service health.
- Data export, portability and tenant offboarding controls.

## C. Parallel execution rules

- Workstream A (foundation) owns shared identity, organization, tenant, audit and workflow contracts.
- Domain workstreams can proceed in parallel using contract-first mocks and fixtures.
- No domain team creates a competing canonical employee, supplier, customer, organization or approval entity.
- Changes to shared contracts require versioning, compatibility tests and consumer migration notes.
- Each workstream must maintain isolated tests and avoid concurrent edits to the same files.
- Merge/promotion follows fix/test → new → dev → main. The Project Owner retains promotion authority.
- No production rollout until security, business UAT, operations, recovery and release approval gates pass.

## D. First implementation sprint

1. Build an inventory of existing UI routes, components, API routers, models, migrations and tests.
2. Map each existing capability to the epics above; distinguish existing, partial, absent and not verified.
3. Identify canonical entities and data ownership; document duplication and migration risks.
4. Define shared organization, identity, permission, audit and workflow contracts.
5. Add regression tests around existing People, Payroll, Procurement, Supplier, AR and Projects workflows.
6. Select one vertical slice per parallel workstream only after dependencies and test fixtures are clear.
7. Keep the enterprise architecture blueprint and this backlog synchronized with actual code and evidence.

## E. Completion and release gates

A backlog item is not complete until code exists, automated tests pass, existing workflows remain intact, server-side authorization is tested, documentation is updated, and business acceptance is recorded where required. Production readiness additionally requires monitoring, backup/restore, incident ownership, security review and exact-candidate approval.


## F. Additional API domain modules found during repository inspection

The API source tree also contains these existing domain packages. Their presence is evidence of implementation structure, not proof of complete feature behavior or production readiness. Each requires route/model/test/authorization mapping:

- `asaa_attendance` — attendance domain.
- `asaa_banking` — banking domain.
- `asaa_delivery` — delivery domain.
- `asaa_governance` — governance domain.
- `asaa_identity` — identity domain.
- `asaa_integration` — integration domain.
- `asaa_notifications` — notification domain.
- `asaa_payables` — accounts payable domain.
- `asaa_people` — people domain.
- `asaa_registers` — register domain.
- `asaa_reports` — reporting domain.
- `asaa_workforce_finance` — workforce finance domain.

### Required next inspection
For each package, inventory routers, services, models, schemas, migrations, permissions, audit behavior, test coverage, API documentation and cross-domain dependencies. Classify actual operations as implemented, partial, missing or not verified. Reconcile these packages with the web workspaces so the enterprise backlog does not create duplicate modules or duplicate data models.
