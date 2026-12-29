# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""Composed facade for the KelpLedger kernel (stub)."""


class KelpLedger:
    def __init__(self, seed: int = 16845):
        self.seed = seed

    def add_entity(self, entity_id: str) -> None:
        raise NotImplementedError

    def add_principal(self, principal) -> None:
        raise NotImplementedError

    def create_entry(self, actor, entity_id: str, period: str, lines: list[dict], memo: str = "") -> dict:
        raise NotImplementedError

    def review_entry(self, actor, entry_id: str) -> dict:
        raise NotImplementedError

    def post_entry(self, actor, entry_id: str) -> dict:
        raise NotImplementedError

    def register_contract(self, entity_id, contract_id, customer_id, currency, transaction_price: int, obligations, effective_date: str) -> dict:
        raise NotImplementedError

    def amend_contract(self, entity_id, contract_id, effective_date: str, transaction_price: int, obligations) -> dict:
        raise NotImplementedError

    def allocation(self, entity_id, contract_id, as_of: str) -> dict[str, int]:
        raise NotImplementedError

    def allocation_detail(self, entity_id, contract_id, as_of: str) -> dict:
        raise NotImplementedError

    def issue_invoice(self, entity_id, bill_id, contract_id, service_start: str, service_end: str, daily_rate: int, issued_on: str, currency: str = "USD") -> dict:
        raise NotImplementedError

    def issue_credit(self, entity_id, credit_id, original_bill_id, amount: int, issued_on: str) -> dict:
        raise NotImplementedError

    def billing_by_period(self, entity_id, contract_id, through_period: str | None = None) -> dict[str, int]:
        raise NotImplementedError

    def recognize(self, entity_id, contract_id, period: str, evidence: dict) -> dict:
        raise NotImplementedError

    def deferred_rollforward(self, entity_id, contract_id, period: str, opening: int = 0, fx_adjustment: int = 0) -> dict:
        raise NotImplementedError

    def set_variable_range(self, arrangement_id: str, approved_min: int, approved_max: int) -> dict:
        raise NotImplementedError

    def estimate_variable(self, arrangement_id: str, estimate: int) -> int:
        raise NotImplementedError

    def revise_variable(self, arrangement_id: str, old: int, new: int, basis: str, remaining_periods: int) -> dict:
        raise NotImplementedError

    def lock_period(self, actor, entity_id: str, period: str) -> dict:
        raise NotImplementedError

    def late_adjustment(self, actor, entity_id: str, locked_period: str, open_period: str, lines: list[dict], memo: str = "", reverses: str | None = None) -> dict:
        raise NotImplementedError

    def trial_balance(self, entity_id: str, through_period: str) -> dict:
        raise NotImplementedError

    def migrate_legacy(self, legacy: dict, dry_run: bool = False) -> dict:
        raise NotImplementedError
