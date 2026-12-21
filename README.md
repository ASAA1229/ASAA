# ASAA — Enterprise Project Integration Platform

ASAA is a web portal (Vite + React, repository root) backed by a FastAPI / SQLAlchemy / Alembic API (`apps/ap-api`) for people, finance, procurement, project-delivery and governance operations. PostgreSQL is the system of record; SQLite is the local and test fallback.

Status and release evidence live in [`docs/`](docs/). The architecture and capability documents there describe the **target** platform; only what is listed below as present in the code exists today. This is not a production release (see `docs/RELEASE_READINESS.md`).

## Repository layout

| Path | Contents |
|---|---|
| `src/` | Portal: `App.jsx`, the workspace components (`*Workspace.jsx`, `OperationsPanels.jsx`, `PlatformWorkspaces.jsx`), OIDC sign-in (`src/identity/`), workspace registry and `src/workspaces/inventory.json` (73 workspaces: 39 `functional`, 34 `partial`) |
| `apps/ap-api/` | API: `src/asaa_*` domain packages, Alembic migrations (`migrations/versions/0001`–`0035`), pytest suite (`tests/`), operational scripts (`scripts/`) |
| `tests/` | Portal tests: `web/` (node --test), `ui/` (Vitest + Testing Library), `e2e/` (Playwright + axe) |
| `contracts/ecosystem/v1/` | Ecosystem registry and JSON schemas (service manifest, event envelope) shared with sibling repositories |
| `deploy/` | Deployment rehearsal (`docker-compose.yml`, `rehearsal.sh`) and the Windows local-production stack (`local-prod/`) |
| `monitoring/` | Prometheus alert rules and unit tests, log schema, performance budget, runbook index |
| `ci/jenkins/`, `Jenkinsfile`, `Jenkinsfile.stack` | Jenkins pipeline and agent scripts |
| `render.yaml`, `vercel.json`, `netlify.toml` | Hosting definitions (API on Render; static portal on Vercel or Netlify) |

## Prerequisites

- Node.js 22 or newer (Jenkins and Netlify use 22).
- Python 3.11 or newer for the API (CI uses 3.12).
- Optional: Docker Desktop (local-prod stack, deployment rehearsal) and a local Keycloak realm `asaa` on `127.0.0.1:8280`, started from the Configuration repository (`identity/scripts/start.ps1`).

Lockfiles are not committed; run `npm install` after cloning.

## Commands

