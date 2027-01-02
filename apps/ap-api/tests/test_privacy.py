"""Data protection: the versioned notice, export, erasure with a second person, legal holds, retention periods and organization isolation.
Runs on SQLite always and on a migrated throwaway PostgreSQL database when ASAA_AP_POSTGRES_TEST_URL is set. Rows are TEMPORARY / TEST DATA."""
import json
import os
import shutil
import subprocess
import sys
from datetime import date, datetime, time, timezone

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from asaa_ap.database import Base, get_db
from asaa_ap.main import app
from asaa_ap.models import AuditEvent
from asaa_ap.security import Principal, get_principal
from asaa_identity.access_roles import ACCESS_ROLES, OWNER_ONLY
from asaa_identity.models import IdentitySubjectLink
from asaa_people.models import Employee
from asaa_privacy import person_data
from asaa_privacy.models import PrivacyNoticeAcceptance
from test_migration_rollback import PG_URL, ROOT, alembic, db_url, insert, tables  # noqa: F401

P = "/api/v1/privacy"
HR, APPROVER, EMPLOYEE = (ACCESS_ROLES[key].permissions for key in ("hr", "approver", "employee"))
OWNER = HR | APPROVER | OWNER_ONLY
ASHA = "google-oauth2|asha"


@pytest.fixture
def sessions(db_url):  # noqa: F811
    if db_url.startswith("postgresql"):
        alembic(db_url, "upgrade", "head")  # the real schema with its foreign keys
    engine = create_engine(db_url)
    if db_url.startswith("sqlite"):
        sa.event.listen(engine, "connect", lambda connection, _: connection.execute("PRAGMA foreign_keys=ON"))
        Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    engine.dispose()


@pytest.fixture
def api(sessions):
    def override():
        with sessions() as db:
            yield db
    app.dependency_overrides[get_db] = override
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture
def db(sessions):
    with sessions() as session:
        yield session


def act(subject, perms, org="org-a"):
    app.dependency_overrides[get_principal] = lambda: Principal(subject, org, frozenset(perms))


