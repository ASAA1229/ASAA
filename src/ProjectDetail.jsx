import { useCallback, useEffect, useState } from "react";
import { Check } from "lucide-react";

const cell = value => (value === null || value === undefined || value === "" ? "-" : String(value));
const call = (api, path, body, method = "POST") => api(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });

const MESSAGES = {
  dependency_cycle: "That dependency would create a cycle, so it was not added.",
  dependency_exists: "That dependency already exists.",
  dependency_other_project: "A task can only depend on a task in the same project.",
  member_has_open_tasks: "This member still has open tasks. Reassign or complete them before removing the member.",
  already_a_member: "That person is already on the project (the manager is always a member).",
  billing_runs_pending: "A billing run is waiting for approval, so the rate cannot change yet.",
  assignee_not_project_member: "Assign tasks only to the project manager or a project member.",
  project_closed_or_archived: "The project is closed or archived, so it cannot be changed.",
};
/* The API reports failures as a JSON detail ({"code": ...}); show the plain-language reason. */
export function explain(error) {
  const text = error?.message || "The action could not be completed.";
  try {
    const detail = JSON.parse(text);
    const base = MESSAGES[detail.code] || detail.code || text;
    return detail.blocked_by ? `${base} Blocked by: ${detail.blocked_by.join(", ")}.` : base;
  } catch { return text; }
}

function useAction(reload) {
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (fn, success) => {
    setBusy(true); setError(""); setNotice("");
    try { await fn(); setNotice(success); await reload?.(); } catch (e) { setError(explain(e)); } finally { setBusy(false); }
  };
  return { error, notice, busy, run };
}

function Feedback({ error, notice }) {
  return <>{error && <div className="notice" role="alert">{error}</div>}{notice && <div className="admin-success" role="status"><Check size={15} />{notice}</div>}</>;
}
function Field({ label, children }) { return <label className="field"><span>{label}</span>{children}</label>; }
function Rows({ columns, rows, empty, actions }) {
  if (!rows.length) return <div className="admin-empty"><b>{empty}</b></div>;
  return <div className="table-wrap"><table><thead><tr>{columns.map(([h]) => <th key={h}>{h}</th>)}{actions && <th>Actions</th>}</tr></thead>
    <tbody>{rows.map((r, i) => <tr key={r.id || r.key || i}>{columns.map(([h, get]) => <td key={h}>{cell(get(r))}</td>)}{actions && <td>{actions(r)}</td>}</tr>)}</tbody></table></div>;
}

