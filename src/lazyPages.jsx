// Each page's code is its own file. It is fetched when the pointer or keyboard focus reaches the menu entry, or in quiet moments.
import { Component, useEffect, useReducer, useState } from "react";
import { RefreshCw } from "lucide-react";
import { REGISTER_WORKSPACES } from "./workspaces/registry.js";
import { PageSkeleton } from "./ui.jsx";

/** One code file. `load()` can be called any number of times; a failed attempt is forgotten so the next one really tries again. */
export function createChunk(fetchModule) {
  const chunk = { module: null, load: null };
  let pending = null;
  chunk.load = () => (chunk.module ? Promise.resolve(chunk.module) : (pending ||= fetchModule().then(module => { chunk.module = module; return module; }).finally(() => { pending = null; })));
  return chunk;
}

const chunks = {
  administration: createChunk(() => import("./AdministrationWorkspace.jsx")), people: createChunk(() => import("./PeopleWorkspace.jsx")),
  payroll: createChunk(() => import("./PayrollWorkspace.jsx")), register: createChunk(() => import("./RegisterWorkspace.jsx")),
  receivables: createChunk(() => import("./ReceivablesWorkspace.jsx")), suppliers: createChunk(() => import("./SupplierWorkspace.jsx")),
  procurement: createChunk(() => import("./ProcurementWorkspace.jsx")), timesheets: createChunk(() => import("./WorkforceFinanceWorkspace.jsx")),
  expenses: createChunk(() => import("./WorkforceFinanceModule.jsx")), operations: createChunk(() => import("./OperationsPanels.jsx")),
  platform: createChunk(() => import("./PlatformWorkspaces.jsx")), projects: createChunk(() => import("./ProjectsWorkspace.jsx")),
  ledger: createChunk(() => import("./LedgerWorkspace.jsx")), meetings: createChunk(() => import("./MeetingPlanner.jsx")),
  access: createChunk(() => import("./AccessWorkspace.jsx")), mine: createChunk(() => import("./MyWorkspaces.jsx")),
  privacy: createChunk(() => import("./PrivacyWorkspace.jsx"))
};
const people = [chunks.people], admin = [chunks.administration], platform = [chunks.platform], operations = [chunks.operations];
const PAGE_CHUNKS = {
  "AR · Receivables": [chunks.receivables, chunks.operations], "AP · Payables": [chunks.suppliers, chunks.procurement, chunks.operations],
  "Procurement": [chunks.procurement], "Timesheets": [chunks.timesheets], "Expenses": [chunks.expenses],
  "People directory": people, "Employment lifecycle": people, "Onboarding": people, "Offboarding": people, "Employee assets": people,
  "Leave management": [chunks.people, chunks.platform], "Attendance & shifts": operations, "Compensation & payroll": [chunks.payroll],
  "Portfolio & projects": [chunks.projects], "Client delivery": operations, "Service catalogue": operations, "Work orders & scheduling": operations,
  "Organization & entities": admin, "Departments & teams": admin, "Master data": admin, "Access reviews": admin, "Identity & access": [chunks.administration, chunks.platform],
  "Reports & dashboards": [chunks.platform, chunks.operations], "Accounting & reconciliation": [chunks.platform, chunks.ledger],
  "Budgets & forecasting": platform, "Financial reporting": platform, "Cash flow & treasury": platform, "Payroll accounting": platform, "Backup & recovery": platform,
  "Audit trail": platform, "Notifications & reminders": platform, "Governance": platform, "Integrations & connectors": platform,
  "Calendar & meetings": [chunks.meetings], "Logins & roles": [chunks.access], "My work": [chunks.mine], "My team": [chunks.mine], "Privacy & data retention": [chunks.privacy]
};
export const chunksFor = page => [...new Set([...(PAGE_CHUNKS[page] || []), ...(REGISTER_WORKSPACES[page] ? [chunks.register] : [])])];

/** Fetch a page's code early. A failure is silent: opening the page tries again and reports it. */
export const preloadPage = page => Promise.all(chunksFor(page).map(chunk => chunk.load())).catch(() => {});

/** Fetch the code of the pages in the menu one by one while nothing else happens. Not on connections that ask to save data. */
export function preloadWhenIdle(pages) {
  if (navigator.connection?.saveData) return () => {};
  const idle = window.requestIdleCallback || (run => setTimeout(run, 300)), cancel = window.cancelIdleCallback || clearTimeout;
  const queue = [...new Set(pages.flatMap(chunksFor))].filter(chunk => !chunk.module);
  let handle = 0, stopped = false;
  const next = () => { const chunk = queue.shift(); if (chunk && !stopped) handle = idle(() => chunk.load().catch(() => {}).finally(next)); };
  next();
  return () => { stopped = true; cancel(handle); };
}

