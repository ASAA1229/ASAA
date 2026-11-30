"""Contract tests for what other ASAA projects consume from ASAA (TEST DATA only).

Sibling repositories are read-only inputs: their contract copies are compared when checked out next to this repo, and skipped otherwise.
"""
import json
from pathlib import Path

import jsonschema
import pytest

from asaa_ap.security import Principal, get_principal
from tests.integration_support import PRODUCERS, URL, WRITER, as_producer, envelope, integration_settings  # noqa: F401

ROOT = Path(__file__).resolve().parents[3]
CONTRACTS = ROOT / "contracts" / "ecosystem" / "v1"
FILES = ["ecosystem-registry.json", "event-envelope.schema.json", "service-manifest.schema.json"]
SIBLINGS = {"portfolio": "portfolio/contracts/asaa-ecosystem/v1", "JARVIS": "JARVIS/contracts/asaa-ecosystem/v1", "Templates": "Templates/contracts/asaa-ecosystem/v1"}


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


@pytest.mark.parametrize("name,rel", SIBLINGS.items())
@pytest.mark.parametrize("file", FILES)
def test_sibling_contract_copies_match_asaa_semantically(name, rel, file):
    candidates = [p for p in (ROOT.parent / rel / file, ROOT.parents[1] / "ASAA" / ".." / rel / file) if p.exists()]
    sibling = next(iter(candidates), None) or next((p for p in [Path(str(ROOT).split("_wt")[0]) / rel / file] if p.exists()), None)
    if sibling is None:
        pytest.skip(f"{name} checkout not available")
    assert load(sibling) == load(CONTRACTS / file), f"{name} copy of {file} drifted from ASAA (formatting differences are ignored)"


def test_registry_projects_are_valid_envelope_projects():
    registry, schema = load(CONTRACTS / "ecosystem-registry.json"), load(CONTRACTS / "event-envelope.schema.json")
    allowed = set(schema["properties"]["project"]["enum"])
    assert {p["code"] for p in registry["projects"]} <= allowed
    for project in registry["projects"]:
        for service in project["services"]:
            assert service["service"] and (service.get("devBaseUrl") or service.get("localProdBaseUrl"))


@pytest.mark.parametrize("client_id,spec", PRODUCERS.items())
def test_each_registered_producer_can_deliver_its_own_events_and_redeliver_idempotently(client, client_id, spec):
    as_producer(client, client_id=client_id)
    body = envelope(source=spec["source"], project=spec["project"], type=f"{spec['typePrefix']}contract.checked", subject="contract/1")
    jsonschema.Draft202012Validator(load(CONTRACTS / "event-envelope.schema.json"), format_checker=jsonschema.FormatChecker()).validate(body)
    first = client.post(URL, json=body)
    assert first.status_code in (200, 201, 202), first.text
    again = client.post(URL, json=body)
    assert again.status_code in (200, 201, 202), again.text
    assert again.json() != {} and client.get(URL).status_code == 200


def test_producer_cannot_emit_another_projects_events(client):
    as_producer(client, client_id="portfolio-events")
    resp = client.post(URL, json=envelope(source="jarvis", project="JARVIS", type="jarvis.task.completed"))
    assert resp.status_code in (400, 403, 422)


def test_identity_endpoint_shape_used_by_consumers(client):
    client.app.dependency_overrides[get_principal] = lambda: Principal("svc-portfolio", "org-a", frozenset({"supplier:read"}))
    body = client.get("/api/v1/me").json()
    assert set(body) == {"subject", "organization_id", "permissions"} and body["permissions"] == ["supplier:read"]


def test_consumed_paths_exist_in_the_openapi_contract(client):
    paths = client.get("/openapi.json").json()["paths"]
    for path in ("/api/v1/integration/events", "/.well-known/asaa-service", "/api/v1/me", "/api/v1/operations/ecosystem",
                 "/api/v1/reports/summary", "/health", "/ready"):
        assert path in paths, path
