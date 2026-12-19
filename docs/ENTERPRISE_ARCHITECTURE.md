# ASAA Enterprise Architecture Blueprint

**Status:** Proposed target architecture; implementation must be verified module by module.  
**Owner:** ASAA Project Owner  
**Execution model:** Parallel foundation and domain-module development  
**Working branch:** `new` (topic branches `fix-<topic>` → `new` → `dev` → `main`; promotion is owner-controlled)  
**Current implementation:** see the repository `README.md` (layout, API route prefixes, commands) and section F of `ENTERPRISE_CAPABILITY_BACKLOG.md`. Sections 3–8 below describe the target, not what exists today.

## 1. Product vision

ASAA is the organization's unified enterprise operating platform. It will provide integrated business applications across people, finance, customer relationships, procurement, supply chain, projects, IT services, governance, analytics, documents and automation.

ASAA is not a Keka or Oracle clone. Keka and Oracle are reference products for capability coverage. ASAA must retain its own product identity, domain model, user experience and architecture, while supporting integrations with external platforms where customers need them.

## 2. Architecture principles

1. Preserve every existing feature, workflow, record and integration. No destructive replacement.
2. Build on the existing Vite/React web application and FastAPI/SQLAlchemy/Alembic/PostgreSQL API foundation unless evidence shows a compelling reason to change.
3. Begin with a modular, domain-oriented architecture and explicit module boundaries. Extract independently deployable services only when scaling, isolation, team ownership or operational evidence justifies the cost.
4. Share identity, authorization, audit, workflow, notification, document, integration and reporting capabilities rather than reimplementing them in each module.
5. Enforce tenant and organization boundaries in every data access path before multi-customer SaaS exposure.
6. Use versioned APIs and event contracts; make event consumers idempotent and observable.
7. Treat financial and HR records as sensitive, with least privilege, segregation of duties and immutable audit evidence.
8. Prefer open standards and replaceable infrastructure. Do not add paid services or infrastructure without owner approval.
9. Keep development, test, staging and production environments isolated.
10. Planned functionality is not implemented functionality. Every status must be backed by code, tests or operational evidence.

## 3. Target logical architecture

### Experience layer
- Employee self-service portal
- Manager and team workspace
- HR and payroll workspace
- Finance and accounting workspace
- Procurement and supplier workspace
- Sales and customer workspace
- Inventory and warehouse workspace
- Project and portfolio workspace
- IT service desk and administration workspace
- Executive dashboards and analytics
- Responsive web experience; mobile apps/API clients as separately scoped deliverables

### Shared enterprise platform
- Organization, legal entity, business unit and location hierarchy
- Identity federation, SSO, MFA, session and device management
- RBAC/ABAC authorization, delegated administration and segregation of duties
- Workflow, approval routing, escalation, delegation and SLA engine
- Notification preferences and delivery adapters
- Document and records management, retention and versioning
- Search and metadata services
- Audit trail, evidence and compliance controls
- API gateway, integration registry, webhooks and event contracts
- Reporting, analytics and export controls
- Feature flags and tenant/module configuration

