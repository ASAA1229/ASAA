// Workforce finance: Overview, Expense claims, Customers, Suppliers, Approvals and Reports as refresh-safe pages under
// /workforce-finance. Every page reads the real API; sections and actions follow the session's API permissions, and the API
// enforces the same permissions (plus ownership and maker-checker rules) on every call.
import { useCallback, useEffect, useMemo, useState } from "react";
import { Check, FileText, Plus, Receipt, RefreshCw, Send, ShieldCheck } from "lucide-react";
import { linkTo, navigate } from "./router.js";
import SupplierWorkspace from "./SupplierWorkspace.jsx";
import { ExpensePolicyPanel } from "./OperationsPanels.jsx";
import { ReportsWorkspace } from "./PlatformWorkspaces.jsx";
import { today } from "./timeZones.js";
import { day } from "./format.js";
import { WF_BASE } from "./workforceFinancePath.js";
import { Skeleton } from "./ui.jsx";

export { WF_BASE };
const WF = "/api/v1/workforce-finance";
const money = (value, currency = "INR") => new Intl.NumberFormat("en-IN", { style: "currency", currency, maximumFractionDigits: 2 }).format(Number(value || 0));
const when = value => (value ? new Date(value).toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "—");
const statusClass = status => `status status-${(status || "unknown").toLowerCase().replaceAll(" ", "-")}`;
const FILTERS = { all: null, draft: "Draft", pending: "Submitted", approved: "Approved", rejected: "Rejected", reimbursed: "Reimbursement Recorded" };
const ACTION_LABELS = {
  "expense.created": "Claim created", "expense.updated": "Claim edited", "expense.submitted": "Submitted for review",
  "expense.reviewed": "Review decision", "expense.reimbursed": "Reimbursement recorded", "expense_claim.policy_flagged": "Policy flag raised",
  "expense.attachment_added": "Document added", "expense.attachment_removed": "Document removed"
};

/** Permissions from the verified token claims; the API re-checks every one of them. */
export function workforcePermissions(claims = {}) {
  const granted = new Set(Array.isArray(claims.permissions) ? claims.permissions : []);
  const has = p => granted.has(p);
  return {
    readClaims: has("expense:claim:read"), createClaims: has("expense:claim:write"), submitClaims: has("expense:claim:submit"),
    readAllClaims: has("expense:claim:read") && has("expense:claim:read:all"),
    review: has("expense:claim:read") && has("expense:claim:read:all") && has("expense:claim:review"),
    reimburse: has("expense:claim:read") && has("expense:claim:read:all") && has("expense:claim:reimburse"),
    readCustomers: has("ar:customer:read"), writeCustomers: has("ar:customer:write"), customerStatus: has("ar:customer:status"),
    readSuppliers: has("supplier:read"),
    reports: has("expense:claim:read:all"),
  };
}

export function workforceSections(perms) {
  return [
    ["overview", "Overview", true],
    ["claims", "Expense claims", perms.readClaims],
    ["customers", "Customers", perms.readCustomers],
    ["suppliers", "Suppliers", perms.readSuppliers],
    ["approvals", "Approvals", perms.review],
    ["reports", "Reports", perms.reports],
  ].filter(([, , visible]) => visible).map(([key, label]) => ({ key, label }));
}

/** Parse /workforce-finance/<section>/<id>/<mode>. */
export function parseWorkforceRoute(path) {
  const rest = path.startsWith(WF_BASE) ? path.slice(WF_BASE.length).split("/").filter(Boolean) : [];
  const [section = "overview", second, third] = rest;
  if (second === "new") return { section, id: null, mode: "new" };
  return { section, id: second ? decodeURIComponent(second) : null, mode: third === "edit" ? "edit" : second ? "detail" : "list" };
}

function useResource(api, path, enabled = true) {
  const [state, setState] = useState({ data: null, loading: Boolean(enabled && path), error: "", status: 0 });
  const load = useCallback(async () => {
    if (!enabled || !path) { setState({ data: null, loading: false, error: "", status: 0 }); return; }
    setState(current => ({ ...current, loading: true, error: "" }));
    try { setState({ data: await api(path), loading: false, error: "", status: 200 }); }
    catch (e) { setState({ data: null, loading: false, error: e.message || "Could not load data.", status: e.status || 0 }); }
  }, [api, path, enabled]);
  useEffect(() => { load(); }, [load]);
  return { ...state, reload: load };
}

