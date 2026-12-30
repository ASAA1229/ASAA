import { useCallback, useEffect, useState } from "react";
import { Check, Plus, X } from "lucide-react";
import { RecordSelect, employeeName, nameOf, useOptions } from "./RecordSelect.jsx";
import { plusDays, today } from "./timeZones.js";
import { day, statusClass } from "./format.js";
import { useCreateRequest } from "./useCreateRequest.js";
import { FormFold, RefreshButton, Skeleton } from "./ui.jsx";

const permissionsOf = claims => (Array.isArray(claims?.permissions) ? claims.permissions : []);
const cell = value => (value === null || value === undefined || value === "" ? "—" : /^\d{4}-\d{2}-\d{2}$/.test(value) ? day(value) : String(value));

function useList(api, path, enabled, version) {
  const [state, setState] = useState({ rows: [], loading: !!enabled, error: "" });
  const load = useCallback(async () => {
    if (!enabled) return;
    setState(s => ({ ...s, loading: true, error: "" }));
    try {
      const data = await api(path);
      setState({ rows: Array.isArray(data) ? data : [], loading: false, error: "" });
    } catch (e) { setState(s => ({ ...s, loading: false, error: e.message || "Could not load data." })); }
  }, [api, path, enabled]);
  useEffect(() => { load(); }, [load, version]);
  return { ...state, reload: load };
}

function useAging(api, path, enabled, version) {
  const [state, setState] = useState({ aging: null, agingError: "" });
  const reloadAging = useCallback(async () => {
    if (!enabled) return;
    try { setState({ aging: await api(path), agingError: "" }); }
    catch (e) { setState({ aging: null, agingError: e.status === 409 ? e.message : "" }); }
  }, [api, path, enabled]);
  useEffect(() => { reloadAging(); }, [reloadAging, version]);
  return { ...state, reloadAging };
}

function useActions() {
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (fn, success, after) => {
    setBusy(true); setError(""); setNotice("");
    try { await fn(); setNotice(success); await after?.(); }
    catch (e) { setError(e.message || "The action could not be completed."); }
    finally { setBusy(false); }
  };
  return { error, notice, busy, run };
}

function Messages({ error, notice }) {
  return <>{error && <div className="notice" role="alert">{error}</div>}{notice && <div className="admin-success" role="status"><Check size={15} />{notice}</div>}</>;
}

/* A list panel: columns are [header, accessor], actions are [label, permission, applies(row), handler(row)]. */
function RecordTable({ title, description, empty, list, columns, actions = [], permissions, busy }) {
  return <section className="panel list-panel">
    <div className="list-heading"><div><h2>{title}</h2><p>{description}</p></div>
      <RefreshButton onClick={list.reload} loading={list.loading}/></div>
    {list.error && <div className="notice" role="alert">{list.error}</div>}
    {!list.rows.length && !list.loading ? <div className="admin-empty"><b>Nothing here yet</b><span>{empty || `${title.replace(/ \(.*\)$/, "")} appear here once they are added.`}</span></div>
      : !list.rows.length ? <Skeleton label={`Loading ${title.toLowerCase()}…`}/>
      : <div className="table-wrap"><table><thead><tr>{columns.map(([h]) => <th key={h}>{h}</th>)}{actions.length > 0 && <th>Actions</th>}</tr></thead>
        <tbody>{list.rows.map(row => <tr key={row.id}>{columns.map(([h, get]) => <td key={h}>{h === "Status" && get(row) ? <span className={statusClass(get(row))}>{get(row)}</span> : cell(get(row))}</td>)}
          {actions.length > 0 && <td>{actions.filter(([, perm, applies]) => permissions.includes(perm) && applies(row)).map(([label, , , handler]) =>
            <button key={label} className="btn btn-quiet" disabled={busy} onClick={() => handler(row)}>{label}</button>)}</td>}</tr>)}</tbody></table></div>}
  </section>;
}

function Field({ label, children }) { return <label className="field"><span>{label}</span>{children}</label>; }

function ReasonField({ value, onChange, label = "Reason for the next decision" }) {
  return <Field label={label}><input value={value} onChange={e => onChange(e.target.value)} placeholder="Required for approvals, rejections and cancellations" /></Field>;
}

function AgingTable({ report, error }) {
  if (error) return <section className="panel list-panel"><div className="list-heading"><div><h2>Ageing</h2><p>Unpaid balances by days past due.</p></div></div>
    <div className="notice" role="alert">{error} The ageing report needs it. Set it under Organization &amp; entities.</div></section>;
  if (!report) return null;
  const buckets = ["current", "1-30", "31-60", "61-90", "90+", "total"];
  const currencies = Object.entries(report.by_currency || {});
  return <section className="panel list-panel"><div className="list-heading"><div><h2>Ageing as of {report.as_of}</h2><p>{report.note}</p></div></div>
    {!currencies.length ? <div className="admin-empty"><b>No open balances</b><span>Nothing is outstanding for this report.</span></div>
      : <div className="table-wrap"><table><thead><tr><th>Currency</th>{buckets.map(b => <th key={b}>{b}</th>)}<th>Invoices</th></tr></thead>
        <tbody>{currencies.map(([cur, row]) => <tr key={cur}><td>{cur}</td>{buckets.map(b => <td key={b}>{row[b]}</td>)}<td>{row.invoice_count}</td></tr>)}</tbody></table></div>}
    <small className="field-help">Sources: {(report.sources || []).join(", ")} - generated {new Date(report.generated_at).toLocaleString("en-IN")}</small>
  </section>;
}

/* ------------------------------------------------------------------ Payables: purchase orders, supplier invoices, payment batches */
const supplierName = row => row.legal_name;
const orderName = row => `${row.po_number} - ${row.total} ${row.currency}`;
const blankLine = () => ({ description: "", quantity: "", unit_of_measure: "", unit_price: "" });
const blankOrder = () => ({ supplier_id: "", purchase_request_id: "", currency: "INR", notes: "", lines: [blankLine()] });