### Business domains
1. HCM/HRMS: core HR, recruitment, onboarding, employee lifecycle, attendance, leave, shifts, payroll, benefits, expenses, performance, learning, engagement and workforce analytics.
2. ERP/Finance: general ledger, chart of accounts, journals, AP, AR, cash, bank reconciliation, fixed assets, tax, budgeting, forecasting, consolidation and close management.
3. CRM: leads, accounts, contacts, opportunities, pipeline, quotes, contracts, sales orders, customer support, customer success and service analytics.
4. Procurement: requisitions, sourcing, RFQs, bid evaluation, purchase orders, receipts, invoice matching, supplier onboarding, supplier risk and contract lifecycle.
5. SCM: demand planning, inventory, warehouses, stock movements, replenishment, fulfillment, shipping, returns, traceability and logistics.
6. PPM: project intake, portfolio prioritization, work breakdown, schedules, resource allocation, time, cost, budget, risks, dependencies, milestones and profitability.
7. ITSM/ITOM: service catalog, incidents, requests, problems, changes, assets/CMDB, configuration, knowledge, service levels and operational events.
8. Manufacturing and quality: bills of material, routings, work orders, production planning, shop-floor capture, inspection, non-conformance and traceability. Keep as a separately gated expansion.
9. GRC: policy management, risk register, controls, evidence, compliance mapping, audit plans, findings, remediation and exceptions.
10. DMS/ECM: document capture, metadata, versioning, access, retention, legal hold, records disposition and e-signature integration.
11. BI/EPM: governed metrics, semantic definitions, dashboards, scheduled reports, budgets, forecasts, scenario analysis and consolidation.

### Intelligence and automation
- JARVIS as an optional assistant and orchestration layer, not a privileged bypass around ASAA controls.
- Natural-language search and assistance with permission-aware retrieval.
- Workflow recommendations and approved automation.
- Human approval for consequential financial, HR, communication and destructive actions.
- Model gateway supporting local-first inference and approved providers.
- Explainability, provenance, audit and evaluation for AI-assisted decisions.

### Platform operations
- Configuration and policy management
- CI/CD, artifact provenance and release promotion
- Secrets and key management
- Observability: logs, metrics, traces, alerts and SLOs
- Backup, restore, disaster recovery and tested RPO/RTO
- Vulnerability/dependency scanning and software supply-chain controls
- Environment inventory and deployment health
- Cost and capacity visibility

## 4. Cross-domain business controls

- Every business record has an owner, lifecycle state, timestamps and audit history.
- Approval policies are configurable, versioned and testable.
- Financial postings use balanced journal entries, period controls and reversal/correction workflows; never silently rewrite posted history.
- Procurement supports requisition → approval → sourcing/PO → receipt → invoice match → payment.
- Order-to-cash supports lead/opportunity → quote/order → delivery → invoice → receipt → collection.
- Hire-to-retire supports requisition → candidate → offer → onboarding → employment changes → payroll/benefits → separation.
- Record access is checked server-side for every request; UI hiding is not authorization.
- Sensitive exports, bulk actions and integrations are logged and permission-controlled.
- Time, currency, tax, legal entity and localization are explicit domain concepts, not hard-coded assumptions.

## 5. Data and integration architecture

- PostgreSQL remains the current system-of-record foundation unless a measured need requires another store.
- Use schema migrations with forward/backward safety checks and documented data migration plans.
- Define stable identifiers and ownership for shared entities: person, employee, organization, legal entity, customer, supplier, product, location, project and financial account.
- Avoid cross-module direct table writes. Use domain services and versioned contracts.
- Use transactional outbox/inbox patterns for reliable event publication and consumption where asynchronous integration is introduced.
- Require idempotency keys for retried commands and external callbacks.
- Maintain API versioning, OpenAPI contracts, webhook signatures, replay protection and integration health status.
- External Keka, Oracle, SAP, Microsoft and other connectors are optional adapters. ASAA remains usable without them.

## 6. Security, privacy and compliance baseline

- OIDC/OAuth2-compatible identity federation; MFA and secure recovery.
- RBAC plus contextual authorization where needed; deny by default.
- Tenant isolation enforced in service and database access patterns.
- Segregation of duties for vendor creation, purchasing, invoice approval, payment and journal posting.
- Encryption in transit and at rest, managed secrets, key rotation and redaction.
- Immutable or tamper-evident audit events for sensitive operations.
- Secure session handling, CSRF/CORS protections, rate limiting and abuse controls.
- Data classification, retention, deletion/legal hold and privacy request workflows.
- Threat modeling, dependency scanning, SAST/DAST where appropriate, penetration testing before production exposure.
- No credentials in source, test fixtures, logs or documentation.

