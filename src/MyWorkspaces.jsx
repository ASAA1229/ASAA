// "My work": a person's own record and leave. "My team": the people who report to a manager, and what waits for the manager's decision.
import { useCallback, useEffect, useState } from "react";
import { ArrowUpRight, CalendarDays, UserRound, Users } from "lucide-react";
import { canOpen, has } from "./pageAccess.js";
import { today } from "./timeZones.js";
import { MyDataRequests } from "./PrivacyWorkspace.jsx";
import { count, day, statusClass as badge } from "./format.js";
import { RefreshButton, Skeleton } from "./ui.jsx";

const Heading = ({ icon: Icon, title, text, children }) => <div className="people-panel-heading"><div className="people-heading-icon"><Icon size={18}/></div><div><h2>{title}</h2><p>{text}</p></div>{children}</div>;
const Nothing = ({ title, text }) => <div className="admin-empty"><b>{title}</b><span>{text}</span></div>;

/** Load several addresses; one that fails gives its message and leaves the others usable. */
function useRecords(api, paths) {
  const [state, setState] = useState({ data: {}, error: "", loading: true });
  const key = JSON.stringify(paths);
  const load = useCallback(async () => {
    setState(current => ({ ...current, loading: true }));
    const errors = [];
    const pairs = await Promise.all(Object.entries(JSON.parse(key)).map(async ([name, path]) => {
      try { return [name, await api(path)]; } catch (e) { errors.push(e.message); return [name, null]; }
    }));
    setState({ data: Object.fromEntries(pairs), error: [...new Set(errors)].join(" · "), loading: false });
  }, [api, key]);
  useEffect(() => { load(); }, [load]);
  return { ...state, reload: load };
}

function useAction(api, reload, onChanged) {
  const [state, setState] = useState({ busy: false, error: "", notice: "" });
  const run = async (path, body, notice) => {
    setState({ busy: true, error: "", notice: "" });
    try { await api(path, { method: "POST", body: JSON.stringify(body) }); setState({ busy: false, error: "", notice }); await reload(); onChanged?.(); return true; }
    catch (e) { setState({ busy: false, error: e.message || "The change could not be saved.", notice: "" }); return false; }
  };
  return { ...state, run };
}

const Messages = ({ error, notice }) => <>{error && <div className="people-notice error" role="alert">{error}</div>}{notice && <div className="people-notice success" role="status">{notice}</div>}</>;

const LINKS = [["Attendance & shifts", "Clock in and out"], ["Timesheets", "Record hours worked"], ["Expenses", "Claim money you spent"], ["Procurement", "Ask to buy something"],
  ["Policies & procedures", "Read company policies"], ["Announcements & communication", "Company news"], ["Calendar & meetings", "Meetings in your time zone"]];

export function MyWorkWorkspace({ api, claims, setSection }) {
  const linkedPath = has(claims, "hr:self:read");
  const profile = useRecords(api, linkedPath ? { me: "/api/v1/my/profile" } : {});
  const me = profile.data.me;
  const showLeave = has(claims, "hr:leave:self") && !!me?.linked;
  return <div className="people-workspace">
    <section className="people-panel"><Heading icon={UserRound} title="My details" text="Your employee record. Ask HR if something is wrong.">
      <RefreshButton onClick={profile.reload} loading={profile.loading}/></Heading>
      <Messages error={profile.error}/>
      {profile.loading && !me && linkedPath && <Skeleton rows={3} label="Loading your details…"/>}
      {me?.linked && <dl className="my-details">{[["Name", me.name], ["Employee code", me.employee_code], ["Job role", me.position_title], ["Department", me.department], ["Reports to", me.manager],
        ["Work e-mail", me.work_email], ["Employment", me.employment_type], ["Hire date", me.hire_date && day(me.hire_date)]].map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value || "—"}</dd></div>)}</dl>}
      {me && !me.linked && <Nothing title="Your sign-in is not linked to an employee record yet" text="After you accept an invitation this can take a minute: select Refresh. If it stays like this, ask HR."/>}
    </section>
    {showLeave && <MyLeave api={api}/>}
    {me?.linked && <MyDataRequests api={api}/>}
    <section className="people-panel"><Heading icon={ArrowUpRight} title="Go to" text="Your other pages"/>
      <div className="module-list">{LINKS.filter(([page]) => canOpen(page, claims)).map(([page, hint]) => <button key={page} onClick={() => setSection(page)}><span className="module-icon"><ArrowUpRight size={18}/></span><span><b>{page}</b><small>{hint}</small></span></button>)}</div>
    </section>
  </div>;
}

