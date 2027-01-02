import hmac
import logging
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Response
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from fastapi.middleware.cors import CORSMiddleware
from asaa_ap.api import router as ap_router
from asaa_ap.purchase_requests import router as purchase_requests_router
from asaa_ap.ar_api import router as ar_router
from asaa_ap.ar_credit import router as ar_credit_router
from asaa_ap.ar_adjustments import router as ar_adjustments_router
from asaa_people.api import hr_router, onboarding_router, payroll_router
from asaa_people.lifecycle import router as hr_lifecycle_router
from asaa_people.workflows import router as people_workflows_router
from asaa_people.payroll_rules import router as payroll_rules_router
from asaa_payables.api import router as payables_router
from asaa_attendance.api import router as attendance_router
from asaa_delivery.api import router as delivery_router
from asaa_delivery.projects import router as projects_router
from asaa_delivery.project_management import router as project_management_router
from asaa_delivery.tasks import router as tasks_router
from asaa_ap.config import get_settings
from asaa_ap.database import SessionLocal, engine
from asaa_ap.security import Principal, get_principal
from asaa_ap.hardening import HardeningMiddleware, UnhandledErrorMiddleware
from asaa_ap.rate_limits import AnonymousLimitMiddleware
from asaa_ap.observability import RequestContextMiddleware, configure_logging, metrics
from asaa_governance.api import router as master_data_router
from asaa_governance.authority import router as governance_router
from asaa_governance.administration import router as administration_router
from asaa_governance.authorization import router as authorization_router
from asaa_governance.scope import router as authorization_scope_router
from asaa_workforce_finance.api import router as workforce_finance_router
from asaa_identity.api import router as identity_sync_router
from asaa_notifications.api import router as notifications_router
from asaa_registers.api import router as registers_router
from asaa_reports.api import router as reports_router
from asaa_reports.lineage import router as report_lineage_router
from asaa_reports.analytics import router as report_analytics_router
from asaa_reports.operational import router as report_operational_router
from asaa_ap.operations import router as operations_router
from asaa_integration.manifest import router as manifest_router
from asaa_integration.events import router as integration_events_router
from asaa_integration.ecosystem import router as ecosystem_router
from asaa_people.leave_policy import router as leave_policy_router
from asaa_banking.api import router as banking_router
from asaa_ledger.api import router as ledger_router
from asaa_ledger.posting_api import router as ledger_posting_router
from asaa_notifications.provider import InMemoryNotificationProvider, register_notification_provider
from asaa_identity.bootstrap import register_configured_providers
from asaa_identity import runner as identity_runner
from asaa_identity.access import router as access_router
from asaa_identity.email_domain import router as email_domain_router
from asaa_identity.provider import resolve_provider
from asaa_people.self_service import router as self_service_router

settings = get_settings()
configure_logging(settings.log_level)
logger = logging.getLogger("asaa.api")
# Interactive API docs and the OpenAPI document are disabled in production (docs/SECURITY.md section 8).
_production = settings.environment == "production"
# Swagger sign-in: a public PKCE client (no secret) when the docs OIDC settings are present; otherwise the Authorize dialog takes a pasted bearer token.
_docs_oauth = ({"clientId": settings.docs_oidc_client_id, "usePkceWithAuthorizationCodeGrant": True, "scopes": "openid"}
               if settings.docs_oidc_client_id and settings.docs_oidc_authorization_url and settings.docs_oidc_token_url and not _production else None)


@asynccontextmanager
async def lifespan(_app):
    """The background identity run exists only when Auth0 is connected; the other providers use python -m asaa_identity.worker."""
    stop = identity_runner.start(SessionLocal, resolve_provider("auth0")) if settings.identity_provider == "auth0" else None
    yield
    if stop:
        stop()


app = FastAPI(title=settings.app_name, version="0.4.0", lifespan=lifespan,
              docs_url=None if _production else "/docs", redoc_url=None if _production else "/redoc",
              openapi_url=None if _production else "/openapi.json", swagger_ui_init_oauth=_docs_oauth)
