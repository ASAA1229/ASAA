// What the overview and the bell show. Everything here is worked out from records the signed-in account may read.
import { has } from "./pageAccess.js";
import { count, day } from "./format.js";

/** The most records one request returns. A list this long may have more behind it. */
export const LIST_LIMIT = 200;
export const total = rows => (rows.length < LIST_LIMIT ? String(rows.length) : `${LIST_LIMIT}+`);

const DAY = 864e5;
export const daysOverdue = (dueDate, today) => (dueDate ? Math.max(0, Math.round((Date.parse(today) - Date.parse(dueDate)) / DAY)) : 0);
const OPEN = ["Issued", "Partially Paid"];
export const isOpenInvoice = row => OPEN.includes(row.status) && Number(row.outstanding) > 0;
const AGES = [["Not due yet", 0], ["1–30 days late", 30], ["31–60 days late", 60], ["61–90 days late", 90], ["Over 90 days late", Infinity]];

/** Unpaid issued invoices by how late they are, one entry per currency because amounts are never converted. Drafts are not owed yet. */
export function receivableAges(invoices, today) {
  const byCurrency = {};
  for (const row of invoices.filter(isOpenInvoice)) {
    const entry = byCurrency[row.currency] ||= { currency: row.currency, invoices: 0, total: 0, late: 0, ages: AGES.map(([label]) => ({ label, amount: 0 })) };
    const late = daysOverdue(row.due_date, today), amount = Number(row.outstanding);
    entry.invoices += 1; entry.total += amount;
    if (late) entry.late += amount;
    entry.ages[AGES.findIndex(([, upTo]) => late <= upTo)].amount += amount;
  }
  return Object.values(byCurrency).sort((a, b) => b.invoices - a.invoices || a.currency.localeCompare(b.currency));
}

/** The extra lists needed to know what waits for this person's decision: [key, path, name for messages]. */
export function decisionRequests(claims) {
  const can = permission => has(claims, permission);
  return [
    can("hr:leave:read") && can("hr:leave:review") && ["leaveReviews", "/api/v1/hr/leave-requests?status=Submitted", "Leave requests"],
    can("hr:leave:review:team") && ["teamLeave", "/api/v1/team/leave-requests", "Team leave"],
    can("tms:timesheet:review:team") && ["teamTimesheets", "/api/v1/team/timesheets", "Team timesheets"],
    can("expense:claim:review:team") && ["teamExpenses", "/api/v1/team/expenses", "Team expenses"],
    can("identity:access:read") && can("identity:access:approve") && ["loginRequests", "/api/v1/access/requests", "Login requests"],
    can("privacy:request:read") && can("privacy:erasure:approve") && ["privacyRequests", "/api/v1/privacy/requests", "Personal-data requests"]
  ].filter(Boolean);
}

export const decides = claims => ["hr:leave:review", "hr:leave:review:team", "tms:timesheet:review", "tms:timesheet:review:team", "expense:claim:review", "expense:claim:review:team", "procurement:request:review", "identity:access:approve", "privacy:erasure:approve"].some(permission => has(claims, permission));

/**
 * `decisions`: submitted records this person may decide about. `mine`: their own records that wait for someone else.
 * Nobody decides about their own record, so own records are never listed as decisions.
 */
export function waitingItems(data, claims, subject) {
  const can = permission => has(claims, permission);
  const submitted = key => (data[key] || []).filter(row => row.status === "Submitted");
  const own = row => !!subject && [row.employee_subject, row.requested_by, row.created_by].includes(subject);
  const timesheet = page => row => ({ id: row.id, type: "Timesheet", title: `Timesheet, ${count(Number(row.total_hours), "hour")}`, sub: `${day(row.period_start)} – ${day(row.period_end)}`, page });
  const expense = page => row => ({ id: row.id, type: "Expense", title: row.description || "Expense claim", sub: `${row.currency} ${row.amount} · ${day(row.expense_date)}`, page });
  const leave = page => row => ({ id: row.id, type: "Leave", title: `${row.leave_category} leave${row.employee_name ? `, ${row.employee_name}` : ""}`, sub: `${day(row.start_date)} – ${day(row.end_date)}`, page });
  const purchase = row => ({ id: row.id, type: "Purchase", title: row.title, sub: `Needed by ${day(row.needed_by)}`, page: "Procurement" });
  const others = rows => rows.filter(row => !own(row));
  const decisions = [
    ...(can("tms:timesheet:review") ? others(submitted("timesheets")).map(timesheet("Timesheets")) : []),
    ...(can("expense:claim:review") ? others(submitted("expenses")).map(expense("Expenses")) : []),
    ...(can("procurement:request:review") ? others(submitted("purchaseRequests")).map(purchase) : []),
    ...others(submitted("leaveReviews")).map(leave("Leave management")),
    ...submitted("teamLeave").map(leave("My team")), ...submitted("teamTimesheets").map(timesheet("My team")), ...submitted("teamExpenses").map(expense("My team")),
    ...(data.loginRequests || []).filter(row => row.status === "Pending Approval").map(row => ({ id: row.id, type: "Login", title: `Login for ${row.employee_name}`, sub: `Role: ${row.role_label}`, page: "Logins & roles" })),
    ...(data.privacyRequests || []).filter(row => row.status === "Pending Approval" && ![row.created_by, row.submitted_by].includes(subject)).map(row => ({ id: row.id, type: "Erasure", title: `Erase data of ${row.employee_name}`, sub: `Asked ${day(row.created_at)}`, page: "Privacy & data retention" }))
  ];
  const mine = [...submitted("timesheets").filter(own).map(timesheet("Timesheets")), ...submitted("expenses").filter(own).map(expense("Expenses")), ...submitted("purchaseRequests").filter(own).map(purchase)];
  return { decisions: [...new Map(decisions.map(item => [item.id, item])).values()], mine };
}
