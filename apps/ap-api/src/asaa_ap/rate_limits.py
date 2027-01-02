"""Request limits (token buckets, answered with 429 and Retry-After).

  * Signed-in calls: one allowance per person and area of the API (/api/v1/<area>), separate for reading and changing. get_principal() takes the
    token, so every route that needs a sign-in is covered, including ones added later, and nobody can use up someone else's allowance.
  * Calls without any sign-in: one allowance per network address, counted when the answer is 401, and on the public service manifest.
    Behind a proxy that hides the caller, many people share one address. So a valid sign-in is never refused by this limit, and a refused one
    (expired, for example) keeps its 401 and uses nothing up: the portal needs the 401 to send the person back to the sign-in.
  * /health and /ready are not limited: the host and the uptime monitor depend on them.
  * Event ingest keeps its own allowance per producer (asaa_integration/events.py).

The buckets live in each API process: with N worker processes the effective limit is N times the setting."""
import json
import math
import threading
import time

from fastapi import HTTPException, Request

from asaa_ap.config import get_settings

OWN_LIMIT = {("POST", "/api/v1/integration/events")}
PUBLIC_LIMITED = {"/.well-known/asaa-service"}
MAX_KEYS = 10_000


class TokenBuckets:
    def __init__(self):
        self._lock = threading.Lock()
        self._buckets: dict[tuple, tuple[float, float]] = {}

    def clear(self) -> None:
        with self._lock:
            self._buckets.clear()

    def take(self, key: tuple, per_minute: int, burst: int, now: float | None = None) -> float | None:
        """Consume one token; returns None when allowed, else the seconds until a token is available."""
        rate = per_minute / 60.0
        now = time.monotonic() if now is None else now
        with self._lock:
            if len(self._buckets) > MAX_KEYS:  # bound memory: forget the idlest callers
                for stale in sorted(self._buckets, key=lambda k: self._buckets[k][1])[:MAX_KEYS // 2]:
                    del self._buckets[stale]
            tokens, last = self._buckets.get(key, (float(burst), now))
            tokens = min(float(burst), tokens + (now - last) * rate)
            allowed = tokens >= 1.0
            self._buckets[key] = (tokens - 1.0 if allowed else tokens, now)
            return None if allowed else (1.0 - tokens) / rate


buckets = TokenBuckets()


def refusal(wait: float) -> tuple[dict, dict[str, str]]:
    """The body and headers of a 429 answer."""
    seconds = max(1, math.ceil(wait))
    return ({"code": "too_many_requests", "message": f"Too many requests in a short time. Wait {seconds} second{'' if seconds == 1 else 's'} and try again."},
            {"Retry-After": str(seconds)})


def area(path: str) -> str:
    parts = path.split("/")
    return parts[3] if len(parts) > 3 and parts[1] == "api" else ""


def limit_caller(request: Request, organization_id: str, subject: str) -> None:
    """Take one token from the signed-in person's allowance, or answer 429."""
    if (request.method, request.url.path) in OWN_LIMIT:
        return
    settings = get_settings()
    reading = request.method in {"GET", "HEAD"}
    per_minute, burst = ((settings.rate_limit_reads_per_minute, settings.rate_limit_reads_burst) if reading
                         else (settings.rate_limit_changes_per_minute, settings.rate_limit_changes_burst))
    wait = buckets.take(("person", organization_id, subject, area(request.url.path), reading), per_minute, burst)
    if wait is not None:
        detail, headers = refusal(wait)
        raise HTTPException(status_code=429, detail=detail, headers=headers)


class AnonymousLimitMiddleware:
    """Turns the 401 of calls without an Authorization header into 429 once an address sent too many, and limits the public service manifest."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if scope["path"] in PUBLIC_LIMITED:
            wait = self._take(scope)
            if wait is not None:
                await self._reject(send, wait)
                return
        signed_in = any(name == b"authorization" for name, _ in scope["headers"])
        rejected = False

        async def send_wrapper(message):
            nonlocal rejected
            if message["type"] == "http.response.start" and message["status"] == 401 and not signed_in:
                wait = self._take(scope)
                if wait is not None:
                    rejected = True
                    await self._reject(send, wait)
                    return
            if not rejected:
                await send(message)

        await self.app(scope, receive, send_wrapper)

    @staticmethod
    def _take(scope) -> float | None:
        settings = get_settings()
        client = scope.get("client")
        return buckets.take(("address", client[0] if client else ""), settings.rate_limit_anonymous_per_minute, settings.rate_limit_anonymous_burst)

    @staticmethod
    async def _reject(send, wait: float) -> None:
        detail, headers = refusal(wait)
        body = json.dumps({"detail": detail}).encode()
        await send({"type": "http.response.start", "status": 429, "headers": [
            (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()), *((k.lower().encode(), v.encode()) for k, v in headers.items())]})
        await send({"type": "http.response.body", "body": body})
