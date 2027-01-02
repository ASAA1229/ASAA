import {
  AccessWorkspace, AdministrationWorkspace, AnalyticsPanel, AttendancePanel, AuditTrailWorkspace, BackupRecoveryWorkspace, DeliveryPanel, EcosystemStatusPanel, GovernanceWorkspace, IdentitySyncPanel,
  IntegrationEventsPanel, LeavePolicyPanel, LedgerPanel, MeetingPlanner, MyTeamWorkspace, MyWorkWorkspace, NotificationsWorkspace, OperationalReportsPanel, PageBoundary, PageGate, PayablesPanel, PayrollWorkspace,
  PeopleWorkspace, PrivacyWorkspace, ProcurementWorkspace, ProjectsPanel, ReceivablesAdjustmentsPanel, ReceivablesControlsPanel, ReceivablesWorkspace, RegisterWorkspace, ReportsWorkspace, SupplierWorkspace, WorkforceFinanceModule,
  WorkforceFinanceWorkspace, chunksFor, preloadPage, preloadWhenIdle
} from "./lazyPages.jsx";
import { createApiCache } from "./apiCache.js";
import { forgetAddress, pageAddress, pageAt, rememberAddress, takeAddress } from "./pageUrl.js";
import { slideIn } from "./motion.js";
import { PageSkeleton } from "./ui.jsx";
import { MODULE_GROUPS, REGISTER_WORKSPACES, ROUTED_WORKSPACES } from "./workspaces/registry.js";
import { clearSsoSession, completeSsoSignIn, getSsoProfile, isSsoConfigured, shouldResumeSso, startSsoSignIn, takeInvitation } from "./identity/oidc.js";
import { isWakeFailure, prewarmApi, resetApiWake, waitForApi } from "./apiWake.js";
import { currentLocation, navigate, useLocation } from "./router.js";
import { describeError } from "./apiErrors.js";
import { CREATE_OPTIONS, createSections, pageFor } from "./createOptions.js";
import { CreateRequestContext, focusForm } from "./useCreateRequest.js";
import SettingsMenu from "./SettingsMenu.jsx";
import { PrivacyNoticeDialog, usePrivacyNotice } from "./PrivacyNotice.jsx";
import { canOpen, has, workspaceLabel } from "./pageAccess.js";
import { count } from "./format.js";
import { LIST_LIMIT, decides, decisionRequests, receivableAges, total, waitingItems } from "./overviewData.js";
import { goToSection, usePageOutline } from "./usePageOutline.js";
import { today } from "./timeZones.js";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity, ArrowDownLeft, ArrowUpRight, Bell, BriefcaseBusiness, Building2, CalendarDays,
  Check, CircleHelp, Clock3, Command, CreditCard, FileCheck2, FileText,
  Gauge, LayoutDashboard, Menu, Plus, Search, Settings2, ShieldCheck, Users, Wallet,
  X, RefreshCw, LogOut, ListTree, Smartphone, Monitor, Laptop, Receipt, ChartNoAxesCombined,
  Landmark, ClipboardList, CircleDollarSign, UserRound
} from "lucide-react";

const EMPTY_DATA = { suppliers: [], customers: [], invoices: [], receipts: [], timesheets: [], expenses: [], purchaseRequests: [], leaveReviews: [], teamLeave: [], teamTimesheets: [], teamExpenses: [], loginRequests: [], privacyRequests: [] };
const API_DEFAULT = import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8001";
const MODULE_ICONS = {
  "Overview": LayoutDashboard, "Organization & entities": Building2, "Departments & teams": Users,
  "Governance": ShieldCheck, "Policies & procedures": FileCheck2, "Risk & internal controls": ShieldCheck,
  "Identity & access": UserRound, "Workflow & approvals": ClipboardList, "Master data": Landmark,
  "Documents & records": FileText, "Notifications & reminders": Bell, "Integrations & connectors": Activity,
  "Audit trail": FileCheck2, "My work": UserRound, "My team": Users, "Logins & roles": ShieldCheck, "People directory": Users, "Recruitment": BriefcaseBusiness,
  "Onboarding": UserRound, "Employment lifecycle": Users, "Attendance & shifts": CalendarDays,
  "Leave management": CalendarDays, "Timesheets": Clock3, "Compensation & payroll": Wallet,
  "Performance & learning": Gauge, "Employee relations": ShieldCheck, "Offboarding": LogOut,
  "Employee assets": Laptop, "Portfolio & projects": BriefcaseBusiness, "Requirements & roadmaps": ClipboardList,
  "Products & lifecycle": Building2, "Repositories & engineering": Command, "QA & testing": Check,
  "CI/CD & pipelines": Activity, "Environments & architecture": Monitor, "Releases & artifacts": FileCheck2,
  "Technical knowledge": FileText, "Service catalogue": BriefcaseBusiness, "Client delivery": Users,
  "Work orders & scheduling": CalendarDays, "Support & SLAs": CircleHelp, "Procurement": CreditCard,
  "Inventory & stock": Building2, "Facilities, travel & logistics": Landmark, "Operational incidents": Activity,
  "CRM & customer accounts": Users, "Leads & sales pipeline": ChartNoAxesCombined,
  "Proposals & quotations": FileText, "Contracts & renewals": FileCheck2, "Orders & subscriptions": CreditCard,
  "Customer onboarding & feedback": UserRound, "Marketing & campaigns": Gauge,
  "AR · Receivables": ArrowDownLeft, "AP · Payables": ArrowUpRight, "Budgets & forecasting": ChartNoAxesCombined,
  "Expenses": Receipt, "Cash flow & treasury": Wallet, "Accounting & reconciliation": Landmark,
  "Financial reporting": ChartNoAxesCombined, "Payroll accounting": CircleDollarSign,
  "Legal contracts": FileText, "Compliance & obligations": ShieldCheck, "Privacy & data retention": ShieldCheck,
  "Security operations": ShieldCheck, "Access reviews": UserRound, "Backup & recovery": RefreshCw,
  "Knowledge base": FileText, "Announcements & communication": Bell, "Team spaces & collaboration": Users,
  "Calendar & meetings": CalendarDays, "Forms & service requests": ClipboardList,
  "Reports & dashboards": ChartNoAxesCombined, "Forecasting & scenarios": ChartNoAxesCombined,
  "AI intelligence": Gauge, "Automation & agents": Activity, "Settings": Settings2
};
// Settings opens from the icon at the top, so the menu does not repeat it.
const NAV = MODULE_GROUPS.map(group => ({ group: group.group, items: group.items.filter(item => item.name !== "Settings").map(item => [item.name, MODULE_ICONS[item.name] || LayoutDashboard]) }));
const MODULE_INFO = Object.fromEntries(MODULE_GROUPS.flatMap(group => group.items.map(item => [item.name, { ...item, group: group.group }])));

const money = (value, currency = "INR") => new Intl.NumberFormat("en-IN", { style: "currency", currency, maximumFractionDigits: 0 }).format(Number(value || 0));
const greeting = (hour = new Date().getHours()) => hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
const decodeClaims = token => {
  try { return JSON.parse(atob(token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))); } catch { return {}; }
};

