"""My work and My team: the caller's own records and direct reports only."""
from datetime import date, timedelta

import pytest

from asaa_ap.database import get_db
from asaa_ap.security import Principal, get_principal
from asaa_identity.access_roles import ACCESS_ROLES
from asaa_identity.models import IdentitySubjectLink
from asaa_people.models import Employee, EmploymentRecord

SELF, MANAGER = ACCESS_ROLES["employee"].permissions, ACCESS_ROLES["manager"].permissions
SOON = (date.today() + timedelta(days=30)).isoformat()
LEAVE = {"leave_category": "Annual", "start_date": SOON, "end_date": SOON}


def act(client, subject, perms=SELF, org="org-a"):
    client.app.dependency_overrides[get_principal] = lambda: Principal(subject, org, frozenset(perms))


@pytest.fixture
def db(client):
    yield from client.app.dependency_overrides[get_db]()


@pytest.fixture
def people(client, db):
    """mia manages asha; ravi used to report to mia and now has no manager; zoe works for another organization."""
    ids = {}
    for name, org in (("mia", "org-a"), ("asha", "org-a"), ("ravi", "org-a"), ("zoe", "org-b")):
        row = Employee(organization_id=org, first_name=name.title(), last_name="Test", employment_type="Employee", status="Active", created_by="t")
        db.add(row)
        db.flush()
        db.add(IdentitySubjectLink(organization_id=org, employee_id=row.id, subject=name, created_by="t"))
        ids[name] = row.id
    start, change = date(2026, 1, 1), date(2026, 6, 1)
    common = {"organization_id": "org-a", "employment_type": "Employee", "status": "Active", "created_by": "t"}
    db.add_all([EmploymentRecord(employee_id=ids["asha"], manager_employee_id=ids["mia"], position_title="Engineer", effective_from=start, **common),
                EmploymentRecord(employee_id=ids["ravi"], manager_employee_id=ids["mia"], effective_from=start, effective_to=change - timedelta(days=1), **common),
                EmploymentRecord(employee_id=ids["ravi"], effective_from=change, **common)])
    db.commit()
    return ids


def test_profile_shows_own_record_or_that_it_is_not_linked(client, people):
    act(client, "asha")
    body = client.get("/api/v1/my/profile").json()
    assert (body["name"], body["position_title"], body["manager"]) == ("Asha Test", "Engineer", "Mia Test")
    act(client, "stranger")
    assert client.get("/api/v1/my/profile").json() == {"linked": False}
    assert client.get("/api/v1/my/leave").status_code == 409


def test_own_leave_only(client, people):
    act(client, "ravi")
    other = client.post("/api/v1/my/leave-requests", json=LEAVE).json()
    act(client, "asha")
    mine = client.post("/api/v1/my/leave-requests", json=LEAVE)
    assert mine.status_code == 201 and mine.json()["employee_id"] == people["asha"]
    assert client.post("/api/v1/my/leave-requests", json=LEAVE).status_code == 409  # overlap
    body = client.get(f"/api/v1/my/leave?year={SOON[:4]}").json()
    assert [r["id"] for r in body["requests"]] == [mine.json()["id"]] and body["balances"][0]["pending_days"] == 1
    assert client.post(f"/api/v1/my/leave-requests/{other['id']}/cancel", json={}).status_code == 404
    assert client.post(f"/api/v1/my/leave-requests/{mine.json()['id']}/cancel", json={}).json()["status"] == "Cancelled"
    assert client.get("/api/v1/hr/leave-requests").status_code == 403 and client.get("/api/v1/hr/employees").status_code == 403
    assert client.get("/api/v1/team/members").status_code == 403


def test_manager_decides_on_leave_of_current_reports_only(client, people):
    requests = {}
    for name in ("asha", "ravi", "mia"):
        act(client, name)
        requests[name] = client.post("/api/v1/my/leave-requests", json=LEAVE).json()["id"]
    act(client, "zoe", MANAGER, "org-b")
    assert client.get("/api/v1/team/members").json() == []
    act(client, "mia", MANAGER)
    assert [m["name"] for m in client.get("/api/v1/team/members").json()] == ["Asha Test"]
    assert [(r["id"], r["employee_name"]) for r in client.get("/api/v1/team/leave-requests").json()] == [(requests["asha"], "Asha Test")]
    for name in ("ravi", "mia"):  # not a report any more, and not oneself
        assert client.post(f"/api/v1/team/leave-requests/{requests[name]}/review", json={"decision": "Approved"}).status_code == 404
    assert client.post(f"/api/v1/team/leave-requests/{requests['asha']}/review", json={"decision": "Approved"}).json()["status"] == "Approved"
    assert client.post(f"/api/v1/hr/leave-requests/{requests['ravi']}/review", json={"decision": "Approved"}).status_code == 403


def test_manager_reviews_time_and_expenses_of_the_team_only(client, people):
    ids = {}
    for name in ("asha", "ravi"):
        act(client, name)
        sheet = client.post("/api/v1/workforce-finance/timesheets", json={"period_start": "2026-03-02", "period_end": "2026-03-08", "entries": [
            {"work_date": "2026-03-02", "project_reference": "P", "description": "Work", "hours": 8}]}).json()
        claim = client.post("/api/v1/workforce-finance/expenses", json={"description": "Taxi to client", "category_code": "TRAVEL", "merchant": "Cab", "expense_date": "2026-03-02",
                                                                         "amount": "100.00", "currency": "INR"}).json()
        sheet = client.post(f"/api/v1/workforce-finance/timesheets/{sheet['id']}/submit", json={"expected_version": sheet["version"], "reason": "Week is complete"}).json()
        claim = client.post(f"/api/v1/workforce-finance/expenses/{claim['id']}/submit", json={"expected_version": claim["version"], "reason": "Ready for review"}).json()
        ids[name] = sheet, claim
    act(client, "mia", MANAGER)
    assert client.get("/api/v1/team/subjects").json() == {"asha": "Asha Test"}
    for kind, index in (("timesheets", 0), ("expenses", 1)):
        assert [r["id"] for r in client.get(f"/api/v1/team/{kind}").json()] == [ids["asha"][index]["id"]]
        for name, expected in (("ravi", 404), ("asha", 200)):
            row = ids[name][index]
            answer = client.post(f"/api/v1/team/{kind}/{row['id']}/review", json={"decision": "approve", "expected_version": row["version"], "reason": "Checked"})
            assert answer.status_code == expected, answer.text
