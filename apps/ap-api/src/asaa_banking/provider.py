"""Banking provider adapter contract and a local dummy provider. Real banking is NOT implemented or reachable: only the dummy provider
is registered, so real mode can never execute a transaction until an owner-activated adapter is added in a later, separately approved change."""
from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from decimal import Decimal
from typing import Callable

from asaa_identity.provider import PermanentProviderError, TransientProviderError  # same error taxonomy


class BankingProvider(ABC):
    @abstractmethod
    def submit_payment(self, payment_id: str, amount: Decimal, currency: str, beneficiary_ref: str) -> str:
        """Submit one approved payment and return the provider reference. `payment_id` lets the provider de-duplicate retries.
        Raise TransientProviderError (retryable) or PermanentProviderError (rejected)."""


class DummyBankingProvider(BankingProvider):
    """Deterministic in-memory simulator. Moves no money and contacts no network."""

    def __init__(self):
        self.submitted: dict[str, dict] = {}
        self._faults: list[str] = []

    def fail_next(self, kind: str = "permanent"):
        self._faults.append(kind)

    def submit_payment(self, payment_id, amount, currency, beneficiary_ref):
        if self._faults:
            raise (TransientProviderError if self._faults.pop(0) == "transient" else PermanentProviderError)("simulated bank failure")
        if payment_id in self.submitted:
            return self.submitted[payment_id]["provider_reference"]
        ref = f"DUMMY-{uuid.uuid4().hex[:12].upper()}"
        self.submitted[payment_id] = {"provider_reference": ref, "amount": str(amount), "currency": currency, "beneficiary_ref": beneficiary_ref}
        return ref


_FACTORIES: dict[str, Callable[[], BankingProvider]] = {"dummy": DummyBankingProvider}
_INSTANCES: dict[str, BankingProvider] = {}


def register_banking_provider(name: str, factory: Callable[[], BankingProvider]) -> None:
    _FACTORIES[name] = factory
    _INSTANCES.pop(name, None)


def resolve_banking_provider(name: str) -> BankingProvider | None:
    if name not in _FACTORIES:
        return None
    return _INSTANCES.setdefault(name, _FACTORIES[name]())