const MODAL_TITLES = { connection: "API connection", expense: "New expense claim", customer: "Add customer", supplier: "Add supplier", help: "Help", waiting: "Waiting for you", outline: "On this page" };
// Pages that show the lists App loads after sign-in; until those are here they would show zeros and "nothing yet".
const LIST_PAGES = ["Overview", "AR · Receivables", "AP · Payables", "Procurement", "Timesheets"];
const returning = () => { const query = new URLSearchParams(window.location.search); return isSsoConfigured && (query.has("code") || query.has("error") || query.has("invitation") || shouldResumeSso()); };

function App() {
  const location = useLocation();
  // The address names the page, so Reload, Back and Forward keep it.
  const section = pageAt(location);
  const setSection = useCallback(name => { if (name !== pageAt(currentLocation())) navigate(pageAddress(name)); }, []);
  const [mobileNav, setMobileNav] = useState(false);
  const [navSearch, setNavSearch] = useState("");
  const [previewMode, setPreviewMode] = useState(false);
  const [apiBase, setApiBase] = useState(API_DEFAULT);
  const [tokenInput, setTokenInput] = useState("");
  const [token, setToken] = useState("");
  const [connected, setConnected] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [data, setData] = useState(EMPTY_DATA);
  const [modal, setModal] = useState("");
  const [toast, setToast] = useState("");
  const [ssoError, setSsoError] = useState("");
  const [profile, setProfile] = useState(null);
  const [me, setMe] = useState(null);
  const [waking, setWaking] = useState(0);
  const [unreachable, setUnreachable] = useState(false);
  const [signingIn, setSigningIn] = useState(returning);
  const [loadedFor, setLoadedFor] = useState(""); // the token whose lists are on screen
  const [reloads, setReloads] = useState(0);
  const [slow, setSlow] = useState(false);
  // eslint-disable-next-line react-hooks/exhaustive-deps -- a new sign-in must never see answers of the one before
  const cache = useMemo(() => createApiCache(), [token]);
  cache.open(`${section} ${location.path}`);
  const claims = useMemo(() => decodeClaims(token), [token]);
  // Identity shown in the shell comes from the verified ID token / access token / API, never from browser storage,
  // so the same account looks the same on every device.
  const displayName = profile?.name || claims.name || profile?.email || claims.email || me?.subject || claims.sub || "";
  const displayEmail = profile?.email || claims.email || "";
  const organizationId = me?.organization_id || claims.org_id || "";

  // `api` keeps one identity per token: panels list it as an effect dependency, so a new function on every App render
  // (for example each "waking" tick) used to re-fire every mounted panel's request and restart the /health poll in a loop.
  const apiBaseRef = useRef(apiBase);
  apiBaseRef.current = apiBase;
  const tokenRef = useRef(token); // the sign-in of this moment, for answers that arrive after it changed
  tokenRef.current = token;
  const refusedToken = useRef(""); // the sign-in the API ended last
  const lifetime = useRef(null);
  useEffect(() => { const controller = new AbortController(); lifetime.current = controller; return () => controller.abort(); }, []);
  const api = useCallback(async (path, options = {}) => {
    const { retryOnWake = true, remembered = true, ...init } = options;
    const base = apiBaseRef.current.replace(/\/$/, "");
    const isRead = !init.method || init.method.toUpperCase() === "GET";
    if (isRead && remembered) return cache.read(`${base}${path}`, () => api(path, { ...options, remembered: false }));
    if (!isRead) cache.clear();
    let response;
    try {
      response = await fetch(`${base}${path}`, {
        ...init,
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}`, ...(init.headers || {}) }
      });
    } catch {
      response = null;
    }
    if (!isRead) cache.clear();
    // A sleeping host answers from its proxy (no response for CORS, or a 502/504, or a non-JSON 503), not from the API itself.
    const wakeLike = !response || response.status === 502 || response.status === 504 ||
      (response.status === 503 && !(response.headers.get("content-type") || "").includes("json"));
    if (wakeLike && (retryOnWake || !response)) {
      const failure = new Error(response ? `The ASAA server is starting (${response.status}).` : "The ASAA server could not be reached.");
      failure.status = response ? response.status : 0;
      // Reads are retried once the server answers /health; writes are never replayed automatically.
      if (retryOnWake && isRead) {
        const up = await waitForApi(base, { onAttempt: setWaking, signal: lifetime.current?.signal }).finally(() => setWaking(0));
        if (up) return api(path, { ...options, retryOnWake: false });
        failure.message = "The ASAA server did not start in time. Free hosting can take up to a minute to wake; press Retry.";
      } else if (!isRead) {
        waitForApi(base, { onAttempt: setWaking, signal: lifetime.current?.signal }).finally(() => setWaking(0));
        failure.message = "The ASAA server is waking up or unreachable, so this change was not saved. Try again in a moment.";
      }
      throw failure;
    }
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      if (response.status === 401 && tokenRef.current === token) { // a late refusal of an earlier sign-in must not end this one
        refusedToken.current = token;
        setToken(""); setTokenInput(""); setConnected(false);
        setData(EMPTY_DATA);
      }
      const failure = new Error(describeError(body.detail, response.status));
      failure.status = response.status;
      throw failure;
    }
    return response.status === 204 ? null : response.json();
  // The Refresh button counts `reloads` up. That gives a new `api`, so every panel on the page loads again and keeps its records meanwhile.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, cache, reloads]);

  const privacy = usePrivacyNotice(api, connected && !!token);
  // Asked once per visit and version: whoever closed it is not interrupted again by Refresh or a server that was asleep.
  const noticeToConfirm = privacy.notice && !privacy.acceptedAt ? privacy.notice.id : "";
  const closedNotice = useRef("");
  useEffect(() => { if (!token) closedNotice.current = ""; }, [token]);
  useEffect(() => { if (noticeToConfirm && closedNotice.current !== `${token} ${noticeToConfirm}`) setModal(current => current || "privacy"); }, [noticeToConfirm, token]);
  const closeModal = () => { if (modal === "privacy") closedNotice.current = `${token} ${noticeToConfirm}`; setModal(""); };

  const refresh = async () => {
    if (!token) return;
    setLoading(true); setError("");
    const permittedJobs = [
      ["suppliers", "/api/v1/ap/suppliers", "supplier:read", "Suppliers"],
      ["customers", "/api/v1/ar/customers", "ar:customer:read", "Customers"],
      ["invoices", "/api/v1/ar/invoices", "ar:invoice:read", "Invoices"],
      ["receipts", "/api/v1/ar/receipts", "ar:receipt:read", "Receipts"],
      ["timesheets", "/api/v1/workforce-finance/timesheets", "tms:timesheet:read", "Timesheets"],
      ["expenses", "/api/v1/workforce-finance/expenses", "expense:claim:read", "Expenses"],
      ["purchaseRequests", "/api/v1/ap/purchase-requests", "procurement:request:read", "Purchase requests"]
    ];
    const granted = new Set(Array.isArray(claims.permissions) ? claims.permissions : []);
    const jobs = [...permittedJobs.filter(([, , permission]) => granted.has(permission)).map(([key, path, , label]) => [key, `${path}?limit=${LIST_LIMIT}`, label]), ...decisionRequests(claims)];
    let unauthorized = false;
    // Somebody signed out or in meanwhile: this answer belongs to nobody on screen. A sign-in that the API just refused still gets its message.
    const replaced = () => tokenRef.current !== token && (tokenRef.current !== "" || refusedToken.current !== token);
    setUnreachable(false);
    // The lists are asked for together with the account, but the session counts as connected only once the API has accepted the token.
    const lists = jobs.map(async ([key, path, label]) => {
      try { return [key, await api(path)]; }
      catch (e) { if (e.status === 401) unauthorized = true; return [key, [], `${label}: ${e.message}`]; }
    });
    try { const account = await api("/api/v1/me"); if (replaced()) return; setMe(account); }
    catch (e) {
      if (replaced()) return;
      if (e.status === 401) unauthorized = true;
      else if (isWakeFailure(e)) { setConnected(false); setUnreachable(true); setLoading(false); setError(e.message); return; }
    }
    if (unauthorized) { setLoading(false); setError("The access token was not accepted by the API."); return; }
    const results = await Promise.all(lists);
    if (replaced()) return;
    // A 401 already cleared the session in api(); do not report a connected state for an expired token.
    if (unauthorized) { setLoading(false); return; }
    const next = Object.fromEntries(results.map(([key, value]) => [key, Array.isArray(value) ? value : []]));
    const failures = results.filter(([, , message]) => message).map(([, , message]) => message);
    // Only permitted areas are fetched; keep every collection defined so partially-permitted sessions render.
    setData({ ...EMPTY_DATA, ...next }); setConnected(true); setLoadedFor(token);
    if (jobs.length > 0 && failures.length === jobs.length) setError("The API could not be reached or this account has no read permissions. Check the API URL and access permissions.");
    else if (failures.length) setError(`Some areas are unavailable for this account: ${failures.join(" · ")}`);
    setLoading(false);
  };

  const reload = () => { cache.clear(); setReloads(n => n + 1); refresh(); };

  const connect = async () => {
    if (!tokenInput.trim()) { setError("Enter an access token issued by the configured identity provider."); return; }
    setToken(tokenInput.trim()); setError(""); setLoading(true);
  };
  // refresh closes over the current token/claims; it must only re-run when the token changes.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { setMe(null); setData(EMPTY_DATA); setConnected(false); if (token) refresh(); else setLoading(false); }, [token]);
  // Start waking a sleeping hosted API while the user is still signing in (production builds only).
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { if (import.meta.env.PROD) prewarmApi(apiBase); }, []);
  useEffect(() => {
    const invitation = takeInvitation();
    completeSsoSignIn()
      .then(accessToken => {
        if (accessToken) { const address = takeAddress(); if (address) navigate(address, { replace: true }); setSigningIn(false); setProfile(getSsoProfile()); setToken(accessToken); setTokenInput(""); setSsoError(""); }
        else if (invitation) { if (isSsoConfigured) return startSsoSignIn({ invitation }); }
        else if (shouldResumeSso()) { rememberAddress(); startSsoSignIn({ silent: true }).catch(() => { clearSsoSession(); setSigningIn(false); }); }
        else setSigningIn(false);
      })
      .catch(err => { setSigningIn(false); setSsoError(err.message || "SSO sign-in failed."); });
  }, []);
  const signInSso = async () => { try { setSsoError(""); rememberAddress(); await startSsoSignIn(); } catch (err) { setSsoError(err.message || "SSO sign-in could not start."); } };
  useEffect(() => { if (!toast) return; const id = setTimeout(() => setToast(""), 2800); return () => clearTimeout(id); }, [toast]);

  const signOut = () => { clearSsoSession(); forgetAddress(); cache.clear(); navigate("/"); setLoadedFor(""); setProfile(null); setMe(null); setToken(""); setTokenInput(""); setConnected(false); setData(EMPTY_DATA); };
  const stats = useMemo(() => {
    const pendingExpenses = data.expenses.filter(x => ["Submitted", "Approved"].includes(x.status)).length;
    return { pendingExpenses, waiting: waitingItems(data, claims, me?.subject || claims.sub) };
  }, [data, claims, me]);
  const outline = usePageOutline("main-content");
  const { decisions, mine } = stats.waiting;
  const waitingCount = token ? (decides(claims) ? decisions.length : mine.length) : 0;
  const menuButton = useRef(null);
  useEffect(() => {
    if (!mobileNav) return undefined;
    const opener = menuButton.current;
    document.querySelector(".sidebar-close")?.focus();
    const close = e => { if (e.key === "Escape") { setMobileNav(false); opener?.focus(); } };
    document.addEventListener("keydown", close);
    return () => document.removeEventListener("keydown", close);
  }, [mobileNav]);

  // The choice made in "Create new". It ends when the page is left, so returning later does not reopen the form.
  // Signed in, the menu holds only the pages of the person's role. The preview shows the whole platform.
  const menu = useMemo(() => (token ? NAV.map(group => ({ ...group, items: group.items.filter(([name]) => canOpen(name, claims)) })).filter(group => group.items.length) : NAV), [token, claims]);
  const shownMenu = useMemo(() => menu.map(group => ({ ...group, items: group.items.filter(([name]) => name.toLowerCase().includes(navSearch.trim().toLowerCase())) })).filter(group => group.items.length), [menu, navSearch]);
  // Fetch the code of the person's pages once the first page is up, so later clicks open at once.
  useEffect(() => (connected ? preloadWhenIdle(menu.flatMap(group => group.items.map(([name]) => name))) : undefined), [connected, menu]);
  const firstLoad = !!token && loadedFor !== token;
  useEffect(() => { if (!firstLoad || !loading) { setSlow(false); return undefined; } const id = setTimeout(() => setSlow(true), 3000); return () => clearTimeout(id); }, [firstLoad, loading]);
  const pageRef = useRef(null), shownPage = useRef(section);
  useEffect(() => {
    document.title = `${section} | ASAA`;
    if (shownPage.current === section) return;
    shownPage.current = section;
    if (document.scrollingElement) document.scrollingElement.scrollTop = 0;
    slideIn(pageRef.current);
  }, [section]);
  const [createIn, setCreateIn] = useState({ section: "", key: "", request: 0 });
  const createRequest = useMemo(() => (createIn.section === section ? createIn : { key: "", request: 0 }), [createIn, section]);
  useEffect(() => setCreateIn(current => (current.section === section ? current : { ...current, section: "" })), [section]);
  useEffect(() => {
    const option = CREATE_OPTIONS.find(item => item.key === createRequest.key);
    if (!option) return undefined;
    return focusForm(option.focus || `form[aria-label="${option.form}"]`, () => setToast("The form did not open. Refresh the page and try again."));
  }, [createRequest]);
  const sections = useMemo(() => createSections(section, claims), [section, claims]);
  const startCreate = option => {
    if (option.dialog) { setModal(option.key); return; }
    const target = pageFor(option, section);
    setModal("");
    if (option.path) navigate(option.path); else setSection(target);
    setCreateIn(current => ({ section: target, key: option.key, request: current.request + 1 }));
  };
  const openCreate = () => {
    const only = section !== "Overview" && sections.length === 1 && sections[0].options.length === 1 ? sections[0].options[0] : null;
    if (only) startCreate(only); else setModal("quick");
  };
  const createRecord = async (kind, payload) => {
    const routes = { expense: "/api/v1/workforce-finance/expenses", customer: "/api/v1/ar/customers", supplier: "/api/v1/ap/suppliers" };
    await api(routes[kind], { method: "POST", body: JSON.stringify(payload) });
    setModal(""); setToast("Record created successfully."); await refresh();
  };


  return <CreateRequestContext.Provider value={createRequest}><div className="app-shell">
    <a className="skip-link" href="#main-content" onClick={e => { e.preventDefault(); document.getElementById("main-content")?.focus(); }}>Skip to main content</a>
    {mobileNav && <div className="nav-backdrop" onClick={() => setMobileNav(false)}/>}
    <aside className={`sidebar ${mobileNav ? "sidebar-open" : ""}`}>
      <div className="brand"><div className="brand-mark">A</div><div><strong>ASAA</strong><span>OPERATING PLATFORM</span></div><button className="icon-btn sidebar-close" aria-label="Close navigation" onClick={() => setMobileNav(false)}><X size={18}/></button></div>
      <div className="sidebar-search"><Search size={15}/><input value={navSearch} onChange={e=>setNavSearch(e.target.value)} aria-label="Find a module" placeholder="Find a module…"/>{navSearch && <button onClick={()=>setNavSearch("")} aria-label="Clear module search"><X size={13}/></button>}</div>
      <nav>
        {shownMenu.map(group => <div className="nav-group" key={group.group}><small className="nav-caption">{group.group}</small>{group.items.map(([name, Icon]) => <button key={name} aria-current={section === name ? "page" : undefined} className={`nav-item ${section === name ? "active" : ""}`} onPointerEnter={() => preloadPage(name)} onFocus={() => preloadPage(name)} onClick={() => { setSection(name); setMobileNav(false); }}><Icon size={17}/><span>{name}</span>{name === "Expenses" && stats.pendingExpenses > 0 && token && <i title="Expense claims in progress">{stats.pendingExpenses}</i>}</button>)}</div>)}
        {!shownMenu.length && <p className="nav-empty" role="status">No page is called “{navSearch}”.{token && " Pages outside your role are not listed."}</p>}
      </nav>
    </aside>

    <main className="main-area">
      <header className="topbar">
        <button ref={menuButton} className="icon-btn mobile-menu" aria-label="Open navigation" aria-expanded={mobileNav} onClick={() => setMobileNav(true)}><Menu size={20}/></button>
        <div className="crumb"><span>ASAA</span><b>/</b><strong>{section}</strong></div>
        <div className="top-actions"><div className="system-status" title={waking ? "Waking server" : connected ? "API connected" : "Not connected"}><span className={connected ? "status-dot online" : waking ? "status-dot waking" : "status-dot"}/><span className={connected && !waking ? "status-quiet" : undefined}>{waking ? "Waking server" : connected ? "API connected" : "Not connected"}</span></div><button className="icon-btn" title="Help" aria-label="Help with this page" onClick={() => setModal("help")}><CircleHelp size={20}/></button><button className="icon-btn notification-btn" title="Waiting for you" aria-label={waitingCount ? `Waiting for you: ${waitingCount}` : "Waiting for you: nothing"} onClick={() => setModal("waiting")}><Bell size={20}/>{waitingCount > 0 && <i aria-hidden="true">{waitingCount > 99 ? "99+" : waitingCount}</i>}</button>
          <SettingsMenu name={token ? (displayName || "Signed in") : "Not signed in"} email={token ? (displayEmail && displayEmail !== displayName ? displayEmail : organizationId ? `Organization ${organizationId}` : "") : ""} signedIn={!!token}
            onConnection={() => setModal("connection")} onSettings={token || previewMode ? () => setSection("Settings") : null} onPrivacy={privacy.notice ? () => setModal("privacy") : null} onSignOut={signOut}/></div>
      </header>

      <div className="content" id="main-content" tabIndex={-1}>
        {signingIn && !token ? <SigningIn/> : !token && !previewMode ? <ConnectScreen apiBase={apiBase} setApiBase={setApiBase} tokenInput={tokenInput} setTokenInput={setTokenInput} connect={connect} error={error} ssoError={ssoError} ssoConfigured={isSsoConfigured} onSsoSignIn={signInSso} onExplore={() => setPreviewMode(true)}/> :
        <>
          {!token && <div className="preview-banner"><ShieldCheck size={16}/><span><b>UI preview mode</b> — live company records are hidden until you connect an authorized API session.</span><button className="btn btn-quiet" onClick={() => setModal("connection")}>Connect live data</button></div>}
          <div className="welcome-row"><div>{section === "Overview" && <div className="eyebrow">{new Date().toLocaleDateString("en-IN", { weekday: "long", day: "2-digit", month: "long", year: "numeric" }).toUpperCase()}{` · ${token ? workspaceLabel(claims).toUpperCase() : "PREVIEW"}`}</div>}<h1>{section === "Overview" ? `${greeting()}${token && displayName && !displayName.includes("|") ? `, ${displayName.split(/[\s@]/)[0]}` : ""}.` : section}</h1>{section !== "Overview" && <p>{sectionDescription(section)}</p>}</div>
            <div className="welcome-actions">{outline.length > 3 && (token ? canOpen(section, claims) && section !== "Overview" : false) && <button className="btn btn-quiet btn-compact" onClick={() => setModal("outline")}><ListTree size={15}/><span>On this page</span></button>}{token && <><button className="btn btn-quiet btn-compact" onClick={reload} disabled={loading}><RefreshCw size={15} className={loading ? "spin" : ""}/><span>Refresh</span></button>{sections.length > 0 && <button className="btn btn-primary" onClick={openCreate}><Plus size={16}/> Create new</button>}</>}</div></div>
          {(waking > 0 || slow) && <div className="notice notice-waking" role="status" aria-live="polite"><RefreshCw size={16} className="spin"/><span><b>Waking the ASAA server…</b> It pauses when nobody uses it, so the first load can take up to a minute. This page continues by itself.</span></div>}
          {error && <div className="notice" role="alert"><Activity size={16}/><span>{error}</span>{unreachable && <button className="btn btn-quiet" onClick={() => { resetApiWake(apiBase); refresh(); }} disabled={loading || waking > 0}><RefreshCw size={15}/> Retry</button>}</div>}
          <div className="page" ref={pageRef}>
          {token && !canOpen(section, claims) ? <section className="panel list-panel"><div className="admin-empty"><ShieldCheck/><b>This page is not part of your role</b><span>Ask the owner or HR if you need it for your work.</span><button className="btn btn-quiet" onClick={() => setSection("Overview")}>Go to Overview</button></div></section> : firstLoad && LIST_PAGES.includes(section) ? (loading && <PageSkeleton label="Loading your records…"/>) : <PageBoundary key={`${section} ${claims.org_id} ${claims.sub}`}><PageGate chunks={chunksFor(section)}>
          {section === "Overview" && (token ? <Overview claims={claims} data={data} stats={stats} setSection={setSection} setModal={setModal}/> : <PreviewOverview setSection={setSection}/>)}
          {section === "AR · Receivables" && (token ? <ReceivablesWorkspace customers={data.customers} invoices={data.invoices} receipts={data.receipts} api={api} claims={claims} onChanged={refresh} onAddCustomer={() => setModal("customer")}/> : <ModuleWorkspace name={section} connected={false} setSection={setSection}/>)}
          {section === "AP · Payables" && (token ? <><SupplierWorkspace suppliers={data.suppliers} api={api} claims={claims} onChanged={refresh}/><ProcurementWorkspace requests={data.purchaseRequests} suppliers={data.suppliers} api={api} claims={claims} onChanged={refresh}/></> : <ModuleWorkspace name={section} connected={false} setSection={setSection}/>)}
          {section === "AP · Payables" && token && <PayablesPanel api={api} claims={claims} connected={!!token} suppliersVersion={data.suppliers} requestsVersion={data.purchaseRequests}/>}
          {section === "AR · Receivables" && token && <ReceivablesControlsPanel api={api} claims={claims} connected={!!token} version={data} onChanged={refresh}/>}
          {section === "AR · Receivables" && token && <ReceivablesAdjustmentsPanel api={api} claims={claims} connected={!!token} version={data} onChanged={refresh}/>}
          {section === "Attendance & shifts" && token && <AttendancePanel api={api} claims={claims} connected={!!token}/>}
          {section === "Portfolio & projects" && token && <ProjectsPanel api={api} claims={claims} connected={!!token}/>}
          {section === "Client delivery" && token && <DeliveryPanel view="engagements" api={api} claims={claims} connected={!!token}/>}
          {section === "Service catalogue" && token && <DeliveryPanel view="services" api={api} claims={claims} connected={!!token}/>}
          {section === "Work orders & scheduling" && token && <DeliveryPanel view="workorders" api={api} claims={claims} connected={!!token}/>}
          {section === "Procurement" && (token ? <ProcurementWorkspace requests={data.purchaseRequests} api={api} claims={claims} onChanged={refresh}/> : <ModuleWorkspace name={section} connected={false} setSection={setSection}/>)}
          {section === "Timesheets" && (token ? <WorkforceFinanceWorkspace kind="timesheet" records={data.timesheets} api={api} claims={claims} onChanged={refresh}/> : <ModuleWorkspace name={section} connected={false} setSection={setSection}/>)}
          {section === "Expenses" && (token ? <WorkforceFinanceModule api={api} claims={claims} location={location}/> : <ModuleWorkspace name="Expenses" connected={false} setSection={setSection}/>)}
          {["People directory","Employment lifecycle","Onboarding","Offboarding","Leave management","Employee assets"].includes(section) && <PeopleWorkspace name={section} api={api} claims={claims} connected={!!token} onChanged={refresh}/>}
          {section === "Budgets & forecasting" && <ReportsWorkspace name="Budget versus actuals" only={["budget_variance"]} api={api} connected={!!token}/>}
          {section === "My work" && (token ? <MyWorkWorkspace api={api} claims={claims} setSection={setSection}/> : <ModuleWorkspace name={section} connected={false} setSection={setSection}/>)}
          {section === "My team" && (token ? <MyTeamWorkspace api={api} claims={claims} onChanged={refresh}/> : <ModuleWorkspace name={section} connected={false} setSection={setSection}/>)}
          {section === "Logins & roles" && (token ? <AccessWorkspace api={api} claims={claims} onChanged={refresh}/> : <ModuleWorkspace name={section} connected={false} setSection={setSection}/>)}
          {section === "Leave management" && <LeavePolicyPanel api={api} claims={claims} connected={!!token}/>}
          {section === "Compensation & payroll" && <PayrollWorkspace api={api} claims={claims} connected={!!token} onChanged={refresh}/>}
                    {["Organization & entities","Departments & teams","Master data","Identity & access","Access reviews"].includes(section) && <AdministrationWorkspace name={section} api={api} claims={claims} connected={!!token} onChanged={refresh}/>}
          {section === "Identity & access" && <IdentitySyncPanel api={api} claims={claims} connected={!!token}/>}
          {section === "Reports & dashboards" && <><ReportsWorkspace api={api} connected={!!token}/><OperationalReportsPanel api={api} claims={claims} connected={!!token}/><AnalyticsPanel api={api} claims={claims} connected={!!token}/></>}
          {section === "Financial reporting" && <ReportsWorkspace name="Financial reporting" only={["receivables", "customers", "receipts", "suppliers", "procurement", "expenses"]} api={api} connected={!!token}/>}
          {section === "Accounting & reconciliation" && <ReportsWorkspace name="Accounting & reconciliation" only={["reconciliation"]} api={api} connected={!!token}/>}
          {section === "Accounting & reconciliation" && <LedgerPanel api={api} claims={claims} connected={!!token}/>}
          {section === "Cash flow & treasury" && <ReportsWorkspace name="Cash flow & treasury" only={["cash_outlook"]} api={api} connected={!!token}/>}
          {section === "Payroll accounting" && <ReportsWorkspace name="Payroll accounting" only={["payroll_accounting"]} api={api} connected={!!token}/>}
          {section === "Backup & recovery" && <BackupRecoveryWorkspace api={api} claims={claims} connected={!!token}/>}
          {section === "Audit trail" && <AuditTrailWorkspace api={api} claims={claims} connected={!!token}/>}
          {section === "Notifications & reminders" && <NotificationsWorkspace api={api} claims={claims} connected={!!token}/>}
          {section === "Governance" && <GovernanceWorkspace api={api} claims={claims} connected={!!token}/>}
          {section === "Calendar & meetings" && <MeetingPlanner api={api} claims={claims} connected={!!token}/>}
          {section === "Privacy & data retention" && token && <PrivacyWorkspace api={api} claims={claims}/>}
          {REGISTER_WORKSPACES[section] && (section !== "Privacy & data retention" || !token || has(claims, "register:retention_rule:read")) && <RegisterWorkspace key={section} name={section} types={REGISTER_WORKSPACES[section]} renewals={section === "Contracts & renewals"} api={api} claims={claims} connected={!!token} onChanged={refresh}/>}
          {section === "Integrations & connectors" && <><EcosystemStatusPanel api={api} claims={claims} connected={!!token}/><IntegrationEventsPanel api={api} claims={claims} connected={!!token}/></>}
          {section === "Settings" && <SettingsPanel apiBase={apiBase} organizationId={organizationId} account={token ? (displayEmail || displayName) : ""} openConnection={() => setModal("connection")}/>}
          {!ROUTED_WORKSPACES.includes(section) && <ModuleWorkspace name={section} connected={!!token} setSection={setSection} claims={claims}/>}
          </PageGate></PageBoundary>}
          </div>
        </>}
      </div>
    </main>

    {modal && (modal !== "privacy" || privacy.notice) && <Modal title={modal === "privacy" ? privacy.notice.title : MODAL_TITLES[modal] ? MODAL_TITLES[modal] : section === "Overview" ? "Create new" : `Create new: ${section}`} onClose={closeModal}>
      {modal === "connection" ? <ConnectionForm apiBase={apiBase} setApiBase={setApiBase} tokenInput={tokenInput} setTokenInput={setTokenInput} connect={connect} connected={connected} ssoConfigured={isSsoConfigured} onSsoSignIn={signInSso} ssoError={ssoError}/> :
       modal === "privacy" ? <PrivacyNoticeDialog {...privacy} onClose={closeModal}/> :
       modal === "help" ? <PageHelp section={section} signedIn={!!token} sections={sections} onCreate={startCreate}/> :
       modal === "waiting" ? <WaitingList signedIn={!!token} decisions={decisions} mine={mine} reviewer={decides(claims)} onOpen={page => { setModal(""); setSection(page); }}/> :
       modal === "outline" ? <div className="outline-list">{outline.map((title, index) => <button key={`${title}-${index}`} onClick={() => { setModal(""); setTimeout(() => goToSection("main-content", index)); }}>{title}</button>)}</div> :
       modal === "quick" ? <>{section === "Overview" && <p className="help-text">The everyday records. Each page offers its own when you open it.</p>}{sections.map(({ title, options }) => <section className="quick-section" key={title} aria-label={title || section}>{title && <h3>{title}</h3>}<div className="quick-grid">{options.map(option => {
         const Icon = MODULE_ICONS[option.on[0]] || Plus;
         return <button className="quick-option" key={option.key} onClick={() => startCreate(option)}><Icon size={20}/><b>{option.label}</b><span>{option.hint}</span></button>;
       })}</div></section>)}</> :
       <RecordForm kind={modal} onCancel={() => setModal("")} onSave={createRecord}/>}
    </Modal>}
    {toast && <div className="toast" role="status" aria-live="polite"><Check size={16}/>{toast}</div>}
  </div></CreateRequestContext.Provider>;
}

function SigningIn() {
  return <div className="signing-in" role="status"><div className="brand-mark" aria-hidden="true">A</div><b>Signing you in…</b><span>You return to the page you were on.</span></div>;
}

function ConnectScreen({ apiBase, setApiBase, tokenInput, setTokenInput, connect, error, ssoError, ssoConfigured, onSsoSignIn, onExplore }) {
  return <div className="connect-layout"><div className="connect-art"><div className="orbit orbit-one"/><div className="orbit orbit-two"/><div className="connect-emblem">A</div><div className="art-label"><span/> ONE WORKSPACE. EVERYWHERE.</div></div><div className="connect-card"><div className="eyebrow">ASAA · EXECUTIVE ACCESS</div><h1>Welcome back.</h1><p>Connect to your secure ASAA workspace to manage finance, people and operations from any device.</p><label>API endpoint</label><input value={apiBase} onChange={e => setApiBase(e.target.value)} aria-label="API endpoint" placeholder="https://api.your-domain.com"/>{ssoConfigured && <button className="btn btn-primary btn-full" onClick={onSsoSignIn}>Sign in with SSO <ArrowUpRight size={16}/></button>}{ssoError && <div className="form-error">{ssoError}</div>}<div className="connect-divider">Development access</div><label>Identity access token</label><textarea rows="3" aria-label="Identity access token" value={tokenInput} onChange={e => setTokenInput(e.target.value)} placeholder="Paste a development access token"/><small className="field-help">Development fallback only. The token stays in memory and is not saved to this device.</small>{error && <div className="form-error">{error}</div>}<button className="btn btn-quiet btn-full" onClick={connect}>Connect with development token <ArrowUpRight size={16}/></button><button className="btn btn-quiet btn-full" onClick={onExplore}>Explore all module UIs <LayoutDashboard size={15}/></button><div className="connect-security"><ShieldCheck size={16}/> Verified by your configured identity provider</div><div className="connect-foot">Desktop · Tablet · Mobile · Installable app</div></div></div>;
}

function Overview({ claims, data, stats, setSection, setModal }) {
  const { decisions, mine } = stats.waiting;
  const reviewer = decides(claims);
  const pending = reviewer ? decisions : mine;
  const can = permission => has(claims, permission);
  const finance = can("ar:invoice:read");
  const ages = receivableAges(data.invoices, today());
  const [main, ...otherCurrencies] = ages;
  const partial = data.invoices.length >= LIST_LIMIT;
  const actions = [["Add customer", Users, "customer", can("ar:customer:write")], ["Add supplier", Building2, "supplier", can("supplier:write")], ["Submit expense", Receipt, "expense", can("expense:claim:write")],
    ["View timesheets", Clock3, "Timesheets", canOpen("Timesheets", claims)], ["Request leave", CalendarDays, "My work", can("hr:leave:self")], ["Review my team", Users, "My team", canOpen("My team", claims)],
    ["Add employee", UserRound, "People directory", can("hr:employee:write")], ["Give a login", ShieldCheck, "Logins & roles", can("identity:access:request")]].filter(action => action[3]);
  const modules = [["AR · Receivables", "Invoices, receipts and customer balances", ArrowDownLeft], ["AP · Payables", "Suppliers and purchasing workflows", ArrowUpRight], ["People directory", "Employee records", Users],
    ["Recruitment", "Vacancies and hiring", BriefcaseBusiness], ["My team", "Your direct reports and their requests", Users], ["My work", "Your details and leave", UserRound], ["Attendance & shifts", "Clock in and out", Clock3],
    ["Timesheets", "Work logs, hours and approvals", Clock3], ["Expenses", "Claims, review and reimbursement", Receipt]].filter(([page]) => canOpen(page, claims)).slice(0, 6);
  return <><div className="metric-grid">
    {finance && <Metric label="Receivables outstanding" value={money(main?.total, main?.currency)} note={main?.late ? `${money(main.late, main.currency)} is past its due date` : "Issued invoices not paid yet"} icon={ArrowDownLeft} tone="gold" onClick={() => setSection("AR · Receivables")}/>}
    {can("ar:customer:read") && <Metric label="Customers" value={total(data.customers)} note="Customer records" icon={Users} onClick={() => setSection("AR · Receivables")}/>}
    {can("supplier:read") && <Metric label="Suppliers" value={total(data.suppliers)} note="Supplier directory" icon={Building2} onClick={() => setSection("AP · Payables")}/>}
    <Metric label={reviewer ? "Waiting for your decision" : "My requests waiting"} value={pending.length} note={reviewer ? "Requests from other people" : "Timesheets, expenses and purchases"} icon={FileCheck2} tone="blue" onClick={() => setModal("waiting")}/>
  </div><div className="dashboard-grid">{finance && <section className="panel cash-panel"><div className="panel-heading"><div><h2>Unpaid customer invoices</h2><p>How late they are today. Drafts are left out.</p></div><button className="text-link" onClick={() => setSection("AR · Receivables")}>View receivables <ArrowUpRight size={14}/></button></div>{main ? <><div className="cash-total">{money(main.total, main.currency)}<span>{count(main.invoices, "invoice")} not fully paid</span></div><ul className="age-bars">{main.ages.map((age, i) => <li key={age.label}><span>{age.label}</span><div aria-hidden="true"><i className={i ? "late" : ""} style={{ width: `${(age.amount / main.total) * 100}%` }}/></div><b>{money(age.amount, main.currency)}</b></li>)}</ul>{otherCurrencies.length > 0 && <small className="field-help">In other currencies: {otherCurrencies.map(entry => money(entry.total, entry.currency)).join(", ")}. Amounts are not converted.</small>}{partial && <small className="field-help">Covers the newest {LIST_LIMIT} invoices only. The ageing report under Receivables covers all of them.</small>}</> : <Empty text={"No unpaid invoices. Issued invoices that customers still have to pay appear here."}/>}</section>}<section className="panel action-panel"><div className="panel-heading"><div><h2>Quick actions</h2><p>Common tasks across your workspace</p></div></div><div className="action-grid">{actions.map(([label,Icon,action])=><button key={label} onClick={() => MODULE_INFO[action] ? setSection(action) : setModal(action)}><span><Icon size={18}/></span><b>{label}</b><ArrowUpRight size={14}/></button>)}</div></section><section className="panel approvals-panel"><div className="panel-heading"><div><h2>Needs your attention</h2><p>{reviewer ? "Requests that wait for your decision" : "Your requests that wait for a decision"}</p></div><span className="count-pill">{pending.length}</span></div>{pending.length ? <><WaitingRows items={pending.slice(0, 5)} onOpen={setSection}/>{pending.length > 5 && <button className="text-link" onClick={() => setModal("waiting")}>Show all {pending.length}</button>}</> : <Empty text={reviewer ? "Nothing waits for your decision." : "None of your requests is waiting."}/>}</section><section className="panel module-panel"><div className="panel-heading"><div><h2>Your pages</h2><p>The pages you are likely to use most</p></div></div><div className="module-list">{modules.map(([title,sub,Icon])=><button key={title} onClick={() => setSection(title)}><span className="module-icon"><Icon size={18}/></span><span><b>{title}</b><small>{sub}</small></span><ArrowUpRight size={15}/></button>)}</div></section></div></>;
}


function WaitingRows({ items, onOpen }) {
  return <div className="attention-list">{items.map(item => <button className="attention-item" key={item.id} onClick={() => onOpen(item.page)}><span className="attention-icon"><FileText size={17}/></span><span className="attention-copy"><b>{item.title}</b><small>{item.sub}</small></span><span className="attention-meta">{item.type}</span><ArrowUpRight size={15}/></button>)}</div>;
}

function WaitingList({ signedIn, decisions, mine, reviewer, onOpen }) {
  if (!signedIn) return <Empty text="Sign in to see what waits for you."/>;
  const groups = [reviewer && ["For your decision", decisions, "Nothing waits for your decision."], ["Your own requests", mine, "None of your requests is waiting for someone else."]].filter(Boolean);
  return groups.map(([title, items, none]) => <section className="quick-section" key={title} aria-label={title}><h3>{title}{items.length > 0 && ` (${items.length})`}</h3>{items.length ? <WaitingRows items={items} onOpen={onOpen}/> : <p className="help-text">{none}</p>}</section>);
}

function PageHelp({ section, signedIn, sections, onCreate }) {
  const here = signedIn && section !== "Overview" ? sections.flatMap(group => group.options).filter(option => option.on.includes(section)) : [];
  return <div className="page-help"><h3>{section}</h3><p className="help-text">{sectionDescription(section)}</p>
    {here.length > 0 && <><h3>You can add here</h3><div className="outline-list">{here.map(option => <button key={option.key} onClick={() => onCreate(option)}><b>{option.label}</b><small>{option.hint}</small></button>)}</div></>}
    <h3>Good to know</h3><ul className="help-text">
      <li>Find a page by typing part of its name in the box above the menu.</li>
      <li>The bell lists the requests that wait for you.</li>
      <li>You cannot approve your own request; another person has to do it.</li>
      <li>What you see depends on your role. If a page or button is missing, ask the owner or HR.</li></ul></div>;
}

function PreviewOverview({ setSection }) {
  const groups = MODULE_GROUPS.filter(group => group.group !== "Workspace");
  return <div className="preview-overview">
    <section className="preview-intro panel"><div><span className="eyebrow">ASAA PLATFORM MAP</span><h2>One workspace. Every business capability.</h2><p>Browse the complete module structure. This preview contains no sample business records; connect an authorized API session to view live data where integrations exist.</p></div><div className="preview-orbit">A</div></section>
    <div className="module-group-grid">{groups.map(group => <section className="panel module-group-card" key={group.group}><div className="module-group-head"><div><h2>{group.group}</h2><p>{group.items.length} workspaces</p></div><span>{String(group.items.length).padStart(2,"0")}</span></div><div className="module-group-links">{group.items.map(item => <button key={item.name} onClick={() => setSection(item.name)}><span>{item.name}</span><ArrowUpRight size={14}/></button>)}</div></section>)}</div>
  </div>;
}

function ModuleWorkspace({ name, connected, setSection, claims }) {
  const [tab, setTab] = useState("Overview");
  const [filter, setFilter] = useState("");
  const info = MODULE_INFO[name] || { name, description: "ASAA operating workspace.", capabilities: ["Records and ownership", "Workflow and approvals", "Reporting and evidence"], workflows: ["Create and maintain records", "Review pending work", "Track outcomes and evidence"], group: "ASAA Workspace" };
  const related = MODULE_INFO[name]?.group ? MODULE_GROUPS.find(g => g.group === info.group)?.items.filter(x => x.name !== name).slice(0,4) || [] : [];
  const backend = info.backend;
  const backendLabel = backend ? (["ar","ap","hr","onboarding","masterdata","governance","payroll","timesheets","expenses"].includes(backend) ? "API foundation exists · UI integration pending" : "API connection required") : "UI foundation · backend capability not yet connected";
  const tabs = ["Overview","Work queue","Records","Reports","Configuration"];
  const filteredCapabilities = info.capabilities.filter(x => x.toLowerCase().includes(filter.toLowerCase()));
  return <div className="module-workspace">
    <section className="module-hero panel"><div className="module-hero-copy"><div className="module-breadcrumb">{info.group} <span>/</span> Workspace</div><div className="module-title-row"><div><span className="eyebrow">ASAA MODULE WORKSPACE</span><h2>{name}</h2><p>{info.description}</p></div><span className="module-state">{backendLabel}</span></div></div><div className="module-hero-mark"><LayoutDashboard size={28}/></div></section>
    <div className="module-tabbar">{tabs.map(item => <button key={item} className={tab===item?"selected":""} onClick={() => setTab(item)}>{item}</button>)}</div>
    <div className="module-status-strip"><span className={connected?"status-dot online":"status-dot"}/><b>{connected?"Session connected":"Preview only"}</b><span>{connected?"API access remains permission-scoped.":"Connect an authorized session to load records and actions."}</span></div>
    {tab === "Overview" && <>
      <div className="module-kpi-grid"><div className="module-kpi"><small>Records</small><strong>—</strong><span>Live data not loaded</span></div><div className="module-kpi"><small>Pending work</small><strong>—</strong><span>Queue not connected</span></div><div className="module-kpi"><small>In progress</small><strong>—</strong><span>Status not available</span></div><div className="module-kpi"><small>Evidence</small><strong>—</strong><span>Verification not available</span></div></div>
      <div className="module-content-grid"><section className="panel module-detail-panel"><div className="panel-heading"><div><h2>Capabilities</h2><p>What this workspace is designed to manage</p></div><span className="subtle-count">{info.capabilities.length} areas</span></div><div className="module-feature-list">{info.capabilities.map((feature,i)=><div key={feature}><span>{String(i+1).padStart(2,"0")}</span><b>{feature}</b><small>Workspace capability</small></div>)}</div></section><section className="panel module-detail-panel"><div className="panel-heading"><div><h2>Key workflows</h2><p>Typical operating journeys</p></div></div><div className="workflow-steps">{info.workflows.map((step,i)=><div key={step}><span>{i+1}</span><b>{step}</b></div>)}</div></section></div>
    </>}
    {tab === "Work queue" && <section className="panel module-detail-panel"><div className="panel-heading"><div><h2>Work queue</h2><p>Tasks, approvals, exceptions and escalations for this module</p></div><span className="module-state">Awaiting integration</span></div><div className="queue-empty"><ClipboardList size={25}/><b>No live queue connected</b><span>Queue items will appear here when the module&apos;s API and workflow permissions are integrated. No placeholder tasks are being counted as real work.</span></div></section>}
    {tab === "Records" && <section className="panel module-detail-panel"><div className="panel-heading"><div><h2>Records</h2><p>Search and browse authoritative records</p></div><span className="subtle-count">Live records unavailable</span></div><div className="module-search"><Search size={16}/><input value={filter} onChange={e=>setFilter(e.target.value)} placeholder="Filter capability areas in this preview…"/></div><div className="module-record-list">{filteredCapabilities.map(item=><div key={item}><FileText size={16}/><span>{item}</span><span className="record-placeholder">Not connected</span></div>)}</div></section>}
    {tab === "Reports" && <section className="panel module-detail-panel"><div className="panel-heading"><div><h2>Module reporting</h2><p>Metrics and exports will be permission-scoped to source records</p></div></div><div className="report-placeholder-grid"><div><ChartNoAxesCombined/><b>Operational summary</b><span>Waiting for verified data</span></div><div><Activity/><b>Trends & exceptions</b><span>Waiting for verified data</span></div><div><FileCheck2/><b>Evidence report</b><span>Waiting for verified data</span></div></div></section>}
    {tab === "Configuration" && <section className="panel module-detail-panel"><div className="panel-heading"><div><h2>Module configuration</h2><p>Policies and setup are controlled by authorized administrators</p></div></div><div className="config-rows"><div><span>Module</span><b>{name}</b></div><div><span>Domain</span><b>{info.group}</b></div><div><span>Integration state</span><b>{backendLabel}</b></div><div><span>Access principal</span><b>{claims?.sub || "Not connected"}</b></div><div><span>Permission source</span><b>Verified API claims only</b></div></div></section>}
    {related.length>0 && <section className="related-modules"><div><h3>Related workspaces</h3><p>Move between connected capabilities in this domain</p></div><div>{related.map(item=><button key={item.name} onClick={()=>{setSection(item.name);setTab("Overview");}}>{item.name}<ArrowUpRight size={14}/></button>)}</div></section>}
  </div>;
}

function Metric({label,value,note,icon:Icon,tone="",onClick}) { return <button className="metric-card" onClick={onClick}><span className="metric-top"><span>{label}</span><i className={tone}><Icon size={17}/></i></span><strong>{value}</strong><small>{note}</small></button>; }



function Empty({text}) { return <div className="empty-state"><div><FileText size={20}/></div>{text}</div>; }


function SettingsPanel({apiBase,organizationId,account,openConnection}) { return <div className="settings-grid"><section className="panel info-panel"><div className="panel-heading"><div><h2>Workspace connection</h2><p>API endpoint and session controls</p></div><Settings2 size={18}/></div><div className="data-line"><span>API endpoint</span><b>{apiBase}</b></div><div className="data-line"><span>Signed-in account</span><b>{account||"—"}</b></div><div className="data-line"><span>Organization</span><b>{organizationId||"—"}</b></div><button className="btn btn-quiet" onClick={openConnection}>Manage connection</button></section><section className="panel info-panel"><div className="panel-heading"><div><h2>Install on your devices</h2><p>One responsive app across your screens</p></div><Smartphone size={18}/></div><div className="device-row"><Monitor/> Desktop / laptop <span>Browser or installable PWA</span></div><div className="device-row"><Smartphone/> Mobile <span>Add to Home Screen</span></div><div className="device-row"><Laptop/> Tablet <span>Responsive layout</span></div><small className="field-help">The app shell can be cached for offline launch. Financial records and API data are never cached by the service worker.</small></section></div>; }

function RecordForm({kind,onCancel,onSave}) {
  const [form,setForm]=useState(kind==="expense"?{expense_date:today(),currency:"INR"}:{}); const [busy,setBusy]=useState(false); const [error,setError]=useState("");
  const fields=kind==="expense"?[["description","Description","text"],["category_code","Category code","text"],["merchant","Merchant","text"],["expense_date","Expense date","date"],["amount","Amount","number"],["currency","Currency (e.g. INR)","text"],["receipt_reference","Receipt reference (optional)","text"],["project_reference","Project reference (optional)","text"]]:kind==="customer"?[["legal_name","Customer legal name","text"],["trading_name","Trading name (optional)","text"],["email","Email (optional)","email"],["phone","Phone (optional)","text"]]:[["legal_name","Supplier legal name","text"],["trading_name","Trading name (optional)","text"],["email","Email (optional)","email"],["phone","Phone (optional)","text"],["category","Category (optional)","text"]];
  const submit=async e=>{e.preventDefault();setBusy(true);setError("");try{const payload={...form};if(kind==="expense"){payload.amount=Number(payload.amount);payload.currency=(payload.currency||"INR").toUpperCase();}await onSave(kind,payload);}catch(e){setError(e.message||"Could not save this record.");}finally{setBusy(false);}};
  return <form className="record-form" onSubmit={submit}>{fields.map(([key,label,type])=><label key={key}>{label}<input required={!label.includes("optional")} type={type} value={form[key]||""} onChange={e=>setForm({...form,[key]:e.target.value})}/></label>)}{error&&<div className="form-error">{error}</div>}<div className="modal-actions"><button type="button" className="btn btn-quiet" onClick={onCancel}>Cancel</button><button className="btn btn-primary" disabled={busy}>{busy?"Saving…":"Save record"}</button></div></form>;
}

function ConnectionForm({apiBase,setApiBase,tokenInput,setTokenInput,connect,connected,ssoConfigured,onSsoSignIn,ssoError}) { return <div className="record-form">{ssoConfigured && <button className="btn btn-primary" onClick={onSsoSignIn}>Sign in with SSO</button>}{ssoError && <div className="form-error">{ssoError}</div>}<label>API endpoint<input value={apiBase} onChange={e=>setApiBase(e.target.value)}/></label><label>Access token<textarea rows="4" value={tokenInput} onChange={e=>setTokenInput(e.target.value)} placeholder="Paste an identity-provider token"/></label><small className="field-help">The token is held in memory only. Disconnect or refresh to clear it.</small><div className="modal-actions"><span className="field-help">{connected?"API session active":"No active API session"}</span><button className="btn btn-primary" onClick={connect}>Connect</button></div></div>; }
function Modal({title,onClose,children}) {
  const dialogRef = useRef(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    const opener = document.activeElement;
    dialogRef.current?.focus();
    const onKey = e => {
      if (e.key === "Escape") { closeRef.current(); return; }
      if (e.key !== "Tab" || !dialogRef.current) return;
      // Keep keyboard focus inside the modal dialog.
      const items = [...dialogRef.current.querySelectorAll('a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])')];
      if (!items.length) return;
      const first = items[0], last = items[items.length - 1];
      if (e.shiftKey && (document.activeElement === first || document.activeElement === dialogRef.current)) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); if (opener instanceof HTMLElement) opener.focus(); };
  }, []);
  return <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget)onClose();}}><div className="modal" ref={dialogRef} tabIndex={-1} role="dialog" aria-modal="true" aria-label={title}><div className="modal-heading"><h2>{title}</h2><button className="icon-btn" aria-label="Close dialog" onClick={onClose}><X size={18}/></button></div>{children}</div></div>;
}
function sectionDescription(name) { return MODULE_INFO[name]?.description || ({ "AR · Receivables":"Manage customers, invoices, incoming receipts and balances.", "AP · Payables":"Manage suppliers and the purchasing-to-payment lifecycle.", "Timesheets":"Track work periods, hours and independent review.", "Expenses":"Capture expense claims and track approvals and reimbursement.", "Governance":"Review decisions, delegations and authority.", "Reports":"A consolidated view of current operating records.", "Settings":"Manage your workspace connection and device experience." })[name] || "Manage your ASAA workspace."; }

export default App;