| Command | What it does |
|---|---|
| `npm run dev` | Creates `apps/ap-api/.venv` on first run, applies migrations, loads the fictional demo organization (development/test only), wires local SSO if Keycloak answers on loopback, then starts the API (http://127.0.0.1:8001, Swagger UI at `/docs`) and the portal (http://127.0.0.1:5173). Opt-outs: `ASAA_DEV_SKIP_SETUP=1`, `ASAA_DEV_SKIP_MIGRATE=1`, `ASAA_DEV_SKIP_SEED=1`, `ASAA_DEV_NO_IDENTITY=1`. Ports: `API_PORT`, `WEB_PORT`. |
| `npm run dev:web` / `npm run dev:api` | Start only the portal or only the API |
| `npm run setup:api` | Create or refresh the API virtual environment (pinned by `apps/ap-api/constraints.txt`) |
| `npm run lint` | ESLint |
| `npm test` | `test:web` (node --test) then `test:ui` (Vitest). On Windows, run from PowerShell in a path with an uppercase drive letter (`C:\...`). |
| `npm run test:ci` | Same tests with JUnit output in `test-results/` |
| `npm run test:e2e` | Playwright: starts a test API on port 8765 and `vite preview` on port 4173 |
| `npm run build` / `npm run preview` | Production build to `dist/` and local preview |
| `npm run audit:high` | `npm audit --audit-level=high` |
| `python -m pytest -q apps/ap-api/tests` | API tests (use the venv interpreter, e.g. `apps/ap-api/.venv/Scripts/python.exe` on Windows) |

## Configuration

- Portal: copy `.env.example` to `.env.local`. Keys: `VITE_API_BASE_URL`, `VITE_OIDC_AUTHORITY`, `VITE_OIDC_CLIENT_ID`, `VITE_OIDC_REDIRECT_URI`, `VITE_OIDC_SCOPES`. Identity endpoints must use https except on localhost/127.0.0.1.
- API: copy `apps/ap-api/.env.example` to `apps/ap-api/.env`. Settings use the `ASAA_AP_` prefix (`apps/ap-api/src/asaa_ap/config.py`); the Keycloak identity-sync adapter uses `ASAA_IDENTITY_KEYCLOAK_*`. Production (`ASAA_AP_ENVIRONMENT=production`) requires `ASAA_AP_DATABASE_URL` set to a `postgresql+psycopg://` (or `postgresql://`) URL, explicit CORS origins, and disables `/docs`; `/metrics` is disabled unless `ASAA_AP_METRICS_TOKEN` is set. Startup errors name the missing variable but never print its value.
- Render: `render.yaml` defines one service, `asaa-api`, whose secrets (`sync: false`, including `ASAA_AP_DATABASE_URL`) are set in the Render dashboard. Connect the repository through one Blueprint only: a second one creates a copy with a suffixed URL (for example `asaa-api-a122`) and empty secrets, which fails at start. `apps/ap-api/tests/test_render_blueprint.py` keeps the file to one service.
- The API only verifies RS256 bearer tokens (JWKS URL or public key); it never issues tokens or stores passwords.
- Sleeping API host (Render free tier, 40-90 s cold start): the portal treats a network error, 502/504, or a non-JSON 503 as "server starting" (`src/apiWake.js`). Reads poll `/health` with backoff for up to 2 minutes, show a "Waking the ASAA server" banner and then retry once; writes are never replayed and report that the change was not saved. If the server does not come up in time the portal shows a Retry button. Production builds also send one `/health` request on page load so the API starts waking while the user signs in. A JSON 503 from the API itself (for example, token verification not configured) is shown as-is.
- Account identity: the shell shows the signed-in account's name, email and organization from the verified ID token, the access token and `GET /api/v1/me`. Tokens and profile stay in memory; browser storage holds only the SSO transaction and a no-token resume flag, so the same account shows the same data on every device.

## API surface

Operational endpoints: `GET /health`, `GET /ready`, `GET /metrics`, `GET /.well-known/asaa-service` (service manifest). Business routes are versioned under `/api/v1/`:

| Package | Route prefixes |
|---|---|
| `asaa_ap` | `/ap` (suppliers, invoices), `/ap/purchase-requests`, `/ar` (receivables, credit, adjustments), `/operations` |
| `asaa_payables` | `/ap` (purchase to pay) |
| `asaa_people` | `/hr` (incl. lifecycle, leave policy), `/onboarding`, `/payroll` (incl. rule sets), people workflows |
| `asaa_attendance` | `/attendance` |
| `asaa_workforce_finance` | `/workforce-finance` (timesheets, expenses) |
| `asaa_delivery` | `/delivery` (service delivery, projects, project management, tasks) |
| `asaa_banking` | `/banking` (dummy mode only; no real bank connection) |
| `asaa_ledger` | `/gl` (general ledger: chart of accounts, periods, journals with maker-checker posting and reversal, trial balance, account ledger, financial statements; no automatic subledger posting yet) |
| `asaa_governance` | `/master-data`, `/governance`, `/administration`, `/authorization` |
| `asaa_identity` | `/identity-sync` (worker: `python -m asaa_identity.worker`) |
| `asaa_notifications` | `/notifications` |
| `asaa_registers` | `/registers` |
| `asaa_reports` | `/reports`, `/reports/analytics` |
| `asaa_integration` | `/integration` (events, ecosystem status) |

The full, current contract is the OpenAPI document served at `/docs` (non-production only).

## CI

GitHub Actions (`.github/workflows/`), path-filtered:

| Workflow | Runs on |
|---|---|
| ASAA Web CI (`portal-ci.yml`) | pushes to `main`, `dev`, `new`, `fix`, `test`; PRs into `main`/`dev` |
| ASAA API quality checks (`people-api-ci.yml`) | pushes to the same branches; PRs into `new`, `dev`, `main` |
| ASAA PostgreSQL integration (`postgres-integration.yml`) | pushes to the same branches; PRs into `new`, `dev`, `main` |
| ASAA monitoring rules (`monitoring-ci.yml`) | pushes touching `monitoring/`; PRs into `main`/`dev` |
| ASAA deployment rehearsal (`deploy-rehearsal.yml`) | pushes to `new` touching `deploy/` or the Dockerfiles; manual |
| ASAA post-deploy smoke test (`release-smoke.yml`) | manual, against a deployed API URL |
| Organization gates (`organization-gates.yml`) | PRs into `new`, `dev`, `main` (reusable change-control and policy workflows from the organization and Configuration repositories) |

A PR that touches only portal files or documentation may show no application CI on a PR into `new`. Jenkins (`Jenkinsfile`) runs the same checks plus packaging and a local-production deploy on a Windows agent; its execution is not currently verified.

## Branches

Work on topic branches named `fix-<topic>` (not `fix/<topic>`: a branch named `fix` exists), cut from `new`, with a PR into `new`. Promotion `new` → `dev` → `main` is owner-controlled and requires the `owner-authorized-promotion` label.
