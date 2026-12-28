"""Regressions for the hosted-portal failures of 2026-12-22 and the Workforce Finance claim/customer endpoints.

- /health and /ready answer GET and HEAD (uptime monitors probing with HEAD saw 405).
- CORS preflights for /api/v1/me and the expenses route allow the configured origin with the Authorization header, never a wildcard
  and never credentials; an unknown origin gets no allow-origin header.
- An unhandled server error reaches the browser as a JSON 500 that still carries the CORS allow-origin header, so the portal shows
  a server error instead of a misleading CORS failure.
- Expense claim detail, approval history and supporting documents respect ownership and expense:claim:read:all.
- Customer edit and status changes require their own permissions and are audited.
"""
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from asaa_ap.database import get_db
from asaa_ap.main import app
from asaa_ap.security import Principal, get_principal

ALLOWED = "http://localhost:5173"  # default development origin in Settings (tests run without ASAA_AP_CORS_ORIGINS)
CLAIM = {"expense_date": "2026-12-01", "category_code": "TRAVEL", "description": "Client visit taxi", "amount": "320.00", "currency": "INR"}


def as_principal(subject, permissions, org="org-a"):
    app.dependency_overrides[get_principal] = lambda: Principal(subject, org, frozenset(permissions))


EMPLOYEE = {"expense:claim:read", "expense:claim:write", "expense:claim:submit"}
APPROVER = {"expense:claim:read", "expense:claim:read:all", "expense:claim:review"}


# ---- reachability --------------------------------------------------------------------------------------------------

def test_health_and_ready_answer_get_and_head(client):
    for path in ("/health", "/ready"):
        assert client.get(path).status_code == 200
        head = client.head(path)
        assert head.status_code == 200 and head.content == b""


@pytest.mark.parametrize("path,method", [("/api/v1/me", "GET"), ("/api/v1/workforce-finance/expenses", "POST")])
def test_preflight_allows_configured_origin_with_authorization_header(client, path, method):
    response = client.options(path, headers={"Origin": ALLOWED, "Access-Control-Request-Method": method,
                                             "Access-Control-Request-Headers": "authorization,content-type"})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ALLOWED
    allowed_headers = response.headers["access-control-allow-headers"].lower()
    assert "authorization" in allowed_headers and "content-type" in allowed_headers
    assert method in response.headers["access-control-allow-methods"]
    assert "access-control-allow-credentials" not in response.headers


