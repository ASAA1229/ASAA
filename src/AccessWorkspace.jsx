// "Logins & roles": give an employee a sign-in and a role, approve the ones that need it, and prepare the company e-mail domain.
import { useCallback, useEffect, useState } from "react";
import { AtSign, KeyRound, RefreshCw, ShieldCheck } from "lucide-react";
import { RecordSelect, employeeName, useOptions } from "./RecordSelect.jsx";
import { has } from "./pageAccess.js";

const when = value => (value ? new Date(value).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "—");
const badge = value => "status status-" + String(value || "unknown").toLowerCase().replaceAll(" ", "-");
const FORMATS = [["first.last", "first.last"], ["firstlast", "firstlast"], ["f.last", "f.last"], ["first", "first"]];
const Heading = ({ icon: Icon, title, text, children }) => <div className="people-panel-heading"><div className="people-heading-icon"><Icon size={18}/></div><div><h2>{title}</h2><p>{text}</p></div>{children}</div>;

export default function AccessWorkspace({ api, claims, onChanged }) {
  const can = permission => has(claims, permission);
  const [data, setData] = useState({ roles: [], automation: false, requests: [], domain: null });
  const [state, setState] = useState({ busy: false, loading: true, error: "", notice: "" });
  const [form, setForm] = useState({ employee_id: "", role_key: "employee", email: "" });
  const employees = useOptions(api, "/api/v1/hr/employees", can("hr:employee:read"));

  const load = useCallback(async () => {
    setState(current => ({ ...current, loading: true }));
    try {
      const [catalogue, requests, domain] = await Promise.all([api("/api/v1/access/roles"), api("/api/v1/access/requests"), api("/api/v1/access/email-domain")]);
      setData({ ...catalogue, requests, domain });
      setState(current => ({ ...current, loading: false }));
    } catch (e) { setState(current => ({ ...current, loading: false, error: e.message })); }
  }, [api]);
  useEffect(() => { load(); }, [load]);

  const run = async (path, method, body, notice) => {
    setState(current => ({ ...current, busy: true, error: "", notice: "" }));
    try { await api(path, { method, ...(body && { body: JSON.stringify(body) }) }); setState(current => ({ ...current, busy: false, notice })); await load(); onChanged?.(); return true; }
    catch (e) { setState(current => ({ ...current, busy: false, error: e.message || "The change could not be saved." })); return false; }
  };
  const role = data.roles.find(item => item.key === form.role_key);
  const approver = can("identity:access:approve");
  const person = employees?.find(item => item.id === form.employee_id);
  const submit = async event => {
    event.preventDefault();
    const waits = role?.needs_approval && !approver;
    if (await run("/api/v1/access/requests", "POST", { employee_id: form.employee_id, role_key: form.role_key, email: form.email.trim() || null },
      waits ? "Request sent to the owner for approval." : data.automation ? "The invitation e-mail is on its way." : "Request saved. It is sent when automatic invitations are turned on.")) setForm({ employee_id: "", role_key: "employee", email: "" });
  };
  const actions = row => {
    const button = (label, path, body, notice, primary) => <button key={label} className={`btn ${primary ? "btn-primary" : "btn-quiet"}`} disabled={state.busy} aria-label={`${label}: ${row.employee_name}, ${row.role_label}`} onClick={() => run(`/api/v1/access/requests/${row.id}/${path}`, "POST", body, notice)}>{label}</button>;
    const out = [];
    if (row.status === "Pending Approval" && approver) out.push(button("Approve", "review", { decision: "approve" }, "Approved.", true), button("Reject", "review", { decision: "reject" }, "Rejected."));
    if (["Failed", "Expired"].includes(row.status) && can("identity:access:request")) out.push(button("Try again", "retry", undefined, "It will be tried again."));
    if (["Pending Approval", "Approved", "Invited", "Failed"].includes(row.status) && can("identity:access:request")) out.push(button("Withdraw", "withdraw", undefined, "Request withdrawn."));
    if (row.status === "Active" && approver) out.push(button("Remove access", "remove", undefined, "Access will be removed."));
    return out;
  };

  return <div className="people-workspace">
    <section className="people-panel"><Heading icon={KeyRound} title="Give someone a login" text="Pick the employee and a role. The role decides which pages they see.">
      <button className="btn btn-quiet heading-action" onClick={load} disabled={state.loading}><RefreshCw size={14}/>Refresh</button></Heading>
      {state.error && <div className="people-notice error" role="alert">{state.error}</div>}{state.notice && <div className="people-notice success" role="status">{state.notice}</div>}
      {!state.loading && !data.automation && data.roles.length > 0 && <div className="people-notice"><ShieldCheck size={16}/><span><b>Automatic invitations are off.</b> Requests and approvals are saved here and are sent once the sign-in service is connected.</span></div>}
      {can("identity:access:request") && <form className="people-form" aria-label="Give a login" onSubmit={submit}>
        <label className="people-field">Employee<RecordSelect rows={employees} text={employeeName} value={form.employee_id} onChange={value => setForm(current => ({ ...current, employee_id: value }))} empty="Add the employee in People directory first"/></label>
        <label className="people-field">Role<select value={form.role_key} onChange={e => setForm(current => ({ ...current, role_key: e.target.value }))}>{data.roles.map(item => <option key={item.key} value={item.key}>{item.label}</option>)}</select></label>
        <label className="people-field">Sign-in e-mail<input type="email" required={!!person && !person.work_email} value={form.email} placeholder={person?.work_email || "Work e-mail of the employee"} onChange={e => setForm(current => ({ ...current, email: e.target.value }))}/></label>
        <button className="btn btn-primary" disabled={state.busy}>{role?.needs_approval && !approver ? "Ask for approval" : "Give access"}</button>
        {role && <small className="form-note">{role.description}</small>}
      </form>}
    </section>
    <section className="people-panel"><Heading icon={ShieldCheck} title="Logins and requests" text="Leavers lose their login when their exit is completed."/>
      {data.requests.length ? <div className="people-table-wrap" tabIndex={0} role="region" aria-label="Logins and requests"><table className="people-table"><thead><tr><th>Person</th><th>Role</th><th>Status</th><th>Requested</th><th>Actions</th></tr></thead><tbody>
        {data.requests.map(row => <tr key={row.id}><td><b>{row.employee_name}</b><small>{row.email}</small></td><td>{row.role_label}</td>
          <td><span className={badge(row.status)}>{row.status}</span>{row.invitation_expires_at && <small>Valid until {when(row.invitation_expires_at)}</small>}{row.note && <small>{row.note}</small>}</td><td>{when(row.requested_at)}</td><td>{actions(row)}</td></tr>)}
      </tbody></table></div> : !state.loading && <div className="admin-empty"><b>No logins yet</b><span>People you give a login appear here.</span></div>}
    </section>
    <section className="people-panel"><Heading icon={KeyRound} title="What each role sees" text="A role change takes effect the next time the person signs in."/>
      <dl className="my-details">{data.roles.map(item => <div key={item.key}><dt>{item.label}{item.needs_approval && " · owner approves"}</dt><dd>{item.description}</dd></div>)}</dl></section>
    {data.domain && <EmailDomain key={JSON.stringify(data.domain)} saved={data.domain} editable={can("identity:email-domain:write")} busy={state.busy} save={body => run("/api/v1/access/email-domain", "PUT", body, body.active ? "Company e-mail addresses are on." : "Saved. Company e-mail addresses are off.")}/>}
  </div>;
}

