"""Business acceptance scenarios, end to end across modules. All data is TEMPORARY / TEST DATA; banking runs against the dummy provider only."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from asaa_ap.config import get_settings
from asaa_ap.security import Principal, get_principal
from asaa_banking.api import get_banking_provider
from asaa_banking.provider import DummyBankingProvider

TODAY = date.today()
D = TODAY.isoformat()


def act(client, subject, perms, org="org-a"):
    client.app.dependency_overrides[get_principal] = lambda: Principal(subject, org, frozenset(perms))


# ---- hire to pay ---------------------------------------------------------------------------------------------------------

HR = {"hr:employee:read", "hr:employee:write", "hr:employment:write", "onboarding:read", "onboarding:template:write", "onboarding:assignment:write",
      "onboarding:task:update", "payroll:period:write", "payroll:run:write", "payroll:entry:write", "payroll:run:submit", "payroll:read"}


def test_hire_to_pay(client):
    act(client, "hr-officer", HR)
    emp = client.post("/api/v1/hr/employees", json={"employee_code": "TD-E1", "first_name": "Test", "last_name": "Hire", "work_email": "hire@example.invalid",
                                                    "employment_type": "Employee", "hire_date": D})
    assert emp.status_code == 201, emp.text
    emp = emp.json()
    assert client.post(f"/api/v1/hr/employees/{emp['id']}/employment-records", json={"position_title": "Analyst", "employment_type": "Employee", "status": "Active",
                                                                                      "effective_from": D, "reason": "Initial appointment"}).status_code == 201
    tpl = client.post("/api/v1/onboarding/templates", json={"template_code": "TD-ONB", "name": "TEST DATA onboarding",
                                                            "tasks": [{"title": "Sign documents", "owner_role": "HR", "required": True, "sequence": 1}]}).json()
    assert client.post("/api/v1/onboarding/assignments", json={"employee_id": emp["id"], "template_id": tpl["id"], "target_date": (TODAY + timedelta(days=7)).isoformat()}).status_code == 201
    assignment = client.get("/api/v1/onboarding/assignments").json()[0]
    for t in assignment["tasks"]:
        assert client.patch(f"/api/v1/onboarding/tasks/{t['id']}", json={"status": "Completed", "evidence_reference": "evidence://td"}).status_code == 200
    assert client.get("/api/v1/onboarding/assignments").json()[0]["status"] == "Completed"

    # timesheet: employee submits, a different person approves
    TS = {"tms:timesheet:write", "tms:timesheet:read", "tms:timesheet:submit", "tms:timesheet:review"}
    act(client, "emp-subject", TS)
    ts = client.post("/api/v1/workforce-finance/timesheets", json={"period_start": D, "period_end": D, "entries": [
        {"work_date": D, "project_reference": "INTERNAL", "task_reference": "a", "description": "work", "hours": "8", "billable": False}]}).json()
    sub = client.post(f"/api/v1/workforce-finance/timesheets/{ts['id']}/submit", json={"reason": "submitting", "expected_version": ts["version"]}).json()
    assert client.post(f"/api/v1/workforce-finance/timesheets/{ts['id']}/review", json={"decision": "approve", "reason": "self", "expected_version": sub["version"]}).status_code == 403
    act(client, "line-manager", TS)
    assert client.post(f"/api/v1/workforce-finance/timesheets/{ts['id']}/review", json={"decision": "approve", "reason": "hours verified", "expected_version": sub["version"]}).json()["status"] == "Approved"

    # payroll run referencing the approved timesheet (via a subject link), submitted and independently approved
    from asaa_identity.models import IdentitySubjectLink
    from tests.integration_support import db_of
    db = db_of(client)
    db.add(IdentitySubjectLink(organization_id="org-a", employee_id=emp["id"], subject="emp-subject", created_by="x"))
    db.commit()
    act(client, "payroll-clerk", HR)
    period = client.post("/api/v1/payroll/periods", json={"period_code": "TD-P1", "start_date": TODAY.replace(day=1).isoformat(), "end_date": (TODAY.replace(day=1) + timedelta(days=31)).replace(day=1).isoformat()})
    if period.status_code != 201:  # period must hold the work date; use a wide one
        pytest.fail(period.text)
    run = client.post("/api/v1/payroll/runs", json={"period_id": period.json()["id"], "run_code": "TD-RUN-1", "currency": "INR"}).json()
    entry = client.post(f"/api/v1/payroll/runs/{run['id']}/entries", json={"employee_id": emp["id"], "currency": "INR", "gross_amount": "50000.00", "deduction_total": "5000.00",
                                                                           "net_amount": "45000.00", "source_references": [{"type": "timesheet", "id": ts["id"]}]})
    assert entry.status_code == 201, entry.text
    assert client.post(f"/api/v1/payroll/runs/{run['id']}/submit", json={"review_note": "ready for review"}).json()["status"] == "In Review"
    assert client.post(f"/api/v1/payroll/runs/{run['id']}/decision", json={"decision": "Approved"}).status_code == 403
    act(client, "payroll-approver", {"payroll:run:approve", "payroll:run:close", "payroll:read"})
    assert client.post(f"/api/v1/payroll/runs/{run['id']}/decision", json={"decision": "Approved", "approval_note": "totals reviewed"}).json()["status"] == "Approved"
    assert client.post(f"/api/v1/payroll/runs/{run['id']}/close").json()["status"] == "Closed"


# ---- procure to pay ------------------------------------------------------------------------------------------------------

PROC = frozenset({"supplier:read", "supplier:write", "supplier:status", "supplier:verify", "ap:po:write", "ap:po:read", "ap:po:review", "ap:po:issue",
                  "ap:receipt:write", "ap:receipt:read", "ap:invoice:write", "ap:invoice:read", "ap:invoice:match", "ap:invoice:review",
                  "procurement:request:write", "procurement:request:read", "procurement:request:read:all", "procurement:request:submit", "procurement:request:review"})
BANK_REQ = {"banking:payment:request", "banking:payment:read"}
BANK_APR = {"banking:payment:approve", "banking:payment:read"}


def test_procure_to_pay_ends_in_dummy_bank_payment_request(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "ap_match_tolerance_amount", Decimal("0"))
    bank = DummyBankingProvider()
    client.app.dependency_overrides[get_banking_provider] = lambda: bank
    act(client, "requester", PROC)
    pr = client.post("/api/v1/ap/purchase-requests", json={"title": "TEST DATA equipment", "purpose": "Acceptance scenario", "needed_by": (TODAY + timedelta(days=30)).isoformat(),
                                                           "currency": "INR", "cost_center": "ADMIN",
                                                           "lines": [{"description": "item", "quantity": "10", "unit_of_measure": "each", "estimated_unit_cost": "100.00"}]}).json()
    sub = client.post(f"/api/v1/ap/purchase-requests/{pr['id']}/submit", json={"expected_version": pr["version"], "reason": "need it"}).json()
    act(client, "pr-approver", PROC)
    assert client.post(f"/api/v1/ap/purchase-requests/{pr['id']}/review", json={"expected_version": sub["version"], "decision": "approve", "reason": "within budget"}).json()["status"] == "Approved"

    act(client, "buyer", PROC)
    sup = client.post("/api/v1/ap/suppliers", json={"legal_name": "TEST DATA Supplier", "email": "s@example.test", "category": "Goods"}).json()
    client.post(f"/api/v1/ap/suppliers/{sup['id']}/status", json={"expected_version": 1, "status": "Pending Verification", "reason": "docs in"})
    assert client.post(f"/api/v1/ap/suppliers/{sup['id']}/status", json={"expected_version": 2, "status": "Active", "reason": "verified ok"}).status_code == 200
    po = client.post("/api/v1/ap/purchase-orders", json={"supplier_id": sup["id"], "currency": "INR", "purchase_request_id": pr["id"],
                                                         "lines": [{"description": "item", "quantity": "10", "unit_of_measure": "each", "unit_price": "100.00"}]})
    assert po.status_code == 201, po.text
    po = po.json()
    act(client, "po-approver", PROC)
    assert client.post(f"/api/v1/ap/purchase-orders/{po['id']}/review", json={"decision": "approve", "reason": "approved ok"}).status_code == 200
    assert client.post(f"/api/v1/ap/purchase-orders/{po['id']}/issue").status_code == 200
    act(client, "receiver", PROC)
    assert client.post("/api/v1/ap/goods-receipts", json={"purchase_order_id": po["id"], "received_date": D, "lines": [{"po_line_id": po["lines"][0]["id"], "quantity": "10"}]}).status_code == 201
    act(client, "ap-clerk", PROC)
    inv = client.post("/api/v1/ap/supplier-invoices", json={"supplier_id": sup["id"], "purchase_order_id": po["id"], "invoice_number": "TD-INV-1", "currency": "INR",
                                                            "invoice_date": D, "due_date": (TODAY + timedelta(days=30)).isoformat(), "tax_total": "0", "total": "1000.00"})
    assert inv.status_code == 201, inv.text
    inv = inv.json()
    assert client.post(f"/api/v1/ap/supplier-invoices/{inv['id']}/match").json()["status"] == "Matched"
    assert client.post(f"/api/v1/ap/supplier-invoices/{inv['id']}/review", json={"decision": "approve", "reason": "self"}).status_code == 403
    act(client, "ap-approver", PROC)
    assert client.post(f"/api/v1/ap/supplier-invoices/{inv['id']}/review", json={"decision": "approve", "reason": "three-way match ok"}).json()["status"] == "Approved"

    act(client, "treasury-clerk", BANK_REQ)
    pay = client.post("/api/v1/banking/payments", json={"idempotency_key": f"inv-{inv['id']}", "source_reference": inv["id"], "beneficiary_ref": sup["id"], "amount": "1000.00", "currency": "INR"})
    assert pay.status_code == 201, pay.text
    pay = pay.json()
    assert pay["status"] == "PendingApproval" and pay["environment"] == "dummy"
    act(client, "treasury-clerk", BANK_REQ | BANK_APR)
    assert client.post(f"/api/v1/banking/payments/{pay['id']}/approve").status_code == 403
    act(client, "treasury-head", BANK_APR)
    done = client.post(f"/api/v1/banking/payments/{pay['id']}/approve").json()
    assert done["status"] == "Submitted" and done["provider_reference"].startswith("DUMMY-") and pay["id"] in bank.submitted


# ---- order to cash -------------------------------------------------------------------------------------------------------

O2C = {"delivery:engagement:read", "delivery:engagement:write", "delivery:engagement:manage", "ar:customer:write", "ar:customer:read", "ar:invoice:read", "ar:invoice:write",
       "ar:invoice:issue", "ar:receipt:read", "ar:receipt:write", "ar:receipt:allocate", "tms:timesheet:read:all", "tms:timesheet:write", "tms:timesheet:read",
       "tms:timesheet:submit", "tms:timesheet:review", "delivery:project:read", "delivery:project:write", "delivery:project:manage", "delivery:project:bill",
       "delivery:project:bill:approve"}


def test_order_to_cash(client):
    act(client, "pm", O2C)
    cust = client.post("/api/v1/ar/customers", json={"legal_name": "TEST DATA Client", "email": "c@example.test", "customer_code": "TD-C"}).json()
    eng = client.post("/api/v1/delivery/engagements", json={"code": "ENG-O2C", "title": "TEST DATA engagement", "customer_id": cust["id"], "start_date": D, "currency": "INR"}).json()
    act(client, "pm2", O2C)
    assert client.post(f"/api/v1/delivery/engagements/{eng['id']}/status", json={"status": "Active", "reason": "go live"}).status_code == 200
    act(client, "pm", O2C)
    prj = client.post("/api/v1/delivery/projects", json={"code": "PRJ-O2C", "name": "TEST DATA project", "engagement_id": eng["id"], "hourly_rate": "200.00"}).json()
    act(client, "pm2", O2C)
    assert client.post(f"/api/v1/delivery/projects/{prj['id']}/status", json={"status": "Active", "reason": "approved start"}).status_code == 200

    act(client, "consultant", O2C)
    ts = client.post("/api/v1/workforce-finance/timesheets", json={"period_start": D, "period_end": D, "entries": [
        {"work_date": D, "project_reference": "PRJ-O2C", "task_reference": "a", "description": "billable work", "hours": "10", "billable": True}]}).json()
    sub = client.post(f"/api/v1/workforce-finance/timesheets/{ts['id']}/submit", json={"reason": "submitting", "expected_version": ts["version"]}).json()
    act(client, "manager", O2C)
    assert client.post(f"/api/v1/workforce-finance/timesheets/{ts['id']}/review", json={"decision": "approve", "reason": "approved ok", "expected_version": sub["version"]}).status_code == 200

    due = TODAY - timedelta(days=45)  # already overdue so ageing has a visible bucket
    act(client, "pm", O2C)
    run = client.post(f"/api/v1/delivery/projects/{prj['id']}/billing-runs", json={"period_start": D, "period_end": D, "issue_date": (TODAY - timedelta(days=75)).isoformat(), "due_date": due.isoformat()})
    assert run.status_code == 201, run.text
    run = run.json()
    act(client, "finance-lead", O2C)
    assert client.post(f"/api/v1/delivery/billing-runs/{run['id']}/review", json={"decision": "approve", "reason": "hours verified"}).json()["status"] == "Approved"
    issued = client.post(f"/api/v1/ar/invoices/{run['invoice_id']}/issue", json={"expected_version": 1, "reason": "approved billing"})
    assert issued.status_code == 200 and issued.json()["status"] == "Issued", issued.text

    r = client.get(f"/api/v1/ar/aging?as_of={D}")
    assert r.status_code == 200, r.text
    aging = r.json()["by_currency"]["INR"]
    assert aging["total"] == "2000.00" and aging["invoice_count"] == 1
    bucket = [k for k, v in aging.items() if k not in {"total", "invoice_count"} and v == "2000.00"]
    assert len(bucket) == 1 and bucket[0] != "Current"

    rec = client.post("/api/v1/ar/receipts", json={"customer_id": cust["id"], "currency": "INR", "amount": "1500.00", "received_date": D, "reference": "TD-RCPT-1",
                                                   "allocations": [{"invoice_id": run["invoice_id"], "amount": "1500.00"}]})
    assert rec.status_code == 201, rec.text
    inv = client.get(f"/api/v1/ar/invoices/{run['invoice_id']}").json()
    assert inv["status"] == "Partially Paid"
    assert client.get(f"/api/v1/ar/aging?as_of={D}").json()["by_currency"]["INR"]["total"] == "500.00"
    assert client.post("/api/v1/ar/receipts", json={"customer_id": cust["id"], "currency": "INR", "amount": "500.00", "received_date": D,
                                                    "allocations": [{"invoice_id": run["invoice_id"], "amount": "500.00"}]}).status_code == 201
    assert client.get(f"/api/v1/ar/invoices/{run['invoice_id']}").json()["status"] == "Paid"
    assert "INR" not in client.get(f"/api/v1/ar/aging?as_of={D}").json()["by_currency"]