export function PayablesPanel({ api, claims, connected, suppliersVersion, requestsVersion }) {
  const permissions = permissionsOf(claims);
  const { error, notice, busy, run } = useActions();
  const [reason, setReason] = useState("");
  const [reference, setReference] = useState("");
  const [selected, setSelected] = useState([]);
  const [form, setForm] = useState({ supplier_id: "", purchase_order_id: "", invoice_number: "", currency: "INR", invoice_date: today(), due_date: plusDays(30), tax_total: "0.00", total: "" });
  const pos = useList(api, "/api/v1/ap/purchase-orders", connected && permissions.includes("ap:po:read"));
  const invoices = useList(api, "/api/v1/ap/supplier-invoices", connected && permissions.includes("ap:invoice:read"));
  const batches = useList(api, "/api/v1/ap/payment-batches", connected && permissions.includes("ap:payment:read"));
  const canAging = connected && permissions.includes("ap:invoice:read");
  const { aging, agingError, reloadAging } = useAging(api, "/api/v1/ap/aging", canAging);
  const suppliers = useOptions(api, "/api/v1/ap/suppliers", connected && permissions.includes("supplier:read"), suppliersVersion);
  const requests = useOptions(api, "/api/v1/ap/purchase-requests?status=Approved", connected && permissions.includes("procurement:request:read") && permissions.includes("ap:po:write"), requestsVersion);
  const orders = useOptions(api, "/api/v1/ap/purchase-orders", connected && permissions.includes("ap:po:read"), pos.rows);
  const [order, setOrder] = useState(null);
  useCreateRequest({ "purchase-order": () => setOrder(blankOrder()) });
  const setLine = (index, key, value) => setOrder(o => ({ ...o, lines: o.lines.map((line, i) => (i === index ? { ...line, [key]: value } : line)) }));
  const chooseRequest = id => setOrder(o => {
    const request = requests?.find(r => r.id === id);
    if (!request) return { ...o, purchase_request_id: id };
    return { ...o, purchase_request_id: id, currency: request.currency, lines: (request.lines || []).map(l => ({ description: l.description, quantity: String(l.quantity), unit_of_measure: l.unit_of_measure, unit_price: String(l.estimated_unit_cost ?? "") })) };
  });
  const createOrder = event => {
    event.preventDefault();
    run(() => post("/api/v1/ap/purchase-orders", { ...order, purchase_request_id: order.purchase_request_id || null, currency: order.currency.toUpperCase(), notes: order.notes || null }),
      "Purchase order saved as Draft. Someone else must approve it before it can be issued.", async () => { setOrder(null); await reloadAll(); });
  };
  const reloadAll = async () => { await Promise.all([pos.reload(), invoices.reload(), batches.reload()]); await reloadAging(); };
  const post = (path, body) => api(path, { method: "POST", body: body ? JSON.stringify(body) : undefined });
  const decide = (base, decision) => row => run(() => { if (reason.trim().length < 3) throw new Error("Enter a reason first."); return post(`${base}/${row.id}/review`, { decision, reason: reason.trim() }); }, "Decision recorded.", reloadAll);
  const capture = event => {
    event.preventDefault();
    run(() => post("/api/v1/ap/supplier-invoices", { ...form, purchase_order_id: form.purchase_order_id || null, currency: form.currency.toUpperCase() }), "Supplier invoice captured. Run matching before review.", reloadAll);
  };
  const set = key => e => setForm(f => ({ ...f, [key]: e.target.value }));
  const [receipt, setReceipt] = useState({ purchase_order_id: "", received_date: today(), reference: "", po_line_id: "", quantity: "" });
  const receipts = useList(api, "/api/v1/ap/goods-receipts", connected && permissions.includes("ap:receipt:read"));
  const record = event => {
    event.preventDefault();
    run(() => post("/api/v1/ap/goods-receipts", { purchase_order_id: receipt.purchase_order_id, received_date: receipt.received_date, reference: receipt.reference || null, lines: [{ po_line_id: receipt.po_line_id, quantity: receipt.quantity }] }),
      "Goods receipt recorded.", async () => { setReceipt(r => ({ ...r, po_line_id: "", quantity: "" })); await Promise.all([receipts.reload(), pos.reload()]); });
  };
  if (!connected) return null;
  const any = ["ap:po:read", "ap:invoice:read", "ap:payment:read", "ap:receipt:read"].some(p => permissions.includes(p));
  if (!any) return null;
  return <div className="admin-workspace">
    <Messages error={error} notice={notice} />
    <ReasonField value={reason} onChange={setReason} />
    {permissions.includes("ap:po:write") && <section className="panel list-panel"><div className="list-heading"><div><h2>New purchase order</h2><p>Order from an active supplier, optionally from an approved purchase request.</p></div>
      {!order && <button className="btn btn-primary" onClick={() => setOrder(blankOrder())}><Plus size={14} />New purchase order</button>}</div>
      {order && <form className="form-grid" onSubmit={createOrder} aria-label="New purchase order">
        <Field label="Supplier"><RecordSelect rows={suppliers?.filter(s => s.status === "Active")} text={supplierName} value={order.supplier_id} onChange={value => setOrder(o => ({ ...o, supplier_id: value }))} empty="No active suppliers yet" /></Field>
        <Field label="Purchase request (optional)"><RecordSelect rows={requests} text={r => r.title} value={order.purchase_request_id} onChange={chooseRequest} required={false} empty="No approved requests" /></Field>
        <Field label="Currency"><input required maxLength={3} value={order.currency} onChange={e => setOrder(o => ({ ...o, currency: e.target.value }))} /></Field>
        <Field label="Notes (optional)"><input value={order.notes} onChange={e => setOrder(o => ({ ...o, notes: e.target.value }))} /></Field>
        {order.lines.map((line, index) => <div className="form-grid-line" key={index} role="group" aria-label={`Order line ${index + 1}`}>
          <Field label="Description"><input required minLength={2} value={line.description} onChange={e => setLine(index, "description", e.target.value)} /></Field>
          <Field label="Quantity"><input required type="number" min="0.001" step="0.001" value={line.quantity} onChange={e => setLine(index, "quantity", e.target.value)} /></Field>
          <Field label="Unit"><input required maxLength={40} value={line.unit_of_measure} onChange={e => setLine(index, "unit_of_measure", e.target.value)} /></Field>
          <Field label="Unit price"><input required type="number" min="0" step="0.01" value={line.unit_price} onChange={e => setLine(index, "unit_price", e.target.value)} /></Field>
          <button type="button" className="icon-btn" aria-label={`Remove order line ${index + 1}`} disabled={order.lines.length === 1} onClick={() => setOrder(o => ({ ...o, lines: o.lines.filter((_, i) => i !== index) }))}><X size={16} /></button>
        </div>)}
        <div className="form-grid-actions"><button type="button" className="btn btn-quiet" onClick={() => setOrder(o => ({ ...o, lines: [...o.lines, blankLine()] }))}><Plus size={14} />Add line</button>
          <button type="button" className="btn btn-quiet" onClick={() => setOrder(null)}>Cancel</button><button className="btn btn-primary" disabled={busy}>Save draft order</button></div></form>}</section>}
    {permissions.includes("ap:po:read") && <RecordTable title="Purchase orders" description="A second person approves an order before it is issued to the supplier. Goods are received against issued orders." list={pos} permissions={permissions} busy={busy}
      columns={[["Number", r => r.po_number], ["Supplier", r => nameOf(suppliers, r.supplier_id, supplierName)], ["Currency", r => r.currency], ["Total", r => r.total], ["Status", r => r.status]]}
      actions={[["Approve", "ap:po:review", r => r.status === "Draft", decide("/api/v1/ap/purchase-orders", "approve")], ["Reject", "ap:po:review", r => r.status === "Draft", decide("/api/v1/ap/purchase-orders", "reject")],
        ["Issue", "ap:po:issue", r => r.status === "Approved", r => run(() => post(`/api/v1/ap/purchase-orders/${r.id}/issue`), "Purchase order issued.", reloadAll)],
        ["Cancel", "ap:po:write", r => ["Draft", "Approved", "Issued"].includes(r.status) && !r.lines?.some(l => Number(l.received_quantity) > 0), r => run(() => { if (reason.trim().length < 3) throw new Error("Enter a reason first."); return post(`/api/v1/ap/purchase-orders/${r.id}/cancel`, { reason: reason.trim() }); }, "Purchase order cancelled.", reloadAll)]]} />}
    {permissions.includes("ap:receipt:write") && <section className="panel list-panel"><div className="list-heading"><div><h2>Record goods received</h2><p>Receipts against an issued purchase order feed invoice matching. One line per submission.</p></div></div>
      <FormFold><form className="form-grid" aria-label="Record goods received" onSubmit={record}>
        <Field label="Purchase order"><RecordSelect rows={orders?.filter(o => o.status === "Issued")} text={orderName} value={receipt.purchase_order_id} onChange={value => setReceipt(r => ({ ...r, purchase_order_id: value, po_line_id: "" }))} empty="No issued orders yet" /></Field>
        <Field label="Order line"><RecordSelect rows={orders && (orders.find(o => o.id === receipt.purchase_order_id)?.lines || [])} text={l => `${l.description} (${l.received_quantity} of ${l.quantity} ${l.unit_of_measure} received)`} value={receipt.po_line_id} onChange={value => setReceipt(r => ({ ...r, po_line_id: value }))} empty="Choose an order first" /></Field>
        <Field label="Quantity received"><input required inputMode="decimal" value={receipt.quantity} onChange={e => setReceipt(r => ({ ...r, quantity: e.target.value }))} /></Field>
        <Field label="Received date"><input required type="date" value={receipt.received_date} onChange={e => setReceipt(r => ({ ...r, received_date: e.target.value }))} /></Field>
        <Field label="Reference (optional)"><input value={receipt.reference} onChange={e => setReceipt(r => ({ ...r, reference: e.target.value }))} /></Field>
        <button className="btn btn-primary" disabled={busy}>Record receipt</button></form></FormFold></section>}
    {permissions.includes("ap:receipt:read") && <RecordTable title="Goods receipts" description="Recorded deliveries against purchase orders." list={receipts} permissions={permissions} busy={busy}
      columns={[["Purchase order", r => nameOf(orders, r.purchase_order_id, o => o.po_number)], ["Received", r => r.received_date], ["Reference", r => r.reference], ["Lines", r => r.lines?.length]]} />}
    {permissions.includes("ap:invoice:write") && <section className="panel list-panel"><div className="list-heading"><div><h2>Capture supplier invoice</h2><p>Record the supplier invoice. It is then matched against the purchase order and received goods.</p></div></div>
      <FormFold><form className="form-grid" aria-label="Capture supplier invoice" onSubmit={capture}>
        <Field label="Supplier"><RecordSelect rows={suppliers?.filter(s => !["Draft", "Archived"].includes(s.status))} text={supplierName} value={form.supplier_id} onChange={value => setForm(f => ({ ...f, supplier_id: value, purchase_order_id: "" }))} empty="No verified suppliers yet" /></Field>
        <Field label="Purchase order (optional)"><RecordSelect rows={orders?.filter(o => o.supplier_id === form.supplier_id && !["Rejected", "Cancelled"].includes(o.status))} text={orderName} value={form.purchase_order_id} onChange={value => setForm(f => ({ ...f, purchase_order_id: value, currency: orders?.find(o => o.id === value)?.currency || f.currency }))} required={false} empty="No orders for this supplier" /></Field>
        <Field label="Invoice number"><input required value={form.invoice_number} onChange={set("invoice_number")} /></Field>
        <Field label="Currency"><input required maxLength={3} value={form.currency} onChange={set("currency")} /></Field>
        <Field label="Invoice date"><input required type="date" value={form.invoice_date} onChange={set("invoice_date")} /></Field>
        <Field label="Due date"><input required type="date" value={form.due_date} onChange={set("due_date")} /></Field>
        <Field label="Tax total"><input required inputMode="decimal" value={form.tax_total} onChange={set("tax_total")} /></Field>
        <Field label="Invoice total"><input required inputMode="decimal" value={form.total} onChange={set("total")} /></Field>
        <button className="btn btn-primary" disabled={busy}>Capture invoice</button></form></FormFold></section>}
    {permissions.includes("ap:invoice:read") && <RecordTable title="Supplier invoices" description="Captured, matched, reviewed by someone other than the capturer, then batched for payment." list={invoices} permissions={permissions} busy={busy}
      columns={[["Invoice", r => r.invoice_number], ["Supplier", r => nameOf(suppliers, r.supplier_id, supplierName)], ["Total", r => `${r.total} ${r.currency}`], ["Due", r => r.due_date], ["Status", r => r.status], ["Match", r => r.match_result?.exceptions?.join(", ") || r.match_result?.outcome]]}
      actions={[["Match", "ap:invoice:match", r => ["Captured", "Exception", "Matched"].includes(r.status), r => run(() => post(`/api/v1/ap/supplier-invoices/${r.id}/match`), "Matching complete.", reloadAll)],
        ["Approve", "ap:invoice:review", r => ["Matched", "Exception"].includes(r.status), decide("/api/v1/ap/supplier-invoices", "approve")], ["Reject", "ap:invoice:review", r => ["Matched", "Exception"].includes(r.status), decide("/api/v1/ap/supplier-invoices", "reject")],
        [selected.length ? "Toggle in batch" : "Select for batch", "ap:payment:write", r => r.status === "Approved", r => setSelected(s => (s.includes(r.id) ? s.filter(x => x !== r.id) : [...s, r.id]))]]} />}
    {permissions.includes("ap:payment:write") && selected.length > 0 && <div className="panel info-panel"><b>{selected.length} approved invoice(s) selected</b>
      <button className="btn btn-primary" disabled={busy} onClick={() => run(() => post("/api/v1/ap/payment-batches", { invoice_ids: selected }), "Payment batch created.", async () => { setSelected([]); await reloadAll(); })}>Create payment batch</button></div>}
    {permissions.includes("ap:payment:read") && <><Field label="Payment reference (required to record payment)"><input value={reference} onChange={e => setReference(e.target.value)} /></Field>
      <RecordTable title="Payment batches" description="Needs three people: one creates the batch, another approves it, a third records the payment. Recording payment states that payment was made outside this system; no bank instruction is created." list={batches} permissions={permissions} busy={busy}
        columns={[["Batch", r => r.id.slice(0, 8)], ["Currency", r => r.currency], ["Total", r => r.total], ["Invoices", r => r.items.length], ["Status", r => r.status], ["Payment reference", r => r.payment_reference]]}
        actions={[["Approve", "ap:payment:approve", r => r.status === "Draft", r => run(() => post(`/api/v1/ap/payment-batches/${r.id}/approve`), "Payment batch approved.", reloadAll)],
          ["Record payment", "ap:payment:record", r => r.status === "Approved", r => run(() => { if (reference.trim().length < 3) throw new Error("Enter the payment reference first."); return post(`/api/v1/ap/payment-batches/${r.id}/record-payment`, { payment_reference: reference.trim() }); }, "Payment recorded.", reloadAll)],
          ["Cancel", "ap:payment:write", r => ["Draft", "Approved"].includes(r.status), r => run(() => { if (reason.trim().length < 3) throw new Error("Enter a reason first."); return post(`/api/v1/ap/payment-batches/${r.id}/cancel`, { reason: reason.trim() }); }, "Payment batch cancelled.", reloadAll)]]} /></>}
    <AgingTable report={aging} error={agingError} />
  </div>;
}