function Loading({ text = "Loading…", rows }) { return <Skeleton label={text} rows={rows}/>; }
function LoadError({ error, status, onRetry }) {
  const text = status === 404 ? "This record was not found, or your account cannot see it." : status === 403 ? "Your account does not have permission to view this." : error;
  return <div className="notice" role="alert"><span>{text}</span>{onRetry && status !== 404 && status !== 403 && <button className="btn btn-quiet" onClick={onRetry}><RefreshCw size={14}/> Retry</button>}</div>;
}
function A({ to, children, className }) { return <a href={to} className={className} onClick={linkTo(to)}>{children}</a>; }

export default function WorkforceFinanceModule({ api, claims = {}, location }) {
  const perms = useMemo(() => workforcePermissions(claims), [claims]);
  const sections = workforceSections(perms);
  const route = parseWorkforceRoute(location.path);
  const known = sections.find(s => s.key === route.section);
  return <div className="workforce-module">
    <nav className="module-tabbar" aria-label="Workforce finance sections">
      {sections.map(s => <A key={s.key} to={s.key === "overview" ? WF_BASE : `${WF_BASE}/${s.key}`} className={route.section === s.key ? "selected" : ""}>{s.label}</A>)}
    </nav>
    {!known ? <div className="notice" role="alert">This section is not available for your account. <A to={WF_BASE}>Go to the overview</A>.</div> :
     route.section === "overview" ? <OverviewSection api={api} perms={perms} claims={claims}/> :
     route.section === "claims" ? <ClaimsSection api={api} perms={perms} claims={claims} route={route} query={location.query}/> :
     route.section === "approvals" ? <ApprovalsSection api={api} perms={perms} claims={claims} route={route} query={location.query}/> :
     route.section === "customers" ? <CustomersSection api={api} perms={perms} route={route}/> :
     route.section === "suppliers" ? <SuppliersSection api={api} claims={claims} route={route}/> :
     <ReportsWorkspace name="Expense reports" only={["expenses"]} api={api} connected/>}
  </div>;
}

/* ------------------------------------------------------------------ Overview */
function OverviewSection({ api, perms, claims }) {
  const mine = useResource(api, `${WF}/expenses?mine=true&limit=200`, perms.readClaims);
  const pending = useResource(api, `${WF}/expenses?status=Submitted&limit=200`, perms.review);
  const rows = mine.data || [];
  const count = status => rows.filter(r => r.status === status).length;
  return <>
    <section className="panel list-panel">
      <div className="list-heading"><div><h2>Workforce finance</h2><p>Expense claims, approvals and the customer and supplier records they relate to.</p></div>
        {perms.createClaims && <A to={`${WF_BASE}/claims/new`} className="btn btn-primary"><Plus size={15}/>New claim</A>}</div>
      {mine.loading && !mine.data ? <Loading rows={1} text="Loading your claims…"/> : mine.error ? <LoadError {...mine} onRetry={mine.reload}/> : perms.readClaims &&
        <div className="workforce-summary">
          <div><small>My drafts</small><b><A to={`${WF_BASE}/claims?view=mine&status=draft`}>{count("Draft")}</A></b></div>
          <div><small>Awaiting review</small><b><A to={`${WF_BASE}/claims?view=mine&status=pending`}>{count("Submitted")}</A></b></div>
          <div><small>Approved</small><b><A to={`${WF_BASE}/claims?view=mine&status=approved`}>{count("Approved")}</A></b></div>
          <div><small>Rejected</small><b><A to={`${WF_BASE}/claims?view=mine&status=rejected`}>{count("Rejected")}</A></b></div>
        </div>}
      {perms.review && (pending.loading && !pending.data ? <Loading rows={1} text="Loading the approval queue…"/> : pending.error ? <LoadError {...pending} onRetry={pending.reload}/> :
        <p className="field-help"><ShieldCheck size={14}/> {(pending.data || []).filter(r => r.employee_subject !== claims.sub).length} claims from colleagues are waiting for your decision. <A to={`${WF_BASE}/approvals`}>Open approvals</A></p>)}
      {!perms.readClaims && <p className="field-help">This account has no expense-claim permissions.</p>}
    </section>
    <ExpensePolicyPanel api={api} claims={claims} connected/>
  </>;
}