/* Budget (committed vs actual), members and the guarded edits of one project. */
export function ProjectDetail({ api, permissions, project, onChanged }) {
  const [data, setData] = useState({ budget: null, overview: null });
  const [loadError, setLoadError] = useState("");
  const [member, setMember] = useState({ subject: "", role: "Member" });
  const [budget, setBudget] = useState("");
  const [rate, setRate] = useState("");
  const load = useCallback(async () => {
    try {
      const [b, o] = await Promise.all([api(`/api/v1/delivery/projects/${project.id}/budget`), api(`/api/v1/delivery/projects/${project.id}/overview`)]);
      setData({ budget: b, overview: o }); setLoadError("");
    } catch (e) { setLoadError(explain(e)); }
  }, [api, project.id]);
  useEffect(() => { load(); }, [load]);
  const { error, notice, busy, run } = useAction(async () => { await load(); await onChanged?.(); });
  const canWrite = permissions.includes("delivery:project:write");
  const canManage = permissions.includes("delivery:project:manage");
  const { budget: b, overview: o } = data;
  const base = `/api/v1/delivery/projects/${project.id}`;
  return <section className="panel list-panel" aria-label={`Project ${project.code} details`}>
    <div className="list-heading"><div><h2>{project.code} budget and members</h2><p>Committed is approved purchase orders (or approved requests with no order yet); actual is approved expenses and approved time at the project rate.</p></div></div>
    <Feedback error={error || loadError} notice={notice} />
    {b && <>
      <Rows empty="No budget data" rows={[{ key: "b", ...b }]} columns={[["Budget", r => r.budget_amount], ["Actual", r => r.actual], ["Committed", r => r.committed], ["Total", r => r.total_spend],
        ["Remaining", r => r.remaining], ["Spend %", r => r.spend_pct], ["Over budget", r => (r.over_budget ? "Yes" : "No")], ["Currency", r => r.currency]]} />
      <Rows empty="No lines" rows={Object.entries(b.lines).map(([k, v]) => ({ key: k, line: k.replace(/_/g, " "), amount: v }))} columns={[["Line", r => r.line], ["Amount", r => r.amount]]} />
      {b.other_currency_items_not_converted > 0 && <small className="field-help">{b.other_currency_items_not_converted} item(s) in another currency are not included.</small>}
    </>}
    {canWrite && <form className="form-grid" aria-label="Edit budget" onSubmit={e => { e.preventDefault(); run(() => call(api, base, { budget_amount: budget }, "PATCH"), "Budget updated."); }}>
      <Field label="Budget amount"><input required inputMode="decimal" value={budget} onChange={e => setBudget(e.target.value)} /></Field>
      <button className="btn btn-primary" disabled={busy}>Set budget</button></form>}
    {canManage && <form className="form-grid" aria-label="Edit rate" onSubmit={e => { e.preventDefault(); run(() => call(api, base, { hourly_rate: rate }, "PATCH"), "Hourly rate updated and audited."); }}>
      <Field label="Hourly billing rate"><input required inputMode="decimal" value={rate} onChange={e => setRate(e.target.value)} /></Field>
      <button className="btn btn-primary" disabled={busy}>Set rate</button></form>}
    <h3>Members</h3>
    {o && <Rows empty="No members" rows={o.members.map(m => ({ ...m, key: m.subject }))} columns={[["Person", r => r.subject], ["Role", r => r.role]]}
      actions={r => canWrite && r.role !== "Manager" && <button className="btn btn-quiet" disabled={busy} onClick={() => run(() => call(api, `${base}/members/${encodeURIComponent(r.subject)}`, undefined, "DELETE"), `${r.subject} removed.`)}>Remove {r.subject}</button>} />}
    {canWrite && <form className="form-grid" aria-label="Add member" onSubmit={e => { e.preventDefault(); run(async () => { await call(api, `${base}/members`, member); setMember({ subject: "", role: "Member" }); }, "Member added."); }}>
      <Field label="Member subject"><input required value={member.subject} onChange={e => setMember(m => ({ ...m, subject: e.target.value }))} /></Field>
      <Field label="Member role"><input required minLength={2} value={member.role} onChange={e => setMember(m => ({ ...m, role: e.target.value }))} /></Field>
      <button className="btn btn-primary" disabled={busy}>Add member</button></form>}
  </section>;
}