/* ------------------------------------------------------------------ Receivables: credit notes and ageing */
const invoiceText = customers => row => `${row.invoice_number || `Draft ${row.id.slice(0, 8)}`} - ${nameOf(customers, row.customer_id, customerName)} - ${row.outstanding} ${row.currency} open`;
const receiptText = customers => row => `${row.reference || row.received_date} - ${nameOf(customers, row.customer_id, customerName)} - ${row.unapplied_amount} ${row.currency} unapplied`;
const customerName = row => row.legal_name || row.display_name || row.customer_code || row.id;
const isOpen = row => Number(row.outstanding) > 0 && !["Draft", "Void"].includes(row.status);

export function ReceivablesControlsPanel({ api, claims, connected, version, onChanged }) {
  const permissions = permissionsOf(claims);
  const { error, notice, busy, run } = useActions();
  const [reason, setReason] = useState("");
  const [form, setForm] = useState({ invoice_id: "", amount: "", reason: "" });
  const canRead = connected && permissions.includes("ar:credit:read");
  const notes = useList(api, "/api/v1/ar/credit-notes", canRead);
  const canAging = connected && permissions.includes("ar:invoice:read");
  const { aging, agingError } = useAging(api, "/api/v1/ar/aging", canAging, version);
  const customers = useOptions(api, "/api/v1/ar/customers", connected && permissions.includes("ar:customer:read"), version);
  const invoices = useOptions(api, "/api/v1/ar/invoices", canAging, version);
  const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body) });
  const create = event => { event.preventDefault(); run(() => post("/api/v1/ar/credit-notes", form), "Credit note submitted for independent approval.", async () => { setForm({ invoice_id: "", amount: "", reason: "" }); await notes.reload(); }); };
  const decide = decision => row => run(() => { if (reason.trim().length < 3) throw new Error("Enter a reason first."); return post(`/api/v1/ar/credit-notes/${row.id}/review`, { decision, reason: reason.trim() }); }, "Decision recorded.", async () => { await notes.reload(); await onChanged?.(); });
  const canVoid = connected && permissions.includes("ar:invoice:void") && permissions.includes("ar:invoice:read");
  const [statementCustomer, setStatementCustomer] = useState("");
  const [statement, setStatement] = useState(null);
  const loadStatement = event => { event.preventDefault(); run(async () => setStatement(await api(`/api/v1/ar/customers/${encodeURIComponent(statementCustomer.trim())}/statement`)), "Statement loaded."); };
  const issued = useList(api, "/api/v1/ar/invoices", canVoid, version);
  if (!connected || (!canRead && !canAging && !canVoid)) return null;
  return <div className="admin-workspace"><Messages error={error} notice={notice} /><ReasonField value={reason} onChange={setReason} />
    {canVoid && <RecordTable title="Void an invoice" description="Only an Issued invoice with no receipts or credits can be voided, with a reason (entered above). Otherwise issue a credit note." list={issued} permissions={permissions} busy={busy}
      columns={[["Invoice", r => r.invoice_number || r.id], ["Customer", r => nameOf(customers, r.customer_id, customerName)], ["Total", r => `${r.total} ${r.currency}`], ["Status", r => r.status]]}
      actions={[["Void", "ar:invoice:void", r => r.status === "Issued", r => run(() => { if (reason.trim().length < 3) throw new Error("Enter a reason first."); return post(`/api/v1/ar/invoices/${r.id}/void`, { reason: reason.trim() }); }, "Invoice voided.", async () => { await issued.reload(); await onChanged?.(); })]]} />}
    {canRead && <>
      {permissions.includes("ar:credit:write") && <section className="panel list-panel"><div className="list-heading"><div><h2>Credit note</h2><p>Reduces the outstanding balance of an issued invoice once approved by someone other than the maker.</p></div></div>
        <form className="form-grid" aria-label="Credit note" onSubmit={create}>
          <Field label="Invoice"><RecordSelect rows={invoices?.filter(isOpen)} text={invoiceText(customers)} value={form.invoice_id} onChange={value => setForm(f => ({ ...f, invoice_id: value }))} empty="No open invoices yet" /></Field>
          <Field label="Amount"><input required inputMode="decimal" value={form.amount} onChange={e => setForm(f => ({ ...f, amount: e.target.value }))} /></Field>
          <Field label="Reason"><input required minLength={3} value={form.reason} onChange={e => setForm(f => ({ ...f, reason: e.target.value }))} /></Field>
          <button className="btn btn-primary" disabled={busy}>Submit credit note</button></form></section>}
      <RecordTable title="Credit notes" description="Pending credit notes need an independent decision." list={notes} permissions={permissions} busy={busy}
        columns={[["Invoice", r => nameOf(invoices, r.invoice_id, i => i.invoice_number || i.id)], ["Amount", r => `${r.amount} ${r.currency}`], ["Reason", r => r.reason], ["Status", r => r.status], ["Maker", r => r.created_by]]}
        actions={[["Approve", "ar:credit:approve", r => r.status === "Pending Approval", decide("approve")], ["Reject", "ar:credit:approve", r => r.status === "Pending Approval", decide("reject")]]} /></>}
    {canAging && <section className="panel list-panel"><div className="list-heading"><div><h2>Customer statement</h2><p>Invoices, receipts and approved credits with a running balance.</p></div></div>
      <form className="form-grid" onSubmit={loadStatement}><Field label="Customer"><RecordSelect rows={customers} text={customerName} value={statementCustomer} onChange={setStatementCustomer} empty="No customers yet" /></Field>
        <button className="btn btn-primary" disabled={busy}>Load statement</button></form>
      {statement && <><div className="table-wrap"><table><thead><tr><th>Date</th><th>Type</th><th>Reference</th><th>Currency</th><th>Amount</th><th>Running balance</th></tr></thead>
        <tbody>{statement.entries.map((e, i) => <tr key={i}><td>{e.date}</td><td>{e.type}</td><td>{cell(e.reference)}</td><td>{e.currency}</td><td>{e.amount}</td><td>{e.running_balance}</td></tr>)}</tbody></table></div>
        {Object.entries(statement.closing_balance_by_currency || {}).map(([c, v]) => <div className="data-line" key={c}><span>Closing balance {c}</span><b>{v}</b></div>)}
        <p>{statement.note}</p></>}</section>}
    <AgingTable report={aging} error={agingError} />
  </div>;
}

