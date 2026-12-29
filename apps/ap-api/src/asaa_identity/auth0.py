"""Auth0 adapter (Management API, client credentials of a machine-to-machine application).

ASAA never sets or sees a password: a new person receives Auth0's own invitation e-mail and signs in with their own account.
  joiner   invitation to the organization, carrying exactly one access role (sent by asaa_identity.access after approval)
  mover    the organization roles are replaced (asaa_identity.access)
  leaver   refresh tokens and sessions are revoked and the person is taken out of the organization, so no new access token can be issued

Permissions come from the Auth0 role, not from ASAA role assignments, so entitlements are not pushed (manages_entitlements = False).
Only the one configured organization is ever touched. The secret and tokens never appear in logs, repr or error messages."""
from __future__ import annotations

import http.client
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
from datetime import datetime, timezone

from asaa_identity.keycloak import MAX_RESPONSE_BYTES, Transport, default_transport
from asaa_identity.provider import (AuthenticationProviderError, IdentityProvider, PermanentProviderError, ProviderUser,
                                    TransientProviderError, UserAttributes)

log = logging.getLogger("asaa.identity.auth0")
INVITATION_SECONDS = 7 * 24 * 3600
_DOMAIN = re.compile(r"^[a-z0-9](?:[a-z0-9.-]{0,250}[a-z0-9])\Z")


def _q(value: str) -> str:
    return urllib.parse.quote(value, safe="")


class Auth0Client:
    def __init__(self, domain: str, client_id: str, client_secret: str, timeout: float = 10.0, transport: Transport = default_transport, clock=time.monotonic):
        if not _DOMAIN.match(domain or "") or "." not in domain:
            raise ValueError("ASAA_IDENTITY_AUTH0_DOMAIN must be a host name such as example.eu.auth0.com")
        if not client_id or not client_secret:
            raise ValueError("The Auth0 client id and client secret are required")
        self.domain, self.client_id, self._secret = domain, client_id, client_secret
        self.timeout, self.transport, self.clock = timeout, transport, clock
        self._token, self._expires, self._lock = None, 0.0, threading.Lock()

    def __repr__(self) -> str:
        return f"Auth0Client(domain={self.domain!r}, client_id={self.client_id!r})"

    def _send(self, method: str, url: str, headers: dict, body: dict | None, what: str):
        data = json.dumps(body).encode() if body is not None else None
        try:
            status, _, raw = self.transport(method, url, {"Accept": "application/json", "Content-Type": "application/json", **headers}, data, self.timeout)
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError, http.client.HTTPException) as exc:
            raise TransientProviderError(f"Auth0 {what} failed: {type(exc).__name__}") from None
        if status == 429 or status >= 500:
            raise TransientProviderError(f"Auth0 {what} -> HTTP {status}")
        if 300 <= status < 400 or len(raw or b"") > MAX_RESPONSE_BYTES:
            raise PermanentProviderError(f"Auth0 {what} -> unexpected answer (HTTP {status})")
        try:
            return status, json.loads(raw) if raw else None
        except ValueError:
            raise TransientProviderError(f"Auth0 {what} returned an answer that is not JSON") from None

    def _bearer(self) -> str:
        with self._lock:
            if self._token is None or self.clock() >= self._expires:
                status, body = self._send("POST", f"https://{self.domain}/oauth/token", {}, {
                    "grant_type": "client_credentials", "client_id": self.client_id, "client_secret": self._secret,
                    "audience": f"https://{self.domain}/api/v2/"}, "token request")
                if status != 200 or not isinstance(body, dict) or not body.get("access_token"):
                    raise AuthenticationProviderError(f"Auth0 refused the application credentials (HTTP {status})")
                self._token, self._expires = body["access_token"], self.clock() + max(5.0, float(body.get("expires_in", 60)) - 60)
            return self._token

    def request(self, method: str, path: str, body: dict | None = None, query: dict | None = None, missing_ok: bool = False):
        """Call /api/v2<path>. Ids inside the path must already be quoted. With missing_ok a 404 returns None."""
        url = f"https://{self.domain}/api/v2{path}" + ("?" + urllib.parse.urlencode(query) if query else "")
        what = f"{method} /{path.strip('/').split('/')[0]}"  # the rest of the path holds user ids
        status, parsed = self._send(method, url, {"Authorization": f"Bearer {self._bearer()}"}, body, what)
        if status == 401:
            self._token = None
            status, parsed = self._send(method, url, {"Authorization": f"Bearer {self._bearer()}"}, body, what)
        if status in (401, 403):
            raise AuthenticationProviderError(f"Auth0 {what} not authorized (HTTP {status}); check the scopes of the application")
        if status == 404 and missing_ok:
            return None
        if status >= 400:
            raise PermanentProviderError(f"Auth0 {what} -> HTTP {status}")
        return parsed

    def pages(self, path: str, query: dict | None = None):
        page = 0
        while True:
            rows = self.request("GET", path, query={**(query or {}), "per_page": 100, "page": page}) or []
            yield from rows
            if len(rows) < 100:
                return
            page += 1