def person(db, key="e1", org="org-a", subject=ASHA, status="Inactive", first="Asha"):
    """An employee with a record in every table that can hold one. The first name is in every personal value, so a search for it finds what is left."""
    c = db.connection()
    def add(table, **values):
        insert(c, table, organization_id=org, **{"id": f"{key}-{table[:28]}", **values})
    add("hr_employees", id=key, first_name=first, last_name=f"{first}son", work_email=f"{first.lower()}@personal.test", work_phone=f"phone of {first}", employee_code=f"EMP-{first}", status=status)
    add("identity_subject_links", employee_id=key, subject=subject)
    add("hr_employment_records", employee_id=key, status="Inactive" if status == "Inactive" else "Active", effective_from=date(2020, 3, 31), reason=f"Moved with {first}")
    add("hr_employee_documents", employee_id=key, title=f"{first} passport", storage_reference=f"drive://{first.lower()}/passport.pdf")
    add("onboarding_templates", template_code=key)
    add("onboarding_assignments", employee_id=key, template_id=f"{key}-onboarding_templates")
    add("onboarding_tasks", assignment_id=f"{key}-onboarding_assignments", assigned_to=subject)
    add("hr_employee_exit_cases", employee_id=key, checklist_assignment_id=f"{key}-onboarding_assignments", status="Completed", planned_last_day=date(2020, 3, 31), notes=f"{first} moved away")
    add("hr_employee_assets", employee_id=key)
    add("hr_leave_requests", employee_id=key, reason=f"surgery of {first}", status="Approved", created_by=subject)
    add("hr_leave_requests", id=f"{key}-leave-free", employee_id=key, reason=f"surgery of {first}", status="Approved", start_date=date(2019, 1, 7), end_date=date(2019, 1, 7))
    add("att_shifts", code=key, start_time=time(9), end_time=time(17))
    add("att_roster_assignments", employee_id=key, shift_id=f"{key}-att_shifts")
    add("att_records", employee_id=key)
    add("att_corrections", employee_id=key, record_id=f"{key}-att_records", reason=f"surgery of {first}", requested_by=subject)
    add("work_timesheets", employee_subject=subject, created_by=subject, review_reason=f"Agreed with {first}")
    add("work_time_entries", timesheet_id=f"{key}-work_timesheets", description=f"Call with {first}")
    add("pay_compensation_records", employee_id=key, gross_amount=50000, approval_note=f"{first} asked for it")
    add("payroll_periods", period_code=key)
    add("payroll_runs", period_id=f"{key}-payroll_periods", run_code=key, status="Closed")
    add("payroll_entries", run_id=f"{key}-payroll_runs", employee_id=key, gross_amount=50000, net_amount=45000, source_references=[{"type": "leave", "id": f"{key}-hr_leave_requests"}])
    add("payroll_entry_lines", entry_id=f"{key}-payroll_entries", run_id=f"{key}-payroll_runs")
    texts = {"description": f"Taxi of {first}", "merchant": f"Cab {first}", "review_reason": f"{first} explained it"}
    add("expense_claims", employee_subject=subject, created_by=subject, status="Reimbursement Recorded", amount=120, **texts)
    add("expense_claims", id=f"{key}-claim-unpaid", employee_subject=subject, created_by=subject, status="Rejected", amount=7, **texts)
    add("dlv_attachments", id=f"{key}-receipt", entity_type="expense_claim", entity_id=f"{key}-expense_claims", file_name=f"{first} taxi.pdf", storage_reference=f"private-object://{first.lower()}/taxi.pdf", uploaded_by=subject)
    texts = {"title": f"Chair of {first}", "purpose": f"{first} needs it", "review_reason": f"{first} explained it"}
    add("ap_purchase_requests", requested_by=subject, created_by=subject, status="Approved", **texts)
    add("ap_purchase_requests", id=f"{key}-request-rejected", requested_by=subject, created_by=subject, status="Rejected", **texts)
    for request in ("ap_purchase_requests", "request-rejected"):
        insert(c, "ap_purchase_request_lines", id=f"{key}-line-{request}", purchase_request_id=f"{key}-{request}", description=f"Chair of {first}")
    add("identity_access_requests", employee_id=key, email=f"{first.lower()}@personal.test", role_key="employee", status="Removed", subject=subject)
    add("identity_adoption_requests", employee_id=key, subject=subject, provider_username=first.lower())
    add("identity_sync_jobs", subject=subject, status="Succeeded", idempotency_key=key)
    add("notification_messages", recipient_subject=subject, body_text=f"Hello {first}", idempotency_key=key)
    add("notification_preferences", subject=subject)
    add("ar_customers", legal_name=f"TEST DATA {key}")
    add("dlv_engagements", customer_id=f"{key}-ar_customers", code=key)
    add("dlv_projects", engagement_id=f"{key}-dlv_engagements", code=key, manager_subject=subject)
    add("dlv_project_members", project_id=f"{key}-dlv_projects", subject=subject)
    add("dlv_tasks", project_id=f"{key}-dlv_projects", code=key, assignee_subject=subject)
    add("dlv_task_comments", task_id=f"{key}-dlv_tasks", author_subject=subject, body=f"{first} did this")
    add("dlv_attachments", id=f"{key}-task-file", entity_type="task", entity_id=f"{key}-dlv_tasks", file_name=f"Plan {first}.pdf", storage_reference=f"private-object://{first.lower()}/plan.pdf", uploaded_by=subject)
    add("dlv_work_orders", assignee_employee_id=key)
    db.commit()
    return key


def person_rows(db, table, column="employee_id", value="e1"):
    t = Base.metadata.tables[table]
    return [dict(r._mapping) for r in db.connection().execute(select(t).where(t.c[column] == value))]


def set_period(api, months, *categories, basis="Company rule 4"):
    act("owner", OWNER)
    for category in categories:
        assert api.put(f"{P}/retention/{category}", json={"keep_months": months, "basis": basis}).status_code == 200


def ask_erasure(api, employee_id="e1", by="hr"):
    act(by, HR)
    return api.post(f"{P}/requests", json={"employee_id": employee_id, "kind": "erasure"})


def approve(api, request_id, by="approver", perms=APPROVER, decision="approve"):
    act(by, perms)
    return api.post(f"{P}/requests/{request_id}/review", json={"decision": decision, "reason": "Checked with the person"})


# ---- notice ------------------------------------------------------------------------------------------------------------