/* ------------------------------------------------------------------ Receivables: debit notes, refunds and disputes */
export function ReceivablesAdjustmentsPanel({ api, claims, connected, version, onChanged }) {
  const permissions = permissionsOf(claims);
  const { error, notice, busy, run } = useActions();
  const [reason, setReason] = useState("");
  const [debit, setDebit] = useState({ invoice_id: "", amount: "", reason: "" });
  const [refund, setRefund] = useState({ receipt_id: "", amount: "", reason: "" });
  const [dispute, setDispute] = useState({ invoice_id: "", disputed_amount: "", reason: "" });
  const [paymentRef, setPaymentRef] = useState("");
  const [alloc, setAlloc] = useState({ receipt_id: "", invoice_id: "", amount: "" });
  const on = p => connected && permissions.includes(p);
  const debits = useList(api, "/api/v1/ar/debit-notes", on("ar:debit:read"));
  const customers = useOptions(api, "/api/v1/ar/customers", on("ar:customer:read"), version);
  const invoices = useOptions(api, "/api/v1/ar/invoices", on("ar:invoice:read"), version);
  const receipts = useOptions(api, "/api/v1/ar/receipts", on("ar:receipt:read"), version);
  const unapplied = receipts?.filter(r => Number(r.unapplied_amount) > 0);
  const allocReceipt = receipts?.find(r => r.id === alloc.receipt_id);
  const invoiceRef = r => nameOf(invoices, r.invoice_id, i => i.invoice_number || i.id);
  const refunds = useList(api, "/api/v1/ar/refunds", on("ar:refund:read"));
  const disputes = useList(api, "/api/v1/ar/disputes", on("ar:dispute:read"));
  const post = (path, body) => api(path, { method: "POST", ...(body ? { body: JSON.stringify(body) } : {}) });
  const needReason = () => { if (reason.trim().length < 3) throw new Error("Enter a reason first."); return reason.trim(); };
  const submit = (event, path, body, message, reset, list) => { event.preventDefault(); run(() => post(path, body), message, async () => { reset(); await list.reload(); await onChanged?.(); }); };
  if (!on("ar:debit:read") && !on("ar:refund:read") && !on("ar:dispute:read") && !on("ar:receipt:allocate")) return null;
  return <div className="admin-workspace"><Messages error={error} notice={notice} /><ReasonField value={reason} onChange={setReason} label="Reason or note for the next decision" />
    {on("ar:receipt:allocate") && <section className="panel list-panel"><div className="list-heading"><div><h2>Allocate unapplied receipt</h2><p>Applies part of the unapplied amount of a recorded receipt to an open invoice of the same customer and currency.</p></div></div>
      <form className="form-grid" aria-label="Allocate receipt" onSubmit={e => { e.preventDefault(); run(() => post(`/api/v1/ar/receipts/${encodeURIComponent(alloc.receipt_id.trim())}/allocations`, { invoice_id: alloc.invoice_id.trim(), amount: alloc.amount }), "Receipt allocated.", async () => { setAlloc({ receipt_id: "", invoice_id: "", amount: "" }); await onChanged?.(); }); }}>
        <Field label="Receipt"><RecordSelect rows={unapplied} text={receiptText(customers)} value={alloc.receipt_id} onChange={value => setAlloc(f => ({ ...f, receipt_id: value }))} empty="No unapplied receipts" /></Field>
        <Field label="Invoice"><RecordSelect rows={invoices?.filter(i => isOpen(i) && (!allocReceipt || (i.customer_id === allocReceipt.customer_id && i.currency === allocReceipt.currency)))} text={invoiceText(customers)} value={alloc.invoice_id} onChange={value => setAlloc(f => ({ ...f, invoice_id: value }))} empty="No open invoices" /></Field>
        <Field label="Amount"><input required inputMode="decimal" value={alloc.amount} onChange={e => setAlloc(f => ({ ...f, amount: e.target.value }))} /></Field>
        <button className="btn btn-primary" disabled={busy}>Allocate</button></form></section>}
    {on("ar:debit:read") && <>
      {on("ar:debit:write") && <section className="panel list-panel"><div className="list-heading"><div><h2>Debit note</h2><p>Adds a charge to an issued invoice once approved by someone other than the maker.</p></div></div>
        <form className="form-grid" aria-label="Debit note" onSubmit={e => submit(e, "/api/v1/ar/debit-notes", debit, "Debit note submitted for independent approval.", () => setDebit({ invoice_id: "", amount: "", reason: "" }), debits)}>
          <Field label="Invoice"><RecordSelect rows={invoices?.filter(i => !["Draft", "Void"].includes(i.status))} text={invoiceText(customers)} value={debit.invoice_id} onChange={value => setDebit(f => ({ ...f, invoice_id: value }))} empty="No issued invoices yet" /></Field>
          <Field label="Amount"><input required inputMode="decimal" value={debit.amount} onChange={e => setDebit(f => ({ ...f, amount: e.target.value }))} /></Field>
          <Field label="Reason"><input required minLength={3} value={debit.reason} onChange={e => setDebit(f => ({ ...f, reason: e.target.value }))} /></Field>
          <button className="btn btn-primary" disabled={busy}>Submit debit note</button></form></section>}
      <RecordTable title="Debit notes" description="Pending debit notes need an independent decision." list={debits} permissions={permissions} busy={busy}
        columns={[["Invoice", invoiceRef], ["Amount", r => `${r.amount} ${r.currency}`], ["Reason", r => r.reason], ["Status", r => r.status], ["Maker", r => r.created_by]]}
        actions={[["Approve", "ar:debit:approve", r => r.status === "Pending Approval", r => run(() => post(`/api/v1/ar/debit-notes/${r.id}/review`, { decision: "approve", reason: needReason() }), "Decision recorded.", async () => { await debits.reload(); await onChanged?.(); })],
          ["Reject", "ar:debit:approve", r => r.status === "Pending Approval", r => run(() => post(`/api/v1/ar/debit-notes/${r.id}/review`, { decision: "reject", reason: needReason() }), "Decision recorded.", async () => { await debits.reload(); await onChanged?.(); })]]} /></>}
    {on("ar:refund:read") && <>
      {on("ar:refund:write") && <section className="panel list-panel"><div className="list-heading"><div><h2>Refund</h2><p>Returns the unapplied part of a recorded receipt. Approval and payout recording are separate people; ASAA does not initiate the payment.</p></div></div>
        <form className="form-grid" aria-label="Refund" onSubmit={e => submit(e, "/api/v1/ar/refunds", refund, "Refund requested for independent approval.", () => setRefund({ receipt_id: "", amount: "", reason: "" }), refunds)}>
          <Field label="Receipt"><RecordSelect rows={unapplied} text={receiptText(customers)} value={refund.receipt_id} onChange={value => setRefund(f => ({ ...f, receipt_id: value }))} empty="No unapplied receipts" /></Field>
          <Field label="Amount"><input required inputMode="decimal" value={refund.amount} onChange={e => setRefund(f => ({ ...f, amount: e.target.value }))} /></Field>
          <Field label="Reason"><input required minLength={3} value={refund.reason} onChange={e => setRefund(f => ({ ...f, reason: e.target.value }))} /></Field>
          <button className="btn btn-primary" disabled={busy}>Request refund</button></form></section>}
      {on("ar:refund:record") && <Field label="Payment reference for recording a payout"><input value={paymentRef} onChange={e => setPaymentRef(e.target.value)} placeholder="Bank or provider reference" /></Field>}
      <RecordTable title="Refunds" description="Needs three people: one requests the refund, another approves it, a third records the payout." list={refunds} permissions={permissions} busy={busy}
        columns={[["Receipt", r => nameOf(receipts, r.receipt_id, x => x.reference || x.received_date)], ["Amount", r => `${r.amount} ${r.currency}`], ["Reason", r => r.reason], ["Status", r => r.status], ["Reference", r => r.payment_reference]]}
        actions={[["Approve", "ar:refund:approve", r => r.status === "Pending Approval", r => run(() => post(`/api/v1/ar/refunds/${r.id}/review`, { decision: "approve", reason: needReason() }), "Decision recorded.", refunds.reload)],
          ["Reject", "ar:refund:approve", r => r.status === "Pending Approval", r => run(() => post(`/api/v1/ar/refunds/${r.id}/review`, { decision: "reject", reason: needReason() }), "Decision recorded.", refunds.reload)],
          ["Record payout", "ar:refund:record", r => r.status === "Approved", r => run(() => { if (!paymentRef.trim()) throw new Error("Enter the payment reference first."); return post(`/api/v1/ar/refunds/${r.id}/record-payment`, { payment_reference: paymentRef.trim() }); }, "Payout recorded.", async () => { await refunds.reload(); await onChanged?.(); })]]} /></>}
    {on("ar:dispute:read") && <>
      {on("ar:dispute:write") && <section className="panel list-panel"><div className="list-heading"><div><h2>Dispute</h2><p>Records a customer dispute of an invoice. Resolving it never changes a balance; issue a credit note to correct one.</p></div></div>
        <form className="form-grid" aria-label="Dispute" onSubmit={e => submit(e, "/api/v1/ar/disputes", dispute, "Dispute recorded.", () => setDispute({ invoice_id: "", disputed_amount: "", reason: "" }), disputes)}>
          <Field label="Invoice"><RecordSelect rows={invoices?.filter(i => !["Draft", "Void"].includes(i.status))} text={invoiceText(customers)} value={dispute.invoice_id} onChange={value => setDispute(f => ({ ...f, invoice_id: value }))} empty="No issued invoices yet" /></Field>
          <Field label="Disputed amount"><input required inputMode="decimal" value={dispute.disputed_amount} onChange={e => setDispute(f => ({ ...f, disputed_amount: e.target.value }))} /></Field>
          <Field label="Reason"><input required minLength={3} value={dispute.reason} onChange={e => setDispute(f => ({ ...f, reason: e.target.value }))} /></Field>
          <button className="btn btn-primary" disabled={busy}>Record dispute</button></form></section>}
      <RecordTable title="Disputes" description="An open dispute is resolved by someone other than the person who raised it." list={disputes} permissions={permissions} busy={busy}
        columns={[["Invoice", invoiceRef], ["Disputed", r => `${r.disputed_amount} ${r.currency}`], ["Reason", r => r.reason], ["Status", r => r.status], ["Raised by", r => r.created_by]]}
        actions={[["Uphold", "ar:dispute:resolve", r => r.status === "Open", r => run(() => post(`/api/v1/ar/disputes/${r.id}/resolve`, { outcome: "Upheld", note: needReason() }), "Dispute resolved.", disputes.reload)],
          ["Reject", "ar:dispute:resolve", r => r.status === "Open", r => run(() => post(`/api/v1/ar/disputes/${r.id}/resolve`, { outcome: "Rejected", note: needReason() }), "Dispute resolved.", disputes.reload)],
          ["Withdraw", "ar:dispute:write", r => r.status === "Open", r => run(() => post(`/api/v1/ar/disputes/${r.id}/withdraw`), "Dispute withdrawn.", disputes.reload)]]} /></>}
  </div>;
}

