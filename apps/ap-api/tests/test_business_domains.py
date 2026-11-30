"""Business workflow and authorization tests: procurement close/three-way match and engagement time summary. All data is TEMPORARY / TEST DATA."""
from datetime import date, timedelta
from decimal import Decimal

from asaa_ap.config import get_settings
from asaa_ap.security import Principal, get_principal

PROC = frozenset({"supplier:read", "supplier:write", "supplier:status", "supplier:verify", "ap:po:write", "ap:po:read", "ap:po:review", "ap:po:issue",
                  "ap:receipt:write", "ap:receipt:read", "ap:invoice:write", "ap:invoice:read", "ap:invoice:match", "ap:invoice:review"})


def act(client, subject, perms, org="org-a"):
    client.app.dependency_overrides[get_principal] = lambda: Principal(subject, org, frozenset(perms))


def active_supplier(client):
    act(client, "buyer", PROC)
    s = client.post("/api/v1/ap/suppliers", json={"legal_name": "TEST DATA Supplies Ltd", "email": "ap@example.test", "category": "Services"}).json()
    client.post(f"/api/v1/ap/suppliers/{s['id']}/status", json={"expected_version": 1, "status": "Pending Verification", "reason": "docs in"})
    r = client.post(f"/api/v1/ap/suppliers/{s['id']}/status", json={"expected_version": 2, "status": "Active", "reason": "verified ok"})
    assert r.status_code == 200, r.text
    return s["id"]


def issued_po(client, supplier_id, qty="10", price="100.00"):
    act(client, "buyer", PROC)
    po = client.post("/api/v1/ap/purchase-orders", json={"supplier_id": supplier_id, "currency": "INR",
                     "lines": [{"description": "TEST DATA item", "quantity": qty, "unit_of_measure": "each", "unit_price": price}]})
    assert po.status_code == 201, po.text
    po = po.json()
    act(client, "approver", PROC)
    assert client.post(f"/api/v1/ap/purchase-orders/{po['id']}/review", json={"decision": "approve", "reason": "within budget"}).status_code == 200
    assert client.post(f"/api/v1/ap/purchase-orders/{po['id']}/issue").status_code == 200
    return po


def test_three_way_match_close_and_blocks(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "ap_match_tolerance_amount", Decimal("0"))
    sup = active_supplier(client)
    po = issued_po(client, sup)
    line = po["lines"][0]["id"]
    act(client, "receiver", PROC)
    r = client.post("/api/v1/ap/goods-receipts", json={"purchase_order_id": po["id"], "received_date": date.today().isoformat(), "lines": [{"po_line_id": line, "quantity": "6"}]})
    assert r.status_code == 201, r.text
    inv = {"supplier_id": sup, "purchase_order_id": po["id"], "invoice_number": "TD-1", "currency": "INR", "invoice_date": date.today().isoformat(),
           "due_date": (date.today() + timedelta(days=30)).isoformat(), "tax_total": "0", "total": "1000.00"}
    act(client, "clerk", PROC)
    over = client.post("/api/v1/ap/supplier-invoices", json=inv).json()
    m = client.post(f"/api/v1/ap/supplier-invoices/{over['id']}/match").json()
    assert m["status"] == "Exception" and "invoice_exceeds_received_value" in m["match_result"]["exceptions"]
    ok = client.post("/api/v1/ap/supplier-invoices", json={**inv, "invoice_number": "TD-2", "total": "600.00"}).json()
    assert client.post(f"/api/v1/ap/supplier-invoices/{ok['id']}/match").json()["status"] == "Matched"
    act(client, "approver", PROC)
    closed = client.post(f"/api/v1/ap/purchase-orders/{po['id']}/close", json={"reason": "supplier cannot deliver the rest"})
    assert closed.status_code == 200 and closed.json()["status"] == "Closed"
    assert client.post(f"/api/v1/ap/purchase-orders/{po['id']}/close", json={"reason": "again please"}).status_code == 409
    act(client, "receiver", PROC)
    again = client.post("/api/v1/ap/goods-receipts", json={"purchase_order_id": po["id"], "received_date": date.today().isoformat(), "lines": [{"po_line_id": line, "quantity": "1"}]})
    assert again.status_code == 409
    act(client, "auditor", {"audit:read"})
    assert "purchase_order.closed" in [e["action"] for e in client.get("/api/v1/ap/audit-events").json()]


