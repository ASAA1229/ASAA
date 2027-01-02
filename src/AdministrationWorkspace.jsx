import { useEffect, useState } from "react";
import { useCreateRequest } from "./useCreateRequest.js";
import { deviceZone, zoneForPlace } from "./timeZones.js";
import ZoneSelect from "./ZoneSelect.jsx";
import { Building2, Check, ChevronRight, Database, Plus, ShieldCheck, Users } from "lucide-react";
import { RefreshButton, Skeleton } from "./ui.jsx";

const permission = (claims, value) => Array.isArray(claims.permissions) && claims.permissions.includes(value);
const SCOPE_TYPES = ["Organization", "Unit", "Department", "Project", "Customer", "Record"];
const empty = { organization: null, units: [], domains: [], records: [], campaigns: [], roles: [], assignments: [], customers: [], engagements: [], scopeMode: null };

// Scope picker: lists units, departments, projects and customers by name; the stored value is the "<type>:<id>" reference the API validates.
function ScopePicker({ scopeType, value, onChange, data, orgId }) {
  const options = scopeType === "Unit" ? data.units.map(u => [u.id, `${u.name} (${u.unit_type})`])
    : scopeType === "Department" ? data.units.filter(u => u.unit_type === "Department").map(u => [u.id, u.name])
    : scopeType === "Customer" ? data.customers.map(c => [c.id, c.legal_name])
    : scopeType === "Project" ? data.engagements.map(e => [e.project_reference || e.id, `${e.title} (${e.code})`]) : [];
  if (scopeType === "Organization") return <label>Scope<input readOnly value={"organization:" + orgId} aria-label="Organization scope"/></label>;
  if (scopeType === "Record") return <label>Record identifier<input required value={(value || "").replace(/^record:/, "")} onChange={e => onChange("record:" + e.target.value)} placeholder="record id"/></label>;
  const prefix = scopeType.toLowerCase() + ":";
  return <label>{scopeType} scope<select required aria-label={scopeType + " scope"} value={value || ""} onChange={e => onChange(e.target.value)}><option value="">Select {scopeType.toLowerCase()} by name</option>{options.map(([id, label]) => <option key={id} value={prefix + id}>{label}</option>)}</select></label>;
}

const PROFILE_FIELDS = ["display_name", "legal_name", "lifecycle_status", "country_code", "timezone", "website", "registration_reference"];
/** Only the editable fields; the server refuses the others. A missing time zone starts as the zone of this device. */
const profileForm = saved => ({
  ...(saved ? Object.fromEntries(PROFILE_FIELDS.map(key => [key, saved[key] ?? ""])) : { display_name: "ASAA", lifecycle_status: "Pre-Incorporation" }),
  timezone: saved?.timezone || zoneForPlace(saved?.country_code) || deviceZone()
});