def test_notice_is_drafted_reviewed_by_the_owner_versioned_and_confirmed(api, db):
    act("worker", {"hr:self:read"})
    assert api.get(f"{P}/notice").json() == {"notice": None, "accepted_at": None}
    act("hr", HR)
    start = api.get(f"{P}/notices").json()
    assert start["notices"] == [] and "this is a draft" in start["starter"]["body"] and "the owner has reviewed the text" in start["starter"]["body"]
    draft = api.put(f"{P}/notices/draft", json=start["starter"]).json()
    assert (draft["number"], draft["status"]) == (1, "Draft")
    publish = {"expected_version": draft["version"], "reviewed": True}
    assert api.post(f"{P}/notices/{draft['id']}/publish", json=publish).status_code == 403  # HR cannot publish
    act("worker", EMPLOYEE)
    assert api.get(f"{P}/notice").json()["notice"] is None  # nobody is shown a draft
    assert api.post(f"{P}/notice/accept", json={"notice_id": draft["id"]}).status_code == 409

    act("owner", OWNER)
    assert api.post(f"{P}/notices/{draft['id']}/publish", json=publish).json()["detail"]["code"] == "notice_incomplete"
    body = "What we store about you, and why. TEST DATA."
    assert api.put(f"{P}/notices/draft", json={"title": "Notice", "body": body}).status_code == 409  # a stale form does not overwrite
    draft = api.put(f"{P}/notices/draft", json={"title": "Notice", "body": body, "expected_version": draft["version"]}).json()
    assert api.post(f"{P}/notices/{draft['id']}/publish", json=publish).status_code == 409  # the owner publishes the text they read, not a later one
    assert api.post(f"{P}/notices/{draft['id']}/publish", json={"expected_version": draft["version"], "reviewed": False}).status_code == 422
    assert api.post(f"{P}/notices/{draft['id']}/publish", json={"expected_version": draft["version"], "reviewed": True}).json()["status"] == "Published"

    act("worker", set())  # no permission is needed to read and confirm it
    assert api.get(f"{P}/notice").json()["notice"]["body"] == body
    first = api.post(f"{P}/notice/accept", json={"notice_id": draft["id"]}).json()["accepted_at"]
    assert api.post(f"{P}/notice/accept", json={"notice_id": draft["id"]}).status_code == 200
    assert first and api.get(f"{P}/notice").json()["accepted_at"]
    assert db.scalar(select(func.count(PrivacyNoticeAcceptance.id))) == 1

    act("owner", OWNER)
    second = api.put(f"{P}/notices/draft", json={"title": "Notice", "body": body + " Now with more."}).json()
    api.post(f"{P}/notices/{second['id']}/publish", json={"expected_version": second["version"], "reviewed": True})
    listed = api.get(f"{P}/notices").json()["notices"]
    assert [(n["number"], n["status"], n["confirmed_by"]) for n in listed] == [(2, "Published", 0), (1, "Superseded", 1)]
    act("worker", set())
    assert api.get(f"{P}/notice").json()["accepted_at"] is None  # a new version asks again
    assert api.post(f"{P}/notice/accept", json={"notice_id": draft["id"]}).status_code == 409
    act("worker", set(), "org-b")
    assert api.get(f"{P}/notice").json()["notice"] is None
    assert api.post(f"{P}/notice/accept", json={"notice_id": second["id"]}).status_code == 409


# ---- export ------------------------------------------------------------------------------------------------------------

def test_export_holds_everything_about_one_person_and_nothing_about_others(api, db):
    person(db)
    person(db, "e2", subject="ravi", first="Ravi")
    act("hr", HR)
    api.post(f"{P}/people/e1/holds", json={"reason": "Court case with a former client"})
    answer = api.post(f"{P}/people/e1/export")
    assert answer.status_code == 200, answer.text
    data = answer.json()["data"]
    titles = [section["title"] for section in data["sections"]]
    assert titles == ["Personal details", *(p.label for p in person_data.PARTS if p.label not in {"Privacy notice confirmations", "Earlier privacy requests", "Legal holds"})]
    text = json.dumps(data)
    for expected in ("asha@personal.test", "surgery", "50000", "drive://asha/passport.pdf", "Hello Asha", "private-object://asha/taxi.pdf", "Asha taxi.pdf", "Plan Asha.pdf"):
        assert expected in text, expected
    for hidden in ("Ravi", "ravi", "Court case", "org-a", "created_by"):  # other people, the hold and internals stay out
        assert hidden not in text, hidden
    event = db.scalars(select(AuditEvent).where(AuditEvent.action == "privacy.person_exported")).one()
    assert event.entity_id == "e1" and set(event.details) == {"records"}
    for perms in (EMPLOYEE, APPROVER, ACCESS_ROLES["manager"].permissions, ACCESS_ROLES["finance"].permissions):
        act("other", perms)
        assert api.post(f"{P}/people/e1/export").status_code == 403


# ---- erasure -----------------------------------------------------------------------------------------------------------

