"""Attendance: clock events, overtime, corrections, rosters, holidays, policy and summary. All data is TEMPORARY / TEST DATA."""
from datetime import date, datetime, timedelta, timezone

import pytest

import asaa_attendance.api as attendance
from asaa_ap.database import get_db
from asaa_ap.models import AuditEvent
from asaa_ap.security import Principal, get_principal
from asaa_governance.administration import OrganizationProfile
from asaa_identity.models import IdentitySubjectLink
from asaa_people.models import Employee, LeaveRequest

URL = "/api/v1/attendance"
SELF = {"attendance:clock", "attendance:record:read", "attendance:correction:request", "attendance:correction:read"}
HR = SELF | {"attendance:record:read:all", "attendance:overtime:review", "attendance:correction:review", "attendance:shift:read", "attendance:shift:write", "attendance:roster:read",
             "attendance:roster:write", "attendance:holiday:read", "attendance:holiday:write", "attendance:policy:read", "attendance:policy:write", "attendance:policy:approve"}
DAY = "2026-03-10"


def act(client, subject, perms=HR, org="org-a"):
    client.app.dependency_overrides[get_principal] = lambda: Principal(subject, org, frozenset(perms))


@pytest.fixture
def db(client):
    yield from client.app.dependency_overrides[get_db]()


@pytest.fixture
def clock(monkeypatch):
    """Sets the time seen by clock-in and clock-out."""
    def at(value: str):
        monkeypatch.setattr(attendance, "now", lambda: datetime.fromisoformat(value).replace(tzinfo=timezone.utc))
    return at


@pytest.fixture
def staff(client, db):
    """Two linked active employees in org-a (zone Asia/Kolkata) and one in org-b."""
    for org in ("org-a", "org-b"):
        db.add(OrganizationProfile(organization_id=org, display_name="TEST DATA", timezone="Asia/Kolkata", updated_by="t"))
    ids = {}
    for name, org in (("asha", "org-a"), ("ravi", "org-a"), ("zoe", "org-b")):
        e = Employee(organization_id=org, first_name=name, last_name="Test", employment_type="Full-time", status="Active", created_by="t")
        db.add(e)
        db.flush()
        db.add(IdentitySubjectLink(organization_id=org, employee_id=e.id, subject=name, created_by="t"))
        ids[name] = e.id
    db.commit()
    return ids


def work(client, clock, subject, start, end):
    act(client, subject, SELF)
    clock(start)
    r = client.post(f"{URL}/clock-in")
    assert r.status_code == 201, r.text
    clock(end)
    r = client.post(f"{URL}/clock-out")
    assert r.status_code == 200, r.text
    return r.json()


def approved_policy(client, minutes):
    act(client, "maker")
    assert client.put(f"{URL}/policy", json={"overtime_threshold_minutes": minutes}).status_code == 200
    act(client, "checker")
    assert client.post(f"{URL}/policy/approve").status_code == 200


def correction(client, subject="asha", start=f"{DAY}T03:30:00Z", end=f"{DAY}T11:30:00Z", **extra):
    act(client, subject, SELF)
    return client.post(f"{URL}/corrections", json={"work_date": DAY, "requested_clock_in": start, "requested_clock_out": end, "reason": "forgot to clock", **extra})


def review(client, correction_id, decision="approve", subject="hr"):
    act(client, subject)
    return client.post(f"{URL}/corrections/{correction_id}/review", json={"decision": decision, "reason": "checked"})


def records(client, **params):
    act(client, "hr")
    return client.get(f"{URL}/records", params={"date_from": "2026-03-01", "date_to": "2026-03-31", **params}).json()


# ---- clock events ----

def test_clock_in_and_out_records_minutes_and_audit(client, db, staff, clock):
    r = work(client, clock, "asha", f"{DAY}T03:30:00", f"{DAY}T11:30:59")
    assert (r["worked_minutes"], r["overtime_minutes"], r["overtime_status"], r["work_date"]) == (480, 0, "None", DAY)
    assert {a.action for a in db.query(AuditEvent).filter_by(entity_id=r["id"])} == {"attendance.clock_in", "attendance.clock_out"}