export default function AdministrationWorkspace({ name, api, claims = {}, connected, onChanged }) {
  const [data, setData] = useState(empty);
  const [selected, setSelected] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [form, setForm] = useState({});
  const [showForm, setShowForm] = useState(false);
  const [editingDomain, setEditingDomain] = useState(null);
  const [editingUnit, setEditingUnit] = useState(null);
  const [openedVersion, setOpenedVersion] = useState(null); // of the record in the form; Refresh may bring a newer one
  const [showRecordForm, setShowRecordForm] = useState(false);
  const [recordDomain, setRecordDomain] = useState("");
  const [decisionReason, setDecisionReason] = useState({});
  const [decision, setDecision] = useState({});
  const [canonicalTarget, setCanonicalTarget] = useState({});
  const [supersedeReason, setSupersedeReason] = useState({});
  const [unitReviewReason, setUnitReviewReason] = useState({});
  const [roleFormOpen, setRoleFormOpen] = useState(false);
  const [assignmentFormOpen, setAssignmentFormOpen] = useState(false);
  const [roleReason, setRoleReason] = useState({});
  const [roleDecision, setRoleDecision] = useState({});
  const [unitDecision, setUnitDecision] = useState({});
  const [assignmentReason, setAssignmentReason] = useState({});
  const [assignmentDecision, setAssignmentDecision] = useState({});
  const [assignmentRevokeReason, setAssignmentRevokeReason] = useState({});
  const [modeForm, setModeForm] = useState({ mode: "narrow", reason: "" });
  const [effectiveSubject, setEffectiveSubject] = useState("");
  const [effective, setEffective] = useState(null);
  useCreateRequest({
    department: () => { setEditingUnit(null); setForm({ unit_type: "Department" }); setShowForm(true); },
    domain: () => { setEditingDomain(null); setForm({}); setShowForm(true); },
    "access-role": () => { setForm({ scope_type: "Organization" }); setRoleFormOpen(true); },
    "access-assignment": () => { setForm({}); setAssignmentFormOpen(true); },
    "access-review": () => { setForm({ items: [{ subject: "", permission_snapshot: "", scope_reference: "organization" }] }); setShowForm(true); }
  }, connected);

  const [loadedPage, setLoadedPage] = useState("");
  const load = async () => {
    if (!connected) return;
    setBusy(true); setError("");
    const jobs = [];
    if (name === "Organization & entities" || name === "Departments & teams") {
      jobs.push(["organization", api("/api/v1/administration/profile")]);
      jobs.push(["units", api("/api/v1/administration/units")]);
    }
    if (name === "Master data") jobs.push(["domains", api("/api/v1/master-data/domains")]);
    if (name === "Identity & access" || name === "Access reviews") {
      const canReadCampaigns = permission(claims, "identity:access-review:read");
      const canReadRoles = permission(claims, "authorization:role:read");
      const canReadAssignments = permission(claims, "authorization:assignment:read");
      if (canReadCampaigns) jobs.push(["campaigns", api("/api/v1/administration/access-reviews")]);
      else setData(current => ({ ...current, campaigns: [] }));
      if (canReadRoles) jobs.push(["roles", api("/api/v1/authorization/roles")]);
      else setData(current => ({ ...current, roles: [] }));
      if (canReadAssignments) jobs.push(["assignments", api("/api/v1/authorization/assignments")]);
      else setData(current => ({ ...current, assignments: [] }));
      if (canReadRoles) {
        jobs.push(["scopeMode", api("/api/v1/authorization/scope-mode")]);
        jobs.push(["units", api("/api/v1/administration/units").catch(() => [])]);
        if (permission(claims, "ar:customer:read")) jobs.push(["customers", api("/api/v1/ar/customers?limit=200").catch(() => [])]);
        if (permission(claims, "delivery:engagement:read")) jobs.push(["engagements", api("/api/v1/delivery/engagements?limit=200").catch(() => [])]);
      }
    }
    try {
      const pairs = await Promise.all(jobs.map(async ([key, promise]) => [key, await promise]));
      setData(current => ({ ...current, ...Object.fromEntries(pairs) }));
    } catch (err) { setError(err.message || "Administration records could not be loaded."); }
    finally { setBusy(false); setLoadedPage(name); }
  };
  // load is recreated each render; refetch only when the workspace or session changes.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { load(); }, [name, connected, api]);

  const submit = async (path, method, payload, message) => {
    setBusy(true); setError(""); setNotice("");
    try {
      await api(path, { method, body: JSON.stringify(payload) });
      setShowForm(false); setShowRecordForm(false); setRoleFormOpen(false); setAssignmentFormOpen(false); setEditingDomain(null); setEditingUnit(null); setForm({}); setNotice(message); await load(); await onChanged?.();
    } catch (err) { setError(err.message || "The change could not be saved."); }
    finally { setBusy(false); }
  };
  const field = (key, label, type = "text", required = true) => <label key={key}>{label}<input type={type} required={required} value={form[key] || ""} onChange={e => setForm(current => ({ ...current, [key]: e.target.value }))}/></label>;

  const profile = name === "Organization & entities";
  const structure = name === "Departments & teams";
  const master = name === "Master data";
  const identity = name === "Identity & access" || name === "Access reviews";

  const ready = connected && loadedPage === name;

  return <div className="admin-workspace">
    <section className="panel list-panel">
      <div className="list-heading"><div><h2>{name}</h2><p>{profile ? "Organization profile and legal-entity establishment gates." : structure ? "Configurable hierarchy, departments, teams, positions and locations." : master ? "Authoritative domains, stewardship and duplicate reference governance." : "Review identity access snapshots and record independent recertification decisions."}</p></div><RefreshButton onClick={load} loading={busy}/></div>
      {error && <div className="notice">{error}</div>}{notice && <div className="admin-success"><Check size={15}/>{notice}</div>}
      {connected && !ready && <Skeleton rows={6}/>}
      {!connected && <div className="admin-empty"><ShieldCheck/><b>Connect an authorized identity session</b><span>Administration data is not available in unauthenticated preview mode.</span></div>}
      {ready && profile && <>
        <div className="admin-section-heading"><div><Building2/><h3>Organization profile</h3></div>{permission(claims,"organization:profile:write") && <button className="btn btn-primary" onClick={() => { setForm(profileForm(data.organization)); setOpenedVersion(data.organization?.version ?? null); setShowForm(true); }}> {data.organization ? "Edit profile" : "Create profile"}</button>}</div>
        {data.organization ? <div className="admin-detail-grid">{[["Display name",data.organization.display_name],["Legal name",data.organization.legal_name],["Lifecycle",data.organization.lifecycle_status],["Country",data.organization.country_code],["Timezone",data.organization.timezone],["Website",data.organization.website],["Registration reference",data.organization.registration_reference],["Version",data.organization.version]].map(([k,v])=><div key={k}><small>{k}</small><b>{v || "Not recorded"}</b></div>)}</div> : <div className="admin-empty"><Building2/><b>No organization profile registered</b><span>Registration and legal status must be explicitly confirmed; no incorporation status is inferred.</span></div>}
        {showForm && <form className="admin-form" aria-label="Organization profile" onSubmit={e => { e.preventDefault(); const payload = Object.fromEntries(Object.entries(form).map(([key, value]) => [key, value === "" ? null : value])); const expected = openedVersion; if (expected) payload.expected_version = expected; submit("/api/v1/administration/profile", expected ? "PATCH" : "PUT", payload, "Organization profile saved."); }}>
          <h3>{data.organization ? "Edit organization profile" : "Register organization profile"}</h3>{field("display_name","Display name")}{field("legal_name","Legal name", "text", false)}
          <label>Lifecycle status<select value={form.lifecycle_status || "Pre-Incorporation"} onChange={e => setForm(current => ({...current,lifecycle_status:e.target.value}))}><option>Pre-Incorporation</option><option>Active</option><option>Dormant</option></select></label>
          <label>Country code (two letters)<input value={form.country_code || ""} pattern="[A-Z]{2}" maxLength={2} onChange={e => { const country = e.target.value.toUpperCase(); setForm(current => ({ ...current, country_code: country, timezone: zoneForPlace(country) || current.timezone })); }}/></label>
          <label>Time zone<ZoneSelect value={form.timezone} onChange={value => setForm(current => ({ ...current, timezone: value }))}/></label>{field("website","Website","url",false)}{field("registration_reference","Registration reference","text",false)}
          <div className="modal-actions"><button type="button" className="btn btn-quiet" onClick={() => setShowForm(false)}>Cancel</button><button className="btn btn-primary" disabled={busy}>Save profile</button></div>
        </form>}
      </>}
      {ready && structure && <>
        <div className="admin-section-heading"><div><Users/><h3>Organization structure</h3></div>{permission(claims,"organization:structure:write") && <button className="btn btn-primary" onClick={() => {setEditingUnit(null);setForm({unit_type:"Department"});setShowForm(true);}}> <Plus size={14}/>Add unit</button>}</div>
        <div className="admin-tree-list">{data.units.map(unit => <div className="admin-tree-row" key={unit.id}><span className="admin-type">{unit.unit_type}</span><span className="admin-unit-copy"><b>{unit.name}</b><small>{unit.unit_code} · Parent: {data.units.find(parent => parent.id === unit.parent_id)?.name || "Top level"} · Owner: {unit.owner_subject || "Unassigned"} · Effective: {unit.effective_from || "Open"} – {unit.effective_to || "Open"}</small></span><span className={`status status-${unit.status.toLowerCase()}`}>{unit.status}</span>{permission(claims,"organization:structure:write") && <button className="btn btn-quiet" onClick={()=>{setEditingUnit(unit.id);setOpenedVersion(unit.version);setForm({name:unit.name,description:unit.description||"",owner_subject:unit.owner_subject||"",effective_from:unit.effective_from||"",effective_to:unit.effective_to||""});setShowForm(true);}}>Edit</button>}{permission(claims,"organization:structure:approve") && unit.status === "Proposed" && unit.created_by !== claims.sub && <div className="admin-unit-review"><input placeholder="Independent review reason" value={unitReviewReason[unit.id] || ""} onChange={e=>setUnitReviewReason(current=>({...current,[unit.id]:e.target.value}))}/><select value={unitDecision[unit.id]||"Approve"} onChange={e=>setUnitDecision(current=>({...current,[unit.id]:e.target.value}))}><option>Approve</option><option>Reject</option></select><button className="btn btn-primary" disabled={busy || (unitReviewReason[unit.id]||"").trim().length<3} onClick={() => submit(`/api/v1/administration/units/${unit.id}/review`,"POST",{expected_version:unit.version,decision:unitDecision[unit.id]||"Approve",reason:unitReviewReason[unit.id]},unitDecision[unit.id]==="Reject"?"Organization unit proposal rejected.":"Organization unit approved and activated.")}>Review</button></div>}</div>)}{!data.units.length && <div className="admin-empty"><Users/><b>No structure units registered</b><span>Create only the entities, departments and teams that have actually been approved.</span></div>}</div>
        {showForm && <form className="admin-form" aria-label="Department or team" onSubmit={e => {e.preventDefault();const payload=editingUnit?{...form,expected_version:openedVersion}:form;submit(editingUnit?"/api/v1/administration/units/"+editingUnit:"/api/v1/administration/units",editingUnit?"PATCH":"POST",payload,editingUnit?"Organization unit updated.":"Organization unit created in Proposed status.");}}>
          <h3>{editingUnit?"Edit organization unit":"Create organization unit"}</h3>
          {editingUnit ? <><p className="field-help">Unit type, code and parent relationship are fixed after proposal. Update descriptive, ownership and effective-date fields only.</p>{field("name","Name")}{field("description","Description","text",false)}{field("owner_subject","Owner subject (identity ID)","text",false)}{field("effective_from","Effective from","date",false)}{field("effective_to","Effective to","date",false)}</> : <>
          <label>Type<select value={form.unit_type || "Department"} onChange={e => setForm(current => ({...current,unit_type:e.target.value}))}>{["Legal Entity","Business Unit","Division","Department","Team","Location","Position"].map(v=><option key={v}>{v}</option>)}</select></label>
          <label>Parent unit<select value={form.parent_id || ""} onChange={e => setForm(current => ({...current,parent_id:e.target.value || null}))}><option value="">No parent (top-level)</option>{data.units.map(unit=><option key={unit.id} value={unit.id}>{unit.unit_type}: {unit.name}</option>)}</select></label>
          {field("unit_code","Unique unit code")}{field("name","Name")}{field("description","Description","text",false)}{field("owner_subject","Owner subject (identity ID)","text",false)}{field("effective_from","Effective from","date",false)}{field("effective_to","Effective to","date",false)}</>}
          <div className="modal-actions"><button type="button" className="btn btn-quiet" onClick={() => {setShowForm(false);setEditingUnit(null);}}>Cancel</button><button className="btn btn-primary" disabled={busy}>{editingUnit?"Save changes":"Create proposed unit"}</button></div>
        </form>}
      </>}
      {ready && master && <>
        <div className="admin-section-heading"><div><Database/><h3>Master-data domains</h3></div>{permission(claims,"masterdata:domain:write") && <button className="btn btn-primary" onClick={() => {setEditingDomain(null);setForm({});setShowForm(true);}}><Plus size={14}/>Register domain</button>}</div>
        <div className="admin-tree-list">{data.domains.map(domain => <div className="admin-domain-entry" key={domain.id}><button className="admin-domain-row" onClick={async () => {setSelected(domain.id);setRecordDomain(domain.id);try{const rows=await api(`/api/v1/master-data/domains/${domain.id}/records`);setData(current=>({...current,records:rows}));}catch(e){setError(e.message);}}}><span><b>{domain.name}</b><small>{domain.domain_code} · {domain.authoritative_source}</small></span><span>{domain.owner_subject} / {domain.steward_subject}</span><ChevronRight/></button>{permission(claims,"masterdata:domain:write") && <button className="btn btn-quiet" onClick={()=>{setEditingDomain(domain.id);setOpenedVersion(domain.version);setForm({name:domain.name,description:domain.description||"",authoritative_source:domain.authoritative_source,owner_subject:domain.owner_subject,steward_subject:domain.steward_subject});setShowForm(true);}}>Edit</button>}</div>)}</div>
        {showForm && <form className="admin-form" aria-label="Master data domain" onSubmit={e => {e.preventDefault();const payload=editingDomain?{...form,expected_version:openedVersion}:form;submit(editingDomain?"/api/v1/master-data/domains/"+editingDomain:"/api/v1/master-data/domains",editingDomain?"PATCH":"POST",payload,editingDomain?"Master-data domain updated.":"Master-data domain registered.");}}><h3>{editingDomain?"Edit master-data domain":"Register domain"}</h3>{!editingDomain && field("domain_code","Domain code")}{field("name","Domain name")}{field("authoritative_source","Authoritative source")}{field("owner_subject","Owner subject")}{field("steward_subject","Steward subject")}{field("description","Description","text",false)}<div className="modal-actions"><button type="button" className="btn btn-quiet" onClick={()=>{setShowForm(false);setEditingDomain(null);}}>Cancel</button><button className="btn btn-primary" disabled={busy}>Save domain</button></div></form>}
        {selected && <div className="admin-records"><h3>Domain record references</h3><div className="admin-tree-list">{data.records.map(row=><div className="admin-tree-row" key={row.id}><span className="admin-unit-copy"><b>{row.record_type} · {row.record_id}</b><small>{row.source_system} / {row.source_record_id}</small></span><span className={`status status-${row.status.toLowerCase().replaceAll(" ","-")}`}>{row.status}</span>{row.status === "Duplicate Review" && permission(claims,"masterdata:record:supersede") && <div className="admin-review-controls"><select value={canonicalTarget[row.id] || ""} onChange={e=>setCanonicalTarget(current=>({...current,[row.id]:e.target.value}))}><option value="">Select canonical active record</option>{data.records.filter(item=>item.id!==row.id && item.status==="Active").map(item=><option key={item.id} value={item.id}>{item.record_type} · {item.record_id}</option>)}</select><input placeholder="Supersession reason" value={supersedeReason[row.id] || ""} onChange={e=>setSupersedeReason(current=>({...current,[row.id]:e.target.value}))}/><button className="btn btn-primary" disabled={busy || !canonicalTarget[row.id] || (supersedeReason[row.id]||"").trim().length<3} onClick={()=>submit("/api/v1/master-data/records/"+row.id+"/supersede","POST",{canonical_record_id:canonicalTarget[row.id],reason:supersedeReason[row.id]},"Duplicate reference superseded; original source reference retained.")}>Supersede</button></div>}</div>)}</div>{permission(claims,"masterdata:record:write") && <button className="btn btn-quiet" onClick={()=>{setForm({record_type:"",record_id:"",source_system:"",source_record_id:""});setShowRecordForm(true);}}>Register source reference</button>}</div>}
      </>}
        {showRecordForm && <form className="admin-form" aria-label="Source reference" onSubmit={e=>{e.preventDefault();submit("/api/v1/master-data/domains/"+recordDomain+"/records","POST",form,"Source reference registered. Duplicate candidates require steward review.");}}><h3>Register source reference</h3>{field("record_type","Record type")}{field("record_id","Internal record ID")}{field("source_system","Source system")}{field("source_record_id","Source record ID")}<div className="modal-actions"><button type="button" className="btn btn-quiet" onClick={()=>setShowRecordForm(false)}>Cancel</button><button className="btn btn-primary" disabled={busy}>Register reference</button></div></form>}
      {ready && identity && <>
        <div className="admin-section-heading"><div><ShieldCheck/><h3>Role and permission templates</h3></div>{permission(claims,"authorization:role:write") && <button className="btn btn-primary" onClick={()=>{setForm({scope_type:"Organization"});setRoleFormOpen(true);}}><Plus size={14}/>New role template</button>}</div>
        {!permission(claims,"authorization:role:read") && <div className="admin-empty"><ShieldCheck/><b>Role register access not granted</b><span>Your role does not include this. If you need it, ask the owner. Permission: authorization:role:read.</span></div>}
        <p className="field-help">Role templates are governed permission proposals. Approval records intent; permissions are not added to JWTs until the selected identity provider is configured to map approved roles.</p>
        <div className="admin-tree-list">{data.roles.map(role=><div className="admin-tree-row" key={role.id}><span className="admin-unit-copy"><b>{role.name} · {role.role_code}</b><small>{role.scope_type} scope · {role.permissions.join(", ")}</small>{role.review_reason && <small>Review: {role.review_reason}</small>}</span><span className={"status status-"+role.status.toLowerCase().replaceAll(" ","-")}>{role.status}</span>{role.status==="Proposed" && permission(claims,"authorization:role:approve") && role.created_by!==claims.sub && <div className="admin-unit-review"><input placeholder="Independent review reason" value={roleReason[role.id]||""} onChange={e=>setRoleReason(current=>({...current,[role.id]:e.target.value}))}/><select value={roleDecision[role.id]||"Approve"} onChange={e=>setRoleDecision(current=>({...current,[role.id]:e.target.value}))}><option>Approve</option><option>Reject</option></select><button className="btn btn-primary" disabled={busy||(roleReason[role.id]||"").trim().length<3} onClick={()=>submit("/api/v1/authorization/roles/"+role.id+"/review","POST",{expected_version:role.version,decision:roleDecision[role.id]||"Approve",reason:roleReason[role.id]},roleDecision[role.id]==="Reject"?"Role template rejected.":"Role template approved.")}>Review</button></div>}</div>)}</div>
        {permission(claims,"authorization:role:read") && !data.roles.length && <div className="admin-empty"><ShieldCheck/><b>No role templates registered</b><span>Create explicit permission templates and have another authorized administrator review them.</span></div>}
        {roleFormOpen && <form className="admin-form" aria-label="Access role" onSubmit={e=>{e.preventDefault();submit("/api/v1/authorization/roles","POST",{role_code:form.role_code,name:form.name,description:form.description||null,scope_type:form.scope_type,permissions:(form.permissions_csv||"").split(",").map(v=>v.trim()).filter(Boolean)},"Role template submitted for independent approval.");}}><h3>Propose role template</h3>{field("role_code","Role code")}{field("name","Role name")}<label>Scope<select value={form.scope_type||"Organization"} onChange={e=>setForm(current=>({...current,scope_type:e.target.value}))}>{SCOPE_TYPES.map(v=><option key={v}>{v}</option>)}</select></label><label>Explicit permissions (comma-separated)<textarea rows="3" value={form.permissions_csv||""} onChange={e=>setForm(current=>({...current,permissions_csv:e.target.value}))} placeholder="invoice:read, invoice:approve"/></label>{field("description","Description","text",false)}<div className="modal-actions"><button type="button" className="btn btn-quiet" onClick={()=>setRoleFormOpen(false)}>Cancel</button><button className="btn btn-primary" disabled={busy}>Submit proposal</button></div></form>}
        <div className="admin-section-heading"><div><Users/><h3>Access assignment requests</h3></div>{permission(claims,"authorization:assignment:create") && permission(claims,"authorization:role:read") && <button className="btn btn-primary" onClick={()=>{setForm({});setAssignmentFormOpen(true);}}><Plus size={14}/>Request access</button>}</div>
        {!permission(claims,"authorization:assignment:read") && <div className="admin-empty"><ShieldCheck/><b>Assignment register access not granted</b><span>Your role does not include this. If you need it, ask the owner. Permission: authorization:assignment:read.</span></div>}
        <p className="field-help">Approved assignment records do not provision or revoke provider accounts. They become enforceable only after identity-provider role synchronization is implemented and verified.</p>
        {permission(claims,"authorization:assignment:read") && <div className="admin-tree-list">{data.assignments.map(item=><div className="admin-tree-row" key={item.id}><span className="admin-unit-copy"><b>{item.subject} · {item.scope_reference}</b><small>{item.role_template_id} · {new Date(item.effective_from).toLocaleString()} · {item.reason}</small>{item.review_reason && <small>Review: {item.review_reason}</small>}</span><span className={"status status-"+item.status.toLowerCase().replaceAll(" ","-")}>{item.status}</span>{item.status==="Pending Approval" && permission(claims,"authorization:assignment:approve") && item.subject!==claims.sub && item.created_by!==claims.sub && <div className="admin-unit-review"><input placeholder="Review reason" value={assignmentReason[item.id]||""} onChange={e=>setAssignmentReason(current=>({...current,[item.id]:e.target.value}))}/><select value={assignmentDecision[item.id]||"Approve"} onChange={e=>setAssignmentDecision(current=>({...current,[item.id]:e.target.value}))}><option>Approve</option><option>Reject</option></select><button className="btn btn-primary" disabled={busy||(assignmentReason[item.id]||"").trim().length<3} onClick={()=>submit("/api/v1/authorization/assignments/"+item.id+"/review","POST",{expected_version:item.version,decision:assignmentDecision[item.id]||"Approve",reason:assignmentReason[item.id]},"Access assignment decision recorded.")}>Review</button></div>}{item.status==="Approved" && permission(claims,"authorization:assignment:revoke") && <div className="admin-unit-review"><input aria-label={"Revocation reason for "+item.subject} placeholder="Reason for revocation" value={assignmentRevokeReason[item.id]||""} onChange={e=>setAssignmentRevokeReason(current=>({...current,[item.id]:e.target.value}))}/><button className="btn btn-quiet" disabled={busy||(assignmentRevokeReason[item.id]||"").trim().length<3} onClick={()=>submit("/api/v1/authorization/assignments/"+item.id+"/revoke","POST",{expected_version:item.version,reason:assignmentRevokeReason[item.id]},"Assignment marked revoked; provider access is not changed.")}>Revoke record</button></div>}</div>)}</div>}
        {permission(claims,"authorization:role:read") && data.scopeMode && <section className="admin-campaign" aria-label="Data scope mode"><div><b>Data scope mode: {data.scopeMode.mode}</b><small>token = token permissions only; narrow (default) = approved assignments narrow the token; strict = a token permission without an approved assignment is refused. Access is never wider than the token.</small></div>
          {permission(claims,"authorization:scope-mode:write") ? <div className="admin-unit-review"><select aria-label="Scope mode" value={modeForm.mode} onChange={e=>setModeForm(current=>({...current,mode:e.target.value}))}>{(data.scopeMode.modes||[]).map(v=><option key={v}>{v}</option>)}</select><input placeholder="Reason (audited)" value={modeForm.reason} onChange={e=>setModeForm(current=>({...current,reason:e.target.value}))}/><button className="btn btn-primary" disabled={busy||modeForm.reason.trim().length<3||modeForm.mode===data.scopeMode.mode} onClick={()=>submit("/api/v1/authorization/scope-mode","PUT",modeForm,"Scope mode updated and audited.")}>Change mode</button></div> : <small>Read only: changing the mode needs authorization:scope-mode:write.</small>}</section>}
        {permission(claims,"authorization:assignment:read") && <section className="admin-campaign" aria-label="Effective access"><div><b>Effective access</b><small>Approved, in-force assignments and the resolved scope per permission for one principal.</small></div>
          <div className="admin-unit-review"><input aria-label="Subject for effective access" placeholder="Identity subject (blank = me)" value={effectiveSubject} onChange={e=>setEffectiveSubject(e.target.value)}/><button className="btn btn-quiet" disabled={busy} onClick={async()=>{setError("");try{setEffective(await api("/api/v1/authorization/effective-access"+(effectiveSubject.trim()?"?subject="+encodeURIComponent(effectiveSubject.trim()):"")));}catch(err){setError(err.message||"Effective access could not be loaded.");}}}>Show effective access</button></div>
          {effective && <div className="admin-tree-list" data-testid="effective-access"><small>Subject {effective.subject} · mode {effective.mode}</small>{effective.assignments.map(a=><div className="admin-tree-row" key={a.id}><span className="admin-unit-copy"><b>{a.role_name} · {a.scope_type}</b><small>{(data.units.find(u=>a.scope_reference.endsWith(u.id))||data.customers.find(c=>a.scope_reference.endsWith(c.id))||{}).name||a.scope_reference}</small></span></div>)}
            {Object.values(effective.permissions).map(p=><div className="admin-tree-row" key={p.permission}><span className="admin-unit-copy"><b>{p.permission}{p.sensitive?" (sensitive)":""}</b><small>{p.refused?"Refused: no approved assignment (strict mode)":p.unrestricted?"Whole organization":["units","departments","projects","customers","records"].filter(k=>p[k]&&p[k].length).map(k=>k+": "+p[k].length).join(" · ")||"Nothing in scope"}</small></span></div>)}</div>}</section>}
        {permission(claims,"authorization:assignment:read") && !data.assignments.length && <div className="admin-empty"><Users/><b>No access assignments registered</b><span>Only active role templates can be assigned. New assignments require independent review.</span></div>}
        {assignmentFormOpen && <form className="admin-form" aria-label="Access assignment" onSubmit={e=>{e.preventDefault();submit("/api/v1/authorization/assignments","POST",{role_template_id:form.role_template_id,subject:form.subject,scope_reference:form.scope_reference,effective_from:new Date(form.effective_from).toISOString(),effective_to:form.effective_to?new Date(form.effective_to).toISOString():null,reason:form.reason},"Access assignment request submitted for independent review.");}}><h3>Request scoped access</h3><label>Approved role template<select required value={form.role_template_id||""} onChange={e=>{const role=data.roles.find(r=>r.id===e.target.value);setForm(current=>({...current,role_template_id:e.target.value,scope_reference:role&&role.scope_type==="Organization"?"organization:"+(claims.org_id||claims.organization_id||""):""}));}}><option value="">Select active role</option>{data.roles.filter(role=>role.status==="Active").map(role=><option key={role.id} value={role.id}>{role.name} · {role.scope_type}</option>)}</select></label>{field("subject","Identity subject ID")}<ScopePicker scopeType={(data.roles.find(r=>r.id===form.role_template_id)||{}).scope_type||"Organization"} value={form.scope_reference} onChange={v=>setForm(current=>({...current,scope_reference:v}))} data={data} orgId={claims.org_id||claims.organization_id||""}/>{field("effective_from","Effective from","datetime-local")}{field("effective_to","Effective to","datetime-local",false)}{field("reason","Business justification")}<div className="modal-actions"><button type="button" className="btn btn-quiet" onClick={()=>setAssignmentFormOpen(false)}>Cancel</button><button className="btn btn-primary" disabled={busy}>Submit request</button></div></form>}
        <div className="admin-section-heading"><div><ShieldCheck/><h3>Access review campaigns</h3></div>{permission(claims,"identity:access-review:create") && <button className="btn btn-primary" onClick={()=>{setForm({items:[{subject:"",permission_snapshot:"",scope_reference:"organization"}]});setShowForm(true);}}><Plus size={14}/>New review</button>}</div>
        {!permission(claims,"identity:access-review:read") && <div className="admin-empty"><ShieldCheck/><b>Access-review register access not granted</b><span>Your role does not include this. If you need it, ask the owner. Permission: identity:access-review:read.</span></div>}
        <p className="field-help">Review campaigns use a dated snapshot supplied by an authorized identity export. Decisions are recorded here; they do not directly revoke provider permissions.</p>
        {data.campaigns.map(campaign=><section className="admin-campaign" key={campaign.id}><div><b>{campaign.title}</b><small>Snapshot: {new Date(campaign.snapshot_as_of).toLocaleString()} · Source: {campaign.source_reference}</small></div>{campaign.items.map(item=><div className="admin-review-item" key={item.id}><span><b>{item.subject}</b><small>{item.role_code || "No role label"} · {item.scope_reference} · {item.permission_snapshot.join(", ")}</small></span><span className={`status status-${item.decision.toLowerCase()}`}>{item.decision}</span>{item.decision === "Pending" && permission(claims,"identity:access-review:review") && item.subject !== claims.sub && <div className="admin-review-controls"><input placeholder="Review reason" value={decisionReason[item.id] || ""} onChange={e=>setDecisionReason(current=>({...current,[item.id]:e.target.value}))}/><select value={decision[item.id] || "Retain"} onChange={e=>setDecision(current=>({...current,[item.id]:e.target.value}))}><option>Retain</option><option>Modify</option><option>Revoke</option></select><button className="btn btn-primary" disabled={busy || (decisionReason[item.id]||"").trim().length<3} onClick={()=>submit(`/api/v1/administration/access-reviews/items/${item.id}/decision`,"POST",{expected_version:item.version,decision:decision[item.id]||"Retain",reason:decisionReason[item.id]},"Access review decision recorded.")}>Record</button></div>}</div>)}</section>)}
        {permission(claims,"identity:access-review:read") && !data.campaigns.length && <div className="admin-empty"><ShieldCheck/><b>No access reviews registered</b><span>Import a dated identity-provider access export to begin recertification. No users or grants are invented.</span></div>}
        {showForm && <form className="admin-form" aria-label="Access review" onSubmit={e=>{e.preventDefault();let items;try{items=JSON.parse(form.items_json);}catch{setError("Items must be valid JSON.");return;}submit("/api/v1/administration/access-reviews","POST",{title:form.title,source_reference:form.source_reference,snapshot_as_of:form.snapshot_as_of,due_at:form.due_at || null,items},"Access review campaign created.");}}><h3>New access review campaign</h3>{field("title","Campaign title")}{field("source_reference","Identity export reference")}{field("snapshot_as_of","Snapshot date/time","datetime-local")}{field("due_at","Due date/time","datetime-local",false)}<label>Access snapshot items (JSON)<textarea rows="8" value={form.items_json || '[{"subject":"user-id","role_code":"role","permission_snapshot":["permission:read"],"scope_reference":"organization:org-id","justification":"Business need"}]'} onChange={e=>setForm(current=>({...current,items_json:e.target.value}))}/></label><div className="modal-actions"><button type="button" className="btn btn-quiet" onClick={()=>setShowForm(false)}>Cancel</button><button className="btn btn-primary" disabled={busy}>Create campaign</button></div></form>}
      </>}
    </section>
  </div>;
}