def test_erasure_after_the_retention_period(api, db):
    person(db)
    person(db, "e2", subject="ravi", first="Ravi")
    before = {t: len(person_rows(db, t, "organization_id", "org-a")) for t in ("payroll_entries", "payroll_entry_lines", "expense_claims", "work_time_entries", "ap_purchase_requests", "pay_compensation_records")}
    set_period(api, 12, "documents", "employment", "attendance", "payroll")
    act("hr", HR)
    preview = api.get(f"{P}/people/e1").json()
    assert preview["blockers"] == [] and preview["files"] == ["drive://asha/passport.pdf"]
    request = ask_erasure(api).json()
    assert request["status"] == "Pending Approval"
    done = approve(api, request["id"])
    assert done.status_code == 200, done.text
    outcome = done.json()["outcome"]
    assert done.json()["status"] == "Completed" and [i for i in preview["plan"] if "Audit" not in i["label"] and "privacy" not in i["label"]] == [i for i in outcome if "Audit" not in i["label"] and "privacy" not in i["label"]]

    db.expire_all()
    asha = db.get(Employee, "e1")
    assert (asha.first_name, asha.work_email, asha.work_phone, asha.employee_code) == ("Erased", None, None, None)
    for table in ("hr_employee_documents", "hr_employment_records", "hr_employee_exit_cases", "onboarding_assignments", "hr_employee_assets", "att_records", "att_corrections",
                  "att_roster_assignments", "identity_access_requests", "identity_subject_links", "identity_adoption_requests"):
        assert person_rows(db, table) == [], table
    [leave] = person_rows(db, "hr_leave_requests")  # a payroll entry refers to this one; the other is gone
    assert leave["id"] == "e1-hr_leave_requests" and leave["reason"] is None and leave["created_by"] == "erased:e1"
    assert {t: len(person_rows(db, t, "organization_id", "org-a")) for t in before} == before  # money and time records are all there
    [entry] = person_rows(db, "payroll_entries")
    assert int(entry["gross_amount"]) == 50000
    paid, unpaid = sorted(person_rows(db, "expense_claims", "employee_subject", "erased:e1"), key=lambda row: -row["amount"])
    assert int(paid["amount"]) == 120 and paid["created_by"] == "erased:e1" and paid["description"] == "Taxi of Asha"  # proof of a payment
    assert (unpaid["description"], unpaid["merchant"]) == ("Erased", None)  # nothing was paid, so nothing needs the text
    assert {(f["id"], f["file_name"]) for f in person_rows(db, "dlv_attachments", "uploaded_by", "erased:e1")} == {("e1-receipt", "Erased"), ("e1-task-file", "Plan Asha.pdf")}
    assert person_rows(db, "dlv_tasks", "assignee_subject", "erased:e1") and person_rows(db, "dlv_projects", "manager_subject", ASHA)

    assert {row["description"] for row in person_rows(db, "ap_purchase_request_lines", "purchase_request_id", "e1-request-rejected")} == {"Erased"}
    assert {row["description"] for row in person_rows(db, "ap_purchase_request_lines", "purchase_request_id", "e1-ap_purchase_requests")} == {"Chair of Asha"}

    # Every place that still holds something personal is one the outcome names.
    left = {(table.name, row["id"], name) for table in Base.metadata.tables.values() if {"organization_id", "id"} <= set(table.columns.keys())
            for row in person_rows(db, table.name, "organization_id", "org-a") for name, value in row.items() if "asha" in json.dumps(value, default=str).lower()}
    assert left == {("dlv_projects", "e1-dlv_projects", "manager_subject"), ("dlv_task_comments", "e1-dlv_task_comments", "body"),
                    ("dlv_attachments", "e1-task-file", "file_name"), ("dlv_attachments", "e1-task-file", "storage_reference"), ("dlv_attachments", "e1-receipt", "storage_reference"),
                    ("expense_claims", "e1-expense_claims", "merchant"), ("expense_claims", "e1-expense_claims", "description"),
                    ("ap_purchase_requests", "e1-ap_purchase_requests", "title"), ("ap_purchase_requests", "e1-ap_purchase_requests", "purpose")}
    for label in ("Task comments", "Files attached to tasks and projects", "Files attached to expense claims", "Expense claims", "Purchase requests", "Purchase request items"):
        assert "can name the person" in next(i for i in outcome if i["label"] == label)["reason"] or "can contain the name" in next(i for i in outcome if i["label"] == label)["reason"], label
    kept = {i["label"]: i for i in outcome if i["action"] == "kept"}
    assert kept["Company records that show the sign-in id as author, owner or approver"]["records"] == 1
    assert kept["Payroll entries"]["keep_until"] == "2021-03-31" and "Company rule 4" in kept["Payroll entries"]["reason"]
    assert kept["Leave requests"]["records"] == 1 and "payroll entry" in kept["Leave requests"]["reason"]
    assert all(item["reason"] for item in kept.values())

    ravi = api.get(f"{P}/people/e2").json()
    assert ravi["employee_name"] == "Ravi Ravison" and sum(i["records"] for i in ravi["plan"] if i["label"] == "Leave requests") == 2
    events = db.scalars(select(AuditEvent).where(AuditEvent.action.like("privacy.%"))).all()
    assert "privacy.erasure_reviewed" in {e.action for e in events}
    details = json.dumps([e.details for e in events]).lower()
    assert "asha" not in details and "checked with" not in details