/* ------------------------------------------------------------------ Attendance */
export function AttendancePanel({ api, claims, connected }) {
  const permissions = permissionsOf(claims);
  const { error, notice, busy, run } = useActions();
  const [reason, setReason] = useState("");
  const [correction, setCorrection] = useState({ work_date: today(), clock_in: "09:00", clock_out: "17:00", reason: "" });
  const range = `date_from=${plusDays(-30)}&date_to=${today()}`;
  const canRecords = connected && permissions.includes("attendance:record:read");
  const records = useList(api, `/api/v1/attendance/records?${range}`, canRecords);
  const [summaryRange, setSummaryRange] = useState({ date_from: plusDays(-30), date_to: today() });
  const [summary, setSummary] = useState({ data: null, error: "" });
  const loadSummary = async event => {
    event?.preventDefault();
    setSummary({ data: null, error: "" });
    try { setSummary({ data: await api(`/api/v1/attendance/summary?date_from=${summaryRange.date_from}&date_to=${summaryRange.date_to}`), error: "" }); }
    catch (e) { setSummary({ data: null, error: e.message || "Could not load the summary." }); }
  };
  const corrections = useList(api, "/api/v1/attendance/corrections", connected && permissions.includes("attendance:correction:read"));
  const shifts = useList(api, "/api/v1/attendance/shifts", connected && permissions.includes("attendance:shift:read"));
  const canRoster = connected && permissions.includes("attendance:roster:read");
  const roster = useList(api, `/api/v1/attendance/roster?date_from=${today()}&date_to=${plusDays(30)}`, canRoster);
  const canHolidays = connected && permissions.includes("attendance:holiday:read");
  const holidays = useList(api, `/api/v1/attendance/holidays?year=${new Date().getFullYear()}`, canHolidays);
  const employees = useOptions(api, "/api/v1/hr/employees", connected && permissions.includes("hr:employee:read"));
  const person = r => nameOf(employees, r.employee_id, employeeName);
  const [shift, setShift] = useState({ code: "", name: "", start_time: "09:00", end_time: "18:00", break_minutes: "60", work_arrangement: "On-site" });
  const addShift = event => {
    event.preventDefault();
    run(() => api("/api/v1/attendance/shifts", { method: "POST", body: JSON.stringify({ ...shift, break_minutes: Number(shift.break_minutes || 0) }) }), "Shift added.",
      async () => { setShift(s => ({ ...s, code: "", name: "" })); await shifts.reload(); });
  };
  const [assign, setAssign] = useState({ employee_id: "", shift_id: "", work_date: today() });
  const [holiday, setHoliday] = useState({ holiday_date: today(), name: "", optional: false });
  const sendJson = (method, path, body) => api(path, { method, body: JSON.stringify(body) });
  const assignRoster = event => { event.preventDefault(); run(() => sendJson("PUT", "/api/v1/attendance/roster", assign), "Roster assignment saved.", roster.reload); };
  const addHoliday = event => { event.preventDefault(); run(() => sendJson("POST", "/api/v1/attendance/holidays", holiday), "Holiday added.", async () => { setHoliday(h => ({ ...h, name: "" })); await holidays.reload(); }); };
  const post = (path, body) => api(path, { method: "POST", body: body ? JSON.stringify(body) : undefined });
  const reloadAll = async () => { await Promise.all([records.reload(), corrections.reload()]); };
  const decide = (base, decision) => row => run(() => { if (reason.trim().length < 3) throw new Error("Enter a reason first."); return post(`${base}/${row.id}/${base.endsWith("records") ? "overtime-review" : "review"}`, { decision, reason: reason.trim() }); }, "Decision recorded.", reloadAll);
  const requestCorrection = event => {
    event.preventDefault();
    const at = time => new Date(`${correction.work_date}T${time}:00`).toISOString();
    run(() => post("/api/v1/attendance/corrections", { work_date: correction.work_date, requested_clock_in: at(correction.clock_in), requested_clock_out: at(correction.clock_out), reason: correction.reason }), "Correction submitted for independent review.", reloadAll);
  };
  const canPolicy = connected && permissions.includes("attendance:policy:read");
  const [policy, setPolicy] = useState(null);
  const [threshold, setThreshold] = useState("");
  const loadPolicy = useCallback(async () => { if (canPolicy) { try { setPolicy(await api("/api/v1/attendance/policy")); } catch { setPolicy(null); } } }, [api, canPolicy]);
  useEffect(() => { loadPolicy(); }, [loadPolicy]);
  const savePolicy = event => { event.preventDefault(); run(() => api("/api/v1/attendance/policy", { method: "PUT", body: JSON.stringify({ overtime_threshold_minutes: threshold === "" ? null : Number(threshold) }) }), "Policy saved as Pending Approval. It is not applied until someone else approves it.", loadPolicy); };
  if (!connected) return null;
  if (!canRecords && !canPolicy && !canRoster && !canHolidays && !permissions.includes("attendance:clock") && !permissions.includes("attendance:shift:read")) return null;
  return <div className="admin-workspace"><Messages error={error} notice={notice} />
    {canPolicy && <section className="panel list-panel"><div className="list-heading"><div><h2>Attendance policy</h2><p>The overtime threshold is an owner value. Overtime is not computed until a policy is approved by someone other than its maker. The company time zone is set on the organization profile; clock-in is refused until it is set.</p></div></div>
      <div className="data-line"><span>Status</span><b>{policy?.status ?? "-"}</b></div>
      <div className="data-line"><span>Overtime threshold (minutes)</span><b>{policy?.overtime_threshold_minutes ?? "Policy not configured"}</b></div>
      {permissions.includes("attendance:policy:write") && <form className="form-grid" onSubmit={savePolicy}><Field label="Overtime threshold in worked minutes per day (blank = none)"><input inputMode="numeric" value={threshold} onChange={e => setThreshold(e.target.value)} /></Field><button className="btn btn-primary" disabled={busy}>Save policy</button></form>}
      {permissions.includes("attendance:policy:approve") && policy?.status === "Pending Approval" && <div className="form-actions"><button className="btn btn-quiet" disabled={busy} onClick={() => run(() => api("/api/v1/attendance/policy/approve", { method: "POST" }), "Policy approved.", loadPolicy)}>Approve policy</button></div>}</section>}
    {permissions.includes("attendance:clock") && <section className="panel list-panel"><div className="list-heading"><div><h2>Clock</h2><p>Records your own attendance. Your identity must be linked to an employee record.</p></div></div>
      <div className="form-actions"><button className="btn btn-primary" disabled={busy} onClick={() => run(() => post("/api/v1/attendance/clock-in"), "Clocked in.", reloadAll)}>Clock in</button>
        <button className="btn btn-quiet" disabled={busy} onClick={() => run(() => post("/api/v1/attendance/clock-out"), "Clocked out.", reloadAll)}>Clock out</button></div></section>}
    <ReasonField value={reason} onChange={setReason} />
    {canRecords && <RecordTable title="Attendance records (last 30 days)" description="Overtime is computed only when an owner-approved attendance policy exists." list={records} permissions={permissions} busy={busy}
      columns={[["Date", r => r.work_date], ["Employee", person], ["In", r => r.clock_in], ["Out", r => r.clock_out], ["Worked (min)", r => r.worked_minutes], ["Overtime (min)", r => r.overtime_minutes], ["Overtime status", r => r.overtime_status]]}
      actions={[["Approve overtime", "attendance:overtime:review", r => r.overtime_status === "Pending", decide("/api/v1/attendance/records", "approve")], ["Reject overtime", "attendance:overtime:review", r => r.overtime_status === "Pending", decide("/api/v1/attendance/records", "reject")]]} />}
    {canRecords && <section className="panel list-panel"><div className="list-heading"><div><h2>Attendance summary</h2><p>Per employee worked minutes, rostered days, days without attendance (approved leave and holidays excluded) and overtime. Ranges up to 92 days.</p></div></div>
      <form className="form-grid" onSubmit={loadSummary}>
        <Field label="From"><input required type="date" value={summaryRange.date_from} onChange={e => setSummaryRange(r => ({ ...r, date_from: e.target.value }))} /></Field>
        <Field label="To"><input required type="date" value={summaryRange.date_to} onChange={e => setSummaryRange(r => ({ ...r, date_to: e.target.value }))} /></Field>
        <button className="btn btn-primary">Show summary</button></form>
      {summary.error && <div className="notice" role="alert">{summary.error}</div>}
      {summary.data && <><small className="field-help">Overtime policy: {summary.data.overtime_policy || "not configured"}. {summary.data.organization_timezone_configured ? "" : "Organization time zone is not configured, so days without attendance are not judged."}</small>
        {!summary.data.employees.length ? <div className="admin-empty"><b>No attendance or roster data</b><span>Nothing in this range.</span></div>
          : <div className="table-wrap"><table><thead><tr><th>Employee</th><th>Worked (min)</th><th>Rostered days</th><th>Days without attendance</th><th>Open records</th><th>Overtime pending (min)</th><th>Overtime approved (min)</th></tr></thead>
            <tbody>{summary.data.employees.map(e => <tr key={e.employee_id}><td>{person(e)}</td><td>{e.worked_minutes}</td><td>{e.rostered_days}</td><td>{e.days_without_attendance}</td><td>{e.open_records}</td><td>{e.overtime_pending_minutes}</td><td>{e.overtime_approved_minutes}</td></tr>)}</tbody></table></div>}</>}</section>}
    {permissions.includes("attendance:correction:request") && <section className="panel list-panel"><div className="list-heading"><div><h2>Request a correction</h2><p>Missed or wrong clock times need an independent reviewer.</p></div></div>
      <FormFold><form className="form-grid" aria-label="Request a correction" onSubmit={requestCorrection}>
        <Field label="Work date"><input required type="date" value={correction.work_date} onChange={e => setCorrection(c => ({ ...c, work_date: e.target.value }))} /></Field>
        <Field label="Clock in"><input required type="time" value={correction.clock_in} onChange={e => setCorrection(c => ({ ...c, clock_in: e.target.value }))} /></Field>
        <Field label="Clock out"><input required type="time" value={correction.clock_out} onChange={e => setCorrection(c => ({ ...c, clock_out: e.target.value }))} /></Field>
        <Field label="Reason"><input required minLength={5} value={correction.reason} onChange={e => setCorrection(c => ({ ...c, reason: e.target.value }))} /></Field>
        <button className="btn btn-primary" disabled={busy}>Submit correction</button></form></FormFold></section>}
    {permissions.includes("attendance:correction:read") && <RecordTable title="Corrections" description="Requests awaiting or past review." list={corrections} permissions={permissions} busy={busy}
      columns={[["Date", r => r.work_date], ["Employee", person], ["Requested in", r => r.requested_clock_in], ["Requested out", r => r.requested_clock_out], ["Reason", r => r.reason], ["Status", r => r.status]]}
      actions={[["Approve", "attendance:correction:review", r => r.status === "Pending", decide("/api/v1/attendance/corrections", "approve")], ["Reject", "attendance:correction:review", r => r.status === "Pending", decide("/api/v1/attendance/corrections", "reject")]]} />}
    {permissions.includes("attendance:shift:write") && <section className="panel list-panel"><div className="list-heading"><div><h2>Add a shift</h2><p>Define working hours, then assign people to the shift in the roster.</p></div></div>
      <FormFold><form className="form-grid" onSubmit={addShift} aria-label="Add a shift">
        <Field label="Shift code"><input required maxLength={40} pattern="[A-Za-z0-9_.\-]+" title="Letters, digits, dot, dash or underscore" value={shift.code} onChange={e => setShift(s => ({ ...s, code: e.target.value }))} /></Field>
        <Field label="Shift name"><input required minLength={2} maxLength={120} value={shift.name} onChange={e => setShift(s => ({ ...s, name: e.target.value }))} /></Field>
        <Field label="Starts"><input required type="time" value={shift.start_time} onChange={e => setShift(s => ({ ...s, start_time: e.target.value }))} /></Field>
        <Field label="Ends"><input required type="time" value={shift.end_time} onChange={e => setShift(s => ({ ...s, end_time: e.target.value }))} /></Field>
        <Field label="Break (minutes)"><input required type="number" min="0" max="480" value={shift.break_minutes} onChange={e => setShift(s => ({ ...s, break_minutes: e.target.value }))} /></Field>
        <Field label="Work arrangement"><select value={shift.work_arrangement} onChange={e => setShift(s => ({ ...s, work_arrangement: e.target.value }))}>{["On-site", "Remote", "Field", "Hybrid"].map(v => <option key={v}>{v}</option>)}</select></Field>
        <button className="btn btn-primary" disabled={busy}>Add shift</button></form></FormFold></section>}
    {permissions.includes("attendance:shift:read") && <RecordTable title="Shifts" description="Shift definitions used by the roster." list={shifts} permissions={permissions} busy={busy}
      columns={[["Code", r => r.code], ["Name", r => r.name], ["Start", r => r.start_time], ["End", r => r.end_time], ["Break (min)", r => r.break_minutes], ["Arrangement", r => r.work_arrangement], ["Status", r => r.status]]} />}
    {permissions.includes("attendance:roster:write") && <section className="panel list-panel"><div className="list-heading"><div><h2>Assign a shift</h2><p>One shift per employee per day. Refused for approved leave and non-optional holidays.</p></div></div>
      <FormFold><form className="form-grid" aria-label="Assign a shift" onSubmit={assignRoster}>
        <Field label="Employee"><RecordSelect rows={employees} text={employeeName} value={assign.employee_id} onChange={value => setAssign(a => ({ ...a, employee_id: value }))} empty="No employees yet" /></Field>
        <Field label="Shift"><RecordSelect rows={permissions.includes("attendance:shift:read") && !shifts.error && shifts.rows} text={s => s.name || s.code || s.id} value={assign.shift_id} onChange={value => setAssign(a => ({ ...a, shift_id: value }))} empty="No shifts yet" /></Field>
        <Field label="Work date"><input required type="date" value={assign.work_date} onChange={e => setAssign(a => ({ ...a, work_date: e.target.value }))} /></Field>
        <button className="btn btn-primary" disabled={busy}>Assign</button></form></FormFold></section>}
    {canRoster && <RecordTable title="Roster (next 30 days)" description="Published shift assignments." list={roster} permissions={permissions} busy={busy}
      columns={[["Date", r => r.work_date], ["Employee", person], ["Shift", r => nameOf(shifts.rows, r.shift_id, s => s.name || s.code || s.id)]]}
      actions={[["Remove", "attendance:roster:write", () => true, r => run(() => api(`/api/v1/attendance/roster/${r.id}`, { method: "DELETE" }), "Assignment removed.", roster.reload)]]} />}
    {permissions.includes("attendance:holiday:write") && <section className="panel list-panel"><div className="list-heading"><div><h2>Add a holiday</h2><p>Non-optional holidays block roster assignments.</p></div></div>
      <FormFold><form className="form-grid" aria-label="Add a holiday" onSubmit={addHoliday}>
        <Field label="Date"><input required type="date" value={holiday.holiday_date} onChange={e => setHoliday(h => ({ ...h, holiday_date: e.target.value }))} /></Field>
        <Field label="Name"><input required minLength={2} value={holiday.name} onChange={e => setHoliday(h => ({ ...h, name: e.target.value }))} /></Field>
        <Field label="Optional holiday"><input type="checkbox" checked={holiday.optional} onChange={e => setHoliday(h => ({ ...h, optional: e.target.checked }))} /></Field>
        <button className="btn btn-primary" disabled={busy}>Add holiday</button></form></FormFold></section>}
    {canHolidays && <RecordTable title="Holidays (this year)" description="Holiday calendar." list={holidays} permissions={permissions} busy={busy}
      columns={[["Date", r => r.holiday_date], ["Name", r => r.name], ["Optional", r => (r.optional ? "Yes" : "No")]]}
      actions={[["Delete", "attendance:holiday:write", () => true, r => run(() => api(`/api/v1/attendance/holidays/${r.id}`, { method: "DELETE" }), "Holiday deleted.", holidays.reload)]]} />}
  </div>;
}

