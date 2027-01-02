// "Privacy & data retention": personal-data requests, erasure with a second person, legal holds, retention periods and the privacy notice.
import { useCallback, useEffect, useState } from "react";
import { Clock3, FileText, Lock, ShieldCheck, UserRound } from "lucide-react";
import { RecordSelect, employeeName, useOptions } from "./RecordSelect.jsx";
import { has } from "./pageAccess.js";
import { count, day, statusClass as badge } from "./format.js";
import { RefreshButton, Skeleton } from "./ui.jsx";

export const KINDS = { access: "Copy of the data", correction: "Correction", erasure: "Erasure" };
const Heading = ({ icon: Icon, title, text, children }) => <div className="people-panel-heading"><div className="people-heading-icon"><Icon size={18}/></div><div><h2>{title}</h2><p>{text}</p></div>{children}</div>;
const Nothing = ({ title, text }) => <div className="admin-empty"><b>{title}</b><span>{text}</span></div>;
const Table = ({ label, head, children }) => <div className="people-table-wrap" tabIndex={0} role="region" aria-label={label}><table className="people-table"><thead><tr>{head.map(name => <th key={name}>{name}</th>)}</tr></thead><tbody>{children}</tbody></table></div>;
const Messages = ({ error, notice }) => <>{error && <div className="people-notice error" role="alert">{error}</div>}{notice && <div className="people-notice success" role="status">{notice}</div>}</>;

/** Offer data as a file of this device. Nothing is stored in the browser. */
function download(name, data) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
  const link = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.append(link); link.click(); link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function useWork(api, paths) {
  const [state, setState] = useState({ data: {}, loading: true, busy: false, error: "", notice: "" });
  const key = JSON.stringify(paths);
  const load = useCallback(async () => {
    setState(current => ({ ...current, loading: true }));
    const errors = [];
    const pairs = await Promise.all(Object.entries(JSON.parse(key)).map(async ([name, path]) => { try { return [name, await api(path)]; } catch (e) { errors.push(e.message); return [name, null]; } }));
    setState(current => ({ ...current, data: Object.fromEntries(pairs), loading: false, ...(errors.length && { error: [...new Set(errors)].join(" · ") }) }));
  }, [api, key]);
  useEffect(() => { load(); }, [load]);
  /** Send a change; gives the answer, or null after showing what went wrong. */
  const run = async (path, method, body, notice) => {
    setState(current => ({ ...current, busy: true, error: "", notice: "" }));
    try { const answer = await api(path, { method, ...(body && { body: JSON.stringify(body) }) }); setState(current => ({ ...current, busy: false, notice })); await load(); return answer ?? {}; }
    catch (e) { setState(current => ({ ...current, busy: false, error: e.message || "The change could not be saved." })); return null; }
  };
  return { ...state, load, run };
}

export default function PrivacyWorkspace({ api, claims }) {
  const can = permission => has(claims, permission);
  const reads = can("privacy:request:read");
  const work = useWork(api, { ...(reads && { requests: "/api/v1/privacy/requests", holds: "/api/v1/privacy/holds", retention: "/api/v1/privacy/retention" }), ...(can("privacy:notice:write") && { notices: "/api/v1/privacy/notices" }) });
  const { requests, holds, retention, notices } = work.data;
  if (work.loading && !Object.keys(work.data).length) return <div className="people-workspace"><section className="people-panel"><Skeleton rows={6}/></section></div>;
  return <div className="people-workspace">
    <Messages error={work.error} notice={work.notice}/>
    {reads && <Requests api={api} can={can} work={work} requests={requests || []}/>}
    {reads && <Holds can={can} work={work} holds={holds || []}/>}
    {retention?.length > 0 && <Retention can={can} work={work} rows={retention}/>}
    {Array.isArray(notices?.notices) && <Notice key={notices.notices[0] ? `${notices.notices[0].id}-${notices.notices[0].version}` : "none"} can={can} work={work} saved={notices}/>}
  </div>;
}

