"""Authorization and shape tests for the dedicated headcount, payroll-summary and project-status reports (TEST DATA only)."""
import pytest

from asaa_ap.security import Principal, get_principal

ENDPOINTS = {"/api/v1/reports/headcount": "hr:employee:read", "/api/v1/reports/payroll-summary": "payroll:accounting:read",
             "/api/v1/reports/project-status": "delivery:engagement:read"}


def as_p(client, perms, org="org-a", subject="u"):
    client.app.dependency_overrides[get_principal] = lambda: Principal(subject, org, frozenset(perms))


@pytest.mark.parametrize("path,perm", ENDPOINTS.items())
def test_report_requires_its_own_permission(client, path, perm):
    as_p(client, {"supplier:read"})
    assert client.get(path).status_code == 403
    as_p(client, {perm})
    body = client.get(path).status_code
    assert body == 200


@pytest.mark.parametrize("path,perm", ENDPOINTS.items())
def test_report_has_lineage_and_timestamp(client, path, perm):
    as_p(client, {perm})
    body = client.get(path).json()
    assert body["sources"] and body["generated_at"] and "data" in body


def test_headcount_counts_and_excludes_compensation(client):
    as_p(client, {"hr:employee:read", "hr:employee:write"})
    for first in ("Asha", "Ravi"):
        assert client.post("/api/v1/hr/employees", json={"first_name": first, "last_name": "TEST", "employment_type": "Employee"}).status_code == 201
    data = client.get("/api/v1/reports/headcount").json()["data"]
    assert data["total"] == 2 and data["by_employment_type"] == {"Employee": 2}
    assert "salary" not in str(data).lower().replace("compensation and payroll are intentionally excluded", "")


def test_headcount_is_organization_isolated(client):
    as_p(client, {"hr:employee:read", "hr:employee:write"})
    client.post("/api/v1/hr/employees", json={"first_name": "Asha", "last_name": "TEST", "employment_type": "Employee"})
    as_p(client, {"hr:employee:read"}, org="org-b")
    assert client.get("/api/v1/reports/headcount").json()["data"]["total"] == 0


def test_payroll_summary_empty_without_closed_runs(client):
    as_p(client, {"payroll:accounting:read"})
    assert client.get("/api/v1/reports/payroll-summary").json()["data"]["closed_periods"] == []


def test_project_status_empty_and_as_of(client):
    as_p(client, {"delivery:engagement:read"})
    data = client.get("/api/v1/reports/project-status?as_of=2026-11-30").json()["data"]
    assert data["as_of"] == "2026-11-30" and data["engagements_by_status"] == {} and data["overdue_open_milestones"] == 0


def test_unauthenticated_denied():
    from fastapi.testclient import TestClient
    from asaa_ap.main import app
    app.dependency_overrides.clear()
    with TestClient(app) as c:
        for path in ENDPOINTS:
            assert c.get(path).status_code in (401, 403, 503)  # never 200 without a verified principal