/* ------------------------------------------------------------------ Service delivery */
const BLANK_SERVICE = { code: "", name: "", description: "", service_tier: "" };
const BLANK_ENGAGEMENT = { code: "", title: "", customer_id: "", service_id: "", sow_reference: "", start_date: today(), end_date: "", currency: "", budget_amount: "" };
export function DeliveryPanel({ api, claims, connected, view = "engagements" }) {
  const permissions = permissionsOf(claims);
  const { error, notice, busy, run } = useActions();
  const [text, setText] = useState("");
  const [order, setOrder] = useState({ title: "", priority: "Normal" });
  const readPerm = { engagements: "delivery:engagement:read", services: "delivery:service:read", workorders: "delivery:workorder:read" }[view];
  const path = { engagements: "/api/v1/delivery/engagements", services: "/api/v1/delivery/services", workorders: "/api/v1/delivery/work-orders" }[view];
  const list = useList(api, path, connected && permissions.includes(readPerm));
  const [detail, setDetail] = useState(null);
  const post = (p, body) => api(p, { method: "POST", body: body ? JSON.stringify(body) : undefined });
  const needText = fn => row => run(() => { if (text.trim().length < 3) throw new Error("Enter the evidence, reason or reference first."); return fn(row); }, "Saved.", async () => { await list.reload(); if (detail) setDetail(await api(`/api/v1/delivery/engagements/${detail.id}`)); });
  const open = row => run(async () => setDetail(await api(`/api/v1/delivery/engagements/${row.id}`)), "Engagement loaded.");
  const [service, setService] = useState(BLANK_SERVICE);
  const [engagement, setEngagement] = useState(BLANK_ENGAGEMENT);
  const mayEngage = connected && view === "engagements" && permissions.includes("delivery:engagement:write");
  const customers = useOptions(api, "/api/v1/ar/customers", mayEngage && permissions.includes("ar:customer:read"));
  const services = useOptions(api, "/api/v1/delivery/services", mayEngage && permissions.includes("delivery:service:read"));
  const filled = values => Object.fromEntries(Object.entries(values).map(([key, value]) => [key, value.trim() || null]));
  const createService = event => { event.preventDefault(); run(() => post("/api/v1/delivery/services", filled(service)), "Service saved as Draft. Someone else approves it.", async () => { setService(BLANK_SERVICE); await list.reload(); }); };
  const createEngagement = event => { event.preventDefault(); run(() => post("/api/v1/delivery/engagements", filled(engagement)), "Client engagement saved as Draft.", async () => { setEngagement(BLANK_ENGAGEMENT); await list.reload(); }); };
  const createOrder = event => { event.preventDefault(); run(() => post("/api/v1/delivery/work-orders", order), "Work order created.", async () => { setOrder({ title: "", priority: "Normal" }); await list.reload(); }); };
  if (!connected || !permissions.includes(readPerm)) return null;
  return <div className="admin-workspace"><Messages error={error} notice={notice} />
    <Field label="Evidence, reason or client acceptance reference for the next action"><input value={text} onChange={e => setText(e.target.value)} /></Field>
    {view === "services" && permissions.includes("delivery:service:write") && <section className="panel list-panel"><div className="list-heading"><div><h2>New service</h2><p>Saved as Draft. It can be used in engagements after someone else approves it.</p></div></div>
      <form className="form-grid" aria-label="New service" onSubmit={createService}>
        <Field label="Code"><input required maxLength={60} value={service.code} onChange={e => setService(s => ({ ...s, code: e.target.value }))} /></Field>
        <Field label="Name"><input required minLength={2} maxLength={160} value={service.name} onChange={e => setService(s => ({ ...s, name: e.target.value }))} /></Field>
        <Field label="Tier (optional)"><input maxLength={60} value={service.service_tier} onChange={e => setService(s => ({ ...s, service_tier: e.target.value }))} /></Field>
        <Field label="Description (optional)"><input value={service.description} onChange={e => setService(s => ({ ...s, description: e.target.value }))} /></Field>
        <button className="btn btn-primary" disabled={busy}>Create service</button></form></section>}
    {mayEngage && <section className="panel list-panel"><div className="list-heading"><div><h2>New client engagement</h2><p>Agreed work for an active customer. Projects are created under an engagement.</p></div></div>
      <form className="form-grid" aria-label="New client engagement" onSubmit={createEngagement}>
        <Field label="Code"><input required maxLength={60} value={engagement.code} onChange={e => setEngagement(s => ({ ...s, code: e.target.value }))} /></Field>
        <Field label="Title"><input required minLength={3} maxLength={200} value={engagement.title} onChange={e => setEngagement(s => ({ ...s, title: e.target.value }))} /></Field>
        <Field label="Customer"><RecordSelect rows={customers?.filter(c => c.status === "Active")} text={c => c.legal_name || c.id} value={engagement.customer_id} onChange={value => setEngagement(s => ({ ...s, customer_id: value }))} empty="No active customers yet" /></Field>
        <Field label="Service (optional)"><RecordSelect rows={services?.filter(x => x.status === "Active")} text={x => `${x.name} (${x.code})`} value={engagement.service_id} onChange={value => setEngagement(s => ({ ...s, service_id: value }))} required={false} empty="No approved services yet" /></Field>
        <Field label="Statement of work reference (optional)"><input maxLength={160} value={engagement.sow_reference} onChange={e => setEngagement(s => ({ ...s, sow_reference: e.target.value }))} /></Field>
        <Field label="Start date"><input required type="date" value={engagement.start_date} onChange={e => setEngagement(s => ({ ...s, start_date: e.target.value }))} /></Field>
        <Field label="End date (optional)"><input type="date" min={engagement.start_date} value={engagement.end_date} onChange={e => setEngagement(s => ({ ...s, end_date: e.target.value }))} /></Field>
        <Field label="Currency (optional)"><input pattern="[A-Za-z]{3}" maxLength={3} value={engagement.currency} onChange={e => setEngagement(s => ({ ...s, currency: e.target.value }))} /></Field>
        <Field label="Budget (optional)"><input inputMode="decimal" pattern="[0-9]+(\.[0-9]{1,2})?" value={engagement.budget_amount} onChange={e => setEngagement(s => ({ ...s, budget_amount: e.target.value }))} /></Field>
        <button className="btn btn-primary" disabled={busy}>Create engagement</button></form></section>}
    {view === "services" && <RecordTable title="Service catalogue" description="Services are approved by someone other than their maker before they can be used in engagements." list={list} permissions={permissions} busy={busy}
      columns={[["Code", r => r.code], ["Name", r => r.name], ["Tier", r => r.service_tier], ["Status", r => r.status]]}
      actions={[["Approve", "delivery:service:approve", r => r.status === "Draft", needText(r => post(`/api/v1/delivery/services/${r.id}/review`, { decision: "approve", reason: text.trim() }))],
        ["Reject", "delivery:service:approve", r => r.status === "Draft", needText(r => post(`/api/v1/delivery/services/${r.id}/review`, { decision: "reject", reason: text.trim() }))],
        ["Retire", "delivery:service:write", r => r.status === "Active", r => run(() => post(`/api/v1/delivery/services/${r.id}/retire`), "Service retired.", list.reload)]]} />}
    {view === "engagements" && <><RecordTable title="Client engagements" description="Statements of work with milestones, delivery evidence and independently recorded client acceptance." list={list} permissions={permissions} busy={busy}
      columns={[["Code", r => r.code], ["Title", r => r.title], ["SOW", r => r.sow_reference], ["Start", r => r.start_date], ["Status", r => r.status]]}
      actions={[["Open", "delivery:engagement:read", () => true, open],
        ["Activate", "delivery:engagement:manage", r => r.status === "Draft", needText(r => post(`/api/v1/delivery/engagements/${r.id}/status`, { status: "Active", reason: text.trim() }))],
        ["Complete", "delivery:engagement:manage", r => r.status === "Active", needText(r => post(`/api/v1/delivery/engagements/${r.id}/status`, { status: "Completed", reason: text.trim() }))],
        ["Cancel", "delivery:engagement:manage", r => ["Draft", "Active", "On Hold"].includes(r.status), needText(r => post(`/api/v1/delivery/engagements/${r.id}/status`, { status: "Cancelled", reason: text.trim() }))]]} />
      {detail && <section className="panel list-panel"><div className="list-heading"><div><h2>{detail.title}</h2><p>{detail.progress.accepted} of {detail.progress.milestones} milestones accepted - {detail.progress.overdue} overdue - billable accepted and not invoiced: {detail.progress.billable_accepted_not_invoiced}</p></div></div>
        <div className="table-wrap"><table><thead><tr><th>Milestone</th><th>Due</th><th>Billable</th><th>Status</th><th>Actions</th></tr></thead><tbody>{detail.milestones.map(m => <tr key={m.id}><td>{m.title}</td><td>{m.due_date}</td><td>{cell(m.billable_amount)}</td><td>{m.status}</td>
          <td>{permissions.includes("delivery:milestone:deliver") && ["Planned", "In Progress", "Rejected"].includes(m.status) && <button className="btn btn-quiet" disabled={busy} onClick={() => needText(r => post(`/api/v1/delivery/milestones/${r.id}/deliver`, { evidence: text.trim() }))(m)}>Mark delivered</button>}
            {permissions.includes("delivery:milestone:accept") && m.status === "Delivered" && <><button className="btn btn-quiet" disabled={busy} onClick={() => needText(r => post(`/api/v1/delivery/milestones/${r.id}/acceptance`, { decision: "accept", client_acceptance_reference: text.trim() }))(m)}>Record acceptance</button>
              <button className="btn btn-quiet" disabled={busy} onClick={() => needText(r => post(`/api/v1/delivery/milestones/${r.id}/acceptance`, { decision: "reject", client_acceptance_reference: text.trim() }))(m)}>Record rejection</button></>}
            {permissions.includes("delivery:milestone:bill") && m.status === "Accepted" && m.billable_amount && !m.invoice_id && <button className="btn btn-quiet" disabled={busy} onClick={() => needText(r => post(`/api/v1/delivery/milestones/${r.id}/link-invoice`, { invoice_id: text.trim() }))(m)}>Link invoice (id above)</button>}</td></tr>)}</tbody></table></div></section>}</>}
    {view === "workorders" && <>{permissions.includes("delivery:workorder:write") && <section className="panel list-panel"><div className="list-heading"><div><h2>New work order</h2><p>Created Open, assigned to an active employee, executed, then verified by someone other than the person who completed it.</p></div></div>
      <form className="form-grid" aria-label="New work order" onSubmit={createOrder}><Field label="Title"><input required minLength={3} value={order.title} onChange={e => setOrder(o => ({ ...o, title: e.target.value }))} /></Field>
        <Field label="Priority"><select value={order.priority} onChange={e => setOrder(o => ({ ...o, priority: e.target.value }))}>{["Low", "Normal", "High", "Urgent"].map(p => <option key={p}>{p}</option>)}</select></Field>
        <button className="btn btn-primary" disabled={busy}>Create work order</button></form></section>}
      <RecordTable title="Work orders" description="Queue of operational work orders." list={list} permissions={permissions} busy={busy}
        columns={[["Title", r => r.title], ["Priority", r => r.priority], ["Assignee", r => r.assignee_employee_id], ["Due", r => r.due_date], ["Status", r => r.status]]}
        actions={[["Start", "delivery:workorder:execute", r => r.status === "Assigned", r => run(() => post(`/api/v1/delivery/work-orders/${r.id}/start`), "Work started.", list.reload)],
          ["Complete", "delivery:workorder:execute", r => r.status === "In Progress", needText(r => post(`/api/v1/delivery/work-orders/${r.id}/complete`, { evidence: text.trim() }))],
          ["Verify", "delivery:workorder:verify", r => r.status === "Completed", needText(r => post(`/api/v1/delivery/work-orders/${r.id}/verify`, { decision: "approve", reason: text.trim() }))],
          ["Return", "delivery:workorder:verify", r => r.status === "Completed", needText(r => post(`/api/v1/delivery/work-orders/${r.id}/verify`, { decision: "reject", reason: text.trim() }))],
          ["Cancel", "delivery:workorder:write", r => !["Verified", "Cancelled"].includes(r.status), needText(r => post(`/api/v1/delivery/work-orders/${r.id}/cancel`, { evidence: text.trim() }))]]} /></>}
  </div>;
}

