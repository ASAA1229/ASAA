// What "Create new" offers on each page.
import { MODULE_GROUPS, REGISTER_WORKSPACES } from "./workspaces/registry.js";
import { WF_BASE } from "./workforceFinancePath.js";

const HR = "People & Workforce";
const AR = "AR · Receivables", AP = "AP · Payables";
const PICK_EMPLOYEE = ".people-picker select"; // these forms appear once an employee is chosen
const GROUP_OF = Object.fromEntries(MODULE_GROUPS.flatMap(group => group.items.map(item => [item.name, group.group])));

/**
 * key, label and hint are shown. `needs` lists the permissions the form requires. `on` lists the pages that hold the form, `also` related pages
 * that offer it. `form` is the form's accessible name; `focus` is a selector used instead; `dialog` opens it in a dialog; `path` is its own address.
 */
const FORMS = [
  { key: "my-leave", label: "Leave for myself", hint: "Request time off", needs: ["hr:self:read", "hr:leave:self"], on: ["My work"], form: "Request leave" },
  { key: "login", label: "Login for an employee", hint: "Invite a person and choose their role", needs: ["identity:access:read", "identity:access:request"], on: ["Logins & roles"], also: ["Onboarding"], form: "Give a login" },
  { key: "employee", label: "Employee", hint: "Add a person and their job role", needs: ["hr:employee:write"], on: ["People directory"], form: "Add employee" },
  { key: "employee-document", label: "Employee document", hint: "Register a document for an employee", needs: ["hr:document:write", "hr:document:read", "hr:employee:read"], on: ["People directory"], focus: PICK_EMPLOYEE },
  { key: "employment-record", label: "Role or department change", hint: "Give an employee a new role, manager or department", needs: ["hr:employment:write", "hr:employee:read"], on: ["Employment lifecycle"], focus: PICK_EMPLOYEE },
  { key: "onboarding-template", label: "Onboarding template", hint: "Checklist for new joiners", needs: ["onboarding:template:write"], on: ["Onboarding"], form: "Onboarding template" },
  { key: "onboarding-assignment", label: "Onboarding assignment", hint: "Give an employee a checklist", needs: ["onboarding:assignment:write"], on: ["Onboarding"], form: "Onboarding assignment" },
  { key: "exit-template", label: "Offboarding template", hint: "Checklist for leavers", needs: ["onboarding:template:write"], on: ["Offboarding"], form: "Offboarding template" },
  { key: "exit-case", label: "Offboarding case", hint: "Start an employee's exit", needs: ["hr:exit:write"], on: ["Offboarding"], form: "Offboarding case" },
  { key: "leave", label: "Leave request", hint: "Request time off for an employee", needs: ["hr:leave:request"], on: ["Leave management"], form: "Leave request" },
  { key: "leave-policy", label: "Leave policy", hint: "Days per year for a leave type", needs: ["hr:leave:policy:read", "hr:leave:policy:write"], on: ["Leave management"], form: "Leave policy form" },
  { key: "asset", label: "Employee asset", hint: "Issue a laptop or other item", needs: ["hr:asset:write", "hr:employee:read"], on: ["Employee assets"], focus: PICK_EMPLOYEE },
  { key: "shift", label: "Shift", hint: "Define working hours", needs: ["attendance:shift:read", "attendance:shift:write"], on: ["Attendance & shifts"], form: "Add a shift" },
  { key: "roster", label: "Shift assignment", hint: "Put a person on a shift", needs: ["attendance:roster:read", "attendance:roster:write"], on: ["Attendance & shifts"], form: "Assign a shift" },
  { key: "holiday", label: "Holiday", hint: "Add a day to the holiday calendar", needs: ["attendance:holiday:read", "attendance:holiday:write"], on: ["Attendance & shifts"], form: "Add a holiday" },
  { key: "correction", label: "Attendance correction", hint: "Fix a missed or wrong clock time", needs: ["attendance:clock", "attendance:correction:request"], on: ["Attendance & shifts"], form: "Request a correction" },
  { key: "timesheet", label: "Timesheet", hint: "Record hours worked", needs: ["tms:timesheet:write"], on: ["Timesheets"], form: "New timesheet" },
  { key: "compensation", label: "Compensation record", hint: "Pay details of an employee", needs: ["payroll:compensation:write"], on: ["Compensation & payroll"], form: "Compensation record" },
  { key: "payroll-period", label: "Payroll period", hint: "Open a pay period", needs: ["payroll:read", "payroll:period:write"], on: ["Compensation & payroll"], form: "Payroll period" },
  { key: "payroll-run", label: "Payroll run", hint: "Start a run for a period", needs: ["payroll:read", "payroll:run:write"], on: ["Compensation & payroll"], form: "Payroll run" },
  { key: "payroll-rules", label: "Payroll rule set", hint: "Deductions and contributions", needs: ["payroll:rules:read", "payroll:rules:write"], on: ["Compensation & payroll"], form: "Payroll rule set" },

  { key: "customer", label: "Customer", hint: "Add a customer to bill", needs: ["ar:customer:write"], on: [AR], also: ["CRM & customer accounts"], dialog: true },
  { key: "invoice", label: "Customer invoice", hint: "Bill a customer", needs: ["ar:invoice:write"], on: [AR], form: "New invoice" },
  { key: "receipt", label: "Customer receipt", hint: "Record money received", needs: ["ar:receipt:write"], on: [AR], form: "Record receipt" },
  { key: "allocation", label: "Receipt allocation", hint: "Apply a receipt to an invoice", needs: ["ar:receipt:allocate"], on: [AR], form: "Allocate receipt" },
  { key: "credit-note", label: "Credit note", hint: "Reduce an issued invoice", needs: ["ar:credit:read", "ar:credit:write"], on: [AR], form: "Credit note" },
  { key: "debit-note", label: "Debit note", hint: "Add a charge to an invoice", needs: ["ar:debit:read", "ar:debit:write"], on: [AR], form: "Debit note" },
  { key: "refund", label: "Refund", hint: "Return unapplied money", needs: ["ar:refund:read", "ar:refund:write"], on: [AR], form: "Refund" },
  { key: "dispute", label: "Customer claim or dispute", hint: "Record what a customer contests", needs: ["ar:dispute:read", "ar:dispute:write"], on: [AR], also: ["Customer onboarding & feedback"], form: "Dispute" },
  { key: "supplier", label: "Supplier", hint: "Add a supplier to buy from", needs: ["supplier:write"], on: [AP], also: ["Procurement"], dialog: true },
  { key: "purchase", label: "Purchase request", hint: "Ask to buy something", needs: ["procurement:request:write"], on: ["Procurement", AP], form: "New purchase request" },
  { key: "purchase-order", label: "Purchase order", hint: "Order from a supplier", needs: ["ap:po:read", "ap:po:write"], on: [AP], also: ["Procurement"], form: "New purchase order" },
  { key: "goods-receipt", label: "Goods received", hint: "Record a delivery", needs: ["ap:receipt:read", "ap:receipt:write"], on: [AP], also: ["Inventory & stock"], form: "Record goods received" },
  { key: "supplier-invoice", label: "Supplier invoice", hint: "Capture a bill to pay", needs: ["ap:invoice:read", "ap:invoice:write"], on: [AP], form: "Capture supplier invoice" },
  { key: "expense", label: "Expense claim", hint: "Claim money you spent", needs: ["expense:claim:read", "expense:claim:write"], on: ["Expenses"], path: `${WF_BASE}/claims/new`, form: "New expense claim" },
  { key: "gl-account", label: "Ledger account", hint: "Add to the chart of accounts", needs: ["gl:account:read", "gl:account:write"], on: ["Accounting & reconciliation"], form: "Add account" },
  { key: "gl-period", label: "Accounting period", hint: "Open a period for posting", needs: ["gl:period:read", "gl:period:write"], on: ["Accounting & reconciliation"], form: "Add period" },
  { key: "journal", label: "Journal entry", hint: "Balanced debit and credit", needs: ["gl:journal:read", "gl:journal:write"], on: ["Accounting & reconciliation"], also: ["Payroll accounting"], form: "New journal" },

  { key: "service", label: "Service", hint: "Offer that clients can buy", needs: ["delivery:service:read", "delivery:service:write"], on: ["Service catalogue"], form: "New service" },
  { key: "engagement", label: "Client engagement", hint: "Agreed work for a customer", needs: ["delivery:engagement:read", "delivery:engagement:write"], on: ["Client delivery"], also: ["Portfolio & projects"], form: "New client engagement" },
  { key: "work-order", label: "Work order", hint: "Task for the operations queue", needs: ["delivery:workorder:read", "delivery:workorder:write"], on: ["Work orders & scheduling"], form: "New work order" },
  { key: "project", label: "Project", hint: "Work under a client engagement", needs: ["delivery:project:read", "delivery:project:write"], on: ["Portfolio & projects"], form: "Create project" },

  { key: "department", label: "Department or team", hint: "Add an organization unit", needs: ["organization:structure:write"], on: ["Departments & teams"], also: ["Organization & entities"], form: "Department or team" },
  { key: "delegation", label: "Delegation of authority", hint: "Let someone decide for a time", needs: ["governance:delegation:read", "governance:delegation:create"], on: ["Governance"], form: "New delegation" },
  { key: "decision", label: "Decision", hint: "Record a decision and its reason", needs: ["governance:decision:read", "governance:decision:create"], on: ["Governance"], form: "New decision" },
  { key: "access-role", label: "Access role", hint: "Define what a job may access", needs: ["authorization:role:write"], on: ["Identity & access"], form: "Access role" },
  { key: "access-assignment", label: "Access assignment", hint: "Give a person a role", needs: ["authorization:assignment:create", "authorization:role:read"], on: ["Identity & access"], form: "Access assignment" },
  { key: "access-review", label: "Access review", hint: "Check who can do what", needs: ["identity:access-review:create"], on: ["Access reviews"], also: ["Identity & access"], form: "Access review" },
  { key: "domain", label: "Master data domain", hint: "Name the owner of a kind of data", needs: ["masterdata:domain:write"], on: ["Master data"], form: "Master data domain" },
  { key: "message", label: "Notification", hint: "Send a message from a template", needs: ["notification:outbox:read", "notification:send"], on: ["Notifications & reminders"], form: "Queue a notification" },
  { key: "message-template", label: "Notification template", hint: "Wording for a message", needs: ["notification:template:read", "notification:template:write"], on: ["Notifications & reminders"], form: "New notification template" }
];

