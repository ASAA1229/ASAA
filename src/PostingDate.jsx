import { useState } from "react";
import { today } from "./timeZones.js";

// Steps that accept another ledger date when the document's own date is in a closed period or before ledger posting started.
const STEPS = [/^\/api\/v1\/ap\/supplier-invoices\/[^/]+\/review$/, /^\/api\/v1\/ar\/invoices\/[^/]+\/issue$/, /^\/api\/v1\/ar\/receipts$/,
  /^\/api\/v1\/payroll\/runs\/[^/]+\/decision$/, /^\/api\/v1\/gl\/unposted-documents\/post$/];
const CODES = ["period_closed", "no_period", "before_posting_start"];

export const needsPostingDate = (path, detail) => CODES.includes(detail?.code) && STEPS.some(step => step.test(path));

/** Nothing was saved yet: the step is repeated with the chosen ledger date, or given up. */
export function PostingDateForm({ message, onAnswer }) {
  const [date, setDate] = useState(today());
  return <form aria-label="Posting date" onSubmit={e => { e.preventDefault(); onAnswer(date); }}>
    <p>{message}</p>
    <label className="field"><span>Ledger date</span><input required type="date" value={date} onChange={e => setDate(e.target.value)}/></label>
    <div className="modal-actions"><button type="button" className="btn btn-quiet" onClick={() => onAnswer(null)}>Cancel</button><button className="btn btn-primary">Use this date</button></div>
  </form>;
}