/* ------------------------------------------------------------------ Expense policy rules (owner values, maker-checker) */
export function ExpensePolicyPanel({ api, claims, connected }) {
  const permissions = permissionsOf(claims);
  const { error, notice, busy, run } = useActions();
  const [form, setForm] = useState({ category_code: "", currency: "INR", max_amount: "", receipt_required_above: "", on_violation: "flag" });
  const allowed = connected && permissions.includes("expense:policy:read");
  const [data, setData] = useState({ rules: [], note: "" });
  const [loadError, setLoadError] = useState("");
  const load = useCallback(async () => {
    if (!allowed) return;
    try { setData(await api("/api/v1/workforce-finance/expense-policies")); setLoadError(""); } catch (e) { setLoadError(e.message || "Could not load policy rules."); }
  }, [api, allowed]);
  useEffect(() => { load(); }, [load]);
  const save = event => {
    event.preventDefault();
    const body = { currency: form.currency.toUpperCase(), on_violation: form.on_violation, max_amount: form.max_amount || null, receipt_required_above: form.receipt_required_above || null };
    run(() => api(`/api/v1/workforce-finance/expense-policies/${encodeURIComponent(form.category_code)}`, { method: "PUT", body: JSON.stringify(body) }), "Rule saved as Pending Approval. It is not enforced until someone else approves it.", load);
  };
  if (!allowed) return null;
  return <div className="admin-workspace"><Messages error={error || loadError} notice={notice} />
    {permissions.includes("expense:policy:write") && <section className="panel list-panel"><div className="list-heading"><div><h2>Expense policy rule</h2><p>Limits are owner policy values. Nothing is enforced until a rule is approved by someone other than its maker.</p></div></div>
      <form className="form-grid" onSubmit={save}>
        <Field label="Category code"><input required value={form.category_code} onChange={e => setForm(f => ({ ...f, category_code: e.target.value }))} /></Field>
        <Field label="Currency"><input required maxLength={3} value={form.currency} onChange={e => setForm(f => ({ ...f, currency: e.target.value }))} /></Field>
        <Field label="Maximum amount (optional)"><input inputMode="decimal" value={form.max_amount} onChange={e => setForm(f => ({ ...f, max_amount: e.target.value }))} /></Field>
        <Field label="Receipt required above (optional)"><input inputMode="decimal" value={form.receipt_required_above} onChange={e => setForm(f => ({ ...f, receipt_required_above: e.target.value }))} /></Field>
        <Field label="On violation"><select value={form.on_violation} onChange={e => setForm(f => ({ ...f, on_violation: e.target.value }))}><option value="flag">Flag for the reviewer</option><option value="block">Block submission</option></select></Field>
        <button className="btn btn-primary" disabled={busy}>Save rule</button></form></section>}
    <RecordTable title="Expense policy rules" description={data.note || "Configured rules."} list={{ rows: data.rules.map(r => ({ ...r, id: r.category_code })), loading: false, error: "", reload: load }} permissions={permissions} busy={busy}
      columns={[["Category", r => r.category_code], ["Currency", r => r.currency], ["Maximum", r => r.max_amount], ["Receipt above", r => r.receipt_required_above], ["On violation", r => r.on_violation], ["Status", r => r.status]]}
      actions={[["Approve", "expense:policy:approve", r => r.status === "Pending Approval", r => run(() => api(`/api/v1/workforce-finance/expense-policies/${encodeURIComponent(r.category_code)}/approve`, { method: "POST" }), "Rule approved and now enforced.", load)]]} />
  </div>;
}