/* ------------------------------------------------------------------ Expense claims */
function ClaimsSection({ api, perms, claims, route, query }) {
  if (route.mode === "new") return perms.createClaims ? <ClaimForm api={api}/> : <div className="notice" role="alert">Your account cannot create expense claims.</div>;
  if (route.mode === "edit") return <ClaimEdit key={route.id} api={api} id={route.id} claims={claims}/>;
  if (route.mode === "detail") return <ClaimDetail key={route.id} api={api} id={route.id} perms={perms} claims={claims} backTo={`${WF_BASE}/claims`}/>;
  const view = perms.readAllClaims && query.get("view") === "all" ? "all" : "mine";
  const filter = Object.hasOwn(FILTERS, query.get("status") || "") ? query.get("status") : "all";
  return <ClaimList api={api} perms={perms} view={view} filter={filter}/>;
}

function claimsQuery(view, filter) {
  const params = new URLSearchParams({ limit: "200" });
  if (view === "mine") params.set("mine", "true");
  if (FILTERS[filter]) params.set("status", FILTERS[filter]);
  return `${WF}/expenses?${params}`;
}

function ClaimList({ api, perms, view, filter }) {
  const list = useResource(api, claimsQuery(view, filter), perms.readClaims);
  const [search, setSearch] = useState("");
  const rows = (list.data || []).filter(r => [r.description, r.category_code, r.merchant, r.employee_subject, r.status].filter(Boolean).join(" ").toLowerCase().includes(search.toLowerCase()));
  const href = (v, f) => `${WF_BASE}/claims?view=${v}&status=${f}`;
  return <section className="panel list-panel">
    <div className="list-heading"><div><h2>{view === "all" ? "All expense claims" : "My expense claims"}</h2><p>{view === "all" ? "Every claim in your organization." : "Claims you created."}</p></div>
      {perms.createClaims && <A to={`${WF_BASE}/claims/new`} className="btn btn-primary"><Plus size={15}/>New claim</A>}</div>
    <div className="module-tabbar" role="group" aria-label="Claim view">
      <A to={href("mine", filter)} className={view === "mine" ? "selected" : ""}>My claims</A>
      {perms.readAllClaims && <A to={href("all", filter)} className={view === "all" ? "selected" : ""}>All claims</A>}
    </div>
    <div className="module-tabbar" role="group" aria-label="Status filter">
      {Object.keys(FILTERS).map(f => <A key={f} to={href(view, f)} className={filter === f ? "selected" : ""}>{f[0].toUpperCase() + f.slice(1)}</A>)}
    </div>
    <div className="list-tools"><div className="search-box"><Receipt size={16}/><input aria-label="Search claims" value={search} onChange={e => setSearch(e.target.value)} placeholder="Search expense claims…"/></div><span>{rows.length} {rows.length === 1 ? "claim" : "claims"}</span></div>
    {list.loading && !list.data ? <Loading text="Loading claims…"/> : list.error ? <LoadError {...list} onRetry={list.reload}/> :
      <ClaimRows rows={rows} detailBase={`${WF_BASE}/claims`} empty="No claims match this view."/>}
  </section>;
}

function ClaimRows({ rows, detailBase, empty }) {
  return <div className="workforce-records">{rows.map(row => <article className="workforce-record" key={row.id}>
    <div className="workforce-record-main">
      <span className="workforce-record-icon"><Receipt size={18}/></span>
      <span className="workforce-record-copy"><b><A to={`${detailBase}/${row.id}`}>{row.description}</A></b><small>{row.category_code} · {day(row.expense_date)} · {money(row.amount, row.currency)}</small><small>{row.employee_subject}</small></span>
      <span className={statusClass(row.status)}>{row.status}</span>
    </div>
  </article>)}{!rows.length && <div className="empty-state">{empty}</div>}</div>;
}

const CLAIM_FIELDS = [["expense_date", "Expense date", "date", true], ["category_code", "Category code", "text", true], ["description", "Description", "text", true],
  ["amount", "Amount", "number", true], ["merchant", "Merchant (optional)", "text", false], ["receipt_reference", "Receipt reference (optional)", "text", false],
  ["project_reference", "Project reference (optional)", "text", false]];