def test_close_requires_permission_and_tenant_boundary(client):
    sup = active_supplier(client)
    po = issued_po(client, sup)
    act(client, "nobody", {"ap:po:read"})
    assert client.post(f"/api/v1/ap/purchase-orders/{po['id']}/close", json={"reason": "no right"}).status_code == 403
    act(client, "other-tenant", PROC, org="org-b")
    assert client.post(f"/api/v1/ap/purchase-orders/{po['id']}/close", json={"reason": "wrong tenant"}).status_code == 404


def test_close_requires_issued_po(client):
    sup = active_supplier(client)
    act(client, "buyer", PROC)
    po = client.post("/api/v1/ap/purchase-orders", json={"supplier_id": sup, "currency": "INR",
                     "lines": [{"description": "TEST DATA item", "quantity": "1", "unit_of_measure": "each", "unit_price": "5.00"}]}).json()
    assert client.post(f"/api/v1/ap/purchase-orders/{po['id']}/close", json={"reason": "not yet issued"}).status_code == 409


DLV = {"delivery:engagement:read", "delivery:engagement:write", "delivery:engagement:manage", "ar:customer:write", "ar:customer:read", "tms:timesheet:read:all",
       "tms:timesheet:write", "tms:timesheet:submit", "tms:timesheet:review", "tms:timesheet:read"}


def test_engagement_time_summary_counts_only_approved_and_is_guarded(client):
    act(client, "pm", DLV)
    cust = client.post("/api/v1/ar/customers", json={"legal_name": "TEST DATA Client", "email": "c@example.test", "customer_code": "TD-C"}).json()
    eng = client.post("/api/v1/delivery/engagements", json={"code": "ENG-TD", "title": "TEST DATA engagement", "customer_id": cust["id"],
                      "start_date": date.today().isoformat()})
    assert eng.status_code == 201, eng.text
    eid = eng.json()["id"]
    d = date.today().isoformat()
    ts = client.post("/api/v1/workforce-finance/timesheets", json={"period_start": d, "period_end": d, "entries": [
        {"work_date": d, "project_reference": "ENG-TD", "task_reference": "a", "description": "billable work", "hours": "5", "billable": True},
        {"work_date": d, "project_reference": "ENG-TD", "task_reference": "b", "description": "internal work", "hours": "2", "billable": False},
        {"work_date": d, "project_reference": "OTHER", "task_reference": "c", "description": "elsewhere", "hours": "1", "billable": True}]})
    assert ts.status_code == 201, ts.text
    ts = ts.json()
    s = client.get(f"/api/v1/delivery/engagements/{eid}/time-summary").json()
    assert float(s["approved_hours"]) == 0 and float(s["hours_by_timesheet_status"]["Draft"]) == 7
    sub = client.post(f"/api/v1/workforce-finance/timesheets/{ts['id']}/submit", json={"reason": "submitting", "expected_version": ts["version"]}).json()
    act(client, "manager", DLV)
    rv = client.post(f"/api/v1/workforce-finance/timesheets/{ts['id']}/review", json={"decision": "approve", "reason": "looks right", "expected_version": sub["version"]})
    assert rv.status_code == 200, rv.text
    s = client.get(f"/api/v1/delivery/engagements/{eid}/time-summary").json()
    assert float(s["approved_hours"]) == 7 and float(s["approved_billable_hours"]) == 5
    act(client, "viewer", {"delivery:engagement:read"})
    assert client.get(f"/api/v1/delivery/engagements/{eid}/time-summary").status_code == 403
    act(client, "x", DLV, org="org-b")
    assert client.get(f"/api/v1/delivery/engagements/{eid}/time-summary").status_code == 404
