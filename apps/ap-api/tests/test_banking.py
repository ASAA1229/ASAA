"""Dummy-mode banking: limits, duplicate prevention, separate approval, emergency disable, reset, real mode refused."""
import pytest
from sqlalchemy import select

from asaa_ap.database import get_db
from asaa_ap.main import app
from asaa_ap.models import AuditEvent
from asaa_ap.security import Principal, get_principal
from asaa_banking.api import get_banking_provider
from asaa_banking.provider import DummyBankingProvider

REQ = {"banking:payment:request", "banking:payment:read", "banking:settings:read", "banking:settings:write", "banking:emergency", "banking:dummy:reset"}
APR = {"banking:payment:approve", "banking:payment:read"}


def as_p(client, subject, perms, org="org-a"):
    client.app.dependency_overrides[get_principal] = lambda: Principal(subject, org, frozenset(perms))


@pytest.fixture
def prov(client):
    mock = DummyBankingProvider()
    client.app.dependency_overrides[get_banking_provider] = lambda: mock
    as_p(client, "clerk", REQ)
    return mock


def pay(client, key="k1", amount="100.00", ref="INV-1"):
    return client.post("/api/v1/banking/payments", json={"idempotency_key": key, "source_reference": ref, "beneficiary_ref": "ben-1", "amount": amount, "currency": "INR"})


def test_request_approve_submits_to_dummy_and_audits(client, prov):
    p = pay(client).json()
    assert p["status"] == "PendingApproval" and p["environment"] == "dummy"
    as_p(client, "boss", APR)
    done = client.post(f"/api/v1/banking/payments/{p['id']}/approve").json()
    assert done["status"] == "Submitted" and done["provider_reference"].startswith("DUMMY-") and p["id"] in prov.submitted
    db = next(app.dependency_overrides[get_db]())
    assert {"banking.payment_requested", "banking.payment_approved"} <= {e.action for e in db.scalars(select(AuditEvent)).all()}


def test_requester_cannot_approve_own_payment(client, prov):
    p = pay(client).json()
    as_p(client, "clerk", REQ | APR)
    assert client.post(f"/api/v1/banking/payments/{p['id']}/approve").status_code == 403


def test_idempotency_and_duplicate_prevention(client, prov):
    a, b = pay(client).json(), pay(client).json()
    assert a["id"] == b["id"]
    assert pay(client, key="k2").status_code == 409  # same beneficiary/amount/reference under a new key
    assert pay(client, key="k3", ref="INV-2").status_code == 201


def test_transaction_limit_and_settings(client, prov):
    assert client.put("/api/v1/banking/settings", json={"transaction_limit": "500.00"}).status_code == 200
    assert pay(client, amount="500.01").status_code == 422
    assert pay(client, amount="500.00").status_code == 201


def test_real_mode_cannot_be_activated(client, prov):
    r = client.put("/api/v1/banking/settings", json={"transaction_limit": "10", "mode": "real"})
    assert r.status_code == 409 and client.get("/api/v1/banking/settings").json()["real_mode_available"] is False


def test_emergency_disable_blocks_requests_and_approvals(client, prov):
    p = pay(client).json()
    assert client.post("/api/v1/banking/emergency-disable").json()["emergency_disabled"] is True
    assert pay(client, key="k9", ref="INV-9").status_code == 423
    as_p(client, "boss", APR)
    assert client.post(f"/api/v1/banking/payments/{p['id']}/approve").status_code == 423


def test_provider_failure_reject_and_reset(client, prov):
    p, q = pay(client).json(), pay(client, key="k2", ref="INV-2").json()
    as_p(client, "boss", APR)
    prov.fail_next("permanent")
    assert client.post(f"/api/v1/banking/payments/{p['id']}/approve").json()["status"] == "Failed"
    assert client.post(f"/api/v1/banking/payments/{q['id']}/reject", json={"reason": "no"}).json()["status"] == "Rejected"
    assert client.post(f"/api/v1/banking/payments/{q['id']}/reject", json={}).status_code == 409
    as_p(client, "clerk", REQ)
    assert client.post("/api/v1/banking/dummy/reset").json()["deleted"] == 2
    assert client.get("/api/v1/banking/payments").json() == []


def test_org_isolation(client, prov):
    p = pay(client).json()
    as_p(client, "boss", APR, org="org-b")
    assert client.post(f"/api/v1/banking/payments/{p['id']}/approve").status_code == 404
