// Small wording helpers shared by the pages.

/** "2026-12-30" or a timestamp as "30 Dec 2026"; a plain date never moves to another day because of the time zone. */
export const day = value => {
  if (!value) return "—";
  const plain = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  const date = plain ? new Date(Number(plain[1]), Number(plain[2]) - 1, Number(plain[3])) : new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
};
/** count(1, "invoice") -> "1 invoice"; count(3, "entry", "entries") -> "3 entries" */
export const count = (number, one, many = `${one}s`) => `${number} ${number === 1 ? one : many}`;
export const statusClass = value => `status status-${String(value || "unknown").toLowerCase().replaceAll(" ", "-")}`;
