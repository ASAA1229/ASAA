/** "supplier_not_active" -> "Supplier not active" */
const words = code => { const text = String(code).replaceAll("_", " ").trim(); return text.charAt(0).toUpperCase() + text.slice(1); };

// Codes that need more than their own words to be understood.
const EXPLAINED = {
  possible_duplicate_customer: "A customer with the same name or e-mail already exists. Look for it in the list before adding it again.",
  possible_duplicate_supplier: "A supplier with the same name, e-mail or registration number already exists. Look for it in the list before adding it again."
};
const CHANGED = /^(version_conflict|stale_\w+_version)$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-/i;

/** Turn an API error body (`detail` as text, a coded object or a validation list) into one readable sentence. */
export function describeError(detail, status) {
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail) && detail.length) {
    return detail.map(item => {
      const field = (Array.isArray(item?.loc) ? item.loc : []).filter(part => part !== "body").map(part => (typeof part === "number" ? `row ${part + 1}` : String(part).replaceAll("_", " "))).join(" ");
      return [field && words(field), item?.msg || "is not valid"].filter(Boolean).join(": ");
    }).join(". ");
  }
  if (detail && typeof detail === "object") {
    if (typeof detail.message === "string") return detail.message;
    if (CHANGED.test(detail.code)) return "Somebody else changed this record after you opened it. Nothing was saved. Open it again and enter your change once more.";
    if (EXPLAINED[detail.code]) return EXPLAINED[detail.code];
    const { code, ...rest } = detail;
    const extra = Object.entries(rest).filter(([, value]) => value !== null && value !== undefined && typeof value !== "object" && !UUID.test(value)).map(([key, value]) => `${key.replaceAll("_", " ")}: ${value}`).join(", ");
    if (code) return words(code) + (extra ? ` (${extra})` : "") + ".";
    return JSON.stringify(detail);
  }
  return `Request failed (${status})`;
}
