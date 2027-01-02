"""Request limits: every route answers 429 over the limit, one caller never uses up another's allowance, and normal use is not refused."""
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from asaa_ap import rate_limits, security
from asaa_ap.config import Settings
from asaa_ap.main import app
from asaa_ap.security import get_principal
from test_route_policy_scan import _routes

ISSUER, AUDIENCE = "https://issuer.test", "asaa-api"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC = KEY.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
UNLIMITED = {"/health", "/ready"}
ANONYMOUS = {"/metrics", "/.well-known/asaa-service"}


@pytest.fixture
def limits(client, monkeypatch):
    """The real token check with a clock that only moves when a test moves it."""
    app.dependency_overrides.pop(get_principal)
    clock = [1000.0]
    monkeypatch.setattr(rate_limits.time, "monotonic", lambda: clock[0])

    def install(**over):
        settings = Settings(_env_file=None, jwt_public_key=PUBLIC, jwt_jwks_url=None, jwt_issuer=ISSUER, jwt_audience=AUDIENCE, required_acr=None, required_amr=None, **over)
        monkeypatch.setattr(security, "get_settings", lambda: settings)
        monkeypatch.setattr(rate_limits, "get_settings", lambda: settings)
        rate_limits.buckets.clear()
        return clock
    yield install
    rate_limits.buckets.clear()


def bearer(subject="u1", org="org-a", permissions=()):
    now = datetime.now(timezone.utc)
    return {"Authorization": "Bearer " + jwt.encode({"sub": subject, "org_id": org, "iss": ISSUER, "aud": AUDIENCE, "iat": now, "exp": now + timedelta(minutes=5),
                                                     "permissions": list(permissions)}, KEY, algorithm="RS256")}


def test_every_route_of_every_area_is_limited(client, limits):
    limits(rate_limit_reads_per_minute=1, rate_limit_reads_burst=1, rate_limit_changes_per_minute=1, rate_limit_changes_burst=1)
    calls = [(method, route.path) for route in _routes() for method in sorted(route.methods)]
    unlimited, areas = [], set()
    for method, path in calls:
        if path in UNLIMITED | ANONYMOUS or (method, path) in rate_limits.OWN_LIMIT:
            continue
        rate_limits.buckets.clear()
        # No permission is held, so nothing runs: the first call is refused with 403 (or answers the caller's own summary), the second with 429.
        answers = [client.request(method, path.replace("{", "").replace("}", ""), headers=bearer(), json={} if method != "GET" else None) for _ in range(2)]
        areas.add(rate_limits.area(path))
        if answers[0].status_code == 429 or answers[1].status_code != 429 or "retry-after" not in answers[1].headers:
            unlimited.append((method, path, [a.status_code for a in answers]))
    assert unlimited == []
    assert {"ap", "ar", "hr", "payroll", "gl", "registers", "access", "my", "team", "me", "notifications", "reports"} <= areas


def test_allowances_are_separate_per_person_area_and_kind(client, limits):
    clock = limits(rate_limit_reads_per_minute=6, rate_limit_reads_burst=2)
    suppliers, me = "/api/v1/ap/suppliers", "/api/v1/me"
    asha = bearer("asha", permissions=["supplier:read"])
    assert [client.get(suppliers, headers=asha).status_code for _ in range(3)] == [200, 200, 429]
    refused = client.get(suppliers, headers=asha)
    assert refused.json()["detail"] == {"code": "too_many_requests", "message": "Too many requests in a short time. Wait 10 seconds and try again."}
    assert refused.headers["retry-after"] == "10"
    assert client.get(me, headers=asha).status_code == 200  # another area
    assert client.post(suppliers, headers=asha, json={"legal_name": "x"}).status_code == 403  # changing has its own allowance
    assert client.get(suppliers, headers=bearer("ravi", permissions=["supplier:read"])).status_code == 200
    assert client.get(suppliers, headers=bearer("asha", "org-b", ["supplier:read"])).status_code == 200
    clock[0] += 10
    assert [client.get(suppliers, headers=asha).status_code for _ in range(2)] == [200, 429]


def test_calls_without_a_sign_in_are_limited_by_address_and_never_block_a_signed_in_person(client, limits):
    clock = limits(rate_limit_anonymous_per_minute=6, rate_limit_anonymous_burst=3)
    url = "/api/v1/ap/suppliers"
    answers = [client.get(url), client.get("/api/v1/me"), client.get(url), client.get(url)]
    assert [a.status_code for a in answers] == [401, 401, 401, 429]
    assert answers[-1].headers["retry-after"] == "10" and answers[-1].json()["detail"]["code"] == "too_many_requests"
    assert client.get("/.well-known/asaa-service").status_code == 429
    assert client.get(url, headers=bearer(permissions=["supplier:read"])).status_code == 200  # same address, valid sign-in
    assert [client.get("/health").status_code for _ in range(20)] == [200] * 20
    clock[0] += 10
    assert client.get("/.well-known/asaa-service").status_code == 200


def test_an_expired_session_always_gets_its_401(client, limits):
    """All callers can share one address behind a proxy. The portal returns to the sign-in on 401 only."""
    limits(rate_limit_anonymous_per_minute=6, rate_limit_anonymous_burst=2)
    url, refused = "/api/v1/ap/suppliers", {"Authorization": "Bearer expired"}
    assert [client.get(url, headers=refused).status_code for _ in range(10)] == [401] * 10
    assert [client.get(url).status_code for _ in range(3)] == [401, 401, 429]  # the refused sign-ins used nothing up
    assert client.get(url, headers=refused).status_code == 401


def test_a_browser_can_read_the_refusal(client, limits):
    limits(rate_limit_reads_per_minute=1, rate_limit_reads_burst=1, rate_limit_anonymous_per_minute=1, rate_limit_anonymous_burst=1)
    origin = {"Origin": "http://localhost:5173"}
    for headers in (origin | bearer(), origin):
        client.get("/api/v1/me", headers=headers)
        refused = client.get("/api/v1/me", headers=headers)
        assert refused.status_code == 429
        assert refused.headers["access-control-allow-origin"] == "http://localhost:5173"
        assert "Retry-After" in refused.headers["access-control-expose-headers"]


def test_the_defaults_allow_a_busy_person(client, limits):
    clock = limits()
    person = bearer(permissions=["supplier:read", "supplier:write"])
    for second in range(60):  # a minute of five reads and one change every second is far above what the portal sends
        assert {client.get("/api/v1/ap/suppliers", headers=person).status_code for _ in range(5)} == {200}
        assert client.post("/api/v1/ap/suppliers", headers=person, json={"legal_name": f"TEST DATA supplier {second}"}).status_code == 201
        clock[0] += 1


def test_memory_stays_bounded(monkeypatch):
    monkeypatch.setattr(rate_limits, "MAX_KEYS", 100)
    store = rate_limits.TokenBuckets()
    for n in range(1000):
        store.take((n,), 60, 1, now=float(n))
    assert len(store._buckets) <= 101
    assert store.take((999,), 60, 1, now=999.0) is not None  # the newest callers are remembered
