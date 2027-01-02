"""Access roles a person can be given when they join.

Every role is one role of the same name at the identity provider, which puts its permissions into the access token. This list is the source for those
roles (scripts/access_roles.py prints it), for the role choices in the portal and for the tests. Each role includes EMPLOYEE.
The Owner role is deliberately absent: it is never given out by ASAA."""
from dataclasses import dataclass

EMPLOYEE = frozenset("""
attendance:clock attendance:correction:read attendance:correction:request attendance:holiday:read attendance:policy:read attendance:record:read
attendance:shift:read expense:claim:read expense:claim:submit expense:claim:write expense:policy:read hr:leave:self hr:self:read
organization:profile:read organization:structure:read procurement:request:read procurement:request:submit procurement:request:write
register:announcement:read register:article:read register:meeting:read register:policy:read register:team_space:read tms:timesheet:read
tms:timesheet:submit tms:timesheet:write
""".split())

MANAGER = frozenset("""
delivery:project:read delivery:task:read delivery:task:write expense:claim:review:team hr:leave:review:team hr:team:read register:form_request:read
register:form_request:write register:meeting:write register:vacancy:read register:vacancy:write
tms:timesheet:review:team
""".split())

HR = frozenset("""
attendance:correction:review attendance:holiday:write attendance:overtime:review attendance:policy:write attendance:record:read:all
attendance:roster:read attendance:roster:write attendance:shift:write hr:asset:read hr:asset:write
hr:document:read hr:document:write hr:employee:lifecycle hr:employee:read hr:employee:write hr:employment:write hr:exit:complete hr:exit:read
hr:exit:write hr:leave:cancel hr:leave:policy:read hr:leave:policy:write hr:leave:read hr:leave:request hr:leave:review identity:access:read
identity:access:request onboarding:assignment:write onboarding:read onboarding:task:assign onboarding:task:update onboarding:template:write
organization:structure:write payroll:compensation:read payroll:compensation:write payroll:entry:write payroll:period:write payroll:read
payroll:rules:read payroll:rules:write payroll:run:submit payroll:run:write privacy:export privacy:hold:write privacy:notice:write
privacy:request:read privacy:request:write register:announcement:write register:document:read register:er_case:read
register:er_case:write register:form_request:read register:form_request:write register:goal:read register:goal:write register:meeting:write register:policy:write
register:shift_roster:read register:shift_roster:write register:vacancy:read register:vacancy:write tms:timesheet:read:all
""".split())

RECEIVABLES = frozenset("""
ar:credit:read ar:credit:write ar:customer:read ar:customer:status ar:customer:write ar:debit:read ar:debit:write ar:dispute:read ar:dispute:write
ar:invoice:issue ar:invoice:read ar:invoice:write ar:receipt:allocate ar:receipt:read ar:receipt:write ar:refund:read ar:refund:record ar:refund:write
register:account:read register:account:write register:contract:read register:order:read register:order:write
""".split())

PAYABLES = frozenset("""
ap:invoice:match ap:invoice:read ap:invoice:write ap:payment:read ap:payment:record ap:payment:write ap:po:issue ap:po:read ap:po:write
ap:receipt:read ap:receipt:write procurement:request:read:all register:contract:read supplier:read supplier:status supplier:write
""".split())

FINANCE = frozenset("""
attendance:roster:read delivery:engagement:read delivery:project:bill delivery:project:read delivery:task:read expense:claim:read:all
expense:claim:reimburse gl:account:read gl:account:write gl:journal:read gl:journal:write gl:period:read gl:period:write gl:report:read
payroll:accounting:read register:budget:read register:budget:write register:contract:write register:document:read register:document:write
register:form_request:read register:form_request:write register:meeting:write report:analytics:read report:lineage:read
""".split())