function MyLeave({ api }) {
  const thisYear = Number(today().slice(0, 4));
  const [year, setYear] = useState(thisYear);
  const leave = useRecords(api, { leave: `/api/v1/my/leave?year=${year}` });
  const action = useAction(api, leave.reload);
  const [form, setForm] = useState({});
  const set = key => e => setForm(current => ({ ...current, [key]: e.target.value }));
  const { balances = [], requests = [] } = leave.data.leave || {};
  const submit = async event => {
    event.preventDefault();
    if (await action.run("/api/v1/my/leave-requests", { leave_category: form.category, start_date: form.start, end_date: form.end, reason: form.reason || null }, "Leave requested. It now waits for a decision.")) setForm({});
  };
  return <section className="people-panel"><Heading icon={CalendarDays} title="My leave" text="Request time off and follow the decision."/>
    <Messages error={action.error || leave.error} notice={action.notice}/>
    <form className="people-form" aria-label="Request leave" onSubmit={submit}>
      <label className="people-field">Leave type<input required maxLength={64} list="leave-types" value={form.category || ""} onChange={set("category")} placeholder="For example Annual"/><datalist id="leave-types">{balances.map(b => <option key={b.leave_category} value={b.leave_category}/>)}</datalist></label>
      <label className="people-field">First day<input required type="date" value={form.start || ""} onChange={set("start")}/></label>
      <label className="people-field">Last day<input required type="date" min={form.start} value={form.end || ""} onChange={set("end")}/></label>
      <label className="people-field">Reason (optional)<input maxLength={2000} value={form.reason || ""} onChange={set("reason")}/></label>
      <button className="btn btn-primary" disabled={action.busy}>Request leave</button>
    </form>
    <div className="people-form leave-balance"><label className="people-field">Balance for<select value={year} onChange={e => setYear(Number(e.target.value))}>{[thisYear - 1, thisYear, thisYear + 1].map(y => <option key={y}>{y}</option>)}</select></label>
      {balances.map(b => <small key={b.leave_category}><b>{b.leave_category}</b>: {b.remaining_days === null ? "no yearly number set" : `${b.remaining_days} of ${b.entitlement_days} days left`} · {b.used_days} taken · {b.pending_days} waiting</small>)}
      {!balances.length && !leave.loading && <small>No leave types are set up for this year yet.</small>}</div>
    {requests.length ? <div className="people-table-wrap" tabIndex={0} role="region" aria-label="My leave requests"><table className="people-table"><thead><tr><th>Type</th><th>Dates</th><th>Status</th><th>Note</th><th>Actions</th></tr></thead><tbody>
      {requests.map(r => <tr key={r.id}><td>{r.leave_category}</td><td>{day(r.start_date)} – {day(r.end_date)}</td><td><span className={badge(r.status)}>{r.status}</span></td><td>{r.review_note || "—"}</td>
        <td>{(r.status === "Submitted" || (r.status === "Approved" && r.start_date > today())) && <button className="btn btn-quiet" disabled={action.busy} aria-label={`Cancel leave from ${day(r.start_date)}`} onClick={() => action.run(`/api/v1/my/leave-requests/${r.id}/cancel`, {}, "Leave cancelled.")}>Cancel</button>}</td></tr>)}
    </tbody></table></div> : !leave.loading && <Nothing title="No leave requests" text="Your requests appear here."/>}
  </section>;
}

