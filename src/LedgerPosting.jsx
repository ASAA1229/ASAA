import { useCallback, useEffect, useState } from "react";
import { Check, Plus, RefreshCw, X } from "lucide-react";
import { today } from "./timeZones.js";
import { day } from "./format.js";

// Posting accounts: which ledger account each kind of amount goes to, per area. Chosen by one person, approved by another.
// Below them, documents that should be in the ledger but are not, for example because they were approved before the accounts were.
const BASE = "/api/v1/gl";
const fits = (accounts, key) => accounts.filter(a => a.is_postable && a.is_active !== false && key.account_types.includes(a.account_type));
const state = area => (area.pending ? "Waiting for approval" : area.active ? `Posting since ${day(area.active.start_date)}` : "Not set up");

function AccountsForm({ area, accounts, busy, onSave, onClose }) {
  const current = area.active?.accounts || [];
  const [start, setStart] = useState(area.active?.start_date || today());
  const [chosen, setChosen] = useState(() => Object.fromEntries(current.filter(a => !a.detail).map(a => [a.key, a.account_id])));
  const [details, setDetails] = useState(() => current.filter(a => a.detail));
  const detailKeys = area.keys.filter(key => key.detail);
  const setDetail = (index, change) => setDetails(rows => rows.map((row, i) => (i === index ? { ...row, ...change } : row)));
  const options = key => fits(accounts, key).map(a => <option key={a.id} value={a.id}>{a.code} {a.name}</option>);
  const save = event => {
    event.preventDefault();
    onSave({ start_date: start, accounts: [...Object.entries(chosen).filter(([, id]) => id).map(([key, account_id]) => ({ key, account_id })),
      ...details.map(({ key, detail, account_id }) => ({ key, detail, account_id }))] });
  };
  return <form className="workforce-form" aria-label={`Posting accounts for ${area.label}`} onSubmit={save}>
    <div className="workforce-fields">
      <label>Post documents dated from<input required type="date" value={start} disabled={!!area.active} onChange={e => setStart(e.target.value)}/></label>
      {area.keys.map(key => <label key={key.key}>{key.label}{key.required ? "" : " (if used)"}
        <select required={key.required} value={chosen[key.key] || ""} onChange={e => setChosen({ ...chosen, [key.key]: e.target.value })}>
          <option value="">{fits(accounts, key).length ? "Select" : `No ${key.account_types.join(" or ")} account yet`}</option>{options(key)}</select></label>)}
    </div>
    {details.map((row, i) => { const key = detailKeys.find(k => k.key === row.key); return <div className="workforce-fields" key={i}>
      <label>Amount {i + 1}<select value={row.key} onChange={e => setDetail(i, { key: e.target.value, account_id: "" })}>{detailKeys.map(k => <option key={k.key} value={k.key}>{k.label}</option>)}</select></label>
      <label>{key.detail[0].toUpperCase() + key.detail.slice(1)} {i + 1}<input required maxLength={80} value={row.detail} onChange={e => setDetail(i, { detail: e.target.value })}/></label>
      <label>Own account {i + 1}<select required value={row.account_id} onChange={e => setDetail(i, { account_id: e.target.value })}><option value="">Select</option>{options(key)}</select></label>
      <button type="button" className="btn btn-quiet" onClick={() => setDetails(rows => rows.filter((_, n) => n !== i))}><X size={14}/>Remove {i + 1}</button>
    </div>; })}
    <p className="field-help">Documents dated before the start day are not posted: include them in the opening balances you enter as a journal.</p>
    <div className="posting-form-actions">
      {detailKeys.length > 0 && <button type="button" className="btn btn-quiet" onClick={() => setDetails([...details, { key: detailKeys[0].key, detail: "", account_id: "" }])}><Plus size={14}/>Own account for one {detailKeys[0].detail}</button>}
      <button type="button" className="btn btn-quiet" onClick={onClose}>Cancel</button>
      <button className="btn btn-primary" disabled={busy}>Send for approval</button>
    </div>
  </form>;
}

function Chosen({ title, profile, area, accounts }) {
  const name = id => { const a = accounts.find(row => row.id === id); return a ? `${a.code} ${a.name}` : id; };
  return <div className="table-wrap"><table><caption>{title}</caption><thead><tr><th>Amount</th><th>Ledger account</th></tr></thead>
    <tbody>{profile.accounts.map(a => <tr key={a.key + a.detail}><td>{area.keys.find(k => k.key === a.key)?.label || a.key}{a.detail && ` (${a.detail})`}</td><td>{name(a.account_id)}</td></tr>)}</tbody></table></div>;
}