def test_work_date_is_the_company_date_not_utc(client, staff, clock):
    act(client, "asha", SELF)
    clock("2026-03-10T19:00:00")  # 00:30 on 11 March in India
    assert client.post(f"{URL}/clock-in").json()["work_date"] == "2026-03-11"


def test_clock_state_transitions(client, staff, clock):
    act(client, "asha", SELF)
    clock(f"{DAY}T03:30:00")
    assert client.post(f"{URL}/clock-out").json()["detail"]["code"] == "not_clocked_in"
    assert client.post(f"{URL}/clock-in").status_code == 201
    assert client.post(f"{URL}/clock-in").json()["detail"]["code"] == "already_clocked_in"


@pytest.mark.parametrize("hours,seconds,status", [(24, 0, 200), (24, 1, 409)])
def test_open_record_limit_is_24_hours(client, staff, clock, hours, seconds, status):
    act(client, "asha", SELF)
    clock(f"{DAY}T00:00:00")
    client.post(f"{URL}/clock-in")
    clock((datetime.fromisoformat(f"{DAY}T00:00:00") + timedelta(hours=hours, seconds=seconds)).isoformat())
    assert client.post(f"{URL}/clock-out").status_code == status
    assert (records(client)[0]["clock_out"] is None) == (status == 409)


def test_clock_in_needs_link_active_employee_and_time_zone(client, db, staff):
    act(client, "stranger", SELF)
    assert client.post(f"{URL}/clock-in").json()["detail"]["code"] == "no_employee_link"
    db.get(Employee, staff["ravi"]).status = "Exited"
    db.query(OrganizationProfile).filter_by(organization_id="org-a").one().timezone = None
    db.commit()
    act(client, "ravi", SELF)
    assert client.post(f"{URL}/clock-in").json()["detail"]["code"] == "employee_not_active"
    act(client, "asha", SELF)
    assert client.post(f"{URL}/clock-in").json()["detail"]["code"] == "policy_not_configured"


# ---- overtime ----

@pytest.mark.parametrize("end,overtime,status", [("11:30", 0, "None"), ("11:31", 1, "Pending"), ("13:30", 120, "Pending")])
def test_overtime_starts_one_minute_after_the_approved_threshold(client, staff, clock, end, overtime, status):
    approved_policy(client, 480)
    r = work(client, clock, "asha", f"{DAY}T03:30:00", f"{DAY}T{end}:00")
    assert (r["overtime_minutes"], r["overtime_status"]) == (overtime, status)


def test_unapproved_policy_never_computes_overtime(client, staff, clock):
    act(client, "maker")
    assert client.get(f"{URL}/policy").json()["overtime_enabled"] is False
    client.put(f"{URL}/policy", json={"overtime_threshold_minutes": 60})
    assert client.post(f"{URL}/policy/approve").json()["detail"]["code"] == "maker_cannot_approve_own_policy"
    assert work(client, clock, "asha", f"{DAY}T03:30:00", f"{DAY}T11:30:00")["overtime_minutes"] == 0


def test_changing_an_approved_policy_needs_a_new_approval(client, staff):
    act(client, "checker")
    assert client.post(f"{URL}/policy/approve").status_code == 404
    approved_policy(client, 480)
    assert client.post(f"{URL}/policy/approve").json()["detail"]["code"] == "policy_already_approved"
    act(client, "maker")
    body = client.put(f"{URL}/policy", json={"overtime_threshold_minutes": 1}).json()
    assert body["status"] == "Pending Approval" and body["approved_by"] is None and body["overtime_enabled"] is False


def test_overtime_review_is_independent_and_happens_once(client, staff, clock):
    approved_policy(client, 60)
    r = work(client, clock, "asha", f"{DAY}T03:30:00", f"{DAY}T05:30:00")
    path, body = f"{URL}/records/{r['id']}/overtime-review", {"decision": "approve", "reason": "release night"}
    act(client, "asha")
    assert client.post(path, json=body).status_code == 403
    act(client, "zoe", org="org-b")
    assert client.post(path, json=body).status_code == 404
    act(client, "hr")
    assert client.post(path, json=body).json()["overtime_status"] == "Approved"
    assert client.post(path, json=body).json()["detail"]["code"] == "no_pending_overtime"


