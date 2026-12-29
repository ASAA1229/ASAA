"""Sign-in access: requests and approval, the Auth0 adapter against a small fake tenant, the paused e-mail domain, and the role catalogue."""
import json
import re
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, select

from asaa_ap.config import Settings
from asaa_ap.models import AuditEvent
from asaa_ap.security import Principal, get_principal
from asaa_identity import access, runner, service
from asaa_identity.access_roles import ACCESS_ROLES, OWNER_ONLY
from asaa_identity.auth0 import Auth0Client, Auth0IdentityProvider
from asaa_identity.bootstrap import register_configured_providers
from asaa_identity.models import AccessRequest, IdentitySubjectLink
from asaa_identity.provider import AuthenticationProviderError, TransientProviderError, resolve_provider
from asaa_people.models import Employee
from asaa_ap.database import Base, get_db
from test_migration_rollback import alembic, db_url  # noqa: F401

HR = ACCESS_ROLES["hr"].permissions
OWNER = HR | OWNER_ONLY
A = "/api/v1/access"


def act(client, subject, perms, org="org-a"):
    client.app.dependency_overrides[get_principal] = lambda: Principal(subject, org, frozenset(perms))


@pytest.fixture
def db(client):
    yield from client.app.dependency_overrides[get_db]()


class FakeAuth0:
    """The part of the Management API that the adapter uses, with Auth0's status codes."""

    def __init__(self):
        self.roles = {f"rol_{r.key}": r.provider_role for r in ACCESS_ROLES.values()} | {"rol_owner": "ASAA Owner"}
        self.users, self.members, self.invitations, self.calls, self.fail = {}, {}, {}, [], []
        self.secret, self.tokens = "s3cret-value", 0

    def add(self, subject, email, *roles, member=True, verified=True):
        self.users[subject] = {"user_id": subject, "email": email, "email_verified": verified}
        if member:
            self.members[subject] = set(roles)

    def accept(self, email, subject):
        [(key, item)] = [(k, i) for k, i in self.invitations.items() if i["invitee"]["email"] == email]
        self.add(subject, email, *item["roles"])
        del self.invitations[key]

    def __call__(self, method, url, headers, body, timeout):
        parsed = urllib.parse.urlparse(url)
        assert parsed.netloc == "tenant.example.auth0.com" and parsed.scheme == "https"
        body = json.loads(body) if body else None
        if self.fail:
            return self.fail.pop(0), {}, b"{}"
        if parsed.path == "/oauth/token":
            self.tokens += 1
            return (200, {}, b'{"access_token":"tok","expires_in":86400}') if body["client_secret"] == self.secret else (401, {}, b"{}")
        assert headers["Authorization"] == "Bearer tok"
        path = [urllib.parse.unquote(p) for p in parsed.path.removeprefix("/api/v2/").split("/")]
        self.calls.append((method, "/".join(path)))
        query = dict(urllib.parse.parse_qsl(parsed.query))
        status, out = self.route(method, path, query, body)
        return status, {}, json.dumps(out).encode() if out is not None else b""

    def route(self, method, path, query, body):
        if path == ["roles"]:
            return 200, [{"id": i, "name": n} for i, n in self.roles.items()] if query["page"] == "0" else []
        if path == ["users-by-email"]:
            return 200, [u for u in self.users.values() if u["email"] == query["email"]]
        if path[0] == "users" and path[2] == "organizations":
            return 200, [{"id": "org-a"}] if path[1] in self.members else []
        if path[0] == "users":
            return (202, None) if path[1] in self.users else (404, {})
        assert path[:2] == ["organizations", "org-a"]
        if path[2] == "invitations":
            if method == "POST":
                key = f"uinv_{len(self.calls)}"
                self.invitations[key] = {"id": key, "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=body["ttl_sec"])).isoformat().replace("+00:00", "Z"), **body}
                return 201, self.invitations[key]
            if method == "DELETE":
                return (204, None) if self.invitations.pop(path[3], None) else (404, {})
            return 200, list(self.invitations.values())
        if len(path) == 3:
            for subject in (body or {}).get("members", []):
                if method == "POST":
                    self.members[subject] = set()
                else:
                    self.members.pop(subject, None)
            return (204, None) if body else (200, [{"user_id": s} for s in self.members])
        held = self.members.get(path[3])
        if held is None:
            return 404, {}
        if method == "GET":
            return 200, [{"id": r, "name": self.roles[r]} for r in sorted(held)]
        (held.update if method == "POST" else held.difference_update)(body["roles"])
        return 204, None


@pytest.fixture
def auth0():
    return FakeAuth0()


@pytest.fixture
def provider(auth0):
    return Auth0IdentityProvider(Auth0Client("tenant.example.auth0.com", "m2m", auth0.secret, transport=auth0), "org-a", "portal-client", "con_google")


def hire(client, first="Asha", email="asha@personal.test"):
    made = client.post("/api/v1/hr/employees", json={"first_name": first, "last_name": "Rao", "work_email": email, "employment_type": "Employee"})
    assert made.status_code == 201, made.text
    return made.json()["id"]


def ask(client, employee_id, role="employee", **extra):
    return client.post(f"{A}/requests", json={"employee_id": employee_id, "role_key": role, **extra})


def state(client, request_id):
    return next(r for r in client.get(f"{A}/requests").json() if r["id"] == request_id)


# ---- request and approval ----------------------------------------------------------------------------------------------

def test_basic_access_needs_no_approval_and_other_roles_wait_for_the_owner(client):
    act(client, "hr", HR)
    assert ask(client, hire(client)).json()["status"] == "Approved"
    ravi = hire(client, "Ravi", "ravi@personal.test")
    waiting = ask(client, ravi, "finance").json()
    assert waiting["status"] == "Pending Approval"
    assert client.post(f"{A}/requests/{waiting['id']}/review", json={"decision": "approve"}).status_code == 403  # HR cannot approve
    assert ask(client, ravi).status_code == 409  # one open request at a time
    act(client, "owner", OWNER)
    assert client.post(f"{A}/requests/{waiting['id']}/review", json={"decision": "approve"}).json()["status"] == "Approved"
    assert client.post(f"{A}/requests/{waiting['id']}/review", json={"decision": "reject"}).status_code == 409
    assert ask(client, hire(client, "Mia", "mia@personal.test"), "manager").json()["status"] == "Approved"  # the owner asking is the approval


def test_nobody_decides_about_their_own_access(client, db):
    act(client, "hr", HR)
    me = hire(client)
    db.add(IdentitySubjectLink(organization_id="org-a", employee_id=me, subject="hr", created_by="t"))
    db.commit()
    assert ask(client, me, "finance").status_code == 403
    act(client, "other-hr", HR)
    request_id = ask(client, me, "finance").json()["id"]
    act(client, "hr", OWNER)
    assert client.post(f"{A}/requests/{request_id}/review", json={"decision": "approve"}).status_code == 403


def test_refused_requests(client, db):
    act(client, "hr", HR)
    asha = hire(client)
    assert ask(client, asha, "owner").status_code == 422  # not a role ASAA gives out
    assert ask(client, hire(client, "Nomail", None)).status_code == 422
    for bad in ("nope", "a@b", "a b@c.test", "a@b@c.test"):
        assert ask(client, asha, email=bad).status_code == 422, bad
    assert ask(client, asha).status_code == 201
    assert ask(client, hire(client, "Copy", "ASHA@personal.test")).status_code == 409  # same address, other person
    gone = hire(client, "Gone", "gone@personal.test")
    db.get(Employee, gone).status = "Inactive"
    db.commit()
    assert ask(client, gone).status_code == 409
    act(client, "hr-b", HR, "org-b")
    assert ask(client, asha).status_code == 404 and client.get(f"{A}/requests").json() == []
    act(client, "worker", ACCESS_ROLES["employee"].permissions)
    assert client.get(f"{A}/requests").status_code == 403 and ask(client, asha).status_code == 403


def test_the_address_is_not_written_to_the_audit_trail(client, db):
    act(client, "hr", HR)
    ask(client, hire(client))
    assert "personal.test" not in json.dumps([e.details for e in db.scalars(select(AuditEvent))])


# ---- invitation, acceptance and removal --------------------------------------------------------------------------------

def test_from_hiring_to_leaving(client, db, auth0, provider):
    act(client, "hr", HR)
    asha = hire(client)
    request_id = ask(client, asha).json()["id"]
    access.process(db, provider)
    [invitation] = auth0.invitations.values()
    assert invitation["invitee"] == {"email": "asha@personal.test"} and invitation["roles"] == ["rol_employee"] and invitation["client_id"] == "portal-client"
    assert invitation["connection_id"] == "con_google" and invitation["send_invitation_email"] is True
    assert state(client, request_id)["status"] == "Invited"
    access.process(db, provider)
    assert len(auth0.invitations) == 1  # not sent twice

    auth0.accept("asha@personal.test", "google-oauth2|1")
    access.process(db, provider)
    assert state(client, request_id)["status"] == "Active"
    act(client, "google-oauth2|1", ACCESS_ROLES["employee"].permissions)
    assert client.get("/api/v1/my/profile").json()["employee_id"] == asha

    # Promotion: approved by the owner, no second invitation, exactly one role afterwards.
    act(client, "hr", HR)
    promotion = ask(client, asha, "manager").json()
    assert promotion["status"] == "Pending Approval"
    act(client, "owner", OWNER)
    client.post(f"{A}/requests/{promotion['id']}/review", json={"decision": "approve"})
    access.process(db, provider)
    assert auth0.members["google-oauth2|1"] == {"rol_manager"} and not auth0.invitations
    assert state(client, promotion["id"])["status"] == "Active" and state(client, request_id)["status"] == "Replaced"

    db.get(Employee, asha).status = "Inactive"
    db.commit()
    access.process(db, provider)
    assert auth0.members == {} and state(client, promotion["id"])["status"] == "Removed"
    assert ("DELETE", "users/google-oauth2|1/refresh-tokens") in auth0.calls
    db.get(Employee, asha).status = "Active"
    db.commit()
    again = ask(client, asha).json()["id"]
    access.process(db, provider)
    assert auth0.members["google-oauth2|1"] == {"rol_employee"} and state(client, again)["status"] == "Active"


def test_a_completed_exit_removes_the_member_through_the_existing_leaver_job(client, db, auth0, provider):
    act(client, "hr", HR)
    asha = hire(client)
    auth0.add("auth0|9", "asha@personal.test", "rol_employee")
    ask(client, asha)
    access.process(db, provider)
    db.get(Employee, asha).status = "Inactive"
    service.enqueue_for_employee(db, "org-a", asha, "leaver", "exit_completed", "hr")
    db.commit()
    assert service.process_due(db, provider, "org-a")["succeeded"] == 1 and auth0.members == {}


def test_an_existing_account_is_never_changed_without_a_decision(client, db, auth0, provider):
    auth0.add("auth0|fin", "asha@personal.test", "rol_finance")
    auth0.add("auth0|own", "boss@personal.test", "rol_owner")
    act(client, "hr", HR)
    asha, boss = hire(client), hire(client, "Boss", "boss@personal.test")
    request_id, boss_request = ask(client, asha).json()["id"], ask(client, boss).json()["id"]
    access.process(db, provider)
    assert state(client, request_id)["status"] == "Pending Approval" and "Finance" in state(client, request_id)["note"]
    assert state(client, boss_request)["status"] == "Failed"
    act(client, "owner", OWNER)
    client.post(f"{A}/requests/{boss_request}/retry")
    client.post(f"{A}/requests/{request_id}/review", json={"decision": "approve"})
    access.process(db, provider)
    assert auth0.members == {"auth0|fin": {"rol_employee"}, "auth0|own": {"rol_owner"}} and state(client, boss_request)["status"] == "Failed"


def test_an_unverified_or_doubled_address_is_not_linked(client, db, auth0, provider):
    auth0.add("auth0|fake", "asha@personal.test", "rol_employee", verified=False)
    act(client, "hr", HR)
    first = ask(client, hire(client)).json()["id"]
    access.process(db, provider)
    assert state(client, first)["status"] == "Invited" and db.scalars(select(IdentitySubjectLink)).all() == []
    auth0.add("auth0|1", "two@personal.test", "rol_employee")
    auth0.add("google-oauth2|1", "two@personal.test", "rol_employee")
    second = ask(client, hire(client, "Two", "two@personal.test")).json()["id"]
    access.process(db, provider)
    assert state(client, second)["status"] == "Failed"


def test_withdrawing_cancels_the_invitation_and_a_last_moment_acceptance(client, db, auth0, provider):
    act(client, "hr", HR)
    asha, ravi = hire(client), hire(client, "Ravi", "ravi@personal.test")
    one, two = ask(client, asha).json()["id"], ask(client, ravi).json()["id"]
    access.process(db, provider)
    auth0.accept("ravi@personal.test", "auth0|r")
    for request_id in (one, two):
        assert client.post(f"{A}/requests/{request_id}/withdraw").json()["status"] == "Cancelled"
    access.process(db, provider)
    assert auth0.invitations == {} and auth0.members == {}
    calls = len(auth0.calls)
    access.process(db, provider)
    assert len(auth0.calls) == calls  # nothing left to do


def test_expired_invitation_can_be_sent_again(client, db, auth0, provider):
    act(client, "hr", HR)
    request_id = ask(client, hire(client)).json()["id"]
    access.process(db, provider)
    auth0.invitations.clear()
    db.get(AccessRequest, request_id).invitation_expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
    db.commit()
    access.process(db, provider)
    assert state(client, request_id)["status"] == "Expired"
    client.post(f"{A}/requests/{request_id}/retry")
    access.process(db, provider)
    assert state(client, request_id)["status"] == "Invited" and len(auth0.invitations) == 1


def test_owner_can_end_access_and_an_outage_does_not_lose_the_removal(client, db, auth0, provider):
    act(client, "hr", HR)
    asha = hire(client)
    auth0.add("auth0|9", "asha@personal.test", "rol_employee")
    request_id = ask(client, asha).json()["id"]
    access.process(db, provider)
    assert client.post(f"{A}/requests/{request_id}/remove").status_code == 403
    act(client, "owner", OWNER)
    client.post(f"{A}/requests/{request_id}/remove")
    auth0.fail = [503]
    assert access.process(db, provider)["retry"] is True
    assert state(client, request_id)["status"] == "Removing" and "tried again" in state(client, request_id)["note"]
    access.process(db, provider)
    assert auth0.members == {} and state(client, request_id)["status"] == "Removed"


def test_requests_of_another_organization_are_left_alone(client, db, auth0, provider):
    act(client, "hr", HR, "org-b")
    ask(client, hire(client))
    access.process(db, provider)
    assert auth0.calls == [] and client.get(f"{A}/requests").json()[0]["status"] == "Approved"


# ---- adapter and configuration -----------------------------------------------------------------------------------------

def test_client_never_shows_the_secret_and_reports_refused_credentials(auth0):
    client = Auth0Client("tenant.example.auth0.com", "m2m", "wrong-secret", transport=auth0)
    with pytest.raises(AuthenticationProviderError) as caught:
        client.request("GET", "/roles")
    assert "wrong-secret" not in repr(client) + str(caught.value)
    for bad in ("https://tenant.example.com", "localhost", "a.b/evil", ""):
        with pytest.raises(ValueError):
            Auth0Client(bad, "m2m", "x")


def test_client_reuses_its_token_and_renews_a_refused_one(auth0):
    client = Auth0Client("tenant.example.auth0.com", "m2m", auth0.secret, transport=auth0)
    client.request("GET", "/users-by-email", query={"email": "x"})
    client.request("GET", "/users-by-email", query={"email": "x"})
    assert auth0.tokens == 1
    auth0.fail = [401]
    assert client.request("GET", "/users-by-email", query={"email": "x"}) == [] and auth0.tokens == 2
    auth0.fail = [429]
    with pytest.raises(TransientProviderError):
        client.request("GET", "/roles")


def test_reconciliation_does_not_report_permissions_auth0_manages(db, auth0, provider):
    auth0.add("auth0|9", "asha@personal.test", "rol_employee")
    report = service.reconcile(db, provider, "org-a")
    assert report["in_sync"] and report["unmanaged_active_users"] == ["auth0|9"]


def test_auth0_is_off_by_default_and_needs_its_settings(monkeypatch):
    assert Settings(_env_file=None).identity_provider == "none"
    with pytest.raises(ValueError):
        register_configured_providers(Settings(_env_file=None, identity_provider="auth0"))
    register_configured_providers(Settings(_env_file=None, identity_provider="auth0", auth0_domain="tenant.example.auth0.com", auth0_client_id="a", auth0_client_secret="b",
                                           auth0_organization_id="org-a", auth0_portal_client_id="p"))
    assert resolve_provider("auth0").organization_id == "org-a"


def test_background_loop_runs_when_woken_and_survives_errors(monkeypatch):
    import threading
    runs, done = [], threading.Event()

    def once(*_):
        runs.append(1)
        if len(runs) == 1:
            raise RuntimeError("database is away")
        done.set()
        return False
    monkeypatch.setattr(runner, "run_once", once)
    monkeypatch.setattr(runner, "SETTLE_SECONDS", 0.01)
    monkeypatch.setattr(runner, "RETRY_SECONDS", 0.01)
    stop = runner.start(None, None)
    runner.wake()
    assert done.wait(5)
    stop()


# ---- company e-mail domain ---------------------------------------------------------------------------------------------

def test_domain_is_off_until_the_owner_turns_it_on(client):
    act(client, "hr", HR)
    assert client.get(f"{A}/email-domain").json() == {"domain": None, "address_format": "first.last", "active": False, "example": None}
    assert client.put(f"{A}/email-domain", json={"domain": "asaa.example"}).status_code == 403
    act(client, "owner", OWNER)
    assert client.put(f"{A}/email-domain", json={"domain": " @ASAA.Example "}).json() == {"domain": "asaa.example", "address_format": "first.last", "active": False, "example": "asha.rao@asaa.example"}
    assert client.post("/api/v1/hr/employees", json={"first_name": "Asha", "last_name": "Rao", "employment_type": "Employee"}).json()["work_email"] is None  # paused: nothing changes
    for payload in ({"active": True}, {"domain": "asaa.example", "active": True}, {"domain": "gmail.com"}, {"domain": "https://asaa.example"}, {"domain": "a@b.com"}, {"domain": "asaa"}):
        assert client.put(f"{A}/email-domain", json=payload).status_code == 422, payload


def test_active_domain_makes_unique_addresses(client):
    act(client, "owner", OWNER)
    assert client.put(f"{A}/email-domain", json={"domain": "asaa.example", "active": True, "ownership_confirmed": True}).json()["active"]

    def add(first, last, **extra):
        return client.post("/api/v1/hr/employees", json={"first_name": first, "last_name": last, "employment_type": "Employee", **extra})
    assert [add("José", "O'Brien").json()["work_email"] for _ in range(3)] == ["jose.obrien@asaa.example", "jose.obrien2@asaa.example", "jose.obrien3@asaa.example"]
    assert add("X", "Y", work_email="x@personal.test").status_code == 422
    assert add("X", "Y", work_email="x@asaa.example.evil.test").status_code == 422
    assert add("अजय", "भुक्या").status_code == 422  # no Latin letters: HR types the address
    given = add("अजय", "भुक्या", work_email="ajay@asaa.example").json()
    assert ask(client, given["id"], email="ajay@personal.test").status_code == 422
    assert ask(client, given["id"]).json()["email"] == "ajay@asaa.example"


# ---- role catalogue ----------------------------------------------------------------------------------------------------

def test_every_catalogue_permission_exists_and_staff_roles_stay_separate():
    source = "\n".join(p.read_text(encoding="utf8") for p in (Path(__file__).parents[1] / "src").rglob("*.py") if p.name != "access_roles.py")
    known = set(re.findall(r'"([a-z][a-z0-9-]*(?::[a-z_-]+)+)"', source))
    registers = set(re.findall(r'RegisterType\("([a-z_]+)"', source))
    for role in ACCESS_ROLES.values():
        for permission in role.permissions | OWNER_ONLY:
            parts = permission.split(":")
            assert permission in known or (parts[0] == "register" and parts[1] in registers and parts[2] in {"read", "write", "review"}), permission
        assert ACCESS_ROLES["employee"].permissions <= role.permissions and not role.permissions & OWNER_ONLY
    assert [r.key for r in ACCESS_ROLES.values() if not r.elevated] == ["employee"]
    everyone = ACCESS_ROLES["employee"].permissions
    assert not {p for p in everyone if p.endswith((":read:all", ":review", ":approve")) or p.startswith(("ar:", "ap:", "gl:", "payroll:", "hr:employee", "hr:leave:read", "identity:"))}
    assert not {p for p in ACCESS_ROLES["receivables"].permissions if p.startswith(("ap:", "supplier:", "gl:"))}
    assert not {p for p in ACCESS_ROLES["payables"].permissions if p.startswith(("ar:", "gl:"))}
    for key in ("receivables", "payables", "finance"):
        assert not {p for p in ACCESS_ROLES[key].permissions if p.endswith(":approve")}, key  # the maker is never also the approver


def test_0037_matches_the_models_and_can_be_undone(db_url):  # noqa: F811
    tables = ("identity_access_requests", "organization_email_settings")

    def columns():
        engine = create_engine(db_url)
        try:
            found = inspect(engine)
            return {t: {c["name"] for c in found.get_columns(t)} for t in tables if found.has_table(t)}
        finally:
            engine.dispose()

    alembic(db_url, "upgrade", "head")
    assert columns() == {t: set(Base.metadata.tables[t].columns.keys()) for t in tables}
    alembic(db_url, "downgrade", "0036_employee_time_zone")
    assert columns() == {}
    alembic(db_url, "upgrade", "head")
    assert len(columns()) == 2