function ClaimFields({ form, setForm, withCurrency }) {
  const set = (k, v) => setForm(current => ({ ...current, [k]: v }));
  return <div className="workforce-fields">
    {CLAIM_FIELDS.map(([key, label, type, required]) => <label key={key}>{label}<input type={type} required={required} min={type === "number" ? "0.01" : undefined} step={type === "number" ? "0.01" : undefined}
      minLength={key === "category_code" || key === "description" ? 2 : undefined} value={form[key] || ""} onChange={e => set(key, e.target.value)}/></label>)}
    {withCurrency && <label>Currency<input required minLength="3" maxLength="3" value={form.currency || ""} onChange={e => set("currency", e.target.value.toUpperCase())}/></label>}
  </div>;
}
const optional = value => (value && String(value).trim() ? String(value).trim() : null);

function ClaimForm({ api }) {
  const [form, setForm] = useState({ expense_date: today(), currency: "INR" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const save = async event => {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const created = await api(`${WF}/expenses`, { method: "POST", body: JSON.stringify({
        expense_date: form.expense_date, category_code: form.category_code, description: form.description, amount: form.amount,
        currency: (form.currency || "INR").toUpperCase(), merchant: optional(form.merchant), receipt_reference: optional(form.receipt_reference),
        project_reference: optional(form.project_reference) }) });
      navigate(`${WF_BASE}/claims/${created.id}`);
    } catch (e) { setError(e.message || "The claim could not be saved."); setBusy(false); }
  };
  return <form className="panel workforce-form" aria-label="New expense claim" onSubmit={save}>
    <div className="workforce-form-head"><div><h3>New expense claim</h3><p>Saved as Draft. Submitting it for review is a separate step on the claim page.</p></div></div>
    <ClaimFields form={form} setForm={setForm} withCurrency/>
    {error && <div className="form-error" role="alert">{error}</div>}
    <div className="modal-actions"><A to={`${WF_BASE}/claims`} className="btn btn-quiet">Cancel</A><button className="btn btn-primary" disabled={busy}>{busy ? "Saving…" : "Save draft"}</button></div>
  </form>;
}

function ClaimEdit({ api, id, claims }) {
  const claim = useResource(api, `${WF}/expenses/${encodeURIComponent(id)}`);
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { if (claim.data) setForm(current => current || { ...claim.data, amount: String(claim.data.amount) }); }, [claim.data]);
  if ((claim.loading && !claim.data) || (!form && !claim.error)) return <Loading text="Loading claim…"/>;
  if (claim.error) return <LoadError {...claim} onRetry={claim.reload}/>;
  const row = claim.data;
  if (row.employee_subject !== claims.sub || !["Draft", "Rejected"].includes(row.status)) {
    return <div className="notice" role="alert">Only the claim owner can edit a Draft or Rejected claim. <A to={`${WF_BASE}/claims/${row.id}`}>Back to the claim</A></div>;
  }
  const save = async event => {
    event.preventDefault(); setBusy(true); setError("");
    try {
      await api(`${WF}/expenses/${row.id}`, { method: "PUT", body: JSON.stringify({
        expense_date: form.expense_date, category_code: form.category_code, description: form.description, amount: form.amount,
        merchant: optional(form.merchant), receipt_reference: optional(form.receipt_reference), project_reference: optional(form.project_reference),
        expected_version: form.version }) }); // the version the form was opened with: Refresh may have brought a newer one
      navigate(`${WF_BASE}/claims/${row.id}`);
    } catch (e) { setError(e.status === 409 ? "The claim changed since you opened it, or it is no longer editable. Nothing was saved. Select Cancel and open it again." : e.message || "The claim could not be saved."); setBusy(false); }
  };
  return <form className="panel workforce-form" onSubmit={save}>
    <div className="workforce-form-head"><div><h3>Edit expense claim</h3><p>Version {form.version} · {row.currency}. Editing clears earlier policy flags; they are re-checked on submission.</p></div></div>
    <ClaimFields form={form} setForm={setForm}/>
    {error && <div className="form-error" role="alert">{error}</div>}
    <div className="modal-actions"><A to={`${WF_BASE}/claims/${row.id}`} className="btn btn-quiet">Cancel</A><button className="btn btn-primary" disabled={busy}>{busy ? "Saving…" : "Save changes"}</button></div>
  </form>;
}

