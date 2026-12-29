import { useCallback, useEffect, useState } from "react";
import { Check, RefreshCw } from "lucide-react";
import { RecordSelect, useOptions } from "./RecordSelect.jsx";
import { ProjectDetail, TaskDetail } from "./ProjectDetail.jsx";

const permissionsOf = claims => (Array.isArray(claims?.permissions) ? claims.permissions : []);
const today = () => new Date().toISOString().slice(0, 10);
const plusDays = days => { const d = new Date(); d.setDate(d.getDate() + days); return d.toISOString().slice(0, 10); };
const cell = value => (value === null || value === undefined || value === "" ? "-" : String(value));
const post = (api, path, body, method = "POST") => api(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });

function Field({ label, children }) { return <label className="field"><span>{label}</span>{children}</label>; }

function Table({ columns, rows, empty, actions }) {
  if (!rows.length) return <div className="admin-empty"><b>{empty}</b><span>Nothing to show for this session yet.</span></div>;
  return <div className="table-wrap"><table><thead><tr>{columns.map(([h]) => <th key={h}>{h}</th>)}{actions && <th>Actions</th>}</tr></thead>
    <tbody>{rows.map(row => <tr key={row.id || row.key}>{columns.map(([h, get]) => <td key={h}>{cell(get(row))}</td>)}{actions && <td>{actions(row)}</td>}</tr>)}</tbody></table></div>;
}

