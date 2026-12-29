"""Service catalogue, work-order lifecycle and milestone billing. All data is TEMPORARY / TEST DATA."""
import pytest

from asaa_ap.database import get_db
from asaa_people.models import Employee
from tests.test_ar_adjustments import ALL as AR
from tests.test_ar_adjustments import issued_invoice
from tests.test_business_domains import act

URL = "/api/v1/delivery"
DLV = AR | {f"delivery:{p}" for p in ("service:write", "service:read", "service:approve", "engagement:write", "engagement:read", "engagement:manage",
                                      "milestone:deliver", "milestone:accept", "milestone:bill", "workorder:write", "workorder:read", "workorder:assign", "workorder:execute", "workorder:verify")}


@pytest.fixture
def employees(client):
    db = next(client.app.dependency_overrides[get_db]())
    rows = {s: Employee(organization_id="org-a", first_name=s, last_name="Test", employment_type="Full-time", status=s, created_by="t") for s in ("Active", "Exited")}
    db.add_all(rows.values())
    db.commit()
    return {k: v.id for k, v in rows.items()}


def do(client, subject, path, body=None):
    act(client, subject, DLV)
    return client.post(f"{URL}{path}", json=body)


OK, NO, DONE = {"decision": "approve", "reason": "checked"}, {"decision": "reject", "reason": "incomplete"}, {"evidence": "photos attached"}


def test_service_needs_another_person_to_activate_it(client):
    s = do(client, "maker", "/services", {"code": "SVC-1", "name": "Support"}).json()
    assert do(client, "maker", "/services", {"code": "SVC-1", "name": "Again"}).json()["detail"]["code"] == "service_code_exists"
    path = f"/services/{s['id']}"
    assert do(client, "maker", f"{path}/retire").status_code == 409
    assert do(client, "maker", f"{path}/review", OK).status_code == 403
    assert do(client, "lead", f"{path}/review", OK).json()["status"] == "Active"
    assert do(client, "lead", f"{path}/review", OK).status_code == 409
    assert len(client.get(f"{URL}/services", params={"status": "Active"}).json()) == 1
    assert do(client, "maker", f"{path}/retire").json()["status"] == "Retired"


def test_work_order_lifecycle_with_rework(client, employees):
    w = do(client, "planner", "/work-orders", {"title": "Replace UPS", "priority": "High"}).json()
    path, assign = f"/work-orders/{w['id']}", {"employee_id": employees["Active"]}
    assert do(client, "tech", f"{path}/start").json()["detail"]["code"] == "work_order_not_assigned"
    assert do(client, "planner", f"{path}/assign", {"employee_id": employees["Exited"]}).json()["detail"]["code"] == "assignee_not_active_or_missing"
    assert do(client, "planner", f"{path}/assign", assign).json()["status"] == "Assigned"
    assert do(client, "tech", f"{path}/complete", DONE).json()["detail"]["code"] == "work_order_not_in_progress"
    assert do(client, "tech", f"{path}/start").json()["status"] == "In Progress"
    assert do(client, "planner", f"{path}/assign", assign).json()["detail"]["code"] == "work_order_not_assignable"
    assert do(client, "lead", f"{path}/verify", OK).json()["detail"]["code"] == "work_order_not_completed"
    assert do(client, "tech", f"{path}/complete", DONE).json()["status"] == "Completed"
    assert do(client, "tech", f"{path}/verify", OK).status_code == 403
    assert do(client, "lead", f"{path}/verify", NO).json()["status"] == "In Progress"
    do(client, "tech", f"{path}/complete", DONE)
    assert do(client, "lead", f"{path}/verify", OK).json()["verified_by"] == "lead"
    assert do(client, "planner", f"{path}/cancel", DONE).json()["detail"]["code"] == "work_order_closed"
    assert client.get(f"{URL}/work-orders", params={"status": "Verified", "assignee_employee_id": employees["Active"]}).json()[0]["id"] == w["id"]
    act(client, "outsider", DLV, org="org-b")
    assert client.get(f"{URL}/work-orders").json() == [] and client.post(f"{URL}{path}/start").status_code == 404


def test_milestone_can_only_be_billed_once_after_acceptance(client):
    customer, inv = issued_invoice(client)
    e = do(client, "pm", "/engagements", {"code": "ENG-1", "title": "Rollout", "customer_id": customer["id"], "start_date": "2026-11-01", "currency": "usd"}).json()
    assert do(client, "director", f"/engagements/{e['id']}/status", {"status": "Active", "reason": "signed"}).status_code == 200
    ids = [do(client, "pm", f"/engagements/{e['id']}/milestones", {"title": t, "due_date": "2026-11-20", "billable_amount": "110.00"}).json()["id"] for t in ("First", "Second")]
    path, link, accept = f"/milestones/{ids[0]}", {"invoice_id": inv["id"]}, {"decision": "accept", "client_acceptance_reference": "mail-1"}
    assert do(client, "finance", f"{path}/link-invoice", link).json()["detail"]["code"] == "milestone_not_billable"
    assert do(client, "client-rep", f"{path}/acceptance", accept).json()["detail"]["code"] == "milestone_not_delivered"
    for i in ids:
        assert do(client, "pm", f"/milestones/{i}/deliver", DONE).status_code == 200
        assert do(client, "pm", f"/milestones/{i}/acceptance", accept).status_code == 403
        assert do(client, "client-rep", f"/milestones/{i}/acceptance", accept).json()["status"] == "Accepted"
    assert do(client, "finance", f"{path}/link-invoice", {"invoice_id": "missing"}).json()["detail"]["code"] == "invoice_not_matching_engagement"
    assert do(client, "finance", f"{path}/link-invoice", link).json()["invoice_id"] == inv["id"]
    assert do(client, "finance", f"{path}/link-invoice", link).json()["detail"]["code"] == "milestone_already_linked"
    assert do(client, "finance", f"/milestones/{ids[1]}/link-invoice", link).json()["detail"]["code"] == "invoice_already_linked"
