"""Guards the Render Blueprint (repository root render.yaml) against duplicate or secret-less API services."""
import os
from fnmatch import fnmatch
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[3]
API = Path(__file__).resolve().parents[1]


def _blueprints():
    found = []
    for root, dirs, files in os.walk(REPO):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d != "node_modules"]
        found += [Path(root, f) for f in files if fnmatch(f, "render*.y*ml")]
    return sorted(found)


def _services():
    return yaml.safe_load((REPO / "render.yaml").read_text(encoding="utf-8"))["services"]


def test_only_one_render_blueprint_exists():
    assert [p.relative_to(REPO).as_posix() for p in _blueprints()] == ["render.yaml"]


def test_blueprint_defines_exactly_one_api_service():
    services = _services()
    assert [(s["type"], s["name"]) for s in services] == [("web", "asaa-api")]


def test_database_url_is_a_dashboard_secret_and_production_is_enforced():
    env = {e["key"]: e for e in _services()[0]["envVars"]}
    assert env["ASAA_AP_ENVIRONMENT"] == {"key": "ASAA_AP_ENVIRONMENT", "value": "production"}
    database = env["ASAA_AP_DATABASE_URL"]
    assert database.get("sync") is False
    assert "value" not in database, "never commit the database URL"


def test_start_command_is_the_script_and_it_requires_the_database_url():
    service = _services()[0]
    assert service["dockerCommand"] == "sh scripts/render-start.sh"
    assert service["healthCheckPath"] == "/ready"
    script = (API / "scripts" / "render-start.sh").read_text(encoding="utf-8")
    guard = script.index('if [ -z "${ASAA_AP_DATABASE_URL:-}" ]')
    assert guard < script.index("alembic upgrade head") < script.index("exec uvicorn")
    assert '--port "${PORT:-8000}"' in script
