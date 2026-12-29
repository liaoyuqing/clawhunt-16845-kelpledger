# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""Daily billing, cross-period splitting and credit notes (stub)."""


class BillingService:
    def issue_invoice(self, entity_id, bill_id, contract_id, service_start: str, service_end: str, daily_rate: int, issued_on: str, currency: str = "USD") -> dict:
        raise NotImplementedError

    def issue_credit(self, entity_id, credit_id, original_bill_id, amount: int, issued_on: str) -> dict:
        raise NotImplementedError

    def get_invoice(self, entity_id, bill_id) -> dict:
        raise NotImplementedError

    def get_credit(self, entity_id, credit_id) -> dict:
        raise NotImplementedError

    def billing_by_period(self, entity_id, contract_id, through_period: str | None = None) -> dict[str, int]:
        raise NotImplementedError
