/** Suggest an access role from a job title, or from the department when the title says nothing. A person always makes the choice. */
const RULES = [
  ["hr", /\b(hr|human resources?|recruit\w*|people (ops|operations|partner)|talent)\b/i],
  ["receivables", /\b(receivables?|ar|billing|collections?|invoicing)\b/i],
  ["payables", /\b(payables?|ap|procurement|purchas\w*|buyer)\b/i],
  ["finance", /\b(financ\w*|accountants?|accounting|accounts|treasur\w*|controller|cfo)\b/i],
];
export function suggestRole(title = "", department = "") {
  const match = text => RULES.find(([, words]) => words.test(text))?.[0];
  return match(title) || (/\b(manager|head|lead|director|supervisor)\b/i.test(title) ? "manager" : match(department)) || "employee";
}