/* ------------------------------------------------------------------ Analytics, lineage and freshness (read-only) */
export function AnalyticsPanel({ api, claims, connected }) {
  const permissions = permissionsOf(claims);
  const analytics = connected && permissions.includes("report:analytics:read");
  const lineage = connected && permissions.includes("report:lineage:read");
  const [state, setState] = useState({ capital: null, cycles: null, freshness: null, lineageMap: null, error: "" });
  const [trend, setTrend] = useState({ dataset: "", grain: "month", result: null, error: "" });
  const loadTrend = async event => {
    event.preventDefault();
    setTrend(t => ({ ...t, result: null, error: "" }));
    try { const result = await api(`/api/v1/reports/analytics/trends?dataset=${encodeURIComponent(trend.dataset.trim())}&grain=${trend.grain}`); setTrend(t => ({ ...t, result })); }
    catch (e) { setTrend(t => ({ ...t, error: e.message || "Could not load the trend." })); }
  };
  const load = useCallback(async () => {
    try {
      const [capital, cycles, freshness, lineageMap] = await Promise.all([
        analytics ? api("/api/v1/reports/analytics/working-capital-position") : null,
        analytics ? api("/api/v1/reports/analytics/review-cycle-times") : null,
        lineage ? api("/api/v1/reports/freshness") : null,
        lineage ? api("/api/v1/reports/lineage") : null]);
      setState({ capital, cycles, freshness, lineageMap, error: "" });
    } catch (e) { setState(s => ({ ...s, error: e.message || "Could not load analytics." })); }
  }, [api, analytics, lineage]);
  useEffect(() => { if (analytics || lineage) load(); }, [load, analytics, lineage]);
  if (!analytics && !lineage) return null;
  const { capital, cycles, freshness, lineageMap, error } = state;
  return <div className="admin-workspace"><Messages error={error} />
    {analytics && <section className="panel list-panel"><div className="list-heading"><div><h2>Trends</h2><p>Records created per period for one dataset. Only periods with records appear.</p></div></div>
      <form className="form-grid" onSubmit={loadTrend}>
        <Field label="Dataset"><input required list="trend-datasets" pattern="[a-z_]{3,40}" value={trend.dataset} onChange={e => setTrend(t => ({ ...t, dataset: e.target.value }))} /></Field>
        <datalist id="trend-datasets">{(freshness?.datasets || []).map(d => <option key={d.dataset} value={d.dataset} />)}</datalist>
        <Field label="Grain"><select value={trend.grain} onChange={e => setTrend(t => ({ ...t, grain: e.target.value }))}><option value="month">Month</option><option value="week">Week</option></select></Field>
        <button className="btn btn-primary">Show trend</button></form>
      {trend.error && <div className="notice" role="alert">{trend.error}</div>}
      {trend.result && <div className="table-wrap"><table><thead><tr><th>Period</th><th>Records</th></tr></thead><tbody>{trend.result.series.map(r => <tr key={r.period}><td>{r.period}</td><td>{r.records}</td></tr>)}</tbody></table></div>}</section>}
    {capital && <section className="panel list-panel"><div className="list-heading"><div><h2>Working-capital position</h2><p>Receivables outstanding versus approved unpaid payables, per currency. Derived from records; not a cash balance.</p></div>
      <RefreshButton onClick={load}/></div>
      <div className="table-wrap"><table><thead><tr><th>Currency</th><th>Receivables</th><th>Payables</th><th>Net</th></tr></thead><tbody>{Object.entries(capital.by_currency || {}).map(([c, v]) => <tr key={c}><td>{c}</td><td>{v.receivables_outstanding}</td><td>{v.payables_approved_unpaid}</td><td>{v.net}</td></tr>)}</tbody></table></div></section>}
    {cycles && <section className="panel list-panel"><div className="list-heading"><div><h2>Review cycle times</h2><p>Hours from creation to independent review.</p></div></div>
      <div className="table-wrap"><table><thead><tr><th>Dataset</th><th>Reviewed</th><th>Mean (h)</th><th>Median (h)</th><th>Longest (h)</th></tr></thead><tbody>{Object.entries(cycles.cycle_times || {}).map(([n, v]) => <tr key={n}><td>{n}</td><td>{v.reviewed_records}</td><td>{cell(v.mean_hours)}</td><td>{cell(v.median_hours)}</td><td>{cell(v.longest_hours)}</td></tr>)}</tbody></table></div></section>}
    {freshness && <section className="panel list-panel"><div className="list-heading"><div><h2>Data freshness and lineage</h2><p>{freshness.note}</p></div></div>
      <div className="table-wrap"><table><thead><tr><th>Dataset</th><th>Owner module</th><th>Records</th><th>Newest record</th><th>Age (h)</th></tr></thead><tbody>{(freshness.datasets || []).map(d => <tr key={d.dataset}><td>{d.dataset}</td><td>{d.owner_module}</td><td>{d.record_count}</td><td>{cell(d.newest_record_at)}</td><td>{cell(d.age_hours)}</td></tr>)}</tbody></table></div></section>}
    {lineageMap && <section className="panel list-panel"><div className="list-heading"><div><h2>Report lineage</h2><p>Which datasets each report reads. Datasets you may not read are counted, not named.</p></div></div>
      <div className="table-wrap"><table><thead><tr><th>Report</th><th>Datasets read</th><th>Hidden datasets</th></tr></thead><tbody>{Object.entries(lineageMap.reports || {}).map(([r, v]) => <tr key={r}><td>{r}</td><td>{(v.datasets || []).join(", ") || "-"}</td><td>{v.hidden_dataset_count}</td></tr>)}</tbody></table></div></section>}
  </div>;
}
