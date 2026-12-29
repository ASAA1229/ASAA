"""Timesheet and expense controls: resubmission, stale versions, expense policy and isolation. All data is TEMPORARY / TEST DATA."""
import pytest

from tests.test_business_domains import act

URL = "/api/v1/workforce-finance"
STAFF = {"tms:timesheet:write", "tms:timesheet:read", "tms:timesheet:submit", "expense:claim:write", "expense:claim:read", "expense:claim:submit"}
LEAD = STAFF | {"tms:timesheet:read:all", "tms:timesheet:review", "expense:claim:read:all", "expense:claim:review", "expense:claim:reimburse", "expense:policy:read", "expense:policy:write",
                "expense:policy:approve"}


def sheet(hours="8.00", start="2026-11-02", end="2026-11-08", **extra):
    return {"period_start": start, "period_end": end, "entries": [{"work_date": start, "description": "TEST DATA", "hours": hours}], **extra}


def new_sheet(client, subject="asha", **kw):
    act(client, subject, STAFF)
    return client.post(f"{URL}/timesheets", json=sheet(**kw))


def step(client, kind, row, action, subject, perms=LEAD, **body):
    act(client, subject, perms)
    return client.post(f"{URL}/{kind}/{row['id']}/{action}", json={"reason": "checked", "expected_version": row["version"], **body})


def rejected_sheet(client):
    row = step(client, "timesheets", new_sheet(client).json(), "submit", "asha").json()
    return step(client, "timesheets", row, "review", "lead", decision="reject").json()


def test_rejected_timesheet_can_be_corrected_and_resubmitted(client):
    row = rejected_sheet(client)
    act(client, "asha", STAFF)
    edited = client.put(f"{URL}/timesheets/{row['id']}", json=sheet("6.50", expected_version=row["version"]))
    assert edited.status_code == 200 and edited.json()["total_hours"] == "6.50"
    again = step(client, "timesheets", edited.json(), "submit", "asha").json()
    assert step(client, "timesheets", again, "review", "lead", decision="approve").json()["status"] == "Approved"
    act(client, "asha", STAFF)
    assert client.put(f"{URL}/timesheets/{row['id']}", json=sheet(expected_version=again["version"] + 1)).status_code == 409


def test_a_rejected_timesheet_cannot_be_resubmitted_over_its_replacement(client):
    old = rejected_sheet(client)
    assert new_sheet(client).status_code == 201  # allowed: the earlier one was rejected
    r = step(client, "timesheets", old, "submit", "asha")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "timesheet_period_overlap"


def test_timesheet_review_guards(client):
    row = new_sheet(client).json()
    assert step(client, "timesheets", row, "submit", "lead").status_code == 409  # not the owner
    assert step(client, "timesheets", {**row, "version": 9}, "submit", "asha").json()["detail"]["code"] == "version_conflict"
    assert step(client, "timesheets", row, "review", "lead", decision="approve").status_code == 409  # still a draft
    sent = step(client, "timesheets", row, "submit", "asha").json()
    assert step(client, "timesheets", sent, "review", "asha", decision="approve").status_code == 403
    assert step(client, "timesheets", sent, "review", "lead").status_code == 422
    assert step(client, "timesheets", row, "review", "lead", decision="approve").status_code == 409  # stale version
    act(client, "outsider", LEAD, org="org-b")
    assert client.get(f"{URL}/timesheets").json() == []


def test_timesheet_list_scope(client):
    new_sheet(client, "asha")
    new_sheet(client, "ravi")
    assert {t["employee_subject"] for t in client.get(f"{URL}/timesheets").json()} == {"ravi"}
    act(client, "lead", LEAD)
    assert len(client.get(f"{URL}/timesheets", params={"status": "Draft"}).json()) == 2


@pytest.mark.parametrize("hours,status", [("0.01", 201), ("24", 201), ("24.01", 422), ("0", 422), ("1.005", 422)])
def test_hours_boundaries(client, hours, status):
    assert new_sheet(client, hours=hours).status_code == status


def claim(client, amount="100.00", subject="asha", **extra):
    act(client, subject, STAFF)
    r = client.post(f"{URL}/expenses", json={"expense_date": "2026-11-04", "category_code": "TRAVEL", "description": "TEST DATA", "amount": amount, "currency": "INR", **extra})
    assert r.status_code == 201, r.text
    return r.json()