// Register names as the server's catalogue gives them. "record" marks a register that sits beside a working form of the same name.
const REGISTER_LABELS = {
  policy: "Policy or procedure", risk: "Risk", control: "Internal control", obligation: "Compliance obligation", contract: "Contract", retention_rule: "Retention rule",
  article: "Knowledge article", announcement: "Announcement", integration: "Integration", workflow_definition: "Workflow definition", security_incident: "Security incident",
  operational_incident: "Operational incident", document: "Document record", project: "Project", requirement: "Requirement", product: "Product", repository: "Repository",
  test_plan: "Test plan", pipeline: "Pipeline", environment: "Environment", release: "Release", technical_article: "Technical article", service: "Service",
  engagement: "Client engagement", work_order: "Work order", sla: "Service level definition", inventory_item: "Inventory item", facility_request: "Facilities or travel request",
  account: "Customer account", lead: "Lead", proposal: "Proposal", order: "Order or subscription", feedback: "Customer feedback", campaign: "Campaign", team_space: "Team space",
  meeting: "Meeting record", form_request: "Service request", vacancy: "Vacancy", goal: "Goal or development plan", budget: "Budget line", scenario: "Forecast scenario",
  automation: "Automation definition", shift_roster: "Shift or attendance record", er_case: "Employee relations case", ai_use_case: "AI use case"
};
const FRIENDLY = { vacancy: ["Job vacancy", "Open a role for recruitment"], meeting: ["Meeting or call", "With its time zone"], project: ["Project register entry"], service: ["Service register entry"],
  engagement: ["Engagement register entry"], work_order: ["Work order register entry"], shift_roster: ["Attendance register entry"] };

