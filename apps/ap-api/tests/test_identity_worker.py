"""Identity sync worker entry point: provider selection, single cycle and loop."""
import sys

import pytest

from asaa_identity import worker


@pytest.fixture
def run(monkeypatch):
    cycles, sleeps = [], []

    class Session:
        def __enter__(self): return "db"
        def __exit__(self, *_): cycles.append("closed")

    monkeypatch.setattr(worker, "SessionLocal", Session)
    monkeypatch.setattr(worker, "register_configured_providers", lambda settings: None)
    monkeypatch.setattr(worker.service, "process_due", lambda db, provider: cycles.append((db, provider)) or {})

    def sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) == 2:
            raise KeyboardInterrupt
    monkeypatch.setattr(worker.time, "sleep", sleep)

    def start(*args, provider="fake"):
        monkeypatch.setattr(worker, "resolve_provider", lambda name: provider)
        monkeypatch.setattr(sys, "argv", ["worker", *args])
        return worker.main()
    return start, cycles, sleeps


def test_no_provider_exits_with_an_error_and_touches_nothing(run):
    start, cycles, _ = run
    assert start("--once", provider=None) == 2 and cycles == []


def test_once_runs_one_cycle_and_closes_its_session(run):
    start, cycles, sleeps = run
    assert start("--once") == 0
    assert cycles == [("db", "fake"), "closed"] and sleeps == []


def test_loop_waits_for_the_interval_between_cycles(run):
    start, cycles, sleeps = run
    with pytest.raises(KeyboardInterrupt):
        start("--interval", "7")
    assert sleeps == [7, 7] and cycles.count("closed") == 2