# ---- corrections ----

def test_correction_for_a_missed_day_creates_a_record_after_independent_review(client, staff):
    c = correction(client).json()
    assert records(client) == []
    assert review(client, c["id"], subject="asha").status_code == 403
    assert review(client, c["id"]).json()["status"] == "Approved"
    assert review(client, c["id"]).json()["detail"]["code"] == "correction_not_pending"
    row, = records(client)
    assert (row["source"], row["worked_minutes"], row["work_date"]) == ("correction", 480, DAY)


def test_rejected_correction_changes_nothing(client, staff, clock):
    before = work(client, clock, "asha", f"{DAY}T03:30:00", f"{DAY}T09:30:00")
    c = correction(client, record_id=before["id"]).json()
    assert review(client, c["id"], "reject").json()["status"] == "Rejected"
    assert records(client)[0]["worked_minutes"] == 360


def test_correction_of_a_record_replaces_it_and_resets_approved_overtime(client, staff, clock):
    approved_policy(client, 60)
    r = work(client, clock, "asha", f"{DAY}T03:30:00", f"{DAY}T05:30:00")
    act(client, "hr")
    client.post(f"{URL}/records/{r['id']}/overtime-review", json={"decision": "approve", "reason": "release night"})
    assert review(client, correction(client, record_id=r["id"]).json()["id"]).status_code == 200
    row, = records(client)
    assert (row["worked_minutes"], row["overtime_minutes"], row["overtime_status"]) == (480, 420, "Pending")


def test_correction_applies_the_approved_work_date(client, staff, clock):
    r = work(client, clock, "asha", "2026-03-09T20:00:00", "2026-03-09T21:00:00")  # recorded as 10 March in India
    act(client, "asha", SELF)
    c = client.post(f"{URL}/corrections", json={"record_id": r["id"], "work_date": "2026-03-09", "requested_clock_in": "2026-03-09T03:30:00Z",
                                                "requested_clock_out": "2026-03-09T11:30:00Z", "reason": "worked the day before"}).json()
    assert review(client, c["id"]).status_code == 200
    assert [x["work_date"] for x in records(client)] == ["2026-03-09"]


def test_correction_cannot_double_count_time_already_recorded(client, staff, clock):
    work(client, clock, "asha", f"{DAY}T03:30:00", f"{DAY}T11:30:00")
    c = correction(client, start=f"{DAY}T04:00:00Z").json()  # no record_id, overlaps the existing record
    r = review(client, c["id"])
    assert r.status_code == 409 and r.json()["detail"]["code"] == "overlaps_existing_record"
    assert [x["worked_minutes"] for x in records(client)] == [480]
    assert review(client, c["id"], "reject").status_code == 200  # still pending, so it can be rejected


def test_correction_cannot_overlap_an_open_record_but_may_touch_or_belong_to_someone_else(client, staff, clock):
    work(client, clock, "ravi", f"{DAY}T03:30:00", f"{DAY}T11:30:00")
    act(client, "asha", SELF)
    clock(f"{DAY}T11:30:00")
    client.post(f"{URL}/clock-in")
    late = correction(client, start=f"{DAY}T12:00:00Z", end=f"{DAY}T13:00:00Z").json()
    assert review(client, late["id"]).status_code == 409
    assert review(client, correction(client).json()["id"]).status_code == 200  # ends exactly when the open record starts


@pytest.mark.parametrize("start,end,reason", [
    (f"{DAY}T11:30:00Z", f"{DAY}T11:30:00Z", "zero length"), (f"{DAY}T11:30:00Z", f"{DAY}T03:30:00Z", "reversed"),
    (f"{DAY}T00:00:00Z", "2026-03-11T00:00:01Z", "over 24 hours"), ("yesterday", f"{DAY}T03:30:00Z", "not a time"),
])
def test_invalid_correction_intervals_are_refused(client, staff, start, end, reason):
    assert correction(client, start=start, end=end).status_code == 422, reason