APPROVER = frozenset("""
ap:invoice:approve_exception ap:invoice:read ap:invoice:review ap:payment:approve ap:payment:read ap:po:issue ap:po:read ap:po:review ap:receipt:read
ar:credit:approve ar:credit:read ar:customer:read ar:debit:approve ar:debit:read ar:dispute:read ar:dispute:resolve ar:invoice:issue ar:invoice:read
ar:invoice:void ar:receipt:read ar:refund:approve ar:refund:read attendance:correction:review attendance:overtime:review attendance:policy:approve
attendance:record:read:all attendance:roster:read delivery:engagement:read delivery:milestone:accept delivery:project:bill:approve
delivery:project:read delivery:service:approve delivery:service:read delivery:task:read delivery:workorder:read delivery:workorder:verify
expense:claim:read:all expense:claim:review expense:policy:approve gl:account:read gl:journal:post gl:journal:read gl:period:close gl:period:read
gl:report:read governance:decision:approve governance:decision:read governance:decision:reject governance:delegation:approve
governance:delegation:read governance:delegation:reject hr:asset:read hr:document:read hr:employee:read hr:exit:complete hr:exit:read
hr:leave:policy:approve hr:leave:policy:read hr:leave:read hr:leave:review masterdata:domain:read masterdata:record:read onboarding:read
organization:structure:approve payroll:accounting:read payroll:compensation:approve payroll:compensation:read payroll:period:close payroll:read
payroll:rules:approve payroll:rules:read payroll:run:approve payroll:run:close privacy:erasure:approve privacy:hold:release privacy:request:read
procurement:request:read:all procurement:request:review
register:account:read register:account:review register:ai_use_case:read register:ai_use_case:review register:announcement:review
register:article:review register:automation:read register:automation:review register:budget:read register:budget:review register:campaign:read
register:campaign:review register:contract:read register:contract:review register:control:read register:control:review register:document:read
register:document:review register:engagement:read register:engagement:review register:environment:read register:environment:review
register:er_case:read register:er_case:review register:facility_request:read register:facility_request:review register:feedback:read
register:feedback:review register:form_request:read register:form_request:review register:form_request:write register:goal:read register:goal:review
register:integration:read register:integration:review register:inventory_item:read register:inventory_item:review register:lead:read
register:lead:review register:meeting:review register:meeting:write register:obligation:read register:obligation:review
register:operational_incident:read register:operational_incident:review register:order:read register:order:review register:pipeline:read
register:pipeline:review register:policy:review register:product:read register:product:review register:project:read register:project:review
register:proposal:read register:proposal:review register:recovery_plan:read register:recovery_plan:review register:release:read
register:release:review register:repository:read register:repository:review register:requirement:read register:requirement:review
register:retention_rule:read register:retention_rule:review register:risk:read register:risk:review register:scenario:read register:scenario:review
register:security_incident:read register:security_incident:review register:service:read register:service:review register:shift_roster:read
register:shift_roster:review register:sla:read register:sla:review register:team_space:review register:technical_article:read
register:technical_article:review register:test_plan:read register:test_plan:review register:vacancy:read register:vacancy:review
register:work_order:read register:work_order:review register:workflow_definition:read register:workflow_definition:review report:analytics:read
report:lineage:read supplier:read supplier:status supplier:verify tms:timesheet:read:all tms:timesheet:review
""".split())

# Only the Owner role holds these. They are listed so the Owner role can be kept complete.
OWNER_ONLY = frozenset({"identity:access:approve", "identity:email-domain:write", "privacy:notice:publish", "privacy:retention:write"})


@dataclass(frozen=True)
class AccessRole:
    key: str
    label: str
    provider_role: str
    description: str
    permissions: frozenset[str]
    elevated: bool = True  # needs the owner's approval before anything is sent


ACCESS_ROLES = {role.key: role for role in (
    AccessRole("employee", "Employee", "ASAA Employee", "Own profile, leave, attendance, timesheets, expenses and purchase requests, plus company news, policies and meetings.", EMPLOYEE, elevated=False),
    AccessRole("manager", "Manager", "ASAA Manager", "Employee access, plus their direct reports: leave, timesheets and expenses to review, plus vacancies, meetings and projects.", EMPLOYEE | MANAGER),
    AccessRole("hr", "HR", "ASAA HR", "Employee access, plus people records, recruitment, policies, onboarding, leave, attendance, payroll preparation, access requests and personal-data requests.", EMPLOYEE | HR),
    AccessRole("receivables", "Accounts receivable (AR)", "ASAA Receivables", "Employee access, plus customers, customer invoices, receipts, credit and debit notes, refunds and disputes.", EMPLOYEE | RECEIVABLES),
    AccessRole("payables", "Accounts payable (AP)", "ASAA Payables", "Employee access, plus suppliers, purchase orders, goods received, supplier invoices and payments.", EMPLOYEE | PAYABLES),
    AccessRole("finance", "Finance", "ASAA Finance", "AR and AP together, plus the ledger, budgets, financial reports and reimbursements.", EMPLOYEE | RECEIVABLES | PAYABLES | FINANCE),
    AccessRole("approver", "Approver", "ASAA Approver", "Reads all areas and makes the second-person decisions: payments, payroll, invoices, policies, records and the erasure of personal data.", EMPLOYEE | APPROVER),
)}
BY_PROVIDER_ROLE = {role.provider_role: role for role in ACCESS_ROLES.values()}