/* Projects, tasks, workload dashboard and utilization (delivery projects). Statuses, overdue and progress all come from the API. */
export default function ProjectsPanel({ api, claims, connected }) {
  const permissions = permissionsOf(claims);
  const canProjects = connected && permissions.includes("delivery:project:read");
  const canTasks = connected && permissions.includes("delivery:task:read");
  const [state, setState] = useState({ dashboard: null, projects: [], tasks: [], loading: false, error: "" });
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const engagements = useOptions(api, "/api/v1/delivery/engagements", connected && permissions.includes("delivery:engagement:read"));
  const [selected, setSelected] = useState("");
  const [detailProject, setDetailProject] = useState("");
  const [detailTask, setDetailTask] = useState("");
  const [reason, setReason] = useState("");
  const [util, setUtil] = useState({ start: plusDays(-30), end: today(), report: null });
  const [project, setProject] = useState({ code: "", name: "", engagement_id: "", priority: "Medium", due_date: plusDays(30) });
  const [task, setTask] = useState({ code: "", title: "", assignee_subject: "", priority: "Medium", due_date: plusDays(7), estimated_hours: "" });

  const load = useCallback(async () => {
    if (!canProjects) return;
    setState(s => ({ ...s, loading: true, error: "" }));
    try {
      const [dashboard, projects, tasks] = await Promise.all([api("/api/v1/delivery/dashboard"), api("/api/v1/delivery/projects"), canTasks ? api("/api/v1/delivery/tasks") : Promise.resolve([])]);
      setState({ dashboard, projects: Array.isArray(projects) ? projects : [], tasks: Array.isArray(tasks) ? tasks : [], loading: false, error: "" });
    } catch (e) { setState(s => ({ ...s, loading: false, error: e.message || "Could not load projects." })); }
  }, [api, canProjects, canTasks]);
  useEffect(() => { load(); }, [load]);

  const act = async (fn, success) => {
    setBusy(true); setError(""); setNotice("");
    try { await fn(); setNotice(success); await load(); } catch (e) { setError(e.message || "The action could not be completed."); } finally { setBusy(false); }
  };
  const needReason = () => { if (reason.trim().length < 3) throw new Error("Enter a reason first."); return reason.trim(); };
  const set = (setter, key) => e => setter(v => ({ ...v, [key]: e.target.value }));

  if (!canProjects) return null;
  const { dashboard, projects, tasks } = state;
  const visibleTasks = selected ? tasks.filter(t => t.project_id === selected) : tasks;
  const createProject = e => { e.preventDefault(); act(() => post(api, "/api/v1/delivery/projects", { ...project, due_date: project.due_date || null }), "Project created. A second person activates it."); };
  const createTask = e => {
    e.preventDefault();
    act(() => post(api, `/api/v1/delivery/projects/${selected}/tasks`, { code: task.code, title: task.title, priority: task.priority, assignee_subject: task.assignee_subject || null,
      due_date: task.due_date || null, estimated_hours: task.estimated_hours || null }), "Task created.");
  };
  const taskStatus = (row, status) => act(() => post(api, `/api/v1/delivery/tasks/${row.id}/status`, { status, reason: status === "Cancelled" ? needReason() : undefined }), `Task ${status.toLowerCase()}.`);
  const runUtilization = () => act(async () => {
    const report = await api(`/api/v1/delivery/reports/utilization?period_start=${util.start}&period_end=${util.end}`);
    setUtil(u => ({ ...u, report }));
  }, "Utilization report loaded.");

  return <div className="admin-workspace" aria-label="Projects and tasks">
    {error && <div className="notice" role="alert">{error}</div>}
    {state.error && <div className="notice" role="alert">{state.error}</div>}
    {notice && <div className="admin-success" role="status"><Check size={15} />{notice}</div>}
    {dashboard && <section className="panel list-panel" aria-label="Work dashboard">
      <div className="list-heading"><div><h2>Work dashboard</h2><p>Progress, workload and overdue work as of {dashboard.as_of}, limited to the projects you may see.</p></div>
        <button className="btn btn-quiet" onClick={load} disabled={state.loading}><RefreshCw size={14} />Refresh</button></div>
      <div className="table-wrap"><table><thead><tr>{Object.keys(dashboard.task_status).map(s => <th key={s}>{s}</th>)}</tr></thead>
        <tbody><tr>{Object.values(dashboard.task_status).map((v, i) => <td key={i}>{v}</td>)}</tr></tbody></table></div>
      {Object.keys(dashboard.pending_approvals).length > 0 && <p>Pending approvals: {Object.entries(dashboard.pending_approvals).map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(", ")}</p>}
      <h3>Workload</h3>
      <Table empty="No open work" rows={dashboard.workload.map(w => ({ ...w, key: w.assignee_subject }))}
        columns={[["Assignee", r => r.assignee_subject], ["Open tasks", r => r.open_tasks], ["Overdue", r => r.overdue_tasks], ["Estimated hours", r => r.estimated_hours]]} />
      <h3>Overdue tasks</h3>
      <Table empty="Nothing overdue" rows={dashboard.overdue_tasks} columns={[["Task", r => `${r.code} ${r.title}`], ["Project", r => r.project_code], ["Assignee", r => r.assignee_subject], ["Due", r => r.due_date], ["Days overdue", r => r.days_overdue]]} />
    </section>}
    <section className="panel list-panel" aria-label="Projects">
      <div className="list-heading"><div><h2>Projects</h2><p>Select a project to see and add its tasks. Progress is the share of non-cancelled tasks completed.</p></div></div>
      <div className="field"><span>Reason for the next status change or cancellation</span><input aria-label="Reason" value={reason} onChange={e => setReason(e.target.value)} /></div>
      <Table empty="No projects" rows={projects} columns={[["Code", r => r.code], ["Name", r => r.name], ["Status", r => r.status], ["Priority", r => r.priority], ["Due", r => r.due_date], ["Manager", r => r.manager_subject]]}
        actions={row => <>
          <button className="btn btn-quiet" onClick={() => setSelected(row.id === selected ? "" : row.id)}>{row.id === selected ? "Show all tasks" : "Show tasks"}</button>
          <button className="btn btn-quiet" onClick={() => setDetailProject(row.id === detailProject ? "" : row.id)}>{row.id === detailProject ? "Hide budget" : "Budget and members"}</button>
          {permissions.includes("delivery:project:manage") && row.status === "Draft" && <button className="btn btn-quiet" disabled={busy} onClick={() => act(() => post(api, `/api/v1/delivery/projects/${row.id}/status`, { status: "Active", reason: needReason() }), "Project activated.")}>Activate</button>}
          {permissions.includes("delivery:project:manage") && row.status === "Active" && <button className="btn btn-quiet" disabled={busy} onClick={() => act(() => post(api, `/api/v1/delivery/projects/${row.id}/status`, { status: "Closed", reason: needReason() }), "Project closed.")}>Close</button>}
          {permissions.includes("delivery:project:manage") && row.status !== "Active" && <button className="btn btn-quiet" disabled={busy} onClick={() => act(() => post(api, `/api/v1/delivery/projects/${row.id}/archive`, { archived: true, reason: needReason() }), "Project archived.")}>Archive</button>}
        </>} />
      {dashboard && <Table empty="No progress yet" rows={dashboard.projects} columns={[["Project", r => r.code], ["Progress %", r => r.progress_pct], ["Overdue", r => (r.overdue ? "Yes" : "No")]]} />}
      {permissions.includes("delivery:project:write") && <form className="form-grid" onSubmit={createProject} aria-label="Create project">
        <Field label="Project code"><input required value={project.code} onChange={set(setProject, "code")} /></Field>
        <Field label="Project name"><input required minLength={3} value={project.name} onChange={set(setProject, "name")} /></Field>
        <Field label="Client engagement"><RecordSelect rows={engagements} text={row => row.name || row.title || row.code || row.id} value={project.engagement_id} onChange={value => setProject(p => ({ ...p, engagement_id: value }))} empty="Create a client engagement first" /></Field>
        <Field label="Priority"><select value={project.priority} onChange={set(setProject, "priority")}>{["Low", "Medium", "High", "Critical"].map(p => <option key={p}>{p}</option>)}</select></Field>
        <Field label="Due date"><input type="date" value={project.due_date} onChange={set(setProject, "due_date")} /></Field>
        <button className="btn btn-primary" disabled={busy}>Create project</button></form>}
    </section>
    {detailProject && projects.find(p => p.id === detailProject) && <ProjectDetail key={detailProject} api={api} permissions={permissions} project={projects.find(p => p.id === detailProject)} onChanged={load} />}
    {canTasks && <section className="panel list-panel" aria-label="Tasks">
      <div className="list-heading"><div><h2>Tasks</h2><p>Overdue is derived from the due date; a task cannot start while a dependency is open.</p></div></div>
      <Table empty="No tasks" rows={visibleTasks} columns={[["Code", r => r.code], ["Title", r => r.title], ["Status", r => (r.overdue ? `${r.status} (overdue)` : r.status)], ["Priority", r => r.priority], ["Assignee", r => r.assignee_subject],
        ["Due", r => r.due_date], ["Estimated h", r => r.estimated_hours], ["Actual h", r => r.actual_hours]]}
        actions={row => <><button className="btn btn-quiet" onClick={() => setDetailTask(row.id === detailTask ? "" : row.id)}>{row.id === detailTask ? "Hide details" : "Details"}</button>{permissions.includes("delivery:task:write") && <>
          {row.status === "Pending" && <button className="btn btn-quiet" disabled={busy} onClick={() => taskStatus(row, "In Progress")}>Start</button>}
          {["Pending", "In Progress"].includes(row.status) && <button className="btn btn-quiet" disabled={busy} onClick={() => taskStatus(row, "Completed")}>Complete</button>}
          {["Pending", "In Progress"].includes(row.status) && <button className="btn btn-quiet" disabled={busy} onClick={() => taskStatus(row, "Cancelled")}>Cancel</button>}
        </>}</>} />
      {selected && permissions.includes("delivery:task:write") && <form className="form-grid" onSubmit={createTask} aria-label="Create task">
        <Field label="Task code"><input required value={task.code} onChange={set(setTask, "code")} /></Field>
        <Field label="Task title"><input required minLength={3} value={task.title} onChange={set(setTask, "title")} /></Field>
        <Field label="Assignee (project member)"><input value={task.assignee_subject} onChange={set(setTask, "assignee_subject")} /></Field>
        <Field label="Task priority"><select value={task.priority} onChange={set(setTask, "priority")}>{["Low", "Medium", "High", "Critical"].map(p => <option key={p}>{p}</option>)}</select></Field>
        <Field label="Task due date"><input type="date" value={task.due_date} onChange={set(setTask, "due_date")} /></Field>
        <Field label="Estimated hours"><input inputMode="decimal" value={task.estimated_hours} onChange={set(setTask, "estimated_hours")} /></Field>
        <button className="btn btn-primary" disabled={busy}>Create task</button></form>}
    </section>}
    {canTasks && detailTask && tasks.find(t => t.id === detailTask) && <TaskDetail key={detailTask} api={api} permissions={permissions} task={tasks.find(t => t.id === detailTask)}
      projectTasks={tasks.filter(t => t.project_id === tasks.find(x => x.id === detailTask).project_id)} onChanged={load} />}
    {permissions.includes("tms:timesheet:read:all") && <section className="panel list-panel" aria-label="Utilization">
      <div className="list-heading"><div><h2>Utilization</h2><p>Approved hours per person and project. Capacity is weekdays x 8 hours; holidays and leave are not netted.</p></div></div>
      <div className="form-grid">
        <Field label="From"><input type="date" value={util.start} onChange={e => setUtil(u => ({ ...u, start: e.target.value }))} /></Field>
        <Field label="To"><input type="date" value={util.end} onChange={e => setUtil(u => ({ ...u, end: e.target.value }))} /></Field>
        <button className="btn btn-quiet" disabled={busy} onClick={runUtilization}>Run report</button></div>
      {util.report && <Table empty="No approved time" rows={util.report.people.map(p => ({ ...p, key: p.employee_subject }))}
        columns={[["Person", r => r.employee_subject], ["Approved h", r => r.approved_hours], ["Billable h", r => r.billable_hours], ["Billable %", r => r.billable_pct], ["Utilization %", r => r.utilization_pct]]} />}
    </section>}
  </div>;
}