function EmailDomain({ saved, editable, busy, save }) {
  const [form, setForm] = useState({ domain: saved.domain || "", address_format: saved.address_format });
  const [owned, setOwned] = useState(false);
  const body = active => ({ domain: form.domain.trim() || null, address_format: form.address_format, active, ownership_confirmed: active && (owned || saved.active) });
  return <section className="people-panel"><Heading icon={AtSign} title="Company e-mail addresses" text={saved.active ? `On. New employees get an address such as ${saved.example}.` : "Paused. Turn this on after the company has bought a domain."}>
    <span className={`heading-action ${badge(saved.active ? "active" : "on hold")}`}>{saved.active ? "On" : "Paused"}</span></Heading>
    <p className="field-help">While this is on, new employees get their address from their name, and logins are only given to addresses on the domain. ASAA makes the address; the mailbox itself comes from your mail provider, such as Google Workspace or Microsoft 365.</p>
    {editable ? <form className="people-form" aria-label="Company e-mail domain" onSubmit={e => { e.preventDefault(); save(body(saved.active)); }}>
      <label className="people-field">Domain<input required={saved.active} value={form.domain} placeholder="yourcompany.com" onChange={e => { setForm(current => ({ ...current, domain: e.target.value })); setOwned(false); }}/></label>
      <label className="people-field">Address format<select value={form.address_format} onChange={e => setForm(current => ({ ...current, address_format: e.target.value }))}>{FORMATS.map(([value, label]) => <option key={value} value={value}>{label}@{form.domain.trim() || "yourcompany.com"}</option>)}</select></label>
      {!saved.active && <label className="check-field"><input type="checkbox" checked={owned} onChange={e => setOwned(e.target.checked)}/>The company owns this domain and its mailboxes work</label>}
      <button className="btn btn-quiet" disabled={busy}>Save</button>
      {saved.active ? <button type="button" className="btn btn-quiet" disabled={busy} onClick={() => save(body(false))}>Pause</button>
        : <button type="button" className="btn btn-primary" disabled={busy || !owned || !form.domain.trim()} onClick={() => save(body(true))}>Turn on</button>}
    </form> : <p className="field-help">Only the owner can change this.</p>}
  </section>;
}