# Middleware runs outermost-last-added: RequestContext -> CORS -> Hardening -> UnhandledError -> AnonymousLimit -> routes. CORS wraps every reply the
# API itself produces (including the 413 body-limit reply and unhandled-error 500s), so a browser sees the real status instead of a
# CORS failure. Origins are an explicit list (wildcards are refused in staging/production by config); bearer tokens, not cookies.
app.add_middleware(AnonymousLimitMiddleware)
app.add_middleware(UnhandledErrorMiddleware)
app.add_middleware(HardeningMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Correlation-ID", "X-Request-ID"],
    expose_headers=["X-Request-ID", "Retry-After"],
)
app.add_middleware(RequestContextMiddleware)
app.include_router(ap_router)
app.include_router(purchase_requests_router)
app.include_router(payables_router)
app.include_router(attendance_router)
app.include_router(delivery_router)
app.include_router(projects_router)
app.include_router(project_management_router)
app.include_router(tasks_router)
app.include_router(ar_router)
app.include_router(ar_credit_router)
app.include_router(ar_adjustments_router)
app.include_router(hr_router)
app.include_router(hr_lifecycle_router)
app.include_router(onboarding_router)
app.include_router(payroll_router)
app.include_router(people_workflows_router)
app.include_router(payroll_rules_router)
app.include_router(master_data_router)
app.include_router(governance_router)
app.include_router(administration_router)
app.include_router(authorization_router)
app.include_router(authorization_scope_router)
app.include_router(workforce_finance_router)
app.include_router(identity_sync_router)
app.include_router(access_router)
app.include_router(email_domain_router)
app.include_router(self_service_router)
app.include_router(notifications_router)
app.include_router(registers_router)
app.include_router(reports_router)
app.include_router(report_lineage_router)
app.include_router(report_analytics_router)
app.include_router(report_operational_router)
app.include_router(operations_router)
app.include_router(leave_policy_router)
app.include_router(manifest_router)
app.include_router(integration_events_router)
app.include_router(ecosystem_router)
app.include_router(banking_router)
app.include_router(ledger_router)
app.include_router(ledger_posting_router)
if settings.notification_provider == "memory" and settings.environment != "production":
    register_notification_provider("memory", InMemoryNotificationProvider)
register_configured_providers(settings)


@app.get("/api/v1/me", tags=["Identity"])
def whoami(principal: Annotated[Principal, Depends(get_principal)]):
    """Verified session summary. Requires only a valid token; lets clients confirm a token is accepted."""
    return {"subject": principal.subject, "organization_id": principal.organization_id, "permissions": sorted(principal.permissions)}


@app.get("/health", tags=["Operations"])
def health():
    return {"status": "ok", "service": "asaa-enterprise-api"}


@app.get("/ready", tags=["Operations"])
def readiness():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        logger.error("readiness_check_failed", extra={"check": "database", "error_type": type(exc).__name__})
        raise HTTPException(status_code=503, detail="Database is unavailable") from exc
    return {"status": "ready", "database": "available"}


# HEAD is accepted too: uptime monitors that probe with HEAD otherwise get 405 and report the service as down.
# Separate hidden routes keep the OpenAPI operation ids unique.
app.add_api_route("/health", health, methods=["HEAD"], include_in_schema=False)
app.add_api_route("/ready", readiness, methods=["HEAD"], include_in_schema=False)


@app.get("/metrics", tags=["Operations"], include_in_schema=False)
def metrics_endpoint(authorization: Annotated[str | None, Header()] = None):
    configured = get_settings()
    token = configured.metrics_token
    if configured.environment == "production" and not token:
        raise HTTPException(status_code=404, detail="Not found")
    if token and not (authorization and hmac.compare_digest(authorization, f"Bearer {token}")):
        raise HTTPException(status_code=401, detail="Metrics token required", headers={"WWW-Authenticate": "Bearer"})
    return Response(metrics.render(), media_type="text/plain; version=0.0.4")