def test_without_a_retention_period_records_stay_and_the_reason_is_given(api, db):
    person(db)
    outcome = approve(api, ask_erasure(api).json()["id"]).json()["outcome"]
    kept = {i["label"]: i for i in outcome if i["action"] == "kept"}
    for label in ("Employee documents", "Employment history", "Leave requests", "Attendance records"):
        assert "has not set a retention period" in kept[label]["reason"], label
    db.expire_all()
    [document] = person_rows(db, "hr_employee_documents")
    assert document["title"] == "Erased" and document["storage_reference"] == "drive://asha/passport.pdf"
    assert {r["reason"] for r in person_rows(db, "hr_leave_requests")} == {None} and person_rows(db, "identity_subject_links") == []
    # Once a period is set, a second request deletes the rest.
    set_period(api, 0, "documents")
    again = approve(api, ask_erasure(api).json()["id"])
    assert again.status_code == 200, again.text
    assert person_rows(db, "hr_employee_documents") == [] and len(person_rows(db, "expense_claims", "employee_subject", "erased:e1")) == 2


def test_records_inside_the_retention_period_stay_until_a_date(api, db):
    person(db)
    set_period(api, 1200, "documents")
    act("hr", HR)
    line = next(i for i in api.get(f"{P}/people/e1").json()["plan"] if i["label"] == "Employee documents")
    assert (line["action"], line["keep_until"]) == ("kept", "2120-03-31") and "has not passed" in line["reason"]


@pytest.mark.parametrize("by_exit_case", [False, True])
def test_the_leaving_date_survives_until_the_last_period_has_passed(api, db, monkeypatch, by_exit_case):
    person(db)
    dated, other = ("hr_employee_exit_cases", "hr_employment_records") if by_exit_case else ("hr_employment_records", "hr_employee_exit_cases")
    if by_exit_case:  # older records: only the completed exit case knows the day
        db.connection().execute(Base.metadata.tables["hr_employment_records"].update().values(status="Offboarding"))
        db.commit()
    set_period(api, 12, "documents", "employment")
    set_period(api, 36, "attendance")
    monkeypatch.setattr(person_data, "business_today", lambda *_: date(2021, 4, 1))
    outcome = approve(api, ask_erasure(api).json()["id"]).json()["outcome"]
    assert any(i["action"] == "kept" and i["reason"].startswith("Only the day the person left is kept") for i in outcome)
    db.expire_all()
    [row] = person_rows(db, dated)
    assert person_rows(db, other) == [] and person_rows(db, "onboarding_assignments") == [] and "asha" not in json.dumps(row, default=str).lower()
    assert not any(row.get(name) for name in ("reason", "notes", "position_title", "work_location", "department_id", "manager_employee_id", "checklist_assignment_id"))
    assert row.get("reason_category", "Erased") == "Erased"
    assert len(person_rows(db, "att_records")) == 1

    monkeypatch.setattr(person_data, "business_today", lambda *_: date(2023, 3, 30))  # one day early
    act("hr", HR)
    line = next(i for i in api.get(f"{P}/people/e1").json()["plan"] if i["label"] == "Attendance records")
    assert (line["action"], line["keep_until"]) == ("kept", "2023-03-31")
    monkeypatch.setattr(person_data, "business_today", lambda *_: date(2023, 3, 31))
    assert approve(api, ask_erasure(api).json()["id"]).status_code == 200
    db.expire_all()
    for table in ("att_records", "att_corrections", "att_roster_assignments", dated):
        assert person_rows(db, table) == [], table


def test_data_of_somebody_who_never_started_can_be_erased_in_time(api, db, monkeypatch):
    person(db, status="Preboarding")
    db.connection().execute(Base.metadata.tables["hr_employees"].update().values(created_at=datetime(2024, 1, 10, 12, tzinfo=timezone.utc)))
    db.connection().execute(Base.metadata.tables["hr_employee_exit_cases"].delete())
    db.commit()
    set_period(api, 12, "employment")
    set_period(api, 36, "documents", "attendance")
    for today, documents in ((date(2025, 1, 10), 1), (date(2027, 1, 10), 0)):
        monkeypatch.setattr(person_data, "business_today", lambda *_, today=today: today)
        assert approve(api, ask_erasure(api).json()["id"]).status_code == 200
        db.expire_all()
        assert (db.get(Employee, "e1").status, db.get(Employee, "e1").first_name) == ("Preboarding", "Erased")
        assert person_rows(db, "hr_employment_records") == [] and len(person_rows(db, "hr_employee_documents")) == documents