function Requests({ api, can, work, requests }) {
  const employees = useOptions(api, "/api/v1/hr/employees", can("hr:employee:read"));
  const [form, setForm] = useState({ employee_id: "", kind: "access", text: "" });
  const [notes, setNotes] = useState({});
  const [opened, setOpened] = useState(null); // { id, preview } the request whose person is shown
  const set = key => e => setForm(current => ({ ...current, [key]: e.target.value }));
  const start = async event => {
    event.preventDefault();
    const hold = form.kind === "hold";
    const saved = hold ? await work.run(`/api/v1/privacy/people/${encodeURIComponent(form.employee_id)}/holds`, "POST", { reason: form.text }, "Legal hold placed. This person's data cannot be erased.")
      : await work.run("/api/v1/privacy/requests", "POST", { employee_id: form.employee_id, kind: form.kind, details: form.text || null }, form.kind === "erasure" ? "Sent to a second person for approval." : "Request added.");
    if (saved) setForm({ employee_id: "", kind: "access", text: "" });
  };
  const show = async row => {
    if (opened?.id === row.id) { setOpened(null); return; }
    const preview = row.kind === "erasure" && !row.outcome ? await work.run(`/api/v1/privacy/people/${row.employee_id}`, "GET", undefined, "") : null;
    if (row.outcome || preview) setOpened({ id: row.id, preview });
  };
  const copy = async row => {
    const answer = await work.run(`/api/v1/privacy/people/${row.employee_id}/export`, "POST", undefined, "The copy was saved to your device. Read it before you hand it over: notes may mention other people. Delete the file afterwards.");
    if (answer?.data) download(`personal-data-${row.employee_name.toLowerCase().replaceAll(/[^a-z0-9]+/g, "-")}.json`, answer.data);
  };
  const actions = row => {
    const who = `${KINDS[row.kind]}, ${row.employee_name}`, note = (notes[row.id] || "").trim(), short = note.length < 3;
    const button = (label, action, primary, disabled) => <button key={label} className={`btn ${primary ? "btn-primary" : "btn-quiet"}`} disabled={work.busy || disabled} aria-label={`${label}: ${who}`} onClick={action}>{label}</button>;
    const post = (path, body, notice) => async () => { if (await work.run(`/api/v1/privacy/requests/${row.id}/${path}`, "POST", body, notice)) { setNotes(current => ({ ...current, [row.id]: "" })); setOpened(null); } };
    const out = [], waits = row.status === "Pending Approval", open = row.status === "Open" || waits, handles = can("privacy:request:write");
    if (row.kind === "erasure" && (open || row.outcome)) out.push(button(opened?.id === row.id ? "Hide details" : row.outcome ? "Show what was done" : "Show what happens", () => show(row)));
    if (row.kind === "access" && open && can("privacy:export")) out.push(button("Download copy", () => copy(row)));
    if (row.kind === "erasure" && row.status === "Open" && handles) out.push(button("Send for approval", post("submit", undefined, "Sent to a second person for approval."), true));
    if (waits && can("privacy:erasure:approve")) out.push(button("Approve and erase", post("review", { decision: "approve", reason: note }, "The data was erased. Tell the person what was kept and why."), true, short || opened?.id !== row.id), button("Reject", post("review", { decision: "reject", reason: note }, "Rejected."), false, short));
    if (row.kind !== "erasure" && open && handles) out.push(button("Done", post("close", { done: true, answer: note }, "Request closed."), true, short));
    if (open && handles) out.push(button("Decline", post("close", { done: false, answer: note }, "Request declined."), false, short));
    return { buttons: out, needsNote: open && (handles || (waits && can("privacy:erasure:approve"))) };
  };
  const shown = opened && requests.find(row => row.id === opened.id);
  return <section className="people-panel"><Heading icon={UserRound} title="Requests about personal data" text="A person asks under My work, or you add the request here. An erasure needs a second person and cannot be undone.">
    <RefreshButton onClick={work.load} loading={work.loading}/></Heading>
    {(can("privacy:request:write") || can("privacy:hold:write")) && <form className="people-form" aria-label="Personal-data request" onSubmit={start}>
      <label className="people-field">Person<RecordSelect rows={employees} text={employeeName} value={form.employee_id} onChange={value => setForm(current => ({ ...current, employee_id: value }))} empty="No employees yet"/></label>
      <label className="people-field">What is needed<select value={form.kind} onChange={set("kind")}>{can("privacy:request:write") && Object.entries(KINDS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}{can("privacy:hold:write") && <option value="hold">Legal hold (block erasure)</option>}</select></label>
      <label className="people-field">{form.kind === "hold" ? "Reason" : "Details (optional)"}<input required={form.kind === "hold"} minLength={form.kind === "hold" ? 3 : undefined} maxLength={1000} value={form.text} onChange={set("text")}/></label>
      <button className="btn btn-primary" disabled={work.busy}>{form.kind === "hold" ? "Place hold" : form.kind === "erasure" ? "Send for approval" : "Add request"}</button>
    </form>}
    {requests.length ? <Table label="Requests about personal data" head={["Person", "Request", "Status", "Answer", "Actions"]}>
      {requests.map(row => { const { buttons, needsNote } = actions(row); return <tr key={row.id}><td><b>{row.employee_name}</b></td><td>{KINDS[row.kind]}<small>{day(row.created_at)}</small>{row.details && <small>{row.details}</small>}</td><td><span className={badge(row.status)}>{row.status}</span></td>
        <td>{needsNote ? <input aria-label={`Answer for ${KINDS[row.kind]}, ${row.employee_name}`} placeholder="Answer or reason (required)" maxLength={1000} value={notes[row.id] || ""} onChange={e => setNotes(current => ({ ...current, [row.id]: e.target.value }))}/> : row.answer || "—"}</td><td>{buttons.length ? buttons : "—"}</td></tr>; })}
    </Table> : !work.loading && <Nothing title="No requests" text="Requests for a copy, a correction or erasure appear here."/>}
    {requests.some(row => row.status === "Pending Approval") && can("privacy:erasure:approve") && <p className="field-help">Open &quot;Show what happens&quot; and write a reason before you approve an erasure.</p>}
    {shown && <ErasureDetails row={shown} preview={opened.preview}/>}
  </section>;
}

function ErasureDetails({ row, preview }) {
  const lines = row.outcome || preview?.plan || [];
  const list = (title, items) => items?.length > 0 && <><h3>{title}</h3><ul className="help-text">{items.map(item => <li key={item}>{item}</li>)}</ul></>;
  return <section aria-label={`Erasure of ${row.employee_name}`}><h3>{row.outcome ? "What was done" : `What an erasure does for ${row.employee_name}`}</h3>
    {preview?.blockers?.length > 0 && <div className="people-notice error" role="alert"><Lock size={16}/><span>{preview.blockers.map(item => item.message).join(" ")}</span></div>}
    <Table label="Records and what happens to them" head={["Records", "Number", "Result", "Why it is kept"]}>{lines.map((item, index) => <tr key={index}><td>{item.label}</td><td>{item.records}</td><td>{{ deleted: "Deleted", erased: "Erased", kept: "Kept, no longer linked to the name" }[item.action]}</td>
      <td>{item.reason || "—"}{item.keep_until && <small>Retention period ends {day(item.keep_until)}</small>}</td></tr>)}</Table>
    {list("Delete these files yourself first", preview?.files)}
    {list("Register entries that mention the person; check them yourself", preview?.mentions?.map(item => `${item.register.replaceAll("_", " ")} ${item.code}, revision ${item.revision}`))}
    {list("Not erased; check these yourself", preview?.outside)}
    {row.outcome && <button className="btn btn-quiet" onClick={() => download(`erasure-${row.id.slice(0, 8)}.json`, { request: row.id, decided_at: row.decided_at, records: row.outcome })}>Download this list for the person</button>}
  </section>;
}

function Holds({ can, work, holds }) {
  const [reasons, setReasons] = useState({});
  const active = holds.filter(row => row.active), released = holds.length - active.length;
  return <section className="people-panel"><Heading icon={Lock} title="Legal holds" text="While a hold is active, nothing about the person can be erased."/>
    {active.length ? <Table label="Legal holds" head={["Person", "Reason", "Since", "Release"]}>{active.map(row => <tr key={row.id}><td><b>{row.employee_name}</b></td><td>{row.reason}</td><td>{day(row.placed_at)}</td>
      <td>{can("privacy:hold:release") ? <><input aria-label={`Reason to release the hold on ${row.employee_name}`} placeholder="Reason (required)" maxLength={1000} value={reasons[row.id] || ""} onChange={e => setReasons(current => ({ ...current, [row.id]: e.target.value }))}/>
        <button className="btn btn-quiet" disabled={work.busy || (reasons[row.id] || "").trim().length < 3} aria-label={`Release the hold on ${row.employee_name}`} onClick={() => work.run(`/api/v1/privacy/holds/${row.id}/release`, "POST", { reason: reasons[row.id].trim() }, "Hold released.")}>Release</button></> : "By an approver"}</td></tr>)}</Table>
      : !work.loading && <Nothing title="No active holds" text="Choose Legal hold in the form above to place one."/>}
    {released > 0 && <p className="field-help">{count(released, "hold")} released earlier. The audit trail shows who released {released === 1 ? "it" : "them"}.</p>}</section>;
}

function Retention({ can, work, rows }) {
  const editable = can("privacy:retention:write");
  return <section className="people-panel"><Heading icon={Clock3} title="How long records are kept" text="Counted from the day a person leaves, and applied when an erasure is approved. Nothing is deleted by itself."/>
    <p className="field-help">ASAA does not know which periods the law sets for you. Take advice before you enter them. {!editable && "Only the owner can change them."}</p>
    {rows.map(row => <RetentionRow key={`${row.category}-${row.keep_months}-${row.basis}`} row={row} editable={editable} work={work}/>)}</section>;
}

function RetentionRow({ row, editable, work }) {
  const [form, setForm] = useState({ months: row.keep_months ?? "", basis: row.basis || "" });
  const effect = !row.deletable ? "Never deleted, only unlinked from the name. The period is shown to the person." : row.keep_months === null ? "No period set, so an erasure keeps these records and only unlinks them from the name." : "Deleted by an erasure once the period has passed.";
  if (!editable) return <dl className="my-details"><div><dt>{row.label}</dt><dd>{row.keep_months === null ? "Not set" : count(row.keep_months, "month")}<small className="field-help">{effect}</small></dd></div></dl>;
  return <form className="people-form" aria-label={`Retention: ${row.label}`} onSubmit={event => { event.preventDefault(); work.run(`/api/v1/privacy/retention/${row.category}`, "PUT", { keep_months: form.months === "" ? null : Number(form.months), basis: form.basis.trim() || null }, `Saved: ${row.label}.`); }}>
    <h3>{row.label}</h3>
    <label className="people-field">Months after leaving<input type="number" min={0} max={1200} placeholder="Not set" value={form.months} onChange={e => setForm(current => ({ ...current, months: e.target.value }))}/></label>
    <label className="people-field">Your reason (shown to the person)<input maxLength={500} value={form.basis} onChange={e => setForm(current => ({ ...current, basis: e.target.value }))}/></label>
    <button className="btn btn-quiet" disabled={work.busy}>Save</button><small className="form-note">{effect}</small></form>;
}

function Notice({ can, work, saved }) {
  const draft = saved.notices.find(row => row.status === "Draft"), published = saved.notices.find(row => row.status === "Published");
  const from = draft || published || saved.starter;
  const [form, setForm] = useState({ title: from.title, body: from.body });
  const [reviewed, setReviewed] = useState(false);
  const changed = form.title !== from.title || form.body !== from.body, incomplete = `${form.title} ${form.body}`.toLowerCase().includes(saved.fill_in.toLowerCase());
  const set = key => e => { setForm(current => ({ ...current, [key]: e.target.value })); setReviewed(false); };
  return <section className="people-panel"><Heading icon={FileText} title="Privacy notice" text={published ? `Version ${published.number} was published on ${day(published.published_at)} and confirmed by ${count(published.confirmed_by, "person", "people")}.` : "Nothing is published yet, so nobody is shown a notice."}>
    <span className={`heading-action ${badge(draft || !published ? "pending" : "active")}`}>{draft || !published ? "Draft, needs the owner's review" : "Published"}</span></Heading>
    <form className="people-form" aria-label="Privacy notice" onSubmit={event => { event.preventDefault(); work.run("/api/v1/privacy/notices/draft", "PUT", { ...form, expected_version: draft?.version ?? null }, "Draft saved. The owner has to review and publish it."); }}>
      <label className="people-field wide">Title<input required minLength={3} maxLength={200} value={form.title} onChange={set("title")}/></label>
      <label className="people-field wide">Text<textarea required minLength={20} maxLength={40000} rows={16} value={form.body} onChange={set("body")}/></label>
      <button className="btn btn-quiet" disabled={work.busy || (!changed && !!(draft || published))}>Save draft</button>
      <small className="form-note">{incomplete ? "Replace every part marked [Fill in …] before it can be published." : "The text is a starting point, not legal advice."} Everybody is asked to read a new version at their next sign-in.</small>
    </form>
    {draft && can("privacy:notice:publish") && <div className="people-form"><label className="check-field"><input type="checkbox" checked={reviewed} disabled={changed || incomplete} onChange={e => setReviewed(e.target.checked)}/>I have reviewed this text for the organization</label>
      <button className="btn btn-primary" disabled={work.busy || !reviewed || changed || incomplete} onClick={() => work.run(`/api/v1/privacy/notices/${draft.id}/publish`, "POST", { expected_version: draft.version, reviewed: true }, "Published. Everybody is asked to read it.")}><ShieldCheck size={15}/> Publish version {draft.number}</button>
      {(changed || incomplete) && <small className="form-note">{changed ? "Save your changes first." : "The text is not complete yet."}</small>}</div>}
    {draft && !can("privacy:notice:publish") && <p className="field-help">Only the owner can publish this draft.</p>}
  </section>;
}

/** On "My work": ask for a copy, a correction or erasure of one's own data. */
export function MyDataRequests({ api }) {
  const work = useWork(api, { requests: "/api/v1/privacy/my/requests" });
  const [form, setForm] = useState({ kind: "access", details: "" });
  const requests = Array.isArray(work.data.requests) ? work.data.requests : [];
  const submit = async event => {
    event.preventDefault();
    if (await work.run("/api/v1/privacy/my/requests", "POST", { kind: form.kind, details: form.details.trim() || null }, "Request sent to HR.")) setForm({ kind: "access", details: "" });
  };
  return <section className="people-panel"><Heading icon={ShieldCheck} title="My personal data" text="Ask HR for a copy, a correction or erasure. Pay, finance and audit records may have to be kept; you are told which ones and why."/>
    <Messages error={work.error} notice={work.notice}/>
    <form className="people-form" aria-label="Ask about my data" onSubmit={submit}>
      <label className="people-field">I ask for<select value={form.kind} onChange={e => setForm(current => ({ ...current, kind: e.target.value }))}><option value="access">A copy of my data</option><option value="correction">A correction</option><option value="erasure">Erasure of my data</option></select></label>
      <label className="people-field">{form.kind === "correction" ? "What is wrong" : "Details (optional)"}<input required={form.kind === "correction"} maxLength={1000} value={form.details} onChange={e => setForm(current => ({ ...current, details: e.target.value }))}/></label>
      <button className="btn btn-primary" disabled={work.busy}>Send request</button></form>
    {requests.length > 0 && <Table label="My data requests" head={["Request", "Sent", "Status", "Answer"]}>{requests.map(row => <tr key={row.id}><td>{KINDS[row.kind]}{row.details && <small>{row.details}</small>}</td><td>{day(row.created_at)}</td><td><span className={badge(row.status)}>{row.status}</span></td><td>{row.answer || "—"}</td></tr>)}</Table>}
  </section>;
}