def test_corrections_are_private_to_requester_and_organization(client, staff, clock):
    r = work(client, clock, "asha", f"{DAY}T03:30:00", f"{DAY}T04:30:00")
    assert correction(client, "ravi", record_id=r["id"]).status_code == 404
    c = correction(client, record_id=r["id"]).json()
    assert [x["id"] for x in client.get(f"{URL}/corrections").json()] == [c["id"]]
    act(client, "ravi", SELF)
    assert client.get(f"{URL}/corrections").json() == []
    act(client, "hr")
    assert len(client.get(f"{URL}/corrections", params={"status": "Pending"}).json()) == 1
    assert client.get(f"{URL}/corrections", params={"status": "Approved"}).json() == []
    act(client, "zoe", org="org-b")
    assert client.post(f"{URL}/corrections/{c['id']}/review", json={"decision": "approve", "reason": "x-org"}).status_code == 404


def test_records_are_scoped_to_self_without_the_read_all_permission(client, staff, clock):
    for who in ("asha", "ravi"):
        work(client, clock, who, f"{DAY}T03:30:00", f"{DAY}T04:30:00")
    act(client, "asha", SELF)
    query = {"date_from": DAY, "date_to": DAY}
    assert {r["employee_id"] for r in client.get(f"{URL}/records", params=query).json()} == {staff["asha"]}
    assert client.get(f"{URL}/records", params={**query, "employee_id": staff["ravi"]}).status_code == 403
    assert client.get(f"{URL}/records", params={"date_from": DAY, "date_to": "2026-03-09"}).status_code == 422
    assert len(records(client)) == 2 and len(records(client, employee_id=staff["ravi"])) == 1
    act(client, "hr")
    assert client.get(f"{URL}/records", params={**query, "employee_id": staff["zoe"]}).status_code == 404


# ---- shifts, roster, holidays, summary ----

def make_shift(client, code="DAY", **extra):
    act(client, "hr")
    return client.post(f"{URL}/shifts", json={"code": code, "name": "Day shift", "start_time": "09:00", "end_time": "18:00", "break_minutes": 60, **extra})


def roster(client, employee_id, shift_id, day=DAY):
    act(client, "hr")
    return client.put(f"{URL}/roster", json={"employee_id": employee_id, "shift_id": shift_id, "work_date": day})


def test_shift_lifecycle_and_validation(client, staff):
    s = make_shift(client).json()
    assert make_shift(client).json()["detail"]["code"] == "shift_code_exists"
    assert make_shift(client, "bad code").status_code == 422
    assert make_shift(client, "LONG", break_minutes=481).status_code == 422
    assert client.post(f"{URL}/shifts/missing/retire").status_code == 404
    assert client.post(f"{URL}/shifts/{s['id']}/retire").json()["status"] == "Retired"
    assert client.get(f"{URL}/shifts").json() == []
    assert len(client.get(f"{URL}/shifts", params={"include_retired": True}).json()) == 1
    assert roster(client, staff["asha"], s["id"]).status_code == 404


def test_rostered_break_is_deducted_from_worked_time(client, staff, clock):
    roster(client, staff["asha"], make_shift(client).json()["id"])
    assert work(client, clock, "asha", f"{DAY}T03:30:00", f"{DAY}T12:30:00")["worked_minutes"] == 480
    assert work(client, clock, "asha", f"{DAY}T13:00:00", f"{DAY}T13:30:00")["worked_minutes"] == 0  # never negative