def test_nobody_answers_or_exports_their_own_data(api, db):
    person(db, status="Active")
    act(ASHA, HR)
    request = api.post(f"{P}/my/requests", json={"kind": "access"}).json()
    for path, body in ((f"requests/{request['id']}/close", {"done": True, "answer": "Done"}), (f"requests/{request['id']}/close", {"done": False, "answer": "Not now"}), ("people/e1/export", None)):
        refused = api.post(f"{P}/{path}", json=body)
        assert refused.status_code == 403 and refused.json()["detail"]["code"] == "own_data", path
    act("colleague", HR)
    assert api.post(f"{P}/people/e1/export").status_code == 200
    assert api.post(f"{P}/requests/{request['id']}/close", json={"done": True, "answer": "Handed over"}).json()["status"] == "Completed"


def test_a_second_person_has_to_approve(api, db):
    person(db)
    request = ask_erasure(api, by="boss").json()
    assert ask_erasure(api).json()["detail"]["code"] == "request_open"
    act("hr", HR)
    assert api.post(f"{P}/requests/{request['id']}/review", json={"decision": "approve", "reason": "Fine"}).status_code == 403
    refused = approve(api, request["id"], by="boss", perms=OWNER)  # holds every permission, but sent the request
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == "second_person_needed"
    assert approve(api, request["id"], by=ASHA, perms=OWNER).status_code == 403  # the person concerned
    act("hr", HR)
    assert api.post(f"{P}/requests/{request['id']}/close", json={"done": True, "answer": "Done"}).json()["detail"]["code"] == "needs_approval"
    assert approve(api, request["id"], decision="reject").json()["status"] == "Rejected"
    assert approve(api, request["id"]).status_code == 409
    db.expire_all()
    assert db.get(Employee, "e1").first_name == "Asha"


def test_legal_hold_blocks_erasure_until_it_is_released(api, db):
    person(db)
    request = ask_erasure(api).json()
    act("hr", HR)
    hold = api.post(f"{P}/people/e1/holds", json={"reason": "Open court case"}).json()
    second = api.post(f"{P}/people/e1/holds", json={"reason": "Tax audit"}).json()
    blocked = approve(api, request["id"])
    assert blocked.status_code == 409 and blocked.json()["detail"]["blockers"] == ["legal_hold"]
    act("hr", HR)
    assert api.post(f"{P}/holds/{hold['id']}/release", json={"reason": "Case closed"}).status_code == 403  # HR places holds, an approver releases them
    act("approver", APPROVER)
    assert api.post(f"{P}/people/e1/holds", json={"reason": "x y z"}).status_code == 403
    assert api.post(f"{P}/holds/{hold['id']}/release", json={"reason": "Case closed"}).json()["active"] is False
    assert api.post(f"{P}/holds/{hold['id']}/release", json={"reason": "Case closed"}).status_code == 409
    assert approve(api, request["id"]).status_code == 409  # the other hold still counts
    db.expire_all()
    assert db.get(Employee, "e1").first_name == "Asha" and len(person_rows(db, "hr_employee_documents")) == 1
    act("approver", APPROVER)
    api.post(f"{P}/holds/{second['id']}/release", json={"reason": "Audit finished"})
    assert approve(api, request["id"]).json()["status"] == "Completed"


def test_unfinished_business_blocks_erasure(api, db):
    person(db, status="Active")
    c = db.connection()
    c.execute(sa.text("update identity_access_requests set status='Active'"))
    c.execute(sa.text("update expense_claims set status='Approved'"))
    c.execute(sa.text("update payroll_runs set status='In Review'"))
    db.commit()
    refused = ask_erasure(api)
    assert refused.status_code == 409 and refused.json()["detail"]["blockers"] == ["still_employed", "login_open", "expenses_open", "payroll_open"]
    assert "Complete the exit first" in refused.json()["detail"]["message"]


# ---- requests by the person, permissions and isolation ------------------------------------------------------------------

def test_a_person_asks_and_follows_the_answer(api, db):
    person(db)
    act("stranger", EMPLOYEE)
    assert api.post(f"{P}/my/requests", json={"kind": "access"}).status_code == 409  # not linked to an employee record
    act(ASHA, EMPLOYEE)
    copy = api.post(f"{P}/my/requests", json={"kind": "access", "details": "All of it"}).json()
    assert api.post(f"{P}/my/requests", json={"kind": "access"}).status_code == 409
    erasure = api.post(f"{P}/my/requests", json={"kind": "erasure"}).json()
    assert erasure["status"] == "Open" and "created_by" not in erasure
    assert api.get(f"{P}/requests").status_code == 403
    assert approve(api, erasure["id"]).status_code == 409  # HR has to send it first
    act("hr", HR)
    assert api.post(f"{P}/requests/{copy['id']}/close", json={"done": True, "answer": "Handed over in person"}).json()["status"] == "Completed"
    assert api.post(f"{P}/requests/{erasure['id']}/submit").json()["status"] == "Pending Approval"
    act(ASHA, EMPLOYEE)
    assert {r["kind"]: (r["status"], r["answer"]) for r in api.get(f"{P}/my/requests").json()} == {"access": ("Completed", "Handed over in person"), "erasure": ("Pending Approval", None)}
    done = approve(api, erasure["id"]).json()
    assert done["status"] == "Completed" and done["created_by"] == "erased:e1"
    act("hr", HR)
    assert [r["details"] for r in api.get(f"{P}/requests").json()] == [None, None]
    assert {r["kind"]: r["answer"] for r in api.get(f"{P}/requests").json()} == {"access": None, "erasure": "Checked with the person"}  # an earlier answer can name the person


