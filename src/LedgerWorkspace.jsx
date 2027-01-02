import { useCallback, useEffect, useState } from "react";
import { Check, Plus, RefreshCw, X } from "lucide-react";
import { today } from "./timeZones.js";
import { useCreateRequest } from "./useCreateRequest.js";
import LedgerPosting from "./LedgerPosting.jsx";

// General ledger panel over /api/v1/gl: chart of accounts, periods, journals (maker-checker posting, reversal) and trial balance.
const permissionsOf = claims => (Array.isArray(claims?.permissions) ? claims.permissions : []);
const blankLine = () => ({ account_id: "", debit: "", credit: "" });
const blankEntry = () => ({ entry_date: today(), currency: "INR", description: "", lines: [blankLine(), blankLine()] });
const sum = (lines, key) => lines.reduce((total, line) => total + Math.round(Number(line[key] || 0) * 100), 0) / 100;

function useList(api, path, enabled) {
  const [state, setState] = useState({ rows: [], loading: false, error: "" });
  const load = useCallback(async () => {
    if (!enabled) return;
    setState(s => ({ ...s, loading: true, error: "" }));
    try {
      const data = await api(path);
      setState({ rows: Array.isArray(data) ? data : data ? [data] : [], loading: false, error: "" });
    } catch (e) { setState(s => ({ ...s, loading: false, error: e.message || "Could not load data." })); }
  }, [api, path, enabled]);
  useEffect(() => { load(); }, [load]);
  return { ...state, reload: load };
}