def policy(client, approve=True, **rule):
    act(client, "lead", LEAD)
    r = client.put(f"{URL}/expense-policies/TRAVEL", json={"currency": "inr", **rule})
    assert r.status_code == 200, r.text
    if approve:
        act(client, "director", LEAD)
        assert client.post(f"{URL}/expense-policies/TRAVEL/approve").json()["enforced"] is True


@pytest.mark.parametrize("amount,receipt,violations", [("500.00", "r1", None), ("500.01", "r1", ["amount_exceeds_category_limit"]), ("100.00", None, None),
                                                       ("100.01", None, ["receipt_required"]), ("600.00", None, ["amount_exceeds_category_limit", "receipt_required"])])
def test_blocking_expense_policy_boundaries(client, amount, receipt, violations):
    policy(client, max_amount="500.00", receipt_required_above="100.00", on_violation="block")
    r = step(client, "expenses", claim(client, amount, receipt_reference=receipt), "submit", "asha")
    assert (r.status_code, r.json().get("detail", {}).get("violations") if violations else None) == ((409, violations) if violations else (200, None))


def test_flagging_policy_lets_the_claim_through_with_a_visible_flag(client):
    policy(client, max_amount="50.00")
    r = step(client, "expenses", claim(client), "submit", "asha")
    assert r.status_code == 200 and [f["rule"] for f in r.json()["policy_flags"]] == ["amount_exceeds_category_limit"]


def test_policy_is_enforced_only_after_independent_approval(client):
    policy(client, approve=False, max_amount="1.00", on_violation="block")
    assert client.post(f"{URL}/expense-policies/TRAVEL/approve").json()["detail"]["code"] == "maker_cannot_approve_own_policy"
    assert step(client, "expenses", claim(client), "submit", "asha").status_code == 200
    policy(client, max_amount="1.00", on_violation="block")
    assert client.post(f"{URL}/expense-policies/TRAVEL/approve").json()["detail"]["code"] == "policy_already_approved"
    assert client.post(f"{URL}/expense-policies/NONE/approve").status_code == 404
    assert client.put(f"{URL}/expense-policies/TRAVEL", json={"currency": "INR"}).json()["detail"]["code"] == "rule_has_no_limit"
    assert client.get(f"{URL}/expense-policies").json()["rules"][0]["enforced"] is True


def test_a_repeated_claim_is_flagged_as_a_possible_duplicate(client):
    first = step(client, "expenses", claim(client, merchant="Cab Co"), "submit", "asha").json()
    assert first["policy_flags"] is None
    second = step(client, "expenses", claim(client, merchant="Cab Co"), "submit", "asha").json()
    assert [f["rule"] for f in second["policy_flags"]] == ["possible_duplicate_claim"]


def test_expense_edit_review_and_reimbursement_guards(client):
    row = claim(client)
    edit = {"expense_date": "2026-11-05", "category_code": "TRAVEL", "description": "TEST DATA fixed", "amount": "90.00", "expected_version": row["version"]}
    act(client, "ravi", STAFF)
    assert client.put(f"{URL}/expenses/{row['id']}", json=edit).status_code == 409
    act(client, "asha", STAFF)
    assert client.put(f"{URL}/expenses/{row['id']}", json={**edit, "expected_version": 9}).json()["detail"]["code"] == "version_conflict"
    row = client.put(f"{URL}/expenses/{row['id']}", json=edit).json()
    assert row["amount"] == "90.00"
    pay = lambda r, who: step_pay(client, r, who)
    row = step(client, "expenses", row, "submit", "asha").json()
    assert pay(row, "lead").status_code == 409  # not approved
    assert step(client, "expenses", row, "review", "asha", decision="approve").status_code == 403
    assert step(client, "expenses", row, "review", "lead").status_code == 422
    row = step(client, "expenses", row, "review", "lead", decision="approve").json()
    assert pay(row, "asha").status_code == 403
    paid = pay(row, "payroll").json()
    assert paid["status"] == "Reimbursement Recorded"
    assert pay(paid, "payroll").status_code == 409  # never paid twice


def step_pay(client, row, subject):
    act(client, subject, LEAD)
    return client.post(f"{URL}/expenses/{row['id']}/reimburse", json={"reimbursement_reference": "PAY-1", "expected_version": row["version"]})