def test_another_organization_sees_and_changes_nothing(api, db):
    person(db)
    request = ask_erasure(api).json()
    hold = api.post(f"{P}/people/e1/holds", json={"reason": "Open court case"}).json()
    set_period(api, 12, "documents")
    act("intruder", OWNER, "org-b")
    for path in ("requests", "holds"):
        assert api.get(f"{P}/{path}").json() == []
    assert api.get(f"{P}/notices").json()["notices"] == [] and {r["keep_months"] for r in api.get(f"{P}/retention").json()} == {None}
    assert api.get(f"{P}/people/e1").status_code == 404
    for path, body in ((f"people/e1/export", None), (f"people/e1/holds", {"reason": "abc"}), (f"holds/{hold['id']}/release", {"reason": "abc"}), (f"requests/{request['id']}/submit", None),
                       (f"requests/{request['id']}/close", {"done": False, "answer": "abc"}), (f"requests/{request['id']}/review", {"decision": "approve", "reason": "abc"}),
                       ("requests", {"employee_id": "e1", "kind": "access"})):
        assert api.post(f"{P}/{path}", json=body).status_code == 404, path


def test_the_same_sign_in_id_in_another_organization_is_untouched(api, db):
    person(db)
    person(db, "x1", org="org-b")
    assert approve(api, ask_erasure(api).json()["id"]).status_code == 200
    db.expire_all()
    assert db.get(Employee, "x1").first_name == "Asha" and len(person_rows(db, "expense_claims", "employee_subject", ASHA)) == 2
    assert db.scalar(select(IdentitySubjectLink.employee_id).where(IdentitySubjectLink.subject == ASHA)) == "x1"


def test_retention_periods_belong_to_the_owner(api):
    act("hr", HR)
    assert api.put(f"{P}/retention/documents", json={"keep_months": 0}).status_code == 403
    act("owner", OWNER)
    assert api.put(f"{P}/retention/unknown", json={"keep_months": 1}).status_code == 404
    assert api.put(f"{P}/retention/documents", json={"keep_months": -1}).status_code == 422
    assert api.put(f"{P}/retention/documents", json={"keep_months": 24, "basis": "Advice of 2026"}).status_code == 200
    assert api.put(f"{P}/retention/documents", json={"keep_months": None}).json()["keep_months"] is None
    rows = {r["category"]: r["deletable"] for r in api.get(f"{P}/retention").json()}
    assert rows == {"documents": True, "employment": True, "attendance": True, "payroll": False, "finance": False}


def test_register_entries_that_name_the_person_are_listed_for_a_check(api, db):
    person(db)
    insert(db.connection(), "governed_records", id="g1", organization_id="org-a", register_type="er_case", code="ER-1", title="Complaint", data={"outcome_note": "Talked to asha ashason"})
    insert(db.connection(), "governed_records", id="g2", organization_id="org-a", register_type="er_case", code="ER-2", title="Other", data={})
    db.commit()
    act("hr", HR)
    assert [m["code"] for m in api.get(f"{P}/people/e1").json()["mentions"]] == ["ER-1"]


