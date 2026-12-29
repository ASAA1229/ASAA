"""Time zones: a person's own zone decides their work day, meetings carry a time and a zone, unknown zones are refused. TEST DATA only."""
import pytest
from sqlalchemy import create_engine, inspect, text

from asaa_people.models import Employee
from test_attendance import DAY, HR, SELF, URL, act, clock, db, staff  # noqa: F401  (fixtures)
from test_migration_rollback import alembic, db_url, insert  # noqa: F401  (db_url is a fixture)


def set_zone(db, employee_id, zone):  # noqa: F811
    db.get(Employee, employee_id).time_zone = zone
    db.commit()


@pytest.mark.parametrize("zone,day", [(None, "2026-03-11"), ("America/New_York", "2026-03-10"), ("Asia/Tokyo", "2026-03-11")])
def test_clock_in_uses_the_day_where_the_person_works(client, db, staff, clock, zone, day):  # noqa: F811
    set_zone(db, staff["asha"], zone)
    act(client, "asha", SELF)
    clock("2026-03-10T20:00:00")  # 01:30 next day in India, 16:00 the same day in New York, 05:00 next day in Tokyo
    assert client.post(f"{URL}/clock-in").json()["work_date"] == day


def test_a_personal_zone_works_without_an_organization_zone(client, db, staff, clock):  # noqa: F811
    from asaa_governance.administration import OrganizationProfile
    db.query(OrganizationProfile).filter_by(organization_id="org-a").one().timezone = None
    set_zone(db, staff["asha"], "Europe/London")
    clock(f"{DAY}T09:00:00")
    act(client, "asha", SELF)
    assert client.post(f"{URL}/clock-in").status_code == 201
    act(client, "ravi", SELF)
    assert client.post(f"{URL}/clock-in").json()["detail"]["code"] == "policy_not_configured"


def test_summary_does_not_call_a_day_missed_before_it_ends_for_that_person(client, db, staff, clock, monkeypatch):  # noqa: F811
    import datetime as dt
    import asaa_ap.org_time as org_time

    class Frozen(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return dt.datetime(2026, 3, 10, 20, 0, tzinfo=dt.timezone.utc)  # already 11 March in India

    monkeypatch.setattr(org_time, "datetime", Frozen)
    set_zone(db, staff["asha"], "America/New_York")
    act(client, "hr", HR)
    shift = client.post(f"{URL}/shifts", json={"code": "GEN", "name": "General", "start_time": "09:00", "end_time": "18:00", "break_minutes": 0, "work_arrangement": "Remote"}).json()
    for who in ("asha", "ravi"):
        r = client.put(f"{URL}/roster", json={"employee_id": staff[who], "shift_id": shift["id"], "work_date": DAY})
        assert r.status_code == 200, r.text
    rows = client.get(f"{URL}/summary?date_from={DAY}&date_to={DAY}").json()["employees"]
    assert {r["employee_id"]: r["days_without_attendance"] for r in rows} == {staff["asha"]: 0, staff["ravi"]: 1}


def test_employee_zone_is_saved_changed_cleared_and_checked(client):
    body = {"first_name": "Asha", "last_name": "Rao", "employment_type": "Employee"}
    made = client.post("/api/v1/hr/employees", json={**body, "time_zone": "Asia/Kolkata"}).json()
    assert made["time_zone"] == "Asia/Kolkata"
    path = f"/api/v1/hr/employees/{made['id']}"
    assert client.patch(path, json={"time_zone": "Europe/London"}).status_code == 200
    assert client.patch(path, json={"preferred_name": "A"}).status_code == 200
    assert client.get(path).json()["time_zone"] == "Europe/London"  # an unrelated change leaves it alone
    client.patch(path, json={"time_zone": None})
    assert client.get(path).json()["time_zone"] is None
    for bad in ("India", "../etc/passwd", "", "Asia"):
        assert client.post("/api/v1/hr/employees", json={**body, "time_zone": bad}).status_code == 422, bad
        assert client.patch(path, json={"time_zone": bad}).status_code == 422, bad


def test_several_employees_may_have_no_code(client):
    for name in ("One", "Two"):
        made = client.post("/api/v1/hr/employees", json={"first_name": name, "last_name": "Test", "employment_type": "Employee", "employee_code": ""})
        assert made.status_code == 201, made.text
        changed = client.patch(f"/api/v1/hr/employees/{made.json()['id']}", json={"employee_code": " ", "work_phone": "1"})
        assert changed.status_code == 200, changed.text
        assert changed.json()["employee_code"] is None


def test_organization_profile_refuses_an_unknown_zone(client):
    url = "/api/v1/administration/profile"
    act(client, "owner", {"organization:profile:read", "organization:profile:write"})
    assert client.put(url, json={"display_name": "Org A", "timezone": "Hyderabad"}).status_code == 422
    row = client.put(url, json={"display_name": "Org A", "timezone": "Asia/Kolkata"}).json()
    assert client.patch(url, json={"expected_version": row["version"], "timezone": "nowhere"}).status_code == 422
    assert client.patch(url, json={"expected_version": row["version"], "timezone": "Europe/Paris"}).json()["timezone"] == "Europe/Paris"


@pytest.mark.parametrize("extra,status", [
    ({}, 201), ({"start_time": "15:30", "time_zone": "Asia/Kolkata", "duration_minutes": 30}, 201),
    ({"start_time": "25:00"}, 422), ({"start_time": "9:00"}, 422), ({"time_zone": "India"}, 422)])
def test_meeting_records_accept_a_time_and_zone(client, extra, status):
    act(client, "maker", {"register:meeting:read", "register:meeting:write"})
    r = client.post("/api/v1/registers/meeting", json={"code": "MTG-1", "title": "TEST DATA call", "data": {"meeting_date": DAY, **extra}})
    assert r.status_code == status, r.text
    if status == 201:
        assert r.json()["data"] == {"meeting_date": DAY, **extra}


def test_0036_keeps_employees_and_can_be_undone(db_url):  # noqa: F811
    def columns():
        engine = create_engine(db_url)
        try:
            return {c["name"] for c in inspect(engine).get_columns("hr_employees")}
        finally:
            engine.dispose()

    alembic(db_url, "upgrade", "0035_general_ledger")
    engine = create_engine(db_url)
    with engine.begin() as c:
        insert(c, "hr_employees", id="e1", organization_id="org-a", first_name="TEST", last_name="DATA", employment_type="Employee", status="Active")
    alembic(db_url, "upgrade", "0036_employee_time_zone")
    assert "time_zone" in columns()
    with engine.connect() as c:
        assert c.execute(text("select first_name, time_zone from hr_employees")).one() == ("TEST", None)
    alembic(db_url, "downgrade", "0035_general_ledger")
    assert "time_zone" not in columns()
    with engine.connect() as c:
        assert c.execute(text("select count(*) from hr_employees")).scalar() == 1
    engine.dispose()
    alembic(db_url, "upgrade", "head")
    assert "time_zone" in columns()