class Auth0IdentityProvider(IdentityProvider):
    manages_entitlements = False

    def __init__(self, client: Auth0Client, organization_id: str, portal_client_id: str, connection_id: str | None = None, inviter: str = "ASAA"):
        if not organization_id or not portal_client_id:
            raise ValueError("ASAA_IDENTITY_AUTH0_ORGANIZATION_ID and ASAA_IDENTITY_AUTH0_PORTAL_CLIENT_ID are required")
        self.client, self.organization_id, self.portal_client_id, self.connection_id, self.inviter = client, organization_id, portal_client_id, connection_id, inviter
        self._org = f"/organizations/{_q(organization_id)}"
        self._roles: dict[str, str] = {}
        self._steps: list[dict] = []

    def _step(self, subject: str, action: str) -> None:
        self._steps.append({"subject": subject, "provider_id": subject, "action": action})

    def drain_audit(self) -> list[dict]:
        steps, self._steps = self._steps, []
        return steps

    # ---- used by asaa_identity.access ----
    def role_id(self, name: str) -> str:
        if name not in self._roles:
            self._roles = {role["name"]: role["id"] for role in self.client.pages("/roles")}
        if name not in self._roles:
            raise PermanentProviderError(f'The role "{name}" does not exist in Auth0')
        return self._roles[name]

    def invite(self, email: str, role: str) -> tuple[str, datetime]:
        body = {"inviter": {"name": self.inviter}, "invitee": {"email": email}, "client_id": self.portal_client_id, "roles": [self.role_id(role)],
                "ttl_sec": INVITATION_SECONDS, "send_invitation_email": True}
        if self.connection_id:
            body["connection_id"] = self.connection_id
        made = self.client.request("POST", f"{self._org}/invitations", body)
        return made["id"], datetime.fromisoformat(made["expires_at"].replace("Z", "+00:00"))

    def open_invitation(self, email: str) -> tuple[str, datetime, list[str]] | None:
        """An invitation for this address that is still waiting, with the role ids it carries."""
        for item in self.client.pages(f"{self._org}/invitations"):
            expires = datetime.fromisoformat(item["expires_at"].replace("Z", "+00:00"))
            if item.get("invitee", {}).get("email", "").lower() == email.lower() and expires > datetime.now(timezone.utc):
                return item["id"], expires, item.get("roles") or []
        return None

    def cancel_invitation(self, invitation_id: str) -> None:
        self.client.request("DELETE", f"{self._org}/invitations/{_q(invitation_id)}", missing_ok=True)

    def members_with_email(self, email: str) -> list[str]:
        """Members of the organization whose provider-verified address is exactly this one."""
        users = self.client.request("GET", "/users-by-email", query={"email": email.lower()}) or []
        return [u["user_id"] for u in users if u.get("email_verified") and self.is_member(u["user_id"])]

    def is_member(self, subject: str) -> bool:
        rows = self.client.request("GET", f"/users/{_q(subject)}/organizations", missing_ok=True) or []
        return any(row.get("id") == self.organization_id for row in rows)

    def roles_of(self, subject: str) -> dict[str, str]:
        rows = self.client.request("GET", f"{self._org}/members/{_q(subject)}/roles", missing_ok=True) or []
        return {row["name"]: row["id"] for row in rows}

    def set_role(self, subject: str, role: str) -> None:
        """Give exactly this role. The new role is added first, so a failure half-way never leaves the person without access."""
        wanted, current = self.role_id(role), self.roles_of(subject)
        path = f"{self._org}/members/{_q(subject)}/roles"
        if wanted not in current.values():
            self.client.request("POST", path, {"roles": [wanted]})
        extra = [role_id for role_id in current.values() if role_id != wanted]
        if extra:
            self.client.request("DELETE", path, {"roles": extra})

    def add_member(self, subject: str) -> None:
        self.client.request("POST", f"{self._org}/members", {"members": [subject]})

    # ---- provider contract ----
    def upsert_user(self, subject: str, attributes: UserAttributes, active: bool) -> str:
        """Accounts belong to the people themselves. Joining goes through an approved access request, never through a bare sync job."""
        return subject

    def set_entitlements(self, subject: str, entitlements: frozenset[str]) -> None:
        return None

    def disable_user(self, subject: str) -> None:
        roles = list(self.roles_of(subject).values())  # explicit: Auth0 does not document that leaving clears them
        if roles:
            self.client.request("DELETE", f"{self._org}/members/{_q(subject)}/roles", {"roles": roles}, missing_ok=True)
        self.client.request("DELETE", f"{self._org}/members", {"members": [subject]}, missing_ok=True)
        self._step(subject, "removed_from_organization")

    def revoke_sessions(self, subject: str) -> None:
        for kind in ("refresh-tokens", "sessions"):
            try:
                self.client.request("DELETE", f"/users/{_q(subject)}/{kind}", missing_ok=True)
            except AuthenticationProviderError:  # not offered on every Auth0 plan; leaving the organization already stops new tokens
                log.warning("auth0_revocation_not_available", extra={"kind": kind})
                self._step(subject, f"{kind.replace('-', '_')}_not_revoked")

    def get_user(self, subject: str) -> ProviderUser | None:
        return ProviderUser(subject, True, provider_id=subject) if self.is_member(subject) else None

    def list_users(self) -> list[ProviderUser]:
        return [ProviderUser(row["user_id"], True, provider_id=row["user_id"]) for row in self.client.pages(f"{self._org}/members")]