def test_every_table_about_an_employee_is_covered():
    """A new table that points at an employee, or belongs to a sign-in id, has to be added to person_data.PARTS or to this list with a reason."""
    covered = {part.model.__tablename__ for part in person_data.PARTS}
    company = {"access_review_items", "authorization_assignments", "authority_delegations",  # who had which access: evidence, counted as a company record
               "integration_events"}  # subject = the thing an event is about, not a person
    # Columns that say who decided, recorded or looks after a company record: evidence. person_data.authored() counts them.
    evidence = {f"{verb}_by" for verb in ("accepted", "added", "approved", "cancelled", "captured", "closed", "completed", "created", "decided", "delivered", "paid", "placed", "posted", "published",
                                         "received", "refunded", "reimbursed", "released", "reopened", "requested", "resolved", "reviewed", "submitted", "updated", "verified")}
    evidence |= {"owner_subject", "steward_subject", "manager_subject", "reviewer_subject", "decision_maker_subject", "delegator_subject", "delegate_subject",
                 "actor_id"}  # the audit trail, counted by activity()
    not_a_person = {"borne_by"}  # employee or employer
    missing = []
    for table in Base.metadata.tables.values():
        columns = {c.name for c in table.columns if c.name.endswith(("_by", "subject", "actor_id", "user_id", "person_id", "employee_id", "assigned_to"))} - evidence - not_a_person
        columns |= {fk.parent.name for fk in table.foreign_keys if fk.target_fullname == "hr_employees.id"}
        if columns and table.name not in covered | company:
            missing.append((table.name, sorted(columns)))
    assert missing == []
    assert {p.entity_types for p in person_data.PARTS if p.model.__tablename__ == "dlv_attachments"} == {("expense_claim",), ("task", "project")}  # every kind the API can attach to
    for part in person_data.PARTS:
        assert part.category in person_data.CATEGORIES or part.always in {"delete", "keep"}
        assert part.always != "keep" or part.reason
        assert hasattr(part.model, part.by) and all(hasattr(part.model, name) for name in part.clear)


def test_text_that_stays_is_named():
    """Long text in a record that an erasure can keep is cleared, or the person who reads the outcome is told that it stays."""
    job = {"position_title", "work_location", "department_id", "leave_category", "asset_reference"}  # facts about the job, not notes about the person
    system = {"organization_id", "employee_id", "idempotency_key", "employee_subject", "subject", "storage_reference", "content_type", "employee_reference", "project_reference", "task_reference", "reimbursement_reference"}
    silent = []
    for part in person_data.PARTS:
        if part.always == "delete" or part.still or part.reason == person_data.WORK or not part.exported:
            continue
        for column in part.model.__table__.columns:
            text = isinstance(column.type, sa.Text) or (isinstance(column.type, sa.String) and (column.type.length or 0) >= 160)
            if text and column.name not in job | system | set(part.clear):
                silent.append((part.label, column.name))
    assert silent == []
    assert "can name the person" in person_data.WORK


def test_months_are_added_at_the_end_of_a_month():
    assert person_data.add_months(date(2024, 1, 31), 1) == date(2024, 2, 29) and person_data.add_months(date(2024, 11, 30), 3) == date(2025, 2, 28)
    assert person_data.add_months(date(2024, 12, 15), 0) == date(2024, 12, 15)


# ---- migration ---------------------------------------------------------------------------------------------------------

def test_0038_upgrade_downgrade_reupgrade(db_url):  # noqa: F811
    new = {"privacy_notices", "privacy_notice_acceptances", "privacy_retention_periods", "privacy_requests", "privacy_legal_holds"}
    alembic(db_url, "upgrade", "0037_access_requests")
    before = tables(db_url)
    assert not new & before
    engine = create_engine(db_url)
    with engine.begin() as c:
        insert(c, "hr_employees", id="e1", organization_id="org-a", first_name="TEST DATA")
    alembic(db_url, "upgrade", "head")
    assert tables(db_url) - before == new
    with engine.connect() as c:  # the migration creates exactly what the models describe
        for name in new:
            made, model = {x["name"]: x["nullable"] for x in sa.inspect(c).get_columns(name)}, Base.metadata.tables[name]
            assert made == {x.name: x.nullable for x in model.columns}, name
            assert {i["name"] for i in sa.inspect(c).get_indexes(name) if not i.get("duplicates_constraint")} == {i.name for i in model.indexes}, name
    with engine.begin() as c:
        insert(c, "privacy_legal_holds", id="h1", organization_id="org-a", employee_id="e1")
    engine.dispose()
    alembic(db_url, "downgrade", "0037_access_requests")
    assert tables(db_url) == before
    with engine.connect() as c:
        assert c.execute(sa.text("select first_name from hr_employees")).scalar_one() == "TEST DATA"
    engine.dispose()
    alembic(db_url, "upgrade", "head")
    assert new <= tables(db_url)


def test_an_older_version_does_not_start_on_0038(tmp_path):
    """docs/RELEASE_READINESS.md: the start script migrates first, and an older image does not know this revision."""
    url = f"sqlite:///{(tmp_path / 'newer.db').as_posix()}"
    alembic(url, "upgrade", "head")
    older = tmp_path / "older"
    shutil.copytree(ROOT / "migrations", older / "migrations", ignore=shutil.ignore_patterns("0038_*", "__pycache__"))
    shutil.copy(ROOT / "alembic.ini", older)
    env = {**os.environ, "ASAA_AP_DATABASE_URL": url, "ASAA_AP_ENVIRONMENT": "test", "PYTHONPATH": str(ROOT / "src")}
    started = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=older, env=env, capture_output=True, text=True)
    assert started.returncode != 0 and "0038_data_protection" in started.stderr