const REGISTERS = [...new Set(Object.values(REGISTER_WORKSPACES).flat())].map(type => ({
  key: `register:${type}`, label: FRIENDLY[type]?.[0] || REGISTER_LABELS[type] || type, hint: FRIENDLY[type]?.[1] || "Reviewed by a second person",
  needs: [`register:${type}:read`, `register:${type}:write`], on: Object.keys(REGISTER_WORKSPACES).filter(page => REGISTER_WORKSPACES[page].includes(type)),
  form: `New ${REGISTER_LABELS[type]}`
}));

export const CREATE_OPTIONS = [...FORMS, ...REGISTERS];

/**
 * The choices for a page as [{ title, options }]. A page offers its own records only; the HR pages add the other HR records below,
 * and the overview lists everything by area. Choices the account may not use are left out.
 */
export function createSections(page, claims) {
  const granted = new Set(Array.isArray(claims?.permissions) ? claims.permissions : []);
  const allowed = CREATE_OPTIONS.filter(option => option.needs.every(permission => granted.has(permission)));
  let sections;
  if (page === "Overview") {
    sections = MODULE_GROUPS.map(({ group }) => ({ title: group, options: allowed.filter(option => GROUP_OF[option.on[0]] === group) }));
  } else {
    const own = allowed.filter(option => option.on.includes(page) || option.also?.includes(page));
    sections = [{ title: "", options: own }];
    if (GROUP_OF[page] === HR) sections.push({ title: "Other HR records", options: allowed.filter(option => GROUP_OF[option.on[0]] === HR && !own.includes(option)) });
  }
  return sections.filter(section => section.options.length);
}

/** The page that opens the form: the current one when it holds it. */
export const pageFor = (option, page) => (option.on.includes(page) ? page : option.on[0]);