def test_preflight_refuses_unknown_origin(client):
    response = client.options("/api/v1/me", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_unauthenticated_calls_get_401_with_cors_headers(client):
    app.dependency_overrides.pop(get_principal, None)
    import asaa_ap.security as security
    real = security.get_settings
    security.get_settings = lambda: SimpleNamespace(jwt_public_key="unused", jwt_jwks_url=None, jwt_issuer="https://issuer.example",
                                                    jwt_audience="asaa-api", jwt_algorithm="RS256", jwt_leeway_seconds=0,
                                                    required_acr=None, required_amr=None, integration_producers=())
    try:
        me = client.get("/api/v1/me", headers={"Origin": ALLOWED})
        post = client.post("/api/v1/workforce-finance/expenses", json=CLAIM, headers={"Origin": ALLOWED})
    finally:
        security.get_settings = real
    for response in (me, post):
        assert response.status_code == 401
        assert response.json()["detail"] == "Bearer token required"
        assert response.headers["access-control-allow-origin"] == ALLOWED


def test_unhandled_error_is_a_json_500_that_keeps_cors_headers(client, caplog):
    def broken_db():
        raise RuntimeError("database driver exploded")
        yield  # pragma: no cover

    app.dependency_overrides[get_db] = broken_db
    with caplog.at_level(logging.ERROR, logger="asaa.request"):
        response = client.get("/api/v1/workforce-finance/expenses", headers={"Origin": ALLOWED})
    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == ALLOWED
    body = response.json()
    assert body["detail"] == "Internal server error" and "exploded" not in response.text
    assert any(r.getMessage() == "unhandled_exception" for r in caplog.records)


def test_rejected_token_logs_only_the_failure_class(caplog):
    import jwt
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    import asaa_ap.security as security

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    settings = SimpleNamespace(jwt_public_key=public, jwt_jwks_url=None, jwt_issuer="https://issuer.example", jwt_audience="asaa-api",
                               jwt_algorithm="RS256", jwt_leeway_seconds=0, required_acr=None, required_amr=None)
    now = datetime.now(timezone.utc)
    token = jwt.encode({"sub": "u1", "org_id": "org-a", "iss": "https://other-issuer.example", "aud": "asaa-api", "exp": now + timedelta(minutes=5)},
                       key, algorithm="RS256")
    real = security.get_settings
    security.get_settings = lambda: settings
    try:
        with caplog.at_level(logging.WARNING, logger="asaa.auth"):
            with pytest.raises(Exception) as raised:
                security.get_principal("Bearer " + token)
    finally:
        security.get_settings = real
    assert raised.value.status_code == 401
    record = next(r for r in caplog.records if r.getMessage() == "token_rejected")
    assert record.reason == "InvalidIssuerError"
    assert token not in caplog.text


# ---- expense claims ------------------------------------------------------------------------------------------------

def _create_claim(client, subject="emp-1"):
    as_principal(subject, EMPLOYEE)
    created = client.post("/api/v1/workforce-finance/expenses", json=CLAIM)
    assert created.status_code == 201
    return created.json()


def test_claim_detail_is_visible_to_owner_and_all_claims_readers_only(client):
    claim = _create_claim(client)
    assert client.get(f"/api/v1/workforce-finance/expenses/{claim['id']}").json()["description"] == "Client visit taxi"
    as_principal("emp-2", EMPLOYEE)
    assert client.get(f"/api/v1/workforce-finance/expenses/{claim['id']}").status_code == 404
    assert client.get(f"/api/v1/workforce-finance/expenses/{claim['id']}/history").status_code == 404
    assert client.get(f"/api/v1/workforce-finance/expenses/{claim['id']}/attachments").status_code == 404
    as_principal("approver", APPROVER)
    assert client.get(f"/api/v1/workforce-finance/expenses/{claim['id']}").status_code == 200
    as_principal("approver", APPROVER, org="org-b")
    assert client.get(f"/api/v1/workforce-finance/expenses/{claim['id']}").status_code == 404
    as_principal("nobody", set())
    assert client.get(f"/api/v1/workforce-finance/expenses/{claim['id']}").status_code == 403


def test_mine_filter_limits_an_all_claims_reader_to_own_claims(client):
    _create_claim(client, "emp-1")
    as_principal("approver", APPROVER | {"expense:claim:write"})
    own = client.post("/api/v1/workforce-finance/expenses", json={**CLAIM, "description": "Approver's own lunch"}).json()
    every = client.get("/api/v1/workforce-finance/expenses").json()
    mine = client.get("/api/v1/workforce-finance/expenses?mine=true").json()
    assert len(every) == 2
    assert [row["id"] for row in mine] == [own["id"]]


def test_history_records_the_approval_trail_in_order(client):
    claim = _create_claim(client)
    assert client.post(f"/api/v1/workforce-finance/expenses/{claim['id']}/submit", json={"reason": "Trip done", "expected_version": 1}).status_code == 200
    as_principal("approver", APPROVER)
    assert client.post(f"/api/v1/workforce-finance/expenses/{claim['id']}/review",
                       json={"decision": "reject", "reason": "Receipt missing", "expected_version": 2}).status_code == 200
    history = client.get(f"/api/v1/workforce-finance/expenses/{claim['id']}/history").json()
    actions = [event["action"] for event in history]
    # SQLite's now() has one-second resolution, so same-second events may tie; PostgreSQL stamps each request's transaction.
    assert {"expense.created", "expense.submitted", "expense.reviewed"} <= set(actions)
    stamps = [event["created_at"] for event in history]
    assert stamps == sorted(stamps)
    reviewed = next(event for event in history if event["action"] == "expense.reviewed")
    assert reviewed["actor_id"] == "approver" and reviewed["details"] == {"status": "Rejected"}


def test_supporting_documents_follow_the_claim_lifecycle(client):
    claim = _create_claim(client)
    url = f"/api/v1/workforce-finance/expenses/{claim['id']}/attachments"
    added = client.post(url, json={"file_name": "taxi-receipt.pdf", "storage_reference": "private-object://receipts/taxi-receipt.pdf",
                                   "content_type": "application/pdf", "size_bytes": 2048})
    assert added.status_code == 201
    assert client.post(url, json={"file_name": "x.pdf", "storage_reference": "https://user:pw@files.example/x.pdf"}).status_code == 422
    assert [a["file_name"] for a in client.get(url).json()] == ["taxi-receipt.pdf"]
    as_principal("approver", APPROVER | {"expense:claim:write"})
    assert client.get(url).status_code == 200
    assert client.post(url, json={"file_name": "y.pdf", "storage_reference": "private-object://y.pdf"}).status_code == 403
    as_principal("emp-1", EMPLOYEE)
    assert client.post(f"/api/v1/workforce-finance/expenses/{claim['id']}/submit", json={"reason": "Ready", "expected_version": 1}).status_code == 200
    assert client.delete(f"{url}/{added.json()['id']}").status_code == 409
    actions = [e["action"] for e in client.get(f"/api/v1/workforce-finance/expenses/{claim['id']}/history").json()]
    assert "expense.attachment_added" in actions


def test_review_stays_permission_and_maker_checker_enforced(client):
    claim = _create_claim(client)
    client.post(f"/api/v1/workforce-finance/expenses/{claim['id']}/submit", json={"reason": "Ready", "expected_version": 1})
    as_principal("emp-1", EMPLOYEE | {"expense:claim:review", "expense:claim:read:all"})
    own = client.post(f"/api/v1/workforce-finance/expenses/{claim['id']}/review", json={"decision": "approve", "reason": "Self", "expected_version": 2})
    assert own.status_code == 403
    as_principal("emp-2", EMPLOYEE)
    assert client.post(f"/api/v1/workforce-finance/expenses/{claim['id']}/review",
                       json={"decision": "approve", "reason": "No right", "expected_version": 2}).status_code == 403


# ---- customers -----------------------------------------------------------------------------------------------------

CUSTOMER_PERMS = {"ar:customer:read", "ar:customer:write"}


def test_customer_edit_and_status_change_are_permissioned_and_audited(client):
    as_principal("clerk", CUSTOMER_PERMS | {"audit:read"})
    first = client.post("/api/v1/ar/customers", json={"legal_name": "Acme Traders", "email": "ap@acme.example"}).json()
    client.post("/api/v1/ar/customers", json={"legal_name": "Globex Retail"})
    edited = client.patch(f"/api/v1/ar/customers/{first['id']}", json={"trading_name": "Acme", "phone": "+91 80 1234"})
    assert edited.status_code == 200 and edited.json()["trading_name"] == "Acme" and edited.json()["legal_name"] == "Acme Traders"
    assert client.patch(f"/api/v1/ar/customers/{first['id']}", json={"legal_name": "globex  retail"}).json()["detail"]["code"] == "possible_duplicate_customer"
    assert client.patch(f"/api/v1/ar/customers/{first['id']}", json={"unknown": 1}).status_code == 422
    assert client.post(f"/api/v1/ar/customers/{first['id']}/status", json={"status": "On Hold", "reason": "Credit review"}).status_code == 403

    as_principal("controller", CUSTOMER_PERMS | {"ar:customer:status", "audit:read"})
    held = client.post(f"/api/v1/ar/customers/{first['id']}/status", json={"status": "On Hold", "reason": "Credit review"})
    assert held.status_code == 200 and held.json()["status"] == "On Hold"
    assert client.post(f"/api/v1/ar/customers/{first['id']}/status", json={"status": "On Hold", "reason": "Again"}).status_code == 409
    assert client.post(f"/api/v1/ar/customers/{first['id']}/status", json={"status": "Deleted", "reason": "Nope"}).status_code == 422
    events = client.get("/api/v1/ap/audit-events?entity_type=customer").json()
    assert {"customer.updated", "customer.status_changed"} <= {e["action"] for e in events}
    as_principal("controller", CUSTOMER_PERMS | {"ar:customer:status"}, org="org-b")
    assert client.patch(f"/api/v1/ar/customers/{first['id']}", json={"phone": "1"}).status_code == 404
