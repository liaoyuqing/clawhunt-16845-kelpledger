# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""Composed facade for the KelpLedger kernel."""
from .auth import JournalWorkflow
from .billing import BillingService
from .closed import CloseService
from .contractd import ContractService
from .earnd import RecognitionService, VariableConsideration, rollforward
from .migration import MigrationService
from .outbox import Broker, Consumer, Outbox, relay


class KelpLedger:
    def __init__(self, seed: int = 16845):
        self.seed = seed
        self.journal = JournalWorkflow()
        self.contracts = ContractService()
        self.billing = BillingService()
        self.recognition = RecognitionService(self.contracts)
        self.variable = VariableConsideration()
        self.close = CloseService(self.journal)
        self.migration = MigrationService()
        self.outbox = Outbox()
        self.broker = Broker()
        self.relay_events = relay
        self.Consumer = Consumer

    # ---- identity and journals ----
    def add_entity(self, entity_id: str) -> None:
        return self.journal.add_entity(entity_id)

    def add_principal(self, principal) -> None:
        return self.journal.add_principal(principal)

    def create_entry(self, actor, entity_id: str, period: str, lines: list[dict], memo: str = "") -> dict:
        p = self.journal.require(actor, entity_id, "maker")
        self.close.assert_open(entity_id, period)
        return self.journal.create_entry(p, entity_id, period, lines, memo)

    def review_entry(self, actor, entry_id: str) -> dict:
        return self.journal.review_entry(actor, entry_id)

    def post_entry(self, actor, entry_id: str) -> dict:
        return self.journal.post_entry(actor, entry_id, locked_check=self.close.is_locked)

    # ---- contracts ----
    def register_contract(self, entity_id, contract_id, customer_id, currency, transaction_price: int, obligations, effective_date: str) -> dict:
        return self.contracts.register(entity_id, contract_id, customer_id, currency, transaction_price, obligations, effective_date)

    def amend_contract(self, entity_id, contract_id, effective_date: str, transaction_price: int, obligations) -> dict:
        return self.contracts.amend(entity_id, contract_id, effective_date, transaction_price, obligations)

    def allocation(self, entity_id, contract_id, as_of: str) -> dict[str, int]:
        return self.contracts.allocate(entity_id, contract_id, as_of)

    def allocation_detail(self, entity_id, contract_id, as_of: str) -> dict:
        return self.contracts.allocation_detail(entity_id, contract_id, as_of)

    # ---- billing ----
    def issue_invoice(self, entity_id, bill_id, contract_id, service_start: str, service_end: str, daily_rate: int, issued_on: str, currency: str = "USD") -> dict:
        return self.billing.issue_invoice(entity_id, bill_id, contract_id, service_start, service_end, daily_rate, issued_on, currency)

    def issue_credit(self, entity_id, credit_id, original_bill_id, amount: int, issued_on: str) -> dict:
        return self.billing.issue_credit(entity_id, credit_id, original_bill_id, amount, issued_on)

    def billing_by_period(self, entity_id, contract_id, through_period: str | None = None) -> dict[str, int]:
        return self.billing.billing_by_period(entity_id, contract_id, through_period)

    # ---- recognition, deferred, variable consideration ----
    def recognize(self, entity_id, contract_id, period: str, evidence: dict) -> dict:
        return self.recognition.recognize(entity_id, contract_id, period, evidence, closed_check=self.close.is_locked)

    def deferred_rollforward(self, entity_id, contract_id, period: str, opening: int = 0, fx_adjustment: int = 0) -> dict:
        billed = self.billing.billing_by_period(entity_id, contract_id).get(period, 0)
        recognized = self.recognition.recognized_by_period(entity_id, contract_id).get(period, 0)
        return rollforward(opening, billed, recognized, fx_adjustment)

    def set_variable_range(self, arrangement_id: str, approved_min: int, approved_max: int) -> dict:
        return self.variable.set_range(arrangement_id, approved_min, approved_max)

    def estimate_variable(self, arrangement_id: str, estimate: int) -> int:
        return self.variable.estimate(arrangement_id, estimate)

    def revise_variable(self, arrangement_id: str, old: int, new: int, basis: str, remaining_periods: int) -> dict:
        return self.variable.revise(arrangement_id, old, new, basis, remaining_periods)

    # ---- close ----
    def lock_period(self, actor, entity_id: str, period: str) -> dict:
        return self.close.lock(actor, entity_id, period)

    def late_adjustment(self, actor, entity_id: str, locked_period: str, open_period: str, lines: list[dict], memo: str = "", reverses: str | None = None) -> dict:
        return self.close.post_adjustment(actor, entity_id, locked_period, open_period, lines, memo, reverses)

    def trial_balance(self, entity_id: str, through_period: str) -> dict:
        return self.close.trial_balance(entity_id, through_period)

    # ---- migration ----
    def migrate_legacy(self, legacy: dict, dry_run: bool = False) -> dict:
        return self.migration.migrate(legacy, dry_run=dry_run)
