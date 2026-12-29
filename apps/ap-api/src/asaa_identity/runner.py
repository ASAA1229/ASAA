"""Applies queued access changes in the background of the API process, so invitations go out and leavers lose access without a separate worker.

It runs only when the Auth0 connection is configured. It works when something was queued (wake) and otherwise once an hour, so an idle database can
still go to sleep. This module imports the other identity modules late because they import wake() from here."""
import logging
import threading

log = logging.getLogger("asaa.identity.runner")
SETTLE_SECONDS = 2  # wake() is called before the caller commits
RETRY_SECONDS = 60
IDLE_SECONDS = 3600
_wanted = threading.Event()


def wake() -> None:
    """Ask for a run soon. Harmless when the runner is not started."""
    _wanted.set()


def run_once(session_factory, provider) -> bool:
    """One pass. Returns True when something should be retried soon."""
    from asaa_identity import access, service
    with session_factory() as db:
        jobs = service.process_due(db, provider, provider.organization_id)
        requests = access.process(db, provider)
    if jobs["processed"] or requests["changed"]:
        log.info("identity_run", extra={"jobs": jobs["processed"], "requests": requests["changed"]})
    return bool(jobs["retry_scheduled"] or requests["retry"])


def _loop(stop: threading.Event, session_factory, provider) -> None:
    timeout = SETTLE_SECONDS  # first run right after the start: work may have been queued before a restart
    while not stop.is_set():
        woken = _wanted.wait(timeout)
        _wanted.clear()
        if woken and stop.wait(SETTLE_SECONDS):
            return
        try:
            retry = run_once(session_factory, provider)
        except Exception as exc:  # noqa: BLE001 - the loop must survive a database or provider outage
            log.error("identity_run_failed", extra={"error_type": type(exc).__name__})
            retry = True
        # One more look a minute after a wake covers a caller that committed later than the settle time.
        timeout = RETRY_SECONDS if retry or woken else IDLE_SECONDS


def start(session_factory, provider):
    """Start the loop; returns a function that stops it."""
    stop = threading.Event()
    thread = threading.Thread(target=_loop, args=(stop, session_factory, provider), name="identity-runner", daemon=True)
    thread.start()

    def stop_and_wait() -> None:
        stop.set()
        _wanted.set()
        thread.join(timeout=5)
    return stop_and_wait