def test_roster_rules_and_reassignment(client, db, staff):
    day, night = make_shift(client).json()["id"], make_shift(client, "NIGHT").json()["id"]
    first = roster(client, staff["asha"], day).json()
    second = roster(client, staff["asha"], night).json()
    assert second["id"] == first["id"] and second["shift_id"] == night
    assert roster(client, staff["zoe"], day).status_code == 404
    db.add(LeaveRequest(organization_id="org-a", employee_id=staff["ravi"], leave_category="Annual", start_date=date(2026, 3, 9), end_date=date(2026, 3, 11), status="Approved", created_by="t"))
    db.commit()
    assert roster(client, staff["ravi"], day).json()["detail"]["code"] == "employee_on_approved_leave"
    client.post(f"{URL}/holidays", json={"holiday_date": "2026-03-20", "name": "Festival"})
    client.post(f"{URL}/holidays", json={"holiday_date": "2026-03-21", "name": "Optional day", "optional": True})
    assert roster(client, staff["asha"], day, "2026-03-20").json()["detail"]["code"] == "date_is_holiday"
    assert roster(client, staff["asha"], day, "2026-03-21").status_code == 200
    span = {"date_from": "2026-03-01", "date_to": "2026-03-31"}
    assert len(client.get(f"{URL}/roster", params=span).json()) == 2
    assert client.get(f"{URL}/roster", params={**span, "employee_id": staff["ravi"]}).json() == []
    assert client.get(f"{URL}/roster", params={"date_from": "2026-01-01", "date_to": "2026-04-04"}).status_code == 422
    assert client.delete(f"{URL}/roster/{first['id']}").status_code == 204
    assert client.delete(f"{URL}/roster/{first['id']}").status_code == 404


def test_holiday_lifecycle(client, staff):
    act(client, "hr")
    h = client.post(f"{URL}/holidays", json={"holiday_date": "2026-01-26", "name": "Republic Day"}).json()
    assert client.post(f"{URL}/holidays", json={"holiday_date": "2026-01-26", "name": "Republic Day"}).json()["detail"]["code"] == "holiday_exists"
    assert len(client.get(f"{URL}/holidays", params={"year": 2026}).json()) == 1
    assert client.get(f"{URL}/holidays", params={"year": 2027}).json() == []
    act(client, "zoe", org="org-b")
    assert client.get(f"{URL}/holidays").json() == [] and client.delete(f"{URL}/holidays/{h['id']}").status_code == 404
    act(client, "hr")
    assert client.delete(f"{URL}/holidays/{h['id']}").status_code == 204


def test_summary_counts_absence_only_for_past_unexcused_rostered_days(client, db, staff, clock, monkeypatch):
    monkeypatch.setattr(attendance, "org_today_or_none", lambda *_: date(2026, 3, 13))
    shift = make_shift(client).json()["id"]
    for day in ("2026-03-10", "2026-03-11", "2026-03-12", "2026-03-13"):
        roster(client, staff["asha"], shift, day)
    approved_policy(client, 60)
    work(client, clock, "asha", f"{DAY}T03:30:00", f"{DAY}T06:30:00")  # present; 180 - 60 break = 120, 60 of it overtime
    db.add(LeaveRequest(organization_id="org-a", employee_id=staff["asha"], leave_category="Sick", start_date=date(2026, 3, 11), end_date=date(2026, 3, 11), status="Approved", created_by="t"))
    db.commit()
    act(client, "asha", SELF)
    body = client.get(f"{URL}/summary", params={"date_from": "2026-03-01", "date_to": "2026-03-31"}).json()
    assert body["employees"] == [{"employee_id": staff["asha"], "worked_minutes": 120, "rostered_days": 4, "days_without_attendance": 1,
                                  "overtime_pending_minutes": 60, "overtime_approved_minutes": 0, "open_records": 0}]
    assert client.get(f"{URL}/summary", params={"date_from": "2026-01-01", "date_to": "2026-12-31"}).status_code == 422


@pytest.mark.parametrize("method,path", [("post", "/shifts"), ("put", "/roster"), ("post", "/holidays"), ("put", "/policy"), ("post", "/policy/approve"),
                                         ("post", "/records/x/overtime-review"), ("post", "/corrections/x/review")])
def test_self_service_users_cannot_administer(client, staff, method, path):
    act(client, "asha", SELF)
    assert client.request(method, URL + path, json={}).status_code == 403