## 7. Parallel development workstreams

| Workstream | Scope | Shared dependencies |
|---|---|---|
| A — Platform foundation | Identity, org hierarchy, tenant boundary, authorization, audit, API conventions | None; highest shared priority |
| B — HCM | Employee lifecycle, recruitment, attendance, leave, payroll, benefits | A, workflow, documents |
| C — Finance | GL, AP, AR, cash, assets, tax, budgets, close | A, workflow, audit |
| D — Procurement & SCM | Supplier, sourcing, purchasing, inventory, warehouse, fulfillment | A, finance, documents |
| E — CRM & service | Customer, sales, contracts, support and service | A, workflow, documents |
| F — PPM | Project portfolio, schedule, resources, costs and time | A, finance, HCM |
| G — ITSM & platform operations | Service desk, CMDB, change, observability and configuration | A, Configuration repository |
| H — GRC, DMS & BI | Controls, evidence, records, reporting and semantic metrics | A, audit, domain contracts |
| I — JARVIS integration | Permission-aware assistant, approved actions and workflow orchestration | A, API contracts, audit |
| J — Quality & delivery | CI, tests, security, deployment, backup, recovery and SLOs | All workstreams |

Parallel work must use agreed contracts and mock adapters until shared services are ready. Do not create duplicate identity, employee, supplier, customer or approval models.

## 8. Delivery sequence

- Track 0: Inventory current implementation and freeze a preservation baseline.
- Track 1: Establish shared contracts, identity/authorization, tenant model, audit and workflow.
- Track 2: Continue existing People, Payroll, Procurement, Supplier, Receivables and Projects workspaces while parallel teams build bounded modules.
- Track 3: Add finance core, CRM, inventory/SCM, ITSM, DMS, GRC and analytics incrementally.
- Track 4: Integrate JARVIS and external enterprise systems through governed APIs.
- Track 5: Complete cross-domain UAT, security assessment, performance testing, DR exercise and controlled releases.

## 9. Constraints and explicit non-goals

- Preserve the existing branch flow: `fix-<topic>` topic branches (and the `fix`/`test` branches) → new → dev → main. Do not bypass promotion stages.
- Work on the authorized working branch; do not push unreviewed work directly to main.
- Paid Nexus integration remains paused; use existing approved artifact paths until the owner changes that decision.
- The only hosting definitions in the repository are free-tier ones (`render.yaml` for the API, `vercel.json`/`netlify.toml` for the static portal); they create nothing until the owner connects the repository.
- Do not assume production credentials, identity-provider configuration, external APIs or infrastructure are available.
- No production deployment, destructive migration, customer data import or external financial action without the required approvals.
- Do not build a proprietary cloud infrastructure layer before the platform and operational economics justify it. Cloud-provider ambitions remain a separate future program.
- Avoid microservice proliferation, duplicate modules and speculative AI features that do not have measurable business value.

## 10. Definition of done

A capability is complete only when:
- Requirements and acceptance criteria are approved and traceable.
- Existing workflows remain functional.
- Authorization and audit are enforced server-side.
- Unit, integration and regression tests pass.
- Migration and rollback/recovery are tested where data changes.
- Accessibility, performance and security checks meet defined thresholds.
- API and user documentation match actual behavior.
- Operational monitoring and support ownership exist.
- Business owner UAT is recorded.
- Release evidence identifies the exact commit and environment.

## 11. Immediate engineering actions

1. Inventory every existing route, workspace, API router, database model, migration, test and deployment target.
2. Map existing capabilities to the target domains; classify each as implemented, partial, absent or not verified.
3. Identify canonical models and duplicate entities before adding new schemas.
4. Produce a dependency graph and bounded-context contracts.
5. Add tests for current workflows before refactoring.
6. Start parallel, non-conflicting workstreams with contract-first development.
7. Update the capability register from implementation and test evidence, not assumptions.
