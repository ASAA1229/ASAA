// Which pages an account sees. A page is shown when the account holds at least one of its permissions. This only tidies the menu:
// the API checks every request itself, so hiding or showing a page never gives or takes away access.
import { REGISTER_WORKSPACES } from "./workspaces/registry.js";

const OPEN_TO_ALL = ["Overview", "Settings"];
const PAGES = {
  "My work": ["hr:self:read", "hr:leave:self"],
  "My team": ["hr:team:read", "hr:leave:review:team"],
  "Organization & entities": ["organization:profile:write", "organization:structure:write", "organization:structure:approve"],
  "Departments & teams": ["organization:structure:read", "organization:structure:write"],
  "Governance": ["governance:decision:read", "governance:delegation:read"],
  "Identity & access": ["authorization:role:read", "authorization:assignment:read", "identity:sync:read", "identity:access-review:read", "authorization:role:write", "authorization:assignment:create", "identity:access-review:create"],
  "Access reviews": ["identity:access-review:read", "identity:access-review:create"],
  "Master data": ["masterdata:domain:read", "masterdata:domain:write"],
  "Notifications & reminders": ["notification:outbox:read", "notification:template:read"],
  "Integrations & connectors": ["ops:ecosystem:read", "integration:event:read"],
  "Audit trail": ["audit:read"],
  "Backup & recovery": ["ops:backup:read", "ops:status:read"],
  "Logins & roles": ["identity:access:read"],
  "Privacy & data retention": ["privacy:request:read", "privacy:notice:write"],
  "People directory": ["hr:employee:read", "hr:employee:write"],
  "Employment lifecycle": ["hr:employee:read", "hr:employment:write"],
  "Onboarding": ["onboarding:read", "onboarding:template:write", "onboarding:assignment:write"],
  "Offboarding": ["hr:exit:read", "hr:exit:write", "onboarding:template:write"],
  "Leave management": ["hr:leave:read", "hr:leave:request", "hr:leave:policy:read"],
  "Employee assets": ["hr:asset:read", "hr:asset:write"],
  "Attendance & shifts": ["attendance:clock", "attendance:record:read", "attendance:policy:read", "attendance:roster:read", "attendance:shift:read", "attendance:holiday:read", "attendance:correction:read"],
  "Timesheets": ["tms:timesheet:read", "tms:timesheet:write"],
  "Compensation & payroll": ["payroll:read", "payroll:compensation:read", "payroll:rules:read", "payroll:compensation:write"],
  "Portfolio & projects": ["delivery:project:read", "delivery:task:read"],
  "Service catalogue": ["delivery:service:read"],
  "Client delivery": ["delivery:engagement:read"],
  "Work orders & scheduling": ["delivery:workorder:read"],
  "Procurement": ["procurement:request:read", "procurement:request:write"],
  "AR · Receivables": ["ar:customer:read", "ar:invoice:read", "ar:receipt:read", "ar:credit:read", "ar:debit:read", "ar:refund:read", "ar:dispute:read", "ar:customer:write", "ar:invoice:write", "ar:receipt:write", "ar:receipt:allocate"],
  "AP · Payables": ["supplier:read", "supplier:write", "ap:po:read", "ap:invoice:read", "ap:payment:read", "ap:receipt:read"],
  "Expenses": ["expense:claim:read", "expense:claim:write"],
  "Cash flow & treasury": ["gl:report:read"],
  "Accounting & reconciliation": ["gl:account:read", "gl:journal:read", "gl:period:read", "gl:report:read"],
  "Financial reporting": ["gl:report:read", "ar:invoice:read", "ap:invoice:read"],
  "Payroll accounting": ["payroll:accounting:read"],
  "Reports & dashboards": ["report:analytics:read", "report:lineage:read", "ar:invoice:read", "ap:invoice:read", "hr:employee:read", "payroll:accounting:read", "delivery:engagement:read"]
};

/** The permissions that open a page: its own, plus reading any register it shows. Null for a page everybody has; undefined for an unknown one. */
export function pagePermissions(page) {
  if (OPEN_TO_ALL.includes(page)) return null;
  const registers = (REGISTER_WORKSPACES[page] || []).map(type => `register:${type}:read`);
  return PAGES[page] || registers.length ? [...(PAGES[page] || []), ...registers] : undefined;
}

const granted = claims => (Array.isArray(claims?.permissions) ? claims.permissions : []);
export const has = (claims, permission) => granted(claims).includes(permission);

export function canOpen(page, claims) {
  const needed = pagePermissions(page);
  return needed === null || !!needed?.some(permission => has(claims, permission));
}

/** A name for the kind of access, shown under the workspace name. It describes the permissions and decides nothing. */
export function workspaceLabel(claims) {
  const can = permission => has(claims, permission);
  if (can("identity:access:approve") || can("authorization:role:write")) return "Founder workspace";
  if (can("ap:payment:approve")) return "Approver workspace";
  if (can("hr:employee:write")) return "HR workspace";
  const receivables = can("ar:invoice:write"), payables = can("ap:invoice:write");
  if (receivables && payables) return "Finance workspace";
  if (receivables) return "Receivables workspace";
  if (payables) return "Payables workspace";
  return can("hr:team:read") ? "Manager workspace" : "Employee workspace";
}
