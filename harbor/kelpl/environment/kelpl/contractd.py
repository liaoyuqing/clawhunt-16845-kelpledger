# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""Contract versions and transaction-price allocation (stub)."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Obligation:
    obligation_id: str
    ssp: int
    method: str


@dataclass(frozen=True)
class ContractVersion:
    entity_id: str
    contract_id: str
    customer_id: str
    version: int
    effective_date: str
    transaction_price: int
    currency: str
    obligations: tuple[Obligation, ...]


class ContractService:
    def register(self, entity_id, contract_id, customer_id, currency, transaction_price: int, obligations, effective_date: str) -> dict:
        raise NotImplementedError

    def amend(self, entity_id, contract_id, effective_date: str, transaction_price: int, obligations) -> dict:
        raise NotImplementedError

    def version_at(self, entity_id, contract_id, as_of: str) -> ContractVersion:
        raise NotImplementedError

    def allocate(self, entity_id, contract_id, as_of: str) -> dict[str, int]:
        raise NotImplementedError

    def allocation_detail(self, entity_id, contract_id, as_of: str) -> dict:
        raise NotImplementedError