export default function LedgerPosting({ api, claims, accounts, onPosted }) {
  const can = permission => (Array.isArray(claims?.permissions) ? claims.permissions : []).includes(permission);
  const readAccounts = can("gl:account:read"), readJournals = can("gl:journal:read");
  const [areas, setAreas] = useState(null);
  const [waiting, setWaiting] = useState([]);
  const [loading, setLoading] = useState(false);
  const [editing, setEditing] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true); setError("");
    try {
      const [found, unposted] = await Promise.all([readAccounts ? api(`${BASE}/posting-accounts`) : null, readJournals ? api(`${BASE}/unposted-documents`) : []]);
      setAreas(found); setWaiting(unposted || []);
    } catch (e) { setError(e.message || "Could not load the posting accounts."); }
    finally { setLoading(false); }
  }, [api, readAccounts, readJournals]);
  useEffect(() => { load(); }, [load]);

  const send = (path, body) => api(`${BASE}${path}`, { method: "POST", body: JSON.stringify(body) });
  const run = async (work, done) => {
    setBusy(true); setError(""); setNotice("");
    let failure = "";
    try { await work(); setEditing(""); setReason(""); } catch (e) { failure = e.message || "The action could not be completed."; }
    await load();
    setBusy(false);
    if (failure) setError(failure); else setNotice(done);
  };
  const decide = (path, body, done) => run(() => {
    if (reason.trim().length < 3) throw new Error("Enter a short reason first.");
    return send(path, { ...body, reason: reason.trim() });
  }, done);
  const postDocuments = rows => run(async () => {
    try { for (const row of rows) await send("/unposted-documents/post", { source_event: row.source_event, source_id: row.source_id }); }
    finally { await onPosted?.(); }
  }, rows.length === 1 ? `${rows[0].document} ${rows[0].reference} is now a journal.` : `${rows.length} documents are now journals.`);
  const mine = profile => profile.created_by === claims?.sub;
  const ready = waiting.filter(row => !row.problem);

  return <>
    {readAccounts && <section className="panel list-panel" aria-label="Posting accounts" aria-busy={loading}>
      <div className="list-heading"><div><h2>Posting accounts</h2><p>Choose the ledger accounts once; approved documents then post themselves. An area that is not set up posts nothing.</p></div>
        <button className="btn btn-quiet" onClick={load} disabled={loading}><RefreshCw size={14}/>Refresh</button></div>
      {error && <div className="notice" role="alert">{error}</div>}
      {notice && <div className="admin-success" role="status"><Check size={15}/>{notice}</div>}
      {!areas && loading && <p role="status">Loading posting accounts…</p>}
      {areas?.map(area => <details key={area.area} className="posting-area" open={editing === area.area || !!area.pending}>
        <summary><b>{area.label}</b> <span>{state(area)}</span></summary>
        {area.active && <Chosen title="In use" profile={area.active} area={area} accounts={accounts}/>}
        {area.pending && <Chosen title={`Proposed, from ${day(area.pending.start_date)}`} profile={area.pending} area={area} accounts={accounts}/>}
        {editing === area.area && !area.pending && <AccountsForm area={area} accounts={accounts} busy={busy} onClose={() => setEditing("")}
          onSave={body => run(() => send(`/posting-accounts/${area.area}`, body), "Sent for approval. A second person approves it.")}/>}
        {can("gl:journal:post") && (area.pending ? !mine(area.pending) : area.active && !mine(area.active)) && <div className="workforce-fields">
          <label>Reason<input maxLength={500} value={reason} onChange={e => setReason(e.target.value)}/></label>
          {area.pending ? <><button className="btn btn-primary" disabled={busy} onClick={() => decide(`/posting-accounts/${area.pending.id}/review`, { decision: "approve" }, `${area.label} posting is approved.`)}>Approve</button>
            <button className="btn btn-quiet" disabled={busy} onClick={() => decide(`/posting-accounts/${area.pending.id}/review`, { decision: "reject" }, "Proposal rejected.")}>Reject</button></>
            : <button className="btn btn-quiet" disabled={busy} onClick={() => decide(`/posting-accounts/${area.active.id}/stop`, {}, `${area.label} no longer posts to the ledger.`)}>Stop posting</button>}
        </div>}
        {can("gl:account:write") && (area.pending ? mine(area.pending) && <button className="btn btn-quiet" disabled={busy} onClick={() => run(() => send(`/posting-accounts/${area.pending.id}/withdraw`, {}), "Proposal withdrawn.")}>Withdraw proposal</button>
          : editing !== area.area && <button className="btn btn-quiet" onClick={() => setEditing(area.area)}>{area.active ? "Change accounts" : "Set up"}</button>)}
      </details>)}
    </section>}

    {waiting.length > 0 && <section className="panel list-panel" aria-label="Not in the ledger yet">
      <div className="list-heading"><div><h2>Not in the ledger yet</h2><p>Documents from the posting period without a journal.</p></div>
        {can("gl:journal:post") && ready.length > 1 && <button className="btn btn-primary" disabled={busy} onClick={() => postDocuments(ready)}>Post all {ready.length}</button>}</div>
      {!readAccounts && error && <div className="notice" role="alert">{error}</div>}
      <div className="table-wrap"><table><thead><tr><th>Document</th><th>Reference</th><th>Date</th><th>Amount</th><th>Actions</th></tr></thead>
        <tbody>{waiting.map(row => <tr key={row.source_event + row.source_id}><td>{row.document}</td><td>{row.problem || row.reference}</td><td>{row.document_date ? day(row.document_date) : "—"}</td><td>{row.total ? `${row.currency} ${row.total}` : "—"}</td>
          <td>{!row.problem && can("gl:journal:post") && <button className="btn btn-quiet" disabled={busy} onClick={() => postDocuments([row])}>Post</button>}</td></tr>)}</tbody></table></div>
    </section>}
  </>;
}