export default function LedgerPanel({ api, claims, connected }) {
  const permissions = permissionsOf(claims);
  const can = permission => permissions.includes(permission);
  const accounts = useList(api, "/api/v1/gl/accounts", connected && can("gl:account:read"));
  const periods = useList(api, "/api/v1/gl/periods", connected && can("gl:period:read"));
  const journals = useList(api, "/api/v1/gl/journals", connected && can("gl:journal:read"));
  const trial = useList(api, "/api/v1/gl/trial-balance", connected && can("gl:report:read"));
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [account, setAccount] = useState({ code: "", name: "", account_type: "asset" });
  const [period, setPeriod] = useState({ code: "", start_date: today(), end_date: today() });
  const [entry, setEntry] = useState(null);
  useCreateRequest({ journal: () => setEntry(blankEntry()) });

  if (!connected) return null;
  if (!["gl:account:read", "gl:journal:read", "gl:report:read"].some(can)) {
    return <section className="panel list-panel"><div className="admin-empty"><b>General ledger not granted</b><span>Ask an administrator for the gl:* permissions.</span></div></section>;
  }
  const accountName = id => { const a = accounts.rows.find(row => row.id === id); return a ? `${a.code} ${a.name}` : id; };
  const run = async (fn, success, ...reloads) => {
    setBusy(true); setError(""); setNotice("");
    try { await fn(); setNotice(success); await Promise.all(reloads.map(list => list.reload())); }
    catch (e) { setError(e.message || "The action could not be completed."); }
    finally { setBusy(false); }
  };
  const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body ?? {}) });
  const debits = entry ? sum(entry.lines, "debit") : 0;
  const credits = entry ? sum(entry.lines, "credit") : 0;
  const setLine = (index, key, value) => setEntry(current => ({ ...current, lines: current.lines.map((line, i) => i === index ? { ...line, [key]: value } : line) }));
  const saveJournal = event => {
    event.preventDefault();
    const lines = entry.lines.map(line => ({ account_id: line.account_id, debit: line.debit || "0", credit: line.credit || "0" }));
    run(async () => { await post("/api/v1/gl/journals", { entry_date: entry.entry_date, currency: entry.currency.toUpperCase(), description: entry.description, lines }); setEntry(null); },
      "Journal saved as Draft. A second person posts it.", journals);
  };

  return <div className="ledger-workspace">
    {error && <div className="notice" role="alert">{error}</div>}
    {notice && <div className="admin-success" role="status"><Check size={15}/>{notice}</div>}

    {can("gl:account:read") && <section className="panel list-panel" aria-label="Chart of accounts">
      <div className="list-heading"><div><h2>Chart of accounts</h2><p>Accounts are entered by the organization; nothing is seeded.</p></div>
        <button className="btn btn-quiet" onClick={accounts.reload} disabled={accounts.loading}><RefreshCw size={14}/>Refresh</button></div>
      {accounts.error && <div className="notice" role="alert">{accounts.error}</div>}
      {can("gl:account:write") && <form className="workforce-fields" aria-label="Add account" onSubmit={e => { e.preventDefault(); run(async () => { await post("/api/v1/gl/accounts", account); setAccount({ code: "", name: "", account_type: account.account_type }); }, "Account created.", accounts); }}>
        <label>Code<input required value={account.code} onChange={e => setAccount({ ...account, code: e.target.value })}/></label>
        <label>Name<input required value={account.name} onChange={e => setAccount({ ...account, name: e.target.value })}/></label>
        <label>Type<select value={account.account_type} onChange={e => setAccount({ ...account, account_type: e.target.value })}>
          {["asset", "liability", "equity", "income", "expense"].map(t => <option key={t} value={t}>{t}</option>)}</select></label>
        <button className="btn btn-primary" disabled={busy}><Plus size={14}/>Add account</button>
      </form>}
      {!accounts.rows.length ? <div className="admin-empty"><b>No accounts</b><span>Create the chart of accounts to start posting.</span></div>
        : <div className="table-wrap"><table><thead><tr><th>Code</th><th>Name</th><th>Type</th><th>Normal balance</th><th>Postable</th></tr></thead>
          <tbody>{accounts.rows.map(a => <tr key={a.id}><td>{a.code}</td><td>{a.name}</td><td>{a.account_type}</td><td>{a.normal_balance}</td><td>{a.is_postable ? "Yes" : "Header"}</td></tr>)}</tbody></table></div>}
    </section>}

    {can("gl:period:read") && <section className="panel list-panel" aria-label="Accounting periods">
      <div className="list-heading"><div><h2>Accounting periods</h2><p>Posting needs an Open period; a period with Draft journals cannot close.</p></div></div>
      {can("gl:period:write") && <form className="workforce-fields" aria-label="Add period" onSubmit={e => { e.preventDefault(); run(() => post("/api/v1/gl/periods", period), "Period created.", periods); }}>
        <label>Code<input required value={period.code} onChange={e => setPeriod({ ...period, code: e.target.value })}/></label>
        <label>Start<input required type="date" value={period.start_date} onChange={e => setPeriod({ ...period, start_date: e.target.value })}/></label>
        <label>End<input required type="date" value={period.end_date} onChange={e => setPeriod({ ...period, end_date: e.target.value })}/></label>
        <button className="btn btn-primary" disabled={busy}><Plus size={14}/>Add period</button>
      </form>}
      {!periods.rows.length ? <div className="admin-empty"><b>No periods</b><span>Create a period before posting.</span></div>
        : <div className="table-wrap"><table><thead><tr><th>Period</th><th>From</th><th>To</th><th>Status</th><th>Actions</th></tr></thead>
          <tbody>{periods.rows.map(p => <tr key={p.id}><td>{p.code}</td><td>{p.start_date}</td><td>{p.end_date}</td><td>{p.status}</td>
            <td>{p.status === "Open" && can("gl:period:close") && <button className="btn btn-quiet" disabled={busy} onClick={() => run(() => post(`/api/v1/gl/periods/${p.id}/close`), `Period ${p.code} closed.`, periods)}>Close</button>}</td></tr>)}</tbody></table></div>}
    </section>}

    <LedgerPosting api={api} claims={claims} accounts={accounts.rows} onPosted={() => Promise.all([journals.reload(), trial.reload()])}/>

    {can("gl:journal:read") && <section className="panel list-panel" aria-label="Journals">
      <div className="list-heading"><div><h2>Journals</h2><p>Balanced double-entry journals. The maker cannot post; a Posted journal is undone only by a reversal.</p></div>
        {can("gl:journal:write") && <button className="btn btn-primary" onClick={() => setEntry(entry ? null : blankEntry())}>
          {entry ? <><X size={14}/>Close form</> : <><Plus size={14}/>New journal</>}</button>}</div>
      {journals.error && <div className="notice" role="alert">{journals.error}</div>}
      {entry && <form className="workforce-form" onSubmit={saveJournal} aria-label="New journal">
        <div className="workforce-fields">
          <label>Entry date<input required type="date" value={entry.entry_date} onChange={e => setEntry({ ...entry, entry_date: e.target.value })}/></label>
          <label>Currency<input required maxLength={3} value={entry.currency} onChange={e => setEntry({ ...entry, currency: e.target.value })}/></label>
          <label>Description<input required value={entry.description} onChange={e => setEntry({ ...entry, description: e.target.value })}/></label>
        </div>
        {entry.lines.map((line, i) => <div className="workforce-fields" key={i}>
          <label>Account {i + 1}<select required value={line.account_id} onChange={e => setLine(i, "account_id", e.target.value)}>
            <option value="">Select</option>{accounts.rows.filter(a => a.is_postable).map(a => <option key={a.id} value={a.id}>{a.code} {a.name}</option>)}</select></label>
          <label>Debit {i + 1}<input inputMode="decimal" value={line.debit} onChange={e => setLine(i, "debit", e.target.value)}/></label>
          <label>Credit {i + 1}<input inputMode="decimal" value={line.credit} onChange={e => setLine(i, "credit", e.target.value)}/></label>
        </div>)}
        <p aria-live="polite">Debits {debits.toFixed(2)} / Credits {credits.toFixed(2)}{debits !== credits && " - not balanced"}</p>
        <button type="button" className="btn btn-quiet" onClick={() => setEntry({ ...entry, lines: [...entry.lines, blankLine()] })}><Plus size={14}/>Add line</button>
        <button className="btn btn-primary" disabled={busy || debits !== credits || debits === 0}>Save draft</button>
      </form>}
      {!journals.rows.length ? <div className="admin-empty"><b>No journals</b><span>Nothing has been entered yet.</span></div>
        : <div className="table-wrap"><table><thead><tr><th>Number</th><th>Date</th><th>Description</th><th>Currency</th><th>Total</th><th>Status</th><th>Lines</th><th>Actions</th></tr></thead>
          <tbody>{journals.rows.map(j => <tr key={j.id}><td>{j.journal_number}</td><td>{j.entry_date}</td><td>{j.description}{j.source_event && <small className="journal-source">From the document, by {j.created_by}</small>}</td><td>{j.currency}</td><td>{j.total}</td>
            <td>{j.status}{j.reversed_by_id ? " (reversed)" : ""}</td>
            <td>{j.lines.map(l => `${accountName(l.account_id)} ${l.debit !== "0.00" ? `Dr ${l.debit}` : `Cr ${l.credit}`}`).join("; ")}</td>
            <td>{j.status === "Draft" && can("gl:journal:post") && <button className="btn btn-quiet" disabled={busy} onClick={() => run(() => post(`/api/v1/gl/journals/${j.id}/post`), `Journal ${j.journal_number} posted.`, journals, trial)}>Post</button>}
              {j.status === "Posted" && !j.reversed_by_id && !j.reversal_of_id && can("gl:journal:reverse") && <button className="btn btn-quiet" disabled={busy} onClick={() => run(() => post(`/api/v1/gl/journals/${j.id}/reverse`), "Reversal saved as Draft.", journals)}>Reverse</button>}</td></tr>)}</tbody></table></div>}
    </section>}

    {can("gl:report:read") && <section className="panel list-panel" aria-label="Trial balance">
      <div className="list-heading"><div><h2>Trial balance</h2><p>Posted journals only, per currency.</p></div>
        <button className="btn btn-quiet" onClick={trial.reload} disabled={trial.loading}><RefreshCw size={14}/>Refresh</button></div>
      {trial.error && <div className="notice" role="alert">{trial.error}</div>}
      {!(trial.rows[0]?.currencies || []).length ? <div className="admin-empty"><b>No postings</b><span>The trial balance is empty.</span></div>
        : trial.rows[0].currencies.map(c => <div className="table-wrap" key={c.currency}><table><caption>{c.currency} - {c.balanced ? "balanced" : "NOT balanced"}</caption>
          <thead><tr><th>Account</th><th>Debit balance</th><th>Credit balance</th></tr></thead>
          <tbody>{c.accounts.map(r => <tr key={r.account_id}><td>{r.code} {r.name}</td><td>{r.balance_debit}</td><td>{r.balance_credit}</td></tr>)}
            <tr><th scope="row">Totals</th><td>{c.total_debit}</td><td>{c.total_credit}</td></tr></tbody></table></div>)}
    </section>}
  </div>;
}