function ClaimDetail({ api, id, perms, claims, backTo }) {
  const base = `${WF}/expenses/${encodeURIComponent(id)}`;
  const claim = useResource(api, base);
  const history = useResource(api, `${base}/history`, Boolean(claim.data));
  const documents = useResource(api, `${base}/attachments`, Boolean(claim.data));
  const [reason, setReason] = useState("");
  const [reference, setReference] = useState("");
  const [doc, setDoc] = useState({ file_name: "", storage_reference: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  if (claim.loading && !claim.data) return <Loading text="Loading claim…"/>;
  if (claim.error) return <LoadError {...claim} onRetry={claim.reload}/>;
  const row = claim.data;
  if (!row) return null;
  const own = row.employee_subject === claims.sub;
  const editable = own && ["Draft", "Rejected"].includes(row.status);
  const run = async (fn, success) => {
    setBusy(true); setError(""); setNotice("");
    try { await fn(); setNotice(success); setReason(""); setReference(""); await Promise.all([claim.reload(), history.reload(), documents.reload()]); return true; }
    catch (e) { setError(e.status === 409 ? `${e.message} Reload the claim and try again.` : e.message || "The action could not be completed."); return false; }
    finally { setBusy(false); }
  };
  const post = (action, body) => api(`${base}/${action}`, { method: "POST", body: JSON.stringify(body) });
  return <section className="panel list-panel">
    <div className="list-heading"><div><span className="eyebrow">EXPENSE CLAIM</span><h2>{row.description}</h2><p>{money(row.amount, row.currency)} · {row.category_code} · {row.expense_date}</p></div>
      <div className="welcome-actions"><A to={backTo} className="btn btn-quiet">Back</A>{editable && perms.createClaims && <A to={`${WF_BASE}/claims/${row.id}/edit`} className="btn btn-quiet">Edit</A>}</div></div>
    <div className="supplier-status-line"><span className={statusClass(row.status)}>{row.status}</span><span>Version {row.version}</span></div>
    {error && <div className="notice" role="alert">{error}</div>}{notice && <div className="workforce-success" role="status"><Check size={15}/>{notice}</div>}
    <div className="supplier-details-grid">
      <div><small>Claimant</small><b>{row.employee_subject}</b></div><div><small>Merchant</small><b>{row.merchant || "—"}</b></div>
      <div><small>Receipt reference</small><b>{row.receipt_reference || "—"}</b></div><div><small>Project</small><b>{row.project_reference || "—"}</b></div>
      <div><small>Created</small><b>{when(row.created_at)}</b></div><div><small>Reviewed by</small><b>{row.reviewed_by || "—"}</b></div>
      <div><small>Review reason</small><b>{row.review_reason || "—"}</b></div><div><small>Reimbursement reference</small><b>{row.reimbursement_reference || "—"}</b></div>
    </div>
    {row.policy_flags?.length > 0 && <p className="workforce-review-note"><ShieldCheck size={14}/>Policy flags: {row.policy_flags.map(f => f.rule).join(", ")}</p>}

    {editable && perms.submitClaims && <div className="workforce-action">
      <label>Submission reason<input value={reason} onChange={e => setReason(e.target.value)} placeholder="Explain why this claim is ready for review"/></label>
      <button className="btn btn-primary" disabled={busy || reason.trim().length < 3} onClick={() => run(() => post("submit", { expected_version: row.version, reason: reason.trim() }), "Submitted for independent review.")}><Send size={14}/>Submit</button>
    </div>}
    {perms.review && !own && row.status === "Submitted" && <div className="workforce-action">
      <label>Review reason<input value={reason} onChange={e => setReason(e.target.value)} placeholder="Reason for your decision"/></label>
      <div className="workforce-buttons">
        <button className="btn btn-primary" disabled={busy || reason.trim().length < 3} onClick={() => run(() => post("review", { expected_version: row.version, decision: "approve", reason: reason.trim() }), "Claim approved.")}>Approve</button>
        <button className="btn btn-danger" disabled={busy || reason.trim().length < 3} onClick={() => run(() => post("review", { expected_version: row.version, decision: "reject", reason: reason.trim() }), "Claim rejected with an audit reason.")}>Reject</button>
      </div>
    </div>}
    {perms.reimburse && !own && row.status === "Approved" && <div className="workforce-action">
      <label>External reimbursement reference<input value={reference} onChange={e => setReference(e.target.value)} placeholder="Payment or reimbursement reference"/></label>
      <button className="btn btn-primary" disabled={busy || reference.trim().length < 2} onClick={() => run(() => post("reimburse", { expected_version: row.version, reimbursement_reference: reference.trim() }), "Reimbursement reference recorded. No bank transfer was initiated.")}>Record reimbursement</button>
    </div>}

    <div className="panel-heading"><div><h3>Supporting documents</h3><p>Document references in approved storage. This portal does not upload files yet; add the storage key of an already stored file.</p></div></div>
    {documents.loading && !documents.data ? <Loading text="Loading documents…"/> : documents.error ? <LoadError {...documents} onRetry={documents.reload}/> :
      <ul className="module-record-list">{(documents.data || []).map(d => <li key={d.id}><FileText size={15}/><span>{d.file_name}</span><small>{d.storage_reference}</small>
        {editable && perms.createClaims && <button className="btn btn-quiet" disabled={busy} onClick={() => run(() => api(`${base}/attachments/${d.id}`, { method: "DELETE" }), "Document removed.")}>Remove</button>}</li>)}
        {!(documents.data || []).length && <li className="empty-state">No supporting documents recorded.</li>}</ul>}
    {editable && perms.createClaims && <form className="workforce-action" onSubmit={e => { e.preventDefault(); run(() => post("attachments", { file_name: doc.file_name.trim(), storage_reference: doc.storage_reference.trim() }), "Document reference added.").then(ok => { if (ok) setDoc({ file_name: "", storage_reference: "" }); }); }}>
      <label>File name<input required value={doc.file_name} onChange={e => setDoc({ ...doc, file_name: e.target.value })} placeholder="receipt.pdf"/></label>
      <label>Storage key<input required value={doc.storage_reference} onChange={e => setDoc({ ...doc, storage_reference: e.target.value })} placeholder="private-object://receipts/receipt.pdf"/></label>
      <button className="btn btn-quiet" disabled={busy}>Add document</button>
    </form>}

    <div className="panel-heading"><div><h3>Approval history</h3><p>From the audit log, oldest first.</p></div></div>
    {history.loading && !history.data ? <Loading text="Loading history…"/> : history.error ? <LoadError {...history} onRetry={history.reload}/> :
      <ol className="workflow-steps">{(history.data || []).map(event => <li key={event.id}><b>{ACTION_LABELS[event.action] || event.action}{event.details?.status ? `: ${event.details.status}` : ""}</b><small> {event.actor_id} · {when(event.created_at)}</small></li>)}
        {!(history.data || []).length && <li className="empty-state">No history recorded.</li>}</ol>}
  </section>;
}

/* ------------------------------------------------------------------ Approvals */
function ApprovalsSection({ api, perms, claims, route, query }) {
  if (!perms.review) return <div className="notice" role="alert">Approvals require the expense review permission.</div>;
  if (route.id) return <ClaimDetail key={route.id} api={api} id={route.id} perms={perms} claims={claims} backTo={`${WF_BASE}/approvals`}/>;
  const tab = query.get("tab") === "history" ? "history" : "pending";
  return <ApprovalList api={api} claims={claims} tab={tab}/>;
}

function ApprovalList({ api, claims, tab }) {
  const pending = useResource(api, `${WF}/expenses?status=Submitted&limit=200`, tab === "pending");
  const approved = useResource(api, `${WF}/expenses?status=Approved&limit=200`, tab === "history");
  const rejected = useResource(api, `${WF}/expenses?status=Rejected&limit=200`, tab === "history");
  const reimbursed = useResource(api, `${WF}/expenses?status=${encodeURIComponent("Reimbursement Recorded")}&limit=200`, tab === "history");
  const loading = (tab === "pending" ? [pending] : [approved, rejected, reimbursed]).some(list => list.loading && !list.data);
  const failed = tab === "pending" ? (pending.error && pending) : [approved, rejected, reimbursed].find(r => r.error);
  const rows = tab === "pending"
    ? (pending.data || []).filter(r => r.employee_subject !== claims.sub)
    : [...(approved.data || []), ...(rejected.data || []), ...(reimbursed.data || [])].filter(r => r.reviewed_by).sort((a, b) => String(b.reviewed_at).localeCompare(String(a.reviewed_at)));
  return <section className="panel list-panel">
    <div className="list-heading"><div><h2>Approvals</h2><p>Claims submitted by colleagues. You cannot review your own claims; the API enforces this too.</p></div></div>
    <div className="module-tabbar" role="group" aria-label="Approval view">
      <A to={`${WF_BASE}/approvals`} className={tab === "pending" ? "selected" : ""}>Pending</A>
      <A to={`${WF_BASE}/approvals?tab=history`} className={tab === "history" ? "selected" : ""}>Decision history</A>
    </div>
    {loading ? <Loading text="Loading approvals…"/> : failed ? <LoadError {...failed} onRetry={failed.reload}/> :
      <ClaimRows rows={rows} detailBase={`${WF_BASE}/approvals`} empty={tab === "pending" ? "Nothing is waiting for your decision." : "No decisions recorded yet."}/>}
  </section>;
}

/* ------------------------------------------------------------------ Customers */
const CUSTOMER_FIELDS = [["legal_name", "Legal name", "text", true], ["trading_name", "Trading name", "text", false], ["customer_code", "Customer code", "text", false],
  ["email", "Email", "email", false], ["phone", "Phone", "tel", false]];
const CUSTOMER_STATUSES = ["Active", "On Hold", "Inactive"];

function CustomersSection({ api, perms, route }) {
  if (route.mode === "new") return perms.writeCustomers ? <CustomerForm key="new" api={api}/> : <div className="notice" role="alert">Your account cannot create customers.</div>;
  if (route.mode === "edit") return perms.writeCustomers ? <CustomerForm key={route.id} api={api} id={route.id}/> : <div className="notice" role="alert">Your account cannot edit customers.</div>;
  if (route.mode === "detail") return <CustomerDetail key={route.id} api={api} id={route.id} perms={perms}/>;
  return <CustomerList api={api} perms={perms}/>;
}

function CustomerList({ api, perms }) {
  const list = useResource(api, "/api/v1/ar/customers?limit=200");
  const [search, setSearch] = useState("");
  const rows = (list.data || []).filter(r => [r.legal_name, r.trading_name, r.customer_code, r.email, r.status].filter(Boolean).join(" ").toLowerCase().includes(search.toLowerCase()));
  return <section className="panel list-panel">
    <div className="list-heading"><div><h2>Customers</h2><p>Customer records used for receivables. Only Active customers can be invoiced.</p></div>
      {perms.writeCustomers && <A to={`${WF_BASE}/customers/new`} className="btn btn-primary"><Plus size={15}/>Add customer</A>}</div>
    <div className="list-tools"><div className="search-box"><FileText size={16}/><input aria-label="Search customers" value={search} onChange={e => setSearch(e.target.value)} placeholder="Search customers…"/></div><span>{rows.length} customers</span></div>
    {list.loading && !list.data ? <Loading text="Loading customers…"/> : list.error ? <LoadError {...list} onRetry={list.reload}/> :
      <div className="supplier-list">{rows.map(r => <A key={r.id} to={`${WF_BASE}/customers/${r.id}`} className="supplier-row"><span className="supplier-row-copy"><b>{r.legal_name}</b><small>{r.customer_code || r.email || "Customer record"}</small></span><span className={statusClass(r.status)}>{r.status}</span></A>)}
        {!rows.length && <div className="empty-state">No customers match this search.</div>}</div>}
  </section>;
}

function CustomerDetail({ api, id, perms }) {
  const customer = useResource(api, `/api/v1/ar/customers/${encodeURIComponent(id)}`);
  const [next, setNext] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  if (customer.loading && !customer.data) return <Loading text="Loading customer…"/>;
  if (customer.error) return <LoadError {...customer} onRetry={customer.reload}/>;
  const row = customer.data;
  if (!row) return null;
  const options = CUSTOMER_STATUSES.filter(s => s !== row.status);
  const target = options.includes(next) ? next : options[0];
  const changeStatus = async event => {
    event.preventDefault(); setBusy(true); setError(""); setNotice("");
    try { await api(`/api/v1/ar/customers/${row.id}/status`, { method: "POST", body: JSON.stringify({ status: target, reason: reason.trim() }) }); setNotice(`Status changed to ${target}.`); setReason(""); await customer.reload(); }
    catch (e) { setError(e.message || "The status could not be changed."); }
    finally { setBusy(false); }
  };
  return <section className="panel list-panel">
    <div className="list-heading"><div><span className="eyebrow">CUSTOMER</span><h2>{row.legal_name}</h2><p>{row.trading_name || row.customer_code || row.id}</p></div>
      <div className="welcome-actions"><A to={`${WF_BASE}/customers`} className="btn btn-quiet">Back</A>{perms.writeCustomers && <A to={`${WF_BASE}/customers/${row.id}/edit`} className="btn btn-quiet">Edit</A>}</div></div>
    <div className="supplier-status-line"><span className={statusClass(row.status)}>{row.status}</span></div>
    {error && <div className="notice" role="alert">{error}</div>}{notice && <div className="workforce-success" role="status"><Check size={15}/>{notice}</div>}
    <div className="supplier-details-grid">
      <div><small>Customer code</small><b>{row.customer_code || "—"}</b></div><div><small>Email</small><b>{row.email || "—"}</b></div>
      <div><small>Phone</small><b>{row.phone || "—"}</b></div><div><small>Created</small><b>{when(row.created_at)}</b></div>
    </div>
    {perms.customerStatus && <form className="supplier-status-form" onSubmit={changeStatus}>
      <div><h4><ShieldCheck size={15}/>Status</h4><p>On Hold and Inactive customers cannot receive new invoices.</p></div>
      <label>New status<select value={target} onChange={e => setNext(e.target.value)}>{options.map(s => <option key={s}>{s}</option>)}</select></label>
      <label>Reason<input required minLength="3" value={reason} onChange={e => setReason(e.target.value)} placeholder="Reason for this change"/></label>
      <button className="btn btn-primary" disabled={busy || reason.trim().length < 3}>Apply status</button>
    </form>}
  </section>;
}

function CustomerForm({ api, id }) {
  const existing = useResource(api, id ? `/api/v1/ar/customers/${encodeURIComponent(id)}` : null, Boolean(id));
  const [form, setForm] = useState(id ? null : {});
  const [opened, setOpened] = useState(null); // the values the form started with
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!existing.data || opened) return;
    const values = Object.fromEntries(CUSTOMER_FIELDS.map(([k]) => [k, existing.data[k] || ""]));
    setOpened(values); setForm(values);
  }, [existing.data, opened]);
  if (id && existing.error) return <LoadError {...existing} onRetry={existing.reload}/>;
  if (!form) return <Loading text="Loading customer…"/>;
  const save = async event => {
    event.preventDefault(); setBusy(true); setError("");
    // Customers have no version, so only what was changed here is sent: somebody else's change of another field stays.
    const payload = Object.fromEntries(CUSTOMER_FIELDS.filter(([k]) => !opened || form[k] !== opened[k]).map(([k]) => [k, optional(form[k])]));
    try {
      const saved = await api(id ? `/api/v1/ar/customers/${id}` : "/api/v1/ar/customers", { method: id ? "PATCH" : "POST", body: JSON.stringify(payload) });
      navigate(`${WF_BASE}/customers/${saved.id || id}`);
    } catch (e) {
      setError(e.status === 409 ? "A customer with the same legal name, email or code already exists." : e.message || "The customer could not be saved."); setBusy(false);
    }
  };
  return <form className="panel workforce-form" onSubmit={save}>
    <div className="workforce-form-head"><div><h3>{id ? "Edit customer" : "New customer"}</h3><p>{id ? "Changes are recorded in the audit log." : "New customers start Active."}</p></div></div>
    <div className="workforce-fields">{CUSTOMER_FIELDS.map(([k, label, type, required]) => <label key={k}>{label}<input type={type} required={required} minLength={k === "legal_name" ? 2 : undefined} value={form[k] || ""} onChange={e => setForm({ ...form, [k]: e.target.value })}/></label>)}</div>
    {error && <div className="form-error" role="alert">{error}</div>}
    <div className="modal-actions"><A to={id ? `${WF_BASE}/customers/${id}` : `${WF_BASE}/customers`} className="btn btn-quiet">Cancel</A><button className="btn btn-primary" disabled={busy}>{busy ? "Saving…" : "Save customer"}</button></div>
  </form>;
}

/* ------------------------------------------------------------------ Suppliers (the existing supplier workspace, driven by the URL) */
function SuppliersSection({ api, claims, route }) {
  const list = useResource(api, "/api/v1/ap/suppliers?limit=200");
  if (list.loading && !list.data) return <Loading text="Loading suppliers…"/>;
  if (list.error) return <LoadError {...list} onRetry={list.reload}/>;
  return <SupplierWorkspace suppliers={list.data || []} api={api} claims={claims} onChanged={list.reload}
    route={{ id: route.mode === "new" ? null : route.id, mode: route.mode }}
    onNavigate={(id, mode) => navigate(!id && mode === "new" ? `${WF_BASE}/suppliers/new` : !id ? `${WF_BASE}/suppliers` : mode === "edit" ? `${WF_BASE}/suppliers/${id}/edit` : `${WF_BASE}/suppliers/${id}`)}/>;
}
