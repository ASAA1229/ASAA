import { useEffect, useState } from "react";

const LIMIT = 200; // the API's page maximum; beyond it a list could hide records, so the identifier is typed instead

/** Load a list used to pick a related record. Returns null when it is not readable, failed or may be incomplete. */
export function useOptions(api, path, enabled, version) {
  const [rows, setRows] = useState(null);
  useEffect(() => {
    if (!enabled) { setRows(null); return undefined; }
    let live = true;
    api(`${path}${path.includes("?") ? "&" : "?"}limit=${LIMIT}`)
      .then(data => { if (live) setRows(Array.isArray(data) && data.length < LIMIT ? data : null); })
      .catch(() => { if (live) setRows(null); });
    return () => { live = false; };
  }, [api, path, enabled, version]);
  return rows;
}

/** Pick a related record by name. Falls back to typing its identifier when the list is not available to this account. */
export function RecordSelect({ rows, text, value, onChange, required = true, empty = "No records yet" }) {
  if (!rows) return <input required={required} value={value} placeholder="Record identifier" onChange={e => onChange(e.target.value)} />;
  return <select required={required} value={value} onChange={e => onChange(e.target.value)}>
    <option value="">{rows.length ? (required ? "Select..." : "None") : empty}</option>
    {rows.map(row => <option key={row.id} value={row.id}>{text(row)}</option>)}
  </select>;
}

/** Show a related record's name in a table; the identifier is kept when the name is not available. */
export const nameOf = (rows, id, text) => { const row = rows?.find(item => item.id === id); return row ? text(row) : id; };

export const employeeName = row => `${row.first_name} ${row.last_name}${row.employee_code ? ` (${row.employee_code})` : ""}`;
