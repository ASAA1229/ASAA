/** "supplier_not_active" -> "Supplier not active" */
const words = code => { const text = String(code).replaceAll("_", " ").trim(); return text.charAt(0).toUpperCase() + text.slice(1); };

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
    const { code, ...rest } = detail;
    const extra = Object.entries(rest).filter(([, value]) => value !== null && value !== undefined && typeof value !== "object").map(([key, value]) => `${key.replaceAll("_", " ")}: ${value}`).join(", ");
    if (code) return words(code) + (extra ? ` (${extra})` : "") + ".";
    return JSON.stringify(detail);
  }
  return `Request failed (${status})`;
}