export function MyTeamWorkspace({ api, claims, onChanged }) {
  const can = permission => has(claims, permission);
  const paths = { ...(can("hr:team:read") && { members: "/api/v1/team/members", names: "/api/v1/team/subjects" }), ...(can("hr:leave:review:team") && { leave: "/api/v1/team/leave-requests" }),
    ...(can("tms:timesheet:review:team") && { timesheets: "/api/v1/team/timesheets" }), ...(can("expense:claim:review:team") && { expenses: "/api/v1/team/expenses" }) };
  const team = useRecords(api, paths);
  const action = useAction(api, team.reload, onChanged);
  const [reasons, setReasons] = useState({});
  const { members, names } = team.data;
  const person = subject => names?.[subject] || subject;
  const rows = [
    ...(team.data.leave || []).map(r => ({ id: r.id, kind: "Leave", who: r.employee_name, what: `${r.leave_category}, ${day(r.start_date)} – ${day(r.end_date)}`, extra: r.reason, status: r.status,
      decide: (approve, reason) => [`/api/v1/team/leave-requests/${r.id}/review`, { decision: approve ? "Approved" : "Rejected", review_note: reason || null }] })),
    ...(team.data.timesheets || []).map(r => ({ id: r.id, kind: "Timesheet", who: person(r.employee_subject), what: `${count(Number(r.total_hours), "hour")}, ${day(r.period_start)} – ${day(r.period_end)}`, status: r.status, needsReason: true,
      decide: (approve, reason) => [`/api/v1/team/timesheets/${r.id}/review`, { decision: approve ? "approve" : "reject", reason, expected_version: r.version }] })),
    ...(team.data.expenses || []).map(r => ({ id: r.id, kind: "Expense", who: person(r.employee_subject), what: `${r.currency} ${r.amount}, ${day(r.expense_date)}`, extra: r.description, status: r.status, needsReason: true,
      decide: (approve, reason) => [`/api/v1/team/expenses/${r.id}/review`, { decision: approve ? "approve" : "reject", reason, expected_version: r.version }] }))
  ];
  const waiting = rows.filter(r => r.status === "Submitted"), done = rows.filter(r => r.status !== "Submitted");
  const decide = async (row, approve) => { const reason = (reasons[row.id] || "").trim(); await action.run(...row.decide(approve, reason), `${row.kind} of ${row.who} ${approve ? "approved" : "rejected"}.`); };
  const cells = row => <><td><b>{row.who}</b></td><td>{row.kind}</td><td>{row.what}{row.extra && <small>{row.extra}</small>}</td></>;
  return <div className="people-workspace">
    <section className="people-panel"><Heading icon={CalendarDays} title="Waiting for your decision" text="Leave, timesheets and expenses of the people who report to you. Timesheets and expenses need a short reason before you can decide.">
      <RefreshButton onClick={team.reload} loading={team.loading}/></Heading>
      <Messages error={action.error || team.error} notice={action.notice}/>
      {waiting.length ? <div className="people-table-wrap" tabIndex={0} role="region" aria-label="Waiting for your decision"><table className="people-table"><thead><tr><th>Person</th><th>Kind</th><th>Details</th><th>Note</th><th>Decision</th></tr></thead><tbody>
        {waiting.map(row => { const short = row.needsReason && (reasons[row.id] || "").trim().length < 3; return <tr key={row.id}>{cells(row)}
          <td><input aria-label={`Note for ${row.kind.toLowerCase()} of ${row.who}`} placeholder={row.needsReason ? "Reason (required)" : "Note (optional)"} maxLength={1000} value={reasons[row.id] || ""} onChange={e => setReasons(current => ({ ...current, [row.id]: e.target.value }))}/></td>
          <td><button className="btn btn-primary" disabled={action.busy || short} aria-label={`Approve ${row.kind.toLowerCase()} of ${row.who}`} onClick={() => decide(row, true)}>Approve</button> <button className="btn btn-quiet" disabled={action.busy || short} aria-label={`Reject ${row.kind.toLowerCase()} of ${row.who}`} onClick={() => decide(row, false)}>Reject</button></td></tr>; })}
      </tbody></table></div> : team.loading ? <Skeleton rows={3}/> : <Nothing title="Nothing is waiting" text="New requests of your team appear here."/>}
    </section>
    <section className="people-panel"><Heading icon={Users} title="My team" text="People whose employment record names you as their manager."/>
      {members?.length ? <div className="people-table-wrap" tabIndex={0} role="region" aria-label="My team"><table className="people-table"><thead><tr><th>Name</th><th>Job role</th><th>Work e-mail</th><th>Status</th></tr></thead><tbody>
        {members.map(m => <tr key={m.employee_id}><td><b>{m.name}</b></td><td>{m.position_title || "—"}</td><td>{m.work_email || "—"}</td><td><span className={badge(m.status)}>{m.status}</span></td></tr>)}</tbody></table></div>
        : team.loading ? <Skeleton rows={3}/> : <Nothing title="Nobody reports to you yet" text="HR sets the manager of a person under Employment lifecycle. Your own sign-in must be linked to your employee record too."/>}
    </section>
    {done.length > 0 && <section className="people-panel"><Heading icon={CalendarDays} title="Earlier decisions" text="Requests that are already decided or cancelled."/>
      <div className="people-table-wrap" tabIndex={0} role="region" aria-label="Earlier decisions"><table className="people-table"><thead><tr><th>Person</th><th>Kind</th><th>Details</th><th>Status</th></tr></thead><tbody>
        {done.map(row => <tr key={row.id}>{cells(row)}<td><span className={badge(row.status)}>{row.status}</span></td></tr>)}</tbody></table></div></section>}
  </div>;
}