/* Dependencies, comments, attachments (metadata only) and activity history of one task. */
export function TaskDetail({ api, permissions, task, projectTasks, onChanged }) {
  const [state, setState] = useState({ detail: null, comments: [], attachments: [], activity: [] });
  const [loadError, setLoadError] = useState("");
  const [dependency, setDependency] = useState("");
  const [comment, setComment] = useState("");
  const [file, setFile] = useState({ file_name: "", storage_reference: "" });
  const base = `/api/v1/delivery/tasks/${task.id}`;
  const load = useCallback(async () => {
    try {
      const [detail, comments, attachments, activity] = await Promise.all([api(base), api(`${base}/comments`), api(`${base}/attachments`), api(`${base}/activity`)]);
      setState({ detail, comments, attachments, activity }); setLoadError("");
    } catch (e) { setLoadError(explain(e)); }
  }, [api, base]);
  useEffect(() => { load(); }, [load]);
  const { error, notice, busy, run } = useAction(async () => { await load(); await onChanged?.(); });
  const canWrite = permissions.includes("delivery:task:write");
  const { detail, comments, attachments, activity } = state;
  const codeOf = id => projectTasks.find(t => t.id === id)?.code || id;
  const candidates = projectTasks.filter(t => t.id !== task.id && !(detail?.depends_on || []).includes(t.id));
  return <section className="panel list-panel" aria-label={`Task ${task.code} details`}>
    <div className="list-heading"><div><h2>{task.code} {task.title}</h2><p>Dependencies block starting and completing; cycles are refused.</p></div></div>
    <Feedback error={error || loadError} notice={notice} />
    <h3>Dependencies</h3>
    {detail && <Rows empty="No dependencies" rows={detail.depends_on.map(id => ({ key: id, id, code: codeOf(id) }))} columns={[["Depends on", r => r.code]]}
      actions={r => canWrite && <button className="btn btn-quiet" disabled={busy} onClick={() => run(() => call(api, `${base}/dependencies/${r.id}`, undefined, "DELETE"), `Dependency on ${r.code} removed.`)}>Remove dependency on {r.code}</button>} />}
    {canWrite && <form className="form-grid" aria-label="Add dependency" onSubmit={e => { e.preventDefault(); run(async () => { await call(api, `${base}/dependencies`, { depends_on_task_id: dependency }); setDependency(""); }, "Dependency added."); }}>
      <Field label="Depends on task"><select required value={dependency} onChange={e => setDependency(e.target.value)}><option value="">Select a task</option>{candidates.map(t => <option key={t.id} value={t.id}>{t.code} {t.title}</option>)}</select></Field>
      <button className="btn btn-primary" disabled={busy}>Add dependency</button></form>}
    <h3>Comments</h3>
    <Rows empty="No comments" rows={comments} columns={[["Author", r => r.author_subject], ["Comment", r => r.body], ["When", r => r.created_at]]} />
    {canWrite && <form className="form-grid" aria-label="Add comment" onSubmit={e => { e.preventDefault(); run(async () => { await call(api, `${base}/comments`, { body: comment }); setComment(""); }, "Comment added."); }}>
      <Field label="Comment"><input required maxLength={4000} value={comment} onChange={e => setComment(e.target.value)} /></Field>
      <button className="btn btn-primary" disabled={busy}>Add comment</button></form>}
    <h3>Attachments</h3>
    <small className="field-help">Only the file name and its private storage reference are recorded; links with credentials or signed queries are refused.</small>
    <Rows empty="No attachments" rows={attachments} columns={[["File", r => r.file_name], ["Storage reference", r => r.storage_reference], ["Uploaded by", r => r.uploaded_by]]}
      actions={r => canWrite && <button className="btn btn-quiet" disabled={busy} onClick={() => run(() => call(api, `${base}/attachments/${r.id}`, undefined, "DELETE"), "Attachment removed.")}>Remove {r.file_name}</button>} />
    {canWrite && <form className="form-grid" aria-label="Add attachment" onSubmit={e => { e.preventDefault(); run(async () => { await call(api, `${base}/attachments`, file); setFile({ file_name: "", storage_reference: "" }); }, "Attachment recorded."); }}>
      <Field label="File name"><input required value={file.file_name} onChange={e => setFile(f => ({ ...f, file_name: e.target.value }))} /></Field>
      <Field label="Storage reference"><input required value={file.storage_reference} onChange={e => setFile(f => ({ ...f, storage_reference: e.target.value }))} /></Field>
      <button className="btn btn-primary" disabled={busy}>Add attachment</button></form>}
    <h3>Activity history</h3>
    <Rows empty="No activity" rows={activity.map((a, i) => ({ ...a, key: i }))} columns={[["Action", r => r.action], ["By", r => r.actor], ["When", r => r.at]]} />
  </section>;
}