const view = (chunk, name = "default") => function LazyView(props) { const View = chunk.module?.[name]; return View ? <View {...props}/> : null; };
export const AdministrationWorkspace = view(chunks.administration), PeopleWorkspace = view(chunks.people), PayrollWorkspace = view(chunks.payroll), RegisterWorkspace = view(chunks.register);
export const ReceivablesWorkspace = view(chunks.receivables), SupplierWorkspace = view(chunks.suppliers), ProcurementWorkspace = view(chunks.procurement), WorkforceFinanceWorkspace = view(chunks.timesheets);
export const WorkforceFinanceModule = view(chunks.expenses), ProjectsPanel = view(chunks.projects), LedgerPanel = view(chunks.ledger), MeetingPlanner = view(chunks.meetings), AccessWorkspace = view(chunks.access), PrivacyWorkspace = view(chunks.privacy);
export const MyTeamWorkspace = view(chunks.mine, "MyTeamWorkspace"), MyWorkWorkspace = view(chunks.mine, "MyWorkWorkspace");
export const AnalyticsPanel = view(chunks.operations, "AnalyticsPanel"), AttendancePanel = view(chunks.operations, "AttendancePanel"), DeliveryPanel = view(chunks.operations, "DeliveryPanel"),
  PayablesPanel = view(chunks.operations, "PayablesPanel"), ReceivablesAdjustmentsPanel = view(chunks.operations, "ReceivablesAdjustmentsPanel"), ReceivablesControlsPanel = view(chunks.operations, "ReceivablesControlsPanel");
export const AuditTrailWorkspace = view(chunks.platform, "AuditTrailWorkspace"), BackupRecoveryWorkspace = view(chunks.platform, "BackupRecoveryWorkspace"), EcosystemStatusPanel = view(chunks.platform, "EcosystemStatusPanel"),
  GovernanceWorkspace = view(chunks.platform, "GovernanceWorkspace"), IdentitySyncPanel = view(chunks.platform, "IdentitySyncPanel"), IntegrationEventsPanel = view(chunks.platform, "IntegrationEventsPanel"),
  LeavePolicyPanel = view(chunks.platform, "LeavePolicyPanel"), NotificationsWorkspace = view(chunks.platform, "NotificationsWorkspace"), OperationalReportsPanel = view(chunks.platform, "OperationalReportsPanel"), ReportsWorkspace = view(chunks.platform, "ReportsWorkspace");

/** Shows a page once its code is here: a placeholder until then, and a way to try again when it cannot be fetched. */
export function PageGate({ chunks: needed, children }) {
  const [, redraw] = useReducer(n => n + 1, 0);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const ready = needed.every(chunk => chunk.module);
  useEffect(() => {
    if (ready) return undefined;
    let live = true;
    setFailed(false);
    Promise.all(needed.map(chunk => chunk.load())).then(() => { if (live) redraw(); }, () => { if (live) setFailed(true); });
    return () => { live = false; };
  // eslint-disable-next-line react-hooks/exhaustive-deps -- `needed` is a new list on every draw; the gate is mounted once per page
  }, [ready, attempt]);
  if (ready) return children;
  if (failed) return <PageProblem title="This page could not be loaded" text="Check your connection and try again. If ASAA was just updated, reload the app." onRetry={() => { setFailed(false); setAttempt(n => n + 1); }}/>;
  return <PageSkeleton/>;
}

function PageProblem({ title, text, onRetry }) {
  return <section className="panel page-problem" role="alert"><b>{title}</b><p>{text}</p><div><button className="btn btn-primary" onClick={onRetry}><RefreshCw size={15}/> Try again</button><button className="btn btn-quiet" onClick={() => window.location.reload()}>Reload the app</button></div></section>;
}

/** An error in one page must not blank the whole portal: the menu stays, and the page can be opened again. */
export class PageBoundary extends Component {
  state = { broken: false };
  static getDerivedStateFromError() { return { broken: true }; }
  render() {
    return this.state.broken ? <PageProblem title="This page stopped working" text="Your saved records are not affected. Try again, or open another page." onRetry={() => this.setState({ broken: false })}/> : this.props.children;
  }
}
